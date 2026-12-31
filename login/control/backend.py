"""Account registry and active clients owned by the desktop backend."""
import asyncio
import base64
import binascii
import hashlib
import json
import math
import random
import re
import socket
import sqlite3
import ssl
import sys
import tempfile
import time
from collections import deque
from contextlib import suppress
from pathlib import Path
from urllib.parse import quote
from weakref import WeakValueDictionary

# The version the window shows. It lives here so the EXE, the panel and the
# tests read one string; the build does not stamp it separately.
VERSION = "2.0.0"
MAX_SLOTS = 100000
PAGE_SIZE = 100
# Every selected account runs in one turn; nothing is truncated at a fixed count.
BULK_LIMIT = MAX_SLOTS
BULK_WORKERS = 4
MAX_LABEL = 24
# A proxy.txt of fifty thousand lines is about 3 MB, so the ceiling has to sit
# above that; session files are still capped by the same constant because a
# single .session above it is not a session file.
MAX_IMPORT = 4 * 1024 * 1024
# A selection is no longer capped at a thousand files: the panel sends the whole
# batch and the backend runs it at a bounded width.
IMPORT_LIMIT = MAX_SLOTS
IMPORT_REPORT = 500
# The local event log keeps the newest rows only: enough to explain what the
# last runs did without turning the SQLite file into an archive.
LOG_LIMIT = 1000
LOG_AREAS = ("forward", "account", "proxy", "system")
LOG_LEVELS = ("info", "warn", "error")
SESSION_MAGIC = b"SQLite format 3\x00"
SESSION_SCHEMA = 7
HEALTH_DEAD = ("revoked", "banned", "deleted", "missing")
# "blocked" is a temporary hold Telegram puts on an account ("Your account was
# blocked for violations..."). It sits with the spam limits rather than the dead
# group, because the account still exists and can come back.
HEALTH_SPAM = ("spam", "restricted", "limited", "blocked")
# "proxy" is kept apart from "error": a proxy failure is the user's to fix in the
# Proxy dialog, so the panel can count it and offer a button that filters to it.
HEALTH_ALL = ("ok",) + HEALTH_DEAD + HEALTH_SPAM + ("unknown", "error", "proxy")
# A probe that has not answered in this many seconds is dead weight: it holds a
# wave slot that fifty other accounts could have used. Twenty seconds is several
# times a normal connect+get_me, even through a slow proxy.
PROBE_TIMEOUT = 25
PROBE_ATTEMPTS = 2


def wave_sizes(total, width):
    """Split a run into waves rounded up to the ceiling.

    The first wave runs at the full width so the machine starts busy, and what
    is left is split evenly: 130 accounts at 50 gives 50/40/40, not 50/50/30
    (a short tail wave that leaves most of the machine idle) and not 44/43/43
    (a first wave that never uses the width that was measured).
    """
    width = max(1, int(width))
    total = max(0, int(total))
    if not total:
        return []
    waves = -(-total // width)
    if waves == 1:
        return [total]
    rest = total - width
    base, extra = divmod(rest, waves - 1)
    return [width] + [base + (1 if i < extra else 0) for i in range(waves - 1)]
# Verdicts are collected and written this many at a time. One commit per
# account made a ticked batch wait for the disk instead of for Telegram.
HEALTH_BATCH = 200
SPAMBOT = "SpamBot"
# How many asks may be in flight is `workers.spambot`, not a constant, so a
# measured speed-up can be tuned in app.cfg without a rebuild.
SPAMBOT_TIMEOUT = 15     # seconds for one Telegram call (/start, get_entity)
SPAMBOT_WAIT = 12        # seconds to wait for @SpamBot's reply
SPAMBOT_POLL = 0.2       # seconds between two reads of the bot chat
SPAMBOT_READ = 6         # recent messages read on each poll
SPAMBOT_CLEAN = ("good news", "no limits", "free as a bird", "no restrictions")
# Forward: one account shares one channel post into a list of groups it already
# belongs to. The gap is random so a run does not look like a metronome, and it
# is long enough that Telegram sees a person, not a broadcast: 20 groups is
# about an hour.
FORWARD_GAP = (150, 180)
FORWARD_LINKS = 200      # groups accepted in one list
FORWARD_TIMEOUT = 60     # seconds per Telegram call
FORWARD_RETRY = 1        # one retry when the network drops a single send
FORWARD_RETRY_WAIT = 30  # seconds to wait before that one retry
FORWARD_STATE = ("idle", "ready", "running", "paused", "done")
SESSION_COLUMNS = ("dc_id","server_address","port","auth_key","takeout_id")
PROXY_LIMIT = 50000      # lines accepted from one proxy.txt
PROXY_PAGE = 200         # rows the proxy dialog shows per page
PROXY_BATCH = 200        # check results written per transaction
PROXY_TIMEOUT = 8        # seconds to open the proxy socket
PROXY_ATTEMPTS = 3       # proxies tried for one login/import/connect
PROXY_MODES = ("shared", "direct")
PROXY_MODE_DEFAULT = "shared"
PROXY_SLOW = 2500        # milliseconds above which a working proxy is called slow
# The trust store is parsed once per process, not once per proxy: building it
# takes ~76 ms and a sweep checks tens of thousands of proxies.
_TLS_CONTEXT = None
PROXY_TYPES = {"socks5": "socks5", "socks4": "socks4", "http": "http",
               "https": "http", "socks": "socks5", "socks5h": "socks5",
               "socks4a": "socks4"}
# Probe endpoint: Cloudflare's trace returns the exit IP in a plain-text body.
# The last element says whether the connection must be wrapped in TLS.
PROXY_ECHO = (("1.1.1.1", 443, "cloudflare.com", "/cdn-cgi/trace", True),
              ("93.184.216.34", 80, "example.com", "/", False))
# Worker counts live in the global app.cfg as extra tokens (`workers.proxy=250`),
# so a run can be tuned after measuring without a rebuild. A value above the
# built-in limit is treated as a typo and falls back to the default: a queue
# that is too wide hits Windows' ephemeral port ceiling and trips Telegram's
# rate limits faster than it finishes work.
WORKER_KEYS = ("proxy", "health", "bulk", "spambot", "import")
# Health probes open real Telethon connections through proxies. At 60 the same
# 71 accounts that finish in 48 s at 10 took 4m24 with 38 timeouts: the single
# event loop and the proxy egress collapse long before the 60 mark. Keep the
# default at the measured stable width; raise it only after measuring.
# Measured with cryptg in place (AES in C instead of pure Python): 50 accounts
# finish in 8 s with the timeout at 25 s, so fifty is now the shipped default.
# The @SpamBot ask runs at the same width: the wait is the bot's reply, not CPU.
WORKER_DEFAULTS = {"proxy": 800, "health": 50, "bulk": 200, "spambot": 50, "import": 50}
WORKER_LIMITS = {"proxy": 800, "health": 200, "bulk": 500, "spambot": 200, "import": 200}

# Startup entry: the Run key of the current user, so it needs no administrator
# and belongs to the person who switched it on.
AUTOSTART_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "DEXTER"

class Registry:
    def __init__(self, folder):
        self.folder = folder
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        migrate = not (folder / "accounts.sqlite").exists()
        self.db = sqlite3.connect(folder / "accounts.sqlite")
        self.db.row_factory = sqlite3.Row
        # WAL keeps readers from waiting on writers, and NORMAL avoids an fsync
        # per commit. Bulk actions commit several times per account, so this is
        # the single biggest speed win; a crash can only lose the last batch.
        for pragma in ("PRAGMA journal_mode=WAL", "PRAGMA synchronous=NORMAL",
                       "PRAGMA temp_store=MEMORY", "PRAGMA cache_size=-8000"):
            with suppress(Exception):
                self.db.execute(pragma)
        self._slots = None
        self._memo = {}
        self.db.execute("""CREATE TABLE IF NOT EXISTS accounts(
            slot INTEGER PRIMARY KEY, name TEXT, username TEXT, state TEXT, checked INTEGER,
            alias TEXT NOT NULL DEFAULT '', label TEXT NOT NULL DEFAULT '')""")
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(accounts)")}
        with self.db:
            for extra in ("alias", "label", "health", "health_note"):
                if extra not in columns:
                    self.db.execute(f"ALTER TABLE accounts ADD COLUMN {extra} TEXT NOT NULL DEFAULT ''")
            for extra in ("health_at", "health_until"):
                if extra not in columns:
                    self.db.execute(f"ALTER TABLE accounts ADD COLUMN {extra} INTEGER NOT NULL DEFAULT 0")
            if "key_id" not in columns:
                self.db.execute("ALTER TABLE accounts ADD COLUMN key_id TEXT NOT NULL DEFAULT ''")
            self.db.execute("UPDATE accounts SET state='saved' WHERE state='live'")
            # Rows written before key_id existed get their fingerprint now, so a
            # re-imported file lands on the same row instead of a second account.
            # Only slots that have a session file can have a fingerprint: one
            # directory listing decides which rows are even worth a stat/open,
            # instead of one syscall per stored account on every launch.
            on_disk = {}
            with suppress(OSError):
                with os.scandir(folder) as listing:
                    for entry in listing:
                        name = entry.name
                        if not name.startswith("slot-") or not name.endswith(".session"):
                            continue
                        digits = name[5:-8]
                        if not digits.isdigit():
                            continue
                        if entry.is_file() and entry.stat().st_size:
                            on_disk[int(digits)] = entry
            for row in self.db.execute("SELECT slot, key_id FROM accounts").fetchall():
                if row[1] or row[0] not in on_disk:
                    continue
                try:
                    fingerprint = session_key_id(on_disk[row[0]].path)
                except OSError:
                    continue
                if fingerprint:
                    self.db.execute("UPDATE accounts SET key_id=? WHERE slot=? AND key_id=''",
                                    (fingerprint, row[0]))
            for slot in (on_disk if migrate else ()):
                m = 1 <= slot <= MAX_SLOTS
                if m:
                    self.db.execute("INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                                    " VALUES(?, '', '', 'saved', 0)", (slot,))
        self.proxy_table()
        self.db.execute("CREATE TABLE IF NOT EXISTS bindings(slot INTEGER PRIMARY KEY,"
                        " proxy INTEGER NOT NULL, since INTEGER NOT NULL DEFAULT 0)")
        # A label is one per account and made for filtering; a group is the set
        # the user seeds in the list and then ticks in one go on the forward
        # tab, so membership is many-to-many. Dropping a group drops its rows
        # here and never the accounts themselves.
        self.db.execute("CREATE TABLE IF NOT EXISTS account_groups("
                        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                        " name TEXT NOT NULL UNIQUE)")
        self.db.execute("CREATE TABLE IF NOT EXISTS group_members("
                        " group_id INTEGER NOT NULL, slot INTEGER NOT NULL,"
                        " PRIMARY KEY(group_id, slot))")
        self.db.execute("CREATE INDEX IF NOT EXISTS group_members_slot ON group_members(slot)")
        # Older versions left memberships behind when deleting accounts.
        # Repair them before any vacant slot can be assigned to a new account.
        self.db.execute("DELETE FROM group_members WHERE slot NOT IN (SELECT slot FROM accounts)")
        # One row per saved choice that is not tied to a proxy or an account.
        self.db.execute("CREATE TABLE IF NOT EXISTS settings("
                        " key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '')")
        # The panel filters by state, health and label on every refresh, and the
        # proxy pool looks rows up by state; without indexes these are full scans.
        for statement in ("CREATE INDEX IF NOT EXISTS accounts_state ON accounts(state)",
                          "CREATE INDEX IF NOT EXISTS accounts_health ON accounts(health)",
                          "CREATE INDEX IF NOT EXISTS accounts_label ON accounts(label)",
                          "CREATE INDEX IF NOT EXISTS proxies_state ON proxies(state)"):
            with suppress(Exception):
                self.db.execute(statement)
        self.db.commit()

    def _cached(self, name, build):
        """One list per write, not one list per panel poll.

        The panel refreshes every second and rebuilds the label list, the proxy
        rows, the bindings and the counts each time. At tens of thousands of
        accounts that costs more than the page of rows the user is looking at.
        db.total_changes rises on every INSERT/UPDATE/DELETE, so a cache entry
        can never outlive the write that should refresh it.
        """
        stamp = self.db.total_changes
        hit = self._memo.get(name)
        if hit is not None and hit[0] == stamp:
            return hit[1]
        value = build()
        self._memo[name] = (stamp, value)
        return value

    def rows(self):
        return [dict(row) for row in self.db.execute("SELECT * FROM accounts ORDER BY slot")]

    def rows_of(self, slots):
        """Only the rows for these slots, in slot order."""
        if not slots:
            return []
        wanted = list(slots)
        found = []
        for start in range(0, len(wanted), 500):
            chunk = wanted[start:start + 500]
            marks = ",".join("?" * len(chunk))
            found.extend(dict(row) for row in self.db.execute(
                f"SELECT * FROM accounts WHERE slot IN ({marks}) ORDER BY slot", chunk))
        return found

    def page(self, query="", state="", label="", offset=0, limit=PAGE_SIZE, group=0):
        clauses, args = [], []
        if query:
            like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            # A group name finds its members, so typing "ban-hang" in the search
            # box shows the accounts in that group instead of nothing at all.
            clauses.append(r"(name LIKE ? ESCAPE '\' OR alias LIKE ? ESCAPE '\' OR username LIKE ? ESCAPE '\'"
                           r" OR label LIKE ? ESCAPE '\' OR CAST(slot AS TEXT)=?"
                           r" OR slot IN (SELECT m.slot FROM group_members m JOIN account_groups g"
                           r" ON g.id=m.group_id WHERE g.name LIKE ? ESCAPE '\'))")
            args += [like, like, like, like, query.lstrip("@#"), like]
        if state == "attention":
            clauses.append("(state IN ('reauth','unknown') OR health IN ('revoked','banned','deleted','missing'))")
        elif state == "spam":
            clauses.append("health IN ('spam','restricted','limited','blocked')")
        elif state == "dead":
            clauses.append("health IN ('revoked','banned','deleted','missing')")
        elif state == "ok":
            clauses.append("health='ok'")
        elif state == "proxy":
            clauses.append("health='proxy'")
        elif state == "blocked":
            clauses.append("health='blocked'")
        elif state.startswith("h:") and state[2:] in HEALTH_ALL:
            # One health verdict on its own. "unknown" is stored either blank
            # (never probed) or literally, and the summary counts both, so the
            # filter must agree with the number on the chip.
            if state[2:] == "unknown":
                clauses.append("health IN ('','unknown')")
            else:
                clauses.append("health=?")
                args.append(state[2:])
        elif state in ("live", "saved", "reauth", "unknown"):
            clauses.append("state=?")
            args.append(state)
        if label:
            clauses.append("label=?")
            args.append(label)
        if group:
            clauses.append("slot IN (SELECT slot FROM group_members WHERE group_id=?)")
            args.append(int(group))
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        total = self.db.execute("SELECT COUNT(*) FROM accounts" + where, args).fetchone()[0]
        rows = [dict(row) for row in self.db.execute(
            "SELECT * FROM accounts" + where + " ORDER BY slot LIMIT ? OFFSET ?", args + [limit, offset])]
        return total, rows

    def select(self, query="", state="", label="", group=0):
        clauses, args = [], []
        if query:
            like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            clauses.append(r"(name LIKE ? ESCAPE '\' OR alias LIKE ? ESCAPE '\' OR username LIKE ? ESCAPE '\'"
                           r" OR label LIKE ? ESCAPE '\' OR CAST(slot AS TEXT)=?"
                           r" OR slot IN (SELECT m.slot FROM group_members m JOIN account_groups g"
                           r" ON g.id=m.group_id WHERE g.name LIKE ? ESCAPE '\'))")
            args += [like, like, like, like, query.lstrip("@#"), like]
        if state == "attention":
            clauses.append("(state IN ('reauth','unknown') OR health IN ('revoked','banned','deleted','missing'))")
        elif state == "spam":
            clauses.append("health IN ('spam','restricted','limited','blocked')")
        elif state == "dead":
            clauses.append("health IN ('revoked','banned','deleted','missing')")
        elif state == "ok":
            clauses.append("health='ok'")
        elif state == "proxy":
            clauses.append("health='proxy'")
        elif state == "blocked":
            clauses.append("health='blocked'")
        elif state.startswith("h:") and state[2:] in HEALTH_ALL:
            if state[2:] == "unknown":
                clauses.append("health IN ('','unknown')")
            else:
                clauses.append("health=?")
                args.append(state[2:])
        elif state in ("live", "saved", "reauth", "unknown"):
            clauses.append("state=?")
            args.append(state)
        if label:
            clauses.append("label=?")
            args.append(label)
        if group:
            clauses.append("slot IN (SELECT slot FROM group_members WHERE group_id=?)")
            args.append(int(group))
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        return [row[0] for row in self.db.execute(
            "SELECT slot FROM accounts" + where + " ORDER BY slot LIMIT ?", args + [BULK_LIMIT])]

    def labels(self):
        return self._cached("labels", lambda: [row[0] for row in self.db.execute(
            "SELECT label FROM accounts WHERE label<>'' GROUP BY label ORDER BY label")])

    # --- account groups ---------------------------------------------------

    def groups(self):
        """Every group with how many accounts it holds, in name order."""
        def build():
            return [{"id": row[0], "name": row[1], "count": row[2]} for row in self.db.execute(
                "SELECT g.id, g.name, (SELECT COUNT(*) FROM group_members m WHERE m.group_id=g.id)"
                " FROM account_groups g ORDER BY g.name")]
        return self._cached("groups", build)

    def group_id(self, name):
        row = self.db.execute("SELECT id FROM account_groups WHERE name=?", (name,)).fetchone()
        return row[0] if row else 0

    def group_create(self, name):
        """Make a group; a name already in use is refused, never silently reused."""
        name = (name or "").strip()
        if not name:
            raise Problem("Tên nhóm không được để trống.")
        if len(name) > MAX_LABEL:
            raise Problem(f"Tên nhóm tối đa {MAX_LABEL} ký tự.")
        if self.group_id(name):
            raise Problem("Đã có nhóm trùng tên.")
        with self.db:
            self.db.execute("INSERT INTO account_groups(name) VALUES(?)", (name,))
        return self.group_id(name)

    def group_rename(self, gid, name):
        name = (name or "").strip()
        if not name:
            raise Problem("Tên nhóm không được để trống.")
        if len(name) > MAX_LABEL:
            raise Problem(f"Tên nhóm tối đa {MAX_LABEL} ký tự.")
        if not self.db.execute("SELECT 1 FROM account_groups WHERE id=?", (gid,)).fetchone():
            raise Problem("Nhóm không còn tồn tại.")
        taken = self.db.execute("SELECT id FROM account_groups WHERE name=? AND id<>?",
                                (name, gid)).fetchone()
        if taken:
            raise Problem("Đã có nhóm trùng tên.")
        with self.db:
            self.db.execute("UPDATE account_groups SET name=? WHERE id=?", (name, gid))
        return gid

    def group_remove(self, gid):
        """Drop the group and its membership; the accounts stay untouched."""
        with self.db:
            self.db.execute("DELETE FROM group_members WHERE group_id=?", (gid,))
            self.db.execute("DELETE FROM account_groups WHERE id=?", (gid,))

    def group_assign(self, gid, slots, on=True):
        """Add or remove these slots, ignoring unknown groups and accounts."""
        if not self.db.execute("SELECT 1 FROM account_groups WHERE id=?", (gid,)).fetchone():
            return 0
        known = self.slots()
        wanted = sorted({int(n) for n in slots if isinstance(n, int) and n in known})
        if not wanted:
            return 0
        with self.db:
            if on:
                self.db.executemany(
                    "INSERT OR IGNORE INTO group_members(group_id,slot) VALUES(?,?)",
                    [(gid, n) for n in wanted])
            else:
                self.db.executemany("DELETE FROM group_members WHERE group_id=? AND slot=?",
                                    [(gid, n) for n in wanted])
        return len(wanted)

    def group_slots(self, gid):
        return [row[0] for row in self.db.execute(
            "SELECT slot FROM group_members WHERE group_id=? ORDER BY slot", (gid,))]

    def group_names(self, slots):
        """Group names per slot, so a row can show every group it belongs to."""
        found = {n: [] for n in slots}
        if not found:
            return found
        marks = ",".join("?" * len(found))
        for slot, name in self.db.execute(
                "SELECT m.slot, g.name FROM group_members m JOIN account_groups g ON g.id=m.group_id"
                f" WHERE m.slot IN ({marks}) ORDER BY g.name", list(found)):
            found[slot].append(name)
        return found

    def saved_files(self):
        """The slots whose session file exists on disk.

        `forward_saved` used to ask `is_file()` once per account on every panel
        poll, and each of those was its own `stat`: at fifty thousand accounts
        that is fifty thousand syscalls per second. One directory read answers
        the same question. `os.scandir` returns entries whose type and size were
        already filled in by the scan itself, so the loop makes no syscall per
        account and the cost barely moves as the shelf grows.
        """
        found = set()
        try:
            with os.scandir(self.folder) as listing:
                for entry in listing:
                    name = entry.name
                    if not name.startswith("slot-") or not name.endswith(".session"):
                        continue
                    digits = name[5:-8]
                    if not digits.isdigit() or len(digits) > len(str(MAX_SLOTS)):
                        continue
                    if entry.is_file() and entry.stat().st_size:
                        found.add(int(digits))
        except OSError:
            return set()
        return found

    def describe(self, slots):
        if not slots:
            return {}
        marks = ",".join("?" * len(slots))
        return {row[0]: (row[1] or "", row[2] or "") for row in self.db.execute(
            f"SELECT slot,alias,label FROM accounts WHERE slot IN ({marks})", list(slots))}

    def annotate(self, slot, alias, label):
        with self.db:
            self.db.execute("UPDATE accounts SET alias=?, label=? WHERE slot=?",
                            (alias, label, slot))

    def counts(self):
        def build():
            counts = {"live": 0, "saved": 0, "reauth": 0, "unknown": 0}
            for state, number in self.db.execute("SELECT state, COUNT(*) FROM accounts GROUP BY state"):
                counts[state] = number
            return counts
        return self._cached("counts", build)

    def slots(self):
        """Every stored slot, memoised until the database is written.

        sqlite3 exposes total_changes, which rises on any INSERT/UPDATE/DELETE,
        so the cache cannot go stale even if a caller writes through a path this
        method does not know about. A copy is returned: callers add to the set.
        """
        stamp = self.db.total_changes
        if self._slots is None or self._slots[0] != stamp:
            self._slots = (stamp, {row[0] for row in self.db.execute("SELECT slot FROM accounts")})
        return set(self._slots[1])


    def keyed(self):
        """Map a session-key fingerprint to the slot already holding it."""
        return {row[1]: row[0] for row in self.db.execute(
            "SELECT slot, key_id FROM accounts WHERE key_id != ''")}

    def save(self, slot, user, key_id=None):
        name = " ".join(filter(None,[user.first_name,user.last_name])).strip()[:80]
        with self.db:
            self.db.execute("INSERT INTO accounts(slot,name,username,state,checked) VALUES(?,?,?,?,?)"
                            " ON CONFLICT(slot) DO UPDATE SET name=excluded.name,"
                            " username=excluded.username, state=excluded.state, checked=excluded.checked",
                (slot,name,(user.username or "")[:32],"live",int(time.time())))
            if key_id:
                self.db.execute("UPDATE accounts SET key_id=? WHERE slot=?", (key_id, slot))

    def state(self, slot, state):
        with self.db:
            self.db.execute("UPDATE accounts SET state=? WHERE slot=?",(state,slot))

    def health(self, slot, health, note="", until=0):
        self.health_many([(slot, health, note, until, "")])

    def health_many(self, items):
        """Save several verdicts, and any state changes that come with them, at once.

        items are (slot, health, note, until, state); an empty state leaves the
        account's state alone. A ticked batch of tens of thousands of accounts
        would otherwise cost one commit each.
        """
        now = int(time.time())
        with self.db:
            self.db.executemany(
                "UPDATE accounts SET health=?, health_note=?, health_at=?, health_until=?"
                " WHERE slot=?",
                [(health, note[:160], now, now + int(until or 0) if until else 0, slot)
                 for slot, health, note, until, state in items])
            self.db.executemany("UPDATE accounts SET state=? WHERE slot=?",
                                [(state, slot) for slot, health, note, until, state in items
                                 if state])

    def health_note(self, slot):
        row = self.db.execute("SELECT health_note FROM accounts WHERE slot=?", (slot,)).fetchone()
        return (row[0] if row else "") or ""

    def health_clear(self, slot):
        with self.db:
            self.db.execute("UPDATE accounts SET health='', health_note='', health_at=0, health_until=0"
                            " WHERE slot=?",(slot,))

    def health_summary(self):
        def build():
            counts = {name: 0 for name in HEALTH_ALL}
            for health, number in self.db.execute("SELECT health, COUNT(*) FROM accounts GROUP BY health"):
                counts[health if health in counts else "unknown"] += number
            return counts
        return self._cached("health_summary", build)

    def remove(self, slot):
        with self.db:
            self.remove_rows(slot)

    def remove_rows(self, slot):
        """Remove the account and its associations in the caller's transaction."""
        self.db.execute("DELETE FROM group_members WHERE slot=?", (slot,))
        self.db.execute("DELETE FROM bindings WHERE slot=?", (slot,))
        self.db.execute("DELETE FROM accounts WHERE slot=?", (slot,))

    # --- proxy pool -------------------------------------------------------
    # The pool lives in the same database so one file copy (or a wipe) keeps
    # everything consistent. A password is stored with DPAPI, like app.cfg.

    def proxy_table(self):
        self.db.execute("""CREATE TABLE IF NOT EXISTS proxies(
            id INTEGER PRIMARY KEY, kind TEXT NOT NULL, host TEXT NOT NULL,
            port INTEGER NOT NULL, user TEXT NOT NULL DEFAULT '',
            secret TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '', ms INTEGER NOT NULL DEFAULT 0,
            exit_ip TEXT NOT NULL DEFAULT '', checked INTEGER NOT NULL DEFAULT 0,
            UNIQUE(kind, host, port, user, secret))""")
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(proxies)")}
        for extra in ("state", "note", "exit_ip", "name", "country", "shape"):
            if extra not in columns:
                self.db.execute(f"ALTER TABLE proxies ADD COLUMN {extra} TEXT NOT NULL DEFAULT ''")
        for extra in ("ms", "checked"):
            if extra not in columns:
                self.db.execute(f"ALTER TABLE proxies ADD COLUMN {extra} INTEGER NOT NULL DEFAULT 0")

    def proxy_add(self, rows):
        """Insert parsed proxies, refreshing the password of a known address.

        An address already in the pool is not a duplicate to skip: its stored
        password may be unreadable (a Windows reset drops every DPAPI blob, and
        the account then answers "No acceptable authentication methods were
        offered"). Re-importing the same proxy.txt is the one action a user has
        to repair that, so a matching row keeps its id and its bindings and only
        its encrypted secret is rewritten.

        Returns (added, repaired).
        """
        added = repaired = 0
        # An address is identified by kind+host+port+user, never by the stored
        # secret: the table's UNIQUE index includes the secret, but DPAPI turns
        # the same password into a different blob on every call, so comparing
        # blobs made a re-import look new every time. Passwords therefore arrive
        # here in the clear and are compared in the clear; only the row keeps
        # the encrypted copy.
        with self.db:
            for item in rows:
                kind, host, port, user, password = item[:5]
                name = item[5] if len(item) > 5 else ""
                # The file's own shape is remembered so an export gives the
                # address back in the form the user sent it in.
                shape = item[6] if len(item) > 6 else ""
                port = int(port)
                found = self.db.execute(
                    "SELECT id, secret FROM proxies WHERE kind=? AND host=? AND port=?"
                    " AND user=? ORDER BY id LIMIT 1", (kind, host, port, user)).fetchone()
                if found is None:
                    self.db.execute(
                        "INSERT INTO proxies(kind,host,port,user,secret,name,shape)"
                        " VALUES(?,?,?,?,?,?,?)",
                        (kind, host, port, user, _proxy_hide(password), name, shape))
                    added += 1
                    continue
                if (found[1] or "") and _proxy_secret({"secret": found[1]}) == (password or ""):
                    continue    # the same proxy with the same password
                # The file is the source of truth for that address, so its
                # password replaces the one this machine can no longer open.
                self.db.execute(
                    "UPDATE proxies SET secret=?, name=CASE WHEN ?<>'' THEN ? ELSE name END,"
                    " shape=CASE WHEN ?<>'' THEN ? ELSE shape END"
                    " WHERE id=?",
                    (_proxy_hide(password), name, name, shape, shape, found[0]))
                repaired += 1
        return added, repaired

    def proxy_rows(self):
        return self._cached("proxy_rows", lambda: [dict(row) for row in self.db.execute(
            "SELECT * FROM proxies ORDER BY id")])

    def proxy_count(self):
        return self._cached("proxy_count", lambda: {state: n for state, n in self.db.execute(
            "SELECT state, COUNT(*) FROM proxies GROUP BY state")})

    def proxy_clear(self):
        with self.db:
            self.db.execute("DELETE FROM proxies")
            self.db.execute("DELETE FROM bindings")

    def proxy_reset(self, ids):
        """Forget the last check of these proxies, keeping their bindings.

        A repaired password invalidates every verdict that was reached without
        one: "dead" was the answer of a proxy asked with an empty password, not
        a fact about the proxy. The rows go back to "unchecked" so the next
        sweep measures them again.
        """
        ids = [int(i) for i in ids if i]
        if not ids:
            return 0
        with self.db:
            changed = 0
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                marks = ",".join("?" * len(chunk))
                cur = self.db.execute(
                    "UPDATE proxies SET state='', note='', ms=0, exit_ip='', checked=0"
                    f" WHERE id IN ({marks})", chunk)
                changed += cur.rowcount if cur.rowcount > 0 else 0
        return changed

    def health_clear_kind(self, health):
        """Clear one verdict from every account carrying it.

        Used when the cause is repaired outside the account: a proxy password
        that could not be opened put accounts in the "proxy" group, and only a
        fresh check should put them back.
        """
        with self.db:
            cur = self.db.execute(
                "UPDATE accounts SET health='', health_note='', health_at=0, health_until=0"
                " WHERE health=?", (health,))
        return cur.rowcount if cur.rowcount > 0 else 0

    def secrets_lost(self):
        """Whether the pool's saved passwords can no longer be opened here.

        One DPAPI call answers for the whole pool, but it still costs ~24 ms, so
        the answer is cached against db.total_changes like every other list.
        """
        def build():
            for row in self.db.execute(
                    "SELECT secret FROM proxies WHERE secret<>'' LIMIT 1"):
                return _proxy_lost({"secret": row[0]})
            return False
        return self._cached("secrets_lost", build)

    def setting(self, key, default=""):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key, value):
        with self.db:
            self.db.execute("INSERT INTO settings(key,value) VALUES(?,?)"
                            " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def proxy_state(self, pid, state, note="", ms=0, exit_ip=""):
        self.proxy_state_many([(pid, state, note, ms, exit_ip)])

    def proxy_state_many(self, items):
        """Save several check results in one transaction.

        A full shelf of proxies is checked thousands at a time, and one commit
        per proxy made the queue spend most of its time waiting for the disk.
        """
        now = int(time.time())
        # A result may carry the exit region as a sixth field (the country the
        # echo endpoint reported); the older five-field callers keep working.
        def row(item):
            pid, state, note, ms, exit_ip = item[:5]
            country = item[5].strip().upper()[:2] if len(item) > 5 else ""
            return (state, note[:120], int(ms or 0), exit_ip[:64], country, now, pid)
        with self.db:
            self.db.executemany(
                "UPDATE proxies SET state=?, note=?, ms=?, exit_ip=?, country=?,"
                " checked=? WHERE id=?", map(row, items))

    def proxy_for(self, slot):
        """The proxy bound to one account, or None."""
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS bindings(slot INTEGER PRIMARY KEY,"
                            " proxy INTEGER NOT NULL, since INTEGER NOT NULL DEFAULT 0)")
        row = self.db.execute("SELECT proxy FROM bindings WHERE slot=?", (slot,)).fetchone()
        return row[0] if row else None

    def proxy_bind(self, slot, proxy):
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS bindings(slot INTEGER PRIMARY KEY,"
                            " proxy INTEGER NOT NULL, since INTEGER NOT NULL DEFAULT 0)")
            if proxy:
                self.db.execute("INSERT INTO bindings(slot,proxy,since) VALUES(?,?,?)"
                                " ON CONFLICT(slot) DO UPDATE SET proxy=excluded.proxy,"
                                " since=excluded.since", (slot, proxy, int(time.time())))
            else:
                self.db.execute("DELETE FROM bindings WHERE slot=?", (slot,))

    def proxy_in_use(self):
        return set(self._cached("proxy_in_use", lambda: {row[0] for row in self.db.execute(
            "SELECT proxy FROM bindings")}))

    def proxy_bindings(self):
        return self._cached("proxy_bindings", lambda: {row[0]: row[1] for row in self.db.execute(
            "SELECT slot, proxy FROM bindings")})

    def proxy_release_all(self):
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS bindings(slot INTEGER PRIMARY KEY,"
                            " proxy INTEGER NOT NULL, since INTEGER NOT NULL DEFAULT 0)")
            self.db.execute("DELETE FROM bindings")

import os
import secrets
import tempfile
from pathlib import Path
from telethon import TelegramClient, errors, functions, types
from telethon.network import ConnectionTcpFull
import qrcode

class Problem(Exception):
    """Only these controlled messages may be returned to the dashboard."""


def protect(data, encrypt):
    if os.name == "nt":
        from vault import crypt
        return crypt(data,encrypt)
    return data


def atomic(path, data):
    tmp = path.with_name("." + path.name + "." + secrets.token_hex(8))
    try:
        with os.fdopen(os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os,"O_BINARY",0), 0o600), "wb") as f:
            f.write(protect(data, True))
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def unpack_session(name, content):
    """Accept a Telethon SQLite session file or a StringSession and return the bytes
    of a SQLite session plus the slot number found in the file name, if any."""
    if not isinstance(name, str) or len(name) > 120:
        raise Problem("Tên tệp phiên không hợp lệ.")
    if not isinstance(content, str) or not content or len(content) > MAX_IMPORT:
        raise Problem("Tệp phiên phải là tệp .session của Telethon.")
    base = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    try:
        raw = base64.b64decode("".join(content.split()), validate=True)
    except (binascii.Error, ValueError):
        raise Problem("Tệp phiên không đọc được. Hãy chọn lại tệp .session.")
    if raw.startswith(SESSION_MAGIC):
        return raw, 0
    # A StringSession is base64 text saved as itself; Telethon turns it into the same file.
    with suppress(Exception):
        from telethon.sessions import StringSession
        text = raw.decode("ascii", "ignore").strip()
        if text and len(text) > 40:
            packed = base64.b64decode(StringSession.save(StringSession(text)), validate=True)
            if packed.startswith(SESSION_MAGIC):
                return packed, 0
    raise Problem("Tệp không phải phiên Telethon (.session). Chỉ nhận tệp phiên của DEXTER hoặc Telethon.")


def session_ok(data):
    """Check that the decoded file is a Telethon session holding an auth key.

    Reads the SQLite file directly: importing a batch of thousands of files must
    not pay for a temporary folder and a Telethon client each time.
    """
    try:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "probe.session"
            path.write_bytes(data)
            db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                rows = db.execute("SELECT dc_id, auth_key FROM sessions").fetchall()
            finally:
                db.close()
        return bool(rows) and all(dc and len(key or b"") >= 16 for dc, key in rows)
    except Exception:
        return False


def write_session(path, data):
    """Store the imported session exactly as Telethon would write it itself."""
    tmp = path.with_name("." + path.name + "." + secrets.token_hex(8))
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    with suppress(OSError):
        path.chmod(0o600)


def session_key_id(data):
    """A stable fingerprint of the auth key inside a decoded session file.

    It lets a re-imported file land on the account row that already holds that
    exact key instead of creating a duplicate under a new slot. Pass the bytes
    when they are already in hand (an import) or the path when the file has to
    be read from disk (the startup scan).
    """
    try:
        if isinstance(data, (str, os.PathLike)):
            path = Path(data)
            db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                row = db.execute("SELECT auth_key FROM sessions").fetchone()
            finally:
                db.close()
            return hashlib.sha256(row[0]).hexdigest()[:32] if row and row[0] else ""
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "key.session"
            path.write_bytes(data)
            db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                row = db.execute("SELECT auth_key FROM sessions").fetchone()
            finally:
                db.close()
        return hashlib.sha256(row[0]).hexdigest()[:32] if row and row[0] else ""
    except Exception:
        return ""


def downgrade_session(path):
    """Rewrite a session file from a newer Telethon so this build can open it.

    Telethon 1.4x schema 8 adds tmp_auth_key to sessions and bumps the version
    table. Older Telethon reads that row as a 5-tuple and dies with ValueError,
    so drop the extra column and the version back to what it expects. The auth
    key itself is untouched; the file is rewritten beside itself and swapped in.
    """
    # Session files from this build are SQLite already; anything else is left alone.
    try:
        with open(path,"rb") as f:
            if f.read(len(SESSION_MAGIC))!=SESSION_MAGIC:
                return False
    except OSError:
        return False
    try:
        db = sqlite3.connect(str(path))
    except sqlite3.Error:
        return False
    try:
        columns=[row[1] for row in db.execute("PRAGMA table_info(sessions)")]
        if not columns:
            return False
        version=db.execute("SELECT version FROM version").fetchone()
        version=version[0] if version else SESSION_SCHEMA
        if version==SESSION_SCHEMA and set(columns)==set(SESSION_COLUMNS):
            return False
        keep=", ".join(f'"{name}"' if name in columns else "NULL" for name in SESSION_COLUMNS)
        with db:
            db.execute("CREATE TABLE sessions_old(dc_id integer primary key, server_address text,"
                       " port integer, auth_key blob, takeout_id integer)")
            db.execute(f"INSERT INTO sessions_old SELECT {keep} FROM sessions")
            db.execute("DROP TABLE sessions")
            db.execute("ALTER TABLE sessions_old RENAME TO sessions")
            db.execute("CREATE TABLE IF NOT EXISTS version (version integer primary key)")
            db.execute("DELETE FROM version")
            db.execute("INSERT INTO version VALUES (?)",(SESSION_SCHEMA,))
        db.execute("VACUUM")
        return True
    except sqlite3.Error:
        return False
    finally:
        db.close()


def check_config(number, key):
    if not re.fullmatch(r"[0-9]{1,10}",number) or not 0<int(number)<=2147483647 or not re.fullmatch("[0-9a-fA-F]{32}",key):
        raise Problem("Kiểm tra API ID và API Hash gồm 32 ký tự hex.")
    return int(number), key


def read_config(path):
    try:
        # Only the first two tokens are the credentials; anything after them is
        # configuration this build also understands (see read_workers).
        number,key=protect(path.read_bytes(),False).decode("ascii").split()[:2]
        return check_config(number,key)
    except (OSError, ValueError, Problem):
        return None


def read_workers(path):
    """Worker counts appended to app.cfg, ignoring anything this build cannot use.

    Never raises: a damaged or absent file simply means "use the defaults", which
    is also what an older app.cfg without tokens means.
    """
    try:
        tokens = protect(path.read_bytes(), False).decode("ascii").split()[2:]
    except (OSError, UnicodeDecodeError):
        return {}
    found = {}
    for token in tokens:
        name, sep, value = token.partition("=")
        if not sep or not name.startswith("workers."):
            continue
        name = name[len("workers."):]
        if name not in WORKER_KEYS:
            continue
        try:
            found[name] = int(value)
        except ValueError:
            continue
    return found


def resolve_workers(raw):
    """Fill in the defaults and drop values that would be a typo, never a request."""
    counts = {}
    for name in WORKER_KEYS:
        value = raw.get(name)
        if not isinstance(value, int) or value <= 0 or value > WORKER_LIMITS[name]:
            counts[name] = WORKER_DEFAULTS[name]
        else:
            counts[name] = value
    return counts


def write_config(path, cfg, workers):
    """Save the credentials without losing the worker tokens already in the file."""
    text = f"{cfg[0]} {cfg[1]}"
    for name in WORKER_KEYS:
        if name in workers:
            text += f" workers.{name}={int(workers[name])}"
    atomic(path, text.encode("ascii"))


# The installed single-file build. The Run entry always names the binary that
# is running, so a copy started from another folder registers itself instead
# of pointing back at this one.
DEXTER_EXE = Path(r"C:\Users\DEXTER\Downloads\DEXTER-WEB-CONTROL-FULL\DEXTER.exe")


def autostart_command():
    """The command Windows runs at sign-in: the quoted path, quiet in the tray.

    `--background` keeps a sign-in start out of the way: DEXTER waits in the
    notification area and opens its window when the icon is clicked.
    """
    exe = Path(sys.executable) if getattr(sys, "frozen", False) else DEXTER_EXE
    return f'"{exe}" --background'


def _autostart_forms():
    # Builds before DEXTER had its own window registered the bare quoted path.
    # That entry still starts the app, so the switch must not read as off after
    # an update; turning it on rewrites it in the current quiet form.
    exe = Path(sys.executable) if getattr(sys, "frozen", False) else DEXTER_EXE
    return (f'"{exe}" --background', f'"{exe}"')


def _autostart_key(write=False):
    import winreg
    if write:
        # A fresh Windows profile has no Run key until the first program
        # registers itself, so opening it for writing must create it.
        return winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, AUTOSTART_RUN_KEY, 0,
                                  winreg.KEY_READ | winreg.KEY_SET_VALUE)
    return winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_RUN_KEY, 0, winreg.KEY_READ)


def _autostart_value():
    """The Run entry as Windows holds it, or "" when there is none."""
    if os.name != "nt":
        return ""
    try:
        import winreg
        with _autostart_key() as key:
            return str(winreg.QueryValueEx(key, AUTOSTART_NAME)[0]).strip()
    except (OSError, ImportError):
        return ""


def autostart_registered():
    """Whether the Run entry exists and still names the binary asked for.

    The registry is the only record of the switch: there is no second copy
    that could disagree with what Windows actually runs at sign-in. An entry
    pointing at an older install (a moved folder, a rebuild) reads as off, so
    the switch shows the truth and one flick rewrites it to the current path.
    """
    if os.name != "nt":
        return False
    normalize = lambda text: text.strip().strip('"').replace("/", "\\").lower()
    value = normalize(_autostart_value())
    return any(value and value == normalize(form) for form in _autostart_forms())


def autostart_apply(enabled):
    """Add or remove the Run entry and report what the registry holds now.

    Only a controlled Problem may leave here: a policy that blocks the
    registry is the user's to see, and the switch must not say it worked
    when Windows refused the write.
    """
    if os.name != "nt":
        raise Problem("Tự khởi động cùng Windows chỉ dùng được trên Windows.")
    try:
        import winreg
        with _autostart_key(True) as key:
            if enabled:
                winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ, autostart_command())
            else:
                with suppress(FileNotFoundError):
                    winreg.DeleteValue(key, AUTOSTART_NAME)
    except OSError as exc:
        raise Problem("Không sửa được mục khởi động cùng Windows. Windows từ chối quyền ghi.") from exc
    return autostart_registered()


UNINSTALL_WAIT = 90


def uninstall_targets(home, exe=None):
    """The data folder and the program file an uninstall removes.

    The binary is the one running now: an install moved by hand must remove
    itself, not the path some other build happened to register.
    """
    if exe is None:
        exe = Path(sys.executable) if getattr(sys, "frozen", False) else DEXTER_EXE
    return Path(home), Path(exe)


def _ps_literal(path):
    return "'" + str(path).replace("'", "''") + "'"


def uninstall_script(home, exe, pid=None, wait=None):
    """A detached PowerShell script that deletes DEXTER once this process ends.

    Windows keeps the running EXE locked, so the program can only be deleted
    by something outside it. The script waits for this process to exit (and
    ends it if it lingers), then removes the data folder, the binary and
    finally itself. Nothing is written to the screen: the window is gone.
    """
    home, exe = Path(home), Path(exe)
    pid = os.getpid() if pid is None else int(pid)
    wait = UNINSTALL_WAIT if wait is None else int(wait)
    lines = [
        "$ErrorActionPreference = 'SilentlyContinue'",
        f"$deadline = (Get-Date).AddSeconds({wait})",
        f"while ((Get-Process -Id {pid} -ErrorAction SilentlyContinue) -and "
        "(Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 250 }",
        f"Stop-Process -Id {pid} -Force -ErrorAction SilentlyContinue",
        "Start-Sleep -Milliseconds 400",
    ]
    if home.exists():
        lines.append(f"Remove-Item -LiteralPath {_ps_literal(home)} -Recurse -Force")
    if exe.exists():
        lines.append(f"Remove-Item -LiteralPath {_ps_literal(exe)} -Force")
    lines.append("Remove-Item -LiteralPath $PSCommandPath -Force")
    folder = Path(tempfile.mkdtemp(prefix="dexter-uninstall-"))
    script = folder / f"go-{pid}.ps1"
    script.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    return script


def _spawn_detached(script):
    """Start the removal script outside this process, with no console.

    CREATE_NO_WINDOW alone, deliberately. Adding DETACHED_PROCESS looks like the
    right way to survive this process exiting, but Windows PowerShell started
    that way reports success and never runs a single line of the script, so the
    files stay behind. The script still outlives DEXTER: it waits on the pid,
    not on its parent.
    """
    import subprocess
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(
        ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
         "-ExecutionPolicy", "Bypass", "-File", str(script)],
        creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, close_fds=True)


def uninstall(home, exe=None, spawn=None):
    """Remove DEXTER from this machine: startup entry, data folder, binary.

    The startup entry goes first so a sign-in cannot start an install that is
    about to disappear. A registry that refuses the change is not a reason to
    leave the files behind, so it is best effort.
    """
    if os.name != "nt":
        raise Problem("Gỡ cài đặt chỉ dùng được trên Windows.")
    home, exe = uninstall_targets(home, exe)
    try:
        autostart_apply(False)
    except Problem:
        pass
    script = uninstall_script(home, exe)
    (spawn or _spawn_detached)(script)
    return {"data": str(home), "exe": str(exe)}


def parse_proxy(line):
    """Read one proxy.txt line and return (kind, host, port, user, password).

    Every shape a seller ships is accepted: full URLs with or without a scheme
    (`socks5://user:pass@host:port`), the bare `host:port:user:pass` form, and
    IPv6 hosts in brackets. The password is returned separately so the caller
    can encrypt it.
    """
    text = (line or "").strip()
    if not text or text.startswith("#"):
        return None
    kind = "socks5"
    m = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*)://", text)
    if m:
        scheme = m[1].lower()
        if scheme not in PROXY_TYPES:
            return None
        kind = PROXY_TYPES[scheme]
        text = text[m.end():]
    elif re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", text) and not text.startswith("["):
        return None
    user = password = ""
    if "@" in text:
        userinfo, text = text.rsplit("@", 1)
        user, _, password = userinfo.partition(":")
    # Split the host from the port from the right so IPv6 colons survive.
    if text.startswith("["):
        end = text.find("]")
        if end < 0:
            return None
        host, rest = text[1:end], text[end + 1:]
        if not rest.startswith(":"):
            return None
        tail = [rest[1:]]
    else:
        parts = text.split(":")
        if len(parts) < 2:
            return None
        host, tail = parts[0], parts[1:]
    if not tail or not tail[0].isdigit():
        return None
    port = int(tail[0])
    rest = tail[1:]
    if rest:
        if user:
            return None
        # host:port:user:pass, where the password itself may hold a colon.
        if len(rest) < 2:
            return None
        user, password = rest[0], ":".join(rest[1:])
    host = host.strip().strip("[]")
    if not host or len(host) > 253:
        return None
    if not re.fullmatch(r"[A-Za-z0-9._-]+", host) and not re.fullmatch(r"[0-9A-Fa-f:.]+", host):
        return None
    if not 0 < port < 65536:
        return None
    if len(user) > 200 or len(password) > 200 or any(c.isspace() for c in user + password):
        return None
    return kind, host.lower(), port, user, password


def parse_proxies(text):
    """Parse a whole proxy.txt. Returns (rows, errors) where errors are (line, reason).

    A line may carry a name before the address, "acc01|socks5://host:port", so a
    session file can be paired with its own proxy. The name is cut off at the
    first "|", which never appears inside a proxy URL, so a password keeps its
    punctuation.
    """
    if not isinstance(text, str):
        return [], []
    rows, errors, seen = [], [], set()
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")[:PROXY_LIMIT]
    for number, line in enumerate(lines, 1):
        label = line.strip()
        if not label or label.startswith("#"):
            continue
        name = ""
        head, bar, rest = label.partition("|")
        if bar and head and "://" not in head and not head.startswith("/"):
            name, label = head.strip()[:40], rest.strip()
            if not label:
                errors.append((number, "Dòng proxy chỉ có tên, thiếu địa chỉ."))
                continue
        row = parse_proxy(label)
        if not row:
            errors.append((number, "Không đọc được địa chỉ proxy."))
            continue
        key = row[:4]
        if key in seen:
            continue
        seen.add(key)
        # The shape travels with the row so an export hands the file back in the
        # form it arrived in.
        rows.append(row + (name, proxy_shape(label)))
    if len(errors) > 200:
        errors = errors[:200]
    return rows, errors


def proxy_shape(line):
    """The shape one proxy.txt line was written in, so the export can echo it.

    Sellers ship both "socks5://user:pass@host:port" and "host:port:user:pass",
    and a file that comes back in a different shape from the one it went in is
    a file the user has to edit by hand before using it again.
    """
    text = (line or "").strip()
    if not text:
        return ""
    head, bar, tail = text.partition("://")
    has_scheme = bool(bar) and " " not in head
    if not has_scheme:
        tail = text
    if "@" in tail:
        userinfo, _ = tail.rsplit("@", 1)
        user, colon, password = userinfo.partition(":")
        if colon and password:
            return "url" if has_scheme else "url-bare"
        return "user-url" if has_scheme else "user-bare"
    if not has_scheme:
        parts = tail.split(":")
        if len(parts) >= 4:
            return "bare"
        if len(parts) == 3:
            return "bare-user"
    return "url"


def proxy_line(shape, kind, host, port, user, password):
    """Write one proxy back in the shape its file used.

    The bare "host:port:user:pass" form keeps its punctuation as typed (a
    password there may hold a colon), while a URL form is percent-encoded so a
    password with "@" or "/" still reads as one address.
    """
    if not user:
        return f"{kind}://{host}:{port}"
    if shape in ("bare", "bare-user"):
        if not password:
            return f"{host}:{port}:{user}"
        return f"{host}:{port}:{user}:{password}"
    if shape == "url-bare":
        return f"{quote(user, safe='')}" + (f":{quote(password, safe='')}" if password else "") \
               + f"@{host}:{port}"
    if shape == "user-bare":
        return f"{user}@{host}:{port}"
    if shape == "user-url":
        return f"{kind}://{user}@{host}:{port}"
    who = quote(user, safe="")
    if password:
        who += ":" + quote(password, safe="")
    return f"{kind}://{who}@{host}:{port}"


def proxy_tuple(row):
    """A Telethon proxy dict for one stored proxy row."""
    return {"proxy_type": row["kind"], "addr": row["host"], "port": int(row["port"]),
            "username": row["user"] or None, "password": _proxy_secret(row) or None,
            "rdns": True}


def _proxy_secret(row):
    """The stored password, encrypted with DPAPI on Windows like app.cfg."""
    secret = row.get("secret") or ""
    if not secret:
        return ""
    if os.name == "nt":
        try:
            from vault import crypt
            return crypt(base64.b64decode(secret), False).decode("utf-8", "replace")
        except Exception:
            return ""
    return secret


def _proxy_lost(row):
    """True when a password is stored but this Windows account cannot open it.

    DPAPI keys belong to the Windows user profile, so a reinstall (or a
    restored profile) leaves every proxy password behind a key that no longer
    exists. The blob is still in the database, which made the old code send an
    empty password and get "No acceptable authentication methods were offered"
    back from the proxy: a message that looks like a network fault, not like
    something the user can fix by re-importing the file.
    """
    return bool((row or {}).get("secret")) and not _proxy_secret(row)


def _secrets_lost(rows):
    """Whether the pool's passwords are unreadable. One sample answers for all.

    DPAPI keys are per Windows user, not per blob, so the first stored password
    decides: if it opens, every password stored the same way opens too.
    """
    for row in rows:
        if row.get("secret"):
            return _proxy_lost(row)
    return False


def _proxy_hide(secret):
    if not secret:
        return ""
    if os.name == "nt":
        try:
            from vault import crypt
            return base64.b64encode(crypt(secret.encode("utf-8"), True)).decode("ascii")
        except Exception:
            return ""
    return secret


def proxy_label(row):
    """A password-free name for the screen: socks5://host:port."""
    return f'{row["kind"]}://{row["host"]}:{row["port"]}'


def _read_http(sock):
    head = b""
    while b"\r\n\r\n" not in head and len(head) < 8192:
        chunk = sock.recv(4096)
        if not chunk:
            break
        head += chunk
    return head


def _tls_context():
    """The trust store, parsed once and reused by every proxy check.

    `ssl.create_default_context()` reads and parses the whole system trust store.
    That measured 76 ms here, so a sweep of fifteen thousand proxies spent
    nineteen minutes rebuilding an identical object. Nothing about it is
    per-proxy: the endpoints are fixed, so one context serves the process.
    """
    global _TLS_CONTEXT
    if _TLS_CONTEXT is None:
        _TLS_CONTEXT = ssl.create_default_context()
    return _TLS_CONTEXT


def _proxy_https(sock, name, path, timeout):
    """Speak TLS+HTTP over an already-connected proxy socket (blocking call).

    python-socks hands back a non-blocking socket tied to the event loop, so it
    is switched to blocking-with-timeout before the TLS handshake runs in a
    worker thread.
    """
    sock.settimeout(timeout)
    context = _tls_context()
    tls = context.wrap_socket(sock, server_hostname=name)
    try:
        tls.settimeout(timeout)
        tls.sendall(f"GET {path} HTTP/1.1\r\nHost: {name}\r\n"
                    "User-Agent: DEXTER-proxy-check\r\nConnection: close\r\n\r\n"
                    .encode("ascii"))
        return _read_http(tls)
    finally:
        with suppress(Exception):
            tls.close()


def _proxy_plain(sock, name, path, timeout):
    sock.settimeout(timeout)
    sock.sendall(f"GET {path} HTTP/1.1\r\nHost: {name}\r\n"
                 "User-Agent: DEXTER-proxy-check\r\nConnection: close\r\n\r\n"
                 .encode("ascii"))
    return _read_http(sock)


async def _proxy_live(row, password, timeout=PROXY_TIMEOUT):
    """Open one connection through a proxy without touching Telegram.

    Returns (milliseconds, exit_ip). Raises ValueError with a short reason when
    the proxy refuses, so the caller can mark it dead. The first echo endpoint
    is TLS, which proves the proxy carries a real HTTPS session, not just a TCP
    handshake; the plain HTTP endpoint is the fallback.
    """
    from python_socks import ProxyError, ProxyConnectionError, ProxyTimeoutError
    from python_socks.async_.asyncio import Proxy
    from python_socks import ProxyType
    proto = {"socks5": ProxyType.SOCKS5, "socks4": ProxyType.SOCKS4,
             "http": ProxyType.HTTP}[row["kind"]]
    started = time.monotonic()
    for host, port, name, path, tls in PROXY_ECHO:
        proxy = Proxy.create(proxy_type=proto, host=str(row["host"]), port=int(row["port"]),
                             username=str(row["user"] or "") or None,
                             password=password or None)
        sock = None
        try:
            sock = await proxy.connect(dest_host=host, dest_port=port, timeout=timeout)
            talk = _proxy_https if tls else _proxy_plain
            head = await asyncio.wait_for(asyncio.to_thread(talk, sock, name, path, timeout),
                                          timeout + 2)
            elapsed = int((time.monotonic() - started) * 1000)
            if head.startswith(b"HTTP/") and b" 200" in head.split(b"\r\n", 1)[0]:
                body = head.split(b"\r\n\r\n", 1)[1].decode("ascii", "ignore")
                found = re.search(r"ip=([0-9a-fA-F:.]+)", body)
                # The trace body also carries loc=VN: the country the exit IP
                # was assigned in, which is what a user means by a proxy region.
                where = re.search(r"^loc=([A-Za-z]{2})$", body, re.M)
                return elapsed, (found[1] if found else ""), (where[1] if where else "")
            raise ValueError("Proxy trả lời lỗi từ web.")
        except (ProxyError, ProxyConnectionError, ProxyTimeoutError, OSError,
                ssl.SSLError, asyncio.TimeoutError) as exc:
            if (host, port) == PROXY_ECHO[-1]:
                raise ValueError(_proxy_reason(exc, row))
        finally:
            if sock is not None:
                with suppress(Exception):
                    sock.close()
    raise ValueError("Không kết nối được.")


def _proxy_failure(exc):
    """The proxy client's own errors, as opposed to Telegram's answers."""
    try:
        from python_socks import ProxyError, ProxyConnectionError, ProxyTimeoutError
    except Exception:  # a build without python-socks reports through OSError
        return False
    return isinstance(exc, (ProxyError, ProxyConnectionError, ProxyTimeoutError))


def _proxy_reason(exc, row=None):
    text = str(exc).strip().lower()
    if "auth" in text or "credentials" in text or "407" in text or "401" in text:
        if _proxy_lost(row):
            # Naming the cause matters here: the proxy is fine, the saved
            # password is gone, and only a re-import repairs it.
            return ("Mật khẩu proxy lưu trên máy không đọc được nữa (do cài lại "
                    "Windows). Nhập lại tệp proxy.txt để lưu mật khẩu mới.")
        return "Sai tài khoản hoặc mật khẩu."
    if "refused" in text or "unreachable" in text or "reset" in text:
        return "Proxy từ chối kết nối."
    if "timeout" in text or isinstance(exc, asyncio.TimeoutError):
        return "Quá thời gian phản hồi."
    return (str(exc).strip() or type(exc).__name__)[:120]



GROUP_HOSTS = ("t.me", "telegram.me", "telegram.dog")
# Telegram usernames are 4-32 chars (the service floor is 5, but a short name
# costs nothing here: Telegram rejects it with a clear error at send time).
POST_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{3,31}")
USERNAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{3,31}")
# Invite hashes are case-sensitive, so they are never lowercased.
INVITE = re.compile(r"[A-Za-z0-9_-]{8,64}")
# t.me paths that are website features, not chats: a paste of one of these is a
# mistake worth flagging instead of sending to a group called "share".
RESERVED_PATHS = frozenset({"addstickers", "share", "proxy", "socks", "login",
                            "setlanguage", "confirmphone", "invoice", "contact"})


class ForwardSkip(Exception):
    """One group that cannot take the post. The run records it and moves on."""


def _tme_path(text):
    """The part of a t.me link after the host, lowercased, query and slash gone.

    Pasting the same group as "https://t.me/Team/", "t.me/team?single" and
    "@team" must reach one chat, otherwise one round sends twice to one group.
    """
    raw = str(text or "").strip().strip("<\"'")
    if raw.startswith("@"):
        return raw[1:]
    scheme = re.match(r"^([a-zA-Z][a-zA-Z0-9+.-]*)://", raw)
    if scheme and scheme.group(1).lower() not in ("http", "https"):
        # Only real web links: "ftp://t.me/x" is a paste error, not a group.
        return ""
    raw = re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", "", raw)
    raw = re.sub(r"^www\.", "", raw, flags=re.I)
    host, _, rest = raw.partition("/")
    if host.lower().split(":")[0] not in GROUP_HOSTS:
        return ""
    rest = rest.split("?", 1)[0].split("#", 1)[0].strip("/")
    return rest


def _tg_deeplink(raw):
    """tg://resolve?domain=name or tg://join?invite=hash, as (kind, value)."""
    head, _, query = raw[4:].partition("?")
    params = {}
    for item in query.split("&"):
        key, sep, value = item.partition("=")
        if sep:
            params[key.lower()] = value
    head = head.strip("/").lower()
    if head in ("", "resolve"):
        name = params.get("domain", "")
        return ("username", name.lower()) if USERNAME.fullmatch(name) else ("", "")
    if head == "join":
        code = params.get("invite", "")
        return ("invite", code) if INVITE.fullmatch(code) else ("", "")
    return ("", "")


def _resolve_link(text):
    """Every accepted way to paste one group, as (kind, value).

    kind is "username", "id" or "invite"; ("", "") means the line is not a
    group link. Invite hashes keep their case, usernames are lowercased.
    """
    raw = str(text or "").strip().strip("<\"'")
    if not raw:
        return ("", "")
    if raw.lower().startswith("tg://"):
        return _tg_deeplink(raw[:512])
    if raw.startswith("@"):
        name = raw[1:].strip()
        return ("username", name.lower()) if USERNAME.fullmatch(name) else ("", "")
    path = _tme_path(raw)
    parts = [p for p in path.split("/") if p]
    if not parts:
        return ("", "")
    head, low = parts[0], parts[0].lower()
    if low == "s" and len(parts) >= 2 and USERNAME.fullmatch(parts[1]):
        # t.me/s/<name> is the public web preview of the same channel.
        return ("username", parts[1].lower())
    if low == "c" and len(parts) >= 2 and parts[1].isdigit():
        return ("id", parts[1])
    if low == "joinchat" and len(parts) >= 2 and INVITE.fullmatch(parts[1]):
        return ("invite", parts[1])
    if head.startswith("+") and INVITE.fullmatch(head[1:]):
        return ("invite", head[1:])
    if low in RESERVED_PATHS or low.isdigit():
        return ("", "")
    if USERNAME.fullmatch(head):
        # t.me/<name>, t.me/<name>/<msg> and forum topic links
        # t.me/<name>/<topic>/<msg> all name the same group.
        return ("username", low)
    return ("", "")


def _group_arg(data):
    """The account group a list request is filtered by, or 0 for every group.

    The panel sends the group id it picked; anything that is not a positive
    integer means "no group filter" rather than an error, so a stale page
    keeps showing the plain list.
    """
    gid = data.get("group") if isinstance(data, dict) else 0
    return gid if type(gid) is int and gid > 0 else 0


def _forward_span(seconds):
    """Vietnamese length for a FloodWait notice: "8 giờ 33 phút", "11 phút 54 giây"."""
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} giờ {minutes} phút" if minutes else f"{hours} giờ"
    if minutes:
        return f"{minutes} phút {secs} giây" if secs else f"{minutes} phút"
    return f"{secs} giây"


def _forward_flood_reason(seconds):
    """The one wording for a FloodWait hold, built from the live remaining."""
    return (f"Telegram yêu cầu đợi {_forward_span(seconds)}. "
            "Cụm tự chạy tiếp khi hết đợi.")


_LOG_URL = re.compile(r"https?://\S+", re.I)
_LOG_TME = re.compile(r"\bt\.me/\S*", re.I)
_LOG_MENTION = re.compile(r"@\w+")
_LOG_TOKEN = re.compile(r"\btoken\s*[=:]\s*\S+", re.I)
_LOG_HEX = re.compile(r"\b[0-9a-f]{16,}\b", re.I)


def _log_text(message):
    """One log line with no link, username or secret left in it.

    The log is read on screen and exported to a text file, so the message has
    to stand on its own: links, mentions, tokens and long hex strings are
    removed before the row is stored, and the rest is cut to one short line.
    """
    text = " ".join(str(message or "").split())
    for pattern in (_LOG_URL, _LOG_TME, _LOG_MENTION, _LOG_TOKEN, _LOG_HEX):
        text = pattern.sub("", text)
    return " ".join(text.split())[:300].strip()


def _group_key(text):
    """Identity of one group: "username:x", "id:n" or "invite:hash"."""
    kind, value = _resolve_link(text)
    return f"{kind}:{value}" if kind else ""


def _post_link(text):
    """Normalised https://t.me/<channel>/<message>, or "" when it is not a post."""
    path = _tme_path(text)
    parts = [p for p in path.split("/") if p]
    if parts and parts[0].lower() == "s":
        parts = parts[1:]
    if len(parts) != 2 or not parts[1].isdigit() or len(parts[1]) > 12:
        return ""
    if not POST_NAME.fullmatch(parts[0]):
        return ""
    return f"https://t.me/{parts[0]}/{int(parts[1])}"


def _forward_transient(exc):
    """True when a send failed on the network rather than on the group itself."""
    if isinstance(exc, (OSError, asyncio.TimeoutError, errors.TimedOutError)):
        return True
    # Telethon failing to read a reply ("Could not find a matching Constructor
    # ID") says nothing about the group: the same send may well work next time.
    from telethon.errors.common import TypeNotFoundError
    if isinstance(exc, TypeNotFoundError):
        return True
    return isinstance(exc, errors.ServerError)


def _post_error(exc):
    """A short Vietnamese reason for one failed send."""
    text = _probe_text(exc).lower()
    # A wait is the one case where the number belongs in the line: a card that
    # says only "restricted" leaves the user with no idea whether to retry now.
    wait = getattr(exc, "seconds", 0) if isinstance(exc, errors.FloodError) else 0
    if wait:
        return f"Nhóm đang hạn chế gửi tin, chờ {int(wait)} giây."
    if isinstance(exc, (errors.ChatRestrictedError, errors.FloodError)):
        return "Nhóm đang hạn chế gửi tin."
    code = text.upper()
    if isinstance(exc, (errors.ChatSendMediaForbiddenError, errors.ChatSendGifsForbiddenError,
                        errors.ChatSendStickersForbiddenError, errors.ChatSendPollForbiddenError)):
        return "Nhóm không cho gửi ảnh hoặc tệp: chỉ gửi được chữ."
    # Newer Telegram layers name codes this Telethon has no class for: the
    # answer arrives as a generic ForbiddenError whose text still carries the
    # code (CHAT_SEND_PHOTOS_FORBIDDEN, ...). The card must not show it raw.
    if "CHAT_SEND_" in code and "FORBIDDEN" in code:
        return "Nhóm không cho gửi ảnh hoặc tệp: chỉ gửi được chữ."
    if isinstance(exc, errors.MessageTooLongError):
        return "Bài đăng dài quá giới hạn của Telegram."
    if isinstance(exc, errors.ChatForwardsRestrictedError):
        return "Nhóm này không cho chuyển tiếp."
    if isinstance(exc, errors.ChatWriteForbiddenError):
        return "Không có quyền gửi tin trong nhóm."
    if isinstance(exc, errors.ChatAdminRequiredError):
        return "Cần quyền quản trị để gửi."
    if isinstance(exc, errors.ChannelPrivateError):
        return "Nhóm riêng tư hoặc đã rời nhóm."
    if isinstance(exc, errors.UserNotParticipantError):
        return "Tài khoản chưa tham gia nhóm."
    if isinstance(exc, errors.UsernameNotOccupiedError) or (
            isinstance(exc, ValueError) and ("could not find the input entity" in text
                                             or "cannot find any entity" in text
                                             or "no user has" in text)):
        return "Không tìm thấy nhóm theo link này."
    if isinstance(exc, errors.ChannelInvalidError):
        return "Link nhóm không hợp lệ."
    if isinstance(exc, errors.ChatForbiddenError):
        return "Không truy cập được nhóm."
    if isinstance(exc, asyncio.TimeoutError) or "timeout" in text:
        return "Hết thời gian chờ Telegram."
    if isinstance(exc, (OSError, errors.TimedOutError)):
        return "Mất kết nối tới Telegram."
    return f"{type(exc).__name__}: {_probe_text(exc)}"[:120]


def _post_parts(link):
    """("channel", post id) for one post link, or None when it is not a post."""
    post = _post_link(link)
    if not post:
        return None
    name, number = post.rsplit("/", 2)[-2:]
    try:
        return name, int(number)
    except ValueError:
        return None


def _probe_text(exc):
    """Short, stable English text saved beside a health verdict."""
    return (str(exc).strip() or type(exc).__name__)[:150]


def _read_spambot(text):
    """Map a @SpamBot answer to a verdict plus a short Vietnamese reason.

    A clean account gets "Good news, no limits are currently applied to your
    account. You're free as a bird!". A limited one gets a notice such as
    "Unfortunately, some Telegram features are unavailable...". A blocked one
    gets "Your account was blocked for violations of the Telegram Terms of
    Service". The panel shows one short line per verdict, never the bot's whole
    English paragraph, so the reason is written here instead of copied.
    """
    flat = " ".join(text.split())
    low = flat.lower()
    if any(marker in low for marker in SPAMBOT_CLEAN):
        return "ok", "", 0
    if "blocked for violations" in low or "terms of service" in low:
        return "blocked", "Tạm khoá do vi phạm điều khoản Telegram.", 0
    if "unfortunately" in low or "limited" in low or "restriction" in low:
        return "limited", "Tạm khoá: bị hạn chế gửi tin.", 0
    return "unknown", "Chưa rõ: @SpamBot trả lời khác thường.", 0


def judge_probe(error=None, wait=None, restricted=None, unregistered=None, banned=None):
    """Turn what Telegram answered into one health verdict.

    healthy:  get_me returned the account and nothing complained.
    limited:  FloodWait on this particular account: it must wait N seconds.
    spam:     Telegram says this account cannot write (PeerFlood / TooManyRequests
              / ChatWriteForbidden / ChatForbidden / UserBannedInChannel).
    restricted: Telegram says the account itself is limited (e.g. TakeoutRequired
              or a per-account write ban). Distinct from a dead account.
    banned:   the account was blocked by Telegram.
    deleted:  the account was deleted.
    revoked:  the session key no longer exists, sign in again.
    """
    if unregistered:
        return "revoked", _probe_text(unregistered), 0
    if banned:
        return "banned", _probe_text(banned), 0
    if restricted:
        return "restricted", _probe_text(restricted), 0
    if error:
        return "error", _probe_text(error), 0
    if wait:
        return "limited", f"FloodWait {int(wait)}s", int(wait)
    return "ok", "", 0


class _IgnoredUpdates(asyncio.Queue):
    """An event queue that retains nothing, even before connect() returns."""

    def put_nowait(self, item):
        # The sender resolves RPC futures separately. This is only the copy
        # for event handlers, including any unsolicited channel traffic.
        return None


class _DesktopConnection(ConnectionTcpFull):
    """Run TCP-full I/O directly in Telethon's sender and receiver tasks.

    In 1.42 the two extra transport tasks can race a redial on EOF. Their
    queues also survive reconnect, including already packed, expired RPCs.
    Keep the library's proxy setup and packet codec, with only the sender's
    request queue so cancellations still work while drain() is blocked.
    """

    async def connect(self, timeout=None, ssl=None):
        try:
            await self._connect(timeout=timeout, ssl=ssl)
        except BaseException:
            # _connect creates the writer before its first drain.
            await self.disconnect()
            raise
        self._connected = True

    async def send(self, data):
        if not self._connected:
            raise ConnectionError("Not connected")
        self._send(data)
        await self._writer.drain()

    async def recv(self):
        while self._connected:
            data = await self._recv()
            if data:
                return data
        raise ConnectionError("Not connected")

    async def disconnect(self):
        self._connected = False
        writer = self._writer
        if writer is None:
            return
        try:
            writer.close()
            await asyncio.wait_for(writer.wait_closed(), timeout=10)
        except (TimeoutError, OSError):
            writer.transport.abort()
        finally:
            self._reader = self._writer = self._codec = None


class _DesktopClient(TelegramClient):
    """Keep QR events during login, then use just RPC replies and keepalives.

    In Telethon 1.42 receive_updates=False suppresses pushes from Telegram,
    but the default update loop still asks for history after 900 s of silence.
    The sender can receive large updates before the loop starts or during
    reconnects. Discard event copies at the sender in RPC mode so a slow
    consumer or a missing listener cannot create a backlog.
    """
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("connection", _DesktopConnection)
        super().__init__(*args, **kwargs)
        # The 1.42 sender normally launches _reconnect without retaining the
        # task. Keep ownership local to this client; a late dial must not
        # reopen the old session after its replacement has started.
        self._redial = None
        self._subscription = None
        self._closing = False
        self._sender._start_reconnect = self._start_reconnect
        self._dial = self._sender._connect
        self._sender._connect = self._connect_sender
        if self._no_updates:
            self._set_event_queue(False)

    async def connect(self):
        try:
            await super().connect()
        except BaseException:
            # The sender is already "connected" while GetConfig is in flight.
            # If initialization fails, the next connect() would return early
            # without a keepalive. Drain the transport, keeping the session for
            # the caller's normal retry or final close.
            await _finish_close(self._disconnect())
            raise

    def _start_reconnect(self, error):
        sender = self._sender
        if self._closing or not sender.is_connected() or (self._redial and not self._redial.done()):
            return
        sender._reconnecting = True
        self._redial = self.loop.create_task(sender._reconnect(error))

    async def _connect_sender(self):
        if self._closing:
            raise asyncio.CancelledError
        await self._dial()
        # 1.42 will now requeue everything still pending. No new sender loop
        # can run until we yield, including for a request abandoned mid-dial.
        self._discard_cancelled(self._sender)

    @staticmethod
    def _discard_cancelled(sender):
        # A cancelled RPC future otherwise stays in the sender until a reply
        # arrives, and is sent again on every reconnect (even after timeout).
        for msg_id, state in tuple(sender._pending_state.items()):
            if state.future.cancelled():
                del sender._pending_state[msg_id]
        queued = sender._send_queue._deque
        for _ in range(len(queued)):
            state = queued.popleft()
            if not state.future.cancelled():
                queued.append(state)

    async def _call(self, sender, *args, **kwargs):
        try:
            return await super()._call(sender, *args, **kwargs)
        except asyncio.CancelledError:
            self._discard_cancelled(sender)
            raise

    async def _handle_auto_reconnect(self):
        # Telethon uses get_me() to resume receiving updates. During QR login
        # the sender already retries an unanswered request on the next dial.
        if self._no_updates or self._closing or self._subscription or not self.is_connected():
            return
        self._subscription = asyncio.current_task()
        try:
            await super()._handle_auto_reconnect()
        finally:
            self._subscription = None

    async def _stop_subscription(self):
        task = self._subscription
        if task and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _disconnect(self):
        self._closing = True
        try:
            await self._stop_subscription()
            task = self._redial
            if task and not task.done():
                # _reconnecting is true while Telethon closes the old writer.
                # Let that finish: _connect_sender blocks the subsequent dial.
                # Once dialing, stop it immediately. A failed retry can also be
                # finishing its own disconnect, with is_connected() false.
                if not self._sender._reconnecting and self.is_connected():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            self._redial = None
            await super()._disconnect()
            # Telethon cancels requests in flight, but leaves the packer's
            # unsent requests and the ping marker for the next connection.
            queued = self._sender._send_queue._deque
            while queued:
                queued.popleft().future.cancel()
            self._sender._ping = None
        finally:
            self._closing = False

    def _set_event_queue(self, enabled):
        # Telethon 1.42 passes the same queue to the sender on construction.
        # Swapping both references also releases any queued login events.
        queue = asyncio.Queue() if enabled else _IgnoredUpdates()
        self._updates_queue = self._sender._updates_queue = queue

    async def _update_loop(self):
        if not self._no_updates:
            return await super()._update_loop()

    async def set_receive_updates(self, receive_updates):
        changed = self._no_updates == receive_updates
        if changed:
            self._set_event_queue(receive_updates)
        await super().set_receive_updates(receive_updates)
        if not receive_updates:
            await self._stop_subscription()
        task = self._updates_handle
        if changed and task and self.is_connected():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if self.is_connected() and self._updates_handle is task:
                self._updates_handle = self.loop.create_task(self._update_loop())


async def _close_client(client):
    await _finish_close(client.disconnect())


async def _finish_close(disconnect):
    # Telethon shields its close task and allows a writer up to 10 seconds.
    # An 8-second wait_for (or a stop mid-retry) would release the slot and
    # remove its SQLite file while that task was still using it.
    closing = asyncio.ensure_future(disconnect)
    try:
        await asyncio.shield(closing)
    except asyncio.CancelledError:
        await asyncio.gather(closing, return_exceptions=True)
        raise


class Backend:
    def __init__(self, folder, factory=_DesktopClient):
        self.registry=Registry(folder)
        self.folder=folder
        self.factory=factory
        self.clients={}
        self.tasks={}
        # Every message in notice says which tab caused it, so a finished
        # action does not reappear on an unrelated tab. Each setter names its
        # own tab right next to the text it writes.
        self.notice=""
        self.notice_tab=""
        # One interactive login at a time, but an import batch runs many files
        # at once, so each file keeps its own tiny job record here.
        self.job=None
        self._jobs={}
        # A file may be in the middle of an import or a confirmed deletion.
        # Reserve the slot across awaits, even before an account task exists.
        self.reserved=set()
        self._writing_keys=set()
        self.prompt=None
        self.answer=None
        self.bulk=None
        self.last_result={}
        # After a health check an imported account is closed unless the user
        # asked to keep the accounts running. The panel sends the choice with
        # every chunk, and it is remembered in the settings table.
        stored=self.registry.setting("import_close","")
        # Whether the user ever made a choice. The panel starts with the box
        # ticked, but a stored "keep running" must survive a restart.
        self.import_close_set=stored in ("0","1")
        self.import_close=stored=="1"
        # One entry per file that arrived with an explicit choice. A file with
        # no entry (a session dropped in by hand) follows the current setting.
        self.import_choice={}
        self.imports=None
        # A large import runs in the background: files are queued here, opened
        # at a bounded width, and the panel polls the progress.
        self.import_task=None
        self.import_queue=deque()
        self.import_more=True
        self.import_results={}
        self.import_next=0
        # One optional group per import run; every account that imports
        # successfully in this run joins it (chosen in the panel's form).
        self.import_group=0
        self.bulk_task=None
        self.proxy_task=None
        self.proxy_job=None
        # Several forward clusters may run at once. Each one is a row in
        # forward_clusters plus its own queue rows and its own task here.
        self.forward_runs={}
        self.forward_tasks={}
        self._forward_totals={}
        self._forward_revisions={}
        # A stopped or removed run can still be releasing its socket. Keep it
        # reachable until it finishes, even when its session id is reused.
        self._forward_jobs={}  # task -> slot, including replaced and draining runs
        self._forward_locks=WeakValueDictionary()
        self.config=read_config(folder/"app.cfg")
        self.workers=resolve_workers(read_workers(folder/"app.cfg"))
        # How many @SpamBot asks may be in flight follows the measured worker
        # count, so a rebuild is not needed to raise it after measuring.
        self.spambot_lock=asyncio.Semaphore(max(1, self.worker("spambot")))
        self.private={}
        self.db=self.registry.db
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS paused(slot INTEGER PRIMARY KEY)")
            # The forward queue only lives while a run is going or paused: a
            # finished round is deleted and rebuilt, so nothing piles up.
            self.db.execute("CREATE TABLE IF NOT EXISTS forward_group(round INTEGER NOT NULL,"
                            " key TEXT NOT NULL, link TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',"
                            " state TEXT NOT NULL DEFAULT 'pending', note TEXT NOT NULL DEFAULT '',"
                            " at INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(round,key))")
            # A cluster is the job: one post and one group list. The accounts
            # that send it are sessions, so five accounts on the same 30 groups
            # are one card with five independent runs inside it.
            self.db.execute("CREATE TABLE IF NOT EXISTS forward_clusters("
                            " id INTEGER PRIMARY KEY, link TEXT NOT NULL,"
                            " created INTEGER NOT NULL DEFAULT 0)")
            self.db.execute("CREATE TABLE IF NOT EXISTS forward_sessions("
                            " id INTEGER PRIMARY KEY, cluster INTEGER NOT NULL,"
                            " slot INTEGER NOT NULL UNIQUE, round INTEGER NOT NULL,"
                            " phase TEXT NOT NULL DEFAULT 'ready',"
                            " reason TEXT NOT NULL DEFAULT '')")
            # The web "Nhật ký hệ thống" page only presents these rows; the
            # backend decides what is worth remembering.
            self.db.execute("CREATE TABLE IF NOT EXISTS system_log("
                            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                            " at INTEGER NOT NULL,"
                            " level TEXT NOT NULL DEFAULT 'info',"
                            " area TEXT NOT NULL DEFAULT 'system',"
                            " message TEXT NOT NULL DEFAULT '')")
            # The old shape kept one account per cluster row. Its progress is
            # thrown away on purpose (the user's call): a cluster was never a
            # job, so there is nothing to carry into a session.
            if any(row[1] == "slot" for row in
                   self.db.execute("PRAGMA table_info(forward_clusters)")):
                self.db.execute("DELETE FROM forward_group")
                self.db.execute("DROP TABLE forward_clusters")
                self.db.execute("CREATE TABLE forward_clusters("
                                " id INTEGER PRIMARY KEY, link TEXT NOT NULL,"
                                " created INTEGER NOT NULL DEFAULT 0)")
        self.log_event("system", f"DEXTER khởi động, phiên bản {VERSION}.")
        # Only accounts that actually own a config file can contribute one. Asking
        # every stored slot meant one disk open per account at launch (about four
        # seconds on a full 50,000-account shelf) to learn that almost all of them
        # have none. One directory listing answers the same question.
        configs = set()
        with suppress(OSError):
            with os.scandir(self.folder) as listing:
                for entry in listing:
                    name = entry.name
                    if not name.startswith("config-"):
                        continue
                    digits = name[7:]
                    if digits.isdigit() and entry.is_dir():
                        configs.add(int(digits))
        for row in self.registry.rows():
            n = row["slot"]
            if n not in configs:
                continue
            cfg = read_config(self.private_path(n))
            if cfg:
                self.private[n] = cfg
        if not self.config and len(set(self.private.values())) == 1:
            # All prior saved API settings are identical. Use them for new sessions too.
            self.config = next(iter(self.private.values()))
            write_config(self.folder/"app.cfg", self.config, self.workers)

    def private_path(self,n):
        return self.folder/f"config-{n}"/"app.cfg"

    def worker(self,name):
        """How many workers this queue may run; always a usable number."""
        return self.workers.get(name) or WORKER_DEFAULTS.get(name, 1)

    def credentials(self,n):
        return self.private.get(n) or self.config

    def paused(self):
        return {r[0] for r in self.db.execute("SELECT slot FROM paused")}

    def pause(self,n,value):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO paused VALUES (?)" if value else
                            "DELETE FROM paused WHERE slot=?",(n,))

    # --- forward: clusters and sessions -----------------------------------
    # A cluster is the job: one post and one group list. The accounts that send
    # it are sessions. Each session owns its own round, queue, countdown and
    # hold, so one account's FloodWait, dead socket or ban never touches its
    # siblings; the cluster is only what the panel shows as one card.

    def forward_clusters(self):
        rows = self.db.execute("SELECT id FROM forward_clusters ORDER BY id").fetchall()
        return [row[0] for row in rows]

    def forward_sessions(self, cid):
        rows = self.db.execute("SELECT id,cluster,slot,round,phase,reason"
                               " FROM forward_sessions WHERE cluster=? ORDER BY id",
                               (cid,)).fetchall()
        return [{"id": r[0], "cluster": r[1], "slot": r[2], "round": r[3],
                 "phase": r[4], "reason": r[5]} for r in rows]

    def forward_session(self, sid):
        row = self.db.execute("SELECT id,cluster,slot,round,phase,reason"
                              " FROM forward_sessions WHERE id=?", (sid,)).fetchone()
        if not row:
            raise Problem("Phiên chuyển tiếp không còn tồn tại.")
        return {"id": row[0], "cluster": row[1], "slot": row[2], "round": row[3],
                "phase": row[4], "reason": row[5]}

    def _forward_counts(self, round_no):
        """Cache only counters for live rounds. A mark invalidates one round."""
        if round_no not in self._forward_totals:
            self._forward_totals[round_no] = self.db.execute(
                "SELECT COUNT(*) AS total, COUNT(*) FILTER(WHERE state='sent') AS done,"
                " COUNT(*) FILTER(WHERE state='pending') AS pending,"
                " COUNT(*) FILTER(WHERE state='skipped') AS skipped,"
                " COUNT(*) FILTER(WHERE note<>'') AS noted"
                " FROM forward_group WHERE round=?", (round_no,)).fetchone()
        return self._forward_totals[round_no]

    def _forward_session_view(self, session, detail=None):
        """One session as the panel reads it: its own numbers, never shared."""
        state = self.forward_runs.get(session["id"]) or {}
        counts = self._forward_counts(session["round"])
        hold = state.get("hold", "")
        next_in = int(state.get("next_in", 0) or 0)
        if "deadline" in state:
            next_in = max(0, math.ceil(state["deadline"] - time.monotonic()))
        if hold == "source":
            reason = f"{state['reason']} Tự thử lại sau {_forward_span(next_in)}."
        elif hold:
            # Built from the live remaining seconds, so the sentence and the
            # countdown on screen always come from the same number.
            reason = _forward_flood_reason(next_in)
        else:
            reason = state.get("reason") or session["reason"] or ""
        view = {"id": session["id"], "cluster": session["cluster"],
                "slot": session["slot"], "round": session["round"],
                "phase": state.get("phase") or session["phase"] or "ready",
                "running": bool(state.get("running")),
                "hold": hold, "reason": reason, "next_in": next_in,
                "done": counts["done"], "pending": counts["pending"],
                "skipped": counts["skipped"], "total": counts["total"]}
        # Missing items means the queue has not been fetched; [] is a real
        # empty queue. None keeps the full response for existing callers.
        if detail is None or detail == session["id"]:
            view["items"] = self.forward_rows(session["round"])
        return view

    def _forward_revision(self, cid):
        """A panel's edit belongs to this exact roster and saved list.

        SQLite may reuse both ids in the same second. Issue a new revision
        after edits, membership changes or a process restart. Progress and
        ordinary round changes leave an open editor valid.
        """
        if cid not in self._forward_revisions:
            self._forward_revisions[cid] = secrets.token_hex(12)
        return self._forward_revisions[cid]

    def forward_cluster(self, cid, detail=None):
        row = self.db.execute("SELECT id,link,created FROM forward_clusters"
                              " WHERE id=?", (cid,)).fetchone()
        if not row:
            raise Problem("Cụm chuyển tiếp không còn tồn tại.")
        sessions = [self._forward_session_view(s, detail) for s in self.forward_sessions(cid)]
        done = sum(s["done"] for s in sessions)
        pending = sum(s["pending"] for s in sessions)
        skipped = sum(s["skipped"] for s in sessions)
        total = sum(s["total"] for s in sessions)
        running = any(s["running"] for s in sessions)
        if running:
            phase = "running"
        elif any(s["phase"] == "paused" for s in sessions):
            phase = "paused"
        elif sessions:
            phase = "ready" if row[1] else "idle"
        else:
            phase = "idle"
        # Cluster facts only: no single session's hold, reason, countdown or
        # items leak onto the card. Details live in sessions[].
        card = {"id": row[0], "link": row[1], "created": row[2],
                "phase": phase, "running": running,
                "done": done, "pending": pending, "skipped": skipped,
                "total": total,
                "percent": round(100 * done / total) if total else 0,
                "sessions": sessions,
                "count": len(sessions),
                "sending": sum(1 for s in sessions if s["running"] and not s["hold"]),
                "holding": sum(1 for s in sessions if s["hold"]),
                "paused": sum(1 for s in sessions
                              if not s["running"] and s["phase"] == "paused")}
        if detail is not None:
            card["revision"] = self._forward_revision(cid)
        return card

    def _forward_round(self):
        return int(self.db.execute("SELECT COALESCE(MAX(round),0) FROM forward_group")
                   .fetchone()[0]) + 1

    def _forward_accounts(self):
        return {row[0]: row[1] for row in
                self.db.execute("SELECT slot,cluster FROM forward_sessions")}

    def _check_slot(self, slot, *, forward=False):
        """Before yielding, claim the slot in tasks, reserved or _forward_jobs.

        Forward runs alone can queue behind their own draining predecessor;
        _forward_run serializes them until the old client and copy are gone.
        """
        if slot in self.tasks or slot in self.reserved:
            raise Problem(f"Tài khoản #{slot} đang xử lý, vui lòng chờ.")
        if not forward and slot in self._forward_jobs.values():
            raise Problem(f"Tài khoản #{slot} đang chuyển tiếp hoặc đang đóng phiên. "
                          "Hãy dừng chuyển tiếp và chờ phiên đóng xong.")

    def _forward_seed(self, round_no, items):
        self._forward_totals.pop(round_no, None)
        self.db.executemany(
            "INSERT OR REPLACE INTO forward_group(round,key,link,title,state,note,at)"
            " VALUES(?,?,?,?,?,?,?)",
            [(round_no, i["key"], i["link"], "", "pending", "", 0) for i in items])

    def forward_add(self, slots, link, items):
        """One cluster with one session per account, each on its own round."""
        if not items:
            raise Problem("Không có nhóm hợp lệ để gửi.")
        slots = [int(slots)] if isinstance(slots, int) else [int(s) for s in slots]
        if not slots:
            raise Problem("Chọn tài khoản gửi.")
        slots = list(dict.fromkeys(slots))
        owner = self._forward_accounts()
        for slot in slots:
            if slot in owner:
                raise Problem(f"Tài khoản #{slot} đã thuộc cụm #{owner[slot]}.")
        with self.db:
            self.db.execute("INSERT INTO forward_clusters(link,created) VALUES(?,?)",
                            (link, int(time.time())))
            cid = int(self.db.execute("SELECT last_insert_rowid()").fetchone()[0])
            for slot in slots:
                self._forward_session_make(cid, slot, items)
        return cid

    def _forward_session_make(self, cid, slot, items):
        """Insert one session and its first round; the caller owns the txn."""
        self._check_slot(slot, forward=True)
        round_no = self._forward_round()
        self.db.execute("INSERT INTO forward_sessions(cluster,slot,round,phase,reason)"
                        " VALUES(?,?,?,'ready','')", (cid, slot, round_no))
        sid = int(self.db.execute("SELECT last_insert_rowid()").fetchone()[0])
        self._forward_seed(round_no, items)
        return sid

    def forward_session_add(self, cid, slot):
        """Add one more account to an existing cluster, with a fresh round."""
        slot = int(slot)
        owner = self._forward_accounts()
        if slot in owner:
            raise Problem(f"Tài khoản #{slot} đã thuộc cụm #{owner[slot]}.")
        sessions = self.forward_sessions(cid)
        if not sessions:
            raise Problem("Cụm chuyển tiếp không còn tồn tại.")
        items = [{k: r[k] for k in ("key", "link")}
                 for r in self.forward_rows(sessions[0]["round"])]
        if not items:
            raise Problem("Chưa có danh sách nào để thêm tài khoản.")
        with self.db:
            sid = self._forward_session_make(cid, slot, items)
        self._forward_revisions.pop(cid, None)
        return sid

    def forward_set(self, sid, phase, reason=""):
        with self.db:
            self.db.execute("UPDATE forward_sessions SET phase=?, reason=? WHERE id=?",
                            (phase, reason[:200], sid))

    def forward_remove(self, cid):
        """Drop one cluster, its sessions and their rounds."""
        sessions = self.forward_sessions(cid)
        for s in sessions:
            self._forward_cancel(s["id"])
        with self.db:
            for s in sessions:
                self.db.execute("DELETE FROM forward_group WHERE round=?", (s["round"],))
                self.db.execute("DELETE FROM forward_sessions WHERE id=?", (s["id"],))
            self.db.execute("DELETE FROM forward_clusters WHERE id=?", (cid,))
            for s in sessions:
                self._forward_totals.pop(s["round"], None)
                self.forward_runs.pop(s["id"], None)
                self.forward_tasks.pop(s["id"], None)
        self._forward_revisions.pop(cid, None)
        self.log_event("forward", f"Đã xoá cụm #{cid}.")

    def forward_clear(self):
        """Remove every cluster and its queue. Used by the old route."""
        ids = self.forward_clusters()
        for cid in ids:
            self.forward_remove(cid)
        with self.db:
            self.db.execute("DELETE FROM forward_group")
            self._forward_totals.clear()
            self.db.execute("DELETE FROM settings WHERE key IN"
                            " ('forward_slot','forward_link','forward_round')")
        self.log_event("forward", "Đã xoá mọi cụm chuyển tiếp.")

    def log_event(self, area, message, level="info"):
        """Append one sanitized line to the local system log.

        A failed write must never break the action that was being logged, so
        every database error is swallowed here. Invalid arguments are a caller
        bug and still raise, which keeps the tests honest.
        """
        area = str(area or "")
        level = str(level or "")
        if area not in LOG_AREAS:
            raise ValueError(f"unknown log area: {area}")
        if level not in LOG_LEVELS:
            raise ValueError(f"unknown log level: {level}")
        text = _log_text(message)
        if not text:
            return
        try:
            with self.db:
                self.db.execute(
                    "INSERT INTO system_log(at,level,area,message) VALUES(?,?,?,?)",
                    (int(time.time()), level, area, text))
                self.db.execute(
                    "DELETE FROM system_log WHERE id IN (SELECT id FROM system_log"
                    " ORDER BY id DESC LIMIT -1 OFFSET ?)", (LOG_LIMIT,))
        except Exception:
            # The log is an observer; losing a line is better than failing the
            # operation that asked for it.
            return

    def system_logs(self, limit=300, area=""):
        """Newest first, optionally narrowed to one area."""
        area = str(area or "")
        if area and area not in LOG_AREAS:
            raise ValueError(f"unknown log area: {area}")
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            limit = 300
        limit = max(1, min(LOG_LIMIT, limit))
        if area:
            rows = self.db.execute(
                "SELECT id,at,level,area,message FROM system_log"
                " WHERE area=? ORDER BY id DESC LIMIT ?", (area, limit))
        else:
            rows = self.db.execute(
                "SELECT id,at,level,area,message FROM system_log"
                " ORDER BY id DESC LIMIT ?", (limit,))
        return [{"id": r[0], "at": r[1], "level": r[2],
                 "area": r[3], "message": r[4]} for r in rows]

    def clear_logs(self):
        """Empty the log, then leave one audit line saying it was cleared."""
        with self.db:
            self.db.execute("DELETE FROM system_log")
        self.log_event("system", "Đã xoá nhật ký hệ thống.")

    def forward_rows(self, round_no):
        return [{"key": key, "link": link, "title": title,
                 "state": state, "note": note, "at": at}
                for key, link, title, state, note, at in self.db.execute(
                    "SELECT key,link,title,state,note,at FROM forward_group"
                    " WHERE round=? ORDER BY at, key", (round_no,))]

    def forward_mark(self, round_no, key, state, note=""):
        with self.db:
            self.db.execute("UPDATE forward_group SET state=?, note=?, at=?"
                            " WHERE round=? AND key=?",
                            (state, note[:120], int(time.time()), round_no, key))
        self._forward_totals.pop(round_no, None)

    def snapshot(self, query="", state="", label="", offset=0, limit=PAGE_SIZE,
                 view="", group=0, *, compact=False, session=0, picker=False):
        # `view` is the tab the panel is showing. Only the forward tab needs the
        # account picker, and building it walks every account and session file;
        # the account list and the settings must not pay that on every poll.
        forward_tab = view == "forward"
        offset = max(0, min(int(offset), MAX_SLOTS))
        limit = max(1, min(int(limit), 500))
        group = _group_arg({"group": group})
        total, rows = self.registry.page(query.strip()[:60], state, label.strip()[:MAX_LABEL],
                                         offset, limit, group)
        paused = self.paused()
        now = int(time.time())
        # One label map per snapshot: the page asks for up to a page of rows and
        # the pool holds hundreds, so this must not be rebuilt per row.
        bindings = self.registry.proxy_bindings()
        labels = {row["id"]: proxy_label(row) for row in self.registry.proxy_rows()}
        for row in rows:
            n = row["slot"]
            row["paused"] = n in paused
            row["pending"] = n in self.tasks
            row["configured"] = bool(self.credentials(n))
            row["proxy"] = labels.get(bindings.get(n, 0), "")
            if row["state"] == "live" and (n not in self.clients or not self.clients[n].is_connected()):
                row["state"] = "unknown"
            # A FloodWait verdict expires on its own once the wait is over. A
            # verdict with no end date (for example a @SpamBot reply that says the
            # account is limited but names no date) must stay visible instead of
            # being wiped on the next refresh.
            if (row.get("health") == "limited" and row.get("health_until", 0)
                    and row["health_until"] <= now):
                row["health"] = "unknown"
                row["health_note"] = ""
                row["health_until"] = 0
        # Group names per row, in one query for the page rather than one per row.
        names = self.registry.group_names([r["slot"] for r in rows])
        for row in rows:
            row["groups"] = names.get(row["slot"], [])
        counts = self.registry.counts()
        forward = None
        if forward_tab or not compact:
            forward = self.forward_status(saved=forward_tab and (not compact or picker),
                                          detail=session if compact else None)
        return {"accounts": rows, "note": self.notice, "note_tab": self.notice_tab,
                "configured": bool(self.config),
                "autostart": autostart_registered(), "autostart_path": str(DEXTER_EXE),
                "total": total, "stored": sum(counts.values()), "offset": offset, "limit": limit,
                "counts": counts, "health_counts": self.registry.health_summary(),
                "max_slots": MAX_SLOTS, "bulk_limit": BULK_LIMIT,
                "labels": self.registry.labels(),
                "groups": self.registry.groups(),
                "group": _group_arg({"group": group}),
                # Counts only: the panel polls import_state() for the rows, so a
                # running import does not ship a 500-row list on every refresh.
                "imports": self.import_counts(),
                "import_close": self.import_close,
                "import_close_set": self.import_close_set,
                "bulk": self.bulk_status(),
                "forward": forward,
                "proxy": self.proxy_snapshot(),
                "login": self.job and {**self.job, "prompt": self.prompt}}

    def proxy_snapshot(self):
        counts = self.registry.proxy_count()
        alive = counts.get("alive", 0) + counts.get("slow", 0)
        return {"counts": counts, "total": sum(counts.values()),
                "alive": alive, "dead": counts.get("dead", 0),
                "mode": self.proxy_mode(),
                "job": self.proxy_job and {**self.proxy_job}, "bound": len(self.registry.proxy_bindings())}

    def bulk_status(self):
        if not self.bulk:
            return None
        return {"op": self.bulk["op"], "total": len(self.bulk["slots"]),
                "done": self.bulk["done"], "running": self.bulk["running"],
                "active": self.bulk.get("active", 0),
                "started": self.bulk.get("started", 0)}

    # --- account groups ---------------------------------------------------

    def groups_start(self, data):
        """One entry point for the group bar: list, create, rename, remove, assign."""
        op = data.get("do")
        reg = self.registry
        if op in (None, "list"):
            return {"groups": reg.groups()}
        if op == "create":
            gid = reg.group_create(data.get("name"))
            self.notice_tab="manager"
            self.notice = f"Đã tạo nhóm {data.get('name').strip()}."
            return {"groups": reg.groups(), "group": next(g for g in reg.groups() if g["id"] == gid)}
        if op == "rename":
            gid = data.get("id")
            if type(gid) is not int:
                raise Problem("Nhóm không còn tồn tại.")
            reg.group_rename(gid, data.get("name"))
            self.notice_tab="manager"
            self.notice = f"Đã đổi tên nhóm thành {data.get('name').strip()}."
            return {"groups": reg.groups()}
        if op == "remove":
            gid = data.get("id")
            if type(gid) is not int or not any(g["id"] == gid for g in reg.groups()):
                raise Problem("Nhóm không còn tồn tại.")
            reg.group_remove(gid)
            self.notice_tab="manager"
            self.notice = "Đã xoá nhóm. Tài khoản vẫn được giữ nguyên."
            return {"groups": reg.groups()}
        if op == "assign":
            gid, slots = data.get("id"), data.get("slots")
            if type(gid) is not int or not any(g["id"] == gid for g in reg.groups()):
                raise Problem("Nhóm không còn tồn tại.")
            if not isinstance(slots, list) or len(slots) > BULK_LIMIT:
                raise Problem("Danh sách tài khoản không hợp lệ.")
            on = data.get("on") is not False
            moved = reg.group_assign(gid, slots, on)
            self.notice_tab="manager"
            self.notice = (f"Đã thêm {moved} tài khoản vào nhóm." if on
                           else f"Đã gỡ {moved} tài khoản khỏi nhóm.")
            return {"groups": reg.groups(), "assigned": moved}
        raise Problem("Thao tác nhóm không hợp lệ.")

    def annotate(self, data):
        slots = data.get("slots")
        if not isinstance(slots, list) or not slots or len(slots) > BULK_LIMIT:
            raise Problem("Danh sách tài khoản không hợp lệ.")
        if not all(isinstance(n, int) and 1 <= n <= MAX_SLOTS for n in slots):
            raise Problem("Danh sách tài khoản không hợp lệ.")
        alias, label = data.get("alias"), data.get("label")
        if alias is not None and (not isinstance(alias, str) or len(alias.strip()) > 80):
            raise Problem("Tên hiển thị tối đa 80 ký tự.")
        if label is not None and (not isinstance(label, str) or len(label.strip()) > MAX_LABEL):
            raise Problem(f"Nhãn tối đa {MAX_LABEL} ký tự.")
        rows = self.registry.describe([n for n in slots if n in self.registry.slots()])
        for n, (old_alias, old_label) in rows.items():
            self.registry.annotate(
                n,
                old_alias if alias is None else alias.strip(),
                old_label if label is None else label.strip())
        self.notice_tab="manager"
        self.notice = f"Đã cập nhật {len(rows)} tài khoản."
        return len(rows)

    # --- proxy pool -------------------------------------------------------

    def proxy_import(self, data):
        """Read the proxies from a picked proxy.txt and store them for checking."""
        text = data.get("text")
        if not isinstance(text, str):
            raise Problem("Hãy chọn tệp proxy.txt.")
        if len(text) > MAX_IMPORT:
            raise Problem("Tệp proxy lớn hơn 4 MB.")
        rows, errors = parse_proxies(text)
        if not rows and not errors:
            raise Problem("Tệp proxy không có dòng nào đọc được.")
        if data.get("replace") is True:
            self.registry.proxy_clear()
        added, repaired = self.registry.proxy_add(rows)
        duplicate = len(rows) - added - repaired
        parts = []
        if added:
            parts.append(f"Đã thêm {added} proxy mới")
        if repaired:
            parts.append(f"đã cập nhật mật khẩu cho {repaired} proxy có sẵn")
            # The file replaced a password this machine could no longer open, so
            # every "dead" verdict reached without that password is void: the
            # rows go back to "unchecked" and the next sweep decides for real.
            healed = self.registry.proxy_reset([row["id"] for row in self.registry.proxy_rows()])
            # Accounts parked in "proxy" were waiting on exactly this repair.
            self.registry.health_clear_kind("proxy")
            if healed:
                parts.append(f"đã xoá trạng thái cũ của {healed} proxy để kiểm tra lại")
        self.notice_tab="manager"
        self.notice = (", ".join(parts) + f", bỏ qua {duplicate} proxy trùng."
                       if parts else "Không có proxy mới.")
        return {"added": added, "repaired": repaired, "read": len(rows),
                "duplicate": duplicate,
                "errors": [{"line": n, "reason": why} for n, why in errors[:100]],
                "error_count": len(errors)}

    def proxy_match(self, row, state="", country="", query=""):
        """True when one stored proxy belongs to the filter the panel asked for."""
        own = row["state"] or "unchecked"
        # "alive" is the working group as the counts strip shows it: a proxy that
        # answers fast and one that answers slowly are both usable for a login.
        if state == "alive":
            if own not in ("alive", "slow"):
                return False
        elif state and own != state:
            return False
        if country and (row.get("country") or "").upper() != country.upper():
            return False
        if query:
            hay = f'{row["host"]}:{row["port"]} {row["user"]} {row["exit_ip"]} {row["note"]}'.lower()
            if query.lower() not in hay:
                return False
        return True

    def proxy_list(self, data=None):
        """One page of the pool, filtered on the server.

        Fifty thousand rows cannot be shipped to the panel on every 1.5 s poll,
        and shipping them once still costs the browser a list it will never
        scroll through. The filter runs here and only one page travels.
        """
        data = data or {}
        state = str(data.get("state") or "")
        if state not in ("", "alive", "slow", "dead", "unchecked"):
            state = ""
        country = str(data.get("country") or "")[:2]
        query = str(data.get("q") or "").strip()[:60]
        try:
            offset = max(0, int(data.get("offset") or 0))
        except (TypeError, ValueError):
            offset = 0
        rows = self.registry.proxy_rows()
        # The region list is built from the whole pool, not the page: a filter
        # that only shows the regions of the 200 rows on screen is useless.
        regions = {}
        for row in rows:
            code = (row.get("country") or "").upper()
            if code:
                regions[code] = regions.get(code, 0) + 1
        keep = [row for row in rows if self.proxy_match(row, state, country, query)]
        bindings = self.registry.proxy_bindings()
        by_proxy = {}
        for slot, pid in bindings.items():
            by_proxy.setdefault(pid, []).append(slot)
        items = []
        for row in keep[offset:offset + PROXY_PAGE]:
            items.append({"id": row["id"], "label": proxy_label(row),
                          "user": row["user"], "state": row["state"] or "unchecked",
                          "note": row["note"], "ms": row["ms"],
                          "exit_ip": row["exit_ip"], "checked": row["checked"],
                          "country": (row.get("country") or "").upper(),
                          "lost": _proxy_lost(row),
                          "slots": sorted(by_proxy.get(row["id"], []))[:20],
                          "used": len(by_proxy.get(row["id"], []))})
        # The strip rides with the page. It used to ride with the snapshot poll,
        # which lags behind an import by a tick, so a table of 1 row showed a
        # total of 0 until the next refresh.
        counts = self.registry.proxy_count()
        return {"items": items, "total": len(keep), "offset": offset,
                "limit": PROXY_PAGE, "regions": regions,
                "counts": counts, "pool": sum(counts.values()),
                "alive": counts.get("alive", 0) + counts.get("slow", 0),
                "dead": counts.get("dead", 0)}

    def proxy_export(self, data=None):
        """The pool as proxy.txt text, one line per proxy, in the file's own shape.

        The file is written to be importable again, so the password travels in
        the clear and the caller decides where the file goes. Dead rows are
        skipped unless the caller asked for them, because exporting a file full
        of proxies that do not answer is not what "xuất tệp" means.

        Each line keeps the form it was imported in. A row imported before the
        shape was remembered falls back to "host:port:user:pass", the form the
        file arrived in, instead of being rebuilt as a URL.
        """
        data = data or {}
        state = str(data.get("state") or "")
        if state not in ("", "alive", "slow", "dead", "unchecked"):
            raise Problem("Loại proxy cần xuất không hợp lệ.")
        country = str(data.get("country") or "")[:2]
        # The export answers the same filter the table shows, so a search term
        # has to reach it too; exporting the whole pool after a search is the
        # one thing a user would not expect from "Xuất theo lọc".
        query = str(data.get("q") or "").strip()[:60]
        lines = []
        for row in self.registry.proxy_rows():
            if not self.proxy_match(row, state, country, query):
                continue
            password = _proxy_secret(row)
            shape = row.get("shape") or "bare"
            lines.append(proxy_line(shape, row["kind"], row["host"], int(row["port"]),
                                    row["user"], password))
        return "\n".join(lines) + ("\n" if lines else "")

    async def _proxy_check(self, pid, row):
        if self.proxy_job is None:
            return None
        password = _proxy_secret(row)
        try:
            ms, exit_ip, country = await _proxy_live(row, password)
        except ValueError as exc:
            return pid, "dead", str(exc)[:120], 0, "", ""
        except Exception as exc:
            return pid, "dead", _proxy_reason(exc, row), 0, "", ""
        finally:
            password = None
        return (pid, "slow" if ms > PROXY_SLOW else "alive", "", ms, exit_ip, country)

    def proxy_check_start(self):
        if self.proxy_job and self.proxy_job["running"]:
            raise Problem("Đang kiểm tra proxy. Vui lòng chờ.")
        rows = self.registry.proxy_rows()
        if not rows:
            raise Problem("Chưa có proxy nào. Chọn tệp proxy.txt trước.")
        self.proxy_job = {"total": len(rows), "done": 0, "alive": 0, "dead": 0, "running": True}
        self.proxy_task = asyncio.create_task(self._proxy_run(rows))
        self.notice_tab="manager"
        self.notice = f"Đang kiểm tra {len(rows)} proxy."
        return len(rows)

    def proxy_stop(self):
        if self.proxy_task:
            self.proxy_task.cancel()
        if self.proxy_job:
            self.proxy_job["running"] = False
        self.notice_tab="manager"
        self.notice = "Đã dừng kiểm tra proxy."

    async def _proxy_run(self, rows):
        queue = deque(rows)
        pending = []
        def save():
            if pending:
                self.registry.proxy_state_many(pending)
                pending.clear()
        async def worker():
            while True:
                if not queue or not self.proxy_job or not self.proxy_job["running"]:
                    return
                row = queue.popleft()
                result = await self._proxy_check(row["id"], row)
                if result is None or self.proxy_job is None:
                    return
                pending.append(result)
                self.proxy_job["done"] += 1
                if result[1] in ("alive", "slow"):
                    self.proxy_job["alive"] += 1
                else:
                    self.proxy_job["dead"] += 1
                if len(pending) >= PROXY_BATCH:
                    save()
        try:
            await asyncio.gather(*(worker() for _ in range(max(1, self.worker("proxy")))))
        finally:
            # Whatever the workers already checked is kept, even on a stop, and a
            # failed write must not leave the job looking like it is still running.
            with suppress(Exception):
                save()
            self.proxy_task = None
            if self.proxy_job:
                self.proxy_job["running"] = False
                self.proxy_job["done"] = self.proxy_job["total"]
                self.log_event("proxy", f"Đã kiểm tra {len(rows)} proxy: "
                                        f"{self.proxy_job['alive']} sống, "
                                        f"{self.proxy_job['dead']} chết.")
                self.notice_tab="manager"
                self.notice = (f"Đã kiểm tra {len(rows)} proxy: {self.proxy_job['alive']} sống, "
                               f"{self.proxy_job['dead']} chết.")

    def proxy_pool(self):
        """Every usable proxy, least loaded first.

        Sharing is the rule, not the fallback: one proxy carrying four or five
        accounts is normal, and Telethon does not care how many sessions come
        out of one exit IP. There is no per-proxy cap and no "one account each"
        preference, because with a hundred proxies and a thousand accounts the
        old spare-first order left most of the pool idle and then piled every
        leftover account onto the same last proxy.

        Load is counted from the bindings table, so the order follows what is
        actually in use rather than what this process happened to hand out.
        Working proxies come first, then unchecked ones, then the rest; within a
        group the least loaded is first and the id keeps ties stable.
        """
        loads = {}
        for pid in self.registry.proxy_bindings().values():
            loads[pid] = loads.get(pid, 0) + 1
        def group(row):
            return 0 if row["state"] in ("alive", "slow") else (1 if row["state"] == "" else 2)
        return sorted(self.registry.proxy_rows(),
                      key=lambda row: (group(row), loads.get(row["id"], 0), row["id"]))

    def proxy_pick(self, slot):
        """The proxy an account should use, binding the least loaded one.

        A bound proxy is kept as long as it is not dead, so an account does not
        hop between exit IPs on every run. An unbound one takes the head of the
        pool, which is the proxy carrying the fewest accounts.
        """
        bound = self.registry.proxy_for(slot)
        if bound:
            for row in self.registry.proxy_rows():
                if row["id"] == bound and row["state"] != "dead":
                    return row
            self.registry.proxy_bind(slot, 0)
        pool = self.proxy_pool()
        if not pool:
            return None
        row = pool[0]
        self.registry.proxy_bind(slot, row["id"])
        return row

    async def proxy_connect(self, row):
        """Reach Telegram through one proxy before the session is allowed in.

        Telethon would retry a dead proxy silently; this opens the socket first
        so a broken proxy fails at once with the proxy name in the message.
        """
        proxy = proxy_tuple(row)
        import python_socks  # noqa: F401 - a clear error when the build lacks it
        from python_socks.async_.asyncio import Proxy
        from python_socks import ProxyType
        proto = {"socks5": ProxyType.SOCKS5, "socks4": ProxyType.SOCKS4,
                 "http": ProxyType.HTTP}[proxy["proxy_type"]]
        direct = Proxy.create(proxy_type=proto, host=proxy["addr"], port=proxy["port"],
                              username=proxy["username"], password=proxy["password"])
        sock = await asyncio.wait_for(
            direct.connect(dest_host="149.154.167.51", dest_port=443, timeout=PROXY_TIMEOUT),
            PROXY_TIMEOUT + 2)
        with suppress(Exception):
            sock.close()
        return proxy

    def proxy_mode(self):
        """How every operation reaches Telegram.

        "shared" (the default) uses a proxy whenever one is available, and
        "direct" always uses the home network. Both are explicit choices, so an
        unavailable proxy is never silently swapped for the home IP on a batch.
        """
        return self.registry.setting("proxy_mode", PROXY_MODE_DEFAULT)

    def proxy_set_mode(self, value):
        if value not in PROXY_MODES:
            raise Problem("Chế độ mạng không hợp lệ.")
        self.registry.set_setting("proxy_mode", value)
        self.notice_tab="manager"
        self.notice = ("Đã chọn proxy cho mọi thao tác; hết proxy thì thao tác dừng, "
                       "không dùng mạng nhà." if value == "shared"
                       else "Đã chọn mạng nhà cho mọi thao tác; proxy được bỏ qua.")
        return value

    async def proxy_for_run(self, n):
        """Return the Telethon proxy to use, or None for the home network.

        Routing is chosen in the Proxy dialog. In "direct" mode no proxy is ever
        touched. In "shared" mode a proxy is used whenever the pool can provide a
        working one; when every proxy fails the operation still continues, and the
        warning names the dead proxy so the pool can be fixed.
        """
        if self.proxy_mode() == "direct":
            return None
        if not self.registry.proxy_count():
            # Nothing imported: the home network is the only way through, which
            # is exactly what "Proxy (nếu có)" promises.
            return None
        tried = set()
        dead = 0
        last = None
        for _ in range(PROXY_ATTEMPTS):
            row = self.proxy_pick(n)
            if row is None:
                break
            if row["id"] in tried:
                break
            tried.add(row["id"])
            try:
                return await self.proxy_connect(row)
            except Exception as exc:
                last = (row, exc)
                dead += 1
                self.registry.proxy_state(row["id"], "dead", _proxy_reason(exc, row))
                self.registry.proxy_bind(n, 0)
        label = proxy_label(last[0]) if last else "proxy"
        self.registry.health(n, "proxy", f"Proxy {label} không kết nối được.")
        # "Proxy (nếu có)" means exactly that: when no proxy in the pool works the
        # operation still goes through, but the warning names the reason so the
        # pool can be fixed. Choosing "Mạng nhà" is how a user forbids proxies.
        self.notice_tab="manager"
        self.notice = (f"{dead} proxy không kết nối được. Tài khoản dùng mạng trực tiếp; "
                       "hãy nhập và kiểm tra proxy.txt khác.")
        return None

    def proxy_for_check(self, n):
        """The proxy an account is already bound to, for a health check.

        A check must not pay the preflight: opening a socket to Telegram first
        cost ~1.1 s per account (up to 8.8 s on a slow proxy) and it was paid
        again on every run. The account was bound to a working proxy when it was
        imported or logged in, so the check dials that proxy directly and lets
        the real connection report a dead one.

        Returns the Telethon proxy dict, or None for the home network.
        """
        if self.proxy_mode() == "direct" or not self.registry.proxy_count():
            return None
        row = self.proxy_pick(n)
        return proxy_tuple(row) if row else None

    def proxy_assign(self, data):
        """Bind proxies to accounts: explicit slot|proxy list or auto round-robin."""
        if data.get("clear") is True:
            self.registry.proxy_release_all()
            self.notice_tab="manager"
            self.notice = "Đã bỏ gán proxy cho tất cả tài khoản."
            return 0
        known = self.registry.slots()
        rows = {row["id"]: row for row in self.registry.proxy_rows()}
        pairs = data.get("pairs")
        if isinstance(pairs, list) and pairs:
            done = 0
            for pair in pairs[:PROXY_LIMIT]:
                if not isinstance(pair, str) or "|" not in pair:
                    continue
                left, right = pair.split("|", 1)
                if not re.fullmatch(r"[0-9]{1,5}", left.strip()):
                    continue
                slot, pid = int(left), 0
                found = parse_proxy(right)
                if found:
                    for row in rows.values():
                        if (row["kind"], row["host"], int(row["port"]), row["user"]) == found[:4]:
                            pid = row["id"]
                            break
                elif right.strip().isdigit():
                    pid = int(right.strip())
                if slot in known and pid in rows:
                    self.registry.proxy_bind(slot, pid)
                    done += 1
            self.notice_tab="manager"
            self.notice = f"Đã gán proxy cho {done} tài khoản."
            return done
        slots = data.get("slots")
        if not isinstance(slots, list) or not slots:
            raise Problem("Chưa chọn tài khoản nào.")
        pool = [row for row in rows.values() if row["state"] in ("alive", "slow")]
        if not pool:
            raise Problem("Chưa có proxy sống. Hãy kiểm tra proxy trước.")
        slots = sorted({n for n in slots if n in known})
        for index, n in enumerate(slots):
            self.registry.proxy_bind(n, pool[index % len(pool)]["id"])
        self.notice_tab="manager"
        self.notice = f"Đã gán {len(slots)} tài khoản vào {len(pool)} proxy sống."
        return len(slots)

    def proxy_plan(self, data):
        """Pair session file names with proxies, without storing anything.

        The import dialog shows this table before the user commits, so a wrong
        pair can be fixed by hand. Nothing here writes to the pool: a plan that is
        never used must leave no trace.
        """
        files = data.get("files")
        if not isinstance(files, list) or not files:
            raise Problem("Hãy chọn ít nhất một tệp phiên.")
        if len(files) > IMPORT_LIMIT:
            raise Problem(f"Mỗi lượt nhập tối đa {IMPORT_LIMIT} tệp.")
        text = data.get("proxy_text")
        rows, errors = parse_proxies(text) if isinstance(text, str) else ([], [])
        known = {row["id"]: row for row in self.registry.proxy_rows()}
        # Each parsed proxy becomes a candidate with the id it already has in the
        # pool, or 0 when importing would create it.
        candidates = []
        for item in rows:
            kind, host, port, user, secret, name = item[:6]
            pid = 0
            for row in known.values():
                if (row["kind"], row["host"], int(row["port"]), row["user"]) == (
                        kind, host, int(port), user):
                    pid = row["id"]
                    break
            candidates.append({"id": pid, "name": name,
                               "label": f"{kind}://{host}:{port}"})
        named = [c for c in candidates if c["name"]]
        unnamed = [c for c in candidates if not c["name"]]
        by_name = {c["name"]: c for c in named}
        claimed = {}
        items = []
        order = 0
        for raw in files:
            name = str(raw or "")[:120]
            base = name.split("\\")[-1].split("/")[-1]
            # Peel trailing extensions so "acc01.session" and "acc01.session.bak"
            # both offer "acc01". A dotted username keeps working because the
            # full name stays first in the list of candidates.
            stems = [base]
            while "." in stems[-1]:
                stems.append(stems[-1].rsplit(".", 1)[0])
            match, how, reason = None, "none", ""
            for stem in stems:
                for key in (stem, "@" + stem):
                    found = by_name.get(key)
                    if found:
                        match, how = found, "name"
                        break
                if match:
                    break
            if match is None and not named and order < len(unnamed):
                # A proxy.txt with no names at all pairs by position, which is the
                # only thing it can promise. Later files stay blank.
                match, how = unnamed[order], "order"
            if match is not None:
                if match["name"] and claimed.setdefault(match["name"], name) != name:
                    how, reason = "duplicate", f"Hai tệp cùng khớp proxy {match['name']}."
                order += 1
            else:
                reason = "Chưa có proxy khớp tên tệp."
            items.append({"file": name, "name": stem,
                          "proxy": match["label"] if match else None,
                          "proxy_id": match["id"] if match else 0,
                          "how": how, "reason": reason})
        return {"items": items, "pool": {"read": len(rows), "named": len(named)},
                "options": [{"id": c["id"], "label": c["label"], "name": c["name"]}
                            for c in candidates],
                "unreadable": [{"line": n, "reason": why} for n, why in errors[:50]]}

    async def probe(self, n, sink=None, client=None):
        """Health check for one account, including its spam status.

        Connects with a private copy of the session file (so a running account is
        never disturbed or locked), reads the account, then asks @SpamBot whether
        Telegram has limited it. The only thing sent is one /start to @SpamBot.

        sink, when given, collects the verdict instead of saving it: a ticked
        batch saves two hundred of them in one transaction.

        client, when given, is an already connected client for this account
        (right after an import). Reusing it means the check costs no second
        connection, which is what lets an import close at once.
        """
        if n in self._forward_jobs.values():
            raise Problem(f"Tài khoản #{n} đang chuyển tiếp hoặc đang đóng phiên.")
        def save(health, note, until, state=""):
            if sink is None:
                self.registry.health(n, health, note, until)
                if state:
                    self.registry.state(n, state)
            else:
                sink.append((n, health, note, until, state))
        path = self.folder / f"slot-{n}.session"
        if not path.is_file() or not path.stat().st_size:
            save("missing", "Thiếu tệp phiên.", 0, "reauth")
            return "missing"
        creds = self.credentials(n)
        if not creds:
            save("unknown", "Cần cấu hình API ID/Hash.", 0)
            return "unknown"
        extra = {"reuse": client} if client is not None else {}
        try:
            verdict, note, until = await self._probe_once(n, path, creds, PROBE_ATTEMPTS, **extra)
        except errors.FloodWaitError as exc:
            verdict, note, until = "limited", f"FloodWait {int(exc.seconds)}s", exc.seconds
        except errors.PeerFloodError as exc:
            verdict, note, until = "spam", _probe_text(exc) or "Bị chặn gửi tin (PeerFlood).", 0
        except (errors.UserBannedInChannelError, errors.ChatWriteForbiddenError) as exc:
            verdict, note, until = "spam", _probe_text(exc), 0
        except (errors.AuthKeyUnregisteredError, errors.SessionRevokedError,
                errors.SessionExpiredError, errors.UnauthorizedError) as exc:
            verdict, note, until = "revoked", _probe_text(exc), 0
        except asyncio.TimeoutError:
            verdict, note, until = "error", "Hết thời gian chờ Telegram.", 0
        except Exception as exc:
            # A blank verdict looks like the check never ran. Always name the reason.
            verdict, note, until = "error", f"{type(exc).__name__}: {_probe_text(exc)}", 0
        save(verdict, note, until, "reauth" if verdict in HEALTH_DEAD else "")
        return verdict

    async def _probe_once(self, n, path, creds, attempts, reuse=None):
        """One probe: read the account, then ask @SpamBot about it.

        @SpamBot is the only reliable source for a silent spam block: a limited
        account often carries no public flag at all.

        The proxy is the one the account is already bound to, dialled directly
        instead of preflighted: opening a second socket to Telegram first cost
        about a second per account, which at fifty accounts is a whole wave.

        Updates are never requested: a probe only reads and sends one /start, so
        a tens-of-thousands run does not keep update state for every account.
        """
        scratch = Path(tempfile.mkdtemp(prefix="dexter-probe-"))
        copy = scratch / "probe.session"
        c = None
        owned = reuse is None
        proxy = None
        verdict, note, until = "error", "", 0
        try:
            if not owned:
                # An import has just opened this account; probing it through a
                # second connection would double the cost of every file.
                c = reuse
            else:
                copy.write_bytes(path.read_bytes())
                await asyncio.to_thread(downgrade_session, copy)
                options = dict(connection_retries=1, request_retries=1, flood_sleep_threshold=0,
                               raise_last_call_error=True, device_model="DEXTER Backend",
                               receive_updates=False)
                try:
                    proxy = self.proxy_for_check(n)
                    if proxy:
                        options["proxy"] = proxy
                    c = self.factory(str(copy), *creds, **options)
                except ValueError as exc:
                    return "error", _probe_text(exc), 0
                try:
                    await asyncio.wait_for(c.connect(), PROBE_TIMEOUT)
                except OSError as exc:
                    if proxy:
                        # The account keeps the binding: the pool dialog is where
                        # a dead proxy is replaced, not here. The reason is the
                        # proxy's own, so a lost password is not reported as a
                        # dead network.
                        row = self.proxy_pick(n)
                        label = proxy_label(row) if row else "proxy"
                        reason = _proxy_reason(exc, row)
                        return "proxy", f"Proxy {label}: {reason}", 0
                    raise
            if not await asyncio.wait_for(c.is_user_authorized(), PROBE_TIMEOUT):
                verdict, note = "revoked", "Phiên đã bị thu hồi."
            else:
                user = await asyncio.wait_for(c.get_me(), PROBE_TIMEOUT)
                if not user or user.deleted:
                    verdict, note = "deleted", "Tài khoản đã bị xoá."
                elif getattr(user, "scam", False):
                    verdict, note = "spam", "Telegram gắn cờ spam cho tài khoản."
                else:
                    verdict, note, until = await self._ask_spambot(c, user)
        except errors.FloodWaitError as exc:
            verdict, note, until = "limited", f"FloodWait {int(exc.seconds)}s", exc.seconds
        except errors.PeerFloodError as exc:
            verdict, note = "spam", _probe_text(exc) or "Bị chặn gửi tin (PeerFlood)."
        except (errors.ChatWriteForbiddenError, errors.ChatForbiddenError,
                errors.UserBannedInChannelError) as exc:
            verdict, note = "spam", _probe_text(exc)
        except errors.TakeoutRequiredError as exc:
            verdict, note = "restricted", _probe_text(exc)
        except errors.UserDeactivatedBanError as exc:
            verdict, note = "banned", _probe_text(exc) or "Telegram đã khoá tài khoản."
        except errors.PhoneNumberBannedError as exc:
            verdict, note = "banned", _probe_text(exc)
        except errors.UserDeactivatedError as exc:
            verdict, note = "deleted", _probe_text(exc) or "Tài khoản đã bị xoá."
        except (errors.AuthKeyUnregisteredError, errors.SessionRevokedError,
                errors.SessionExpiredError, errors.UnauthorizedError) as exc:
            verdict, note = "revoked", _probe_text(exc) or "Phiên đã bị thu hồi."
        except errors.RPCError as exc:
            verdict, note = "error", f"{type(exc).__name__}: {_probe_text(exc)}"
        except Exception as exc:
            # A proxy that refuses the handshake (wrong password, lost DPAPI
            # secret) never reaches Telegram, so it is not an "error" to retry:
            # it is the one verdict the Proxy dialog can fix.
            if _proxy_failure(exc):
                row = self.proxy_pick(n)
                verdict, note = "proxy", _proxy_reason(exc, row)
            else:
                raise
        except asyncio.TimeoutError:
            verdict, note = "error", "Hết thời gian chờ Telegram."
        except OSError as exc:
            verdict, note = "error", f"Mạng: {_probe_text(exc)}"
        finally:
            # A borrowed client belongs to the caller, who closes it.
            if c is not None and owned:
                with suppress(Exception):
                    await _close_client(c)
            self._wipe(copy)
            with suppress(OSError):
                scratch.rmdir()
        if verdict == "error" and attempts > 1:
            await asyncio.sleep(3)
            return await self._probe_once(n, path, creds, attempts - 1, reuse=reuse)
        return verdict, note, until

    async def _ask_spambot(self, c, user):
        """Send one /start to @SpamBot and read its reply.

        The bot is the only reliable source for a silent spam block: a limited
        account usually carries no public flag at all.

        The reply is read by polling the bot chat instead of opening a
        `conversation`: a conversation needs a client that receives updates, and
        a probe switches updates off so tens of thousands of checks do not keep
        update state. Polling also lets the live client of a running account be
        reused for the check, which saves a whole second connection per account.
        """
        try:
            bot = await asyncio.wait_for(c.get_entity(SPAMBOT), SPAMBOT_TIMEOUT)
        except errors.FloodWaitError as exc:
            return "limited", f"FloodWait {int(exc.seconds)}s", exc.seconds
        except Exception:
            # Not cached in this session yet: resolve the bot once, then read it.
            await asyncio.wait_for(
                c(functions.contacts.ResolveUsernameRequest(SPAMBOT)), SPAMBOT_TIMEOUT)
            bot = await asyncio.wait_for(c.get_entity(SPAMBOT), SPAMBOT_TIMEOUT)
        async with self.spambot_lock:
            try:
                sent = await asyncio.wait_for(c.send_message(bot, "/start"), SPAMBOT_TIMEOUT)
            except errors.FloodWaitError as exc:
                return "limited", f"FloodWait {int(exc.seconds)}s", exc.seconds
        since = getattr(sent, "id", 0) or 0
        deadline = time.monotonic() + SPAMBOT_WAIT
        while True:
            try:
                messages = await asyncio.wait_for(
                    c.get_messages(bot, limit=SPAMBOT_READ, min_id=since), SPAMBOT_TIMEOUT)
            except errors.FloodWaitError as exc:
                return "limited", f"FloodWait {int(exc.seconds)}s", exc.seconds
            found = None
            for message in reversed(list(messages or [])):
                text = (getattr(message, "raw_text", "") or "").strip()
                if len(text) >= 12 and not text.lower().startswith("i'm a bot"):
                    found = text
            if found:
                return _read_spambot(found)
            if time.monotonic() >= deadline:
                return "error", "@SpamBot không trả lời.", 0
            await asyncio.sleep(SPAMBOT_POLL)

    def select_slots(self, data):
        """Every slot matching the current search and filter, across all pages."""
        slots = self.registry.select(
            str(data.get("query", ""))[:60], str(data.get("state", "")),
            str(data.get("label", ""))[:MAX_LABEL], _group_arg(data))
        return slots

    def targets(self, data, what="chạy"):
        slots = data.get("slots")
        if slots is None:
            slots = self.registry.select(
                str(data.get("query", ""))[:60], str(data.get("state", "")),
                str(data.get("label", ""))[:MAX_LABEL], _group_arg(data))
        if not isinstance(slots, list) or not slots:
            raise Problem("Chưa chọn tài khoản nào.")
        if len(slots) > BULK_LIMIT:
            raise Problem("Danh sách tài khoản không hợp lệ.")
        if not all(isinstance(n, int) and 1 <= n <= MAX_SLOTS for n in slots):
            raise Problem("Danh sách tài khoản không hợp lệ.")
        known = self.registry.slots()
        targets = sorted({n for n in slots if n in known})
        if not targets:
            raise Problem(f"Không có tài khoản phù hợp để {what}.")
        return targets

    def bulk_start(self, data):
        op = data.get("op")
        if op == "label":
            return self.annotate(data)
        if op not in ("check", "stop", "connect", "health"):
            raise Problem("Thao tác hàng loạt không hợp lệ.")
        if self.bulk and self.bulk["running"]:
            raise Problem("Đang chạy thao tác hàng loạt. Vui lòng chờ.")
        targets = self.targets(data)
        for n in targets:
            self._check_slot(n)
        if op == "health":
            # Health waves do not create entries in self.tasks. Reserve them
            # through the last verdict write so slot reuse cannot redirect it.
            self.reserved.update(targets)
        self.bulk = {"op": op, "slots": targets, "done": 0, "running": True,
                     "active": 0, "started": int(time.time())}
        self.bulk_task = asyncio.create_task(self._bulk_run(op, targets))
        self.notice_tab="manager"
        self.notice = (f"Đang kiểm tra sức khoẻ {len(targets)} tài khoản." if op == "health"
                       else f"Đang chạy hàng loạt cho {len(targets)} tài khoản.")
        return len(targets)

    async def _bulk_wave(self, slots, pending, save):
        """Check one wave of accounts: all of them in flight at once.

        The wave is written in a single transaction as soon as it finishes, so
        the next wave starts with the disk already quiet and a stopped run
        keeps every verdict it reached.
        """
        live = [n for n in slots if n not in self.tasks]
        if not live:
            return
        async def one(n):
            if self.bulk:
                self.bulk["active"] = self.bulk.get("active", 0) + 1
            try:
                # A running account already holds a connected client: probing it
                # through a second connection doubles the cost of the check.
                c = self.clients.get(n)
                if c is not None and c.is_connected():
                    await self.probe(n, pending, client=c)
                else:
                    if c is not None:
                        await self._release_held(n)
                    await self.probe(n, pending)
            except asyncio.CancelledError:
                raise
            except Exception:
                # One bad account must never stop the rest of the wave.
                pass
            finally:
                if self.bulk:
                    self.bulk["active"] = max(0, self.bulk.get("active", 0) - 1)
                    self.bulk["done"] += 1
        await asyncio.gather(*(one(n) for n in live))
        save()

    async def _bulk_run(self, op, slots):
        queue = deque(slots)
        pending = []
        def save():
            if pending:
                self.registry.health_many(pending)
                pending.clear()
        def next_slot():
            while queue:
                n = queue.popleft()
                if n not in self.tasks and (op in ("stop", "health") or self.credentials(n)):
                    return n
            return None
        async def worker():
            while True:
                n = next_slot()
                if n is None:
                    return
                if self.bulk:
                    self.bulk["active"] = self.bulk.get("active", 0) + 1
                try:
                    self.start("check" if op == "connect" else op, n)
                    task = self.tasks.get(n)
                    if task:
                        with suppress(Exception, asyncio.CancelledError):
                            await task
                except Problem:
                    pass
                except asyncio.CancelledError:
                    raise
                except Exception:
                    # One bad account must never stop the rest of the batch.
                    pass
                finally:
                    if self.bulk:
                        self.bulk["active"] = max(0, self.bulk.get("active", 0) - 1)
                        self.bulk["done"] += 1
        width = self.worker("health") if op == "health" else self.worker("bulk")
        try:
            if op == "health":
                # Waves, not a queue: the panel's request is that a pressed check
                # runs a full width of accounts together, then the next width.
                waiting = list(slots)
                for size in wave_sizes(len(waiting), width):
                    if not (self.bulk and self.bulk["running"]):
                        break
                    wave, waiting = waiting[:size], waiting[size:]
                    await self._bulk_wave(wave, pending, save)
            else:
                await asyncio.gather(*(worker() for _ in range(max(1, width))))
        finally:
            # Verdicts already reached are kept, even when the run is stopped.
            with suppress(Exception):
                save()
            if op == "health":
                self.reserved.difference_update(slots)
            self.bulk_task = None
            if self.bulk:
                self.bulk["running"] = False
                self.bulk["active"] = 0
                self.bulk["done"] = len(self.bulk["slots"])
            self.log_event("account" if op in ("health", "connect", "check") else "system",
                           f"Đã kiểm tra sức khoẻ {len(slots)} tài khoản." if op == "health"
                           else f"Đã hoàn tất thao tác hàng loạt cho {len(slots)} tài khoản.")
            self.notice_tab="manager"
            self.notice = (f"Đã kiểm tra sức khoẻ {len(slots)} tài khoản." if op == "health"
                           else f"Đã hoàn tất thao tác hàng loạt cho {len(slots)} tài khoản.")

    # --- forward: run -----------------------------------------------------

    def forward_links(self, raw):
        """Pasted lines as unique, well-formed group links, in the order given."""
        if not isinstance(raw, str):
            raise Problem("Hãy dán danh sách link nhóm.")
        lines = [line.strip() for line in raw.replace(",", "\n").splitlines()]
        lines = [line for line in lines if line]
        if len(lines) > FORWARD_LINKS * 4:
            raise Problem(f"Mỗi lượt tối đa {FORWARD_LINKS} nhóm.")
        items, seen = [], set()
        for line in lines:
            key = _group_key(line)
            if not key:
                items.append({"link": line[:120], "key": "", "state": "invalid",
                              "note": "Link không phải nhóm Telegram."})
                continue
            if key in seen:
                # One round must never send twice to the same chat, so a link
                # repeated in the paste is dropped instead of counted twice.
                continue
            seen.add(key)
            items.append({"link": line[:200], "key": key, "state": "pending", "note": ""})
        if not items:
            raise Problem("Chưa có link nhóm nào hợp lệ.")
        return items

    def forward_form(self, data, cid=None):
        """Validate one cluster's form. Nothing is sent and no chat is opened.

        A cluster already running is refused: its post and its list are the
        ones the run is walking, so editing them in place would change a run
        that is half done.
        """
        if cid is not None and any(s.get("running") and s["cluster"] == cid
                                   for s in self.forward_runs.values()):
            raise Problem("Cụm này đang gửi. Hãy dừng cụm trước khi sửa.")
        slots = data.get("slots")
        if slots is None:
            slots = [data.get("slot")]
        if (not isinstance(slots, list) or not slots
                or any(type(s) is not int for s in slots)
                or any(s not in self.registry.slots() for s in slots)):
            raise Problem("Chọn tài khoản gửi.")
        slots = list(dict.fromkeys(slots))
        if len(slots) > 1 and cid is not None:
            raise Problem("Mỗi lần sửa chỉ một tài khoản.")
        owner = self._forward_accounts()
        for slot in slots:
            if not self.credentials(slot):
                raise Problem(f"Tài khoản #{slot} chưa có API ID/Hash.")
            if cid is None:
                if slot in owner:
                    raise Problem(f"Tài khoản #{slot} đã thuộc cụm #{owner[slot]}.")
            elif slot not in [s["slot"] for s in self.forward_sessions(cid)]:
                raise Problem("Mỗi lần sửa chỉ đổi bài viết và danh sách nhóm.")
        link = _post_link(data.get("link"))
        if not link:
            raise Problem("Link bài viết phải có dạng https://t.me/kenh/123.")
        items = self.forward_links(data.get("groups"))
        valid = [i for i in items if i["key"]]
        if len(valid) > FORWARD_LINKS:
            raise Problem(f"Mỗi lượt tối đa {FORWARD_LINKS} nhóm.")
        token = slots[0] if cid is not None or len(slots) == 1 else None
        return slots, token, link, items, valid

    def forward_check(self, data):
        """Validate the form and add it as one cluster holding every ticked account."""
        cid = data.get("id")
        if cid is not None and (type(cid) is not int or cid not in self.forward_clusters()):
            raise Problem("Cụm chuyển tiếp không còn tồn tại.")
        slots, slot, link, items, valid = self.forward_form(data, cid)
        if not valid:
            raise Problem("Không có nhóm hợp lệ để gửi.")
        if cid is None:
            cid = self.forward_add(slots, link, valid)
        else:
            self.forward_replace(cid, link, valid)
        bad = len(items) - len(valid)
        sessions = self.forward_sessions(cid)
        made = len(sessions)
        self.log_event("forward", f"Đã lưu cụm #{cid} · {len(valid)} nhóm · {made} tài khoản.")
        self.notice_tab="forward"
        self.notice = (f"{len(valid)} nhóm hợp lệ, {bad} dòng bỏ qua."
                       if bad else f"{len(valid)} nhóm hợp lệ.")
        if cid is not None and made > 1:
            self.notice_tab="forward"
            self.notice += f" Cụm #{cid} gồm {made} tài khoản."
        result = {"items": items, "valid": len(valid), "invalid": bad, "id": cid,
                  "ids": [cid], "created": 1, "slots": slots, "link": link}
        if data.get("compact") is True:
            result["session"] = sessions[0]["id"]
            result["revision"] = self._forward_revision(cid)
        else:
            result["status"] = self.forward_status()
        return result

    def forward_replace(self, cid, link, items):
        """Point an existing cluster at a new list: every session gets a new round.

        The accounts stay; only the post and the group list change, so each
        session starts the new list from the top on its own round.
        """
        if not items:
            raise Problem("Không có nhóm hợp lệ để gửi.")
        sessions = self.forward_sessions(cid)
        with self.db:
            self.db.execute("UPDATE forward_clusters SET link=? WHERE id=?", (link, cid))
            for session in sessions:
                round_no = self._forward_round()
                self.db.execute("DELETE FROM forward_group WHERE round=?",
                                (session["round"],))
                self.db.execute("UPDATE forward_sessions SET round=?, phase='ready',"
                                " reason='' WHERE id=?", (round_no, session["id"]))
                self._forward_seed(round_no, items)
        for session in sessions:
            self._forward_totals.pop(session["round"], None)
            self.forward_runs.pop(session["id"], None)
        self._forward_revisions.pop(cid, None)
        return cid

    def forward_status(self, saved=True, detail=None):
        """The cluster list, plus the picker list when asked.

        There is no first-cluster copy at the top level any more: a cluster is
        an aggregate, and every per-account fact lives under its sessions.
        """
        # The picker list walks the shelf, so it is built once and passed in.
        # A boolean means "build it if true", which keeps old callers working.
        saved = saved if isinstance(saved, list) else (self.forward_saved() if saved else [])
        ids = self.forward_clusters()
        clusters = [self.forward_cluster(cid, detail) for cid in ids]
        running = any(c["running"] for c in clusters)
        if running:
            phase = "running"
        elif any(c["phase"] == "paused" for c in clusters):
            phase = "paused"
        else:
            phase = "ready" if clusters else "idle"
        return {"saved": saved, "slots": [item["slot"] for item in saved],
                "clusters": clusters, "count": len(clusters),
                "running": running, "phase": phase}

    def forward_restore(self):
        """The first cluster's first session, in the old single-queue shape."""
        ids = self.forward_clusters()
        if not ids:
            return {"slot": 0, "link": "", "round": 0}
        link = self.db.execute("SELECT link FROM forward_clusters WHERE id=?",
                               (ids[0],)).fetchone()[0]
        sessions = self.forward_sessions(ids[0])
        if not sessions:
            return {"slot": 0, "link": link, "round": 0}
        return {"slot": sessions[0]["slot"], "link": link,
                "round": sessions[0]["round"]}

    def forward_saved(self):
        """Accounts the panel may offer: a usable session file plus API credentials."""
        files = self.registry.saved_files()
        if not files:
            return []
        bindings = self.registry.proxy_bindings()
        labels = {row["id"]: proxy_label(row) for row in self.registry.proxy_rows()}
        # Which cluster already owns an account, so the picker can mark it taken
        # instead of letting the user tick an account the backend will refuse.
        owner = self._forward_accounts()
        items = []
        # Only a slot with a session file on disk can be offered, so the shelf is
        # asked for exactly those. Turning all fifty thousand rows into dicts to
        # then throw most of them away cost about 290 ms per picker refresh.
        for row in self.registry.rows_of(files):
            n = row["slot"]
            if not self.credentials(n):
                continue
            if row.get("state") == "reauth" or row.get("health") in HEALTH_DEAD:
                continue
            items.append({"slot": n, "name": row["name"], "alias": row.get("alias") or "",
                          "username": row["username"],
                          "proxy": labels.get(bindings.get(n, 0), ""),
                          "cluster": owner.get(n, 0)})
        names = self.registry.group_names([item["slot"] for item in items])
        for item in items:
            item["groups"] = names.get(item["slot"], [])
        items.sort(key=lambda item: item["slot"])
        return items

    def forward_group_picks(self, gid):
        """The members of one group the forward picker may offer.

        Built on `forward_saved` so a group tick follows the same rule as the
        whole list: a usable session, API credentials, no dead or reauth
        account. Accounts already owned by a cluster stay in the answer with
        their cluster number, so the panel can say how many were skipped
        instead of quietly ticking fewer accounts than the group holds.
        """
        if not gid:
            return []
        members = set(self.registry.group_slots(gid))
        if not members:
            return []
        names = self.registry.group_names(sorted(members))
        picked = []
        for item in self.forward_saved():
            if item["slot"] not in members:
                continue
            picked.append({**item, "groups": names.get(item["slot"], [])})
        return picked

    def forward_start(self, data):
        op = data.get("do")
        compact = data.get("compact") is True
        # The compact panel pins every mutation to the snapshot that supplied
        # the button or editor. Legacy full-response callers still use ids.
        if compact or "revision" in data:
            cid = data.get("id")
            if op in ("start", "stop", "remove") or (op == "check" and cid is not None):
                if (type(cid) is not int or cid not in self._forward_revisions
                        or self._forward_revisions[cid] != data.get("revision")):
                    raise Problem("Cụm đã thay đổi hoặc đã bị xoá. Hãy mở lại cụm.")
            if op == "clear" and data.get("revisions", []) != [
                    self._forward_revision(c) for c in self.forward_clusters()]:
                raise Problem("Danh sách cụm đã thay đổi. Hãy kiểm tra lại.")
        if op == "status":
            return self.forward_status(saved=False, detail=0) if compact else self.forward_status()
        if op == "group":
            gid = data.get("group")
            if type(gid) is not int:
                raise Problem("Nhóm không còn tồn tại.")
            name = next((g["name"] for g in self.registry.groups() if g["id"] == gid), "")
            if not name:
                raise Problem("Nhóm không còn tồn tại.")
            picks = self.forward_group_picks(gid)
            return {"group": gid, "name": name, "picks": picks,
                    "free": [a["slot"] for a in picks if not a["cluster"]],
                    "taken": [a["slot"] for a in picks if a["cluster"]]}
        if op == "check":
            return self.forward_check(data)
        if op == "remove":
            cid = data.get("id")
            if type(cid) is not int or cid not in self.forward_clusters():
                raise Problem("Cụm chuyển tiếp không còn tồn tại.")
            self.forward_stop(cid, compact=True)
            self.forward_remove(cid)
            self.notice_tab="forward"
            self.notice = "Đã xoá cụm chuyển tiếp."
            return {} if compact else self.forward_status()
        if op == "clear":
            for cid in self.forward_clusters():
                self.forward_stop(cid, compact=True)
            self.forward_clear()
            self.notice_tab="forward"
            self.notice = "Đã xoá mọi cụm chuyển tiếp."
            return {} if compact else self.forward_status()
        if op == "stop":
            cid, sid = self._forward_pick(data)
            return self.forward_stop(cid, sid, compact=compact)
        if op != "start":
            raise Problem("Thao tác chuyển tiếp không hợp lệ.")
        cid, sid = self._forward_pick(data)
        sessions = [s for s in self.forward_sessions(cid) if sid in (None, s["id"])]
        for session in sessions:
            # Validate the entire selection before resetting a single round.
            slot = session["slot"]
            self._check_slot(slot, forward=True)
            path = self.folder / f"slot-{slot}.session"
            if not path.is_file() or not path.stat().st_size:
                raise Problem(f"Thiếu tệp phiên của tài khoản #{slot}.")
            if not self.credentials(slot):
                raise Problem(f"Tài khoản #{slot} chưa có API ID/Hash.")
        link = self.db.execute("SELECT link FROM forward_clusters WHERE id=?",
                               (cid,)).fetchone()[0]
        if data.get("groups"):
            # A new list (or the edited one): validate it like "check".
            self.forward_check({**data, "id": cid, "compact": True})
        else:
            if not link:
                raise Problem("Hãy kiểm tra danh sách trước khi bắt đầu.")
            if not sessions:
                raise Problem("Cụm chưa có tài khoản nào để gửi.")
            reset = []
            for session in sessions:
                if (self.forward_runs.get(session["id"]) or {}).get("running"):
                    raise Problem("Tài khoản này đang gửi. Hãy dừng trước khi chạy lượt mới.")
                counts = self._forward_counts(session["round"])
                if not counts["total"]:
                    raise Problem("Chưa có danh sách nào để bắt đầu.")
                if counts["pending"] != counts["total"] or counts["noted"]:
                    reset.append(session)
            for session in reset:
                self._forward_reseed(session, restart=True)
        return self._forward_begin(cid, data.get("gap"), data.get("retry_wait"), sid,
                                   compact=compact)

    def _forward_pick(self, data):
        """(cluster, session) this action is about.

        The panel always names the cluster; "session" narrows it to one account
        inside that cluster. Without an id the first cluster answers, the way a
        single-cluster caller has always worked.
        """
        cid = data.get("id")
        if cid is None:
            ids = self.forward_clusters()
            if not ids:
                raise Problem("Chưa có cụm chuyển tiếp nào.")
            cid = ids[0]
        if type(cid) is not int or cid not in self.forward_clusters():
            raise Problem("Cụm chuyển tiếp không còn tồn tại.")
        sid = data.get("session")
        if sid is None:
            return cid, None
        if type(sid) is not int or sid not in [s["id"] for s in self.forward_sessions(cid)]:
            raise Problem("Phiên chuyển tiếp không còn tồn tại.")
        return cid, sid

    def _forward_reseed(self, session, *, restart=False):
        """Move the saved list to a fresh round entirely inside SQLite."""
        sid, old = session["id"], session["round"]
        round_no = self._forward_round()
        with self.db:
            total = self.db.execute(
                "UPDATE forward_group SET round=?, state='pending', note='', at=0,"
                " title=CASE WHEN ? THEN '' ELSE title END WHERE round=?",
                (round_no, restart, old)).rowcount
            if not total:
                return 0
            if restart:
                self.db.execute("UPDATE forward_sessions SET round=?, phase='ready', reason=''"
                                " WHERE id=?", (round_no, sid))
            else:
                self.db.execute("UPDATE forward_sessions SET round=? WHERE id=?", (round_no, sid))
        self._forward_totals.pop(old, None)
        if sid in self.forward_runs:
            self.forward_runs[sid]["round"] = round_no
        return total

    def _forward_begin(self, cid, gap=None, retry_wait=None, sid=None, *, compact=False):
        """Start the run task of one session, or of every session in a cluster.

        "gap" and "retry_wait" exist only so tests can skip the long pauses;
        the panel never sends them, so a real run always waits 150-180s between
        groups and 30s before a network retry.
        """
        link = self.db.execute("SELECT link FROM forward_clusters WHERE id=?",
                               (cid,)).fetchone()[0]
        if not link:
            raise Problem("Hãy chọn bài viết và tài khoản gửi.")
        sessions = [s for s in self.forward_sessions(cid) if sid in (None, s["id"])]
        if not sessions:
            raise Problem("Cụm chưa có tài khoản nào để gửi.")
        started = []
        total = 0
        for session in sessions:
            if (self.forward_runs.get(session["id"]) or {}).get("running"):
                continue
            slot = session["slot"]
            state = {"id": session["id"], "cluster": cid, "session": session["id"],
                     "phase": "running", "round": session["round"], "running": True,
                     "next_in": 0, "hold": "", "reason": "", "sent": 0, "failed": 0,
                     "slot": slot, "gap": tuple(gap) if gap else FORWARD_GAP,
                     "retry_wait": retry_wait}
            self.forward_runs[session["id"]] = state
            self.forward_set(session["id"], "running", "")
            task = asyncio.create_task(self._forward_run(state, link))
            self.forward_tasks[session["id"]] = task
            self._forward_jobs[task] = slot
            task.add_done_callback(lambda t, sid=session["id"]: self._forward_done(sid, t))
            started.append(session)
            waiting = self._forward_counts(session["round"])["pending"]
            total += waiting
            self.log_event("forward", f"Bắt đầu cụm #{cid} · tài khoản #{slot}"
                                      f" · {waiting} nhóm chờ.")
        self.notice_tab="forward"
        if len(started) > 1:
            self.notice = (f"Đang chuyển tiếp bằng {len(started)} tài khoản vào "
                           f"{total} lượt nhóm, mỗi lần cách nhau 150–180 giây.")
        else:
            self.notice = (f"Đang chuyển tiếp vào {total} nhóm còn lại, "
                           "mỗi lần cách nhau 150–180 giây.")
        result = {"running": True, "total": total, "id": cid,
                  "round": started[0]["round"] if started else 0,
                  "sessions": [s["id"] for s in started]}
        if compact:
            result["revision"] = self._forward_revision(cid)
        else:
            result["status"] = self.forward_status()
        return result

    def _forward_done(self, sid, task):
        # A task cancelled before its first step never enters its finally.
        self._forward_jobs.pop(task, None)
        if self.forward_tasks.get(sid) is task:
            self.forward_tasks.pop(sid)

    def _forward_cancel(self, sid):
        state = self.forward_runs.get(sid)
        if not state:
            return
        task = self.forward_tasks.get(sid)
        # Only the first stop interrupts the run. Repeated stops must let the
        # file copy and disconnect finish, even during application shutdown.
        if state["running"] and task and not task.done() and not task.cancelling():
            if task is not asyncio.current_task(loop=task.get_loop()):
                task.cancel()
        state.pop("deadline", None)
        state.update(running=False, phase="paused", next_in=0, hold="", reason="")

    def forward_stop(self, cid=None, sid=None, *, compact=False):
        """Stop one session, one cluster's sessions, or everything.

        Stopping a session must not touch its siblings: that is the whole point
        of one account per session, and of a cluster that only holds them.
        """
        if sid is not None:
            pairs = [(self.forward_session(sid)["cluster"], sid)]
        elif cid is not None:
            pairs = [(cid, s["id"]) for s in self.forward_sessions(cid)]
        else:
            pairs = [(cid, s["id"]) for cid in self.forward_clusters()
                     for s in self.forward_sessions(cid)]
        for _cid, one in pairs:
            self._forward_cancel(one)
            with suppress(Exception):
                self.forward_set(one, "paused", "")
            with suppress(Exception):
                session = self.forward_session(one)
                self.log_event("forward", f"Đã dừng tài khoản #{session['slot']}"
                                          f" (cụm #{session['cluster']}).")
        self.notice_tab="forward"
        self.notice = "Đã dừng chuyển tiếp. Tiến độ được giữ nguyên; bấm Bắt đầu để chạy lại từ đầu."
        result = {"running": False, "id": (sid or cid or 0)}
        if not compact:
            result["status"] = self.forward_status()
        return result

    async def _forward_connect(self, client):
        """Make sure the session still has a live connection, reconnecting if not.

        The gap between two sends is 150-180 seconds, long enough for the proxy
        to drop an idle socket. Telethon then fails every call on that dead
        connection, which showed up as "Mất kết nối tới Telegram" on every group
        after the first two even though all the links were alive and joinable
        through the same proxy. Checking before each send turns that into one
        reconnect instead of a whole pass of skipped groups.

        An unavailable connection follows the caller's network retry policy.
        A FloodWait must reach the same account-wide hold as any other RPC.
        """
        alive = getattr(client, "is_connected", None)
        if alive is not None and alive():
            return True
        # Reconnecting is routine and belongs to the session detail; writing a
        # top-of-tab notice here would overwrite the round's own message.
        with suppress(Exception):
            await _close_client(client)
        try:
            await asyncio.wait_for(client.connect(), FORWARD_TIMEOUT * 2)
        except errors.FloodWaitError:
            raise
        except Exception:
            return False
        return alive is None or alive()

    def _forward_round_log(self, state, slot):
        """One line per finished round: how many groups took the post, how many did not.

        The rows are read before `forward_cycle` clears them, and the message
        carries counts only: a skip is never named in the log.
        """
        counts = self._forward_counts(state["round"])
        sent, skipped = counts["done"], counts["skipped"]
        self.log_event("forward",
                       f"Tài khoản #{slot} xong vòng: {sent} đã gửi, {skipped} bỏ qua.")

    async def _forward_run(self, state, link):
        # A quick stop/start must not open two copies of the same login.
        # Locks are shared only by runs for that slot and expire with them.
        async with self._forward_locks.setdefault(state["slot"], asyncio.Lock()):
            if state["running"]:
                await self._forward_passes(state, link)

    async def _forward_passes(self, state, link):
        """Run passes over one session's list until stopped.

        One task per account: its own client, its own round, its own waits. The
        cluster around it is only a label the panel groups the sessions under.
        """
        sid, slot = state["id"], state["slot"]
        scratch = client = None
        try:
            await self._release_held(slot)
            scratch = Path(tempfile.mkdtemp(prefix="dexter-forward-"))
            copy = scratch / "forward.session"
            # Cancelling to_thread alone leaves the writer running on Windows.
            writer = asyncio.create_task(asyncio.to_thread(
                self._copy_session, self.folder / f"slot-{slot}.session", copy))
            try:
                await asyncio.shield(writer)
            except asyncio.CancelledError:
                await asyncio.gather(writer, return_exceptions=True)
                raise
            options = dict(connection_retries=2, request_retries=1, flood_sleep_threshold=0,
                           receive_updates=False, raise_last_call_error=True, device_model="DEXTER Backend")
            proxy = await self.proxy_for_run(slot)
            if proxy:
                options["proxy"] = proxy
            client = self.factory(str(copy), *self.credentials(slot), **options)
            authorized = False
            while state["running"]:
                try:
                    await asyncio.wait_for(client.connect(), FORWARD_TIMEOUT * 2)
                    authorized = await asyncio.wait_for(
                        client.is_user_authorized(), FORWARD_TIMEOUT)
                    break
                except errors.FloodWaitError as exc:
                    # Even the first authorization check can hit an account-wide
                    # wait; hold and retry it instead of halting the cluster.
                    await self._forward_hold(state, exc)
            if not state["running"]:
                return
            if not authorized:
                self.registry.state(slot, "reauth")
                self._forward_halt(state, "Phiên đã bị thu hồi. Đăng nhập lại tài khoản này.")
                return
            source = await self._forward_source(client, link, state)
            if source is None or not state["running"]:
                return
            while state["running"]:
                round_no = state["round"]
                # These keys live across long sleeps. Links, titles, notes and
                # timestamps belong only to the detail view.
                targets = [r[0] for r in self.db.execute(
                    "SELECT key FROM forward_group WHERE round=? AND state='pending'"
                    " ORDER BY at,key", (round_no,))]
                if not targets:
                    break
                random.shuffle(targets)
                passed = 0
                for key in targets:
                    if not state["running"]:
                        return
                    result = await self._forward_one(client, state, round_no, key, source)
                    if result == "halt":
                        return
                    if result == "sent":
                        passed += 1
                        # The gap is measured from a finished send to the next
                        # one, across rounds too, so a new round never starts
                        # with two messages back to back.
                        state["next_in"] = random.randint(*state.get("gap") or FORWARD_GAP)
                        self.notice_tab="forward"
                        self.notice = (f"Đã gửi {state['sent']} nhóm. "
                                       f"Nhóm kế tiếp sau {state['next_in']} giây.")
                        await self._forward_wait(state, state["next_in"])
                if not state["running"]:
                    return
                if passed == 0:
                    # Nobody took the post this pass: usually the source channel
                    # blocks forwarding. Wait the normal gap and rebuild rather
                    # than hammering Telegram or killing the cluster.
                    wait = state.get("gap") or FORWARD_GAP
                    state["next_in"] = random.randint(*wait)
                    self.log_event("forward", f"Tài khoản #{slot}: không nhóm nào"
                                              f" nhận bài, chờ {state['next_in']} giây"
                                              " rồi dựng vòng mới.", "warn")
                    self.notice_tab="forward"
                    self.notice = ("Không nhóm nào nhận được bài ở vòng này. "
                                   f"Thử lại sau {state['next_in']} giây.")
                    await self._forward_wait(state, state["next_in"])
                    if not state["running"]:
                        return
                    self._forward_round_log(state, slot)
                    total = self.forward_cycle(sid)
                    state["sent"] = 0
                    state["failed"] = 0
                    state["retried"] = 0
                    self.notice_tab="forward"
                    self.notice = f"Chưa nhóm nào nhận được bài. Đã dựng lại vòng {total} nhóm."
                    continue
                # A full pass is done: clear it and shuffle a fresh round.
                self._forward_round_log(state, slot)
                total = self.forward_cycle(sid)
                state["sent"] = 0
                state["failed"] = 0
                state["retried"] = 0
                self.notice_tab="forward"
                self.notice = f"Xong một vòng, đã dựng vòng mới {total} nhóm."
        except asyncio.CancelledError:
            state["phase"] = "paused"
            raise
        except Exception as exc:
            self._forward_halt(state, f"{type(exc).__name__}: {_probe_text(exc)}")
        finally:
            state["running"] = False
            if client is not None:
                with suppress(Exception):
                    await _close_client(client)
            if scratch is not None:
                self._wipe(copy)
                with suppress(OSError):
                    scratch.rmdir()
            if state["phase"] == "running":
                state["phase"] = "paused"
            if self.forward_runs.get(sid) is state:
                with suppress(Exception):
                    self.forward_set(sid, state["phase"], state.get("reason") or "")

    async def _forward_source(self, client, link, state):
        """Resolve the shared link in this session without consuming a target."""
        parts = _post_parts(link)
        if not parts:
            self._forward_halt(state, "Link bài viết không hợp lệ. Cần link dạng t.me/kenh/123.")
            return None
        name, post_id = parts
        label = f"Tài khoản #{state['slot']} (cụm #{state['cluster']})"
        attempts = 0
        while state["running"]:
            try:
                if attempts and not await self._forward_connect(client):
                    raise ConnectionError()
                source = await asyncio.wait_for(client.get_entity(name), FORWARD_TIMEOUT)
            except errors.FloodWaitError as exc:
                await self._forward_hold(state, exc)
                continue
            except errors.UnauthorizedError:
                self.registry.state(state["slot"], "reauth")
                self._forward_halt(state, "Phiên đã bị thu hồi. Đăng nhập lại tài khoản này.")
                return None
            except (errors.ChannelPrivateError, errors.ForbiddenError):
                self._forward_halt(state, "Tài khoản không có quyền truy cập kênh nguồn.")
                return None
            except Exception as exc:
                if (isinstance(exc, errors.UsernameNotOccupiedError) or
                        isinstance(exc.__cause__, errors.UsernameNotOccupiedError)):
                    reason = "Telegram không tìm thấy tên kênh nguồn cho tài khoản này."
                elif isinstance(exc, (ValueError, errors.ChannelInvalidError)):
                    reason = "Phiên này chưa tìm thấy kênh nguồn."
                elif isinstance(exc, (asyncio.TimeoutError, errors.TimedOutError)):
                    reason = "Hết thời gian chờ mở kênh nguồn."
                elif _forward_transient(exc):
                    reason = "Lỗi kết nối Telegram khi mở kênh nguồn."
                else:
                    self._forward_halt(state, "Không mở được kênh nguồn: " + _post_error(exc))
                    return None
            else:
                if attempts:
                    self.log_event("forward", f"{label} đã mở được kênh nguồn, tiếp tục gửi.")
                return source, post_id
            attempts += 1
            seconds = max(1, random.randint(*state["gap"]))
            state.update(hold="source", reason=reason, next_in=seconds)
            self.log_event("forward", f"{label} · lần {attempts}: {reason} "
                           f"Thử lại sau {_forward_span(seconds)}.", "warn")
            try:
                await self._forward_wait(state, seconds)
            finally:
                state.update(hold="", reason="", next_in=0)
        return None

    async def _forward_one(self, client, state, round_no, key, source):
        """One group's send, following the error table in the spec.

        Returns "sent", "skipped" (that group is lost, the run goes on) or
        "halt" (the whole run stops and keeps the rest of the queue).
        """
        attempt = 0
        while True:
            if not state["running"]:
                return "halt"
            try:
                # The socket may have died during the gap since the last send;
                # reconnect first so this group is not lost to a dead connection.
                if not await self._forward_connect(client):
                    raise ConnectionError()
                entity = await asyncio.wait_for(
                    self._forward_chat(client, state["slot"], key), FORWARD_TIMEOUT)
                # A real forward, not a link: the group sees
                # "Được chuyển tiếp từ <kênh>" exactly like a person pressing
                # Chuyển tiếp, and Telegram builds no preview card for it.
                await asyncio.wait_for(
                    client.forward_messages(entity, source[1], source[0]), FORWARD_TIMEOUT)
            except errors.FloodWaitError as exc:
                # FloodWaitError limits the whole account, not just this group:
                # trying the next group at once only collects more waits. Hold
                # the cluster, keep the row pending and retry the same group
                # after the wait expires.
                if not await self._forward_hold(state, exc):
                    return "halt"
                continue
            except errors.UserBannedInChannelError:
                self.registry.health(state["slot"], "blocked", "Bị chặn gửi tin trong nhóm.")
                self._forward_halt(state, "Tài khoản bị chặn gửi tin trong nhóm.")
                return "halt"
            except (errors.AuthKeyUnregisteredError, errors.SessionRevokedError,
                    errors.UnauthorizedError):
                self.registry.state(state["slot"], "reauth")
                self._forward_halt(state, "Phiên đã bị thu hồi. Đăng nhập lại tài khoản này.")
                return "halt"
            except ForwardSkip as exc:
                return self._forward_skip(state, round_no, key, str(exc))
            except Exception as exc:
                if attempt < FORWARD_RETRY and _forward_transient(exc):
                    # A dropped connection is not the group's fault: give the
                    # same send one more chance after a short pause.
                    attempt += 1
                    wait = state.get("retry_wait")
                    wait = FORWARD_RETRY_WAIT if wait is None else wait
                    state["next_in"] = wait
                    self.log_event("forward", f"Tài khoản #{state.get('slot', 0)}:"
                                              f" lỗi mạng, thử lại sau {wait} giây.", "warn")
                    await self._forward_wait(state, wait)
                    if not state["running"]:
                        return "halt"
                    continue
                if _forward_transient(exc):
                    # Even the retry lost the network. Keep the group for the
                    # next round instead of dropping it for good: meanwhile the
                    # other groups of this pass still get their turn.
                    return self._forward_retry(state, round_no, key)
                # A group that refuses one message (left, banned, no rights)
                # is skipped by name; it must never stop the whole run.
                return self._forward_skip(state, round_no, key, _post_error(exc))
            self.forward_mark(round_no, key, "sent", "")
            state["sent"] += 1
            return "sent"

    def _forward_retry(self, state, round_no, key):
        """Keep a group whose send lost the network for the next round.

        The row goes back to "pending" with a short note, so the group is tried
        again when the list is rebuilt. It is deliberately not "skipped": a dead
        socket says nothing about the group.
        """
        state["retried"] = state.get("retried", 0) + 1
        self.forward_mark(round_no, key, "pending", "Mất kết nối tới Telegram.")
        # The row's own note says what happened; the top bar stays quiet and
        # never shows a group link or username.
        self.log_event("forward", f"Tài khoản #{state.get('slot', 0)}: mất kết nối,"
                                  " để lại nhóm cho vòng sau.", "warn")
        return "retry"

    def _forward_skip(self, state, round_no, key, note):
        state["failed"] += 1
        self.forward_mark(round_no, key, "skipped", note)
        return "skipped"

    async def _forward_chat(self, client, slot, key):
        """The chat behind one queue key, joining a public group on the way.

        A public name is resolved as usual, then joined: these lists are public
        groups the user is not in yet, and Telegram refuses a send from an
        account that has not joined. An account already in the group answers
        "already a participant", which is a normal reply, not a failure.

        Private links use an invite hash. A preview alone does not confirm
        membership or permission to forward.
        """
        kind, _, value = key.partition(":")
        if kind == "username":
            return await self._forward_join(client, slot, value)
        if kind == "id":
            # t.me/c/<id> carries no username and no access hash. The group must
            # be one the account has already joined, so look it up in its chat
            # list instead of asking Telethon to resolve a bare number.
            target = int(value)
            async for dialog in client.iter_dialogs():
                entity = getattr(dialog, "entity", None)
                if getattr(entity, "id", None) == target:
                    return entity
            raise ForwardSkip("Không tìm thấy nhóm trong danh sách đã tham gia.")
        if kind != "invite" or not value:
            raise ForwardSkip("Link nhóm không hợp lệ.")
        return await self._forward_invite(client, value)

    async def _forward_invite(self, client, value):
        """Resolve a supplied private link without treating a peek as a join."""
        try:
            preview = await client(functions.messages.CheckChatInviteRequest(value))
            if isinstance(preview, types.ChatInviteAlready):
                return preview.chat
            peek = getattr(preview, "chat", None)
            if getattr(preview, "request_needed", False) or getattr(peek, "join_request", False):
                raise ForwardSkip("Nhóm riêng tư cần quản trị viên phê duyệt.")
            if getattr(preview, "subscription_pricing", None):
                raise ForwardSkip("Nhóm yêu cầu đăng ký trả phí.")
            try:
                result = await client(functions.messages.ImportChatInviteRequest(value))
            except errors.UserAlreadyParticipantError:
                # Membership changed between the preview and the join.
                pass
            else:
                chats = getattr(result, "chats", None) or []
                if (len(chats) == 1 and isinstance(chats[0], (types.Chat, types.Channel))
                        and not chats[0].left and (peek is None or peek.id == chats[0].id)):
                    return chats[0]
            # Updates can contain no chat or several chats. Only use the
            # membership confirmed for this same hash in that case.
            confirmed = await client(functions.messages.CheckChatInviteRequest(value))
            if isinstance(confirmed, types.ChatInviteAlready):
                return confirmed.chat
            raise ForwardSkip("Chưa xác nhận được tài khoản đã tham gia nhóm.")
        except errors.InviteHashExpiredError:
            raise ForwardSkip("Link mời đã hết hạn.")
        except (errors.InviteHashInvalidError, errors.InviteHashEmptyError):
            raise ForwardSkip("Link mời không hợp lệ.")
        except (errors.ChannelsTooMuchError, errors.UserChannelsTooMuchError):
            raise ForwardSkip("Tài khoản đã chạm giới hạn nhóm, không vào được nhóm này.")
        except errors.InviteRequestSentError:
            raise ForwardSkip("Đã gửi yêu cầu tham gia, chưa được duyệt.")

    async def _forward_join(self, client, slot, name):
        """The public group behind a name, joined first if the account is out.

        Only the run's own client remembers what it joined, so a new round of the
        same cluster does not ask Telegram to join a group it is already in.
        Everything Telegram calls permanent is a skip with a reason the panel can
        show; a network error is left alone so the caller retries the send.
        """
        entity = await client.get_entity(name)
        joined = getattr(client, "_dexter_joined", None)
        if joined is None:
            joined = set()
            with suppress(AttributeError):
                client._dexter_joined = joined
        if name in joined:
            return entity
        from telethon.tl.functions.channels import JoinChannelRequest
        try:
            await client(JoinChannelRequest(entity))
        except errors.UserAlreadyParticipantError:
            pass
        except errors.ChannelsTooMuchError:
            raise ForwardSkip("Tài khoản đã chạm giới hạn nhóm, không vào được nhóm này.")
        except errors.InviteRequestSentError:
            raise ForwardSkip("Đã gửi yêu cầu tham gia, chưa được duyệt.")
        except (errors.ChannelPrivateError, errors.ChatForbiddenError):
            raise ForwardSkip("Nhóm riêng tư, tài khoản không tự vào được.")
        except errors.ChannelInvalidError:
            raise ForwardSkip("Link nhóm không hợp lệ.")
        joined.add(name)
        return entity

    def _forward_halt(self, state, reason):
        state["running"] = False
        state["phase"] = "paused"
        state["hold"] = ""
        state["reason"] = reason
        self.log_event("forward", f"Tài khoản #{state.get('slot', 0)}"
                                  f" (cụm #{state.get('cluster', 0)}) dừng: {reason}",
                       "error")
        self.notice_tab="forward"
        self.notice = reason

    async def _forward_hold(self, state, exc):
        """Wait out an account-wide FloodWait without dropping or skipping a group.

        FloodWaitError limits the whole account, so trying the next group while
        it is active only collects more waits and can rebuild rounds in a loop.
        The current row stays pending, the cluster shows the notice and a
        countdown, and it retries the same group when the wait expires. Dừng
        still cancels the task at once.
        """
        seconds = max(1, int(getattr(exc, "seconds", 0) or 0))
        state["hold"] = "flood"
        state["next_in"] = seconds
        state["reason"] = _forward_flood_reason(seconds)
        self.log_event("forward", f"Tài khoản #{state.get('slot', 0)}"
                                  f" (cụm #{state.get('cluster', 0)}) chờ Telegram"
                                  f" {_forward_span(seconds)}.", "warn")
        self.notice_tab = "forward"
        self.notice = state["reason"]
        try:
            await self._forward_wait(state, seconds)
        finally:
            state["hold"] = ""
            state["reason"] = ""
            state["next_in"] = 0
        if state["running"]:
            self.log_event("forward", f"Tài khoản #{state.get('slot', 0)}"
                                      f" (cụm #{state.get('cluster', 0)}) tự chạy tiếp"
                                      " sau khi hết đợi.")
        return bool(state["running"])

    def forward_cycle(self, sid):
        """A finished list is replaced by a fresh round of the same groups.

        Only this session's rows move: a new round number is claimed from the
        table, the session is pointed at it, and the old rows go away. A
        sibling session is on its own round and is not touched.
        """
        try:
            session = self.forward_session(sid)
        except Problem:
            return 0
        return self._forward_reseed(session)

    async def _forward_wait(self, state, seconds):
        """Dừng cancels the sleep. Only a reader needs the live countdown."""
        end = state["deadline"] = time.monotonic() + seconds
        try:
            while state["running"] and (left := end - time.monotonic()) > 0:
                await asyncio.sleep(left)
        finally:
            state.pop("deadline", None)
            state["next_in"] = 0

    @staticmethod
    def _copy_session(source, target):
        data = Path(source).read_bytes()
        Path(target).write_bytes(data)
        return target

    @staticmethod
    def _wipe(path):
        for suffix in ("", "-journal", "-wal", "-shm"):
            with suppress(OSError):
                Path(str(path) + suffix).unlink(missing_ok=True)

    def _phase(self, n, phase):
        """Record the step one file of an import is on, since a batch runs many."""
        job = self._jobs.get(n) or self.job
        if job:
            job["phase"] = phase

    async def forget(self, n):
        """Remove an account from DEXTER only: drop the row, the local files and
        the in-memory client. Telegram is never told, so the phone stays signed in."""
        await self._forget_accounts([n])
        self.notice_tab="manager"
        self.notice = f"Phiên {n:02d} · Đã xoá khỏi DEXTER. Telegram vẫn giữ đăng nhập trên điện thoại."
        return True

    async def _forget_accounts(self, targets):
        slots = set(targets)
        if self.job and self.job["slot"] in slots:
            raise Problem("Tài khoản đang đăng nhập. Hãy hủy lượt đăng nhập trước khi xoá.")
        if (slots.intersection(self.tasks) or slots.intersection(self.reserved)
                or self.bulk and self.bulk["running"] and slots.intersection(self.bulk["slots"])):
            raise Problem("Tài khoản đang xử lý, vui lòng chờ trước khi xoá.")
        self.reserved.update(slots)
        try:
            # Stop every selected run before waiting for the first socket.
            # A removed cluster may also have an older private copy in flight.
            for sid, state in list(self.forward_runs.items()):
                if state["slot"] in slots:
                    self._forward_cancel(sid)
            await asyncio.gather(*(asyncio.shield(t) for t, slot in self._forward_jobs.items()
                                   if slot in slots), return_exceptions=True)
            for n in targets:
                await self._release_held(n)
                self._forget_slot(n)
        except (sqlite3.Error, OSError):
            raise Problem("Không xoá được tài khoản. Hãy đóng bản DEXTER cũ rồi thử lại.")
        finally:
            self.reserved.difference_update(slots)

    def _forget_slot(self, n):
        # Look up the membership again after draining. Both numeric ids can be
        # reused by another window while a cancelled writer finishes closing.
        member = self.db.execute("SELECT id,cluster,round FROM forward_sessions WHERE slot=?",
                                 (n,)).fetchone()
        path = self.folder / f"slot-{n}.session"
        path.unlink(missing_ok=True)
        self._wipe(path)
        with self.db:
            if member:
                sid, cid, round_no = member
                self.db.execute("DELETE FROM forward_group WHERE round=?", (round_no,))
                self.db.execute("DELETE FROM forward_sessions WHERE id=?", (sid,))
                self.db.execute("DELETE FROM forward_clusters WHERE id=? AND NOT EXISTS"
                                " (SELECT 1 FROM forward_sessions WHERE cluster=?)", (cid, cid))
            self.db.execute("DELETE FROM paused WHERE slot=?", (n,))
            self.registry.remove_rows(n)
        if member:
            self._forward_revisions.pop(cid, None)
            self._forward_totals.pop(round_no, None)
            self.forward_runs.pop(sid, None)
            self.forward_tasks.pop(sid, None)
        self.private.pop(n, None)
        self.last_result.pop(n, None)
        with suppress(OSError):
            (self.folder / f"config-{n}").rmdir()
        self.log_event("account", f"Đã xoá tài khoản slot #{n}.")

    async def forget_many(self, data):
        targets = self.targets(data, "xoá")
        await self._forget_accounts(targets)
        done = len(targets)
        self.notice_tab="manager"
        self.notice = f"Đã xoá {done} tài khoản khỏi DEXTER. Telegram vẫn giữ đăng nhập trên điện thoại."
        return done

    def configure(self,data):
        number, key = data.get("api_id"), data.get("api_hash")
        if not isinstance(number,str) or not isinstance(key,str):
            raise Problem("Hãy nhập cả API ID và API Hash.")
        cfg = check_config(number.strip(),key.strip())
        if cfg == self.config:
            return
        if self.config and data.get("replace") is not True:
            raise Problem("API đã được lưu. Chọn Thay đổi API trong Cài đặt để cập nhật.")
        if self.job or self.tasks:
            raise Problem("Hãy đợi thao tác đang chạy hoàn tất rồi lưu lại.")
        write_config(self.folder/"app.cfg", cfg, read_workers(self.folder/"app.cfg"))
        self.config=cfg
        self.workers=resolve_workers(read_workers(self.folder/"app.cfg"))
        self.log_event("account", "Đã lưu API ID/Hash.")
        self.notice_tab="settings"
        self.notice="Đã lưu API trên backend."

    def set_autostart(self, enabled):
        """Turn the Windows startup entry on or off.

        Nothing is cached: the registry is the record, so the next snapshot
        reads back what Windows will really run at sign-in.
        """
        if type(enabled) is not bool:
            raise Problem("Chọn bật hoặc tắt tự khởi động cùng Windows.")
        applied = autostart_apply(enabled)
        if applied != enabled:
            raise Problem("Không sửa được mục khởi động cùng Windows.")
        self.notice_tab="settings"
        self.notice = ("Đã bật tự khởi động cùng Windows." if applied
                       else "Đã tắt tự khởi động cùng Windows.")
        return applied

    def next_free(self, known=None):
        known = self.registry.slots() if known is None else known
        # A legacy profile can have a queue for an account already forgotten.
        used = known | set(self.tasks) | self.reserved | self._forward_accounts().keys()
        for n in range(1, MAX_SLOTS + 1):
            if n in used:
                continue
            if (self.folder / f"slot-{n}.session").exists():
                with self.registry.db:
                    self.registry.db.execute("INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                                               " VALUES(?, '', '', 'saved', 0)", (n,))
                known.add(n)
                continue
            return n
        return 0

    def reuse(self, key_id):
        """A busy key cannot be imported again under another account number."""
        if not key_id:
            return 0
        if key_id in self._writing_keys:
            raise Problem("Tệp phiên này đang được nhập, vui lòng chờ.")
        slot = self.registry.keyed().get(key_id, 0)
        if slot:
            self._check_slot(slot)
        return slot

    def check_import_close(self, value):
        """Remember whether an imported account is closed after its health check.

        The panel sends this with every chunk; the setting outlives a restart so
        a stored choice does not flip back on the next launch.
        """
        if value is None:
            return self.import_close
        if type(value) is not bool:
            raise Problem("Lựa chọn đóng kết nối sau khi nhập không hợp lệ.")
        self.import_close_set = True
        if value != self.import_close:
            self.import_close = value
            self.registry.set_setting("import_close", "1" if value else "0")
        return value

    def import_worker(self):
        """Parallel logins allowed in one import chunk, read from app.cfg.

        Import and the interactive login share the same small budget: a huge
        chunk of files all dialling Telegram at once would trip the account
        rate limits far sooner than it saves time.
        """
        return max(1, min(self.worker("import"), self.worker("spambot")))

    def held_imports(self):
        """True while an import batch still has a file in flight."""
        return bool(self._jobs) or bool(self.imports and self.imports["running"])

    def import_done(self):
        if self.imports and not self.imports["running"]:
            self.imports["items"]=self.imports["items"][:IMPORT_REPORT]
            self.imports["hidden"]=max(0,self.imports["done"]-len(self.imports["items"]))
        return self.imports

    async def _import_one(self,item,name):
        """Import one file and return the row the panel shows for it."""
        if not self.imports or not self.imports["running"]:
            return {"name":name,"error":"Đã dừng theo yêu cầu."}
        try:
            if not isinstance(item,dict):
                raise Problem("Tệp không hợp lệ.")
            n=await self.import_session(item)
        except Problem as exc:
            return self._import_failed(name,str(exc))
        except Exception:
            return self._import_failed(name,"Không đọc được tệp phiên này.")
        self.last_result.pop(n,None)
        with suppress(Exception):
            task=self.tasks.get(n)
            if task:
                await asyncio.wait_for(asyncio.shield(task),120)
        # release() may already have dropped the finished task, so the outcome
        # is kept on the backend until this file is accounted for.
        outcome=self.last_result.pop(n,{})
        # An imported account is closed after its health check, so a client in
        # self.clients cannot be the sign of success any more. run() reports
        # its own outcome instead.
        if outcome.get("ok"):
            self.imports["done"]+=1
            self.imports["ok"]+=1
            # The group is attached after the account exists, and only to a
            # successful file: a broken session never joins a group.
            if self.import_group:
                self.registry.group_assign(self.import_group,[n],True)
            self._import_record({"name":name,"slot":n})
            return {"name":name,"slot":n}
        return self._import_failed(name,outcome.get("message")
                                   or "Không đăng nhập được bằng tệp này.")

    def _import_failed(self,name,reason):
        self.imports["done"]+=1
        self.imports["failed"]+=1
        self._import_record({"name":name,"error":reason})
        return {"name":name,"error":reason}

    def _import_record(self,item):
        # Kept only while a run exists; the panel reads import_state() instead,
        # but the note and older callers still rely on this flat list.
        if self.imports is not None and len(self.imports["items"])<IMPORT_REPORT:
            self.imports["items"].append(item)
        return item

    def import_abort(self):
        if self.imports and self.imports["running"]:
            self.imports["running"]=False
            # Anything still queued or in flight is reported as stopped, so the
            # counts add up before the run task unwinds.
            self.import_more=False
            self.import_queue.clear()
            if self.import_task:
                self.import_task.cancel()
            left=self.imports["total"]-self.imports["done"]
            if left>0:
                self.imports["failed"]+=left
                self.imports["done"]=self.imports["total"]
                # The report is built from import_results now, so the stop reason
                # has to land there: a flattened items list alone is invisible.
                row={"name":"","error":"Lượt nhập đã dừng giữa chừng."}
                self._import_record(row)
                self.import_results[self.import_next]={"n":self.import_next,"item":row}
                self.import_next+=1
        return self.imports

    def import_many(self,data):
        """Queue a whole selection and return at once.

        A selection of tens of thousands of files cannot ride on one HTTP reply:
        the panel would wait minutes and the process would hold every result.
        The queue is drained by import_task at a bounded width, and the panel
        polls import_state() for progress.
        """
        batch=data.get("files")
        if not isinstance(batch,list) or not batch:
            raise Problem("Hãy chọn ít nhất một tệp phiên.")
        if len(batch)>IMPORT_LIMIT:
            raise Problem(f"Mỗi lượt nhập tối đa {IMPORT_LIMIT} tệp.")
        if "close" in data:
            self.check_import_close(data.get("close"))
        first=data.get("first") is True or not self.imports
        if first:
            # A new run takes its group from this request, so a later run that
            # sends none never inherits the previous choice.
            self.import_group=_group_arg(data) if "group" in data else 0
            if self.import_group and not any(g["id"]==self.import_group
                                             for g in self.registry.groups()):
                raise Problem("Nhóm không còn tồn tại.")
            if self.import_task or (self.imports and self.imports["running"]):
                raise Problem("Đang nhập phiên khác. Vui lòng chờ.")
            if self.job:
                raise Problem("Đã có một lượt đăng nhập. Hoàn tất hoặc hủy để tiếp tục.")
            if not self.credentials(0):
                raise Problem("Nhập API ID và API Hash trong Cài đặt → API Telegram.")
            total=data.get("total")
            total=min(total,IMPORT_LIMIT) if type(total)==int and total>0 else len(batch)
            total=max(total,len(batch))
            self.imports={"running":True,"total":total,"done":0,"ok":0,"failed":0,"items":[]}
            # A new run replaces the last one's report, as the user chose.
            self.import_results={}
            self.import_next=0
            self.import_queue.clear()
        elif not self.imports or not self.imports["running"]:
            raise Problem("Lượt nhập đã kết thúc. Chọn tệp lại để nhập tiếp.")
        for item in batch:
            self.import_queue.append((self.import_next,item))
            self.import_next+=1
        # The panel sends its whole selection in one request, so an absent "more"
        # means this was the last upload. Only a caller that says "more":true
        # keeps the workers waiting for another chunk.
        self.import_more=data.get("more") is True
        if not self.import_task:
            self.import_task=asyncio.create_task(self._import_run())
            self.notice_tab="manager"
            self.notice=f"Đang nhập {self.imports['total']} tệp phiên…"
        return self.import_state()

    def import_counts(self):
        if not self.imports:
            return None
        return {"running":bool(self.import_task),"done":self.imports["done"],
                "total":self.imports["total"],"ok":self.imports["ok"],
                "failed":self.imports["failed"]}

    def import_state(self):
        """The panel's progress: counts plus the rows finished so far, in order."""
        report=list(self.import_results.values())
        report.sort(key=lambda row:row["n"])
        items=[row["item"] for row in report[:IMPORT_REPORT]]
        hidden=max(0,self.imports["done"]-len(items)) if self.imports else 0
        return {"items":items,"hidden":hidden,"running":bool(self.import_task),
                "done":self.imports["done"] if self.imports else 0,
                "total":self.imports["total"] if self.imports else 0,
                "ok":self.imports["ok"] if self.imports else 0,
                "failed":self.imports["failed"] if self.imports else 0,
                "close":self.import_close}

    async def _import_run(self):
        gate=asyncio.Semaphore(self.import_worker())
        async def worker():
            while True:
                if not self.import_queue:
                    if not self.import_more:
                        # The selection is complete and nothing is left to do.
                        return
                    await asyncio.sleep(0.02)
                    continue
                seq,item=self.import_queue.popleft()
                name=str((item or {}).get("name",""))[:120]
                async with gate:
                    try:
                        row=await self._import_one(item,name)
                    except Exception:
                        row=await self._import_one({},name)
                # Only the first rows are kept, in selection order: a run of
                # fifty thousand files must not hold fifty thousand dicts.
                if seq<IMPORT_REPORT:
                    self.import_results[seq]={"n":seq,"item":row}
        try:
            await asyncio.gather(*(worker() for _ in range(self.import_worker())))
        finally:
            self.import_task=None
            if self.imports:
                self.imports["running"]=False
                # The queue keeps nothing a stopped run still owed: the rows the
                # panel counts as failed were added by import_abort.
                self.import_queue.clear()
                self.import_done()
                good,bad=self.imports["ok"],self.imports["failed"]
                self.log_event("account", f"Đã nhập {good} tệp phiên, {bad} tệp lỗi.")
                self.notice_tab="manager"
                self.notice=(f"Đã nhập {good} tệp phiên." if not bad else
                             f"Đã nhập {good} tệp phiên, {bad} tệp lỗi.")

    def _proxy_from_item(self, item):
        """Resolve the proxy a file was paired with: an id, a raw line, or a pick.

        The pairing table sends the candidate index plus the proxy text it was
        built from, because the user may not have imported the pool yet and the
        password must not travel back to the panel. A line that is not in the
        pool is added first so the session can bind to a real row.
        """
        pid = item.get("proxy_id")
        if type(pid) is int and pid > 0:
            return pid
        line = item.get("proxy")
        pick = item.get("pick")
        if type(pick) is int and pick >= 0 and isinstance(item.get("proxy_text"), str):
            # Same order the plan used, so index 1 is the second usable line.
            rows, _ = parse_proxies(item["proxy_text"])
            line = None
            if pick < len(rows):
                kind, host, port, user, secret, name = rows[pick][:6]
                line = f"{kind}://{host}:{port}"
                return self._proxy_ensure(kind, host, port, user, secret, name)
        if not isinstance(line, str) or not line.strip():
            return 0
        rows, _ = parse_proxies(line)
        if not rows:
            return 0
        # A parsed row carries its file shape as a seventh field; the pool does
        # not store it for a single-line pairing.
        return self._proxy_ensure(*rows[0][:6])

    def _proxy_ensure(self, kind, host, port, user, secret, name):
        """Return the id of this proxy, adding it to the pool when it is new."""
        for row in self.registry.proxy_rows():
            if (row["kind"], row["host"], int(row["port"]), row["user"]) == (
                    kind, host, int(port), user):
                return row["id"]
        self.registry.proxy_add([(kind, host, port, user, secret, name)])
        for row in self.registry.proxy_rows():
            if (row["kind"], row["host"], int(row["port"]), row["user"]) == (
                    kind, host, int(port), user):
                return row["id"]
        return 0

    async def import_session(self,data):
        # SQLite lives on the event loop thread, so only the file work moves to a worker.
        raw,_=await asyncio.to_thread(unpack_session,data.get("name"),data.get("content"))
        if not await asyncio.to_thread(session_ok,raw):
            raise Problem("Tệp phiên không còn hiệu lực hoặc bị hỏng. Hãy nhập tệp .session khác.")
        key_id=await asyncio.to_thread(session_key_id,raw)
        if self.job:
            raise Problem("Đã có một lượt đăng nhập. Hoàn tất hoặc hủy để tiếp tục.")
        if "close" in data:
            self.check_import_close(data.get("close"))
        # A re-imported account refreshes its own row instead of taking a new slot.
        n=self.reuse(key_id)
        new=not n
        if new:
            n=self.next_free()
            if not n:raise Problem(f"Đã hết chỗ trong danh sách {MAX_SLOTS} phiên.")
        path=self.folder/f"slot-{n}.session"
        self.reserved.add(n)
        if key_id:
            self._writing_keys.add(key_id)
        try:
            if not self.credentials(n):
                raise Problem("Nhập API ID và API Hash trong Cài đặt → API Telegram.")
            await self._release_held(n)
            writer=asyncio.create_task(asyncio.to_thread(write_session,path,raw))
            try:
                await asyncio.shield(writer)
            except asyncio.CancelledError:
                await asyncio.gather(writer,return_exceptions=True)
                if new:
                    self._wipe(path)
                raise
        finally:
            # start() claims the task synchronously before the next await.
            self.reserved.discard(n)
            self._writing_keys.discard(key_id)
        # run() reads this entry, not the shared flag: one chunk may arrive
        # after the user changed the choice for the next one.
        self.import_choice[n]=self.import_close
        # Bind the paired proxy before the session is opened: run() already asks
        # proxy_for_run(n), so a binding made here is the one the first login uses.
        paired=self._proxy_from_item(data)
        previous=self.registry.proxy_for(n) if paired else 0
        if paired:
            self.registry.proxy_bind(n,paired)
        try:
            self.start("import",n)
        except Problem:
            self.import_choice.pop(n,None)
            if new:
                self._wipe(path)
            if paired:
                self.registry.proxy_bind(n,previous)
            raise
        # The row exists only after start(), so pin the fingerprint afterwards.
        if key_id:
            with suppress(Exception):
                self.registry.db.execute("UPDATE accounts SET key_id=? WHERE slot=?", (key_id, n))
                self.registry.db.commit()
        return n

    def start(self,op,n=0,method="qr"):
        known=self.registry.slots()
        if op in ("login","import"):
            if self.job:raise Problem("Đã có một lượt đăng nhập. Hoàn tất hoặc hủy để tiếp tục.")
            if op=="login" and method not in ("qr","phone"):raise Problem("Chọn QR hoặc số điện thoại.")
            if not n:
                n=self.next_free(known)
                if not n:raise Problem(f"Đã hết chỗ trong danh sách {MAX_SLOTS} phiên.")
            elif op=="import" and not (self.folder/f"slot-{n}.session").is_file():
                raise Problem("Thiếu tệp phiên vừa nhập.")
            elif op=="login" and n not in known and n not in self.tasks:
                raise Problem("Không tìm thấy tài khoản.")
        elif op not in ("check","restore","stop") or n not in known:
            raise Problem("Không tìm thấy thao tác hoặc tài khoản.")
        self._check_slot(n)
        if op=="import" and n not in known and n not in self.tasks:
            with self.db:self.db.execute("INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                                         " VALUES(?, '', '', 'unknown', 0)",(n,))
        if op!="stop" and not self.credentials(n):
            raise Problem("Nhập API ID và API Hash trong Cài đặt → API Telegram.")
        if op=="login":
            self.job={"id":secrets.token_hex(16),"slot":n,"method":method,"phase":"connecting"}
            self.notice_tab="manager"
            self.notice="Đang kết nối Telegram…"
        elif op=="import":
            # Many files import at once, so their phases live per slot. self.job
            # stays for the one interactive login that needs a prompt.
            self._jobs[n]={"id":secrets.token_hex(16),"slot":n,"method":"import","phase":"working"}
            self.notice_tab="manager"
            if not self.job:self.notice="Đang mở tệp phiên…"
        def release(task):
            if self.tasks.get(n) is task:
                self.tasks.pop(n,None)
                if op=="import":
                    self._jobs.pop(n,None)
                    self.import_choice.pop(n,None)
                if op=="login" and self.job and self.job["slot"]==n:
                    self.job=self.prompt=self.answer=None
                    self.notice_tab="manager"
                    self.notice="Đã hủy đăng nhập." if task.cancelling() else "Kiểm tra quyền ghi thư mục phiên."
                elif op=="import" and task.cancelling():
                    self.notice_tab="manager"
                    self.notice="Đã hủy nhập tệp phiên."
            if task.done() and not task.cancelled():task.exception()

        new = n not in known
        async def perform():
            try:
                return await self.run(op, n, method, new)
            finally:
                # Keep the slot through both attempts and the retry sleep.
                # A caller awaiting an already-finished task need not yield
                # to its done callbacks before using the slot again.
                release(asyncio.current_task())
        self.tasks[n]=asyncio.create_task(perform())
        # Cancellation before the first step skips the coroutine's finally.
        self.tasks[n].add_done_callback(release)
        return n

    def reply(self,data):
        if not self.job or data.get("id")!=self.job["id"]:
            raise Problem("Lượt đăng nhập đã kết thúc.")
        if data.get("cancel") is True:
            if self.job["phase"] in ("verifying","working"):raise Problem("Telegram đang xác nhận, vui lòng chờ.")
            if self.job.get("cancelled"):return
            self.job["cancelled"]=True
            self.tasks[self.job["slot"]].cancel()
            return
        if not self.prompt or self.prompt["nonce"]!=data.get("nonce") or not self.answer or self.answer.done():
            raise Problem("Yêu cầu đã hết hiệu lực.")
        value=data.get("value","")
        if not isinstance(value,str) or not value or len(value)>512:raise Problem("Hãy nhập giá trị hợp lệ.")
        if self.job["phase"]=="phone":
            value=re.sub(r"[ ()-]","",value.strip())
            if not re.fullmatch(r"\+[1-9][0-9]{6,14}",value):
                raise Problem("Số điện thoại phải ở dạng quốc tế, ví dụ +84912345678.")
        if self.job["phase"]=="code" and not re.fullmatch(r"[0-9]{3,12}",value):
            raise Problem("Mã Telegram chỉ gồm chữ số.")
        self.answer.set_result(value)

    async def ask(self,phase,message):
        self.job["phase"]=phase
        self.prompt={"nonce":secrets.token_hex(12),"message":message}
        self.answer=asyncio.get_running_loop().create_future()
        try:
            return await asyncio.wait_for(self.answer,180)
        finally:
            self.prompt=self.answer=None
            self.job["phase"]="working"

    async def authorize(self,c,method):
        try:
            if method=="phone":
                phone=await self.ask("phone","Nhập số điện thoại kèm mã quốc gia.")
                sent=await asyncio.wait_for(c.send_code_request(phone),25)
                for attempt in range(3):
                    code=await self.ask("code","Nhập mã xác nhận Telegram." if not attempt else "Mã chưa đúng. Hãy thử lại.")
                    try:
                        await asyncio.wait_for(c.sign_in(phone=phone,code=code,phone_code_hash=sent.phone_code_hash),25)
                        break
                    except errors.PhoneCodeInvalidError:
                        if attempt==2:raise
                    finally:
                        code=None
            else:
                qr=await asyncio.wait_for(c.qr_login(),20)
                image=qrcode.QRCode(border=4,box_size=5)
                image.add_data(qr.url)
                matrix=["".join("1" if bit else "0" for bit in line) for line in image.get_matrix()]
                self.job["phase"]="qr"
                self.prompt={"matrix":matrix,"expires":int(qr.expires.timestamp())}
                try:
                    await asyncio.wait_for(qr.wait(),90)
                except asyncio.TimeoutError:
                    raise Problem("Mã QR đã hết hạn. Chọn Quét mã QR để lấy mã mới.")
                finally:
                    self.prompt=None
                    self.job["phase"]="working"
        except errors.SessionPasswordNeededError:
            for attempt in range(3):
                pwd=await self.ask("password","Nhập mật khẩu xác minh hai bước." if not attempt else "Mật khẩu chưa đúng. Hãy thử lại.")
                try:
                    await asyncio.wait_for(c.sign_in(password=pwd),25)
                    break
                except errors.PasswordHashInvalidError:
                    if attempt==2:raise
                finally:
                    pwd=None

    async def _release_held(self, n):
        """Finish the held client's SQLite writes before copying or replacing it."""
        client = self.clients.get(n)
        if client is not None:
            await _close_client(client)
            self.clients.pop(n, None)
            self.registry.state(n, "saved")

    async def disconnect(self,n):
        c=self.clients.pop(n,None)
        if c:
            with suppress(Exception):
                await _close_client(c)
        self.registry.state(n,"saved")

    async def run(self,op,n,method,new):
        """Open one file, and give a transient failure a second chance.

        A dropped socket or a short FloodWait would otherwise mark a perfectly
        good session as failed, while a revoked one must be reported at once
        instead of spending two dials per file.
        """
        choice = self.import_choice.get(n)
        outcome = await self._attempt(op,n,method,new)
        if op == "login":
            # The panel shows the outcome on its own; the log keeps one line per
            # attempt so a later look explains which account worked when.
            self.log_event("account",
                           f"Đăng nhập slot #{n} thành công." if outcome.get("ok")
                           else f"Đăng nhập slot #{n} thất bại: {outcome.get('message') or ''}",
                           "info" if outcome.get("ok") else "warn")
        if op != "import" or outcome.get("ok"):
            return outcome
        kind = outcome.get("kind")
        if kind not in ("retry","flood"):
            return outcome
        pause = 5 if kind == "retry" else int(outcome.get("wait") or 0)
        if pause > 60:
            # A long FloodWait is the account's own answer: report, do not wait.
            return outcome
        if self.imports is not None and not self.imports["running"]:
            return outcome
        if pause:
            await asyncio.sleep(pause)
        if choice is not None:
            self.import_choice[n] = choice
        return await self._attempt(op,n,method,new)

    async def _attempt(self,op,n,method,new):
        path=self.folder/f"slot-{n}.session"
        c=None
        # How this attempt failed, so an import knows whether one more try is
        # worth the time: "retry", "flood" with its wait, or "stop".
        kind=""
        wait=0
        success=False
        authorized=False
        uncertain=False
        message=""
        imported=False
        cancelled=False
        try:
            if op=="stop":
                self.pause(n,True)
                await self.disconnect(n)
                message="Đã tạm dừng và giữ phiên."
                return
            if op=="import":
                imported=True
            elif op!="login" and not path.is_file():
                self.registry.state(n,"reauth")
                raise Problem("Thiếu tệp phiên. Đăng nhập lại trên web.")
            held=self.clients.get(n)
            # A held session only exists to show "live" and to keep the login
            # warm. Telegram would otherwise stream every update of that account
            # into it, and decrypting that stream costs about 2% of a CPU core
            # per account: 25 idle sessions measured 99% busy. Logging in still
            # needs updates (QR confirmation arrives as one), so only other
            # operations switch them off.
            wants_updates = op=="login"
            if held and (not held.is_connected() or
                         (wants_updates and getattr(held,"_no_updates",False))):
                await self.disconnect(n)
            else:
                c=self.clients.pop(n,None)
            if not c:
                args=(str(path),*self.credentials(n))
                options=dict(connection_retries=2,request_retries=1,
                             flood_sleep_threshold=0,raise_last_call_error=True,
                             receive_updates=wants_updates,
                             device_model="DEXTER Backend")
                # A working proxy is chosen and opened before Telegram is touched,
                # so a dead proxy is reported by name instead of a silent timeout.
                proxy=await self.proxy_for_run(n)
                if proxy:
                    options["proxy"]=proxy
                try:
                    c=self.factory(*args,**options)
                except ValueError:
                    # A file written by a newer Telethon cannot be read by this build.
                    # Rewrite it once and let the same client open it again.
                    if op=="login" or not await asyncio.to_thread(downgrade_session,path):
                        raise
                    c=self.factory(*args,**options)
            if not c.is_connected():await asyncio.wait_for(c.connect(),20)
            if op=="login":
                if not await asyncio.wait_for(c.is_user_authorized(),20):
                    try:
                        await self.authorize(c,method)
                    except (asyncio.TimeoutError,OSError):
                        uncertain=(self.job or {}).get("phase")=="working"
                        raise
                authorized=True
                self._phase(n,"verifying")
                if hasattr(c, "set_receive_updates"):
                    await c.set_receive_updates(False)
            if op=="import":
                if not await asyncio.wait_for(c.is_user_authorized(),20):
                    raise Problem("Tệp phiên không còn hiệu lực. Hãy nhập tệp .session mới hơn.")
                self._phase(n,"verifying")
            user=await asyncio.wait_for(c.get_me(),20)
            if not user or not user.is_self or user.deleted:
                self.registry.state(n,"reauth")
                self.registry.health(n,"deleted" if user and user.deleted else "revoked",
                                     "Tài khoản đã bị xoá." if user and user.deleted else "Phiên đã bị thu hồi.")
                raise Problem("Phiên không còn hiệu lực. Hãy đăng nhập lại.")
            self.registry.save(n,user)
            self.pause(n,False)
            if op=="import":
                close_after = self.import_choice.pop(n, self.import_close)
                if close_after:
                    # An import files an account for later use, it does not run
                    # it. The health check reuses this very connection, then the
                    # socket is closed: a stored account holds nothing open
                    # until a forward run asks for it.
                    verdict=await self.probe(n,client=c)
                    with suppress(Exception):
                        await _close_client(c)
                    note=self.registry.health_note(n)
                    if verdict in HEALTH_DEAD:
                        raise Problem(note or "Phiên không còn hiệu lực. Hãy đăng nhập lại.")
                    self.registry.state(n,"saved")
                    success=True
                    message=("Đã nhập tệp phiên. Tài khoản khoẻ, đã tắt kết nối." if verdict=="ok"
                             else f"Đã nhập tệp phiên. {note or 'Chưa kiểm tra được sức khoẻ.'} Đã tắt kết nối.")
                else:
                    self.registry.health_clear(n)
                    self.clients[n]=c
                    success=True
                    message="Đã nhập tệp phiên. Phiên được lưu trên backend."
            else:
                self.clients[n]=c
                success=True
                if op!="restore":message="Đã kết nối Telegram. Phiên được lưu trên backend."
        except asyncio.CancelledError:
            cancelled=True
            message="Đã hủy thao tác."
            raise
        except Problem as exc:message=str(exc)
        except errors.FloodWaitError as exc:
            message=f"Telegram yêu cầu đợi {exc.seconds} giây. Hãy thử lại sau."
            kind,wait="flood",int(getattr(exc,"seconds",0) or 0)
        except errors.ApiIdInvalidError:message=("API ID và API Hash chưa đúng nên Telegram từ chối gửi mã. "
                                                 "Vào my.telegram.org/apps lấy API ID/Hash của chính bạn rồi lưu lại.")
        except errors.ApiIdPublishedFloodError:message="API này đã bị giới hạn công khai. Hãy tạo API riêng tại my.telegram.org/apps."
        except errors.PhoneNumberInvalidError:message="Telegram không nhận số này. Kiểm tra mã quốc gia, ví dụ +84912345678."
        except errors.PhoneNumberUnoccupiedError:message="Số này chưa được đăng ký Telegram. Tạo tài khoản trước rồi đăng nhập."
        except errors.PhoneNumberBannedError:message="Số này đã bị Telegram khóa, không thể đăng nhập."
        except errors.PhoneNumberFloodError:message="Số này đã yêu cầu mã quá nhiều lần. Chờ 24 giờ rồi thử lại."
        except (errors.SendCodeUnavailableError,errors.FloodTestPhoneWaitError) as exc:
            seconds=getattr(exc,"seconds",None)
            message=f"Telegram tạm dừng gửi mã cho số này. Chờ {seconds} giây rồi thử lại." if seconds else "Telegram tạm dừng gửi mã cho số này. Hãy thử lại sau."
        except errors.PhoneCodeInvalidError:message="Mã xác nhận chưa đúng."
        except errors.PhoneCodeEmptyError:message="Telegram không nhận tin nhắn. Hãy nhập lại số (hoặc dùng số) để gửi lại mã."
        except errors.PhoneCodeExpiredError:message="Mã đã hết hạn. Đăng nhập lại để nhận mã mới."
        except errors.PasswordHashInvalidError:message="Mật khẩu hai bước chưa đúng."
        except errors.PhoneMigrateError as exc:
            message=f"Telegram chuyển số này sang máy chủ DC {exc.new_dc} nhưng chưa kết nối được. Hãy thử lại sau ít phút."
        except errors.NetworkMigrateError:message="Telegram yêu cầu chuyển máy chủ. Hãy thử lại sau ít phút."
        except (errors.UnauthorizedError,errors.SessionRevokedError,errors.SessionExpiredError,errors.AuthKeyUnregisteredError) as exc:
            # These are RPCError subclasses, so this branch must come first: a
            # revoked session is a health verdict, not a generic Telegram error.
            self.registry.state(n,"reauth")
            self.registry.health(n,"revoked","Phiên đã bị thu hồi. Đăng nhập lại tài khoản này.")
            message="Phiên đã hết hiệu lực. Hãy đăng nhập lại."
            kind="stop"
        except errors.RPCError as exc:
            name=type(exc).__name__
            message=(f"Telegram từ chối: {name}. Hãy thử lại sau ít phút.")
        except asyncio.TimeoutError:
            message="Hết thời gian chờ. Vui lòng thử lại."
            kind="retry"
        except (OSError,ConnectionError):
            # A dropped socket or a dead proxy is worth one more try.
            message="Mạng hoặc proxy chập chờn. Hãy thử lại."
            kind="retry"
        except sqlite3.Error:message="Không truy cập được tệp phiên. Hãy đóng bản DEXTER cũ."
        except Exception as exc:
            message=f"Chưa thể kết nối ({type(exc).__name__}). Kiểm tra mạng hoặc cấu hình."
            kind="retry" if isinstance(exc,(ConnectionError,)) else "stop"
        finally:
            if c and not success:
                with suppress(Exception):
                    await _close_client(c)
            if not success and c:
                if new and not imported and path.is_file():
                    if authorized or uncertain:
                        with self.db:self.db.execute("INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                                         " VALUES(?, '', '', 'unknown', 0)",(n,))
                    else:
                        # Only a new incomplete login owns this path. Existing profiles are never erased.
                        for suffix in ("","-journal","-wal","-shm"):
                            with suppress(OSError):Path(str(path)+suffix).unlink(missing_ok=True)
                with self.db:self.db.execute("UPDATE accounts SET state='unknown' WHERE slot=? AND state='live'",(n,))
            self.import_choice.pop(n,None)
            if imported and not success:
                if cancelled and new:
                    # The user aborted: nothing was saved, so leave no trace of the file.
                    self._wipe(path)
                    self.registry.remove(n)
                else:
                    # Keep the file so a fresh copy can be retried, and flag the row.
                    self.registry.state(n,"reauth")
            if op=="login":
                self.job=self.prompt=self.answer=None
            if imported and not success and self.imports and self.imports["running"]:
                for item in self.imports["items"]:
                    if item.get("slot")==n and "error" not in item:
                        item["error"]=message or "Không đăng nhập được bằng tệp này."
                        self.imports["ok"]=max(0,self.imports["ok"]-1)
                        self.imports["failed"]+=1
                        break
            self.notice_tab="manager"
            if message:self.notice=f"Phiên {n:02d} · {message}"
        outcome = {"slot": n, "ok": success, "message": message}
        if not success and kind:
            outcome["kind"] = kind
            outcome["wait"] = wait
        self.last_result[n] = outcome
        return outcome

    async def close(self):
        for sid in list(self.forward_tasks):
            if (self.forward_runs.get(sid) or {}).get("running"):
                self._forward_cancel(sid)
                with suppress(sqlite3.Error):
                    self.forward_set(sid, "paused")
        if self.proxy_task:
            self.proxy_task.cancel()
            await asyncio.gather(self.proxy_task, return_exceptions=True)
        if self.bulk_task:
            self.bulk_task.cancel()
            await asyncio.gather(self.bulk_task, return_exceptions=True)
        if self.import_task:
            self.import_task.cancel()
            await asyncio.gather(self.import_task, return_exceptions=True)
        pending=list(self.tasks.values())
        for t in pending:t.cancel()
        await asyncio.gather(*pending, *self._forward_jobs, return_exceptions=True)
        await asyncio.gather(*(self.disconnect(n) for n in list(self.clients)))
        self.db.close()

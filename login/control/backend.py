"""Account registry and active clients owned by the desktop backend."""
import asyncio
import base64
import binascii
import re
import sqlite3
import tempfile
import time
from contextlib import suppress

MAX_SLOTS = 50000
PAGE_SIZE = 100
# Every selected account runs in one turn; nothing is truncated at a fixed count.
BULK_LIMIT = MAX_SLOTS
BULK_WORKERS = 4
MAX_LABEL = 24
MAX_IMPORT = 1024 * 1024
IMPORT_LIMIT = 1000
IMPORT_BATCH = 200
IMPORT_REPORT = 500
SESSION_MAGIC = b"SQLite format 3\x00"
SESSION_SCHEMA = 7
HEALTH_DEAD = ("revoked", "banned", "deleted", "missing")
HEALTH_SPAM = ("spam", "restricted", "limited")
HEALTH_ALL = ("ok",) + HEALTH_DEAD + HEALTH_SPAM + ("unknown", "error")
PROBE_TIMEOUT = 60
PROBE_ATTEMPTS = 2
HEALTH_WORKERS = 3
SPAMBOT = "SpamBot"
SPAMBOT_WAIT = 25
SPAMBOT_CLEAN = ("good news", "no limits", "free as a bird", "no restrictions")
SPAMBOT_PAUSE = 8  # seconds between two @SpamBot asks; tests lower it
SESSION_COLUMNS = ("dc_id","server_address","port","auth_key","takeout_id")

class Registry:
    def __init__(self, folder):
        self.folder = folder
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        migrate = not (folder / "accounts.sqlite").exists()
        self.db = sqlite3.connect(folder / "accounts.sqlite")
        self.db.row_factory = sqlite3.Row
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
            self.db.execute("UPDATE accounts SET state='saved' WHERE state='live'")
            for path in (folder.glob("slot-*.session") if migrate else []):
                m = re.fullmatch(r"slot-([0-9]{1,5})\.session",path.name)
                if m and 1 <= int(m[1]) <= MAX_SLOTS and path.is_file() and path.stat().st_size:
                    self.db.execute("INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                                    " VALUES(?, '', '', 'saved', 0)",(int(m[1]),))

    def rows(self):
        return [dict(row) for row in self.db.execute("SELECT * FROM accounts ORDER BY slot")]

    def page(self, query="", state="", label="", offset=0, limit=PAGE_SIZE):
        clauses, args = [], []
        if query:
            like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            clauses.append(r"(name LIKE ? ESCAPE '\' OR alias LIKE ? ESCAPE '\' OR username LIKE ? ESCAPE '\'"
                           r" OR label LIKE ? ESCAPE '\' OR CAST(slot AS TEXT)=?)")
            args += [like, like, like, like, query.lstrip("@#")]
        if state == "attention":
            clauses.append("(state IN ('reauth','unknown') OR health IN ('revoked','banned','deleted','missing'))")
        elif state == "spam":
            clauses.append("health IN ('spam','restricted','limited')")
        elif state == "dead":
            clauses.append("health IN ('revoked','banned','deleted','missing')")
        elif state == "ok":
            clauses.append("health='ok'")
        elif state in ("live", "saved", "reauth", "unknown"):
            clauses.append("state=?")
            args.append(state)
        if label:
            clauses.append("label=?")
            args.append(label)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        total = self.db.execute("SELECT COUNT(*) FROM accounts" + where, args).fetchone()[0]
        rows = [dict(row) for row in self.db.execute(
            "SELECT * FROM accounts" + where + " ORDER BY slot LIMIT ? OFFSET ?", args + [limit, offset])]
        return total, rows

    def select(self, query="", state="", label=""):
        clauses, args = [], []
        if query:
            like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            clauses.append(r"(name LIKE ? ESCAPE '\' OR alias LIKE ? ESCAPE '\' OR username LIKE ? ESCAPE '\'"
                           r" OR label LIKE ? ESCAPE '\' OR CAST(slot AS TEXT)=?)")
            args += [like, like, like, like, query.lstrip("@#")]
        if state == "attention":
            clauses.append("(state IN ('reauth','unknown') OR health IN ('revoked','banned','deleted','missing'))")
        elif state == "spam":
            clauses.append("health IN ('spam','restricted','limited')")
        elif state == "dead":
            clauses.append("health IN ('revoked','banned','deleted','missing')")
        elif state == "ok":
            clauses.append("health='ok'")
        elif state in ("live", "saved", "reauth", "unknown"):
            clauses.append("state=?")
            args.append(state)
        if label:
            clauses.append("label=?")
            args.append(label)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        return [row[0] for row in self.db.execute(
            "SELECT slot FROM accounts" + where + " ORDER BY slot LIMIT ?", args + [BULK_LIMIT])]

    def labels(self):
        return [row[0] for row in self.db.execute(
            "SELECT label FROM accounts WHERE label<>'' GROUP BY label ORDER BY label")]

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
        counts = {"live": 0, "saved": 0, "reauth": 0, "unknown": 0}
        for state, number in self.db.execute("SELECT state, COUNT(*) FROM accounts GROUP BY state"):
            counts[state] = number
        return counts

    def slots(self):
        return {row[0] for row in self.db.execute("SELECT slot FROM accounts")}

    def restorable(self):
        return [row[0] for row in self.db.execute(
            "SELECT slot FROM accounts WHERE state IN ('saved','unknown') ORDER BY slot")]

    def save(self, slot, user):
        name = " ".join(filter(None,[user.first_name,user.last_name])).strip()[:80]
        with self.db:
            self.db.execute("INSERT INTO accounts(slot,name,username,state,checked) VALUES(?,?,?,?,?)"
                            " ON CONFLICT(slot) DO UPDATE SET name=excluded.name,"
                            " username=excluded.username, state=excluded.state, checked=excluded.checked",
                (slot,name,(user.username or "")[:32],"live",int(time.time())))

    def state(self, slot, state):
        with self.db:
            self.db.execute("UPDATE accounts SET state=? WHERE slot=?",(state,slot))

    def health(self, slot, health, note="", until=0):
        with self.db:
            self.db.execute("UPDATE accounts SET health=?, health_note=?, health_at=?, health_until=?"
                            " WHERE slot=?",(health,note[:160],int(time.time()),
                                             int(time.time())+int(until or 0) if until else 0,slot))

    def health_clear(self, slot):
        with self.db:
            self.db.execute("UPDATE accounts SET health='', health_note='', health_at=0, health_until=0"
                            " WHERE slot=?",(slot,))

    def health_summary(self):
        counts = {name: 0 for name in HEALTH_ALL}
        for health, number in self.db.execute("SELECT health, COUNT(*) FROM accounts GROUP BY health"):
            counts[health if health in counts else "unknown"] += number
        return counts

    def remove(self, slot):
        with self.db:
            self.db.execute("DELETE FROM accounts WHERE slot=?", (slot,))

import os
import secrets
import tempfile
from pathlib import Path
from telethon import TelegramClient, errors, functions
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
        number,key=protect(path.read_bytes(),False).decode("ascii").split()
        return check_config(number,key)
    except (OSError, ValueError, Problem):
        return None


def _probe_text(exc):
    """Short, stable English text saved beside a health verdict."""
    return (str(exc).strip() or type(exc).__name__)[:150]


def _read_spambot(text):
    """Map a @SpamBot answer to a verdict plus the reason it gave.

    A clean account gets "Good news, no limits are currently applied to your
    account. You're free as a bird!" while a limited one gets a notice such as
    "I'm very sorry that you had to contact me. Unfortunately, some Telegram
    features are unavailable for your account right now." The reason is kept in
    Vietnamese-style text only for the clean case; otherwise the bot's own words
    are stored, because it names the limit and the date it ends.
    """
    flat = " ".join(text.split())
    low = flat.lower()
    if any(marker in low for marker in SPAMBOT_CLEAN):
        return "ok", "", 0
    if "unfortunately" in low or "limited" in low or "restriction" in low:
        return "spam", flat[:150], 0
    return "unknown", flat[:150], 0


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


class Backend:
    def __init__(self, folder, factory=TelegramClient):
        self.registry=Registry(folder)
        self.folder=folder
        self.factory=factory
        self.clients={}
        self.tasks={}
        self.notice=""
        self.job=None
        self.prompt=None
        self.answer=None
        self.bulk=None
        self.imports=None
        self.bulk_task=None
        self.spambot_lock=asyncio.Lock()
        self.config=read_config(folder/"app.cfg")
        self.private={}
        self.db=self.registry.db
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS paused(slot INTEGER PRIMARY KEY)")
        for row in self.registry.rows():
            n=row["slot"]
            cfg=read_config(self.private_path(n))
            if cfg:
                self.private[n]=cfg
        if not self.config and len(set(self.private.values()))==1:
            # All prior saved API settings are identical. Use them for new sessions too.
            self.config=next(iter(self.private.values()))
            atomic(self.folder/"app.cfg",f"{self.config[0]} {self.config[1]}".encode("ascii"))

    def private_path(self,n):
        return self.folder/f"config-{n}"/"app.cfg"

    def credentials(self,n):
        return self.private.get(n) or self.config

    def paused(self):
        return {r[0] for r in self.db.execute("SELECT slot FROM paused")}

    def pause(self,n,value):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO paused VALUES (?)" if value else
                            "DELETE FROM paused WHERE slot=?",(n,))

    def snapshot(self, query="", state="", label="", offset=0, limit=PAGE_SIZE):
        offset = max(0, min(int(offset), MAX_SLOTS))
        limit = max(1, min(int(limit), 500))
        total, rows = self.registry.page(query.strip()[:60], state, label.strip()[:MAX_LABEL], offset, limit)
        paused = self.paused()
        now = int(time.time())
        for row in rows:
            n = row["slot"]
            row["paused"] = n in paused
            row["pending"] = n in self.tasks
            row["configured"] = bool(self.credentials(n))
            if row["state"] == "live" and (n not in self.clients or not self.clients[n].is_connected()):
                row["state"] = "unknown"
            # A FloodWait verdict expires on its own once the wait is over.
            if row.get("health") == "limited" and row.get("health_until", 0) <= now:
                row["health"] = "unknown"
                row["health_note"] = ""
                row["health_until"] = 0
        counts = self.registry.counts()
        return {"accounts": rows, "note": self.notice, "configured": bool(self.config),
                "total": total, "stored": sum(counts.values()), "offset": offset, "limit": limit,
                "counts": counts, "health_counts": self.registry.health_summary(),
                "max_slots": MAX_SLOTS, "bulk_limit": BULK_LIMIT,
                "labels": self.registry.labels(),
                "imports": self.imports,
                "bulk": self.bulk_status(),
                "login": self.job and {**self.job, "prompt": self.prompt}}

    def bulk_status(self):
        if not self.bulk:
            return None
        return {"op": self.bulk["op"], "total": len(self.bulk["slots"]),
                "done": self.bulk["done"], "running": self.bulk["running"]}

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
        self.notice = f"Đã cập nhật {len(rows)} tài khoản."
        return len(rows)

    async def probe(self, n):
        """Health check for one account, including its spam status.

        Connects with a private copy of the session file (so a running account is
        never disturbed or locked), reads the account, then asks @SpamBot whether
        Telegram has limited it. The only thing sent is one /start to @SpamBot.
        """
        path = self.folder / f"slot-{n}.session"
        if not path.is_file() or not path.stat().st_size:
            self.registry.health(n, "missing", "Thiếu tệp phiên.", 0)
            return "missing"
        creds = self.credentials(n)
        if not creds:
            self.registry.health(n, "unknown", "Cần cấu hình API ID/Hash.", 0)
            return "unknown"
        try:
            verdict, note, until = await self._probe_once(n, path, creds, PROBE_ATTEMPTS)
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
        if verdict in HEALTH_DEAD:
            self.registry.state(n, "reauth")
        self.registry.health(n, verdict, note, until)
        return verdict

    async def _probe_once(self, n, path, creds, attempts):
        """One probe: read the account, then ask @SpamBot about it.

        @SpamBot is the only reliable source for a silent spam block: a limited
        account often carries no public flag at all. Asking it costs exactly one
        message per account, so it runs on few workers with a pause between them.
        """
        scratch = Path(tempfile.mkdtemp(prefix="dexter-probe-"))
        copy = scratch / "probe.session"
        c = None
        verdict, note, until = "error", "", 0
        try:
            copy.write_bytes(path.read_bytes())
            await asyncio.to_thread(downgrade_session, copy)
            options = dict(connection_retries=2, request_retries=1, flood_sleep_threshold=0,
                           raise_last_call_error=True, device_model="DEXTER Backend")
            try:
                c = self.factory(str(copy), *creds, **options)
            except ValueError as exc:
                return "error", _probe_text(exc), 0
            await asyncio.wait_for(c.connect(), PROBE_TIMEOUT)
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
        except asyncio.TimeoutError:
            verdict, note = "error", "Hết thời gian chờ Telegram."
        except OSError as exc:
            verdict, note = "error", f"Mạng: {_probe_text(exc)}"
        finally:
            if c is not None:
                with suppress(Exception):
                    await asyncio.wait_for(c.disconnect(), 8)
            self._wipe(copy)
            with suppress(OSError):
                scratch.rmdir()
        if verdict == "error" and attempts > 1:
            await asyncio.sleep(3)
            return await self._probe_once(n, path, creds, attempts - 1)
        return verdict, note, until

    async def _ask_spambot(self, c, user):
        """Send one /start to @SpamBot and read its reply.

        The bot is the only reliable source for a silent spam block: a limited
        account usually carries no public flag at all. This sends a message from
        the account, so it is serialised and spaced out.
        """
        try:
            bot = await asyncio.wait_for(c.get_entity(SPAMBOT), 20)
        except Exception:
            # Not cached in this session yet: resolve the bot once, then read it.
            await asyncio.wait_for(c(functions.contacts.ResolveUsernameRequest(SPAMBOT)), 20)
            bot = await asyncio.wait_for(c.get_entity(SPAMBOT), 20)
        async with self.spambot_lock:
            try:
                async with c.conversation(bot, timeout=SPAMBOT_WAIT) as talk:
                    await asyncio.wait_for(talk.send_message("/start"), 20)
                    for _ in range(4):
                        message = await talk.get_response()
                        if message is None:
                            break
                        text = (message.raw_text or "").strip()
                        if len(text) < 12 or text.lower().startswith("i'm a bot"):
                            continue
                        await asyncio.sleep(SPAMBOT_PAUSE)
                        return _read_spambot(text)
            except errors.FloodWaitError as exc:
                return "limited", f"FloodWait {int(exc.seconds)}s", exc.seconds
            finally:
                await asyncio.sleep(SPAMBOT_PAUSE)
        return "error", "@SpamBot không trả lời.", 0

    def select_slots(self, data):
        """Every slot matching the current search and filter, across all pages.

        "Chọn theo bộ lọc" used to tick only the hundred rows on screen, which made
        a filter selection silently smaller than the list it described.
        """
        slots = self.registry.select(
            str(data.get("query", ""))[:60], str(data.get("state", "")),
            str(data.get("label", ""))[:MAX_LABEL])
        return slots

    def targets(self, data, what="chạy"):
        slots = data.get("slots")
        if slots is None:
            slots = self.registry.select(
                str(data.get("query", ""))[:60], str(data.get("state", "")),
                str(data.get("label", ""))[:MAX_LABEL])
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
        self.bulk = {"op": op, "slots": targets, "done": 0, "running": True}
        self.bulk_task = asyncio.create_task(self._bulk_run(op, targets))
        self.notice = (f"Đang kiểm tra sức khoẻ {len(targets)} tài khoản." if op == "health"
                       else f"Đang chạy hàng loạt cho {len(targets)} tài khoản.")
        return len(targets)

    async def _bulk_run(self, op, slots):
        queue = list(slots)
        def next_slot():
            while queue:
                n = queue.pop(0)
                if n not in self.tasks and (op in ("stop", "health") or self.credentials(n)):
                    return n
            return None
        async def worker():
            while True:
                n = next_slot()
                if n is None:
                    return
                try:
                    if op == "health":
                        await self.probe(n)
                        continue
                    self.start("check" if op == "connect" else op, n)
                    task = self.tasks.get(n)
                    if task:
                        with suppress(Exception, asyncio.CancelledError):
                            await task
                except Problem:
                    pass
                finally:
                    if self.bulk:
                        self.bulk["done"] += 1
        try:
            await asyncio.gather(*(worker() for _ in range(HEALTH_WORKERS if op == "health" else BULK_WORKERS)))
        finally:
            self.bulk_task = None
            if self.bulk:
                self.bulk["running"] = False
                self.bulk["done"] = len(self.bulk["slots"])
            self.notice = (f"Đã kiểm tra sức khoẻ {len(slots)} tài khoản." if op == "health"
                           else f"Đã hoàn tất thao tác hàng loạt cho {len(slots)} tài khoản.")

    @staticmethod
    def _wipe(path):
        for suffix in ("", "-journal", "-wal", "-shm"):
            with suppress(OSError):
                Path(str(path) + suffix).unlink(missing_ok=True)

    async def forget(self, n):
        """Remove an account from DEXTER only: drop the row, the local files and
        the in-memory client. Telegram is never told, so the phone stays signed in."""
        try:
            c = self.clients.pop(n, None)
            if c:
                with suppress(Exception):
                    await asyncio.wait_for(c.disconnect(), 8)
            task = self.tasks.pop(n, None)
            if task:
                task.cancel()
                with suppress(Exception, asyncio.CancelledError):
                    await asyncio.wait_for(task, 8)
            self.pause(n, False)
            self.registry.remove(n)
            self.private.pop(n, None)
            self._wipe(self.folder / f"slot-{n}.session")
            with suppress(OSError):
                (self.folder / f"config-{n}").rmdir()
            self.notice = f"Phiên {n:02d} · Đã xoá khỏi DEXTER. Telegram vẫn giữ đăng nhập trên điện thoại."
            return True
        except (sqlite3.Error, OSError):
            raise Problem("Không xoá được tài khoản. Hãy đóng bản DEXTER cũ rồi thử lại.")

    async def forget_many(self, data):
        targets = self.targets(data, "xoá")
        if self.job and self.job["slot"] in targets:
            raise Problem("Tài khoản đang đăng nhập. Hãy hủy lượt đăng nhập trước khi xoá.")
        done = 0
        for n in targets:
            with suppress(Problem):
                done += bool(await self.forget(n))
        if not done:
            raise Problem("Không xoá được tài khoản nào. Hãy đóng bản DEXTER cũ rồi thử lại.")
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
        atomic(self.folder/"app.cfg",f"{cfg[0]} {cfg[1]}".encode("ascii"))
        self.config=cfg
        self.notice="Đã lưu API trên backend."
        self.restore()

    def restore(self):
        for n in self.registry.restorable():
            if n not in self.tasks:
                self.start("restore", n)

    def next_free(self, known=None):
        known = self.registry.slots() if known is None else known
        used = known | set(self.tasks)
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

    def import_done(self):
        if self.imports and not self.imports["running"]:
            self.imports["items"]=self.imports["items"][:IMPORT_REPORT]
            self.imports["hidden"]=max(0,self.imports["done"]-len(self.imports["items"]))
        return self.imports

    def _import_record(self,item):
        if len(self.imports["items"])<IMPORT_REPORT:
            self.imports["items"].append(item)
        return item

    def import_abort(self):
        if self.imports and self.imports["running"]:
            self.imports["running"]=False
            self.imports["failed"]+=self.imports["total"]-self.imports["done"]
            self.imports["done"]=self.imports["total"]
            self._import_record({"name":"","error":"Lượt nhập đã dừng giữa chừng."})
        return self.imports

    async def import_many(self,data):
        """Import one chunk of session files. The panel sends a large selection in
        chunks of IMPORT_BATCH, and each chunk returns its own per-file result."""
        batch=data.get("files")
        if not isinstance(batch,list) or not batch:
            raise Problem("Hãy chọn ít nhất một tệp phiên.")
        if len(batch)>IMPORT_BATCH:
            raise Problem(f"Mỗi lần gửi tối đa {IMPORT_BATCH} tệp.")
        if len(batch)>IMPORT_LIMIT:
            raise Problem(f"Mỗi lượt nhập tối đa {IMPORT_LIMIT} tệp.")
        first=data.get("first") is True or not self.imports
        if first:
            if self.imports and self.imports["running"]:
                raise Problem("Đang nhập phiên khác. Vui lòng chờ.")
            if self.job:
                raise Problem("Đã có một lượt đăng nhập. Hoàn tất hoặc hủy để tiếp tục.")
            if not self.credentials(0):
                raise Problem("Nhập API ID và API Hash trong Cài đặt → API Telegram.")
            total=data.get("total")
            total=min(total,IMPORT_LIMIT) if type(total)==int and total>0 else len(batch)
            total=max(total,len(batch))
            self.imports={"running":True,"total":total,"done":0,"ok":0,"failed":0,"items":[]}
        elif not self.imports or not self.imports["running"]:
            raise Problem("Lượt nhập đã kết thúc. Chọn tệp lại để nhập tiếp.")
        files=batch
        results=[]
        for item in files:
            name=str((item or {}).get("name",""))[:120]
            try:
                if not isinstance(item,dict):
                    raise Problem("Tệp không hợp lệ.")
                n=await self.import_session(item)
            except Problem as exc:
                self.imports["done"]+=1
                self.imports["failed"]+=1
                self._import_record({"name":name,"error":str(exc)})
                results.append({"name":name,"error":str(exc)})
                continue
            except Exception:
                self.imports["done"]+=1
                self.imports["failed"]+=1
                self._import_record({"name":name,"error":"Không đọc được tệp phiên này."})
                results.append({"name":name,"error":"Không đọc được tệp phiên này."})
                continue
            with suppress(Exception):
                task=self.tasks.get(n)
                if task:
                    await asyncio.wait_for(asyncio.shield(task),120)
            self.imports["done"]+=1
            if n in self.clients:
                self.imports["ok"]+=1
                self._import_record({"name":name,"slot":n})
                results.append({"name":name,"slot":n})
            else:
                reason=self.notice.split(" · ",1)[-1] or "Không đăng nhập được bằng tệp này."
                self.imports["failed"]+=1
                self._import_record({"name":name,"error":reason})
                results.append({"name":name,"error":reason})
        if not data.get("more"):
            self.imports["running"]=False
            self.import_done()
        good=self.imports["ok"]
        bad=self.imports["failed"]
        self.notice=(f"Đã nhập {good} tệp phiên." if not bad else
                     f"Đã nhập {good} tệp phiên, {bad} tệp lỗi.")
        self.notice+=f" Còn {self.imports['total']-self.imports['done']} tệp đang chờ." if self.imports["running"] else ""
        # Always return every file in this chunk, failed ones included, so the panel lists them.
        return {"items":results,"running":self.imports["running"],
                "done":self.imports["done"],"total":self.imports["total"],
                "ok":good,"failed":bad}

    async def import_session(self,data):
        # SQLite lives on the event loop thread, so only the file work moves to a worker.
        raw,_=await asyncio.to_thread(unpack_session,data.get("name"),data.get("content"))
        if not await asyncio.to_thread(session_ok,raw):
            raise Problem("Tệp phiên không còn hiệu lực hoặc bị hỏng. Hãy nhập tệp .session khác.")
        if self.job:
            raise Problem("Đã có một lượt đăng nhập. Hoàn tất hoặc hủy để tiếp tục.")
        n=self.next_free()
        if not n:raise Problem(f"Đã hết chỗ trong danh sách {MAX_SLOTS} phiên.")
        if not self.credentials(n):
            raise Problem("Nhập API ID và API Hash trong Cài đặt → API Telegram.")
        await asyncio.to_thread(write_session,self.folder/f"slot-{n}.session",raw)
        try:
            self.start("import",n)
        except Problem:
            self._wipe(self.folder/f"slot-{n}.session")
            raise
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
        if op=="import" and n not in known and n not in self.tasks:
            with self.db:self.db.execute("INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                                         " VALUES(?, '', '', 'unknown', 0)",(n,))
        if n in self.tasks:raise Problem("Phiên đang xử lý, vui lòng chờ.")
        if op!="stop" and not self.credentials(n):
            raise Problem("Nhập API ID và API Hash trong Cài đặt → API Telegram.")
        if op=="login":
            self.job={"id":secrets.token_hex(16),"slot":n,"method":method,"phase":"connecting"}
            self.notice="Đang kết nối Telegram…"
        elif op=="import":
            self.job={"id":secrets.token_hex(16),"slot":n,"method":"import","phase":"working"}
            self.notice="Đang mở tệp phiên…"
        self.tasks[n]=asyncio.create_task(self.run(op,n,method,op=="login" and n not in known))
        def release(task):
            if self.tasks.get(n) is task:
                self.tasks.pop(n,None)
                if op in ("login","import"):
                    self.job=self.prompt=self.answer=None
                    if op=="login":
                        self.notice="Đã hủy đăng nhập." if task.cancelled() else "Kiểm tra quyền ghi thư mục phiên."
                    elif task.cancelled():
                        self.notice="Đã hủy nhập tệp phiên."
            if not task.cancelled():task.exception()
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

    async def disconnect(self,n):
        c=self.clients.pop(n,None)
        if c:
            with suppress(Exception):
                await asyncio.wait_for(c.disconnect(),8)
        self.registry.state(n,"saved")

    async def run(self,op,n,method,new):
        path=self.folder/f"slot-{n}.session"
        c=None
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
            c=self.clients.pop(n,None)
            if not c:
                args=(str(path),*self.credentials(n))
                options=dict(connection_retries=2,request_retries=1,
                             flood_sleep_threshold=0,raise_last_call_error=True,
                             device_model="DEXTER Backend")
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
                        uncertain=self.job["phase"]=="working"
                        raise
                authorized=True
                self.job["phase"]="verifying"
            if op=="import":
                if not await asyncio.wait_for(c.is_user_authorized(),20):
                    raise Problem("Tệp phiên không còn hiệu lực. Hãy nhập tệp .session mới hơn.")
                self.job["phase"]="verifying"
            user=await asyncio.wait_for(c.get_me(),20)
            if not user or not user.is_self or user.deleted:
                self.registry.state(n,"reauth")
                self.registry.health(n,"deleted" if user and user.deleted else "revoked",
                                     "Tài khoản đã bị xoá." if user and user.deleted else "Phiên đã bị thu hồi.")
                raise Problem("Phiên không còn hiệu lực. Hãy đăng nhập lại.")
            self.registry.save(n,user)
            self.registry.health_clear(n)
            self.pause(n,False)
            self.clients[n]=c
            success=True
            if op=="import":message="Đã nhập tệp phiên. Phiên được lưu trên backend."
            elif op!="restore":message="Đã kết nối Telegram. Phiên được lưu trên backend."
        except asyncio.CancelledError:
            cancelled=True
            message="Đã hủy thao tác."
            raise
        except Problem as exc:message=str(exc)
        except errors.FloodWaitError as exc:message=f"Telegram yêu cầu đợi {exc.seconds} giây. Hãy thử lại sau."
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
        except errors.RPCError as exc:
            name=type(exc).__name__
            message=(f"Telegram từ chối: {name}. Hãy thử lại sau ít phút.")
        except (errors.UnauthorizedError,errors.SessionRevokedError,errors.SessionExpiredError,errors.AuthKeyUnregisteredError) as exc:
            self.registry.state(n,"reauth")
            self.registry.health(n,"revoked",type(exc).__name__)
            message="Phiên đã hết hiệu lực. Hãy đăng nhập lại."
        except asyncio.TimeoutError:message="Hết thời gian chờ. Vui lòng thử lại."
        except sqlite3.Error:message="Không truy cập được tệp phiên. Hãy đóng bản DEXTER cũ."
        except Exception as exc:message=f"Chưa thể kết nối ({type(exc).__name__}). Kiểm tra mạng hoặc cấu hình."
        finally:
            if c and not success:
                with suppress(Exception):
                    await asyncio.wait_for(c.disconnect(),8)
            if not success and c:
                if new and path.is_file():
                    if authorized or uncertain:
                        with self.db:self.db.execute("INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                                         " VALUES(?, '', '', 'unknown', 0)",(n,))
                    else:
                        # Only a new incomplete login owns this path. Existing profiles are never erased.
                        for suffix in ("","-journal","-wal","-shm"):
                            with suppress(OSError):Path(str(path)+suffix).unlink(missing_ok=True)
                with self.db:self.db.execute("UPDATE accounts SET state='unknown' WHERE slot=? AND state='live'",(n,))
            if imported and not success:
                if cancelled:
                    # The user aborted: nothing was saved, so leave no trace of the file.
                    self._wipe(path)
                    self.registry.remove(n)
                else:
                    # Keep the file so a fresh copy can be retried, and flag the row.
                    self.registry.state(n,"reauth")
            if op in ("login","import"):
                self.job=self.prompt=self.answer=None
            if imported and not success and self.imports and self.imports["running"]:
                for item in self.imports["items"]:
                    if item.get("slot")==n and "error" not in item:
                        item["error"]=message or "Không đăng nhập được bằng tệp này."
                        self.imports["ok"]=max(0,self.imports["ok"]-1)
                        self.imports["failed"]+=1
                        break
            if message:self.notice=f"Phiên {n:02d} · {message}"
            self.tasks.pop(n,None)

    async def close(self):
        if self.bulk_task:
            self.bulk_task.cancel()
            await asyncio.gather(self.bulk_task, return_exceptions=True)
        pending=list(self.tasks.values())
        for t in pending:t.cancel()
        await asyncio.gather(*pending,return_exceptions=True)
        await asyncio.gather(*(self.disconnect(n) for n in list(self.clients)))
        self.db.close()

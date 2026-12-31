"""A forward cluster is one post and one group list, sent by several accounts.

Each account is a *session* inside the cluster: its own round, its own
countdown, its own hold and its own reason. One session hitting FloodWait, a
dead socket or a ban must never touch its siblings.

These tests build the storage directly (no client), which is where the old
shape (one row per account) had to change.
"""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control"), str(root / "monitor")]

import backend as backend_mod  # noqa: E402

KEY = "abcdef0123456789abcdef0123456789"
GROUPS = "https://t.me/nhoma\nhttps://t.me/nhomb"


class Sessions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "telegram"
        self.folder.mkdir(parents=True)
        backend_mod.atomic(self.folder / "app.cfg", f"12345 {KEY}".encode("ascii"))
        self.b = backend_mod.Backend(self.folder)

    def tearDown(self):
        try:
            self.b.db.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except OSError:
            pass

    def account(self, slot):
        with self.b.db:
            self.b.db.execute(
                "INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                " VALUES(?,?,?,'saved',0)", (slot, f"Tài khoản {slot}", f"user{slot}"))
        (self.folder / f"slot-{slot}.session").write_bytes(b"authorized")

    def test_a_cluster_holds_several_sessions_each_with_its_own_round(self):
        for slot in (1, 2, 3):
            self.account(slot)
        cid = self.b.forward_add([1, 2, 3], "https://t.me/kenh/12",
                                 self.b.forward_links(GROUPS))
        sessions = self.b.forward_sessions(cid)
        self.assertEqual([1, 2, 3], [s["slot"] for s in sessions])
        self.assertEqual(3, len({s["round"] for s in sessions}))
        for s in sessions:
            self.assertEqual({"username:nhoma", "username:nhomb"},
                             {r["key"] for r in self.b.forward_rows(s["round"])})

    def test_removing_a_cluster_removes_every_session_and_its_rows(self):
        for slot in (1, 2):
            self.account(slot)
        cid = self.b.forward_add([1, 2], "https://t.me/kenh/12",
                                 self.b.forward_links(GROUPS))
        rounds = [s["round"] for s in self.b.forward_sessions(cid)]
        self.b.forward_remove(cid)
        self.assertEqual([], self.b.forward_sessions(cid))
        for round_no in rounds:
            self.assertEqual([], self.b.forward_rows(round_no))

    def test_a_new_account_can_join_an_existing_cluster(self):
        self.account(1)
        cid = self.b.forward_add([1], "https://t.me/kenh/12",
                                 self.b.forward_links(GROUPS))
        self.account(2)
        sid = self.b.forward_session_add(cid, 2)
        sessions = self.b.forward_sessions(cid)
        self.assertEqual([1, 2], [s["slot"] for s in sessions])
        mine = next(s for s in sessions if s["id"] == sid)
        self.assertEqual({"username:nhoma", "username:nhomb"},
                         {r["key"] for r in self.b.forward_rows(mine["round"])})

    def test_one_account_cannot_be_in_two_sessions(self):
        self.account(1)
        first = self.b.forward_add([1], "https://t.me/kenh/12",
                                   self.b.forward_links(GROUPS))
        with self.assertRaises(backend_mod.Problem):
            self.b.forward_add([1], "https://t.me/kenh/13",
                               self.b.forward_links(GROUPS))
        self.account(2)
        second = self.b.forward_add([2], "https://t.me/kenh/13",
                                    self.b.forward_links(GROUPS))
        with self.assertRaises(backend_mod.Problem):
            self.b.forward_session_add(first, 2)
        self.assertEqual([2], [s["slot"] for s in self.b.forward_sessions(second)])

    def test_cluster_view_reports_only_cluster_fields(self):
        for slot in (1, 2):
            self.account(slot)
        cid = self.b.forward_add([1, 2], "https://t.me/kenh/12",
                                 self.b.forward_links(GROUPS))
        view = self.b.forward_cluster(cid)
        self.assertEqual(
            {"id", "link", "created", "phase", "running", "sending", "holding",
             "paused", "done", "pending", "skipped", "total", "percent",
             "sessions", "count"},
            set(view))
        self.assertEqual(2, view["count"])
        for session in view["sessions"]:
            self.assertEqual({"username:nhoma", "username:nhomb"},
                             {row["key"] for row in session["items"]})
            self.assertIn("slot", session)
            self.assertIn("round", session)

    def test_status_view_has_no_mixed_top_level_fields(self):
        self.account(1)
        self.b.forward_add([1], "https://t.me/kenh/12",
                           self.b.forward_links(GROUPS))
        status = self.b.forward_status()
        self.assertEqual({"saved", "slots", "clusters", "count", "running", "phase"},
                         set(status))
        self.assertEqual(1, status["count"])
        self.assertEqual(1, len(status["clusters"][0]["sessions"]))

    def test_cluster_counts_and_percent(self):
        for slot in (1, 2):
            self.account(slot)
        cid = self.b.forward_add([1, 2], "https://t.me/kenh/12",
                                 self.b.forward_links(GROUPS))
        first = self.b.forward_sessions(cid)[0]
        rows = self.b.forward_rows(first["round"])
        self.b.forward_mark(first["round"], rows[0]["key"], "sent", "")
        self.b.forward_mark(first["round"], rows[1]["key"], "skipped", "Link mời đã hết hạn.")
        view = self.b.forward_cluster(cid)
        self.assertEqual((1, 1, 2, 4), (view["done"], view["skipped"],
                                        view["pending"], view["total"]))
        self.assertEqual(25, view["percent"])
        self.assertEqual("ready", view["phase"])
        self.assertEqual(0, view["sending"])
        self.assertEqual(0, view["holding"])
        self.assertEqual(0, view["paused"])


class SessionClient:
    """One fake client per account, told apart by the session file it copies.

    The backend copies slot-N.session to a scratch file before connecting, so
    the copy's bytes are the only thing that says which account this client is
    sending for. Sends are recorded per account, which is what lets a test say
    "this account kept going while that one held".
    """

    sent = {}
    holds = {}
    floods = {}
    made = []

    @classmethod
    def reset(cls):
        cls.sent = {}
        cls.holds = {}
        cls.floods = {}
        cls.made = []

    @classmethod
    def hold(cls, name):
        cls.holds[name] = True

    @classmethod
    def release(cls, name):
        cls.holds.pop(name, None)

    @classmethod
    def flood(cls, name, seconds):
        cls.floods.setdefault(name, []).append(seconds)

    def __init__(self, path, *creds, **opts):
        self.path = path
        self.creds = creds
        self.opts = opts
        self.name = Path(path).read_text() if Path(path).suffix == ".session" else ""
        SessionClient.made.append(self)

    async def connect(self):
        pass

    async def disconnect(self):
        pass

    async def is_user_authorized(self):
        return True

    async def get_entity(self, name):
        return name

    async def __call__(self, request):
        return True

    async def forward_messages(self, entity, message_ids, from_peer=None, **kw):
        name = self.name
        while SessionClient.holds.get(name):
            await asyncio.sleep(0.02)
        queue = SessionClient.floods.get(name)
        if queue and queue[0] is not None:
            seconds = queue.pop(0)
            raise backend_mod.errors.FloodWaitError(None, capture=seconds)
        SessionClient.sent.setdefault(name, []).append(entity)
        return [type("Message", (), {"id": len(SessionClient.sent[name])})()]

class TwoSessions(unittest.TestCase):
    """The run loop itself: one task per account, siblings never coupled."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "telegram"
        self.folder.mkdir(parents=True)
        backend_mod.atomic(self.folder / "app.cfg", f"12345 {KEY}".encode("ascii"))
        self.b = backend_mod.Backend(self.folder)
        self.b.factory = SessionClient
        SessionClient.reset()
        self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)

        def one_pass(sid):
            self.b.forward_stop(sid=sid)
            return 0
        self.b.forward_cycle = one_pass

    def tearDown(self):
        try:
            self.loop.run_until_complete(self.b.close())
            self.assertFalse(asyncio.all_tasks(self.loop))
        finally:
            self.tmp.cleanup()

    def account(self, slot):
        with self.b.db:
            self.b.db.execute(
                "INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                " VALUES(?,?,?,'saved',0)", (slot, f"Tài khoản {slot}", f"user{slot}"))
        # The run copies the session file, so the fake reads the copy's bytes
        # to know which account it is talking for.
        (self.folder / f"slot-{slot}.session").write_bytes(f"account-{slot}".encode())

    def cluster(self, slots, groups):
        for slot in slots:
            self.account(slot)
        return self.b.forward_add(slots, "https://t.me/kenh/12",
                                  self.b.forward_links("\n".join(groups)))

    def session_of(self, cid, slot):
        return next(s for s in self.b.forward_sessions(cid) if s["slot"] == slot)

    def run_until_idle(self, seconds=10):
        async def go():
            for _ in range(int(seconds / 0.01)):
                if not any(state.get("running") for state in self.b.forward_runs.values()):
                    return
                await asyncio.sleep(0.01)
            raise AssertionError("forward runs never stopped")
        self.loop.run_until_complete(go())

    def wait_for(self, sid, seconds=10):
        """Wait until one session's task is done, ignoring its siblings."""
        async def go():
            for _ in range(int(seconds / 0.01)):
                state = self.b.forward_runs.get(sid) or {}
                if not state.get("running"):
                    return
                await asyncio.sleep(0.01)
            raise AssertionError(f"session {sid} never stopped")
        self.loop.run_until_complete(go())

    def start(self, cid, sid=None):
        async def go():
            self.b._forward_begin(cid, (0, 0), 0, sid)
        self.loop.run_until_complete(go())

    def test_every_session_sends_the_whole_list(self):
        cid = self.cluster([1, 2], ["https://t.me/nhoma", "https://t.me/nhomb"])
        self.start(cid)
        self.assertEqual(2, len(self.b.forward_tasks))
        self.run_until_idle()
        self.assertEqual({"nhoma", "nhomb"}, set(SessionClient.sent["account-1"]))
        self.assertEqual({"nhoma", "nhomb"}, set(SessionClient.sent["account-2"]))
        view = self.b.forward_cluster(cid)
        self.assertEqual(4, view["done"])
        self.assertEqual(4, view["total"])
        self.assertEqual(2, view["count"])

    def test_stopping_one_session_leaves_its_sibling_sending(self):
        cid = self.cluster([1, 2], ["https://t.me/nhoma", "https://t.me/nhomb"])
        first = self.session_of(cid, 1)
        # The first account waits at its first send until the test releases it,
        # so its sibling can finish the whole list in the meantime.
        SessionClient.hold("account-1")
        self.start(cid)
        sibling = self.session_of(cid, 2)
        self.wait_for(sibling["id"])   # only the sibling can finish
        self.assertEqual({"nhoma", "nhomb"}, set(SessionClient.sent.get("account-2", [])))
        self.assertTrue((self.b.forward_runs.get(first["id"]) or {}).get("running"),
                        "the held session stopped on its own")
        self.b.forward_stop(sid=first["id"])
        SessionClient.release("account-1")
        self.run_until_idle()
        view = self.b.forward_cluster(cid)
        mine = next(s for s in view["sessions"] if s["id"] == first["id"])
        other = next(s for s in view["sessions"] if s["id"] != first["id"])
        self.assertEqual("paused", mine["phase"])
        self.assertFalse(mine["running"])
        self.assertEqual(0, mine["done"])
        self.assertEqual(2, other["done"])
        self.assertFalse(view["running"])
        # The stopped session sent nothing; only its sibling filled the list.
        self.assertEqual([], SessionClient.sent.get("account-1", []))
        self.assertEqual(2, view["done"])

    def test_a_flood_wait_on_one_session_leaves_the_other_sending(self):
        cid = self.cluster([1, 2], ["https://t.me/nhoma", "https://t.me/nhomb"])
        SessionClient.flood("account-1", 1)
        self.start(cid)
        seen = None
        for _ in range(500):
            view = self.b.forward_cluster(cid)
            holding = next((s for s in view["sessions"] if s["hold"]), None)
            if holding:
                seen = view
                break
            self.loop.run_until_complete(asyncio.sleep(0.01))
        self.assertIsNotNone(seen, "no session entered the FloodWait hold")
        self.assertTrue(seen["running"])
        self.assertEqual("1", str(seen["holding"]))
        # The sibling is not held: wait for it to finish its own list, which is
        # what proves the hold did not reach it.
        held = next(s["id"] for s in seen["sessions"] if s["hold"])
        sibling = next(s["id"] for s in seen["sessions"] if not s["hold"])
        self.assertTrue((self.b.forward_runs.get(held) or {}).get("hold"),
                        "the held session left its hold before the sibling finished")
        self.wait_for(sibling)
        self.assertEqual({"nhoma", "nhomb"}, set(SessionClient.sent.get("account-2", [])))
        self.run_until_idle()
        view = self.b.forward_cluster(cid)
        self.assertEqual(4, view["done"])
        for session in view["sessions"]:
            self.assertEqual("", session["hold"])

    def test_hold_reason_follows_live_countdown(self):
        cid = self.cluster([1], ["https://t.me/nhoma"])
        SessionClient.flood("account-1", 4)
        self.start(cid)
        seen = []
        async def go():
            for _ in range(400):
                view = self.b.forward_cluster(cid)
                session = view["sessions"][0]
                if session["hold"]:
                    seen.append((session["next_in"], session["reason"]))
                    if session["next_in"] <= 3:
                        break
                await asyncio.sleep(0.01)
        self.loop.run_until_complete(go())
        self.assertTrue(seen, "no session entered the FloodWait hold")
        left, reason = seen[-1]
        self.assertLessEqual(left, 3, "the hold never ticked down")
        span = backend_mod._forward_span(left)
        self.assertEqual(f"Telegram yêu cầu đợi {span}. Cụm tự chạy tiếp khi hết đợi.",
                         reason)
        self.b.forward_stop(cid)
        self.run_until_idle()


if __name__ == "__main__":
    unittest.main()

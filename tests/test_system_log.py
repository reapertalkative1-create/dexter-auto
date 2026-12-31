"""The local system log: real events stored in SQLite by the backend.

The web "Nhật ký hệ thống" page only presents these rows; everything that
matters (persistence, trimming, filtering, clearing, no secrets or links in
messages) is decided here.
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


class LogCase(unittest.TestCase):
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


class Storage(LogCase):
    def test_schema_and_newest_first(self):
        self.b.log_event("forward", "Bắt đầu cụm #1.")
        self.b.log_event("proxy", "Đã kiểm tra 2 proxy: 1 sống, 1 chết.", "warn")
        events = self.b.system_logs()
        self.assertEqual(2, len(events) - sum("khởi động" in e["message"] for e in events))
        self.assertEqual({"id", "at", "level", "area", "message"}, set(events[0]))
        self.assertEqual("proxy", events[0]["area"])
        self.assertEqual("warn", events[0]["level"])
        self.assertGreaterEqual(events[0]["id"], events[1]["id"])
        self.assertGreater(events[0]["at"], 0)

    def test_app_start_is_recorded(self):
        messages = [e["message"] for e in self.b.system_logs(area="system")]
        self.assertTrue(any("DEXTER khởi động" in m for m in messages), messages)

    def test_persists_across_reopen(self):
        self.b.log_event("forward", "Mốc cần giữ.")
        self.b.db.close()
        again = backend_mod.Backend(self.folder)
        try:
            messages = [e["message"] for e in again.system_logs()]
            self.assertIn("Mốc cần giữ.", messages)
        finally:
            again.db.close()

    def test_trim_to_limit(self):
        for i in range(backend_mod.LOG_LIMIT + 15):
            self.b.log_event("system", f"mục {i}")
        events = self.b.system_logs(limit=5000)
        self.assertEqual(backend_mod.LOG_LIMIT, len(events))
        self.assertEqual("mục 1014", events[0]["message"])
        self.assertEqual("mục 15", events[-1]["message"])

    def test_filter_by_area_and_clear(self):
        self.b.log_event("proxy", "proxy sống.")
        self.b.log_event("forward", "bắt đầu cụm.")
        only = self.b.system_logs(area="proxy")
        self.assertTrue(only)
        self.assertTrue(all(e["area"] == "proxy" for e in only))
        self.b.clear_logs()
        after = self.b.system_logs()
        self.assertEqual(1, len(after), after)
        self.assertEqual("system", after[0]["area"])
        self.assertIn("Đã xoá nhật ký hệ thống", after[0]["message"])

    def test_messages_strip_links_and_secrets(self):
        self.b.log_event("forward", "Bỏ qua https://t.me/nhoma t.me/nhomb @user "
                                   "token=abc 0123456789abcdef0123456789abcdef")
        message = self.b.system_logs()[0]["message"]
        for bad in ("http", "t.me/", "@user", "token=", "0123456789abcdef"):
            self.assertNotIn(bad, message)
        self.assertEqual("Bỏ qua", message)

    def test_unknown_area_is_rejected(self):
        with self.assertRaises(ValueError):
            self.b.log_event("bogus", "x")
        with self.assertRaises(ValueError):
            self.b.log_event("system", "x", level="bogus")


class FakeClient:
    floods = {}
    revoked = False
    refuse = set()
    made = []

    @classmethod
    def reset(cls):
        cls.floods = {}
        cls.revoked = False
        cls.refuse = set()
        cls.made = []

    def __init__(self, path, *creds, **opts):
        self.sent = []
        FakeClient.made.append(self)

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
        if FakeClient.revoked:
            raise backend_mod.errors.AuthKeyUnregisteredError(None)
        queue = FakeClient.floods.get(entity)
        if queue:
            raise backend_mod.errors.FloodWaitError(None, capture=queue.pop(0))
        if entity in FakeClient.refuse:
            raise backend_mod.errors.ChatWriteForbiddenError(None)
        self.sent.append(entity)
        return [type("Message", (), {"id": len(self.sent)})()]


class Events(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "telegram"
        self.folder.mkdir(parents=True)
        backend_mod.atomic(self.folder / "app.cfg", f"12345 {KEY}".encode("ascii"))
        self.b = backend_mod.Backend(self.folder)
        self.b.factory = FakeClient
        FakeClient.reset()
        self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)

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
        (self.folder / f"slot-{slot}.session").write_bytes(b"authorized")

    def cluster(self, groups, slot=1):
        self.account(slot)
        return self.b.forward_add([slot], "https://t.me/kenh/12",
                                  self.b.forward_links("\n".join(groups)))

    def run_until_idle(self, seconds=10):
        async def go():
            for _ in range(int(seconds / 0.01)):
                if not any(state.get("running") for state in self.b.forward_runs.values()):
                    return
                await asyncio.sleep(0.01)
            raise AssertionError("forward runs never stopped")
        self.loop.run_until_complete(go())

    def start(self, cid):
        async def go():
            self.b._forward_begin(cid, (0, 0), 0)
        self.loop.run_until_complete(go())

    def messages(self, area="forward"):
        return [e for e in self.b.system_logs(area=area) if e["area"] == area]

    def test_start_hold_resume_round_and_stop_are_logged(self):
        cid = self.cluster(["https://t.me/nhoma"])
        FakeClient.floods = {"nhoma": [1]}
        ones = []
        def one_pass(sid):
            self.b.forward_stop(sid=sid)
            return 0
        self.b.forward_cycle = one_pass
        self.start(cid)
        self.run_until_idle()
        events = self.messages("forward")
        text = "\n".join(e["message"] for e in events)
        self.assertIn("Bắt đầu cụm #", text)
        self.assertIn("chờ Telegram 1 giây", text)
        self.assertIn("tự chạy tiếp sau khi hết đợi", text)
        self.assertIn("xong vòng: 1 đã gửi, 0 bỏ qua", text)
        self.assertIn("Đã dừng", text)
        levels = {e["level"] for e in events}
        self.assertIn("warn", levels)
        for event in events:
            self.assertNotIn("nhoma", event["message"])
            self.assertNotIn("http", event["message"])
            self.assertNotIn("user1", event["message"])

    def test_halt_is_logged_as_error_with_reason(self):
        cid = self.cluster(["https://t.me/nhoma"])
        FakeClient.revoked = True
        self.start(cid)
        self.run_until_idle()
        errors = [e for e in self.messages("forward") if e["level"] == "error"]
        self.assertTrue(errors, self.messages("forward"))
        self.assertIn("Phiên đã bị thu hồi", errors[0]["message"])
        self.assertIn("Tài khoản #1", errors[0]["message"])

    def test_refused_group_does_not_spam_the_log(self):
        cid = self.cluster(["https://t.me/nhombad", "https://t.me/nhomgood"])
        FakeClient.refuse = {"nhombad"}
        def one_pass(sid):
            self.b.forward_stop(sid=sid)
            return 0
        self.b.forward_cycle = one_pass
        self.start(cid)
        self.run_until_idle()
        text = "\n".join(e["message"] for e in self.messages("forward"))
        self.assertNotIn("nhombad", text)
        self.assertNotIn("Bỏ qua", text)
        self.assertIn("xong vòng: 1 đã gửi, 1 bỏ qua", text)

    def test_remove_and_clear_are_logged(self):
        cid = self.cluster(["https://t.me/nhoma"])
        self.b.forward_remove(cid)
        self.assertIn("Đã xoá cụm #", "\n".join(e["message"] for e in self.messages("forward")))
        self.b.forward_clear()
        self.assertIn("Đã xoá mọi cụm chuyển tiếp",
                      "\n".join(e["message"] for e in self.messages("forward")))

    def test_configure_and_proxy_check_are_logged(self):
        self.b.configure({"api_id": "12345", "api_hash": "b" * 32, "replace": True})
        self.assertIn("Đã lưu API ID/Hash", "\n".join(e["message"] for e in self.messages("account")))
        self.b.registry.proxy_add([("http", "1.2.3.4", 8080, "", "", "x")])
        async def alive(pid, row):
            return (pid, "alive")
        self.b._proxy_check = alive
        async def go():
            n = self.b.proxy_check_start()
            self.assertEqual(1, n)
            await self.b.proxy_task
        self.loop.run_until_complete(go())
        text = "\n".join(e["message"] for e in self.messages("proxy"))
        self.assertIn("Đã kiểm tra 1 proxy: 1 sống, 0 chết", text)

    def test_bulk_health_finish_is_logged(self):
        self.b.bulk = {"op": "health", "slots": [1, 2], "done": 0, "running": True,
                       "active": 0, "started": 0}
        self.b.start = lambda op, n: None
        async def go():
            await self.b._bulk_run("health", [1, 2])
        self.loop.run_until_complete(go())
        text = "\n".join(e["message"] for e in self.messages("account"))
        self.assertIn("Đã kiểm tra sức khoẻ 2 tài khoản", text)

    def test_login_outcome_is_logged_without_secrets(self):
        async def fake_attempt(op, n, method, new):
            return {"slot": n, "ok": True, "message": "ok"}
        self.b._attempt = fake_attempt
        async def go():
            await self.b.run("login", 3, "qr", True)
        self.loop.run_until_complete(go())
        text = "\n".join(e["message"] for e in self.messages("account"))
        self.assertIn("Đăng nhập slot #3 thành công", text)

    def test_import_summary_is_logged(self):
        self.b.imports = {"running": True, "total": 2, "done": 2, "ok": 1, "failed": 1,
                          "items": []}
        self.b.import_queue.clear()
        self.b.import_more = False
        self.loop.run_until_complete(self.b._import_run())
        text = "\n".join(e["message"] for e in self.messages("account"))
        self.assertIn("Đã nhập 1 tệp phiên, 1 tệp lỗi", text)


if __name__ == "__main__":
    unittest.main()

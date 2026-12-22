"""A transient import failure gets one more try; a permanent one does not.

Tens of thousands of files go through the import queue. A dropped socket or a
short FloodWait would otherwise mark a perfectly good session as failed, while a
revoked session must be reported at once instead of burning two dials per file.
"""
import asyncio, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control"), str(root / "monitor")]
import backend

backend.SPAMBOT_PAUSE = 0

KEY = "abcdef0123456789abcdef0123456789"
CLEAN = "Good news, no limits are currently applied to your account. You're free as a bird!"


class Fake:
    """Records every dial, and can fail the first ones on purpose."""
    opened = []
    failures = []
    reply = CLEAN

    def __init__(self, path, *creds, **opts):
        self.path = Path(path)
        self.opts = opts
        self.connected = False
        self.opened.append(self)

    async def connect(self):
        if Fake.failures:
            raise Fake.failures.pop(0)
        self.connected = True

    async def disconnect(self):
        self.connected = False

    def is_connected(self):
        return self.connected

    async def is_user_authorized(self):
        return True

    async def get_me(self):
        return SimpleNamespace(first_name="Kho", last_name="Hang", is_self=True,
                               deleted=False, username="kho", scam=False, restricted=False)

    async def get_entity(self, name):
        return name

    def conversation(self, bot, timeout=25):
        class Talk:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def send_message(self, what):
                return SimpleNamespace(id=1)

            async def get_response(self):
                return SimpleNamespace(raw_text=Fake.reply)

        return Talk()


class ImportRetry(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        Fake.opened = []
        Fake.failures = []
        Fake.reply = CLEAN
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "telegram"
        self.folder.mkdir(parents=True)
        backend.atomic(self.folder / "app.cfg", f"12345 {KEY}".encode("ascii"))
        self.b = backend.Backend(self.folder)
        self.b.factory = Fake
        self.b.check_import_close(True)
        self.b.registry.save(1, SimpleNamespace(first_name="A", last_name="", username=""))
        (self.folder / "slot-1.session").write_bytes(b"authorized")

    async def asyncTearDown(self):
        await self.b.close()
        self.tmp.cleanup()

    async def run_import(self):
        self.b.start("import", 1)
        await asyncio.gather(*list(self.b.tasks.values()), return_exceptions=True)

    async def test_a_dropped_connection_is_retried_once(self):
        Fake.failures = [OSError("mạng rớt")]

        await self.run_import()

        # Two dials: the failed one and the retry that succeeded.
        self.assertEqual(len(Fake.opened), 2)
        outs = [self.b.last_result.get(1, {})]
        self.assertTrue(outs[0].get("ok"), outs)
        row = [r for r in self.b.registry.rows() if r["slot"] == 1][0]
        self.assertEqual(row["health"], "ok")
        self.assertEqual(row["state"], "saved")

    async def test_a_revoked_session_is_not_retried(self):
        Fake.failures = [backend.errors.AuthKeyUnregisteredError(None)]

        await self.run_import()

        self.assertEqual(len(Fake.opened), 1)
        row = [r for r in self.b.registry.rows() if r["slot"] == 1][0]
        self.assertEqual(row["health"], "revoked")
        self.assertEqual(row["state"], "reauth")

    async def test_a_short_flood_wait_is_waited_out_and_retried(self):
        Fake.failures = [backend.errors.FloodWaitError(None, 1)]

        await self.run_import()

        self.assertEqual(len(Fake.opened), 2)
        row = [r for r in self.b.registry.rows() if r["slot"] == 1][0]
        self.assertEqual(row["health"], "ok")
        self.assertEqual(row["state"], "saved")

    async def test_a_long_flood_wait_is_reported_instead_of_waited(self):
        Fake.failures = [backend.errors.FloodWaitError(None, 3600)]

        await self.run_import()

        self.assertEqual(len(Fake.opened), 1)
        self.assertIn("3600", self.b.last_result.get(1, {}).get("message", ""))


if __name__ == "__main__":
    unittest.main()

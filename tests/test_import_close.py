"""An imported account is checked and then closed, not left running.

The user wanted one thing from an import: to know whether the session still
works and whether Telegram limited it. Keeping thousands of clients connected
afterwards served no purpose and cost memory, so an import now reuses its own
connection for the health check and disconnects at the end.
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
LIMITED = ("I'm very sorry that you had to contact me. Unfortunately, some "
           "Telegram features are unavailable for your account right now.")


class FakeClient:
    """Just enough of a client for import and the health check."""
    opened = []
    reply = CLEAN
    error = None

    def __init__(self, path, *creds, **opts):
        self.path = Path(path)
        self.creds = creds
        self.opts = opts
        self.connected = False
        self.disconnected = False
        self.opened.append(self)

    async def connect(self):
        self.connected = True

    async def disconnect(self):
        self.connected = False
        self.disconnected = True

    def is_connected(self):
        return self.connected

    async def is_user_authorized(self):
        return True

    async def get_me(self):
        if FakeClient.error is not None:
            raise FakeClient.error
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
                return SimpleNamespace(raw_text=FakeClient.reply)

        return Talk()


class ImportCloses(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        FakeClient.opened = []
        FakeClient.reply = CLEAN
        FakeClient.error = None
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "telegram"
        self.folder.mkdir(parents=True)
        backend.atomic(self.folder / "app.cfg", f"12345 {KEY}".encode("ascii"))
        self.b = backend.Backend(self.folder)
        self.b.factory = FakeClient
        # A session file only has to exist and be non-empty: the fake client is
        # the one that answers Telegram, and it does not read the file.
        # The panel ticks "check then close" by default; the tests ask for the
        # same behaviour explicitly so a stored setting cannot change them.
        self.b.check_import_close(True)
        (self.folder / "slot-1.session").write_bytes(b"authorized")
        self.b.registry.save(1, SimpleNamespace(first_name="A", last_name="", username=""))

    async def asyncTearDown(self):
        await self.b.close()
        self.tmp.cleanup()

    async def run_import(self):
        self.b.start("import", 1)
        await asyncio.gather(*list(self.b.tasks.values()), return_exceptions=True)

    async def account(self):
        return [row for row in self.b.registry.rows() if row["slot"] == 1][0]

    async def test_import_checks_the_account_and_closes_it(self):
        await self.run_import()

        row = await self.account()
        self.assertEqual(row["health"], "ok")
        self.assertEqual(row["state"], "saved")
        self.assertEqual(self.b.clients, {})
        self.assertTrue(FakeClient.opened[-1].disconnected)

    async def test_a_limited_account_is_kept_and_marked(self):
        FakeClient.reply = LIMITED

        await self.run_import()

        row = await self.account()
        self.assertEqual(row["health"], "limited")
        self.assertEqual(row["health_note"], "Tạm khoá: bị hạn chế gửi tin.")
        self.assertEqual(row["state"], "saved")
        self.assertEqual(self.b.clients, {})
        self.assertTrue(FakeClient.opened[-1].disconnected)

    async def test_the_check_reuses_the_import_connection(self):
        # One connection per imported file, never two: a second dial would
        # double the import time and its proxy traffic.
        await self.run_import()

        self.assertEqual(len(FakeClient.opened), 1)

    async def test_a_revoked_session_stays_flagged_for_reauth(self):
        FakeClient.error = backend.errors.AuthKeyUnregisteredError(None)

        await self.run_import()

        row = await self.account()
        self.assertEqual(row["health"], "revoked")
        self.assertEqual(row["state"], "reauth")
        self.assertEqual(self.b.clients, {})
        self.assertTrue(FakeClient.opened[-1].disconnected)


if __name__ == "__main__":
    unittest.main()

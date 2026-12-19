import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock,MagicMock,patch
from backend import Backend
from telethon import types,errors,functions

class Live(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.b=Backend(Path(self.tmp.name))
        self.c=MagicMock()
        self.c.is_connected.return_value=True
        self.c.is_user_authorized=AsyncMock(return_value=True)
        self.c.disconnect=AsyncMock()
        self.c.log_out=AsyncMock(return_value=True)
        self.c2=AsyncMock(return_value=[types.User(id=1,is_self=True,first_name="Lan",username="qa_lan")])
        self.c2.is_connected=self.c.is_connected
        self.c2.is_user_authorized=self.c.is_user_authorized
        self.c2.disconnect=self.c.disconnect
        self.c2.log_out=self.c.log_out
        self.p=patch("telethon.TelegramClient",return_value=self.c2)
        self.p.start()
    def tearDown(self):
        self.p.stop()
        self.b.registry.db.close()
        self.tmp.cleanup()
    async def test_lifecycle(self):
        b=self.b
        b.credentials=(1,"fake")
        await b.command("add",0)
        self.assertEqual(b.snapshot()["accounts"][0]["name"],"Lan")
        self.assertEqual(b.snapshot()["accounts"][0]["state"],"live")
        self.c.disconnect.assert_not_awaited()
        (b.registry.folder/"slot-1.session").touch()
        await b.command("check",1)
        self.assertIsInstance(self.c2.await_args.args[0],functions.users.GetUsersRequest)
        await b.command("stop",1)
        self.c.disconnect.assert_awaited_once()
        self.assertEqual(b.snapshot()["accounts"][0]["state"],"saved")
        with patch("tkinter.messagebox.askyesno",return_value=True):
            await b.command("logout",1)
        self.assertEqual(b.snapshot()["accounts"],[])
    async def test_errors(self):
        await self.b.perform("login",1,(1,"fake"))
        (self.b.registry.folder/"slot-1.session").touch()
        for exc,state in [(TimeoutError(),"unknown"),(errors.FloodWaitError(None,capture=20),"unknown"),(errors.AuthKeyUnregisteredError(None),"reauth")]:
            self.c2.side_effect=exc
            await self.b.perform("check",1,(1,"fake"))
            self.assertEqual(self.b.snapshot()["accounts"][0]["state"],state)
    async def test_cancel(self):
        self.c.is_user_authorized.return_value=False
        with patch("telegram_ui.authorize",AsyncMock(return_value="cancelled")):
            self.assertEqual(await self.b.perform("login",1,(1,"fake")),"cancelled")
        self.assertEqual(self.b.snapshot()["accounts"],[])

class PhoneLogin(unittest.IsolatedAsyncioTestCase):
    async def test_phone_then_password(self):
        from telegram_ui import authorize_phone
        client=AsyncMock()
        client.sign_in.side_effect=[errors.SessionPasswordNeededError(None),None]
        with patch("telegram_ui.prompt",AsyncMock(side_effect=[(["+1 202 555 0100"],False),(["00000"],False),(["dummy"],False)])):
            self.assertIsNone(await authorize_phone(client,"Test"))
        client.send_code_request.assert_awaited_once_with("+12025550100")
        self.assertEqual(client.sign_in.await_count,2)
        client.sign_in.assert_awaited_with(password="dummy")

    async def test_cancel_and_invalid(self):
        from telegram_ui import authorize_phone
        client=AsyncMock()
        with patch("telegram_ui.prompt",AsyncMock(side_effect=[None,(["bad"],False)])):
            for _ in range(2):
                self.assertTrue(await authorize_phone(client,"Test"))
        client.send_code_request.assert_not_awaited()

import unittest
from unittest.mock import AsyncMock, patch
import telegram_ui as ui

class TestLinks(unittest.TestCase):
    def test_reject(self):
        for link in ("check/0","check/51","login/01","check/1,2","check/../1","login/3?q","check/1/evil","delete/1"):
            with self.assertRaises(ValueError):
                ui.parse("dexter-login://"+link)
        self.assertEqual(ui.parse("dexter-login://check/50"), ("check","50"))

class Live(unittest.IsolatedAsyncioTestCase):
    async def test_real_request_shape(self):
        from telethon import types, functions, errors
        c = AsyncMock()
        c.return_value=[types.User(id=1,is_self=True)]
        self.assertTrue((await ui.operate(c,"check","")).startswith("LIVE"))
        request=c.await_args.args[0]
        self.assertIsInstance(request,functions.users.GetUsersRequest)
        self.assertIsInstance(request.id[0],types.InputUserSelf)
        c.disconnect.assert_awaited_once()
        c.is_user_authorized.assert_not_called()
        c.return_value=[types.User(id=1,is_self=True,deleted=True)]
        self.assertIn("đã bị xóa",await ui.operate(c,"check",""))
        c.return_value=[]
        self.assertIn("Chưa xác định",await ui.operate(c,"check",""))
        for error,result in [(TimeoutError(),ui.UNKNOWN),(errors.AuthKeyUnregisteredError(None),ui.REAUTH),
                            (errors.SessionRevokedError(None),ui.REAUTH),(errors.FloodWaitError(None,capture=20),"20 giây")]:
            c.side_effect=error
            self.assertIn(result,await ui.operate(c,"check",""))

    async def test_cancel(self):
        c=AsyncMock()
        c.is_user_authorized.return_value=False
        with patch.object(ui,"authorize",AsyncMock(return_value="cancelled")):
            self.assertEqual(await ui.operate(c,"login",""),"cancelled")
        c.assert_not_awaited()
        c.disconnect.assert_awaited_once()

    async def test_logout(self):
        c=AsyncMock()
        c.log_out.return_value=False
        self.assertIn("Chưa",await ui.operate(c,"logout",""))
        c.log_out.return_value=True
        self.assertEqual(await ui.operate(c,"logout",""),"Đã đăng xuất.")

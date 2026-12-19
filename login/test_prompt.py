import asyncio
import os
import unittest
from unittest.mock import AsyncMock

@unittest.skipUnless(os.name=="nt" or os.environ.get("DISPLAY"),"Requires Tk display")
class WindowTest(unittest.IsolatedAsyncioTestCase):
    async def test_prompt_and_qr_cancel(self):
        import tkinter as tk
        from telegram_ui import authorize,prompt
        root=tk.Tk()
        try:
            task=asyncio.create_task(prompt("Test",[("ID",False),("Hash",True)],True))
            await asyncio.sleep(.2)
            root.update()
            win=next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
            fields=win.winfo_children()[0].winfo_children()
            inputs=[w for w in fields if isinstance(w,tk.Entry)]
            inputs[0].insert(0,"123")
            inputs[1].insert(0,"a"*32)
            next(w for w in fields if isinstance(w,tk.Button)).invoke()
            self.assertEqual(await asyncio.wait_for(task,2),(["123","a"*32],False))
            client=AsyncMock()
            qr=client.qr_login.return_value
            qr.url="https://example.invalid/test"
            qr.wait=asyncio.Event().wait
            request=asyncio.create_task(authorize(client,"Test"))
            await asyncio.sleep(.35)
            root.update()
            win=next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
            self.assertTrue(any(w.cget("image") for w in win.winfo_children()))
            win.destroy()
            self.assertIn("hủy",await asyncio.wait_for(request,2))
        finally:
            root.destroy()

    async def test_desktop_methods(self):
        import tkinter as tk
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import server

        # Drive the real desktop window until the API setup opens. No Telegram traffic.
        with tempfile.TemporaryDirectory() as d,patch("server.webbrowser.open"),patch("tkinter.messagebox.askyesno",return_value=True):
            task=asyncio.create_task(server.serve(Path(d)))

            async def wait_widget(find):
                for _ in range(100):
                    if task.done():
                        await task
                        self.fail("Backend exited")
                    await asyncio.sleep(.05)
                    widget=find()
                    if widget:
                        return widget
                self.fail("Window or control missing")

            root=await wait_widget(lambda:tk._default_root)
            def popups():
                return [w for w in root.winfo_children() if isinstance(w,tk.Toplevel)]
            try:
                for label,tag in [("Quét mã QR","QR"),("Nhập số điện thoại","Số điện thoại")]:
                    direct=next(w for w in root.winfo_children() if isinstance(w,tk.Button) and w.cget("text")==label)
                    direct.invoke()
                    win=(await wait_widget(popups))[0]
                    self.assertIn(tag,win.title())
                    win.destroy()
                    await asyncio.sleep(.3)
            finally:
                if not task.done():
                    root.tk.call(root.protocol("WM_DELETE_WINDOW"))
                    await asyncio.wait_for(task,3)

    async def test_confirm_native(self):
        import tkinter as tk
        from telegram_ui import confirm_desktop
        root=tk.Tk()
        try:
            for mode,action in (("phone","Tiếp tục"),("qr","Hủy")):
                task=asyncio.create_task(confirm_desktop(mode))
                await asyncio.sleep(.2)
                root.update()
                win=next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
                next(w for w in win.winfo_children() if isinstance(w,tk.Button) and w.cget("text")==action).invoke()
                self.assertEqual(await asyncio.wait_for(task,2),action=="Tiếp tục")
        finally:
            root.destroy()

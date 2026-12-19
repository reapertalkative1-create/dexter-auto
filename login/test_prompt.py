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

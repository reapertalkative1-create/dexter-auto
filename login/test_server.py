import asyncio
import tempfile
import unittest
import re
from pathlib import Path
from unittest.mock import patch
import server

class ApiTest(unittest.IsolatedAsyncioTestCase):
    async def test_loopback(self):
        self.closed=False
        def start(*args):self.address=args[0]
        def close(event,cb):self.quit_backend=cb
        async def send(method="GET",path="/",headers=""):
            reader,writer=await asyncio.open_connection("127.0.0.1",18769)
            writer.write((f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:18769\r\n"+headers+"\r\n").encode())
            await writer.drain()
            result=(await reader.read()).decode()
            writer.close()
            return result
        with tempfile.TemporaryDirectory() as d,patch("server.tk.Tk") as tk,patch("server.tk.Label"),patch("server.tk.Button"),patch("server.webbrowser.open",side_effect=start),patch("tkinter.messagebox.askyesno",return_value=True):
            tk.return_value.protocol.side_effect=close
            task=asyncio.create_task(server.serve(Path(d)))
            try:
                for i in range(100):
                    if hasattr(self,"address"):break
                    await asyncio.sleep(.02)
                self.assertEqual(self.address,"http://127.0.0.1:18769")
                page=await send()
                key=re.search(r'const localKey="([a-f0-9]{64})"',page)[1]
                self.assertIn("403 Response",await send(path="/accounts"))
                header=f"X-Dexter: {key}\r\n"
                self.assertIn('"accounts": []',await send(path="/accounts",headers=header))
                self.assertIn("403 Response",await send("POST","/add",header+"Origin: https://example.org\r\n"))
                self.assertIn("403 Response",await send("POST","/check/51",header+"Origin: "+self.address+"\r\n"))
                self.assertIn("202 Response",await send("POST","/check/1",header+"Origin: "+self.address+"\r\n"))
                await asyncio.sleep(.1)
                self.quit_backend()
                await asyncio.wait_for(task,2)
            finally:
                if not task.done():task.cancel()

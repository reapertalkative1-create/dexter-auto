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
                from unittest.mock import AsyncMock
                pending=asyncio.Event()
                async def settings(*args):
                    await pending.wait()
                    return None
                with patch("telegram_ui.config",AsyncMock(side_effect=settings)) as cfg:
                    await server.serve(Path(d),start_login=True)
                    await asyncio.sleep(.15)
                    cfg.assert_awaited_once()
                    snapshot=await send(path="/accounts",headers=header)
                    self.assertIn('"busy": true',snapshot)
                    self.assertIn("409 Response",await send("POST","/add",header+"Origin: "+self.address+"\r\n"))
                    pending.set()
                    await asyncio.sleep(.12)
                    self.assertIn('"busy": false',await send(path="/accounts",headers=header))
                    self.assertIn("202 Response",await send("POST","/add",header+"Origin: "+self.address+"\r\n"))
                    await asyncio.sleep(.12)
                    self.assertEqual(cfg.await_count,2)
                self.quit_backend()
                await asyncio.wait_for(task,2)
            finally:
                if not task.done():task.cancel()

class DesktopBridgeTest(unittest.IsolatedAsyncioTestCase):
    async def test_bridge(self):
        from unittest.mock import AsyncMock
        from backend import Backend, LoginJobs
        from contextlib import closing
        with tempfile.TemporaryDirectory() as folder:
            backend=Backend(Path(folder))
            with closing(backend.registry.db):
                jobs=LoginJobs(backend)
                headers={"origin":server.WEB_ORIGIN,"x-dexter-desktop":"1"}

                def dispatch(path,verb="POST",h=None):
                    return server.desktop_request(verb,path,headers if h is None else h,backend,jobs)

                for mode in ("qr","phone"):
                    identity=("b" if mode=="qr" else "c")*32
                    start="/desktop/start/"+mode+"/"+identity
                    status="/desktop/status/"+identity
                    self.assertEqual(dispatch(start,"GET")[0],403)
                    self.assertEqual(dispatch(start,h={"origin":server.WEB_ORIGIN})[0],403)
                    self.assertEqual(dispatch(start,h={**headers,"origin":"https://other.invalid"})[0],403)
                    self.assertEqual(dispatch("/accounts","GET")[0],403)
                    self.assertEqual(dispatch("/desktop/start/other/"+identity)[0],403)
                    self.assertEqual(dispatch(start,"OPTIONS",{"origin":server.WEB_ORIGIN,
                        "access-control-request-method":"POST"})[0],204)
                    self.assertEqual(dispatch(status,"GET")[1],{"phase":"missing"})
                    pending=asyncio.Event()
                    async def confirm(selected):
                        self.assertEqual(selected,mode)
                        await pending.wait()
                        return mode=="phone"

                    with patch("telegram_ui.confirm_desktop",AsyncMock(side_effect=confirm)) as prompt,patch.object(Backend,"command",AsyncMock()) as command:
                        code,data,cors=dispatch(start)
                        self.assertEqual(code,202)
                        self.assertIn("Access-Control-Allow-Origin: "+server.WEB_ORIGIN,cors)
                        self.assertEqual(data,{"phase":"confirm"})
                        self.assertEqual(dispatch(start)[0],409)
                        await asyncio.sleep(.02)
                        command.assert_not_awaited()
                        self.assertEqual(dispatch(status,"GET")[1],{"phase":"confirm"})
                        pending.set()
                        await asyncio.gather(*jobs.tasks.values())
                        prompt.assert_awaited_once_with(mode)
                        self.assertEqual(command.await_count,int(mode=="phone"))
                        self.assertEqual(dispatch(status,"GET")[1],{"phase":"stopped"})
                        self.assertEqual(dispatch(start)[0],409)
                        self.assertNotIn("note",dispatch(status,"GET")[1])
                        self.assertFalse(jobs.slots)

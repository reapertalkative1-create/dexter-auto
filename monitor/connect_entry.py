"""DEXTER desktop entry point and offline check for the packaged application."""
from pathlib import Path
import sys

if not getattr(sys,"frozen",False):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"login"))

import launcher


def self_test():
    import asyncio
    import tempfile
    import psutil
    import qrcode
    import telethon
    import server
    import telegram_ui
    import vault

    async def smoke(home):
        started=asyncio.Event()
        app=None
        def ready(origin,window):
            nonlocal app
            app=window
            started.set()
        task=asyncio.create_task(server.serve(home,ready=ready))
        try:
            await asyncio.wait_for(started.wait(),10)
            assert set(app.methods)=={"qr","phone"} and app.entry.winfo_exists()
            assert not app.connected
            assert 0<=psutil.virtual_memory().percent<=100
            sample=await asyncio.to_thread(app.client.sample)
            assert sample["online"]
            reader,writer=await asyncio.open_connection("127.0.0.1",server.PORT)
            writer.write(f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{server.PORT}\r\n\r\n".encode())
            await writer.drain()
            page=await asyncio.wait_for(reader.read(),4)
            writer.close()
            await writer.wait_closed()
            assert b'200 Response' in page and b'id="tgQr"' in page and b'id="tgPhone"' in page
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)

    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(smoke(Path(folder)))
    return 0


if __name__=="__main__":
    if sys.argv[1:]==["--self-test"]:
        try:
            sys.exit(self_test())
        except Exception:
            import traceback
            Path("desktop-smoke.log").write_text(traceback.format_exc(),encoding="utf-8")
            sys.exit(1)
    launcher.main()

"""Single per-machine loopback listener. Reopening the app reuses the current controller."""
import os
import sys
import re
import asyncio
import webbrowser
import tempfile
from pathlib import Path
if not getattr(sys,"frozen",False):
    source=Path(__file__).resolve()
    sys.path[:0]=[str(source.parent),str(source.parents[2]/"monitor")]
from backend import protect
from server import Controller,PORT,dashboard_url

HOME=(Path(os.environ["LOCALAPPDATA"]) if os.name=="nt" else Path.home()/".local"/"share")/"DexterLogin"

async def reopen(home,port,background=False,opener=webbrowser.open):
    import json
    for i in range(20):
        try:
            key=protect((home/"controller.key").read_bytes(),False).decode()
            if not re.fullmatch("[a-f0-9]{64}",key):return False
            reader,writer=await asyncio.wait_for(asyncio.open_connection("127.0.0.1",port),2)
            writer.write(f"GET /health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n".encode())
            await writer.drain()
            raw=await asyncio.wait_for(reader.read(4096),2)
            if b"\r\n\r\n" in raw and not raw.split(b"\r\n\r\n")[1]:
                raw+=await asyncio.wait_for(reader.read(4096),2)
            writer.close()
            if json.loads(raw.split(b"\r\n\r\n")[1]).get("service")!="dexter-local-background":return False
            if not background:await asyncio.to_thread(opener,dashboard_url(key))
            return True
        except (OSError,ValueError,IndexError,asyncio.TimeoutError):
            await asyncio.sleep(.1)
    return False

async def main(home=HOME,background=False,port=PORT,opener=webbrowser.open,tray=None):
    ctrl=Controller(home,port,opener)
    try:await ctrl.open(background)
    except OSError as e:
        if getattr(e,"winerror",None)==10048 or e.errno in (98,48,10048):
            if await reopen(home,port,background,opener):return
            raise RuntimeError("Cổng 18769 đang được dùng. Đóng bản DEXTER cũ rồi mở lại.") from None
        raise
    loop=asyncio.get_running_loop()
    opening=set()
    def open_page():
        task=loop.create_task(asyncio.to_thread(opener,dashboard_url(ctrl.authority)))
        opening.add(task)
        task.add_done_callback(opening.discard)
    def show():loop.call_soon_threadsafe(open_page)      # tray clicks arrive on the tray thread
    def quit_app():loop.call_soon_threadsafe(ctrl.exit.set)
    if tray is None:
        from tray import Tray
        tray=Tray()
    tray.on_open=show
    tray.on_quit=quit_app
    tray.start()
    try:await ctrl.exit.wait()
    finally:
        try:tray.stop()
        finally:await ctrl.close()

async def self_test():
    import telethon, qrcode, psutil
    from tray import icon_file
    assert icon_file(), "Thiếu biểu tượng khay hệ thống."
    with tempfile.TemporaryDirectory() as folder:
        ctrl=Controller(folder,0)
        await ctrl.open(background=True)
        try:
            if not await reopen(Path(folder),ctrl.port,True):raise RuntimeError("Không mở được máy chủ cục bộ.")
            assert b'id="tgQr"' in ctrl.page and b'id="tgPhone"' in ctrl.page
            assert not ctrl.backend.snapshot()["accounts"]
        finally:await ctrl.close()

def entry():
    if os.name!="nt":os.umask(0o077)
    try:
        if sys.argv[1:]==["--self-test"]:asyncio.run(self_test())
        else:asyncio.run(main(background=sys.argv[1:]==["--background"]))
    except KeyboardInterrupt:pass
    except Exception as exc:
        HOME.mkdir(mode=0o700,parents=True,exist_ok=True)
        path=HOME/"khoi-dong.txt"
        reason=str(exc) if type(exc) is RuntimeError else type(exc).__name__
        path.write_text("DEXTER không khởi động được. "+reason+"\nĐóng bản cũ nếu đang chạy. Kiểm tra cổng 18769 và thư mục dữ liệu.",encoding="utf-8-sig")

        raise SystemExit(1)

if __name__=="__main__":entry()

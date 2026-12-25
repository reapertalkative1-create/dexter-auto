"""Single per-machine loopback listener. Reopening the app reuses the current controller."""
import os
import sys
import re
import asyncio
import webbrowser
import tempfile
import threading
from contextlib import suppress
from pathlib import Path
if not getattr(sys,"frozen",False):
    source=Path(__file__).resolve()
    sys.path[:0]=[str(source.parent),str(source.parents[2]/"monitor")]
from backend import protect
from server import Controller,PORT,dashboard_url,control_proof

HOME=(Path(os.environ["LOCALAPPDATA"]) if os.name=="nt" else Path.home()/".local"/"share")/"DexterLogin"
PORT_BUSY=(98,48,10048)


def panel_url(ctrl):
    """The local panel page with a single-use grant, for DEXTER's own window."""
    return ctrl.origin+"/desktop/panel#"+control_proof(ctrl.authority)


def control_url(ctrl):
    """The window's own control surface: backend switches, not the panel.

    The proof travels in the fragment so the page can trade it for the local
    token; the page itself never carries or stores a secret on disk.
    """
    return ctrl.origin+"/desktop/control#"+control_proof(ctrl.authority)


async def _call(port,verb,path,headers=None,timeout=4):
    """One loopback request to an already running controller; returns (status, body)."""
    reader,writer=await asyncio.wait_for(asyncio.open_connection("127.0.0.1",port),2)
    try:
        lines=[f"{verb} {path} HTTP/1.1",f"Host: 127.0.0.1:{port}","Connection: close"]
        for name,value in (headers or {}).items():lines.append(f"{name}: {value}")
        writer.write(("\r\n".join(lines)+"\r\n\r\n").encode("ascii"))
        await writer.drain()
        raw=await asyncio.wait_for(reader.read(),timeout)
    finally:
        writer.close()
        with suppress(OSError):await writer.wait_closed()
    head,_,body=raw.partition(b"\r\n\r\n")
    parts=head.split(b"\r\n",1)[0].split()
    if len(parts)<2:raise ValueError("bad response")
    return int(parts[1]),body


async def reopen(home,port,background=False,opener=webbrowser.open,activate=False):
    """Hand a second launch to the copy that already owns the port.

    With `activate`, a running desktop build is asked to bring its window back
    (POST /desktop/activate, proved with the controller key). An older build or
    a browser-mode copy refuses it, and the dashboard link opens in the browser
    as before. Returns False when nothing answers as DEXTER on that port.
    """
    import json
    for i in range(20):
        try:
            key=protect((home/"controller.key").read_bytes(),False).decode()
            if not re.fullmatch("[a-f0-9]{64}",key):return False
            code,body=await _call(port,"GET","/health")
            if code!=200 or json.loads(body).get("service")!="dexter-local-background":return False
            if background:return True
            if activate:
                try:
                    code,_=await _call(port,"POST","/desktop/activate",
                                       {"X-Dexter-Key":key,"Content-Length":"0"},6)
                except (OSError,ValueError,IndexError,asyncio.TimeoutError):
                    code=0
                if code==200:return True
            await asyncio.to_thread(opener,dashboard_url(key))
            return True
        except (OSError,ValueError,IndexError,asyncio.TimeoutError):
            await asyncio.sleep(.1)
    return False


async def main(home=HOME,background=False,port=PORT,opener=webbrowser.open,tray=None):
    """Backend plus tray with the browser dashboard (fallback when no window)."""
    ctrl=Controller(home,port,opener)
    try:await ctrl.open(background)
    except OSError as e:
        if getattr(e,"winerror",None)==10048 or e.errno in PORT_BUSY:
            if await reopen(home,port,background,opener,activate=True):return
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


async def serve_desktop(ctrl,window,home,port,background=False,opener=webbrowser.open,tray=None):
    """Own the backend for DEXTER's own window until the user quits.

    Returns False when another DEXTER already owns the port: it was woken up
    (or, for an older build, opened in the browser) and this call is done.
    """
    try:await ctrl.open(True)
    except OSError as e:
        if getattr(e,"winerror",None)==10048 or e.errno in PORT_BUSY:
            if await reopen(home,port,background,opener,activate=True):return False
            raise RuntimeError("Cổng 18769 đang được dùng. Đóng bản DEXTER cũ rồi mở lại.") from None
        raise
    loop=asyncio.get_running_loop()
    ctrl.on_activate=window.show              # a second launch asks for the window back
    def quit_app():loop.call_soon_threadsafe(ctrl.exit.set)
    # "Gỡ cài đặt" in the window ends DEXTER so the detached script can delete it.
    ctrl.on_uninstall=quit_app
    if tray is None:
        from tray import Tray
        tray=Tray()
    tray.on_open=window.show
    tray.on_quit=quit_app
    started=tray.start()
    # Without a tray icon nothing could bring a hidden window back, so the
    # close button has to end DEXTER instead of hiding it.
    window.hide_on_close=bool(started)
    try:
        try:window.load(control_url(ctrl))
        except Exception:pass
        if not background:window.show()
        await ctrl.exit.wait()
    finally:
        try:tray.stop()
        finally:
            ctrl.on_activate=None
            ctrl.on_uninstall=None
            await ctrl.close()
    return True


def desktop_available():
    try:
        from window import available
        return available()
    except Exception:
        return False


def run_desktop(home=HOME,background=False,port=PORT,opener=webbrowser.open,tray=None,window=None):
    """Run DEXTER with its own window: the GUI loop on this (main) thread and
    the backend on the thread pywebview starts beside it.

    Returns True when the app ran to completion, or when another running copy
    was woken up instead; False when no window could be created, so the caller
    can fall back to the browser dashboard.
    """
    if window is None:
        if not desktop_available():return False
        from window import DesktopWindow
        window=DesktopWindow(home)
    try:window.create()
    except Exception:return False
    state={}
    started=threading.Event()
    finished=threading.Event()
    failure=[]

    def driver():
        started.set()
        loop=asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        state["loop"]=loop
        try:
            ctrl=Controller(home,port,opener)
            state["ctrl"]=ctrl
            loop.run_until_complete(serve_desktop(ctrl,window,home,port,background,opener,tray))
        except BaseException as exc:
            failure.append(exc)
        finally:
            try:window.close()
            except Exception:pass
            with suppress(Exception):loop.close()
            finished.set()

    def quit_app():
        loop,ctrl=state.get("loop"),state.get("ctrl")
        if loop is None or ctrl is None or loop.is_closed():return
        with suppress(RuntimeError):loop.call_soon_threadsafe(ctrl.exit.set)

    try:window.run(driver)
    except Exception:
        # The GUI loop never came up (no WebView2 runtime, broken display...).
        # If the backend thread is already running, stop it before falling back.
        if not started.wait(2):return False
        quit_app()
        finished.wait(10)
        return False
    if failure:raise failure[0]
    quit_app()                                # window closed for good: end the backend too
    finished.wait(15)
    return True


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
        else:
            background=sys.argv[1:]==["--background"]
            if not run_desktop(background=background):asyncio.run(main(background=background))
    except KeyboardInterrupt:pass
    except Exception as exc:
        HOME.mkdir(mode=0o700,parents=True,exist_ok=True)
        path=HOME/"khoi-dong.txt"
        reason=str(exc) if type(exc) is RuntimeError else type(exc).__name__
        path.write_text("DEXTER không khởi động được. "+reason+"\nĐóng bản cũ nếu đang chạy. Kiểm tra cổng 18769 và thư mục dữ liệu.",encoding="utf-8-sig")

        raise SystemExit(1)

if __name__=="__main__":entry()

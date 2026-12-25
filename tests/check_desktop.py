"""Integration smoke test of the two pages DEXTER shows top-level.

Chrome stands in for WebView2/the system browser: each page is loaded
top-level on the fixed loopback address (routed to a throwaway test
controller), exactly like a document navigation from DEXTER's window.
desktop.mjs covers the window's control surface; panel.mjs the account
manager a browser tab opens.
"""
import asyncio, os, tempfile, subprocess, shutil
from pathlib import Path
from test_local import Controller, Fake, dashboard_url
import server as server_module
import backend as backend_module

PAGES = ("desktop.mjs", "panel.mjs")

async def main():
    with tempfile.TemporaryDirectory() as temp:
        subprocess.run([shutil.which("npm.cmd") or "npm","install","--prefix",temp,"--ignore-scripts",
                        "--no-audit","--no-fund","--no-save","playwright-core@1.51.1"],check=True,timeout=120)
        pages=[]
        c=Controller(Path(temp)/"home",0,opener=pages.append,public="127.0.0.1:18769")
        await c.open(True,Fake)
        # Nothing here may touch the real machine: the startup entry is kept in
        # memory, and the invite client answers like the Worker would.
        startup={"on": False}
        backend_module.autostart_apply=lambda enabled: startup.__setitem__("on", bool(enabled)) or enabled
        server_module.autostart_registered=lambda: startup["on"]
        c.monitor.link.request=lambda *args, **kw: {"id": "a"*64, "agent_token": "b"*64}
        try:
            for name in PAGES:
                # The window loads the controller key in its fragment; the
                # panel loads the dashboard's single-use grant.
                env=dict(os.environ,PW_PATH=temp,TEST_PORT=str(c.port),
                         TEST_KEY=dashboard_url(c.authority).split("#attach/")[1],
                         TEST_AUTH=c.authority)
                child=await asyncio.create_subprocess_exec("node",str(Path(__file__).with_name(name)),env=env)
                if await asyncio.wait_for(child.wait(),150):raise SystemExit(1)
            # "Mở trang quản lý" went to the system browser, not to the window.
            if len(pages)!=1 or not pages[0].startswith(server_module.WEB_ORIGIN+"/#attach/"):
                raise SystemExit("open-panel did not hand the dashboard to the browser")
        finally:await c.close()
asyncio.run(main())

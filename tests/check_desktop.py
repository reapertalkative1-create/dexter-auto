"""Integration smoke test of the panel as DEXTER.exe's own window shows it.

Chrome stands in for WebView2: the page is loaded top-level on the fixed
loopback address (routed to a throwaway test controller), exactly like a
document navigation from DEXTER's window.
"""
import asyncio, os, tempfile, subprocess, shutil
from pathlib import Path
from test_local import Controller, Fake, dashboard_url

async def main():
    with tempfile.TemporaryDirectory() as temp:
        subprocess.run([shutil.which("npm.cmd") or "npm","install","--prefix",temp,"--ignore-scripts",
                        "--no-audit","--no-fund","--no-save","playwright-core@1.51.1"],check=True,timeout=120)
        c=Controller(Path(temp)/"home",0,public="127.0.0.1:18769")
        await c.open(True,Fake)
        try:
            env=dict(os.environ,PW_PATH=temp,TEST_KEY=dashboard_url(c.authority).split("#attach/")[1],TEST_PORT=str(c.port))
            child=await asyncio.create_subprocess_exec("node",str(Path(__file__).with_name("desktop.mjs")),env=env)
            if await asyncio.wait_for(child.wait(),100):raise SystemExit(1)
        finally:await c.close()
asyncio.run(main())

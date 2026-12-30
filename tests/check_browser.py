"""Integration smoke test with the Windows runner's Chrome and a temporary test profile."""
import asyncio, os, tempfile, subprocess, shutil
from pathlib import Path
from test_local import Controller, Fake, dashboard_url

async def main():
    with tempfile.TemporaryDirectory() as temp:
        subprocess.run([shutil.which("npm.cmd") or "npm","install","--prefix",temp,"--ignore-scripts",
                        "--no-audit","--no-fund","--no-save","playwright-core@1.51.1"],check=True,timeout=120)
        c=Controller(Path(temp)/"home",0,public="127.0.0.1:18769")
        await c.open(True,Fake)
        # The backend writes its own startup line; seed one row per area and
        # the warn/error levels so the terminal page can be checked end to end.
        c.backend.log_event("forward","Bắt đầu cụm #1 · tài khoản #1 · 3 nhóm chờ.")
        c.backend.log_event("account","Đăng nhập slot #7 thất bại: mã xác minh sai.","warn")
        c.backend.log_event("proxy","Đã kiểm tra 2 proxy: 1 sống, 1 chết.","warn")
        c.backend.log_event("forward","Tài khoản #2 (cụm #1) dừng: Phiên đăng nhập hết hạn.","error")
        try:
            env=dict(os.environ,PW_PATH=temp,TEST_KEY=dashboard_url(c.authority).split("#attach/")[1],TEST_PORT=str(c.port))
            child=await asyncio.create_subprocess_exec("node",str(Path(__file__).with_name("browser.mjs")),env=env)
            if await asyncio.wait_for(child.wait(),100):raise SystemExit(1)
        finally:await c.close()
asyncio.run(main())

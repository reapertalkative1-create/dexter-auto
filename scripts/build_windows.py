"""Build the single desktop binary with the local manager embedded."""
import os
from pathlib import Path
import platform
import subprocess
import sys


def main():
    if os.name != "nt" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise SystemExit("Build on Windows x64.")
    root = Path(__file__).resolve().parents[1]
    control = root / "login" / "control"
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=root, check=True)
    subprocess.run([sys.executable, "tests/check_web.py"], cwd=root, check=True)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        subprocess.run([sys.executable, "tests/check_browser.py"], cwd=root, check=True)
    subprocess.run([sys.executable,"-m","PyInstaller","--noconfirm","--clean",
                    "--onefile","--windowed","--noupx","--name","DEXTER",
                    "--icon",str(control/"dexter.ico"),
                    "--paths",str(control),"--paths",str(root/"monitor"),
                    "--add-data",str(control/"DEXTER-SESSION.html")+":.",
                    "--add-data",str(control/"DEXTER-CONTROL.html")+":.",
                    "--add-data",str(control/"dexter.ico")+":.",
                    "--collect-all","telethon","--collect-all","qrcode","--collect-all","python_socks",
                    # cryptg is optional to Telethon: ship the .pyd anyway, or the
                    # frozen EXE silently falls back to pure-Python AES.
                    "--collect-all","cryptg",
                    "--distpath",str(root/"dist"),"--workpath",str(root/"build"/"DEXTER"),
                    "--specpath",str(root/"build"),str(control/"launcher.py")],
                   cwd=root,check=True)


if __name__=="__main__":
    main()

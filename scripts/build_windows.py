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
    subprocess.run(["node", "scripts/local-manager.mjs"],cwd=root,check=True)
    subprocess.run([sys.executable,"-m","PyInstaller","--noconfirm","--clean",
                    "--onefile","--windowed","--noupx","--name","DEXTER",
                    "--paths",str(root/"login"),"--paths",str(root/"monitor"),
                    "--add-data",str(root/"login"/"DEXTER-SESSION.html")+":.",
                    "--collect-all","telethon","--collect-all","qrcode",
                    "--distpath",str(root/"dist"),"--workpath",str(root/"build"/"DEXTER"),
                    "--specpath",str(root/"build"),str(root/"monitor"/"connect_entry.py")],
                   cwd=root,check=True)


if __name__=="__main__":
    main()

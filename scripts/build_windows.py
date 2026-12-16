"""Build Windows x64 distribution. No secrets or local data are bundled."""
import os
from pathlib import Path
import platform
import subprocess
import sys


def main():
    if os.name != "nt" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise SystemExit("Build on Windows x64.")
    root = Path(__file__).resolve().parents[1]
    for name, source in (("DEXTER-CONNECT", "connect_entry.py"), ("DEXTER-SETUP", "setup_gui.py")):
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                        "--onefile", "--windowed", "--noupx", "--name", name,
                        "--distpath", str(root / "dist"), "--workpath", str(root / "build" / name),
                        "--specpath", str(root / "build"), str(root / "monitor" / source)],
                       cwd=root, check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

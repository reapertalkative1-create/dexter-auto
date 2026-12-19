"""Launch the official Telegram Web login in separate local browser profiles."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

WINDOWS = sys.platform == "win32"
HOME = Path(os.environ["LOCALAPPDATA"] if WINDOWS else Path.home()/".local"/"share") / "DexterLogin"
APP = HOME / "launcher.py"
URL = "https://web.telegram.org/k/"


def profiles(uri):
    match = re.fullmatch(r"dexter-login://open/([0-9a-f]{64})/([0-9a-f]{32}(?:,[0-9a-f]{32}){0,5})/?", uri)
    if not match:
        raise ValueError("Liên kết mở phiên không hợp lệ.")
    device, items = match.groups()
    return [hashlib.sha256((device + item).encode()).hexdigest()
            for item in dict.fromkeys(items.split(","))]


def browser():
    if WINDOWS:
        for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            if key not in os.environ:
                continue
            for rel in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
                exe = Path(os.environ[key]) / rel
                if exe.is_file():
                    return str(exe)
    else:
        for app in ("google-chrome", "microsoft-edge", "chromium", "chromium-browser"):
            if shutil.which(app):
                return shutil.which(app)
    raise RuntimeError("Cần cài Microsoft Edge hoặc Google Chrome trên máy này.")


def install():
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    frozen = getattr(sys, "frozen", False)
    if frozen:
        target = HOME / "DexterLogin.exe"
        if Path(sys.executable).resolve() != target.resolve():
            shutil.copyfile(sys.executable, target)
    else:
        shutil.copyfile(__file__, APP)
        shutil.copyfile(Path(__file__).with_name("telegram_ui.py"), HOME / "telegram_ui.py")
        shutil.copyfile(Path(__file__).parent.parent / "monitor/vault.py", HOME / "vault.py")
    if WINDOWS:
        import winreg
        key = r"Software\Classes\dexter-login"
        exe = Path(sys.executable).with_name("pythonw.exe")
        if not exe.exists():
            exe = Path(sys.executable)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as reg:
            winreg.SetValueEx(reg, "", 0, winreg.REG_SZ, "URL:DEXTER Login")
            winreg.SetValueEx(reg, "URL Protocol", 0, winreg.REG_SZ, "")
            with winreg.CreateKey(reg, r"shell\open\command") as command:
                winreg.SetValueEx(command, "", 0, winreg.REG_SZ, f'"{target}" "%1"' if frozen else f'"{exe}" -I "{APP}" "%1"')
    else:
        desktop = HOME.parent / "applications" / "dexter-login.desktop"
        desktop.parent.mkdir(parents=True, exist_ok=True)
        desktop.write_text("[Desktop Entry]\nName=DEXTER Login\nType=Application\nNoDisplay=true\n"
                           f'Exec="{sys.executable}" -I "{APP}" %u\nMimeType=x-scheme-handler/dexter-login;\n')
        subprocess.run(["xdg-mime", "default", desktop.name, "x-scheme-handler/dexter-login"], check=True)
    print("DEXTER Login OK. Return to DEXTER.")


def launch(uri, ask):
    keys = profiles(uri)
    exe = browser()
    if not ask("DEXTER", f"Mở {len(keys)} cửa sổ Telegram Web trên máy này?\nChỉ tiếp tục nếu bạn vừa chọn hồ sơ trong DEXTER."):
        return
    for key in keys:
        folder = HOME / key
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        subprocess.Popen([exe, "--user-data-dir="+str(folder), "--no-first-run",
                          "--no-default-browser-check", "--new-window", URL])


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--install":
        install()
    elif len(sys.argv) == 2:
        from tkinter import messagebox
        try:
            if sys.argv[1].startswith("dexter-login://open/"):
                launch(sys.argv[1], messagebox.askokcancel)
            else:
                if not WINDOWS:
                    os.umask(0o077)
                if not getattr(sys,"frozen",False):
                    sys.path.insert(0,str(Path(__file__).resolve().parent))
                import telegram_ui
                telegram_ui.execute(sys.argv[1], HOME)
        except (ValueError, RuntimeError, OSError) as exc:
            messagebox.showerror("DEXTER", str(exc))

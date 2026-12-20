"""Launch the local DEXTER backend."""
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys

WINDOWS = sys.platform == "win32"
HOME = Path(os.environ["LOCALAPPDATA"] if WINDOWS else Path.home()/".local"/"share") / "DexterLogin"
APP = HOME / "launcher.py"
def install():
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    frozen = getattr(sys, "frozen", False)
    if frozen:
        target = HOME / "DEXTER.exe"
        if Path(sys.executable).resolve() != target.resolve():
            shutil.copyfile(sys.executable, target)
    else:
        shutil.copyfile(__file__, APP)
        shutil.copyfile(Path(__file__).with_name("telegram_ui.py"), HOME / "telegram_ui.py")
        for name in ("vault.py","agent.py","invite_client.py","invite_gui.py"):
            shutil.copyfile(Path(__file__).resolve().parent.parent / "monitor" / name, HOME / name)
        for name in ("backend.py","server.py","DEXTER-SESSION.html"):
            shutil.copyfile(Path(__file__).with_name(name),HOME/name)
    if WINDOWS:
        import winreg
        key = r"Software\Classes\dexter-login"
        exe = Path(sys.executable).with_name("pythonw.exe")
        if not exe.exists():
            exe = Path(sys.executable)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as reg:
            winreg.SetValueEx(reg, "", 0, winreg.REG_SZ, "URL:DEXTER")
            winreg.SetValueEx(reg, "URL Protocol", 0, winreg.REG_SZ, "")
            with winreg.CreateKey(reg, r"shell\open\command") as command:
                winreg.SetValueEx(command, "", 0, winreg.REG_SZ, f'"{target}" "%1"' if frozen else f'"{exe}" -I "{APP}" "%1"')
    else:
        desktop = HOME.parent / "applications" / "dexter-login.desktop"
        desktop.parent.mkdir(parents=True, exist_ok=True)
        desktop.write_text("[Desktop Entry]\nName=DEXTER\nType=Application\nNoDisplay=true\n"
                           f'Exec="{sys.executable}" -I "{APP}" %u\nMimeType=x-scheme-handler/dexter-login;\n')
        subprocess.run(["xdg-mime", "default", desktop.name, "x-scheme-handler/dexter-login"], check=True)
    print("DEXTER OK. Return to DEXTER.")



def main():
    from tkinter import messagebox
    import asyncio
    if not WINDOWS:
        os.umask(0o077)
    if sys.argv[1:]==["--install"]:
        install()
    elif len(sys.argv)==1 or (len(sys.argv)==2 and re.fullmatch(r"dexter-login://manager(?:/(?:(?:qr|phone)/)?[0-9a-f]{32})?/?",sys.argv[1])):
        if not getattr(sys,"frozen",False):
            app_dir=Path(__file__).resolve().parent
            if not (app_dir/"invite_gui.py").is_file():
                sys.path.insert(0,str(app_dir.parent/"monitor"))
            sys.path.insert(0,str(app_dir))
        import server
        try:
            login=bool(sys.argv[1:])
            login_id=sys.argv[1].rstrip("/").split("/")[-1] if login else ""
            if login_id=="manager":
                login_id=""
            if login:
                import tkinter as tk
                dialog=tk.Tk()
                dialog.withdraw()
                dialog.attributes("-topmost",True)
                accepted=messagebox.askokcancel("DEXTER · Đăng nhập Telegram","Bạn vừa yêu cầu đăng nhập Telegram trên máy này?",parent=dialog)
                dialog.destroy()
                if not accepted:
                    sys.exit(0)
            asyncio.run(server.serve(HOME,start_login=login,login_id=login_id,method="phone" if login and "/phone/" in sys.argv[1] else "qr"))
        except Exception:
            messagebox.showerror("DEXTER","Không khởi động được backend. Kiểm tra bộ cài và thư mục dữ liệu.")


if __name__ == "__main__":
    main()

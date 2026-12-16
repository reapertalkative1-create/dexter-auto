"""Optional one-time Windows provisioning in a native dialog; no console."""
import os
import re
import sys
import tkinter as tk
from tkinter import simpledialog, messagebox
import vault


def main():
    if "--self-test" in sys.argv[1:]:
        return 0 if tk.Tcl().eval("info patchlevel") else 1
    root = tk.Tk()
    root.withdraw()
    try:
        token = os.environ.get("DEXTER_ENROLL_TOKEN", "").strip()
        if not token:
            token = simpledialog.askstring(
                "DEXTER / Thiết lập một lần",
                "Nhập BACKEND_ENROLL_TOKEN từ Cloudflare (64 ký tự hex).\n"
                "Chỉ thiết lập lần đầu. Không phải mã ghép nối.",
                show="•", parent=root)
        if token is None:
            return 0
        token = token.strip().lower()
        if not re.fullmatch(r"[a-f0-9]{64}", token):
            messagebox.showerror("DEXTER", "Mã cấp quyền không hợp lệ.", parent=root)
            return 1
        try:
            vault.save(token, "enrollment")
        except (OSError, ValueError):
            messagebox.showerror("DEXTER", "Không lưu được thông tin thiết bị.", parent=root)
            return 1
        messagebox.showinfo("DEXTER", "Đã lưu cấp quyền. Mở DEXTER-CONNECT.exe.", parent=root)
        return 0
    finally:
        root.destroy()


if __name__ == "__main__":
    raise SystemExit(main())

"""Provision the Windows device outside the two-action application."""
import getpass
import os
import re
import vault


def main():
    print("DEXTER / THIET LAP MOT LAN")
    print("Dung BACKEND_ENROLL_TOKEN da tao trong Cloudflare. Khong phai ma ghep noi 32 ky tu.")
    token = os.environ.get("DEXTER_ENROLL_TOKEN", "").strip() or getpass.getpass("Nhap ma 64 ky tu hex (an khi nhap): ").strip().lower()
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        print("Ma khong hop le. Can dung 64 ky tu hex.")
        return 1
    try:
        vault.save(token, "enrollment")
    except (OSError, ValueError):
        print("Khong luu duoc ma bang Windows DPAPI.")
        return 1
    print("Da luu ma cap quyen tren may. Mo START-CONNECT.bat de tu dong tao ma.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Interactive, single-slot Telegram client. No session import or remote control."""
import asyncio
from contextlib import suppress
import os
import re
import sqlite3
import time
from tkinter import messagebox, simpledialog
import tkinter as tk

def config(folder, title):
    path = folder / "app.cfg"
    if path.exists():
        data = path.read_bytes()
        if os.name == "nt":
            from vault import crypt
            data = crypt(data, False)
        number, key = data.decode("ascii").split()
        return int(number), key
    number = simpledialog.askinteger(title, "API ID của ứng dụng Telegram tại my.telegram.org/apps", minvalue=1, maxvalue=2147483647)
    if not number:
        return
    key = simpledialog.askstring(title, "API Hash của ứng dụng (32 ký tự)", show="*")
    if not key:
        return
    if not re.fullmatch("[0-9a-fA-F]{32}", key.strip()):
        raise ValueError("API Hash không hợp lệ.")
    key = key.strip()
    if messagebox.askyesno(title, "Lưu API ID và API Hash trên máy này để dùng lần sau?"):
        data = f"{number} {key}".encode("ascii")
        if os.name == "nt":
            from vault import crypt
            data = crypt(data, True)
        with path.open("xb") as stream:
            stream.write(data)
    return number, key


async def authorize(client, title):
    from telethon import errors
    import qrcode
    qr = await asyncio.wait_for(client.qr_login(), 20)
    view = tk.Toplevel()
    view.title(title)
    tk.Label(view, text="Telegram → Thiết bị → Liên kết thiết bị", padx=18, pady=14).pack()
    code = qrcode.QRCode(box_size=6, border=4)
    code.add_data(qr.url)
    pixels = code.get_matrix()
    size = len(pixels)*6
    image = tk.PhotoImage(width=size, height=size)
    image.put("white", to=(0, 0, size, size))
    for y, row in enumerate(pixels):
        for x, dark in enumerate(row):
            if dark:
                image.put("black", to=(x*6, y*6, x*6+6, y*6+6))
    tk.Label(view, image=image).pack()
    tk.Label(view, text="Chỉ quét mã của bạn. Đóng cửa sổ để hủy.", pady=12).pack()
    waiting = asyncio.create_task(qr.wait())
    try:
        while not waiting.done():
            view.update()
            if not view.winfo_exists():
                waiting.cancel()
                with suppress(asyncio.CancelledError):
                    await waiting
                return "Đã hủy đăng nhập."
            await asyncio.sleep(.08)
        await waiting
    except asyncio.TimeoutError:
        return "Mã QR đã hết hạn. Nhấn Đăng nhập Telegram để tạo mã mới."
    except errors.SessionPasswordNeededError:
        view.withdraw()
        password = simpledialog.askstring(title, "Mật khẩu xác minh hai bước Telegram", show="*")
        if not password:
            return "Đã hủy xác minh hai bước."
        await asyncio.wait_for(client.sign_in(password=password), 25)
    finally:
        if view.winfo_exists():
            view.destroy()



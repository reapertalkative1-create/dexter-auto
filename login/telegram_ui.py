"""Interactive, single-slot Telegram client. No session import or remote control."""
import asyncio
from contextlib import suppress
import os
import re
import sqlite3
import time
from tkinter import messagebox, simpledialog
import tkinter as tk

ACTIONS = {"login": "Đăng nhập Telegram", "check": "Check Live", "logout": "Đăng xuất"}
UNKNOWN = "Chưa xác định · Kiểm tra mạng và thử lại."
REAUTH = "Cần đăng nhập lại · Telegram không xác nhận phiên này."


def parse(uri):
    match = re.fullmatch(r"dexter-login://(login|check|logout)/([1-9]|[1-4][0-9]|50)/?", uri)
    if not match:
        raise ValueError("Yêu cầu không hợp lệ.")
    return match.groups()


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


async def operate(client, action, title):
    from telethon import errors, functions, types
    try:
        await asyncio.wait_for(client.connect(), 20)
        if action == "logout":
            return "Đã đăng xuất." if await asyncio.wait_for(client.log_out(), 20) else "Chưa xác nhận đăng xuất."
        if action == "login" and not await asyncio.wait_for(client.is_user_authorized(), 20):
            notice = await authorize(client, title)
            if notice:
                return notice
        # A new authenticated RPC, never a cached device or connection flag.
        result = await asyncio.wait_for(client(functions.users.GetUsersRequest([types.InputUserSelf()])), 20)
        if not result or not isinstance(result[0], types.User):
            return "Chưa xác định · Không nhận được thông tin tài khoản."
        if result[0].deleted:
            return "Tài khoản đã bị xóa."
        if not result[0].is_self:
            return "Chưa xác định · Không xác nhận được chủ phiên."
        return "LIVE · Telegram xác nhận phiên lúc " + time.strftime("%H:%M:%S")
    except errors.FloodWaitError as exc:
        return f"Telegram giới hạn yêu cầu. Thử lại sau {exc.seconds} giây."
    except errors.PasswordHashInvalidError:
        return "Sai mật khẩu xác minh hai bước."
    except errors.ApiIdInvalidError:
        return "API ID hoặc API Hash không hợp lệ. Kiểm tra cấu hình ứng dụng."
    except (errors.UnauthorizedError, errors.AuthKeyUnregisteredError, errors.SessionRevokedError, errors.SessionExpiredError):
        return REAUTH
    except (errors.RPCError, OSError, asyncio.TimeoutError):
        return UNKNOWN
    finally:
        await client.disconnect()


async def run(path, credentials, action, title):
    from telethon import TelegramClient
    client = TelegramClient(str(path), *credentials, connection_retries=1, request_retries=0,
                            flood_sleep_threshold=0, receive_updates=action=="login",
                            device_model="DEXTER Desktop")
    return await operate(client, action, title)


def execute(uri, home):
    action, number = parse(uri)
    title = f"DEXTER · Phiên {int(number):02d}"
    folder = home / "telegram"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / ("slot-" + number + ".session")
    if action != "login" and not path.is_file():
        messagebox.showinfo(title, "Chưa đăng nhập phiên này. Hãy chọn Đăng nhập Telegram.")
        return
    if not messagebox.askokcancel(title, ACTIONS[action]+" cho phiên "+number+" trên máy này?"):
        return
    try:
        credentials = config(folder, title)
        if not credentials:
            return
        status = asyncio.run(run(path, credentials, action, title))
        messagebox.showinfo(title, status)
    except sqlite3.Error:
        messagebox.showerror(title, "Không đọc được phiên. Đóng cửa sổ đang dùng phiên này rồi thử lại.")
    except (OSError, ValueError, ImportError, RuntimeError):
        messagebox.showerror(title, "Không mở được phiên. Kiểm tra bộ cài, cấu hình ứng dụng và kết nối.")

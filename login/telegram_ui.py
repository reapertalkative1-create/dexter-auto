"""Interactive, single-slot Telegram client. No session import or remote control."""
import asyncio
from contextlib import suppress
import os
import re
import sqlite3
import time
from tkinter import messagebox, simpledialog
import tkinter as tk

def front(view):
    view.deiconify()
    view.lift()
    view.attributes("-topmost",True)
    view.after(120,lambda: view.focus_force() if view.winfo_exists() else None)


async def prompt(title, fields, remember=False):
    # Let the main Tk pump and asyncio continue handling requests during input.
    window=tk.Toplevel()
    window.title(title)
    window.resizable(False,False)
    body=tk.Frame(window,padx=22,pady=18)
    body.pack()
    entries=[]
    for label,mask in fields:
        tk.Label(body,text=label,anchor="w").pack(fill="x",pady=(6,3))
        entry=tk.Entry(body,width=42,show="*" if mask else "")
        entry.pack(ipady=5)
        entries.append(entry)
    save=tk.BooleanVar(master=window,value=False)
    if remember:
        tk.Checkbutton(body,text="Lưu cấu hình trên máy này",variable=save).pack(anchor="w",pady=6)
    error=tk.Label(body,text="",fg="#b43124")
    error.pack()
    result=None
    def done(event=None):
        nonlocal result
        values=[entry.get() for entry in entries]
        if remember:
            values=[value.strip() for value in values]
            if not re.fullmatch("[0-9]{1,10}",values[0]) or not 0<int(values[0])<=2147483647:
                error.configure(text="Kiểm tra API ID (chỉ gồm chữ số).")
                return
            if not re.fullmatch("[a-fA-F0-9]{32}",values[1]):
                error.configure(text="API Hash phải có 32 ký tự hex.")
                return
        if not all(values):
            error.configure(text="Hãy nhập đủ thông tin.")
            return
        result=(values,save.get())
        window.destroy()
    tk.Button(body,text="Tiếp tục",command=done).pack(fill="x",ipady=4)
    tk.Button(body,text="Hủy",command=window.destroy).pack(fill="x",pady=(6,0))
    window.bind("<Return>",done)
    window.bind("<Escape>",lambda event: window.destroy())
    front(window)
    window.after(180,entries[0].focus_set)
    while window.winfo_exists():
        await asyncio.sleep(.08)
    return result


async def config(folder, title, reset=False):
    path = folder / "app.cfg"
    if path.exists() and not reset:
        try:
            data=path.read_bytes()
            if os.name=="nt":
                from vault import crypt
                data=crypt(data,False)
            number,key=data.decode("ascii").split()
            if re.fullmatch("[0-9a-fA-F]{32}",key) and 0<int(number)<=2147483647:
                return int(number),key
        except (OSError,ValueError):
            pass
    response=await prompt(title,[("API ID · my.telegram.org/apps",False),("API Hash",True)],True)
    if not response:
        return
    (number,key),save=response
    if save:
        data=f"{number} {key}".encode("ascii")
        if os.name=="nt":
            from vault import crypt
            data=crypt(data,True)
        tmp=path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    return int(number),key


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
    front(view)
    waiting = asyncio.create_task(qr.wait())
    try:
        while not waiting.done():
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
        answer = await prompt(title,[("Mật khẩu xác minh hai bước Telegram",True)])
        if not answer:
            return "Đã hủy xác minh hai bước."
        await asyncio.wait_for(client.sign_in(password=answer[0][0]), 25)
    finally:
        if view.winfo_exists():
            view.destroy()




async def authorize_phone(client, title):
    """Interactive sign-in on the local desktop. No credentials in HTTP or job data."""
    from telethon import errors
    answer = await prompt(title, [("Số điện thoại gồm mã quốc gia (ví dụ +84…)", False)])
    if not answer:
        return "Đã hủy đăng nhập."
    phone = re.sub(r"[ ()-]", "", answer[0][0].strip())
    if not re.fullmatch(r"\+[1-9][0-9]{6,14}", phone):
        return "Kiểm tra số điện thoại và mã quốc gia rồi thử lại."
    try:
        sent = await asyncio.wait_for(client.send_code_request(phone), 25)
        answer = await prompt(title, [("Mã xác nhận Telegram của bạn", True)])
        if not answer:
            return "Đã hủy đăng nhập."
        code = answer[0][0].strip()
        if not re.fullmatch(r"[0-9]+", code):
            return "Mã xác nhận phải gồm chữ số."
        await asyncio.wait_for(client.sign_in(phone=phone, code=code,
                               phone_code_hash=sent.phone_code_hash), 25)
    except errors.SessionPasswordNeededError:
        answer = await prompt(title, [("Mật khẩu xác minh hai bước Telegram", True)])
        if not answer:
            return "Đã hủy xác minh hai bước."
        await asyncio.wait_for(client.sign_in(password=answer[0][0]), 25)
    except errors.PhoneNumberInvalidError:
        return "Telegram từ chối số điện thoại. Kiểm tra mã quốc gia."
    except errors.PhoneCodeInvalidError:
        return "Mã xác nhận chưa đúng. Vui lòng thử lại."
    except errors.PhoneCodeExpiredError:
        return "Mã xác nhận đã hết hạn. Vui lòng đăng nhập lại."


async def confirm_desktop(method):
    """Confirm on this computer without blocking the loopback server."""
    view = tk.Toplevel()
    view.title("DEXTER Login · Xác nhận")
    view.resizable(False,False)
    mode = "quét mã QR" if method == "qr" else "nhập số điện thoại"
    tk.Label(view,text="Bạn vừa chọn "+mode+" trên DEXTER?",font=("Segoe UI",11,"bold"),
             padx=18,pady=14).pack()
    tk.Label(view,text="Chỉ tiếp tục nếu chính bạn yêu cầu đăng nhập trên máy này.").pack(padx=16)
    accepted = False

    def accept():
        nonlocal accepted
        accepted = True
        view.destroy()

    tk.Button(view,text="Tiếp tục",command=accept,bg="#e49c75",fg="#191916").pack(fill="x",padx=16,pady=(16,4))
    tk.Button(view,text="Hủy",command=view.destroy).pack(fill="x",padx=16,pady=(0,16))
    view.bind("<Escape>",lambda event:view.destroy())
    front(view)
    try:
        deadline = asyncio.get_running_loop().time()+60
        while view.winfo_exists() and asyncio.get_running_loop().time()<deadline:
            await asyncio.sleep(.08)
        return accepted
    finally:
        if view.winfo_exists():
            view.destroy()

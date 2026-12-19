"""Loopback only, with a fresh per-process request key, no cookies or web storage."""
import asyncio
import json
import os
import re
import secrets
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from backend import Backend, LoginJobs

PORT=18769
WEB_ORIGIN="https://dexter-auto.finnhr.workers.dev"


def desktop_request(verb, path, headers, backend, logins):
    """Only request a native confirmation or read an opaque request's phase."""
    if headers.get("origin") != WEB_ORIGIN:
        return 403, {}, ""
    start = re.fullmatch(r"/desktop/start/(qr|phone)/([a-f0-9]{32})", path)
    status = re.fullmatch(r"/desktop/status/([a-f0-9]{32})", path)
    if not (start or status):
        return 403, {}, ""
    required = "POST" if start else "GET"
    cors = (f"Access-Control-Allow-Origin: {WEB_ORIGIN}\r\n"
            f"Access-Control-Allow-Methods: {required}\r\n"
            "Access-Control-Allow-Headers: X-Dexter-Desktop\r\n"
            "Vary: Origin\r\n")
    if verb == "OPTIONS" and headers.get("access-control-request-method") == required:
        if headers.get("access-control-request-private-network") == "true":
            cors += "Access-Control-Allow-Private-Network: true\r\n"
        return 204, {}, cors
    if verb != required or headers.get("x-dexter-desktop") != "1":
        return 403, {}, ""
    if start:
        if (backend.busy or logins.tasks or start[2] in logins.finished
                or not logins.start(start[2], start[1], confirm=True)):
            return 409, {"phase":"busy"}, cors
        return 202, {"phase":"confirm"}, cors
    return 200, {"phase":logins.phase(status[1])}, cors


async def serve(home, start_login=False, login_id="", method="qr"):
    from tkinter import messagebox
    key=secrets.token_hex(32)
    host=f"127.0.0.1:{PORT}"
    origin="http://"+host
    html=Path(__file__).with_name("DEXTER-SESSION.html").read_text(encoding="utf8")
    nonce=secrets.token_hex(16)
    html=html.replace("<script>",f'<script nonce="{nonce}">').replace("<style>",f'<style nonce="{nonce}">').replace("__DEXTER_KEY__",key)
    backend=None
    job=None
    def submit(action="add", slot=0):
        nonlocal job
        if backend.busy or slot in logins.slots or (action=="add" and logins.tasks):
            for child in root.winfo_children():
                if isinstance(child,tk.Toplevel) and child.winfo_viewable():
                    child.lift()
                    child.focus_force()
            return False
        backend.busy=True
        backend.note="Đang xử lý… Kiểm tra cửa sổ DEXTER nếu cần xác nhận."
        job=asyncio.create_task(backend.command(action,slot))
        return True

    async def request(reader,writer):
        nonlocal job
        cors = ""
        code, data, mime = 403, b"{}", "application/json"
        try:
            raw=await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"),3)
            lines=raw.decode("ascii").split("\r\n")
            method,path,_=lines[0].split()
            headers={k.lower():v.strip() for k,v in (l.split(":",1) for l in lines[1:] if ":" in l)}
            if headers.get("host")==host and path.startswith("/desktop/"):
                code, payload, cors = desktop_request(method,path,headers,backend,logins)
                data = b"" if code==204 else json.dumps(payload).encode()
            elif headers.get("host")==host and headers.get("sec-fetch-site","none") in ("none","same-origin"):
                if method=="GET" and path=="/":
                    code,data,mime=200,html.encode(),"text/html"
                elif secrets.compare_digest(headers.get("x-dexter",""),key):
                    if method=="GET" and path=="/accounts":
                        code,data=200,json.dumps({**backend.snapshot(),"logins":logins.snapshot()}).encode()
                    elif method=="POST" and headers.get("origin")==origin:
                        match=re.fullmatch(r"/(login|check|stop|logout)/([1-9]|[1-4][0-9]|50)",path)
                        card=re.fullmatch(r"/add/([a-f0-9]{32})(?:/(qr|phone))?",path)
                        if card:
                            code=202 if not backend.busy and logins.start(card[1],card[2] or "qr") else 409
                        elif path=="/add" or match:
                            args=(match[1],int(match[2])) if match else ("add",0)
                            code=202 if submit(*args) else 409
        except Exception:
            code=400
        try:
            writer.write((f"HTTP/1.1 {code} Response\r\n{cors}Connection: close\r\nContent-Type: {mime}; charset=utf-8\r\n"
                f"Content-Length: {len(data)}\r\nCache-Control: no-store\r\nReferrer-Policy: same-origin\r\n"
                "X-Content-Type-Options: nosniff\r\nCross-Origin-Resource-Policy: same-origin\r\n"
                f"Content-Security-Policy: default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'\r\n\r\n").encode()+data)
            await writer.drain()
        finally:
            writer.close()
    marker=home/"telegram"/"active"
    signal=home/"telegram"/("login."+login_id+"."+method+".request" if login_id else "login.request")
    try:
        server=await asyncio.start_server(request,"127.0.0.1",PORT,limit=8192)
    except OSError:
        if marker.is_file() and marker.stat().st_size==32:
            if start_login:
                temp=signal.with_suffix("."+secrets.token_hex(8))
                temp.write_bytes(marker.read_bytes())
                temp.replace(signal)
                for _ in range(60):
                    await asyncio.sleep(.05)
                    if not signal.exists():
                        return
            elif time.time()-marker.stat().st_mtime<15:
                webbrowser.open(origin)
                return
        messagebox.showinfo("DEXTER","Cổng 18769 đang bận. Hãy đóng DEXTER cũ và chạy lại MO-SESSION.cmd.")
        return
    backend=Backend(home/"telegram")
    logins=LoginJobs(backend)
    root=tk.Tk()
    root.title("DEXTER Login · Telegram")
    root.configure(bg="#191916",padx=24,pady=24)
    tk.Label(root,text="DEXTER   /   TELEGRAM",fg="#e49c75",bg="#191916",font=("Consolas",15,"bold")).pack(anchor="w")
    tk.Label(root,text="Backend đang chạy · Có thể đóng tab trình duyệt",bg="#191916",fg="#f3efe8",pady=14).pack()
    def launch_native(mode):
        if backend.busy or logins.tasks:
            for window in root.winfo_children():
                if isinstance(window,tk.Toplevel) and window.winfo_viewable():
                    window.lift()
                    window.focus_force()
            return
        open_card(secrets.token_hex(16),mode)

    for caption,mode in (("Quét mã QR","qr"),("Nhập số điện thoại","phone")):
        tk.Button(root,text=caption,bg="#e49c75",fg="#191916",
                  command=lambda m=mode:launch_native(m)).pack(fill="x",pady=4)
    progress=tk.Label(root,text="",wraplength=380,bg="#191916",fg="#f3efe8")
    progress.pack(pady=6)
    tk.Button(root,text="Mở danh sách tài khoản",bg="#e49c75",fg="#191916",command=lambda:webbrowser.open(origin)).pack(fill="x")
    closing=False
    def close():
        nonlocal closing
        if backend.busy or logins.tasks:
            messagebox.showinfo("DEXTER","Hoàn tất hoặc hủy thao tác hiện tại trước khi đóng.")
        elif messagebox.askyesno("DEXTER","Dừng backend và ngắt kết nối? Các phiên đã lưu sẽ được giữ lại."):
            closing=True
    root.protocol("WM_DELETE_WINDOW",close)
    pulse=marker
    instance=secrets.token_hex(16).encode()
    pulse.write_bytes(instance)
    signal.unlink(missing_ok=True)
    webbrowser.open(origin)
    def open_card(tag,mode="qr"):
        if not tag:
            submit()
        elif backend.busy or not logins.start(tag,mode):
            backend.note="Đã có yêu cầu hoặc hết chỗ. Hãy kiểm tra danh sách."
    if start_login:
        open_card(login_id,method)
    try:
        last=0
        while not closing:
            now=asyncio.get_running_loop().time()
            if now-last>5:
                last=now
                pulse.touch()
                for item in backend.snapshot()["accounts"]:
                    if item["state"]=="unknown":
                        backend.registry.state(item["slot"],"unknown")
            for request_file in marker.parent.glob("login*.request"):
                m=re.fullmatch(r"login(?:\.([a-f0-9]{32})(?:\.(qr|phone))?)?\.request",request_file.name)
                if m and request_file.is_file():
                    if request_file.read_bytes()==instance:
                        open_card(m[1],m[2] or "qr")
                    request_file.unlink(missing_ok=True)
            current = next(iter(logins.views.values()),None)
            progress.configure(text=current.note if current else backend.note)
            root.update()
            await asyncio.sleep(.05)
    finally:
        pulse.unlink(missing_ok=True)
        server.close()
        await server.wait_closed()
        await asyncio.gather(*(backend.stop(n) for n in list(backend.clients)))
        backend.registry.db.close()
        root.destroy()

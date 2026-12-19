"""Loopback only, with a fresh per-process request key, no cookies or web storage."""
import asyncio
import json
import os
import re
import secrets
import sys
import tkinter as tk
import webbrowser
from pathlib import Path
from backend import Backend

PORT=18769

async def serve(home):
    from tkinter import messagebox
    key=secrets.token_hex(32)
    host=f"127.0.0.1:{PORT}"
    origin="http://"+host
    html=Path(__file__).with_name("DEXTER-SESSION.html").read_text(encoding="utf8")
    nonce=secrets.token_hex(16)
    html=html.replace("<script>",f'<script nonce="{nonce}">').replace("<style>",f'<style nonce="{nonce}">').replace("__DEXTER_KEY__",key)
    backend=None
    job=None
    async def request(reader,writer):
        nonlocal job
        code, data, mime = 403, b"{}", "application/json"
        try:
            raw=await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"),3)
            lines=raw.decode("ascii").split("\r\n")
            method,path,_=lines[0].split()
            headers={k.lower():v.strip() for k,v in (l.split(":",1) for l in lines[1:] if ":" in l)}
            if headers.get("host")==host and headers.get("sec-fetch-site","none") in ("none","same-origin"):
                if method=="GET" and path=="/":
                    code,data,mime=200,html.encode(),"text/html"
                elif secrets.compare_digest(headers.get("x-dexter",""),key):
                    if method=="GET" and path=="/accounts":
                        code,data=200,json.dumps(backend.snapshot()).encode()
                    elif method=="POST" and headers.get("origin")==origin:
                        match=re.fullmatch(r"/(login|check|stop|logout)/([1-9]|[1-4][0-9]|50)",path)
                        if path=="/add" or match:
                            if backend.busy:
                                code=409
                            else:
                                backend.busy=True
                                backend.note="Đang xử lý… Kiểm tra cửa sổ DEXTER nếu cần xác nhận."
                                job=asyncio.create_task(backend.command(*((match[1],int(match[2])) if match else ("add",0))))
                                code=202
        except Exception:
            code=400
        try:
            writer.write((f"HTTP/1.1 {code} Response\r\nConnection: close\r\nContent-Type: {mime}; charset=utf-8\r\n"
                f"Content-Length: {len(data)}\r\nCache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n"
                "X-Content-Type-Options: nosniff\r\nCross-Origin-Resource-Policy: same-origin\r\n"
                f"Content-Security-Policy: default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'\r\n\r\n").encode()+data)
            await writer.drain()
        finally:
            writer.close()
    try:
        server=await asyncio.start_server(request,"127.0.0.1",PORT,limit=8192)
    except OSError:
        messagebox.showinfo("DEXTER","Backend đang chạy hoặc cổng 18769 đang bận. Dùng nút Mở danh sách trong cửa sổ DEXTER đã chạy.")
        return
    backend=Backend(home/"telegram")
    root=tk.Tk()
    root.title("DEXTER · Backend Telegram")
    root.configure(bg="#191916",padx=24,pady=24)
    tk.Label(root,text="DEXTER   /   TELEGRAM",fg="#e49c75",bg="#191916",font=("Consolas",15,"bold")).pack(anchor="w")
    tk.Label(root,text="Backend đang chạy · Có thể đóng tab trình duyệt",bg="#191916",fg="#f3efe8",pady=14).pack()
    tk.Button(root,text="Mở danh sách tài khoản",bg="#e49c75",fg="#191916",command=lambda:webbrowser.open(origin)).pack(fill="x")
    closing=False
    def close():
        nonlocal closing
        if backend.busy:
            messagebox.showinfo("DEXTER","Hoàn tất hoặc hủy thao tác hiện tại trước khi đóng.")
        elif messagebox.askyesno("DEXTER","Dừng backend và ngắt kết nối? Các phiên đã lưu sẽ được giữ lại."):
            closing=True
    root.protocol("WM_DELETE_WINDOW",close)
    webbrowser.open(origin)
    try:
        pulse=home/"telegram"/"active"
        last=0
        while not closing:
            now=asyncio.get_running_loop().time()
            if now-last>5:
                last=now
                pulse.touch()
                for item in backend.snapshot()["accounts"]:
                    if item["state"]=="unknown":
                        backend.registry.state(item["slot"],"unknown")
            root.update()
            await asyncio.sleep(.05)
    finally:
        pulse.unlink(missing_ok=True)
        server.close()
        await server.wait_closed()
        await asyncio.gather(*(backend.stop(n) for n in list(backend.clients)))
        backend.registry.db.close()
        root.destroy()

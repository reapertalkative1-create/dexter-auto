"""One desktop window. Tk stays on the main thread, HTTPS runs in a worker."""
import os
import queue
import threading
import tkinter as tk
import urllib.error
import webbrowser
from agent import DEFAULT_URL, measure
from invite_client import InviteClient, explain, normalize_code

BG="#191916"; PANEL="#23231f"; TEXT="#f0ece3"; MUTED="#bbb6a9"; ACCENT="#e39a77"; GREEN="#91c9a3"


class App:
    def __init__(self,root,port,login,open_accounts,client=None):
        self.root=root
        self.client=client or InviteClient("windows" if os.name=="nt" else "vps",sample=lambda:measure(port))
        self.events=queue.Queue()
        self.busy=False
        self.connected=False
        self.closed=False
        self.timer=None
        self.pending_sync=False
        self.last_state=None
        root.title("DEXTER · Backend")
        root.configure(bg=BG)
        root.minsize(490,440)
        root.columnconfigure(0,weight=1)

        def label(parent,text,color=TEXT,background=PANEL,size=10,bold=False,**kw):
            return tk.Label(parent,text=text,fg=color,bg=background,
                font=("Segoe UI",size,"bold" if bold else "normal"),justify="left",anchor="w",**kw)

        def button(parent,text,command,primary=False):
            return tk.Button(parent,text=text,command=command,relief="flat",cursor="hand2",
                bg=ACCENT if primary else "#373632",fg=BG if primary else TEXT,
                activebackground="#cf8464",activeforeground=BG,disabledforeground="#847f75",
                padx=13,pady=7,font=("Segoe UI",10,"bold"))

        top=tk.Frame(root,bg=BG)
        top.grid(row=0,column=0,sticky="ew",padx=20,pady=(15,10))
        label(top,"DEXTER",ACCENT,BG,18,True).pack(side="left")
        button(top,"Mở web ↗",lambda:webbrowser.open(DEFAULT_URL+"/#support")).pack(side="right")

        web=tk.Frame(root,bg=PANEL,padx=16,pady=12)
        web.grid(row=1,column=0,sticky="ew",padx=20,pady=(0,10))
        web.columnconfigure(0,weight=1)
        label(web,"Kết nối web",size=12,bold=True).grid(row=0,column=0,sticky="w")
        label(web,"Dán mã từ Trung tâm vận hành",MUTED).grid(row=1,column=0,sticky="w",columnspan=2)
        self.entry=tk.Entry(web,width=32,fg=TEXT,bg="#30302b",insertbackground=TEXT,
                            relief="flat",font=("Consolas",12),show="•")
        self.entry.grid(row=2,column=0,sticky="nsew",pady=8,padx=(0,8),ipady=6)
        self.entry.bind("<Return>",lambda e:self.connect())
        self.button=button(web,"Kết nối",self.connect,True)
        self.button.grid(row=2,column=1,sticky="ew",pady=8)
        self.share=tk.BooleanVar(master=root,value=self.client.share_accounts)
        tk.Checkbutton(web,text="Chia sẻ tên, @username và trạng thái với web đã ghép nối",
            variable=self.share,command=self.change_sharing,anchor="w",bg=PANEL,fg=MUTED,
            selectcolor=BG,activebackground=PANEL,activeforeground=TEXT).grid(row=3,column=0,columnspan=2,sticky="ew")
        self.status=label(web,"●  Chưa ghép nối",ACCENT,wraplength=435)
        self.status.grid(row=4,column=0,columnspan=2,sticky="ew",pady=(5,0))
        self.metrics=label(web,"CPU —   RAM —   TCP —",MUTED)
        self.metrics.grid(row=5,column=0,columnspan=2,sticky="w")

        tele=tk.Frame(root,bg=PANEL,padx=16,pady=12)
        tele.grid(row=2,column=0,sticky="ew",padx=20)
        tele.columnconfigure((0,1),weight=1,uniform="actions")
        self.title=label(tele,"Telegram",size=12,bold=True)
        self.title.grid(row=0,column=0,columnspan=2,sticky="w",pady=(0,8))
        self.methods={}
        for i,(mode,caption) in enumerate([("qr","Quét mã QR"),("phone","Nhập số điện thoại")]):
            self.methods[mode]=button(tele,caption,lambda m=mode:login(m),True)
            self.methods[mode].grid(row=1,column=i,sticky="ew",padx=(0,4) if i==0 else (4,0))
        self.accounts=button(tele,"Mở danh sách tài khoản",open_accounts)
        self.accounts.grid(row=2,column=0,columnspan=2,sticky="ew",pady=8)
        self.progress=label(tele,"",MUTED,wraplength=435)
        self.progress.grid(row=3,column=0,columnspan=2,sticky="ew")
        label(root,"Phiên Telegram được lưu trên máy này.",MUTED,BG,9).grid(row=3,column=0,pady=10,padx=20,sticky="w")
        self.poll_id=root.after(100,self.poll)
        self.entry.focus_set()

    def update_telegram(self,note,rows):
        self.progress.configure(text=note or "Có thể đăng nhập ngay cả khi chưa ghép nối web.")
        state=tuple((r["slot"],r["state"],r["checked"]) for r in rows)
        if self.last_state!=state:
            live=sum(1 for row in rows if row["state"]=="live")
            self.title.configure(text=f"Telegram  ·  {len(rows)} tài khoản  ·  {live} kết nối")
            self.last_state=state
            if self.client.share_accounts:
                self.sync()

    def change_sharing(self):
        self.client.share_accounts=self.share.get()
        self.sync()

    def sync(self):
        if not self.connected or self.closed:return
        if self.busy:
            self.pending_sync=True
            return
        if self.timer:self.root.after_cancel(self.timer)
        self.timer=self.root.after(500,self.ping)

    def connect(self):
        if self.busy:return
        if self.connected:
            if self.timer:self.root.after_cancel(self.timer);self.timer=None
            self.client.disconnect();self.pending_sync=False;self.connected=False;self.button.configure(text="Kết nối");self.entry.configure(state="normal");self.status.configure(text="●  Đã ngắt kết nối",fg=MUTED);self.metrics.configure(text="CPU —   RAM —   TCP —");return
        try:code=normalize_code(self.entry.get())
        except ValueError as exc:self.status.configure(text=str(exc),fg=ACCENT);return
        self.run("connect",lambda:self.client.connect(code))

    def run(self,kind,fn):
        if self.closed or self.busy:return
        self.busy=True;self.button.configure(state="disabled")
        if kind=="connect":self.status.configure(text="●  Đang kết nối…",fg=ACCENT)
        def work():
            try:self.events.put((kind,fn(),None))
            except Exception as exc:self.events.put((kind,None,exc))
        threading.Thread(target=work,daemon=True).start()

    def ping(self):
        self.timer=None
        if self.connected:self.run("ping",self.client.heartbeat)

    def poll(self):
        if self.closed:return
        try:
            kind,data,err=self.events.get_nowait()
        except queue.Empty:pass
        else:
            self.busy=False;self.button.configure(state="normal")
            if err:
                self.status.configure(text="●  "+explain(err),fg=ACCENT)
                if kind=="ping" and isinstance(err,urllib.error.HTTPError) and err.code in (401,404):
                    self.client.disconnect();self.pending_sync=False;self.connected=False;self.entry.configure(state="normal");self.button.configure(text="Kết nối")
                elif kind=="ping" and self.connected:
                    self.status.configure(text="●  "+explain(err)+" · Tự thử lại",fg=ACCENT)
                    self.timer=self.root.after(30000,self.ping)
            elif kind=="connect":
                self.connected=True;self.entry.delete(0,"end");self.entry.configure(state="disabled");self.button.configure(text="Ngắt kết nối");self.status.configure(text="●  Đã ghép nối",fg=GREEN);self.ping()
            else:
                self.status.configure(text="●  Kết nối online · "+("Backend sẵn sàng" if data["online"] else "Kiểm tra lại kết nối nội bộ"),fg=GREEN)
                self.metrics.configure(text=f"CPU {data['cpu_percent'] if data['cpu_percent'] is not None else '—'}%   RAM {data['ram_percent'] if data['ram_percent'] is not None else '—'}%   TCP {data['latency_ms'] if data['latency_ms'] is not None else '—'} ms")
                self.timer=self.root.after(30000,self.ping)
                if self.pending_sync:
                    self.pending_sync=False
                    self.sync()
        self.poll_id=self.root.after(100,self.poll)

    def stop(self):
        self.closed=True
        self.root.after_cancel(self.poll_id)
        if self.timer:self.root.after_cancel(self.timer)

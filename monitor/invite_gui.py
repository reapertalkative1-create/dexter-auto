"""Single-window DEXTER, web-generated pairing."""
import queue
import threading
import tkinter as tk
from tkinter import filedialog
import urllib.error
from agent import DEFAULT_URL
from invite_client import InviteClient, explain, normalize_code

BG="#191916"; PANEL="#23231f"; TEXT="#f0ece3"; MUTED="#aaa69a"; ACCENT="#d99174"; GREEN="#91c9a3"


class App:
    def __init__(self,root,client=None):
        self.root=root; self.client=client or InviteClient(); self.events=queue.Queue()
        self.busy=False; self.connected=False; self.closed=False; self.timer=None
        root.title("DEXTER / Connect");root.geometry("550x455");root.minsize(520,435);root.configure(bg=BG)
        outer=tk.Frame(root,bg=BG,padx=26,pady=22);outer.pack(fill="both",expand=True)
        def label(parent,text,fg=TEXT,bg=BG,font=("Segoe UI",10),**kw):
            return tk.Label(parent,text=text,fg=fg,bg=bg,font=font,justify="left",anchor="w",**kw)
        label(outer,"✳  DEXTER / CONNECT",ACCENT,font=("Consolas",14,"bold")).pack(anchor="w")
        label(outer,"Kết nối backend",font=("Segoe UI",22,"bold")).pack(anchor="w",pady=(12,4))
        label(outer,DEFAULT_URL+"/",MUTED,font=("Consolas",10)).pack(anchor="w")
        card=tk.Frame(outer,bg=PANEL,padx=15,pady=15,highlightbackground="#383731",highlightthickness=1);card.pack(fill="x",pady=15)
        label(card,"DÁN MÃ KẾT NỐI TỪ WEBSITE",MUTED,PANEL,font=("Consolas",10)).pack(anchor="w")
        self.entry=tk.Entry(card,fg=TEXT,bg="#30302b",insertbackground=TEXT,relief="flat",font=("Consolas",13),show="•")
        self.entry.pack(fill="x",ipady=8,pady=10);self.entry.bind("<Return>",lambda e:self.connect())
        self.button=tk.Button(card,text="Kết nối",command=self.connect,bg=ACCENT,fg=BG,activebackground="#ba7e65",relief="flat",pady=9,font=("Segoe UI",10,"bold"))
        self.button.pack(fill="x")
        tk.Button(card,text="Chọn thư mục dữ liệu gốc (chỉ gửi số lượng hồ sơ)",command=self.choose_profiles,bg=PANEL,fg=MUTED,relief="flat").pack(fill="x",pady=(8,0))
        self.status=label(outer,"●  Chờ mã từ website",ACCENT,wraplength=470);self.status.pack(fill="x")
        self.metrics=label(outer,"CPU —   RAM —   TCP —",MUTED,font=("Consolas",11));self.metrics.pack(anchor="w",pady=7)
        label(outer,"Giữ ứng dụng chạy · Tự gia hạn khi hoạt động.",MUTED).pack(anchor="w")
        root.protocol("WM_DELETE_WINDOW",self.close);root.after(100,self.poll);self.entry.focus_set()

    def choose_profiles(self):
        directory=filedialog.askdirectory(title="Chọn thư mục data của DEXTER gốc")
        if directory:
            self.client.profile_directory=directory
            self.status.configure(text="Đã chọn thư mục · Chỉ đồng bộ số lượng hồ sơ",fg=ACCENT)

    def connect(self):
        if self.busy:return
        if self.connected:
            if self.timer:self.root.after_cancel(self.timer);self.timer=None
            self.client.disconnect();self.connected=False;self.button.configure(text="Kết nối");self.entry.configure(state="normal");self.status.configure(text="●  Đã ngắt kết nối",fg=MUTED);self.metrics.configure(text="CPU —   RAM —   TCP —");return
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
                    self.client.disconnect();self.connected=False;self.entry.configure(state="normal");self.button.configure(text="Kết nối")
                elif kind=="ping" and self.connected:
                    self.status.configure(text="●  "+explain(err)+" · Tự thử lại",fg=ACCENT)
                    self.timer=self.root.after(30000,self.ping)
            elif kind=="connect":
                self.connected=True;self.entry.delete(0,"end");self.entry.configure(state="disabled");self.button.configure(text="Ngắt kết nối");self.status.configure(text="●  Đã ghép nối",fg=GREEN);self.ping()
            else:
                self.status.configure(text="●  Kết nối online · "+("Dịch vụ cổng 8765 đang mở" if data["online"] else "Chưa phát hiện dịch vụ nghiệp vụ"),fg=GREEN)
                self.metrics.configure(text=f"CPU {data['cpu_percent'] if data['cpu_percent'] is not None else '—'}%   RAM {data['ram_percent'] if data['ram_percent'] is not None else '—'}%   TCP {data['latency_ms'] if data['latency_ms'] is not None else '—'} ms")
                self.timer=self.root.after(30000,self.ping)
        self.root.after(100,self.poll)

    def close(self):
        self.closed=True;self.root.destroy()


if __name__=="__main__":
    root=tk.Tk();App(root);root.mainloop()

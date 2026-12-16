"""DEXTER CONNECT — native Windows UI; outbound telemetry only."""
import os
import queue
import threading
import time
import tkinter as tk
import urllib.error
import webbrowser
from agent import DEFAULT_URL, issue_code, measure, post
import vault

BG="#191916"; PANEL="#23231f"; LINE="#393831"; TEXT="#f0ece3"; MUTED="#a7a398"; ACCENT="#d99174"; GREEN="#91c9a3"
FONT=("Segoe UI",10); MONO=("Consolas",12)


class App:
    def __init__(self, root):
        self.root=root
        self.token=vault.load() or ""
        self.code=""; self.expires=0; self.busy=False
        self.events=queue.Queue()
        self.stop=threading.Event()
        root.title("DEXTER / Backend Connect")
        root.geometry("620x640")
        root.minsize(540,610)
        root.configure(bg=BG)
        outer=tk.Frame(root,bg=BG,padx=26,pady=22)
        outer.pack(fill="both",expand=True)
        self.label(outer,"✳  DEXTER / CONNECT",fg=ACCENT,font=("Consolas",16,"bold")).pack(anchor="w")
        self.label(outer,"Kết nối backend Windows",font=("Segoe UI",23,"bold")).pack(anchor="w",pady=(10,3))
        self.label(outer,"Windows PC  •  HTTPS  •  Giám sát chỉ đọc",fg=MUTED).pack(anchor="w")
        self.label(outer,DEFAULT_URL+"/",fg=ACCENT,font=MONO).pack(anchor="w",pady=(9,17))
        card=tk.Frame(outer,bg=PANEL,highlightbackground=LINE,highlightthickness=1,padx=18,pady=16)
        card.pack(fill="x")
        self.label(card,"MÃ GHÉP NỐI",bg=PANEL,fg=MUTED,font=MONO).pack(anchor="w")
        self.code_text=tk.StringVar(value="—")
        tk.Entry(card,textvariable=self.code_text,state="readonly",readonlybackground=PANEL,fg=TEXT,relief="flat",font=("Consolas",16,"bold"),width=34).pack(fill="x",pady=13)
        self.countdown=self.label(card,"Chưa có mã",bg=PANEL,fg=MUTED)
        self.countdown.pack(anchor="w")
        row=tk.Frame(card,bg=PANEL);row.pack(fill="x",pady=(12,0))
        self.copy_button=self.button(row,"Sao chép mã",self.copy,True);self.copy_button.pack(side="left",padx=(0,8))
        self.new_button=self.button(row,"Tạo mã mới",self.start);self.new_button.pack(side="left")
        self.button(row,"Mở web ↗",lambda:webbrowser.open(DEFAULT_URL+"/")).pack(side="right")
        self.copy_button.config(state="disabled")
        self.setup=tk.Frame(outer,bg=BG);self.setup.pack(fill="x",pady=(13,0))
        self.label(self.setup,"THIẾT LẬP THIẾT BỊ (LẦN ĐẦU)",fg=MUTED,font=MONO).pack(anchor="w")
        self.entry=tk.Entry(self.setup,show="•",bg=PANEL,fg=TEXT,insertbackground=TEXT,relief="flat",font=MONO)
        self.entry.pack(fill="x",ipady=8,pady=6)
        self.label(self.setup,"Nhập BACKEND_ENROLL_TOKEN đã lưu trong Cloudflare.",fg=MUTED).pack(anchor="w")
        self.button(self.setup,"Đăng ký thiết bị",lambda:self.start(force=True),True).pack(anchor="w",pady=7)
        self.status=self.label(outer,"●  Đang chờ kết nối",fg=ACCENT,font=("Segoe UI",11,"bold"))
        self.status.pack(anchor="w",pady=(16,4))
        self.detail=self.label(outer,"CPU —   RAM —   TCP —",fg=MUTED,font=MONO)
        self.detail.pack(anchor="w")
        self.label(outer,"Giữ cửa sổ chạy để gửi trạng thái. Backend DEXTER gốc chạy riêng.",fg=MUTED,wraplength=540).pack(anchor="w",pady=12)
        self.label(outer,"Mã dùng một lần · 10 phút · Không yêu cầu key bản quyền",fg=MUTED).pack(anchor="w")
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.after(150,self.poll)
        threading.Thread(target=self.heartbeat,daemon=True).start()
        if self.token:
            self.setup.pack_forget()
            root.after(250,self.start)
        elif os.environ.get("DEXTER_ENROLL_TOKEN"):
            root.after(250,self.start)

    def label(self,parent,text,fg=TEXT,bg=BG,font=FONT,**kw):
        return tk.Label(parent,text=text,fg=fg,bg=bg,font=font,justify="left",anchor="w",**kw)

    def button(self,parent,text,command,primary=False):
        return tk.Button(parent,text=text,command=command,bg=ACCENT if primary else PANEL,fg=BG if primary else TEXT,activebackground="#b77c65",activeforeground=BG,disabledforeground=MUTED,relief="flat",padx=12,pady=7,font=FONT,cursor="hand2")

    def start(self,force=False):
        if self.busy:return
        saved="" if force else self.token
        enrollment=self.entry.get().strip().lower() or os.environ.get("DEXTER_ENROLL_TOKEN","")
        self.entry.delete(0,"end")
        if not saved and not enrollment:
            self.status.config(text="●  Cần đăng ký lần đầu",fg=ACCENT)
            return
        self.busy=True; self.new_button.config(state="disabled");self.copy_button.config(state="disabled")
        self.status.config(text="●  Đang tạo mã…",fg=ACCENT)
        def work():
            try:
                token,code,expires=issue_code(DEFAULT_URL,"windows",saved,enrollment)
                warning=""
                try:vault.save(token)
                except (OSError,ValueError):warning=" · Không lưu được thiết bị"
                self.events.put(("code",token,code,expires,warning))
            except urllib.error.HTTPError as exc:
                self.events.put(("error",exc.code,saved))
            except (OSError,ValueError,KeyError) as exc:
                self.events.put(("error",type(exc).__name__,saved))
        threading.Thread(target=work,daemon=True).start()

    def heartbeat(self):
        while not self.stop.is_set():
            token=self.token
            if token and not self.busy:
                try:
                    data=measure();post(DEFAULT_URL,"windows","heartbeat",token,data)
                    self.events.put(("metrics",token,data))
                except (OSError,ValueError,KeyError) as exc:
                    self.events.put(("network",token,getattr(exc,"code",None)))
            self.stop.wait(10 if not token else 30)

    def copy(self):
        if self.code and time.time()*1000<self.expires:
            self.root.clipboard_clear();self.root.clipboard_append(self.code)
            self.status.config(text="●  Đã sao chép — dán mã trên web",fg=GREEN)

    def poll(self):
        if self.stop.is_set():return
        while True:
            try:kind,*v=self.events.get_nowait()
            except queue.Empty:break
            if kind=="code":
                self.token,self.code,self.expires,warning=v
                self.busy=False;self.code_text.set(self.code);self.setup.pack_forget()
                self.new_button.config(state="normal")
                self.status.config(text="●  Mã đã sẵn sàng"+warning,fg=GREEN)
            elif kind=="error":
                reason,saved=v;self.busy=False;self.new_button.config(state="normal")
                if saved and reason in (401,404):
                    self.token="";self.code="";self.code_text.set("—")
                    self.setup.pack(fill="x",pady=(10,0),before=self.status)
                self.status.config(text=f"●  Không tạo được mã ({reason})",fg=ACCENT)
            elif kind=="metrics" and v[0]==self.token and not self.busy:
                data=v[1];self.status.config(text="●  Agent online · Backend "+("online" if data["online"] else "offline"),fg=GREEN if data["online"] else ACCENT)
                self.detail.config(text="CPU "+str(data["cpu_percent"] if data["cpu_percent"] is not None else "—")+"%   RAM "+str(data["ram_percent"] if data["ram_percent"] is not None else "—")+"%   TCP "+str(data["latency_ms"] if data["latency_ms"] is not None else "—")+" ms")
            elif kind=="network" and v[0]==self.token and not self.busy:
                self.status.config(text="●  Mất kết nối — tự thử lại",fg=ACCENT)
        remaining=max(0,int((self.expires-time.time()*1000)/1000))
        self.countdown.config(text=f"Hết hạn sau {remaining//60:02d}:{remaining%60:02d}" if remaining else ("Mã đã hết hạn · Tạo mã mới" if self.code else "Chưa có mã"))
        self.copy_button.config(state="normal" if remaining and not self.busy else "disabled")
        self.root.after(250,self.poll)

    def close(self):
        self.stop.set();self.root.destroy()


if __name__=="__main__":
    root=tk.Tk();App(root);root.mainloop()

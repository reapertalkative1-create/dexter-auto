"""DEXTER CONNECT — a two-action, automatic native Windows monitor."""
import math
import queue
import threading
import time
import tkinter as tk
from agent import DEFAULT_URL
from controller import Connector, ConnectError, retry_delay

BG = "#191916"
PANEL = "#23231f"
LINE = "#383731"
TEXT = "#f0ece3"
MUTED = "#aaa69a"
ACCENT = "#d99174"
GREEN = "#91c9a3"
FONT = ("Segoe UI", 10)
MONO = ("Consolas", 11)
NEVER = float("inf")


class App:
    def __init__(self, root, connector=None):
        self.root = root
        self.connector = connector or Connector()
        self.events = queue.Queue()
        self.closed = False
        self.busy = False
        self.code = ""
        self.expires = 0
        self.retry = 0
        self.ping_retry = 0
        self.next_code = time.monotonic()
        self.next_ping = NEVER
        self.warning = ""
        root.title("DEXTER / Connect")
        root.geometry("570x465")
        root.minsize(520, 440)
        root.configure(bg=BG)

        outer = tk.Frame(root, bg=BG, padx=26, pady=22)
        outer.pack(fill="both", expand=True)
        head = tk.Frame(outer, bg=BG)
        head.pack(fill="x")
        self.label(head, "✳  DEXTER / CONNECT", fg=ACCENT, font=("Consolas", 14, "bold")).pack(side="left")
        self.label(head, "WINDOWS · HTTPS", fg=MUTED, font=("Consolas", 9)).pack(side="right")
        self.label(outer, "Kết nối backend", font=("Segoe UI", 22, "bold")).pack(anchor="w", pady=(12, 3))
        self.label(outer, "Tự tạo mã. Sao chép và dán vào website DEXTER.", fg=MUTED).pack(anchor="w")
        self.label(outer, DEFAULT_URL + "/", fg=ACCENT, font=("Consolas", 10)).pack(anchor="w", pady=(7, 15))

        card = tk.Frame(outer, bg=PANEL, padx=17, pady=15, highlightbackground=LINE, highlightthickness=1)
        card.pack(fill="x")
        top = tk.Frame(card, bg=PANEL)
        top.pack(fill="x")
        self.label(top, "MÃ GHÉP NỐI", bg=PANEL, fg=MUTED, font=MONO).pack(side="left")
        self.countdown = self.label(top, "Đang chuẩn bị", bg=PANEL, fg=ACCENT, font=("Consolas", 10))
        self.countdown.pack(side="right")
        self.code_text = tk.StringVar(value="—")
        # Display formatted text, copy always uses the original 32 hexadecimal characters.
        tk.Entry(card, textvariable=self.code_text, state="readonly", readonlybackground=PANEL,
                 fg=TEXT, relief="flat", highlightthickness=0, font=("Consolas", 15, "bold"),
                 justify="center", width=1).pack(fill="x", pady=15)
        row = tk.Frame(card, bg=PANEL)
        row.pack(fill="x")
        row.columnconfigure(0, weight=1, uniform="actions")
        row.columnconfigure(1, weight=1, uniform="actions")
        self.copy_button = self.button(row, "Sao chép mã", self.copy, True)
        self.copy_button.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        self.new_button = self.button(row, "Tạo mã mới", self.request_code)
        self.new_button.grid(row=0, column=1, sticky="ew", padx=(5, 0))
        self.copy_button.configure(state="disabled")

        self.status = self.label(outer, "●  Đang khởi động…", fg=ACCENT, font=("Segoe UI", 10, "bold"), wraplength=490)
        self.status.pack(fill="x", pady=(15, 5))
        self.detail = self.label(outer, "CPU —   RAM —   TCP —", fg=MUTED, font=MONO)
        self.detail.pack(anchor="w")
        self.note = self.label(outer, "Mã dùng một lần · 10 phút · Giữ ứng dụng đang chạy", fg=MUTED, wraplength=490)
        self.note.pack(fill="x", pady=(10, 0))
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(50, self.poll)

    def label(self, parent, text, fg=TEXT, bg=BG, font=FONT, **kw):
        return tk.Label(parent, text=text, fg=fg, bg=bg, font=font, anchor="w", justify="left", **kw)

    def button(self, parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command, font=("Segoe UI", 10, "bold"),
                         bg=ACCENT if primary else "#30302b", fg=BG if primary else TEXT,
                         activebackground="#ba7e65", activeforeground=BG, disabledforeground="#756c63",
                         relief="flat", bd=0, pady=10, cursor="hand2")

    def request_code(self):
        if self.busy:
            return
        self.retry = 0
        self.next_code = time.monotonic()
        self.next_ping = NEVER

    def _begin(self, action):
        if self.busy or self.closed:
            return
        self.busy = True
        if action == "code":
            self.code = ""
            self.expires = 0
            self.code_text.set("—")
            self.status.configure(text="●  Đang tạo mã kết nối…", fg=ACCENT)
            self.note.configure(text="Đang xác thực thiết bị với website.")
        self.new_button.configure(state="disabled")
        def run():
            try:
                result = self.connector.generate() if action == "code" else self.connector.heartbeat()
                self.events.put((action, result, None))
            except ConnectError as exc:
                self.events.put((action, None, exc))
            except Exception:
                self.events.put((action, None, ConnectError("Ứng dụng gặp lỗi. Nhấn Tạo mã mới để thử lại.")))
        threading.Thread(target=run, daemon=True).start()

    def _handle(self, action, result, error):
        self.busy = False
        self.new_button.configure(state="normal")
        now = time.monotonic()
        if action == "code":
            if error:
                self.status.configure(text="●  " + str(error), fg=ACCENT)
                self.retry += 1
                self.next_code = now + retry_delay(self.retry) if error.retry else NEVER
                self.note.configure(text=("Tự thử lại sau " + str(retry_delay(self.retry)) + " giây.") if error.retry else "Sau khi kiểm tra cấu hình, nhấn Tạo mã mới.")
                self.next_ping = NEVER
                return
            self.code, self.expires, self.warning = result
            self.code_text.set(" ".join(self.code[i:i+4] for i in range(0, len(self.code), 4)))
            self.retry = 0
            self.ping_retry = 0
            self.next_code = NEVER
            self.next_ping = now
            self.status.configure(text="●  Mã đã sẵn sàng", fg=GREEN)
            self.note.configure(text=self.warning or "Sao chép mã và dán vào website. Mã chỉ dùng một lần.")
        elif error:
            self.status.configure(text="●  " + str(error), fg=ACCENT)
            if error.reset:
                self.code = ""
                self.expires = 0
                self.code_text.set("—")
                self.next_code = now
                self.next_ping = NEVER
            elif error.retry:
                self.ping_retry += 1
                self.next_ping = now + retry_delay(self.ping_retry)
            else:
                self.next_ping = NEVER
            self.detail.configure(text="CPU —   RAM —   TCP —")
        else:
            self.ping_retry = 0
            self.next_ping = now + 30
            data = result
            self.status.configure(text="●  Agent online · Backend " + ("online" if data["online"] else "offline"), fg=GREEN if data["online"] else ACCENT)
            def value(key):
                return data[key] if data[key] is not None else "—"
            self.detail.configure(text=f"CPU {value('cpu_percent')}%   RAM {value('ram_percent')}%   TCP {value('latency_ms')} ms")

    def copy(self):
        if self.code and time.time() * 1000 < self.expires:
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(self.code)
                self.note.configure(text="Đã sao chép mã. Dán vào mục Kết nối backend trên web.", fg=GREEN)
            except tk.TclError:
                self.note.configure(text="Không sao chép được. Chọn mã và sao chép thủ công.", fg=MUTED)

    def poll(self):
        if self.closed:
            return
        while True:
            try:
                action, result, error = self.events.get_nowait()
            except queue.Empty:
                break
            self._handle(action, result, error)
        now = time.monotonic()
        if not self.busy:
            if self.next_code <= now:
                self._begin("code")
            elif self.next_ping <= now:
                self._begin("ping")
        remaining = max(0, math.ceil((self.expires - time.time() * 1000) / 1000))
        if remaining:
            label = f"Hết hạn {remaining // 60:02d}:{remaining % 60:02d}"
        elif self.code:
            label = "Đã hết hạn"
        elif self.busy:
            label = "Đang xử lý…"
        else:
            label = "Chưa có mã"
        self.countdown.configure(text=label)
        self.copy_button.configure(state="normal" if remaining and not self.busy else "disabled")
        self.root.after(150, self.poll)

    def close(self):
        self.closed = True
        self.root.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    App(window)
    window.mainloop()

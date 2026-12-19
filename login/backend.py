"""Account registry and active clients owned by the desktop backend."""
import asyncio
import re
import sqlite3
import time
from contextlib import suppress

class Registry:
    def __init__(self, folder):
        self.folder = folder
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        migrate = not (folder / "accounts.sqlite").exists()
        self.db = sqlite3.connect(folder / "accounts.sqlite")
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS accounts(
            slot INTEGER PRIMARY KEY, name TEXT, username TEXT, state TEXT, checked INTEGER)""")
        with self.db:
            self.db.execute("UPDATE accounts SET state='saved' WHERE state='live'")
            for path in (folder.glob("slot-*.session") if migrate else []):
                m = re.fullmatch(r"slot-([1-9]|[1-4][0-9]|50)\.session",path.name)
                if m and path.is_file() and path.stat().st_size:
                    self.db.execute("INSERT OR IGNORE INTO accounts VALUES(?, '', '', 'saved', 0)",(int(m[1]),))

    def rows(self):
        return [dict(row) for row in self.db.execute("SELECT * FROM accounts ORDER BY slot")]

    def save(self, slot, user):
        name = " ".join(filter(None,[user.first_name,user.last_name])).strip()[:80]
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO accounts VALUES (?,?,?,?,?)",
                (slot,name,(user.username or "")[:32],"live",int(time.time())))

    def state(self, slot, state):
        with self.db:
            self.db.execute("UPDATE accounts SET state=? WHERE slot=?",(state,slot))

    def remove(self, slot):
        with self.db:
            self.db.execute("DELETE FROM accounts WHERE slot=?", (slot,))


class Backend:
    def __init__(self, folder):
        self.registry = Registry(folder)
        self.clients = {}
        self.busy = False
        self.note = ""
        self.credentials = None
        self.reset_config = False
        self.tag = ""
        self.reserved = None
        self.per_slot = {}
        self.session_config = {}


    def snapshot(self):
        rows = self.registry.rows()
        for r in rows:
            c = self.clients.get(r["slot"])
            if r["state"]=="live" and (not c or not c.is_connected()):
                r["state"]="unknown"
        return {"accounts":rows, "busy":self.busy,"note":self.note}

    async def stop(self, slot):
        client = self.clients.pop(slot, None)
        if client:
            with suppress(Exception):
                await client.disconnect()
        self.registry.state(slot,"saved")

    async def perform(self, action, slot, credentials):
        from telethon import TelegramClient, errors, functions, types
        from telegram_ui import authorize, authorize_phone
        registry = self.registry
        if action=="stop":
            await self.stop(slot)
            return "Đã dừng kết nối. Phiên vẫn được lưu."
        path = registry.folder / f"slot-{slot}.session"
        if action!="login" and not path.is_file():
            registry.state(slot,"reauth")
            return "Không còn tệp phiên. Hãy đăng nhập lại."
        client = self.clients.get(slot)
        keep = False
        cancelled = False
        try:
            if not client:
                client = TelegramClient(str(path),*credentials,connection_retries=1,request_retries=0,
                                        flood_sleep_threshold=0,device_model="DEXTER Backend")
            if not client.is_connected():
                await asyncio.wait_for(client.connect(),20)
            if action=="logout":
                if not await asyncio.wait_for(client.log_out(),20):
                    registry.state(slot,"unknown")
                    return "Telegram chưa xác nhận đăng xuất."
                registry.remove(slot)
                return "Đã đăng xuất."
            if action=="login" and not await asyncio.wait_for(client.is_user_authorized(),20):
                if getattr(self,"method","qr")=="phone":
                    authorize=authorize_phone
                    self.note="Tiếp tục bằng số điện thoại trong cửa sổ DEXTER."
                else:
                    self.note="Quét mã trong cửa sổ DEXTER bằng Telegram trên điện thoại."
                message = await authorize(client, f"DEXTER · {self.tag} · Phiên {slot:02d}")
                if message:
                    cancelled = True
                    return message
            users = await asyncio.wait_for(client(functions.users.GetUsersRequest([types.InputUserSelf()])),20)
            if not users or not isinstance(users[0], types.User) or not users[0].is_self or users[0].deleted:
                registry.state(slot,"reauth")
                return "Telegram chưa xác nhận tài khoản. Hãy đăng nhập lại."
            registry.save(slot,users[0])
            self.clients[slot]=client
            keep=True
            return f"Phiên {slot:02d} · Telegram đã xác nhận."
        except errors.FloodWaitError as exc:
            registry.state(slot,"unknown")
            return f"Telegram yêu cầu đợi {exc.seconds} giây."
        except errors.PasswordHashInvalidError:
            return "Mật khẩu xác minh hai bước chưa đúng."
        except errors.ApiIdInvalidError:
            self.credentials=None
            self.reset_config=True
            cancelled=True
            return "API ID hoặc API Hash không hợp lệ. Nhấn Đăng nhập Telegram để nhập lại."
        except (errors.UnauthorizedError,errors.SessionRevokedError,errors.SessionExpiredError):
            registry.state(slot,"reauth")
            return "Phiên hết hiệu lực. Hãy đăng nhập lại."
        except (errors.RPCError, OSError, asyncio.TimeoutError):
            registry.state(slot,"unknown")
            return "Chưa xác định được trạng thái. Kiểm tra mạng rồi thử lại."
        finally:
            if not keep:
                self.clients.pop(slot,None)
                if client:
                    with suppress(Exception):
                        await client.disconnect()
                if not cancelled and action=="login" and not any(r["slot"]==slot for r in registry.rows()):
                    # Do not discard a potentially authorized session on a network failure.
                    if path.exists() and path.stat().st_size:
                        with registry.db:
                            registry.db.execute("INSERT OR IGNORE INTO accounts VALUES(?,'','','unknown',0)",(slot,))

    async def command(self, action, slot):
        from telegram_ui import config
        from tkinter import messagebox
        try:
            known = {r["slot"]:r for r in self.registry.rows()}
            if action=="add":
                slot=self.reserved or next((n for n in range(1,51) if n not in known),None)
                if not slot:
                    self.note="Đã đủ 50 phiên."
                    return
                action="login"
            elif slot not in known:
                self.note="Danh sách đã thay đổi. Hãy chọn lại tài khoản."
                return
            if action=="logout" and not messagebox.askyesno("DEXTER",f"Đăng xuất phiên {slot:02d} · {known[slot]['name']}?"):
                self.note="Đã hủy đăng xuất."
                return
            folder=self.registry.folder
            private=folder/("config-"+str(slot))
            if self.reserved or private.exists():
                private.mkdir(mode=0o700,exist_ok=True)
                folder=private
                self.credentials=self.session_config.get(slot)
            if action!="stop" and not self.credentials:
                self.note="Nhập API ID và API Hash trong cửa sổ DEXTER trên máy backend."
                self.credentials=await config(folder,f"DEXTER · {self.tag} · Phiên {slot:02d}",self.reset_config)
                if not self.credentials:
                    self.note="Đã hủy thiết lập."
                    return
            self.note="Đang kết nối tới Telegram…"
            self.note=await self.perform(action,slot,self.credentials)
            if folder==private:
                if action=="logout" and not any(r["slot"]==slot for r in self.registry.rows()):
                    self.session_config.pop(slot,None)
                    (private/"app.cfg").unlink(missing_ok=True)
                elif self.credentials and action!="stop":
                    self.session_config[slot]=self.credentials
                elif self.reset_config:
                    self.session_config.pop(slot,None)
                    (private/"app.cfg").unlink(missing_ok=True)
        except sqlite3.Error:
            self.note="Phiên đang bận. Đóng bản DEXTER khác đang dùng cùng phiên rồi thử lại."
        except ImportError:
            self.note="Thiếu thư viện đăng nhập. Hãy chạy lại bộ cài DEXTER mới."
        except Exception as exc:
            self.note=f"Không hoàn tất được thao tác ({type(exc).__name__}). Kiểm tra cấu hình và quyền truy cập thư mục DEXTER."
        finally:
            self.busy=False

class LoginJobs:
    """Reserve a different local slot before the first await in each login."""
    def __init__(self, owner):
        self.owner=owner
        self.tasks={}
        self.views={}
        self.finished={}
        self.slots=set()

    def start(self, identity, method="qr", *, confirm=False):
        from copy import copy
        if identity in self.tasks or self.finished.get(identity,{}).get("ok"):
            return False
        known={r["slot"] for r in self.owner.registry.rows()}
        slot=next((i for i in range(1,51) if i not in known and i not in self.slots),None)
        if slot is None:
            return False
        self.slots.add(slot)
        view=copy(self.owner)
        view.credentials=None
        view.reset_config=False
        view.reserved=slot
        view.confirming=confirm
        view.method=method
        view.tag="Số điện thoại" if method=="phone" else "QR"
        view.note="Đang mở cửa sổ "+view.tag+"…"
        view.busy=True
        self.finished.pop(identity,None)
        self.views[identity]=view
        self.tasks[identity]=asyncio.create_task(self.run(identity,view))
        return True

    def phase(self,identity):
        view=self.views.get(identity)
        if view:
            return "confirm" if view.confirming else "running"
        result=self.finished.get(identity)
        if not result:
            return "missing"
        return "success" if result["ok"] else "stopped"

    async def run(self,identity,view):
        try:
            if view.confirming:
                from telegram_ui import confirm_desktop
                view.note="Chờ xác nhận trên máy này."
                if not await confirm_desktop(view.method):
                    view.note="Đã hủy yêu cầu đăng nhập từ web."
                    return
                view.confirming=False
            await view.command("add",view.reserved)
        except Exception:
            view.note="Không mở được cửa sổ đăng nhập. Mở lại DEXTER Login."
        finally:
            n=view.reserved
            self.tasks.pop(identity,None)
            self.views.pop(identity,None)
            self.slots.discard(n)
            ok=n in self.owner.clients
            self.owner.note=view.note
            self.finished[identity]={"busy":False,"note":view.note,"ok":ok}
            if len(self.finished)>100:
                self.finished.pop(next(iter(self.finished)))
            if not ok and not any(r["slot"]==n for r in view.registry.rows()):
                self.owner.session_config.pop(n,None)
                with suppress(OSError):
                    (view.registry.folder/f"config-{n}"/"app.cfg").unlink(missing_ok=True)

    def snapshot(self):
        return {**self.finished,**{k:{"busy":True,"ok":False,"note":v.note}
                                  for k,v in self.views.items()}}

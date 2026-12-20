"""Account registry and active clients owned by the desktop backend."""
import asyncio
import re
import sqlite3
import time
from contextlib import suppress

MAX_SLOTS = 20000
PAGE_SIZE = 100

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
                m = re.fullmatch(r"slot-([0-9]{1,5})\.session",path.name)
                if m and 1 <= int(m[1]) <= MAX_SLOTS and path.is_file() and path.stat().st_size:
                    self.db.execute("INSERT OR IGNORE INTO accounts VALUES(?, '', '', 'saved', 0)",(int(m[1]),))

    def rows(self):
        return [dict(row) for row in self.db.execute("SELECT * FROM accounts ORDER BY slot")]

    def page(self, query="", state="", offset=0, limit=PAGE_SIZE):
        clauses, args = [], []
        if query:
            like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            clauses.append(r"(name LIKE ? ESCAPE '\' OR username LIKE ? ESCAPE '\' OR CAST(slot AS TEXT)=?)")
            args += [like, like, query.lstrip("@#")]
        if state in ("live", "saved", "reauth", "unknown"):
            clauses.append("state=?")
            args.append(state)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        total = self.db.execute("SELECT COUNT(*) FROM accounts" + where, args).fetchone()[0]
        rows = [dict(row) for row in self.db.execute(
            "SELECT * FROM accounts" + where + " ORDER BY slot LIMIT ? OFFSET ?", args + [limit, offset])]
        return total, rows

    def counts(self):
        counts = {"live": 0, "saved": 0, "reauth": 0, "unknown": 0}
        for state, number in self.db.execute("SELECT state, COUNT(*) FROM accounts GROUP BY state"):
            counts[state] = number
        return counts

    def slots(self):
        return {row[0] for row in self.db.execute("SELECT slot FROM accounts")}

    def restorable(self):
        return [row[0] for row in self.db.execute(
            "SELECT slot FROM accounts WHERE state IN ('saved','unknown') ORDER BY slot")]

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


import os
import secrets
from pathlib import Path
from telethon import TelegramClient, errors
import qrcode

class Problem(Exception):
    """Only these controlled messages may be returned to the dashboard."""


def protect(data, encrypt):
    if os.name == "nt":
        from vault import crypt
        return crypt(data,encrypt)
    return data


def atomic(path, data):
    tmp = path.with_name("." + path.name + "." + secrets.token_hex(8))
    try:
        with os.fdopen(os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os,"O_BINARY",0), 0o600), "wb") as f:
            f.write(protect(data, True))
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def check_config(number, key):
    if not re.fullmatch(r"[0-9]{1,10}",number) or not 0<int(number)<=2147483647 or not re.fullmatch("[0-9a-fA-F]{32}",key):
        raise Problem("Kiểm tra API ID và API Hash gồm 32 ký tự hex.")
    return int(number), key


def read_config(path):
    try:
        number,key=protect(path.read_bytes(),False).decode("ascii").split()
        return check_config(number,key)
    except (OSError, ValueError, Problem):
        return None


class Backend:
    def __init__(self, folder, factory=TelegramClient):
        self.registry=Registry(folder)
        self.folder=folder
        self.factory=factory
        self.clients={}
        self.tasks={}
        self.notice=""
        self.job=None
        self.prompt=None
        self.answer=None
        self.config=read_config(folder/"app.cfg")
        self.private={}
        self.db=self.registry.db
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS paused(slot INTEGER PRIMARY KEY)")
        for row in self.registry.rows():
            n=row["slot"]
            cfg=read_config(self.private_path(n))
            if cfg:
                self.private[n]=cfg
        if not self.config and len(set(self.private.values()))==1:
            # All prior saved API settings are identical. Use them for new sessions too.
            self.config=next(iter(self.private.values()))
            atomic(self.folder/"app.cfg",f"{self.config[0]} {self.config[1]}".encode("ascii"))

    def private_path(self,n):
        return self.folder/f"config-{n}"/"app.cfg"

    def credentials(self,n):
        return self.private.get(n) or self.config

    def paused(self):
        return {r[0] for r in self.db.execute("SELECT slot FROM paused")}

    def pause(self,n,value):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO paused VALUES (?)" if value else
                            "DELETE FROM paused WHERE slot=?",(n,))

    def snapshot(self, query="", state="", offset=0, limit=PAGE_SIZE):
        offset = max(0, min(int(offset), MAX_SLOTS))
        limit = max(1, min(int(limit), 500))
        total, rows = self.registry.page(query.strip()[:60], state, offset, limit)
        paused = self.paused()
        for row in rows:
            n = row["slot"]
            row["paused"] = n in paused
            row["pending"] = n in self.tasks
            row["configured"] = bool(self.credentials(n))
            if row["state"] == "live" and (n not in self.clients or not self.clients[n].is_connected()):
                row["state"] = "unknown"
        counts = self.registry.counts()
        return {"accounts": rows, "note": self.notice, "configured": bool(self.config),
                "total": total, "stored": sum(counts.values()), "offset": offset, "limit": limit,
                "counts": counts, "max_slots": MAX_SLOTS,
                "login": self.job and {**self.job, "prompt": self.prompt}}

    def configure(self,data):
        number, key = data.get("api_id"), data.get("api_hash")
        if not isinstance(number,str) or not isinstance(key,str):
            raise Problem("Hãy nhập cả API ID và API Hash.")
        cfg = check_config(number.strip(),key.strip())
        if cfg == self.config:
            return
        if self.config and data.get("replace") is not True:
            raise Problem("API đã được lưu. Chọn Thay đổi API trong Cài đặt để cập nhật.")
        if self.job or self.tasks:
            raise Problem("Hãy đợi thao tác đang chạy hoàn tất rồi lưu lại.")
        atomic(self.folder/"app.cfg",f"{cfg[0]} {cfg[1]}".encode("ascii"))
        self.config=cfg
        self.notice="Đã lưu API trên backend."
        self.restore()

    def restore(self):
        for n in self.registry.restorable():
            if n not in self.tasks:
                self.start("restore", n)

    def next_free(self, known=None):
        known = self.registry.slots() if known is None else known
        used = known | set(self.tasks)
        for n in range(1, MAX_SLOTS + 1):
            if n in used:
                continue
            if (self.folder / f"slot-{n}.session").exists():
                with self.registry.db:
                    self.registry.db.execute("INSERT OR IGNORE INTO accounts VALUES(?, '', '', 'saved', 0)", (n,))
                known.add(n)
                continue
            return n
        return 0

    def start(self,op,n=0,method="qr"):
        known=self.registry.slots()
        if op=="login":
            if self.job:raise Problem("Đã có một lượt đăng nhập. Hoàn tất hoặc hủy để tiếp tục.")
            if method not in ("qr","phone"):raise Problem("Chọn QR hoặc số điện thoại.")
            if not n:
                n=self.next_free(known)
                if not n:raise Problem(f"Đã hết chỗ trong danh sách {MAX_SLOTS} phiên.")
            elif n not in known and n not in self.tasks:
                raise Problem("Không tìm thấy tài khoản.")
        elif op not in ("check","restore","stop","logout") or n not in known:
            raise Problem("Không tìm thấy thao tác hoặc tài khoản.")
        if n in self.tasks:raise Problem("Phiên đang xử lý, vui lòng chờ.")
        if op!="stop" and not self.credentials(n):
            raise Problem("Nhập API ID và API Hash trong Cài đặt → API Telegram.")
        if op=="login":
            self.job={"id":secrets.token_hex(16),"slot":n,"method":method,"phase":"connecting"}
            self.notice="Đang kết nối Telegram…"
        self.tasks[n]=asyncio.create_task(self.run(op,n,method,n not in known))
        def release(task):
            if self.tasks.get(n) is task:
                self.tasks.pop(n,None)
                if op=="login":
                    self.job=self.prompt=self.answer=None
                    self.notice="Đã hủy đăng nhập." if task.cancelled() else "Kiểm tra quyền ghi thư mục phiên."
            if not task.cancelled():task.exception()
        self.tasks[n].add_done_callback(release)
        return n

    def reply(self,data):
        if not self.job or data.get("id")!=self.job["id"]:
            raise Problem("Lượt đăng nhập đã kết thúc.")
        if data.get("cancel") is True:
            if self.job["phase"] in ("verifying","working"):raise Problem("Telegram đang xác nhận, vui lòng chờ.")
            if self.job.get("cancelled"):return
            self.job["cancelled"]=True
            self.tasks[self.job["slot"]].cancel()
            return
        if not self.prompt or self.prompt["nonce"]!=data.get("nonce") or not self.answer or self.answer.done():
            raise Problem("Yêu cầu đã hết hiệu lực.")
        value=data.get("value","")
        if not isinstance(value,str) or not value or len(value)>512:raise Problem("Hãy nhập giá trị hợp lệ.")
        if self.job["phase"]=="phone":
            value=re.sub(r"[ ()-]","",value.strip())
            if not re.fullmatch(r"\+[1-9][0-9]{6,14}",value):raise Problem("Nhập số quốc tế, ví dụ +84…")
        if self.job["phase"]=="code" and not re.fullmatch(r"[0-9]{3,12}",value):
            raise Problem("Mã Telegram chỉ gồm chữ số.")
        self.answer.set_result(value)

    async def ask(self,phase,message):
        self.job["phase"]=phase
        self.prompt={"nonce":secrets.token_hex(12),"message":message}
        self.answer=asyncio.get_running_loop().create_future()
        try:
            return await asyncio.wait_for(self.answer,180)
        finally:
            self.prompt=self.answer=None
            self.job["phase"]="working"

    async def authorize(self,c,method):
        try:
            if method=="phone":
                phone=await self.ask("phone","Nhập số điện thoại kèm mã quốc gia.")
                sent=await asyncio.wait_for(c.send_code_request(phone),25)
                for attempt in range(3):
                    code=await self.ask("code","Nhập mã xác nhận Telegram." if not attempt else "Mã chưa đúng. Hãy thử lại.")
                    try:
                        await asyncio.wait_for(c.sign_in(phone=phone,code=code,phone_code_hash=sent.phone_code_hash),25)
                        break
                    except errors.PhoneCodeInvalidError:
                        if attempt==2:raise
                    finally:
                        code=None
            else:
                qr=await asyncio.wait_for(c.qr_login(),20)
                image=qrcode.QRCode(border=4,box_size=5)
                image.add_data(qr.url)
                matrix=["".join("1" if bit else "0" for bit in line) for line in image.get_matrix()]
                self.job["phase"]="qr"
                self.prompt={"matrix":matrix,"expires":int(qr.expires.timestamp())}
                try:
                    await asyncio.wait_for(qr.wait(),90)
                except asyncio.TimeoutError:
                    raise Problem("Mã QR đã hết hạn. Chọn Quét mã QR để lấy mã mới.")
                finally:
                    self.prompt=None
                    self.job["phase"]="working"
        except errors.SessionPasswordNeededError:
            for attempt in range(3):
                pwd=await self.ask("password","Nhập mật khẩu xác minh hai bước." if not attempt else "Mật khẩu chưa đúng. Hãy thử lại.")
                try:
                    await asyncio.wait_for(c.sign_in(password=pwd),25)
                    break
                except errors.PasswordHashInvalidError:
                    if attempt==2:raise
                finally:
                    pwd=None

    async def disconnect(self,n):
        c=self.clients.pop(n,None)
        if c:
            with suppress(Exception):
                await asyncio.wait_for(c.disconnect(),8)
        self.registry.state(n,"saved")

    async def run(self,op,n,method,new):
        path=self.folder/f"slot-{n}.session"
        c=None
        success=False
        authorized=False
        uncertain=False
        message=""
        try:
            if op=="stop":
                self.pause(n,True)
                await self.disconnect(n)
                message="Đã tạm dừng và giữ phiên."
                return
            if op!="login" and not path.is_file():
                self.registry.state(n,"reauth")
                raise Problem("Thiếu tệp phiên. Đăng nhập lại trên web.")
            c=self.clients.pop(n,None)
            if not c:
                c=self.factory(str(path),*self.credentials(n),connection_retries=1,request_retries=0,
                               flood_sleep_threshold=0,device_model="DEXTER Backend")
            if not c.is_connected():await asyncio.wait_for(c.connect(),20)
            if op=="logout":
                if not await asyncio.wait_for(c.log_out(),20):
                    raise Problem("Telegram chưa xác nhận đăng xuất. Đã giữ lại phiên.")
                self.registry.remove(n)
                self.pause(n,False)
                self.private.pop(n,None)
                self.private_path(n).unlink(missing_ok=True)
                c=None
                message="Đã đăng xuất và xóa phiên trên backend."
                return
            if op=="login":
                if not await asyncio.wait_for(c.is_user_authorized(),20):
                    try:
                        await self.authorize(c,method)
                    except (asyncio.TimeoutError,OSError):
                        uncertain=self.job["phase"]=="working"
                        raise
                authorized=True
                self.job["phase"]="verifying"
            user=await asyncio.wait_for(c.get_me(),20)
            if not user or not user.is_self or user.deleted:
                self.registry.state(n,"reauth")
                raise Problem("Phiên không còn hiệu lực. Hãy đăng nhập lại.")
            self.registry.save(n,user)
            self.pause(n,False)
            self.clients[n]=c
            success=True
            if op!="restore":message="Đã kết nối Telegram. Phiên được lưu trên backend."
        except asyncio.CancelledError:
            message="Đã hủy thao tác."
            raise
        except Problem as exc:message=str(exc)
        except errors.FloodWaitError as exc:message=f"Telegram yêu cầu đợi {exc.seconds} giây."
        except errors.PhoneNumberInvalidError:message="Số điện thoại không hợp lệ."
        except errors.PhoneCodeInvalidError:message="Mã xác nhận chưa đúng."
        except errors.PhoneCodeExpiredError:message="Mã đã hết hạn. Đăng nhập lại để nhận mã mới."
        except errors.PasswordHashInvalidError:message="Mật khẩu hai bước chưa đúng."
        except errors.ApiIdInvalidError:message="Kiểm tra API ID và API Hash trong Cài đặt → API Telegram."
        except (errors.UnauthorizedError,errors.SessionRevokedError,errors.SessionExpiredError,errors.AuthKeyUnregisteredError):
            self.registry.state(n,"reauth")
            message="Phiên đã hết hiệu lực. Hãy đăng nhập lại."
        except asyncio.TimeoutError:message="Hết thời gian chờ. Vui lòng thử lại."
        except sqlite3.Error:message="Không truy cập được tệp phiên. Hãy đóng bản DEXTER cũ."
        except Exception as exc:message=f"Chưa thể kết nối ({type(exc).__name__}). Kiểm tra mạng hoặc cấu hình."
        finally:
            if c and not success:
                with suppress(Exception):
                    await asyncio.wait_for(c.disconnect(),8)
            if not success and c:
                if new and path.is_file():
                    if authorized or uncertain:
                        with self.db:self.db.execute("INSERT OR IGNORE INTO accounts VALUES(?, '', '', 'unknown', 0)",(n,))
                    else:
                        # Only a new incomplete login owns this path. Existing profiles are never erased.
                        for suffix in ("","-journal","-wal","-shm"):
                            with suppress(OSError):Path(str(path)+suffix).unlink(missing_ok=True)
                with self.db:self.db.execute("UPDATE accounts SET state='unknown' WHERE slot=? AND state='live'",(n,))
            if op=="login":
                self.job=self.prompt=self.answer=None
            if message:self.notice=f"Phiên {n:02d} · {message}"
            self.tasks.pop(n,None)

    async def close(self):
        pending=list(self.tasks.values())
        for t in pending:t.cancel()
        await asyncio.gather(*pending,return_exceptions=True)
        await asyncio.gather(*(self.disconnect(n) for n in list(self.clients)))
        self.db.close()

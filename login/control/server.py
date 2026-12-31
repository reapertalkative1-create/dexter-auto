"""Local-first Telegram controller. HTTP only on loopback. No desktop UI."""
import asyncio
import ctypes
import json
import os
from pathlib import Path
import secrets
import re
import time
import hmac
import urllib.error
import webbrowser
from contextlib import suppress
import backend as backend_mod
from backend import Backend, Problem, atomic, protect, MAX_SLOTS, PAGE_SIZE
from backend import VERSION, autostart_registered
from invite_client import InviteClient, explain
from agent import DEFAULT_URL, measure

PORT=18769
IMPORT_BODY = 16 * 1024 * 1024
WEB_ORIGIN=DEFAULT_URL


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", ctypes.c_uint32), ("BatteryFullLifeTime", ctypes.c_uint32)]


def _report_forward_activity():
    """On AC power, reset only the Windows system idle timer for this tick."""
    with suppress(OSError, AttributeError):
        api = ctypes.windll.kernel32
        status = _SystemPowerStatus()
        if api.GetSystemPowerStatus(ctypes.byref(status)) and status.ACLineStatus == 1:
            # No ES_CONTINUOUS or display flag. Stopping, unplugging or exiting
            # simply ends these pulses. Manual sleep still works.
            api.SetThreadExecutionState(0x00000001)  # ES_SYSTEM_REQUIRED


def control_proof(key):
    """A single-use, two-minute grant proof signed with the controller key."""
    grant = str(int(time.time())) + "." + secrets.token_hex(16)
    return grant + "." + hmac.digest(key.encode(), grant.encode(), "sha256").hex()

def dashboard_url(key):
    # The fragment never reaches the Worker. Redeem once, in the embedded view.
    return WEB_ORIGIN+"/#attach/"+control_proof(key)


class Monitor:
    def __init__(self, home, port):
        self.file=home/"web-link.bin"
        self.link=InviteClient("windows" if os.name=="nt" else "vps",sample=lambda:measure(port))
        self.link.share_accounts=False
        self.message=""
        self.metrics={}
        self.lock=asyncio.Lock()
        self.wake=asyncio.Event()
        try:
            d=json.loads(protect(self.file.read_bytes(),False))
            if all(re.fullmatch("[a-f0-9]{64}",d[k]) for k in ["device","token"]):
                self.link.device=d["device"]
                self.link.token=d["token"]
                self.link.share_accounts=d.get("share") is True
        except (ValueError,TypeError,KeyError,OSError):pass

    def snapshot(self):
        return {"paired":bool(self.link.token),"share":self.link.share_accounts,
                "message":self.message,"metrics":self.metrics}

    def persist(self):
        atomic(self.file,json.dumps({"device":self.link.device,"token":self.link.token,
                    "share":self.link.share_accounts}).encode())

    def forget(self):
        self.file.unlink(missing_ok=True)
        self.link.disconnect()
        self.link.share_accounts=False
        self.metrics={}

    async def edit(self,action,data):
        async with self.lock:
            if action=="unlink":
                self.forget()
                self.message="Đã ngắt đồng bộ."
            elif action=="link":
                try:await asyncio.to_thread(self.link.connect,data["code"])
                except Exception as e:raise Problem(explain(e))
                self.link.share_accounts=data.get("share") is True
                self.persist()
                self.message="Đã ghép nối."
            elif action=="share" and self.link.token:
                self.link.share_accounts=data.get("share") is True
                self.persist()
            else:raise Problem("Chưa ghép nối web.")
            self.wake.set()

    async def run(self):
        while True:
            self.wake.clear()
            if self.link.token:
                async with self.lock:
                    try:
                        self.metrics=await asyncio.to_thread(self.link.heartbeat)
                        self.message="Đã đồng bộ trạng thái."
                    except Exception as exc:
                        self.message=explain(exc)
                        if isinstance(exc,urllib.error.HTTPError) and exc.code in (401,404):
                            self.forget()
            try:await asyncio.wait_for(self.wake.wait(),30)
            except asyncio.TimeoutError:pass


class Controller:
    def __init__(self,home,port=PORT,opener=webbrowser.open,public=None):
        self.home=Path(home)
        self.home.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.marker=self.home/"controller.key"
        self.port=port
        # A test binds a throwaway port but must answer on the address the
        # dashboard asks for, so the host it validates is settable. Production
        # leaves this empty and the bound port is the only address it accepts.
        self.public=public
        self.opener=opener
        self.token=self.control_token()
        self.nonce=secrets.token_hex(16)
        self.exit=asyncio.Event()
        self.used_grants={}
        self.authority=secrets.token_hex(32)
        # Set by the launcher when the desktop window exists; a second launch
        # proves it owns the profile by presenting the authority key.
        self.on_activate=None
        # Set by the launcher to end DEXTER after "Gỡ cài đặt"; the route calls
        # it, so an unconfigured controller still answers every test cleanly.
        self.on_uninstall=self.exit.set
        # Mints the single-use grant; a test swaps it to observe the caller.
        self.proof=control_proof

    def control_token(self):
        """The panel token, kept across restarts so a browser stays unlocked.

        A fresh random token on every launch left the open dashboard holding an
        old token, so "Kết nối lại" could only ever answer 403 and the panel
        stayed locked until a new tab was opened from the desktop app.
        """
        path=self.home/"control.token"
        try:
            value=protect(path.read_bytes(),False).decode("ascii").strip()
            if re.fullmatch("[a-f0-9]{64}",value):
                return value
        except (OSError,ValueError):
            pass
        value=secrets.token_hex(32)
        with suppress(OSError):
            atomic(path,value.encode("ascii"))
        return value

    async def open(self,background=False,factory=None):
        self.http=await asyncio.start_server(self.handle,"127.0.0.1",self.port,limit=16384,start_serving=False)
        self.port=self.http.sockets[0].getsockname()[1]
        self.host=self.public or f"127.0.0.1:{self.port}"
        self.origin="http://"+self.host
        page=Path(__file__).with_name("DEXTER-SESSION.html").read_text(encoding="utf-8")
        self.page=page.replace("<script>",f'<script nonce="{self.nonce}">').replace("<style>",f'<style nonce="{self.nonce}">').encode()
        control=Path(__file__).with_name("DEXTER-CONTROL.html").read_text(encoding="utf-8")
        self.control=control.replace("<script>",f'<script nonce="{self.nonce}">').replace("<style>",f'<style nonce="{self.nonce}">').encode()
        self.backend=Backend(self.home/"telegram",**({"factory":factory} if factory else {}))
        self.pulse=self.backend.folder/"active"
        self.pulse.write_bytes(secrets.token_hex(16).encode())
        self.monitor=Monitor(self.home,self.port)
        atomic(self.marker,self.authority.encode())
        await self.http.start_serving()
        self.monitor_task=asyncio.create_task(self.monitor.run())
        self.pulse_task=asyncio.create_task(self.maintain())
        if not background:await asyncio.to_thread(self.opener,dashboard_url(self.authority))

    async def maintain(self):
        while True:
            self.pulse.touch()
            self.used_grants={k:v for k,v in self.used_grants.items() if v>time.time()}
            if os.name == "nt" and any(s.get("running") for s in self.backend.forward_runs.values()):
                _report_forward_activity()
            await asyncio.sleep(5)

    def claim(self, proof):
        if not re.fullmatch(r"[0-9]{10}\.[a-f0-9]{32}\.[a-f0-9]{64}",proof):return False
        grant, sig = proof.rsplit(".",1)
        issued=int(grant.split(".")[0])
        if grant in self.used_grants or not 0<=time.time()-issued<180:return False
        expected=hmac.digest(self.authority.encode(),grant.encode(),"sha256").hex()
        if not secrets.compare_digest(sig,expected):return False
        self.used_grants[grant]=issued+180
        return True

    def stats(self):
        """The window's quick figures: counts only, never the account list."""
        counts=self.backend.registry.counts()
        proxies=self.backend.proxy_snapshot()
        web=self.monitor.snapshot()
        return {"version":VERSION,"accounts":sum(counts.values()),
                "live":counts.get("live",0),"proxies":proxies["total"],
                "alive":proxies["alive"],"autostart":autostart_registered(),
                "paired":bool(web["paired"]),"share":bool(web["share"]),
                "message":web["message"]}

    async def control_page(self,key=""):
        """The window's control page.

        It carries no secret, so serving it to a page that presents the wrong
        key reveals nothing; the fragment grant is what unlocks the actions.
        """
        return self.control.decode()

    async def close(self):
        self.http.close()
        await self.http.wait_closed()
        for job in (self.pulse_task,self.monitor_task):job.cancel()
        await asyncio.gather(self.pulse_task,self.monitor_task,return_exceptions=True)
        await self.backend.close()
        self.pulse.unlink(missing_ok=True)
        self.marker.unlink(missing_ok=True)

    async def dispatch(self,verb,path,h,body):
        if h.get("host")!=self.host:return 403,{},""
        # The same page runs inside the web dashboard's iframe and, in the
        # desktop build, top-level inside its own WebView2 window.
        if path=="/desktop/panel" and verb=="GET" and h.get("sec-fetch-dest") in ("iframe","document"):
            return 200,self.page,""
        # The window's own control surface: backend switches only. It is loaded
        # top-level, so anything else (iframe, script, fetch) is not our window.
        if path=="/desktop/control" and verb=="GET" and h.get("sec-fetch-dest")=="document":
            return 200,self.control,""
        if (path=="/desktop/activate" and verb=="POST" and self.on_activate is not None
                and secrets.compare_digest(self.authority,h.get("x-dexter-key",""))):
            self.on_activate()
            return 200,{"ok":True},""
        # Both the embedded panel and the window's control page may ask for a
        # fresh single-use grant, so "Kết nối lại" recovers after a restart
        # instead of staying locked forever. Only same-origin pages qualify:
        # browsers set sec-fetch-site themselves. A page that presents the
        # controller key must present the right one — that is how the window
        # proves it owns this profile — while the embedded panel is already
        # same-origin and asks without it.
        if path=="/desktop/ticket" and h.get("sec-fetch-site")=="same-origin" and h.get("origin") in (None,self.origin):
            key=h.get("x-dexter-key")
            if key is not None and not secrets.compare_digest(self.authority,key):
                return 403,{},""
            if verb=="GET":return 200,{"grant":self.proof(self.authority)},""
        if path=="/desktop/ready" and h.get("origin")==WEB_ORIGIN:
            cors=(f"Access-Control-Allow-Origin: {WEB_ORIGIN}\r\nVary: Origin\r\n"
                  "Access-Control-Allow-Methods: GET\r\nAccess-Control-Allow-Private-Network: true\r\n")
            if verb=="OPTIONS":return 204,{},cors
            if verb=="GET":return 200,{"embedded":True},cors
        # The web page reads the local log on the machine running DEXTER. It
        # holds no token, so the dashboard origin is what allows it; the panel
        # inside the window has a token instead and asks from its own origin.
        path_only=path.split("?")[0]
        if path_only in ("/desktop/logs","/desktop/logs/clear"):
            if h.get("origin")==WEB_ORIGIN:
                cors=(f"Access-Control-Allow-Origin: {WEB_ORIGIN}\r\nVary: Origin\r\n"
                      "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n"
                      "Access-Control-Allow-Headers: Content-Type\r\n"
                      "Access-Control-Allow-Private-Network: true\r\n")
                if verb=="OPTIONS":return 204,{},cors
                if verb=="GET" and path_only=="/desktop/logs":
                    from urllib.parse import parse_qs, urlparse
                    q=parse_qs(urlparse(path).query)
                    area=(q.get("area") or [""])[0]
                    try:
                        limit=int((q.get("limit") or ["300"])[0])
                    except ValueError:
                        limit=300
                    if area not in ("",)+backend_mod.LOG_AREAS:
                        return 400,{"error":"Khu vực nhật ký không hợp lệ."},cors
                    return 200,{"events":self.backend.system_logs(limit=limit,area=area)},cors
                if verb=="POST" and path_only=="/desktop/logs/clear":
                    if h.get("content-type","").split(";")[0].strip()!="application/json":
                        return 403,{},cors
                    self.backend.clear_logs()
                    return 200,{"ok":True,"events":self.backend.system_logs()},cors
                return 403,{},cors
            if (h.get("origin") in (None,self.origin)
                    and secrets.compare_digest(self.token,h.get("x-dexter",""))):
                # The panel inside the window is same-origin and holds a token.
                if verb=="GET" and path_only=="/desktop/logs":
                    from urllib.parse import parse_qs, urlparse
                    q=parse_qs(urlparse(path).query)
                    area=(q.get("area") or [""])[0]
                    try:
                        limit=int((q.get("limit") or ["300"])[0])
                    except ValueError:
                        limit=300
                    if area not in ("",)+backend_mod.LOG_AREAS:
                        return 400,{"error":"Khu vực nhật ký không hợp lệ."},""
                    return 200,{"events":self.backend.system_logs(limit=limit,area=area)},""
                if verb=="POST" and path_only=="/desktop/logs/clear":
                    self.backend.clear_logs()
                    return 200,{"ok":True,"events":self.backend.system_logs()},""
                return 403,{},""
            return 403,{},""
        if h.get("sec-fetch-site","none") not in ("none","same-origin"):return 403,{},""
        if verb=="POST" and path=="/claim" and h.get("origin")==self.origin:
            if self.claim(h.get("x-dexter-grant","")):return 200,{"token":self.token},""
            return 403,{},""
        if verb=="GET" and path=="/health":return 200,{"service":"dexter-local-background"},""
        if not secrets.compare_digest(self.token,h.get("x-dexter","")):return 403,{},""
        if verb=="GET" and path.split("?")[0]=="/desktop/stats":return 200,self.stats(),""
        if verb=="GET" and path.split("?")[0]=="/accounts":
            from urllib.parse import parse_qs, urlparse
            q=parse_qs(urlparse(path).query)
            def one(k,d=""):return (q.get(k) or [d])[0]
            compact=one("compact")=="1"
            try:
                offset=int(one("offset","0"));limit=int(one("limit",str(PAGE_SIZE)))
                group=int(one("group","0"))
                session=int(one("session","0")) if compact else 0
            except ValueError:raise ValueError()
            page=self.backend.snapshot(one("q"),one("state"),one("label"),offset,limit,
                                       one("view"),group,compact=compact,session=session,
                                       picker=one("picker")=="1")
            return 200,{**page,"web":self.monitor.snapshot()},""
        if verb!="POST" or h.get("origin")!=self.origin or h.get("content-type","").split(";")[0]!="application/json":
            return 403,{},""
        data=json.loads(body)
        if not isinstance(data,dict):raise ValueError()
        m=re.fullmatch(r"/(check|stop|forget)/([1-9][0-9]{0,4})",path)
        reply=None
        if path=="/configure":self.backend.configure(data)
        elif path=="/autostart":reply={"ok":True,"autostart":self.backend.set_autostart(data.get("enabled"))}
        elif path=="/login":
            n=data.get("slot",0)
            if type(n)!=int or not 0<=n<=MAX_SLOTS:raise ValueError()
            self.backend.start("login",n,data.get("method"))
        elif path=="/import":
            if "files" in data:reply={"ok":True,**self.backend.import_many(data)}
            elif data.get("cancel") is True:self.backend.import_abort()
            elif "name" in data:await self.backend.import_session(data)
            else:reply={"ok":True,**self.backend.import_state()}
        elif path=="/answer":self.backend.reply(data)
        elif path=="/bulk":
            if data.get("op")=="forget":
                if data.get("confirm") is not True:raise Problem("Hãy xác nhận xoá tài khoản.")
                await self.backend.forget_many(data)
            else:self.backend.bulk_start(data)
        elif path=="/label":self.backend.annotate(data)
        elif path=="/groups":reply={"ok":True,**self.backend.groups_start(data)}
        elif path=="/select":reply={"slots":self.backend.select_slots(data)}
        elif path=="/forward":
            reply={"ok":True,**self.backend.forward_start(data)}
        elif path=="/proxy":
            action=data.get("do")
            if action=="import":reply={"ok":True,**self.backend.proxy_import(data)}
            elif action=="check":reply={"ok":True,"queued":self.backend.proxy_check_start()}
            elif action=="stop":self.backend.proxy_stop()
            elif action=="assign":reply={"ok":True,"assigned":self.backend.proxy_assign(data)}
            elif action=="mode":reply={"ok":True,"mode":self.backend.proxy_set_mode(data.get("value"))}
            elif action=="plan":reply={"ok":True,**self.backend.proxy_plan(data)}
            elif action=="export":return 200,self.backend.proxy_export(data),""
            else:reply={"ok":True,**self.backend.proxy_list(data)}
        elif m:
            if m[1]=="forget":
                if data.get("confirm") is not True:raise Problem("Hãy xác nhận xoá tài khoản.")
                await self.backend.forget(int(m[2]))
            else:self.backend.start(m[1],int(m[2]))
        elif path=="/link" or path=="/unlink" or path=="/share":
            await self.monitor.edit(path[1:],data)
            # The window shows the result straight away, so answer with the new
            # pairing state instead of a bare ok.
            reply={"ok":True,**self.monitor.snapshot()}
        elif path=="/desktop/open-panel":
            # The window stays the control surface, so the account manager goes
            # to the user's own browser with a fresh single-use grant.
            asyncio.get_running_loop().call_soon(self.opener,dashboard_url(self.authority))
        elif path=="/desktop/uninstall":
            if data.get("confirm") is not True:raise Problem("Hãy xác nhận gỡ cài đặt.")
            # Answer before ending: the page shows "đã gỡ", then the detached
            # script waits for this process to exit and removes the files.
            reply=backend_mod.uninstall(self.home,None)
            asyncio.get_running_loop().call_later(.2,self.on_uninstall)
        elif path=="/shutdown" and data.get("confirm") is True:
            if self.backend.job or self.backend.tasks:raise Problem("Chờ thao tác hoàn tất hoặc hủy đăng nhập trước khi dừng.")
            asyncio.get_running_loop().call_later(.2,self.exit.set)
        else:return 404,{},""
        return 202,reply or {"ok":True},""

    async def handle(self,reader,writer):
        try:
            raw=await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"),4)
            lines=raw.decode("ascii").split("\r\n")
            verb,path,_=lines[0].split()
            headers={}
            for line in lines[1:]:
                if not line:continue
                name,value=line.split(":",1)
                name=name.lower()
                if name in headers:raise ValueError()
                headers[name]=value.strip()
            length=int(headers.get("content-length","0"))
            if "transfer-encoding" in headers or not 0<=length<=IMPORT_BODY:raise ValueError()
            body=await asyncio.wait_for(reader.readexactly(length),4)
            code,payload,cors=await self.dispatch(verb,path,headers,body)
        except Problem as e:code,payload,cors=409,{"error":str(e)},""
        except (OSError,PermissionError):code,payload,cors=500,{"error":"Kiểm tra quyền ghi thư mục dữ liệu."},""
        except Exception:code,payload,cors=400,{"error":"Yêu cầu không hợp lệ."},""
        mime="text/html" if isinstance(payload,bytes) else "application/json"
        extra=""
        if isinstance(payload,str):
            # A plain-text export: the panel downloads it straight to the disk,
            # so the body is text and the filename is fixed server-side.
            mime,data="text/plain",payload.encode("utf-8")
            extra=('Content-Disposition: attachment; filename="proxy.txt"\r\n')
        elif isinstance(payload,bytes):
            data=payload
        else:
            data=b"" if code==204 else json.dumps(payload).encode()
        is_panel=mime=="text/html"
        corp="cross-origin" if is_panel else "same-origin"
        # The panel talks to this very origin, so its policy follows the address
        # the controller answers on rather than a fixed loopback port.
        ancestors=WEB_ORIGIN if is_panel else "'none'"
        connect="'self'"+(" "+self.origin if is_panel else "")
        with suppress(OSError):
            writer.write((f"HTTP/1.1 {code} Response\r\n{cors}Connection: close\r\nContent-Type: {mime}; charset=utf-8\r\n"
                          f"Content-Length: {len(data)}\r\n{extra}Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n"
                          f"X-Content-Type-Options: nosniff\r\nCross-Origin-Resource-Policy: {corp}\r\n"
                          f"Content-Security-Policy: default-src 'none'; script-src 'nonce-{self.nonce}'; style-src 'nonce-{self.nonce}'; connect-src 'self'; frame-ancestors {ancestors}; base-uri 'none'; form-action 'none'\r\n\r\n").encode()+data)
            await writer.drain()
        writer.close()

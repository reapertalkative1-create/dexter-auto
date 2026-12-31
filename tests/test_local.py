import asyncio, os, tempfile, sys, time, unittest, json
from contextlib import suppress
from types import SimpleNamespace
from pathlib import Path
from datetime import datetime, timezone, timedelta
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/"login"/"control"),str(root/"monitor")]
from launcher import reopen
from server import Controller,WEB_ORIGIN,dashboard_url
from backend import atomic,read_config,Problem,errors
import backend as backend_module
backend_module.SPAMBOT_PAUSE=0  # do not sleep between fake @SpamBot asks in tests
from telethon import TelegramClient, types

class Fake:
    opened=[]
    error=None
    active=0
    peak=0
    spambot_delay=0
    spambot_reply="Good news, no limits are currently applied to your account. You're free as a bird!"
    opened_opts=[]  # keyword options every client was built with
    def __init__(self,path,*creds,**opts):
        Fake.opened_opts.append(dict(opts))
        self.path=Path(path)
        if self.path.is_file() and self.path.read_bytes().startswith(b"SQLite format 3"):
            # Telethon 1.42 unpacks the sessions row as 5 values, exactly like the shipped build.
            import sqlite3
            db=sqlite3.connect(str(self.path))
            try: columns=[row[1] for row in db.execute("PRAGMA table_info(sessions)")]
            finally: db.close()
            if len(columns)!=5: raise ValueError("too many values to unpack (expected 5)")
        self.path.touch()
        self.creds=creds
        self.opts=opts
        self.connected=False
        self.logged_out=False
        self.wait=asyncio.Event()
        self.opened.append(self)
    async def connect(self):self.connected=True
    async def disconnect(self): self.connected=False
    def is_connected(self):return self.connected
    async def get_entity(self,name):return name
    async def send_message(self,entity,message,**kw):
        # The backend asks @SpamBot by sending /start and then polling the chat:
        # that also works with a client that receives no updates. The account is
        # "in the ask" from the send until its reply is read, which is the overlap
        # a serial batch would never show.
        assert message=="/start"
        self.sent=message
        Fake.active+=1
        Fake.peak=max(Fake.peak,Fake.active)
        if Fake.spambot_delay:
            await asyncio.sleep(Fake.spambot_delay)
        self.reply=SimpleNamespace(id=2,raw_text=Fake.spambot_reply)
        return SimpleNamespace(id=1)
    async def get_messages(self,entity,limit=6,min_id=0):
        try:
            reply=getattr(self,"reply",None)
            if reply is None:return []
            self.reply=None
            return [reply]
        finally:Fake.active=max(0,Fake.active-1)
    async def is_user_authorized(self):
        # A real .session file is already signed in; the fake marks it with b"authorized".
        data=self.path.read_bytes()
        return data==b"authorized" or data.startswith(b"SQLite format 3")
    async def qr_login(self):
        async def scan():
            await self.wait.wait()
            self.path.write_bytes(b"authorized")
        return SimpleNamespace(expires=datetime.now(timezone.utc)+timedelta(seconds=30),url="tg://login?token=TEST_LOCAL_ONLY",wait=scan)
    async def send_code_request(self,phone):return SimpleNamespace(phone_code_hash="sample-only")
    async def sign_in(self,**kw):
        if kw.get("code")=="99999":raise errors.PhoneCodeInvalidError(None)
        if kw.get("code")=="00000":raise errors.SessionPasswordNeededError(None)
        if kw.get("password")!="secret-test":raise AssertionError()
        self.path.write_bytes(b"authorized")
    async def get_me(self):
        if Fake.error is not None:raise Fake.error
        if not await self.is_user_authorized():return None
        return SimpleNamespace(first_name="QA", last_name="Local",is_self=True,deleted=False,username="fake",
                               scam=False,restricted=False,restriction_reason=None)
    async def log_out(self):self.logged_out=True;self.path.unlink();return True

class ForwardFake(Fake):
    """Fake client that records what the forward loop sends.

    The knobs are class attributes because the backend builds its own client
    from the factory; each test sets them right before starting a run.
    """
    sends=[]       # entities that received the post
    forwards=[]    # (entity, post_id, from_peer) each successful forward carried
    texts=[]       # the message body each successful send carried
    entities=[]    # formatting entities each successful send carried
    attempts=[]    # every send_message/forward_messages call, failed ones included
    fail={}        # entity -> list of exceptions for the next attempts (None = success)
    forward_fail={}  # entity -> list of exceptions for the next forwards (None = success)
    invites={}     # invite hash -> chat returned by the preview, or an exception
    dialogs=[]     # entities the account has already joined, for t.me/c/<id>
    joins=[]       # public groups the run asked Telegram to join
    join_fail={}   # entity -> list of exceptions for the next join requests
    entity_fail={} # entity -> list of exceptions for the next get_entity calls
    auth_fail=[]   # exceptions raised by the next is_user_authorized calls
    can_join=True  # False raises ChannelsTooMuchError on every join
    stop_after=0   # call backend.forward_stop() after this many more attempts
    backend=None
    @classmethod
    def reset(cls,backend):
        cls.sends=[]; cls.attempts=[]; cls.texts=[]; cls.entities=[]
        cls.forwards=[]; cls.forward_fail={}
        cls.fail={}; cls.invites={}; cls.dialogs=[]
        cls.joins=[]; cls.join_fail={}; cls.entity_fail={}; cls.auth_fail=[]
        cls.can_join=True
        cls.stop_after=0; cls.backend=backend
        Fake.opened_opts=[]
    @classmethod
    def _strike(cls):
        # The finally also runs when the send raised, so stopping at the
        # last attempted group leaves the finished round in the table.
        if cls.stop_after:
            cls.stop_after-=1
            if cls.stop_after==0:
                cls.backend.forward_stop()
    async def is_user_authorized(self):
        if ForwardFake.auth_fail:
            exc=ForwardFake.auth_fail.pop(0)
            if exc is not None:raise exc
        return await super().is_user_authorized()
    async def get_entity(self,name):
        queue=ForwardFake.entity_fail.get(name)
        if queue:
            exc=queue.pop(0)
            if exc is not None:raise exc
        if isinstance(name,int) and not any(getattr(e,"id",None)==name for e in ForwardFake.dialogs):
            raise ValueError(f"Could not find the input entity for PeerChannel(channel_id={name}).")
        return await super().get_entity(name)
    async def iter_dialogs(self,*args,**kwargs):
        for entity in list(ForwardFake.dialogs):
            yield SimpleNamespace(entity=entity)
    async def send_message(self,entity,message,link_preview=False,**kw):
        ForwardFake.attempts.append(entity)
        try:
            queue=ForwardFake.fail.get(entity)
            if queue:
                exc=queue.pop(0)
                if exc is not None:raise exc
            ForwardFake.sends.append(entity)
            ForwardFake.texts.append(message)
            ForwardFake.entities.append(kw.get("formatting_entities"))
            return SimpleNamespace(id=len(ForwardFake.sends))
        finally:
            ForwardFake._strike()
    async def forward_messages(self,entity,message_ids,from_peer=None,**kw):
        ForwardFake.attempts.append(entity)
        try:
            queue=ForwardFake.forward_fail.get(entity)
            if queue:
                exc=queue.pop(0)
                if exc is not None:raise exc
            ForwardFake.sends.append(entity)
            ForwardFake.forwards.append((entity,message_ids,from_peer))
            return [SimpleNamespace(id=len(ForwardFake.sends))]
        finally:
            ForwardFake._strike()
    async def __call__(self,request):
        if hasattr(request,"channel"):
            # The forward run joins a public group before sending to it. That is
            # not a send attempt: only the second strike can stop a round, so it
            # must not consume stop_after.
            entity=request.channel
            queue=ForwardFake.join_fail.get(entity)
            if queue:
                exc=queue.pop(0)
                if exc is not None:raise exc
            if not ForwardFake.can_join:
                raise errors.ChannelsTooMuchError(None)
            ForwardFake.joins.append(entity)
            return SimpleNamespace(chats=[entity])
        name=getattr(request,"hash",None)
        ForwardFake.attempts.append("invite:"+str(name))
        try:
            answer=ForwardFake.invites.get(name)
            if isinstance(answer,Exception):raise answer
            return types.ChatInviteAlready(answer) if answer is not None else types.ChatInvite(
                "QA", types.PhotoEmpty(1), 10, 0)
        finally:
            ForwardFake._strike()

def session_b64(key=1):
    import base64
    from telethon.crypto import AuthKey
    from telethon.sessions import SQLiteSession
    with tempfile.TemporaryDirectory() as temp:
        path=Path(temp)/"in.session"
        s=SQLiteSession(str(path)); s.set_dc(2,"149.154.167.51",443); s.auth_key=AuthKey(bytes([key])*256); s.save(); s.close()
        return base64.b64encode(path.read_bytes()).decode()

class Local(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.home=Path(self.tmp.name)
        self.pages=[]
        await self.start()
    async def start(self):
        self.ctrl=Controller(self.home,0,self.pages.append)
        await self.ctrl.open(True,Fake)
        self.b=self.ctrl.backend
        self.auth={"host":self.ctrl.host,"x-dexter":self.ctrl.token,"origin":self.ctrl.origin,"content-type":"application/json"}
    def forward_one(self):
        return self.b.forward_status()["clusters"][0]["sessions"][0]
    async def asyncTearDown(self):
        await self.ctrl.close()
        self.tmp.cleanup()
    async def request(self,path,body=None,headers=None,method=None):
        port=self.ctrl.port
        reader,writer=await asyncio.open_connection("127.0.0.1",port)
        data=json.dumps(body).encode() if body is not None else b""
        verb=method or ("POST" if body is not None else "GET")
        h=self.auth if headers is None else headers
        writer.write((f"{verb} {path} HTTP/1.1\r\n"+"".join(f"{k}: {v}\r\n" for k,v in h.items())+f"Content-Length: {len(data)}\r\n\r\n").encode()+data)
        await writer.drain()
        h,raw=(await reader.read()).split(b"\r\n\r\n",1)
        writer.close();await writer.wait_closed()
        self.assertIn(b"no-store",h)
        # Kept for callers that must inspect a header (the export filename).
        self.last_headers=h
        # A proxy export answers with a plain-text body; every other route is JSON.
        if b"text/html" in h or b"text/plain" in h:
            return int(h.split()[1]),raw
        if not raw:
            return int(h.split()[1]),None
        return int(h.split()[1]),json.loads(raw)
    async def post(self,path,body={}):
        n,d=await self.request(path,body)
        self.assertEqual(n,202,d)
    async def phase(self,phase):
        for i in range(200):
            view=self.b.snapshot()["login"]
            if view and view["phase"]==phase:return view
            await asyncio.sleep(.005)
        self.fail((phase,self.b.snapshot()))
    async def answer(self,phase,text):
        job=await self.phase(phase)
        await self.post("/answer",dict(id=job["id"],nonce=job["prompt"]["nonce"],value=text))
    async def config(self):await self.post("/configure",dict(api_id="1234",api_hash="b"*32))
    async def wait_import(self):
        """Wait for a background import run to drain its queue."""
        task=self.b.import_task
        if task:
            await asyncio.gather(task,return_exceptions=True)
    async def finish(self):
        await self.wait_import()
        await asyncio.gather(*list(self.b.tasks.values()),return_exceptions=True)
        self.assertFalse(self.b.tasks)
        # Bulk actions (including the health check) run on their own task, and the
        # backend clears that attribute when it finishes, so keep our own handle.
        task=self.b.bulk_task
        if task:
            await asyncio.wait_for(asyncio.shield(task),30)
            await asyncio.gather(task,return_exceptions=True)
    async def qr(self):
        await self.config()
        await self.post("/login",{"method":"qr"})
        job=await self.phase("qr")
        self.assertGreater(len(job["prompt"]["matrix"]),25)
        self.assertNotIn("TEST_LOCAL_ONLY",str(job))
        Fake.opened[-1].wait.set()
        await self.finish()
        self.assertEqual(self.b.snapshot()["accounts"][0]["state"],"live")
    async def test_settings_persist_once(self):
        from unittest.mock import patch
        await self.config()
        path=self.b.folder/"app.cfg"
        self.assertEqual(read_config(path),(1234,"b"*32))
        if os.name=="nt":
            self.assertNotIn(b"b"*32,path.read_bytes())
        else:
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
        with patch("backend.atomic") as write:
            await self.config()
            write.assert_not_called()
        await self.ctrl.close()
        await self.start()
        result=(await self.request("/accounts"))[1]
        self.assertTrue(result["configured"])
        self.assertNotIn("api_id",result)
        self.assertNotIn("b"*32,str(result))
        await self.post("/login",{"method":"qr"})
        first=await self.phase("qr")
        self.assertEqual(Fake.opened[-1].creds,(1234,"b"*32))
        Fake.opened[-1].wait.set()
        await self.finish()
        await self.post("/login",{"method":"phone"})
        second=await self.phase("phone")
        self.assertNotEqual(first["slot"],second["slot"])
        self.assertEqual(Fake.opened[-1].creds,(1234,"b"*32))
        await self.post("/answer",dict(id=second["id"],cancel=True))
        await self.finish()
        self.assertTrue(self.b.snapshot()["configured"])
        self.assertEqual(read_config(path),(1234,"b"*32))

    async def test_explicit_settings_change(self):
        from unittest.mock import patch
        await self.config()
        new=dict(api_id="3210",api_hash="e"*32)
        self.assertEqual((await self.request("/configure",new))[0],409)
        self.assertEqual((await self.request("/configure",dict(new,replace=True,api_hash="xyz")))[0],409)
        with patch("backend.os.replace",side_effect=PermissionError):
            self.assertEqual((await self.request("/configure",dict(new,replace=True)))[0],500)
        self.assertEqual(self.b.config,(1234,"b"*32))
        self.assertEqual(read_config(self.b.folder/"app.cfg"),self.b.config)
        await self.post("/configure",dict(new,replace=True))
        await self.ctrl.close()
        await self.start()
        self.assertEqual(self.b.config,(3210,"e"*32))

    async def test_reload_and_reopen(self):
        await self.qr()
        self.assertTrue(await reopen(self.home,self.ctrl.port,False,self.pages.append))
        self.assertEqual(len(self.pages),1)
        self.assertTrue(self.pages[0].startswith(WEB_ORIGIN+"/#attach/"))
        self.assertNotIn(self.ctrl.token,self.pages[0])
        self.assertNotIn(self.ctrl.authority,self.pages[0])
        self.assertTrue(self.b.clients[1].connected)
        before=self.ctrl.token
        await self.ctrl.close()
        await self.start()
        await self.finish()
        # The panel token must survive a restart: a browser already holding it
        # keeps working, so "Kết nối lại" is not stuck on 403 forever.
        self.assertEqual(before,self.ctrl.token)
        # A restart no longer reopens every stored session by itself.
        self.assertFalse(self.b.clients)
        self.assertEqual(self.b.snapshot()["accounts"][0]["state"],"saved")
        await self.post("/check/1")
        await self.finish()
        self.assertEqual(self.b.snapshot()["accounts"][0]["state"],"live")
    async def test_pause_resume(self):
        await self.qr()
        await self.post("/stop/1");await self.finish()
        await self.ctrl.close();await self.start()
        self.assertFalse(self.b.clients)
        self.assertTrue(self.b.snapshot()["accounts"][0]["paused"])
        await self.post("/check/1");await self.finish()
        self.assertTrue(self.b.clients)
    async def test_launch_never_connects_stored_accounts(self):
        # Stored sessions must stay closed when the app starts or the API is saved.
        # Opening them all made every account look "Đang xử lý…" and dropped the
        # live ones, even when the user had ticked a single row.
        await self.config()
        for i in range(1,4):
            (self.home/"telegram"/f"slot-{i}.session").write_bytes(b"authorized")
        with self.b.db:
            for i in range(1,4):
                self.b.db.execute("INSERT INTO accounts(slot,name,state) VALUES(?, '', 'saved')",(i,))
        await self.ctrl.close()
        opened=len(Fake.opened)
        await self.start()
        await asyncio.sleep(.2)
        # A launch must open no session at all, not even one.
        self.assertEqual(len(Fake.opened),opened)
        self.assertEqual(self.b.tasks,{})
        self.assertFalse(self.b.clients)
        self.assertEqual([r["state"] for r in self.b.snapshot()["accounts"]],["saved"]*3)
        # Saving API settings must not sweep every stored session either.
        await self.post("/configure",dict(api_id="4321",api_hash="c"*32,replace=True))
        await asyncio.sleep(.2)
        self.assertEqual(len(Fake.opened),opened)
        # One ticked row runs only itself; the other two are untouched.
        before=len(Fake.opened)
        await self.post("/bulk",{"op":"check","slots":[2]})
        await self.finish()
        self.assertEqual(len(Fake.opened)-before,1)
        states={r["slot"]:r["state"] for r in self.b.snapshot()["accounts"]}
        self.assertEqual(states[2],"live")
        self.assertEqual((states[1],states[3]),("saved","saved"))
    async def test_logout_removed(self):
        await self.qr()
        self.assertEqual((await self.request("/logout/1",{"confirm":True}))[0],404)
        self.assertEqual((await self.request("/bulk",{"op":"logout","slots":[1],"confirm":True}))[0],409)
        await self.finish()
        self.assertEqual(len(self.b.snapshot()["accounts"]),1)
    async def test_forget_removes_locally_only(self):
        await self.qr()
        path=self.b.folder/"slot-1.session"
        self.assertTrue(path.is_file())
        client=self.b.clients[1]
        self.assertEqual((await self.request("/forget/1",{}))[0],409)
        self.assertEqual(len(self.b.snapshot()["accounts"]),1)
        await self.post("/forget/1",{"confirm":True})
        self.assertFalse(path.exists())
        self.assertFalse(self.b.clients)
        self.assertFalse(client.logged_out,"Forget must never log out of Telegram")
        self.assertEqual(self.b.snapshot()["accounts"],[])
        self.assertEqual(self.b.snapshot()["total"],0)
        self.assertEqual((await self.request("/forget/1",{"confirm":True}))[1],{"ok":True})
        self.assertEqual(self.b.next_free(),1)
    async def test_imported_session_uses_its_own_proxy_first(self):
        # The whole point of pairing: the very first connection of a freshly
        # imported session must already leave through its own proxy, not the
        # home network. Fake records what every client was handed. Opening the
        # proxy socket for real is stubbed out, since no proxy listens here.
        from backend import proxy_tuple
        async def reachable(row):
            return proxy_tuple(row)
        self.b.proxy_connect=reachable
        await self.config()
        await self.request("/proxy",{"do":"import","text":"acc01|socks5://1.2.3.4:1080\n"})
        before=len(Fake.opened)
        await self.post("/import",{"first":True,"total":1,"files":[
            {"name":"acc01.session","content":session_b64(11),
             "proxy":"socks5://1.2.3.4:1080"}]})
        await self.finish()
        used=[c.opts.get("proxy") for c in Fake.opened[before:] if c.opts.get("proxy")]
        self.assertTrue(used,[(c.opts) for c in Fake.opened[before:]])
        self.assertEqual(used[0]["addr"],"1.2.3.4")
        self.assertEqual(self.b.registry.proxy_for(1),1)
    async def test_failed_import_does_not_keep_a_binding(self):
        # A proxy bound for a file that then fails must not stay on the slot, or
        # the next account to take that slot would inherit a strand proxy. A bad
        # file is reported per row, so the request itself still succeeds.
        await self.config()
        await self.request("/proxy",{"do":"import","text":"acc01|socks5://1.2.3.4:1080\n"})
        code,res=await self.request("/import",{"first":True,"total":1,"files":[
            {"name":"acc01.session","content":"bm90IGEgc2Vzc2lvbg==",
             "proxy":"socks5://1.2.3.4:1080"}]})
        self.assertEqual(code,202,res)
        # The files run in the background, so the failure shows in the poll.
        await self.finish()
        self.assertEqual(self.b.import_state()["failed"],1)
        self.assertEqual(self.b.registry.proxy_bindings(),{})
    async def test_import_resolves_the_pairing_index(self):
        # The panel sends the candidate index and the proxy text, never a
        # decrypted password: the server resolves the index itself.
        from backend import proxy_tuple
        async def reachable(row):
            return proxy_tuple(row)
        self.b.proxy_connect=reachable
        await self.config()
        text="acc01|socks5://1.2.3.4:1080\nacc02|socks5://5.6.7.8:1080\n"
        before=len(Fake.opened)
        await self.post("/import",{"first":True,"total":1,"files":[
            {"name":"acc02.session","content":session_b64(12),
             "pick":1,"proxy_text":text}]})
        await self.finish()
        used=[c.opts.get("proxy") for c in Fake.opened[before:] if c.opts.get("proxy")]
        self.assertTrue(used,[c.opts for c in Fake.opened[before:]])
        self.assertEqual(used[0]["addr"],"5.6.7.8")
    async def test_import_session_file(self):
        await self.config()
        self.assertEqual((await self.request("/import",{"name":"bad.session","content":"bm90IGEgc2Vzc2lvbg=="}))[0],409)
        self.assertEqual(self.b.snapshot()["total"],0)
        await self.post("/import",{"name":"accounts.session","content":session_b64(7)})
        await self.finish()
        view=self.b.snapshot()
        self.assertEqual(len(view["accounts"]),1)
        self.assertEqual(view["accounts"][0]["state"],"live")
        self.assertEqual(view["accounts"][0]["name"],"QA Local")
        self.assertTrue((self.b.folder/"slot-1.session").is_file())
        self.assertEqual(len(self.b.clients),1)
        self.assertEqual(self.b.clients[1].path.name,"slot-1.session")
        self.assertNotIn("qrcode",str(view))
    async def test_reimport_uses_the_same_row(self):
        # A "reauth" account is re-imported with the same file. It must refresh
        # its own row, not add a duplicate account under a new slot.
        await self.config()
        await self.post("/import",{"name":"accounts.session","content":session_b64(9)})
        await self.finish()
        await self.post("/stop/1",{})
        with self.b.db:
            self.b.db.execute("UPDATE accounts SET state='reauth' WHERE slot=1")
        await self.post("/import",{"name":"accounts.session","content":session_b64(9)})
        await self.finish()
        view=self.b.snapshot()
        self.assertEqual([r["slot"] for r in view["accounts"]],[1])
        self.assertEqual(view["accounts"][0]["state"],"live")
        self.assertEqual(view["total"],1)
    async def test_reimport_backfills_missing_key_id(self):
        # Rows written before key_id existed still match their file.
        await self.config()
        await self.post("/import",{"name":"accounts.session","content":session_b64(11)})
        await self.finish()
        with self.b.db:
            self.b.db.execute("UPDATE accounts SET key_id='' WHERE slot=1")
        self.b.registry.db.close()
        self.b.registry=backend_module.Registry(self.b.folder)
        self.b.db=self.b.registry.db
        filled=self.b.registry.keyed()
        self.assertEqual(len(filled),1)
        self.assertEqual(list(filled.values())[0],1)
    async def test_import_many_reports_each_bad_file(self):
        await self.config()
        result=(await self.request("/import",{"files":[
            {"name":"good.session","content":session_b64(4)},
            {"name":"broken.session","content":"bm90IGEgc2Vzc2lvbg=="},
            {"name":"second.session","content":session_b64(6)},
        ]}))[1]
        # The reply only queues the files; the rows arrive through the progress
        # endpoint, in the order they were sent.
        self.assertTrue(result["running"])
        self.assertEqual(result["items"],[])
        await self.finish()
        view=self.b.import_state()
        self.assertEqual([("slot" in r) for r in view["items"]],[True,False,True])
        self.assertIn("Tệp không phải phiên",view["items"][1]["error"])
        slots=[r["slot"] for r in self.b.snapshot()["accounts"]]
        self.assertEqual(slots,[1,2])
        counts=self.b.snapshot()["imports"]
        self.assertEqual(counts["ok"],2)
        self.assertEqual(counts["failed"],1)
        self.assertFalse(counts["running"])
        self.assertFalse(view["running"])
        self.assertIn("2 tệp phiên",self.b.snapshot()["note"])
    async def test_import_many_all_bad_keeps_list_untouched(self):
        await self.config()
        code,body=await self.request("/import",{"files":[{"name":"a.session","content":"bm90"}]})
        self.assertEqual(code,202)
        await self.finish()
        view=self.b.snapshot()
        self.assertEqual(view["total"],0)
        self.assertEqual(view["imports"]["failed"],1)
        rows=self.b.import_state()["items"]
        self.assertEqual(rows[0]["name"],"a.session")
        self.assertIn("không phải phiên",rows[0]["error"])
    async def test_import_chunks_accumulate_and_keep_running(self):
        await self.config()
        first=(await self.request("/import",{"files":[{"name":"a.session","content":session_b64(4)}],
                                            "first":True,"total":2,"more":True}))[1]
        self.assertTrue(first["running"])
        self.assertEqual(first["total"],2)
        self.assertTrue(self.b.snapshot()["imports"]["running"])
        # A chunk that does not claim the start must join the run already open.
        second=(await self.request("/import",{"files":[{"name":"b.session","content":"bm90"}],
                                             "more":False}))[1]
        self.assertTrue(second["running"])
        await self.finish()
        state=self.b.import_state()
        self.assertFalse(state["running"])
        self.assertEqual((state["ok"],state["failed"],state["done"],state["total"]),(1,1,2,2))
        self.assertFalse(self.b.snapshot()["imports"]["running"])
    async def test_import_accepts_a_selection_over_200(self):
        # The panel sends a whole selection now: only the slot ceiling caps it.
        await self.config()
        body={"files":[{"name":"x.session","content":"bm90"} for _ in range(201)],"first":True,"total":201}
        code,view=await self.request("/import",body)
        self.assertEqual(code,202,view)
        await self.finish()
        # All 201 files are bad, and each gets its own failure row.
        self.assertEqual(self.b.import_state()["failed"],201)
        self.assertEqual(self.b.snapshot()["imports"]["failed"],201)
    async def test_import_puts_successful_files_in_the_chosen_group(self):
        await self.config()
        gid=self.b.groups_start({"do":"create","name":"ban-hang"})["group"]["id"]
        await self.post("/import",{"files":[{"name":"a.session","content":session_b64(4)}],
                                   "first":True,"total":1,"group":gid})
        await self.finish()
        self.assertEqual(self.b.registry.group_slots(gid),[1])
        self.assertEqual(self.b.snapshot()["groups"][0]["count"],1)

    async def test_import_never_puts_a_failed_file_in_the_group(self):
        await self.config()
        gid=self.b.groups_start({"do":"create","name":"ban-hang"})["group"]["id"]
        await self.post("/import",{"files":[{"name":"broken.session","content":"bm90"}],
                                   "first":True,"total":1,"group":gid})
        await self.finish()
        self.assertEqual(self.b.import_state()["failed"],1)
        self.assertEqual(self.b.registry.group_slots(gid),[])
        self.assertEqual(self.b.snapshot()["groups"][0]["count"],0)

    async def test_import_refuses_a_group_that_is_gone(self):
        gid=self.b.groups_start({"do":"create","name":"ban-hang"})["group"]["id"]
        self.b.groups_start({"do":"remove","id":gid})
        code,body=await self.request("/import",{"files":[
            {"name":"a.session","content":session_b64(4)}],"first":True,"total":1,"group":gid})
        self.assertEqual(code,409,body)
        self.assertIn("Nhóm không còn tồn tại",body["error"])
        self.assertIsNone(self.b.imports)

    async def test_newer_telethon_session_is_downgraded(self):
        await self.config()
        # Telethon schema 8 stores tmp_auth_key and a version of 8. This build reads
        # a 5-tuple, so the file must be rewritten before the client is created.
        import base64
        import sqlite3
        from telethon.crypto import AuthKey
        from telethon.sessions import SQLiteSession
        path=Path(tempfile.mkdtemp())/"v8.session"
        s=SQLiteSession(str(path)); s.set_dc(2,"149.154.167.51",443); s.auth_key=AuthKey(bytes([7])*256); s.save(); s.close()
        with sqlite3.connect(path) as db:
            db.execute("ALTER TABLE sessions ADD COLUMN tmp_auth_key BLOB")
            db.execute("UPDATE version SET version=8")
            db.execute("UPDATE sessions SET tmp_auth_key=NULL")
            db.commit()
        code,view=await self.request("/import",{"files":[{"name":"v8.session",
            "content":base64.b64encode(path.read_bytes()).decode()}],"first":True,"total":1})
        self.assertEqual(code,202)
        await self.finish()
        item=self.b.import_state()["items"][0]
        self.assertNotIn("error",item)
        self.assertEqual(sorted(r["slot"] for r in self.b.snapshot()["accounts"]),[1])
        stored=self.b.folder/f"slot-{item['slot']}.session"
        db=sqlite3.connect(str(stored))
        try:
            columns=[row[1] for row in db.execute("PRAGMA table_info(sessions)")]
            version=db.execute("SELECT version FROM version").fetchone()[0]
        finally:
            db.close()
        self.assertEqual(columns,["dc_id","server_address","port","auth_key","takeout_id"])
        self.assertEqual(version,7)
    async def test_import_total_is_capped_at_1000(self):
        await self.config()
        # A client that declares more than the per-run ceiling is clamped, never
        # trusted. One past the ceiling, so the clamp still has to act.
        body={"files":[{"name":"a.session","content":"bm90"}],"first":True,
              "total":backend_module.MAX_SLOTS+1,"more":True}
        view=(await self.request("/import",body))[1]
        # A panel that overstates its total is clamped to the slot ceiling.
        self.assertEqual(view["total"],backend_module.MAX_SLOTS)
        self.assertEqual(self.b.snapshot()["imports"]["total"],backend_module.MAX_SLOTS)
    async def test_import_cancel_stops_and_reports(self):
        await self.config()
        await self.post("/import",{"files":[{"name":"a.session","content":session_b64(4)}],
                                   "first":True,"total":9,"more":True})
        self.assertTrue(self.b.snapshot()["imports"]["running"])
        # Let the one real file finish, then stop: the eight files that were
        # never reached are what a stop must account for.
        for _ in range(800):
            if self.b.import_state()["done"]>=1:
                break
            await asyncio.sleep(.005)
        await self.post("/import",{"cancel":True})
        view=self.b.snapshot()["imports"]
        self.assertFalse(view["running"])
        self.assertEqual((view["done"],view["total"]),(9,9))
        self.assertEqual(view["ok"],1)
        self.assertEqual(view["failed"],8)
        # The stopped files are counted, and the reason stays in the report.
        self.assertIn("Lượt nhập đã dừng giữa chừng.",
                      [row.get("error") for row in self.b.import_state()["items"]])
        self.assertEqual(self.b.snapshot()["total"],1)
    async def test_import_requires_api_and_never_clobbers(self):
        await self.qr()
        first=self.b.clients[1]
        self.assertEqual((await self.request("/import",{"name":"x.session","content":session_b64(5)}))[0],202)
        await self.finish()
        self.assertTrue(first.connected)
        self.assertEqual(len(self.b.clients),2)
        self.assertEqual(sorted(r["slot"] for r in self.b.snapshot()["accounts"]),[1,2])
    async def test_import_cancel_leaves_nothing(self):
        await self.config()
        await self.post("/import",{"name":"x.session","content":session_b64(3)})
        await self.finish()
        self.assertEqual(len(self.b.snapshot()["accounts"]),1)
        await self.post("/forget/1",{"confirm":True})
        self.assertEqual(self.b.snapshot()["total"],0)
        self.assertFalse(self.b.folder.joinpath("slot-1.session").exists())
    async def test_forget_clears_memberships_and_keeps_empty_groups(self):
        await self.config()
        r=self.b.registry
        slots=list(range(1,133))
        with r.db:
            r.db.executemany("INSERT INTO accounts(slot,name,state) VALUES(?, '', 'saved')",
                             [(n,) for n in slots])
        gid=r.group_create("aaa")
        other=r.group_create("bbb")
        r.group_assign(gid,slots)
        r.group_assign(other,[1,132])
        self.assertEqual([g["count"] for g in r.groups()],[132,2])
        await self.post("/forget/1",{"confirm":True})
        self.assertEqual([g["count"] for g in r.groups()],[131,1])
        await self.post("/bulk",{"op":"forget","slots":slots[1:],"confirm":True})
        self.assertEqual([(g["name"],g["count"]) for g in self.b.snapshot()["groups"]],
                         [("aaa",0),("bbb",0)])
        with r.db:
            r.db.execute("INSERT INTO accounts(slot,name,state) VALUES(1, 'new', 'saved')")
        self.assertEqual(r.select(group=gid),[])
        self.assertEqual(r.group_slots(other),[])

    async def test_reopen_cleans_only_missing_group_members(self):
        r=self.b.registry
        gid=r.group_create("aaa")
        other=r.group_create("keep")
        with r.db:
            r.db.execute("INSERT INTO accounts(slot,name,state) VALUES(133, '', 'saved')")
            r.db.executemany("INSERT INTO group_members(group_id,slot) VALUES(?,?)",
                             [(gid,n) for n in range(1,133)]+[(other,133)])
        r.db.close()
        self.b.registry=backend_module.Registry(self.b.folder)
        self.b.db=self.b.registry.db
        self.assertEqual(self.b.registry.groups(),[{"id":gid,"name":"aaa","count":0},
                                                   {"id":other,"name":"keep","count":1}])
        self.assertEqual(self.b.registry.group_slots(gid),[])
        self.assertEqual(self.b.registry.group_slots(other),[133])

    async def test_forget_bulk_and_running_guard(self):
        await self.config()
        with self.b.db:
            for i in range(1,4):
                self.b.db.execute("INSERT INTO accounts(slot,name,state) VALUES(?, '', 'saved')",(i,))
                (self.home/f"telegram/slot-{i}.session").write_bytes(b"authorized")
        self.assertEqual((await self.request("/bulk",{"op":"forget","slots":[1,2]}))[0],409)
        await self.post("/bulk",{"op":"forget","slots":[1,2],"confirm":True})
        self.assertEqual([r["slot"] for r in self.b.snapshot()["accounts"]],[3])
        self.assertFalse((self.home/"telegram/slot-1.session").exists())
        self.assertFalse((self.home/"telegram/slot-2.session").exists())
        self.assertTrue((self.home/"telegram/slot-3.session").is_file())
        self.assertIn("Đã xoá 2 tài khoản",self.b.snapshot()["note"])
    async def test_phone_otp_2fa(self):
        await self.config()
        await self.post("/login",dict(method="phone"))
        await self.answer("phone","+1 202 555 0199")
        await self.answer("code","99999")
        await self.answer("code","00000")
        await self.answer("password","secret-test")
        await self.finish()
        n,result=await self.request("/accounts")
        self.assertEqual(result["accounts"][0]["name"],"QA Local")
        # No OTP or password may reach the snapshot or the files on disk. The
        # codes are searched as quoted/whole numbers only: a bare digit run also
        # matches plain counters such as max_slots, which says nothing.
        for secret in ("secret-test","12025550199","b"*32,"sample-only"):
            self.assertNotIn(secret,str(result))
            self.assertFalse(any(secret.encode() in p.read_bytes() for p in self.home.rglob("*") if p.is_file() and p.name!="app.cfg"))
        blob=json.dumps(result,ensure_ascii=False)
        for code in ("99999","00000"):
            self.assertNotRegex(blob,r"(?<![0-9])"+code+r"(?![0-9])")
    async def test_phone_errors_are_actionable(self):
        class Denied(Fake):
            async def send_code_request(self,phone):raise errors.ApiIdInvalidError(None)
        await self.config()
        self.b.factory=Denied
        await self.post("/login",dict(method="phone"))
        job=await self.phase("phone")
        self.assertEqual((await self.request("/answer",dict(id=job["id"],nonce=job["prompt"]["nonce"],value="+0912345678")))[0],409)
        self.assertIn("quốc tế",(await self.request("/answer",dict(id=job["id"],nonce=job["prompt"]["nonce"],value="0912")))[1]["error"])
        await self.answer("phone","+84912345678")
        await self.finish()
        self.assertIn("API ID",self.b.notice)
        self.assertIn("my.telegram.org",self.b.notice)
    async def test_client_uses_official_retry_policy(self):
        await self.config()
        await self.post("/login",dict(method="phone"))
        job=await self.phase("phone")
        opts=Fake.opened[-1].opts
        self.assertTrue(opts.get("raise_last_call_error"))
        self.assertGreaterEqual(opts.get("request_retries"),1)
        self.assertGreaterEqual(opts.get("connection_retries"),2)
        await self.post("/answer",dict(id=job["id"],cancel=True))
        await self.finish()
    async def test_held_session_does_not_receive_updates(self):
        # Decrypting Telegram's update stream for a session that is only held
        # open cost ~99% of a CPU core with 25 accounts. A check must therefore
        # keep the client alive without subscribing it to updates.
        await self.config()
        (self.home/"telegram"/"slot-1.session").write_bytes(b"authorized")
        with self.b.db:
            self.b.db.execute("INSERT OR IGNORE INTO accounts(slot,name,state) VALUES(1,'','saved')")
        await self.post("/check/1")
        await self.finish()
        self.assertTrue(self.b.clients[1].connected)
        self.assertIs(self.b.clients[1].opts.get("receive_updates"),False)
        # A QR login still needs updates, so that path must keep them on.
        await self.post("/stop/1");await self.finish()
        await self.post("/login",{"method":"qr"})
        await self.phase("qr")
        self.assertIs(Fake.opened[-1].opts.get("receive_updates"),True)
    async def test_migrate_error_is_explained(self):
        class Migrating(Fake):
            async def send_code_request(self,phone):raise errors.PhoneMigrateError(None,5)
        await self.config()
        self.b.factory=Migrating
        await self.post("/login",dict(method="phone"))
        job=await self.phase("phone")
        await self.answer("phone","+84912345678")
        await self.finish()
        self.assertIn("DC 5",self.b.notice)
    async def test_cancel_and_lock(self):
        await self.config();await self.post("/login",{"method":"qr"})
        j=await self.phase("qr")
        self.assertEqual((await self.request("/login",dict(method="phone")))[0],409)
        await self.post("/answer",dict(id=j["id"],cancel=True))
        await self.finish()
        self.assertFalse(self.b.snapshot()["accounts"])
        self.assertIsNone(self.b.job)
        self.assertFalse((self.home/"telegram/slot-1.session").exists())
    async def test_large_registry_pages_and_search(self):
        await self.config()
        db=self.b.db
        with db:
            for i in range(1,1201):
                db.execute("INSERT INTO accounts(slot,name,username,state,checked) VALUES(?,?,?,?,?)",(i,f"Acc {i}",f"user{i}","saved",0))
        n,result=await self.request("/accounts")
        self.assertEqual(n,200)
        self.assertEqual(result["total"],1200)
        self.assertEqual(len(result["accounts"]),100)
        self.assertEqual(result["counts"]["saved"],1200)
        self.assertEqual(result["accounts"][0]["slot"],1)
        n,result=await self.request("/accounts?offset=1100")
        self.assertEqual(len(result["accounts"]),100)
        self.assertEqual(result["accounts"][0]["slot"],1101)
        n,result=await self.request("/accounts?q=user777")
        self.assertEqual(result["total"],1)
        self.assertEqual(result["accounts"][0]["slot"],777)
        n,result=await self.request("/accounts?q=%231200")
        self.assertEqual(result["accounts"][0]["slot"],1200)
        n,result=await self.request("/accounts?q=zzz")
        self.assertEqual(result["total"],0)
        n,result=await self.request("/accounts?state=live")
        self.assertEqual(result["total"],0)
        self.assertEqual(self.b.next_free(),1201)
        fresh=self.b.snapshot()
        self.assertEqual(fresh["max_slots"],backend_module.MAX_SLOTS)
        self.assertEqual(len(fresh["accounts"]),100)
        # "Chọn theo bộ lọc" must cover every match, not just the hundred on screen.
        n,chosen=await self.request("/select",{"query":"","state":"saved","label":""})
        self.assertEqual(n,202)
        self.assertEqual(len(chosen["slots"]),1200)
        # A selection larger than the old 200 cap still runs as one turn.
        self.assertGreaterEqual(fresh["bulk_limit"],1200)
        n,accepted=await self.request("/bulk",{"op":"check","slots":chosen["slots"][:450]})
        self.assertEqual(n,202,accepted)
        self.assertEqual(self.b.bulk["op"],"check")
        self.assertEqual(len(self.b.bulk["slots"]),450)
        self.b.bulk["running"]=False
        self.b.bulk_task.cancel()

    async def test_attention_filter_combines_states(self):
        db=self.b.db
        with db:
            for slot,state in ((1,"live"),(2,"saved"),(3,"reauth"),(4,"unknown"),(5,"reauth")):
                db.execute("INSERT INTO accounts(slot,name,username,state,checked) VALUES(?,?,?,?,?)",
                           (slot,f"Acc {slot}","",state,0))
        self.assertEqual([r["slot"] for r in self.b.snapshot(state="attention")["accounts"]],[3,4,5])
        self.assertEqual(self.b.snapshot(state="attention")["total"],3)
        self.assertEqual([r["slot"] for r in self.b.snapshot(state="reauth")["accounts"]],[3,5])
        self.assertEqual(self.b.snapshot(state="live")["total"],1)
        self.assertEqual(self.b.snapshot(state="nonsense")["total"],5)
        self.assertEqual(self.b.registry.select(state="attention"),[3,4,5])

    async def test_each_health_verdict_has_its_own_filter(self):
        # The status strip is one button per verdict, so every button must land
        # on exactly the accounts the summary counts. "unknown" is special: the
        # column is either blank (never probed) or the literal word, and the
        # summary adds both.
        db=self.b.db
        verdicts={"ok":2,"limited":3,"spam":4,"restricted":5,"blocked":6,
                  "banned":7,"deleted":8,"revoked":9,"missing":10,"proxy":11,"error":12}
        with db:
            slot=0
            for verdict,count in verdicts.items():
                for _ in range(count):
                    slot+=1
                    db.execute("INSERT INTO accounts(slot,name,username,state,checked,health)"
                               " VALUES(?,?,?,?,?,?)",(slot,f"Acc {slot}","","saved",0,verdict))
            for health in ("","unknown"):
                slot+=1
                db.execute("INSERT INTO accounts(slot,name,username,state,checked,health)"
                           " VALUES(?,?,?,?,?,?)",(slot,f"Acc {slot}","","saved",0,health))
        summary=self.b.registry.health_summary()
        for verdict,count in verdicts.items():
            rows=self.b.snapshot(state="h:"+verdict)
            self.assertEqual(rows["total"],count,verdict)
            self.assertEqual({r["health"] for r in rows["accounts"]},{verdict},verdict)
            self.assertEqual(len(self.b.registry.select(state="h:"+verdict)),count,verdict)
            self.assertEqual(summary[verdict],count,verdict)
        unknown=self.b.snapshot(state="h:unknown")
        self.assertEqual(unknown["total"],summary["unknown"])
        self.assertEqual(unknown["total"],2)
        self.assertEqual(sorted(r["health"] for r in unknown["accounts"]),["","unknown"])
        # A health filter must not swallow a state filter or a search.
        with db:
            db.execute("UPDATE accounts SET label='vip' WHERE health='ok'")
        self.assertEqual(self.b.snapshot(state="h:ok",label="vip")["total"],2)
        self.assertEqual(self.b.snapshot(state="h:ok",query="Acc 2")["total"],1)
    async def test_bulk_actions_and_labels(self):
        await self.config()
        db=self.b.db
        with db:
            for i in range(1,4):
                db.execute("INSERT INTO accounts(slot,name,username,state,checked) VALUES(?,?,?,?,?)",
                           (i,f"Acc {i}",f"user{i}","saved",0))
            for i in range(1,4):
                (self.home/f"telegram/slot-{i}.session").write_bytes(b"authorized")
        await self.post("/label",{"slots":[1,2],"alias":"Nick bán hàng","label":"team-A"})
        result=(await self.request("/accounts?label=team-A"))[1]
        self.assertEqual(result["total"],2)
        self.assertEqual(result["labels"],["team-A"])
        self.assertEqual({r["alias"] for r in result["accounts"]},{"Nick bán hàng"})
        await self.post("/label",{"slots":[1],"alias":"","label":""})
        result=(await self.request("/accounts?q=Nick"))[1]
        self.assertEqual([r["slot"] for r in result["accounts"]],[2])
        self.assertEqual((await self.request("/label",{"slots":[1],"label":"x"*25}))[0],409)
        self.assertEqual((await self.request("/label",{"slots":[],"label":"x"}))[0],409)
        self.assertEqual((await self.request("/bulk",{"op":"logout","slots":[1],"confirm":True}))[0],409)
        self.assertEqual((await self.request("/bulk",{"op":"nope","slots":[1]}))[0],409)
        self.assertEqual((await self.request("/bulk",{"op":"check","slots":[]}))[0],409)
        await self.post("/bulk",{"op":"check","slots":[1,2,3]})
        await self.finish()
        self.assertTrue(all(n in self.b.clients for n in (1,2,3)))
        self.assertFalse(self.b.bulk["running"])
        self.assertEqual(self.b.bulk["done"],3)
        self.assertEqual([r["state"] for r in self.b.snapshot()["accounts"]],["live"]*3)
        await self.post("/bulk",{"op":"stop","slots":[1,2]})
        await self.finish()
        self.assertEqual(sorted(self.b.clients),[3])
        self.assertTrue(all(r["paused"] for r in self.b.snapshot()["accounts"][:2]))

    async def test_proxy_parse_and_pool(self):
        from backend import parse_proxy, parse_proxies
        rows,errors=parse_proxies("socks5://bob:pw@1.2.3.4:1080\n"
                                  "5.6.7.8:8080\n"
                                  "9.9.9.9:3128:ann:secret\n"
                                  "http://10.0.0.1:80\n"
                                  "socks5://bob:pw@1.2.3.4:1080\n"
                                  "not a proxy\n"
                                  "ftp://11.0.0.1:21\n")
        self.assertEqual([r[:3] for r in rows],[("socks5","1.2.3.4",1080),("socks5","5.6.7.8",8080),
                                                ("socks5","9.9.9.9",3128),("http","10.0.0.1",80)])
        # Fields 4-6 are the user, the password and the optional name a line
        # may carry; none of these lines carry a name.
        self.assertEqual(rows[0][3:6],("bob","pw",""))
        self.assertEqual(rows[2][3:6],("ann","secret",""))
        self.assertEqual(rows[1][3:6],("","",""))
        # The seventh field is the shape the line was written in, so an export
        # can hand the file back the way it arrived.
        self.assertEqual(rows[0][6],"url")
        self.assertEqual(rows[2][6],"bare")
        self.assertEqual(len(errors),2)
        self.assertIsNone(parse_proxy(""))
        self.assertIsNone(parse_proxy("1.2.3.4:70000"))
        # IPv6 sits in brackets so the port stays unambiguous.
        self.assertEqual(parse_proxy("[2001:db8::1]:1080")[:3],("socks5","2001:db8::1",1080))

    async def test_account_row_names_its_proxy(self):
        # A saved account has to say which proxy it will use, otherwise the
        # pairing is invisible after the import dialog closes.
        await self.config()
        await self.request("/proxy",{"do":"import","text":"socks5://1.2.3.4:1080\n"})
        self.b.db.execute("INSERT INTO accounts(slot,name,state) VALUES(1,'Saved','saved')")
        self.b.db.commit()
        pid=self.b.registry.proxy_rows()[0]["id"]
        self.b.registry.proxy_bind(1,pid)
        row=self.b.snapshot()["accounts"][0]
        self.assertEqual(row["proxy"],"socks5://1.2.3.4:1080")
    async def test_reimport_repairs_the_password_of_a_known_proxy(self):
        # A Windows reset drops every DPAPI key, so every proxy keeps a blob the
        # machine can no longer open. The account then connects with an empty
        # password and the proxy answers "No acceptable authentication methods
        # were offered" -- an error that names authentication while the real
        # fault is the missing key. Re-importing proxy.txt must rewrite that
        # secret in place, keeping the id and the account bound to it.
        await self.config()
        line="socks5://alice:first@1.2.3.4:1080"
        await self.request("/proxy",{"do":"import","text":line+"\n"})
        pid=self.b.registry.proxy_rows()[0]["id"]
        self.b.registry.proxy_bind(7,pid)
        # A password this machine wrote is readable, so nothing is "lost" yet.
        self.assertFalse(self.b.registry.secrets_lost())
        # Simulate the blob left behind by another Windows profile: unreadable.
        self.b.db.execute("UPDATE proxies SET secret=? WHERE id=?",
                          ("AQAAANCMnd8BFdERjHoAwE/Cl+sBAAAA",pid))
        self.b.db.commit()
        self.b.registry._memo.clear()
        from backend import _proxy_lost
        self.assertTrue(_proxy_lost(self.b.registry.proxy_rows()[0]))
        self.assertTrue(self.b.registry.secrets_lost())
        # The same address with its password again is a repair, not a duplicate.
        fresh=line.replace("first","second")
        code,res=await self.request("/proxy",{"do":"import","text":fresh+"\n"})
        self.assertEqual(code,202,res)
        self.assertEqual(res["added"],0)
        self.assertEqual(res["repaired"],1)
        self.assertEqual(res["duplicate"],0)
        rows=self.b.registry.proxy_rows()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["id"],pid)
        self.assertEqual(self.b.registry.proxy_for(7),pid)
        from backend import _proxy_secret
        self.assertEqual(_proxy_secret(rows[0]),"second")
        self.b.registry._memo.clear()
        self.assertFalse(self.b.registry.secrets_lost())
        # Importing the very same text again is a real duplicate: nothing to do.
        code,again=await self.request("/proxy",{"do":"import","text":fresh+"\n"})
        self.assertEqual((again["added"],again["repaired"]), (0,0))
        self.assertEqual(again["duplicate"],1)

    async def test_repaired_password_clears_verdicts_it_caused(self):
        # Every proxy marked "chết" was judged without its password, and every
        # account parked in "proxy" was waiting for exactly this repair. Both
        # verdicts must go when the file brings the password back, or the pool
        # stays dead forever and the accounts never get re-checked.
        await self.config()
        lines="\n".join(f"socks5://u:p{i}@10.0.0.{i}:1080" for i in range(1,4))+"\n"
        await self.request("/proxy",{"do":"import","text":lines})
        for row in self.b.registry.proxy_rows():
            self.b.registry.proxy_state(row["id"],"dead","Sai tài khoản hoặc mật khẩu.")
        with self.b.db:
            self.b.db.execute("INSERT INTO accounts(slot,name,state,health,health_note)"
                              " VALUES(1,'A','saved','proxy','Proxy chết.')")
            self.b.db.execute("INSERT INTO accounts(slot,name,state,health,health_note)"
                              " VALUES(2,'B','saved','ok','')")
        self.b.registry._memo.clear()
        self.assertEqual(self.b.registry.health_summary()["proxy"],1)
        # Repair by re-importing with new passwords for the same addresses.
        repaired=lines.replace("@10.0.0.1:1080","@10.0.0.1:1080").replace("p1@","p9@")
        code,res=await self.request("/proxy",{"do":"import","text":repaired})
        self.assertEqual(res["repaired"],1,res)
        self.b.registry._memo.clear()
        self.assertEqual([r["state"] for r in self.b.registry.proxy_rows()],[""]*3)
        self.assertEqual(self.b.registry.health_summary()["proxy"],0)
        # Only the proxy verdict is cleared: a healthy account keeps its result.
        self.assertEqual(self.b.registry.health_summary()["ok"],1)

    async def test_shared_proxy_carries_many_accounts_evenly(self):
        # One proxy serving four or five accounts is normal and there is no cap.
        # What must hold is the spread: an unbound account takes whichever proxy
        # carries the fewest, so ten accounts over three proxies come out 4/3/3
        # instead of piling six onto the last one in the list.
        await self.config()
        lines="\n".join(f"socks5://1.2.3.{i}:1080" for i in range(1,4))+"\n"
        await self.request("/proxy",{"do":"import","text":lines})
        ids=[row["id"] for row in self.b.registry.proxy_rows()]
        for row in self.b.registry.proxy_rows():
            self.b.registry.proxy_state(row["id"],"alive")
        self.b.registry._memo.clear()
        for slot in range(1,11):
            self.b.proxy_pick(slot)
        counts={}
        for pid in self.b.registry.proxy_bindings().values():
            counts[pid]=counts.get(pid,0)+1
        self.assertEqual(sorted(counts.values()),[3,3,4])
        self.assertEqual(len(counts),3)
        # A bound account keeps its proxy: no hop between exit IPs per run.
        first=self.b.registry.proxy_for(1)
        for _ in range(5):
            self.assertEqual(self.b.proxy_pick(1)["id"],first)
        # No proxy cap: a pool of one has to carry the whole selection.
        self.b.registry.proxy_release_all()
        self.b.db.execute("DELETE FROM proxies WHERE id<>?",(ids[0],))
        self.b.db.commit()
        self.b.registry._memo.clear()
        for slot in range(1,26):
            self.assertEqual(self.b.proxy_pick(slot)["id"],ids[0])

    async def test_unbound_account_reports_no_proxy(self):
        # The panel prints "Mạng nhà" for an empty label, so an empty string is
        # the contract; it must not be None or a missing key.
        await self.config()
        self.b.db.execute("INSERT INTO accounts(slot,name,state) VALUES(1,'Saved','saved')")
        self.b.db.commit()
        row=self.b.snapshot()["accounts"][0]
        self.assertIn("proxy",row)
        self.assertEqual(row["proxy"],"")
    async def test_plan_pairs_sessions_with_named_proxies(self):
        # The pairing table has to show, before anything is imported, which proxy
        # each session file will use. It only computes; nothing is stored.
        await self.config()
        code,res=await self.request("/proxy",{"do":"plan",
            "files":["acc01.session","acc02.session","zzz.session"],
            "proxy_text":"acc01|socks5://1.2.3.4:1080\nacc02|socks5://5.6.7.8:1080\n"})
        self.assertEqual(code,202,res)
        pairs={i["name"]:i for i in res["items"]}
        self.assertEqual(pairs["acc01"]["how"],"name")
        self.assertEqual(pairs["acc01"]["proxy"],"socks5://1.2.3.4:1080")
        self.assertEqual(pairs["acc02"]["proxy"],"socks5://5.6.7.8:1080")
        self.assertEqual(pairs["zzz"]["how"],"none")
        self.assertIsNone(pairs["zzz"]["proxy"])
        self.assertTrue(pairs["zzz"]["reason"])
        # A plan never writes to the pool.
        self.assertEqual(self.b.registry.proxy_count(),{})
    async def test_plan_falls_back_to_order_when_no_names(self):
        # A plain proxy.txt with no names still pairs by position, and says so.
        await self.config()
        code,res=await self.request("/proxy",{"do":"plan",
            "files":["a.session","b.session","c.session"],
            "proxy_text":"socks5://1.1.1.1:1080\nsocks5://2.2.2.2:1080\n"})
        self.assertEqual(code,202,res)
        self.assertEqual([i["how"] for i in res["items"]],["order","order","none"])
        self.assertEqual(res["items"][1]["proxy"],"socks5://2.2.2.2:1080")
    async def test_plan_warns_when_two_files_want_one_proxy(self):
        # Two files that resolve to the same name would fight over one proxy;
        # the table must say so instead of quietly binding one of them.
        await self.config()
        code,res=await self.request("/proxy",{"do":"plan",
            "files":["acc01.session","acc01.session.bak"],
            "proxy_text":"acc01|socks5://1.2.3.4:1080\n"})
        self.assertEqual(code,202,res)
        self.assertEqual(res["items"][0]["how"],"name")
        self.assertEqual(res["items"][1]["how"],"duplicate")
        self.assertIn("acc01",res["items"][1]["reason"])
    async def test_proxy_import_check_and_current_selection(self):
        import backend as mod
        seen=[]
        async def fake_live(row,password,timeout=mod.PROXY_TIMEOUT):
            seen.append(row["host"])
            if row["host"]=="5.6.7.8":
                raise ValueError("Proxy từ chối kết nối.")
            # The region rides with the result: the trace body carries loc=VN.
            return (300 if password else 4000), "203.0.113.9", "VN"
        original=mod._proxy_live
        mod._proxy_live=fake_live
        try:
            code,res=await self.request("/proxy",{"do":"import",
                "text":"socks5://u:s3cretpw@1.2.3.4:1080\n5.6.7.8:8080\n1.2.3.4:1080\nbogus\n"})
            self.assertEqual(code,202,res)
            self.assertEqual(res["added"],3)
            self.assertEqual(res["duplicate"],0)
            self.assertEqual(res["error_count"],1)
            await self.post("/proxy",{"do":"check"})
            for _ in range(200):
                job=self.b.snapshot()["proxy"]["job"]
                if job and not job["running"]:
                    break
                await asyncio.sleep(.01)
            else:
                self.fail(self.b.snapshot()["proxy"])
        finally:
            mod._proxy_live=original
        self.assertEqual(sorted(seen),["1.2.3.4","1.2.3.4","5.6.7.8"])
        pool=self.b.snapshot()["proxy"]
        self.assertEqual(pool["alive"],2)
        self.assertEqual(pool["dead"],1)
        listed=(await self.request("/proxy",{"do":"list"}))[1]["items"]
        self.assertEqual([it["state"] for it in listed],["alive","dead","slow"])
        self.assertTrue(all(it["label"].startswith(("socks5://","http://")) for it in listed))
        # The password is never sent to the screen, in clear or as a cipher.
        self.assertNotIn("s3cretpw",json.dumps(listed))
        self.assertNotIn("secret",json.dumps(listed).lower())
        # Stored with DPAPI and decrypted back into the Telethon dict.
        from backend import proxy_tuple
        first=[r for r in self.b.registry.proxy_rows() if r["host"]=="1.2.3.4"][0]
        self.assertNotEqual(first["secret"],"s3cretpw")
        self.assertEqual(proxy_tuple(first),
                         {"proxy_type":"socks5","addr":"1.2.3.4","port":1080,
                          "username":"u","password":"s3cretpw","rdns":True})
        # An assigned proxy is picked first and excludes proxies already bound.
        with self.b.db:
            self.b.db.execute("INSERT INTO accounts(slot,name,username,state,checked) VALUES(1,'A','a','saved',0)")
        self.assertGreater(self.b.proxy_assign({"slots":[1]}),0)
        bound=self.b.registry.proxy_for(1)
        self.assertTrue(bound)
        self.assertEqual(self.b.proxy_pick(1)["id"],bound)
        second=self.b.proxy_pick(2)
        self.assertNotEqual(second["id"],bound)
        self.assertEqual(self.b.registry.proxy_for(2),second["id"])

    async def test_proxy_list_filters_pages_and_exports(self):
        # Fifty thousand rows cannot travel to the panel, so the filter and the
        # page are decided here. The list must say how many rows matched, not how
        # many it sent, or the pager shows the wrong count.
        import backend as mod
        lines="".join(f"socks5://u:p{i}@10.0.0.{i}:1080\n" for i in range(1,6))
        await self.request("/proxy",{"do":"import","text":lines})
        rows=self.b.registry.proxy_rows()
        self.assertEqual(len(rows),5)
        for row in rows:
            if row["host"] in ("10.0.0.1","10.0.0.2"):
                self.b.registry.proxy_state_many([(row["id"],"alive","",300,"203.0.113.1","vn")])
            elif row["host"]=="10.0.0.3":
                self.b.registry.proxy_state_many([(row["id"],"slow","",4000,"203.0.113.2","US")])
            elif row["host"]=="10.0.0.4":
                self.b.registry.proxy_state(row["id"],"dead","Proxy từ chối kết nối.")
        code,all_rows=await self.request("/proxy",{"do":"list"})
        self.assertEqual(code,202)
        self.assertEqual(all_rows["total"],5)
        self.assertEqual(len(all_rows["items"]),5)
        self.assertEqual(all_rows["limit"],mod.PROXY_PAGE)
        # A page is a window on the filter, not on the pool.
        _,page=await self.request("/proxy",{"do":"list","offset":1})
        self.assertEqual(page["total"],5)
        self.assertEqual(page["offset"],1)
        self.assertEqual([it["host"] if "host" in it else it["label"].split("://")[1].split(":")[0]
                          for it in page["items"]],
                         ["10.0.0.2","10.0.0.3","10.0.0.4","10.0.0.5"])
        # "Sống" is both working groups: the counts strip counts a slow proxy as
        # alive, so the filter must land on the same rows the number counts.
        _,alive=await self.request("/proxy",{"do":"list","state":"alive"})
        self.assertEqual(alive["total"],3)
        self.assertEqual({it["state"] for it in alive["items"]},{"alive","slow"})
        _,slow=await self.request("/proxy",{"do":"list","state":"slow"})
        self.assertEqual([it["state"] for it in slow["items"]],["slow"])
        _,vn=await self.request("/proxy",{"do":"list","country":"vn"})
        self.assertEqual(vn["total"],2)
        self.assertEqual(vn["regions"],{"US":1,"VN":2})
        _,search=await self.request("/proxy",{"do":"list","q":"10.0.0.3"})
        self.assertEqual(search["total"],1)
        _,nothing=await self.request("/proxy",{"do":"list","q":"no-such-host"})
        self.assertEqual((nothing["total"],nothing["items"]),(0,[]))
        # The region is shown per proxy so a row can be read without a guess.
        self.assertEqual({it["country"] for it in alive["items"]},{"VN","US"})
        # Export writes a file that can be imported again, so the password is in
        # the clear and the address keeps its scheme.
        code,text=await self.request("/proxy",{"do":"export"})
        self.assertEqual(code,200)
        body=text.decode()
        self.assertEqual(len([line for line in body.splitlines() if line]),5)
        self.assertIn("socks5://u:p1@10.0.0.1:1080",body)
        self.assertTrue(body.endswith("\n"))
        code,text=await self.request("/proxy",{"do":"export","state":"alive"})
        body=text.decode()
        self.assertEqual(sorted(body.split()),
                         ["socks5://u:p1@10.0.0.1:1080","socks5://u:p2@10.0.0.2:1080",
                          "socks5://u:p3@10.0.0.3:1080"])
        code,text=await self.request("/proxy",{"do":"export","q":"10.0.0.4"})
        self.assertEqual(text.decode().strip(),"socks5://u:p4@10.0.0.4:1080")
        # A download the browser can name, so the user does not get "download".
        code,_=await self.request("/proxy",{"do":"export","state":"dead"})
        self.assertIn(b"attachment; filename=",self.last_headers)

    async def test_pool_gives_each_account_its_own_proxy(self):
        # Unchecked proxies still rotate: two accounts never share one while a
        # spare exists, so a batch login does not funnel everything through one IP.
        await self.request("/proxy",{"do":"import",
                                     "text":"socks5://1.1.1.1:1080\nsocks5://2.2.2.2:1080\nsocks5://3.3.3.3:1080\n"})
        with self.b.db:
            for i in (1,2,3):
                self.b.db.execute("INSERT INTO accounts(slot,name,username,state,checked) VALUES(?,?,'','saved',0)",
                                  (i,f"Acc {i}"))
        picked=[self.b.proxy_pick(i) for i in (1,2,3)]
        self.assertEqual(len({row["id"] for row in picked}),3)
        self.assertEqual({row["host"] for row in picked},{"1.1.1.1","2.2.2.2","3.3.3.3"})
        # Asking again for the same account returns the same proxy, not a new one.
        self.assertEqual(self.b.proxy_pick(2)["id"],picked[1]["id"])
        # Once every proxy is taken, a fourth account shares instead of failing.
        self.assertIsNotNone(self.b.proxy_pick(4))

    async def test_dead_proxy_pool_warns_then_uses_home_network(self):
        # "Proxy (nếu có)": a dead pool must not lock the account out, but the
        # warning names the proxy so the pool can be fixed. "Mạng nhà" is how a
        # user forbids proxies entirely.
        async def no_proxy(row):
            raise OSError("connection refused")
        original=self.b.proxy_connect
        self.b.proxy_connect=no_proxy
        try:
            await self.request("/proxy",{"do":"import","text":"socks5://1.2.3.4:1080\n5.6.7.8:8080\n"})
            await self.request("/proxy",{"do":"list"})
            self.assertEqual(self.b.registry.proxy_count(),{"":2})
            # Slot 1 must exist for a health note to land somewhere.
            self.b.registry.save(1,SimpleNamespace(first_name="Một",last_name="",username="mot"))
            self.assertIsNone(await self.b.proxy_for_run(1))
            self.assertEqual(self.b.registry.proxy_count(),{"dead":2})
            self.assertIn("không kết nối được",self.b.notice)
            # The failure is a proxy failure, kept apart from generic check
            # errors so the panel can count it and filter straight to it.
            page=self.b.snapshot()
            self.assertEqual(page["health_counts"].get("proxy"),1)
            self.assertEqual(page["health_counts"].get("error"),0)
            filtered=await self.request("/accounts?state=proxy&limit=100")
            self.assertEqual([r["slot"] for r in filtered[1]["accounts"]],[1])
            # A direct login still works: the account is not locked out.
            await self.config()
            await self.post("/login",{"method":"qr"})
            job=await self.phase("qr")
            self.assertGreater(len(job["prompt"]["matrix"]),25)
            self.assertNotIn("proxy",Fake.opened[-1].opts)
            Fake.opened[-1].wait.set()
            await self.finish()
        finally:
            self.b.proxy_connect=original

    async def test_home_network_mode_never_uses_a_proxy(self):
        proxy={"proxy_type":"socks5","addr":"1.2.3.4","port":1080,
               "username":"u","password":"p","rdns":True}
        async def good(row):
            return proxy
        original=self.b.proxy_connect
        self.b.proxy_connect=good
        try:
            await self.request("/proxy",{"do":"import","text":"socks5://1.2.3.4:1080\n"})
            await self.request("/proxy",{"do":"mode","value":"direct"})
            self.assertIsNone(await self.b.proxy_for_run(1))
            self.assertEqual(self.b.snapshot()["proxy"]["mode"],"direct")
            await self.config()
            await self.post("/login",{"method":"qr"})
            await self.phase("qr")
            self.assertNotIn("proxy",Fake.opened[-1].opts)
            Fake.opened[-1].wait.set()
            await self.finish()
        finally:
            self.b.proxy_connect=original

    async def test_proxy_mode_survives_restart(self):
        await self.request("/proxy",{"do":"mode","value":"direct"})
        await self.ctrl.close()
        await self.start()
        self.assertEqual(self.b.proxy_mode(),"direct")
        await self.request("/proxy",{"do":"mode","value":"shared"})
        self.assertEqual(self.b.proxy_mode(),"shared")
        with self.assertRaises(Problem):
            self.b.proxy_set_mode("elsewhere")

    async def test_proxy_is_used_before_login(self):
        proxy={"proxy_type":"socks5","addr":"1.2.3.4","port":1080,
               "username":"u","password":"p","rdns":True}
        async def fake_connect(row):
            return proxy
        self.b.proxy_for_run=fake_connect
        await self.config()
        await self.post("/login",{"method":"qr"})
        job=await self.phase("qr")
        self.assertGreater(len(job["prompt"]["matrix"]),25)
        self.assertEqual(Fake.opened[-1].opts.get("proxy"),proxy)
        Fake.opened[-1].wait.set()
        await self.finish()
        self.assertIn(1,self.b.clients)

    async def test_health_failure_is_recorded_not_swallowed(self):
        # A probe that dies unexpectedly must leave a verdict, otherwise the row
        # keeps looking unchecked and the user assumes the check never ran.
        await self.config()
        db=self.b.db
        (self.home/"telegram/slot-1.session").write_bytes(b"authorized")
        with db:
            db.execute("INSERT INTO accounts(slot,name,username,state,checked) VALUES(1,'A','a','saved',0)")
        original=self.b._probe_once
        async def boom(n,path,creds,attempts):
            raise RuntimeError("synthetic failure")
        self.b._probe_once=boom
        try:
            await self.post("/bulk",{"op":"health","slots":[1]})
            await self.finish()
        finally:
            self.b._probe_once=original
        row=[r for r in self.b.snapshot(limit=10)["accounts"] if r["slot"]==1][0]
        self.assertEqual(row["health"],"error")
        self.assertIn("synthetic failure",row["health_note"])
        self.assertEqual(self.b.bulk["done"],1)
        self.assertFalse(self.b.bulk["running"])

    async def test_health_check_marks_spam_and_failures(self):
        await self.config()
        # Each slot gets a distinct auth key so the probe's private copy can be
        # identified even though it lives in a temporary folder.
        import base64, sqlite3
        for i in range(1,5):
            (self.home/f"telegram/slot-{i}.session").write_bytes(base64.b64decode(session_b64(i)))
        with self.b.db:
            for i in range(1,5):
                self.b.db.execute("INSERT INTO accounts(slot,name,username,state,checked) VALUES(?,?,?,?,?)",
                                  (i,f"Acc {i}",f"user{i}","saved",0))
        def slot_of(client):
            db=sqlite3.connect(str(client.path))
            try: data=db.execute("SELECT auth_key FROM sessions").fetchone()[0]
            finally: db.close()
            return data[0]
        original=Fake.get_me
        async def routed(client):
            n=slot_of(client)
            if n==2:raise errors.FloodWaitError(None,600)
            if n==3:raise errors.PeerFloodError(None)
            if n==4:raise errors.AuthKeyUnregisteredError(None)
            return await original(client)
        Fake.get_me=routed
        try:
            await self.post("/bulk",{"op":"health","slots":[1,2,3,4]})
            await self.finish()
        finally:
            Fake.get_me=original
        rows={r["slot"]:r for r in self.b.snapshot(limit=10)["accounts"]}
        self.assertEqual(rows[1]["health"],"ok")
        self.assertEqual(rows[2]["health"],"limited")
        self.assertGreater(rows[2]["health_until"],0)
        self.assertEqual(rows[3]["health"],"spam")
        self.assertEqual(rows[4]["health"],"revoked")
        self.assertEqual(rows[4]["state"],"reauth")
        # Probing is read-only: no account is left connected.
        self.assertEqual(self.b.clients,{})
        self.assertEqual(self.b.snapshot()["health_counts"]["spam"],1)
        dead=self.b.snapshot(state="dead")["accounts"]
        self.assertEqual(sorted(r["slot"] for r in dead),[4])
        # The spam filter also surfaces flood-waited accounts, since both are limits.
        self.assertEqual(sorted(r["slot"] for r in self.b.snapshot(state="spam")["accounts"]),[2,3])
    async def test_spambot_reply_decides_spam(self):
        await self.config()
        import base64, sqlite3
        (self.home/"telegram/slot-1.session").write_bytes(base64.b64decode(session_b64(1)))
        with self.b.db:
            self.b.db.execute("INSERT INTO accounts(slot,name,username,state,checked) VALUES(?,?,?,?,?)",
                              (1,"Acc 1","user1","saved",0))
        original=Fake.spambot_reply
        try:
            # A silent spam block: no public flag, only @SpamBot knows about it.
            Fake.spambot_reply=("I'm very sorry that you had to contact me. Unfortunately, some "
                                "Telegram features are unavailable for your account right now.")
            await self.post("/bulk",{"op":"health","slots":[1]})
            await self.finish()
            row=self.b.snapshot()["accounts"][0]
            self.assertEqual(row["health"],"limited")
            self.assertEqual(row["health_note"],"Tạm khoá: bị hạn chế gửi tin.")
            # The clean answer puts it back to ok and clears the reason.
            Fake.spambot_reply=original
            await self.post("/bulk",{"op":"health","slots":[1]})
            await self.finish()
            row=self.b.snapshot()["accounts"][0]
            self.assertEqual(row["health"],"ok")
            self.assertEqual(row["health_note"],"")
        finally:
            Fake.spambot_reply=original
    async def test_blocked_account_is_a_short_temporary_hold(self):
        # Telegram answers "Your account was blocked for violations of the
        # Telegram Terms of Service based on user reports..." — the panel must
        # show a short temporary-hold label, not that whole English paragraph.
        await self.config()
        import base64
        (self.home/"telegram/slot-1.session").write_bytes(base64.b64decode(session_b64(1)))
        with self.b.db:
            self.b.db.execute("INSERT INTO accounts(slot,name,username,state,checked) VALUES(?,?,?,?,?)",
                              (1,"Acc 1","user1","saved",0))
        original=Fake.spambot_reply
        try:
            Fake.spambot_reply=("Your account was blocked for violations of the Telegram Terms of "
                                "Service based on user reports confirmed by our moderators.")
            await self.post("/bulk",{"op":"health","slots":[1]})
            await self.finish()
            row=self.b.snapshot()["accounts"][0]
            self.assertEqual(row["health"],"blocked")
            self.assertEqual(row["health_note"],"Tạm khoá do vi phạm điều khoản Telegram.")
            self.assertEqual(self.b.snapshot()["health_counts"]["blocked"],1)
            # The temporary hold is listed with the spam limits, not the dead ones.
            self.assertEqual([r["slot"] for r in self.b.snapshot(state="spam")["accounts"]],[1])
            self.assertEqual(self.b.snapshot(state="dead")["accounts"],[])
        finally:
            Fake.spambot_reply=original
    async def test_spam_check_asks_several_accounts_at_once(self):
        # The whole point of ticking twenty accounts is that they are checked
        # together. Asking @SpamBot one account at a time made a batch as slow as
        # twenty separate clicks, so a slow reply must still overlap.
        await self.config()
        import base64
        slots=list(range(1,21))
        for i in slots:
            (self.home/f"telegram/slot-{i}.session").write_bytes(base64.b64decode(session_b64(i)))
        with self.b.db:
            for i in slots:
                self.b.db.execute("INSERT INTO accounts(slot,name,username,state,checked) VALUES(?,?,?,?,?)",
                                  (i,f"Acc {i}",f"user{i}","saved",0))
        Fake.active=0;Fake.peak=0;Fake.spambot_delay=0.25
        try:
            await self.post("/bulk",{"op":"health","slots":slots})
            await self.finish()
        finally:
            Fake.spambot_delay=0
        rows=self.b.snapshot(limit=50)["accounts"]
        self.assertEqual(len(rows),20)
        self.assertTrue(all(r["health"]=="ok" for r in rows),[r["health"] for r in rows])
        # Serial checking would peak at one; a batch of twenty must overlap.
        self.assertGreaterEqual(Fake.peak,10)
    async def test_named_proxy_lines_keep_their_name(self):
        # A proxy.txt may label each line with a name so a session file can be
        # paired with it: "acc01|socks5://host:port". The name is split off
        # before the URL, never out of the middle of a password.
        from backend import parse_proxies
        rows,errors=parse_proxies(
            "acc01|socks5://1.2.3.4:1080\n"
            "@user02|socks5://me:pa:ss@5.6.7.8:1080\n"
            "socks5://9.9.9.9:1080\n")
        self.assertEqual(errors,[])
        self.assertEqual([r[5] for r in rows],["acc01","@user02",""])
        self.assertEqual(rows[1][4],"pa:ss")
        self.assertEqual(rows[1][1],"5.6.7.8")
        self.assertEqual(rows[0][1],"1.2.3.4")
    async def test_proxy_names_survive_import(self):
        # The name has to reach the pool, otherwise a pairing table could never
        # find the proxy it just showed the user.
        await self.config()
        code,res=await self.request("/proxy",{"do":"import","text":"acc01|socks5://1.2.3.4:1080\n"})
        self.assertEqual(code,202,res)
        self.assertEqual(res["added"],1)
        rows={r["name"]:r for r in self.b.registry.proxy_rows()}
        self.assertIn("acc01",rows)
        self.assertEqual(rows["acc01"]["host"],"1.2.3.4")
    async def test_old_private_config(self):
        await self.ctrl.close()
        folder=self.home/"telegram"
        (folder/"config-2").mkdir()
        atomic(folder/"config-2/app.cfg",b"3456 "+b"a"*32)
        (folder/"slot-2.session").write_bytes(b"authorized")
        (folder/"accounts.sqlite").unlink()
        await self.start()
        # Nothing opens by itself now; connect the account explicitly.
        await self.post("/check/2")
        await self.finish()
        self.assertEqual(self.b.clients[2].creds,(3456,"a"*32))
        self.assertEqual(self.b.config,(3456,"a"*32))
    async def test_isolation(self):
        for patch in [{"x-dexter":""},{"origin":"https://example.org"},{"sec-fetch-site":"cross-site"},{"host":"example.org"},{"origin":WEB_ORIGIN}]:
            self.assertEqual((await self.request("/configure",{},dict(self.auth,**patch)))[0],403)
        self.assertEqual((await self.request("/accounts",headers={"host":self.ctrl.host}))[0],403)
        self.assertEqual((await self.request("/"))[0],403)
        self.assertEqual((await self.request("/desktop/panel"))[0],403)
        header={"host":self.ctrl.host,"sec-fetch-dest":"iframe","sec-fetch-site":"cross-site"}
        code,html=await self.request("/desktop/panel",headers=header)
        self.assertEqual(code,200)
        self.assertNotIn(self.ctrl.token.encode(),html)
        self.assertIn(b'id="tgPhone"',html)
        self.assertFalse(self.pages)

    async def test_website_can_only_probe_readiness(self):
        web={"origin":WEB_ORIGIN,"host":self.ctrl.host,"sec-fetch-site":"cross-site"}
        await self.config()
        self.assertEqual(await self.request("/desktop/ready",headers=web),(200,{"embedded":True}))
        self.assertEqual((await self.request("/desktop/ready",headers=dict(web,origin="https://example.org")))[0],403)
        for path in ("/desktop/settings","/desktop/start/qr/"+"a"*32,"/configure","/claim","/answer"):
            self.assertEqual((await self.request(path,{},web))[0],403)
        self.assertEqual((await self.request("/accounts",headers=web))[0],403)
        self.assertFalse(self.pages)
        self.assertIsNone(self.b.job)

    async def test_logs_route_requires_dashboard_origin(self):
        # The web page reads the log without a token, so the origin is the whole
        # guard: another page must not be able to read this machine's log.
        web={"origin":WEB_ORIGIN,"host":self.ctrl.host,"sec-fetch-site":"cross-site"}
        self.b.log_event("forward","Bắt đầu cụm #1.")
        for patch in [{"origin":"https://example.org"},{},
                      {"origin":"https://dexter-auto.finnhr.workers.dev.evil.test"}]:
            h=dict(web)
            h.pop("origin",None)
            h.update(patch)
            self.assertEqual((await self.request("/desktop/logs",headers=h))[0],403)
        self.assertEqual((await self.request("/desktop/logs",headers=dict(web,host="example.org")))[0],403)
        code,body=await self.request("/desktop/logs",headers=web)
        self.assertEqual(code,200)
        messages=[e["message"] for e in body["events"]]
        self.assertIn("Bắt đầu cụm #1.",messages)
        self.assertGreaterEqual(body["events"][0]["id"],body["events"][-1]["id"])
        self.assertIn(f"Access-Control-Allow-Origin: {WEB_ORIGIN}".encode(),self.last_headers)
        self.assertIn(b"Vary: Origin",self.last_headers)
        self.assertIn(b"Access-Control-Allow-Private-Network: true",self.last_headers)

    async def test_logs_route_filter_and_preflight(self):
        web={"origin":WEB_ORIGIN,"host":self.ctrl.host,"sec-fetch-site":"cross-site"}
        self.b.log_event("proxy","Đã kiểm tra 1 proxy: 1 sống, 0 chết.")
        self.b.log_event("forward","Đã dừng cụm #1.")
        code,body=await self.request("/desktop/logs?area=proxy&limit=5",headers=web)
        self.assertEqual(code,200)
        self.assertTrue(body["events"])
        self.assertTrue(all(e["area"]=="proxy" for e in body["events"]))
        # A stale page may ask for something silly; the answer stays a log.
        code,body=await self.request("/desktop/logs?area=&limit=abc",headers=web)
        self.assertEqual(code,200)
        self.assertTrue(body["events"])
        opt={"origin":WEB_ORIGIN,"host":self.ctrl.host,"sec-fetch-site":"cross-site",
             "access-control-request-method":"POST"}
        code,body=await self.request("/desktop/logs",headers=opt,method="OPTIONS")
        self.assertEqual(code,204)
        self.assertIn(b"GET",self.last_headers)
        self.assertIn(b"POST",self.last_headers)
        self.assertIn(b"Content-Type",self.last_headers)
        self.assertIn(f"Access-Control-Allow-Origin: {WEB_ORIGIN}".encode(),self.last_headers)

    async def test_logs_clear_post(self):
        web={"origin":WEB_ORIGIN,"host":self.ctrl.host,"sec-fetch-site":"cross-site",
             "content-type":"application/json"}
        self.b.log_event("forward","mốc cần xoá.")
        self.assertEqual((await self.request("/desktop/logs/clear",{},dict(web,origin="https://example.org")))[0],403)
        # JSON is required: a plain form post could be forged by a page tag.
        self.assertEqual((await self.request("/desktop/logs/clear",{},
                                             dict(web,**{"content-type":"text/plain"})))[0],403)
        code,body=await self.request("/desktop/logs/clear",{},web)
        self.assertEqual(code,200)
        self.assertTrue(body["ok"])
        code,body=await self.request("/desktop/logs",headers=dict(web))
        self.assertEqual(code,200)
        self.assertEqual(1,len(body["events"]))
        self.assertIn("Đã xoá nhật ký hệ thống",body["events"][0]["message"])

    async def test_logs_clear_accepts_the_panel_token(self):
        # The panel in the desktop window has a token and no dashboard origin;
        # either proof is enough, so both callers can clear the log.
        self.b.log_event("forward","mốc cần xoá.")
        code,body=await self.request("/desktop/logs/clear",{},self.auth)
        self.assertEqual(code,200)
        self.assertTrue(body["ok"])
        self.assertEqual((await self.request("/desktop/logs/clear",{},
                                             dict(self.auth,**{"x-dexter":"bad-token"})))[0],403)

    async def test_logs_persist_across_restart(self):
        web={"origin":WEB_ORIGIN,"host":self.ctrl.host,"sec-fetch-site":"cross-site"}
        self.b.log_event("forward","Mốc cần giữ qua lần mở sau.")
        await self.ctrl.close()
        await self.start()
        web={"origin":WEB_ORIGIN,"host":self.ctrl.host,"sec-fetch-site":"cross-site"}
        code,body=await self.request("/desktop/logs",headers=web)
        self.assertEqual(code,200)
        messages=[e["message"] for e in body["events"]]
        self.assertIn("Mốc cần giữ qua lần mở sau.",messages)
        self.assertTrue(any("DEXTER khởi động" in m for m in messages))

    async def test_grant_once_only_on_same_origin(self):
        from unittest.mock import patch
        from time import time
        url=dashboard_url(self.ctrl.authority)
        self.assertTrue(url.startswith(WEB_ORIGIN+"/#attach/"))
        grant=url.split("#attach/")[1]
        h={"origin":self.ctrl.origin,"host":self.ctrl.host,"x-dexter-grant":grant}
        self.assertEqual((await self.request("/claim",{},dict(h,origin=WEB_ORIGIN)))[0],403)
        with patch("server.time.time",return_value=time()+181):
            self.assertEqual((await self.request("/claim",{},h))[0],403)
        self.assertEqual(await self.request("/claim",{},h),(200,{"token":self.ctrl.token}))
        self.assertEqual((await self.request("/claim",{},h))[0],403)
        self.assertFalse(self.pages)

    async def test_panel_can_recover_a_fresh_grant(self):
        # The embedded panel asks for a grant after a restart, so the "Kết nối
        # lại" button unlocks without a new tab from the desktop app.
        panel={"origin":self.ctrl.origin,"host":self.ctrl.host,"sec-fetch-site":"same-origin"}
        web={"origin":WEB_ORIGIN,"host":self.ctrl.host,"sec-fetch-site":"cross-site"}
        self.assertEqual((await self.request("/desktop/ticket",headers=web))[0],403)
        self.assertEqual((await self.request("/desktop/ticket",headers=dict(panel,origin=WEB_ORIGIN)))[0],403)
        code,ticket=await self.request("/desktop/ticket",headers=panel)
        self.assertEqual(code,200)
        claim={"origin":self.ctrl.origin,"host":self.ctrl.host,"x-dexter-grant":ticket["grant"]}
        self.assertEqual(await self.request("/claim",{},claim),(200,{"token":self.ctrl.token}))
        self.assertEqual((await self.request("/claim",{},claim))[0],403)

    async def test_panel_token_survives_restart(self):
        # A browser keeps the token in localStorage. If a restart changed it the
        # panel could only answer 403, and the "Kết nối lại" button never helped.
        name=self.ctrl.token
        self.assertRegex(name,"[a-f0-9]{64}")
        await self.ctrl.close()
        await self.start()
        self.assertEqual(self.ctrl.token,name)
        self.assertEqual((await self.request("/accounts",headers=dict(self.auth,**{"x-dexter":name})))[0],200)
        # The stored token is protected on disk, never readable as plain text.
        raw=(self.home/"control.token").read_bytes()
        self.assertNotIn(name.encode(),raw)

    async def test_no_data_config(self):
        self.assertEqual((await self.request("/login",{"method":"phone"}))[0],409)
        self.assertEqual((await self.request("/configure",dict(api_id="invalid",api_hash="123")))[0],409)
        self.assertIsNone(self.b.config)
    async def test_monitor_persist(self):
        async def idle():await asyncio.Event().wait()
        self.ctrl.monitor_task.cancel()
        self.ctrl.monitor_task=asyncio.create_task(idle())
        link=self.ctrl.monitor.link
        link.request=lambda *args:{"id":"a"*64,"agent_token":"b"*64}
        await self.post("/link",{"code":"e"*32})
        from server import Monitor
        fresh=Monitor(self.home,1234)
        self.assertEqual(fresh.link.token,"b"*64)
        self.assertFalse(fresh.link.share_accounts)
        self.assertNotIn("b"*64,str(fresh.snapshot()))
        await self.post("/unlink")
        self.assertFalse(Monitor(self.home,1234).link.token)
    async def test_real_telethon_sqlite_offline(self):
        path=self.home/"telegram"/"offline.session"
        c=TelegramClient(str(path),1234,"f"*32)
        self.assertTrue(path.exists())
        await c.disconnect()
    async def test_stop_from_web(self):
        await self.post("/shutdown",dict(confirm=True))
        await asyncio.wait_for(self.ctrl.exit.wait(),2)

    def test_forward_links_are_normalised(self):
        from backend import _group_key, _post_link
        # Every spelling of one group must fold to one key, or a round sends twice.
        for text in ("https://t.me/TeamBanHang/", "t.me/TeamBanHang?single",
                     "@TeamBanHang", "https://www.telegram.me/TeamBanHang#top",
                     " https://t.me/s/TeamBanHang ", "t.me/TeamBanHang/123",
                     "t.me/TeamBanHang/123/456", "tg://resolve?domain=TeamBanHang"):
            self.assertEqual(_group_key(text), "username:teambanhang", text)
        self.assertEqual(_group_key("https://t.me/c/1234567/9"), "id:1234567")
        self.assertEqual(_group_key("https://t.me/+AbCdEfGhIj"), "invite:AbCdEfGhIj")
        self.assertEqual(_group_key("t.me/joinchat/AbCdEfGhIj"), "invite:AbCdEfGhIj")
        self.assertEqual(_group_key("tg://join?invite=AbCdEfGhIj"), "invite:AbCdEfGhIj")
        for text in ("khong phai link", "https://t.me/top", "https://t.me/share/url",
                     "t.me/+", "https://t.me/c/abc", "ftp://t.me/TeamBanHang"):
            self.assertEqual(_group_key(text), "", text)
        self.assertEqual(_post_link("https://t.me/kenh/123/"), "https://t.me/kenh/123")
        self.assertEqual(_post_link("t.me/kenh/123?single"), "https://t.me/kenh/123")
        self.assertEqual(_post_link("https://t.me/s/kenh/123"), "https://t.me/kenh/123")
        self.assertEqual(_post_link("https://t.me/kenh"), "")
        self.assertEqual(_post_link("@kenh"), "")

    async def test_forward_queue_and_route(self):
        await self.config()
        with self.b.db:
            self.b.db.execute("INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                              " VALUES(5,'QA','qa','saved',0)")
        (self.b.folder/"slot-5.session").write_bytes(b"SQLite format 3\x00fake")
        status=(await self.request("/forward",{"do":"status"}))[1]
        self.assertFalse(status["running"])
        body=(await self.request("/forward",{"do":"check","slot":5,
                                            "link":"https://t.me/kenh/12/",
                                            "groups":"https://t.me/GiaDinh/ \n t.me/GiaDinh \n"
                                                     " @ChoTot \n https://t.me/+AbCdEfGhIj \n rac"}))[1]
        self.assertEqual(body["valid"],3)
        self.assertEqual(body["invalid"],1)
        self.assertEqual(body["link"],"https://t.me/kenh/12")
        round_no=self.b.forward_restore()["round"]
        self.assertEqual({r["key"] for r in self.b.forward_rows(round_no)},
                         {"username:giadinh","username:chotot","invite:AbCdEfGhIj"})
        # The panel already reports Problem text as a red line, so a refused
        # action keeps the 409 the rest of the API uses. A second cluster on the
        # same account is refused before the form is read, so this check uses a
        # different account to reach the post-link validation it is about.
        with self.b.db:
            self.b.db.execute("INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                              " VALUES(6,'QB','qb','saved',0)")
        (self.b.folder/"slot-6.session").write_bytes(b"SQLite format 3\x00fake")
        code,body=await self.request("/forward",{"do":"check","slot":6,
                                                 "link":"khong-hop-le","groups":"@GiaDinh"})
        self.assertEqual(code,409)
        self.assertIn("Link bài viết",body["error"])
        code,body=await self.request("/forward",{"do":"check","slot":5,
                                                 "link":"https://t.me/kenh/13","groups":"@GiaDinh"})
        self.assertEqual(code,409)
        self.assertIn("đã thuộc cụm #",body["error"])
        code,body=await self.request("/forward",{"do":"bogus"})
        self.assertEqual(code,409)
        self.assertIn("không hợp lệ",body["error"])
        # The old resume actions are gone: only a fresh start exists now.
        for op in ("continue","restart"):
            code,body=await self.request("/forward",{"do":op})
            self.assertEqual(code,409,op)
            self.assertIn("không hợp lệ",body["error"])
        stopped=(await self.request("/forward",{"do":"stop"}))[1]
        self.assertFalse(stopped["running"])
        cleared=(await self.request("/forward",{"do":"clear"}))[1]
        self.assertEqual(cleared["clusters"],[])
        self.assertEqual(cleared["count"],0)
        self.assertEqual(self.b.forward_restore()["link"],"")

    async def test_compact_panel_only_loads_one_requested_queue(self):
        groups=self.b.forward_links("\n".join(f"@testgroup{i:03d}" for i in range(131)))
        cid=self.b.forward_add([1,2,3],"https://t.me/kenh/12",groups)
        sid=self.b.forward_sessions(cid)[1]["id"]
        self.b.forward_mark(2,groups[0]["key"],"sent")
        for query,expected in [("?compact=1",0),("?compact=1&view=forward",0),
                               ("?compact=1&view=forward&session=9999",0),
                               (f"?compact=1&view=forward&session={sid}",131),
                               ("?view=forward",393)]:
            with self.subTest(query=query):
                code,result=await self.request("/accounts"+query)
                self.assertEqual(code,200)
                status=result.get("forward") or {}
                queues=[s for c in status.get("clusters",[]) for s in c["sessions"]]
                self.assertEqual(sum(len(s.get("items",[])) for s in queues),expected)
                if "view=forward" in query:
                    cluster=status["clusters"][0]
                    self.assertEqual((cluster["total"],cluster["done"],cluster["pending"]),(393,1,392))
                if expected==131:
                    self.assertEqual([s["id"] for s in queues if "items" in s],[sid])
                    self.assertEqual(queues[1]["items"][-1]["state"],"sent")
        self.assertEqual((await self.request("/accounts?compact=1&session=bad"))[0],400)

    async def test_compact_forward_actions_skip_the_redundant_snapshot(self):
        await self.config()
        self.b.factory=ForwardFake
        ForwardFake.reset(self.b)
        with self.b.db:
            self.b.db.execute("INSERT INTO accounts(slot,name,state) VALUES(1,'QA','saved')")
        (self.b.folder/"slot-1.session").write_bytes(b"authorized")
        full=[]
        original=self.b.forward_status
        def status(*args,**kw):
            full.append(True)
            return original(*args,**kw)
        self.b.forward_status=status
        revision=None
        for action in [dict(do="check",slot=1,link="https://t.me/kenh/12",groups="@nhoma\n@nhomb"),
                       dict(do="start",id=1),dict(do="stop",id=1),
                       dict(do="remove",id=1),dict(do="clear")]:
            if "id" in action:
                action["revision"]=revision
            code,result=await self.request("/forward",{**action,"compact":True})
            self.assertEqual(code,202,result)
            self.assertTrue(result["ok"])
            if action["do"]=="check":
                self.assertEqual(result["valid"],2)
                self.assertEqual(result.get("session"),1)
                revision=result.get("revision")
                self.assertTrue(revision)
            self.assertNotIn("status",result)
            self.assertNotIn("clusters",result)
        self.assertEqual(full,[])
        self.assertEqual(self.b.forward_clusters(),[])

    async def test_two_panels_cannot_apply_a_draft_to_recycled_cluster_and_session_ids(self):
        await self.config()
        self.b.factory=ForwardFake
        ForwardFake.reset(self.b)
        with self.b.db:
            self.b.db.executemany("INSERT INTO accounts(slot,name,state) VALUES(?,'QA','saved')",
                                  [(1,),(2,)])
        for n in (1,2):
            (self.b.folder/f"slot-{n}.session").write_bytes(b"authorized")
        post=dict(do="check",link="https://t.me/kenh/12",groups="@nhoma",compact=True)
        await self.post("/forward",{**post,"slot":1})
        async def read():
            code,page=await self.request("/accounts?compact=1&view=forward&picker=1&session=1")
            self.assertEqual(code,200)
            return page["forward"]["clusters"][0]
        old=await read()
        first=dict(id=old["id"],revision=old.get("revision"),compact=True)
        await self.post("/forward",{**first,"do":"remove"})
        await self.post("/forward",{**post,"slot":2})
        replacement=await read()
        self.assertEqual(replacement["id"],old["id"])
        self.assertEqual(replacement["sessions"][0]["id"],old["sessions"][0]["id"])
        for action in [dict(do="check",slot=2,link="https://t.me/other/10",groups="@other"),
                       dict(do="start",session=1),dict(do="start"),dict(do="stop"),dict(do="remove")]:
            with self.subTest(action=action):
                code,body=await self.request("/forward",{**first,**action})
                self.assertEqual(code,409,body)
                self.assertEqual(await read(),replacement)
        self.assertNotEqual(old.get("revision"),replacement.get("revision"))
        self.assertFalse(ForwardFake.attempts)

    async def test_compact_edits_reject_stale_or_absent_revision_but_progress_does_not_invalidate_it(self):
        await self.config()
        with self.b.db:
            self.b.db.executemany("INSERT INTO accounts(slot,name,state) VALUES(?,'QA','saved')",
                                  [(1,),(2,)])
        for n in (1,2):
            (self.b.folder/f"slot-{n}.session").write_bytes(b"authorized")
        form=dict(do="check",link="https://t.me/kenh/12",groups="@nhoma",compact=True)
        _,created=await self.request("/forward",{**form,"slots":[1,2]})
        change={**form,"id":created["id"],"slot":1,"groups":"@nhomb"}
        self.assertEqual((await self.request("/forward",change))[0],409)
        self.b.forward_mark(1,"username:nhoma","sent")
        self.b.forward_cycle(1)
        valid={**change,"revision":created["revision"]}
        code,saved=await self.request("/forward",valid)
        self.assertEqual(code,202,saved)
        self.assertNotEqual(saved["revision"],created["revision"])
        self.assertEqual((await self.request("/forward",valid))[0],409)
        # Losing the second account changes the roster but keeps the first id.
        await self.post("/forget/2",{"confirm":True})
        self.assertEqual((await self.request("/forward",{**change,"revision":saved["revision"]}))[0],409)
        # Existing full-response callers can still operate by numeric id.
        await self.post("/forward",{**change,"compact":False})
        self.assertEqual(len(self.b.forward_sessions(created["id"])),1)

    async def test_compact_clear_checks_the_exact_roster_seen_when_confirming(self):
        self.b.forward_add([1],"https://t.me/kenh/12",self.b.forward_links("@nhoma"))
        async def revisions():
            _,data=await self.request("/accounts?compact=1&view=forward")
            return [c.get("revision") for c in data["forward"]["clusters"]]
        seen=await revisions()
        self.b.forward_session_add(1,2)
        command=dict(do="clear",compact=True,revisions=seen)
        self.assertEqual((await self.request("/forward",command))[0],409)
        self.assertEqual(len(self.b.forward_sessions(1)),2)
        await self.post("/forward",{**command,"revisions":await revisions()})
        self.assertFalse(self.b.forward_clusters())

    async def test_compact_start_with_an_edit_returns_the_new_revision_for_stop(self):
        await self.config()
        self.b.factory=ForwardFake
        ForwardFake.reset(self.b)
        with self.b.db:
            self.b.db.execute("INSERT INTO accounts(slot,name,state) VALUES(1,'QA','saved')")
        (self.b.folder/"slot-1.session").write_bytes(b"authorized")
        form=dict(do="check",slot=1,link="https://t.me/kenh/12",groups="@nhoma",compact=True)
        _,created=await self.request("/forward",form)
        code,started=await self.request("/forward",{**form,"do":"start","id":1,"groups":"@other",
                                                    "revision":created.get("revision")})
        self.assertEqual(code,202,started)
        self.assertNotEqual(started.get("revision"),created.get("revision"))
        await self.post("/forward",dict(do="stop",compact=True,id=1,revision=started["revision"]))

    async def stop_forward_tasks(self):
        """Stop any cluster still cycling so a failed test cannot hang teardown."""
        for cid in list(self.b.forward_tasks):
            with suppress(Exception):
                self.b.forward_stop(cid)
        tasks=[t for t in list(self.b.forward_tasks.values()) if t]
        if tasks:
            await asyncio.gather(*tasks,return_exceptions=True)

    async def forward_queue(self,groups,slot=5):
        """One saved account with a session file and a checked queue."""
        await self.config()
        with self.b.db:
            self.b.db.execute("INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                              " VALUES(?,'QA','qa','saved',0)",(slot,))
        (self.b.folder/f"slot-{slot}.session").write_bytes(b"authorized")
        self.b.factory=ForwardFake
        ForwardFake.reset(self.b)
        self.addCleanup(ForwardFake.reset,None)
        self.addAsyncCleanup(self.stop_forward_tasks)
        code,body=await self.request("/forward",{"do":"check","slot":slot,
                                                 "link":"https://t.me/kenh/12",
                                                 "groups":"\n".join(groups)})
        self.assertEqual(code,202,body)
        return body["status"]["clusters"][0]["sessions"][0]["round"]

    async def forward_finished(self):
        for _ in range(500):
            tasks=[t for t in self.b.forward_tasks.values() if t and not t.done()]
            running=any(state.get("running") for state in self.b.forward_runs.values())
            if not tasks and not running:
                return
            await asyncio.sleep(0.01)
        self.fail("forward run did not stop")

    def forward_states(self,round_no):
        return {r["key"]:r for r in self.b.forward_rows(round_no)}

    async def test_forward_stop_keeps_progress_and_start_runs_from_scratch(self):
        round_no=await self.forward_queue(["@GiaDinh","@ChoTot","@MeVaBe"])
        ForwardFake.stop_after=1
        code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
        self.assertEqual(code,202,body)
        await self.forward_finished()
        rows=self.forward_states(round_no)
        self.assertEqual(sum(r["state"]=="sent" for r in rows.values()),1)
        self.assertEqual(sum(r["state"]=="pending" for r in rows.values()),2)
        self.assertEqual(len(ForwardFake.sends),1)
        # Stop keeps the progress on screen so the user can read who got the
        # post; nothing is wiped until Bắt đầu is pressed.
        status=self.forward_one()
        self.assertEqual(status["phase"],"paused")
        self.assertEqual(status["done"],1)
        self.assertEqual(status["pending"],2)
        self.assertEqual(status["total"],3)
        # There is no "Chạy tiếp" any more: Bắt đầu rebuilds the whole saved
        # list as a fresh round, including the group already sent before stop.
        ForwardFake.stop_after=3
        code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
        self.assertEqual(code,202,body)
        self.assertEqual(body["total"],3)
        self.assertEqual(body["round"],round_no+1)
        await self.forward_finished()
        rows=self.forward_states(round_no+1)
        self.assertEqual({r["state"] for r in rows.values()},{"sent"})
        self.assertEqual(len(ForwardFake.sends),4)
        self.assertEqual(len(set(ForwardFake.sends)),3)

    async def test_forward_bad_group_is_skipped_others_still_send(self):
        round_no=await self.forward_queue(["@GiaDinh","@ChoTot","@MeVaBe"])
        ForwardFake.forward_fail={"chotot":[errors.ChatWriteForbiddenError(None)]*10}
        ForwardFake.stop_after=3
        code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
        self.assertEqual(code,202,body)
        await self.forward_finished()
        rows=self.forward_states(round_no)
        self.assertEqual(rows["username:chotot"]["state"],"skipped")
        self.assertEqual(rows["username:chotot"]["note"],"Không có quyền gửi tin trong nhóm.")
        self.assertEqual(rows["username:giadinh"]["state"],"sent")
        self.assertEqual(rows["username:mevabe"]["state"],"sent")
        self.assertEqual(len(ForwardFake.attempts),3)
        self.assertEqual(len(ForwardFake.sends),2)

    async def test_forward_flood_wait_holds_cluster_and_retries_same_group(self):
        # FloodWaitError is Telegram limiting the whole account, not one group:
        # the cluster must stop sending anything, keep the current group pending
        # with a countdown, and retry that same group once the wait is over.
        round_no=await self.forward_queue(["@GiaDinh","@ChoTot","@MeVaBe"])
        ForwardFake.forward_fail={"chotot":[errors.FloodWaitError(None,capture=1)]}
        ForwardFake.stop_after=3
        from unittest.mock import patch
        with patch.object(backend_module.random,"shuffle",lambda rows:None):
            code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
            self.assertEqual(code,202,body)
            hold=None
            for _ in range(300):
                view=self.forward_one()
                if view.get("hold")=="flood":
                    hold=view;break
                await asyncio.sleep(0.01)
            self.assertIsNotNone(hold,"cluster did not enter FloodWait hold")
            self.assertTrue(hold["running"])
            self.assertEqual(hold["phase"],"running")
            self.assertGreaterEqual(hold["next_in"],1)
            self.assertIn("Telegram yêu cầu đợi 1 giây",hold["reason"])
            self.assertIn("tự chạy tiếp",hold["reason"])
            rows=self.forward_states(round_no)
            self.assertEqual(rows["username:chotot"]["state"],"pending")
            self.assertEqual(rows["username:chotot"]["note"],"")
            self.assertEqual(ForwardFake.attempts,["chotot"])
            self.assertEqual(ForwardFake.sends,[])
            self.assertEqual(self.b.forward_restore()["round"],round_no)
            await self.forward_finished()
        rows=self.forward_states(round_no)
        self.assertEqual(rows["username:chotot"]["state"],"sent")
        self.assertEqual(rows["username:giadinh"]["state"],"sent")
        self.assertEqual(rows["username:mevabe"]["state"],"pending")
        # Same round: nothing was skipped, rebuilt or sent twice.
        self.assertEqual(self.b.forward_restore()["round"],round_no)
        self.assertEqual(ForwardFake.attempts.count("chotot"),2)
        self.assertEqual(ForwardFake.attempts.count("giadinh"),1)
        self.assertEqual(ForwardFake.attempts.count("mevabe"),0)
        self.assertEqual(ForwardFake.sends.count("chotot"),1)
        view=self.forward_one()
        self.assertEqual(view["hold"],"")
        self.assertEqual(view["reason"],"")
        self.assertEqual(view["phase"],"paused")

    async def test_forward_stop_during_flood_wait_keeps_group_pending(self):
        round_no=await self.forward_queue(["@ChoTot"])
        ForwardFake.forward_fail={"chotot":[errors.FloodWaitError(None,capture=714)]}
        # A real gap keeps the old code yielding if this test ever fails: with
        # [0,0] a wrong build would spin rounds synchronously and hang the suite.
        code,body=await self.request("/forward",{"do":"start","gap":[1,1],"retry_wait":0})
        self.assertEqual(code,202,body)
        for _ in range(300):
            if self.forward_one().get("hold")=="flood":break
            await asyncio.sleep(0.01)
        else:
            self.fail("cluster did not hold for FloodWait")
        view=self.forward_one()
        self.assertIn("11 phút 54 giây",view["reason"])
        task=next(iter(self.b.forward_tasks.values()))
        self.assertIsNotNone(task)
        started=time.monotonic()
        code,body=await self.request("/forward",{"do":"stop"})
        self.assertEqual(code,202,body)
        self.assertFalse(body["running"])
        await asyncio.wait_for(asyncio.gather(task,return_exceptions=True),2)
        self.assertLess(time.monotonic()-started,2)
        view=self.forward_one()
        self.assertFalse(view["running"])
        self.assertEqual(view["phase"],"paused")
        self.assertEqual(view["hold"],"")
        self.assertEqual(view["next_in"],0)
        self.assertEqual(view["reason"],"")
        rows=self.forward_states(round_no)
        self.assertEqual(rows["username:chotot"]["state"],"pending")
        self.assertEqual(rows["username:chotot"]["note"],"")
        self.assertEqual(ForwardFake.attempts,["chotot"])
        self.assertEqual(ForwardFake.sends,[])
        self.assertEqual(self.b.forward_restore()["round"],round_no)
        await asyncio.sleep(0.05)
        self.assertEqual(ForwardFake.attempts,["chotot"])

    async def test_forward_slow_mode_skips_group_without_holding_cluster(self):
        # SlowModeWaitError belongs to one group; only FloodWaitError is an
        # account-wide limit. Slow mode must keep the old skip-and-continue path.
        round_no=await self.forward_queue(["@ChoTot","@GiaDinh"])
        ForwardFake.forward_fail={"chotot":[errors.SlowModeWaitError(None,capture=120)]}
        ForwardFake.stop_after=2
        from unittest.mock import patch
        with patch.object(backend_module.random,"shuffle",lambda rows:None):
            code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
            self.assertEqual(code,202,body)
            await self.forward_finished()
        rows=self.forward_states(round_no)
        self.assertEqual(rows["username:chotot"]["state"],"skipped")
        self.assertEqual(rows["username:chotot"]["note"],
                         "Nhóm đang hạn chế gửi tin, chờ 120 giây.")
        self.assertEqual(rows["username:giadinh"]["state"],"sent")
        view=self.forward_one()
        self.assertEqual(view["hold"],"")
        self.assertEqual(ForwardFake.attempts,["chotot","giadinh"])
        self.assertEqual(ForwardFake.sends,["giadinh"])

    async def test_forward_source_missing_retries_same_round_until_available(self):
        round_no=await self.forward_queue([f"@Nhom{i:04d}" for i in range(131)])
        ForwardFake.entity_fail={"kenh":[ValueError('No user has "kenh" as username'),
                                         errors.UsernameNotOccupiedError(None),TimeoutError()]}
        waits=[]
        async def record_wait(state,seconds):
            if not state["running"]:return
            view=self.forward_one()
            waits.append((seconds,view,ForwardFake.attempts.copy(),ForwardFake.joins.copy()))
            if len(waits)>3:self.b.forward_stop()
        self.b._forward_wait=record_wait
        ForwardFake.stop_after=1
        await self.post("/forward",{"do":"start"})
        await self.forward_finished()
        self.assertEqual(len(waits),3)
        for seconds,view,attempts,joins in waits:
            self.assertTrue(150<=seconds<=180)
            self.assertEqual((view["running"],view["hold"],view["round"]),(True,"source",round_no))
            self.assertEqual((view["pending"],view["skipped"],view["done"]),(131,0,0))
            self.assertEqual(view["next_in"],seconds)
            self.assertIn("kênh nguồn",view["reason"])
            self.assertIn(backend_module._forward_span(seconds),view["reason"])
            self.assertEqual((attempts,joins),([],[]))
        self.assertIn("Hết thời gian",waits[-1][1]["reason"])
        self.assertEqual(len(ForwardFake.forwards),1)
        self.assertEqual(ForwardFake.forwards[0][1:],(12,"kenh"))
        self.assertEqual(self.forward_one()["reason"],"")
        self.assertTrue(any("#5" in e["message"] and "kênh nguồn" in e["message"]
                            for e in self.b.system_logs(area="forward")))

    async def test_forward_source_missing_one_session_others_continue_and_stop(self):
        await self.forward_queue(["@GiaDinh"])
        cid=self.forward_one()["cluster"]
        with self.b.db:
            self.b.db.execute("INSERT INTO accounts(slot,name,state) VALUES(6,'QA2','saved')")
        (self.b.folder/"slot-6.session").write_bytes(b"authorized")
        self.b.forward_session_add(cid,6)
        ForwardFake.entity_fail={"kenh":[ValueError("Cannot find any entity corresponding to kenh")]}
        await self.post("/forward",{"do":"start","id":cid})
        for _ in range(200):
            cluster=self.b.forward_cluster(cid)
            if cluster["done"]==1 and (cluster["holding"] or cluster["paused"]):break
            await asyncio.sleep(.01)
        await self.post("/forward",{"do":"stop","id":cid})
        await asyncio.wait_for(self.forward_finished(),2)
        self.assertEqual((cluster["sending"],cluster["holding"],cluster["skipped"]),(1,1,0))
        held=next(s for s in cluster["sessions"] if s["hold"]=="source")
        self.assertEqual(held["pending"],1)
        self.assertEqual(ForwardFake.sends,["giadinh"])
        stopped=next(s for s in self.b.forward_cluster(cid)["sessions"] if s["id"]==held["id"])
        self.assertEqual((stopped["reason"],stopped["hold"],stopped["next_in"]),("","",0))
        self.assertEqual((stopped["round"],stopped["pending"]),(held["round"],1))

    async def test_forward_source_access_denied_keeps_targets_pending(self):
        await self.forward_queue(["@GiaDinh"])
        ForwardFake.entity_fail={"kenh":[errors.ChannelPrivateError(None)]}
        await self.post("/forward",{"do":"start"})
        await self.forward_finished()
        view=self.forward_one()
        self.assertEqual((view["running"],view["pending"],view["skipped"]),(False,1,0))
        self.assertIn("không có quyền truy cập kênh nguồn",view["reason"])
        self.assertEqual(ForwardFake.attempts,[])

    async def test_forward_source_flood_wait_holds_then_resolves_source(self):
        # Resolving the source channel happens before the first group. A
        # FloodWait there is still the account limit, not a bad source link:
        # the run must wait and retry instead of skipping every group.
        round_no=await self.forward_queue(["@GiaDinh"])
        ForwardFake.entity_fail={"kenh":[errors.FloodWaitError(None,capture=1)]}
        ForwardFake.stop_after=1
        code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
        self.assertEqual(code,202,body)
        for _ in range(300):
            view=self.forward_one()
            if view.get("hold")=="flood":
                self.assertIn("Telegram yêu cầu đợi 1 giây",view["reason"])
                self.assertEqual(view["pending"],1)
                self.assertEqual(ForwardFake.sends,[])
                break
            await asyncio.sleep(0.01)
        else:
            self.fail("cluster did not hold for a source FloodWait")
        await self.forward_finished()
        rows=self.forward_states(round_no)
        self.assertEqual(rows["username:giadinh"]["state"],"sent")
        self.assertEqual(self.b.forward_restore()["round"],round_no)
        self.assertEqual(ForwardFake.sends,["giadinh"])
        view=self.forward_one()
        self.assertEqual(view["hold"],"")
        self.assertEqual(view["reason"],"")

    async def test_forward_auth_flood_wait_holds_before_first_group(self):
        # Pressing Bắt đầu while Telegram still limits the account can hit the
        # wait on the first authorization check. It is the same account-wide
        # wait: hold, show the countdown and then start the round normally.
        round_no=await self.forward_queue(["@ChoTot"])
        ForwardFake.auth_fail=[errors.FloodWaitError(None,capture=1)]
        ForwardFake.stop_after=1
        code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
        self.assertEqual(code,202,body)
        for _ in range(300):
            view=self.forward_one()
            if view.get("hold")=="flood":
                self.assertTrue(view["running"])
                self.assertIn("Telegram yêu cầu đợi 1 giây",view["reason"])
                rows=self.forward_states(round_no)
                self.assertEqual(rows["username:chotot"]["state"],"pending")
                self.assertEqual(rows["username:chotot"]["note"],"")
                self.assertEqual(ForwardFake.sends,[])
                break
            await asyncio.sleep(0.01)
        else:
            self.fail("cluster did not hold for an auth FloodWait")
        await self.forward_finished()
        rows=self.forward_states(round_no)
        self.assertEqual(rows["username:chotot"]["state"],"sent")
        self.assertEqual(ForwardFake.sends,["chotot"])
        self.assertEqual(self.b.forward_restore()["round"],round_no)
        self.assertEqual(self.forward_one()["hold"],"")

    async def test_forward_join_flood_wait_holds_and_retries_join(self):
        # The real incident started on JoinChannelRequest: the wait is still
        # account-wide, so the group stays pending and the same join is retried
        # after the wait instead of skipping it and hammering the next group.
        round_no=await self.forward_queue(["@ChoTot"])
        ForwardFake.join_fail={"chotot":[errors.FloodWaitError(None,capture=1)]}
        ForwardFake.stop_after=1
        code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
        self.assertEqual(code,202,body)
        for _ in range(300):
            view=self.forward_one()
            if view.get("hold")=="flood":
                self.assertEqual(ForwardFake.joins,[])
                self.assertEqual(ForwardFake.sends,[])
                rows=self.forward_states(round_no)
                self.assertEqual(rows["username:chotot"]["state"],"pending")
                break
            await asyncio.sleep(0.01)
        else:
            self.fail("cluster did not hold for a join FloodWait")
        await self.forward_finished()
        rows=self.forward_states(round_no)
        self.assertEqual(rows["username:chotot"]["state"],"sent")
        self.assertEqual(ForwardFake.joins,["chotot"])
        self.assertEqual(ForwardFake.sends,["chotot"])
        self.assertEqual(self.b.forward_restore()["round"],round_no)

    def test_group_reasons_are_written_in_vietnamese(self):
        # A card shows one short reason per group. Telegram's own text names the
        # error in English, and a group that is merely slow or half restricted
        # used to fall through to that raw name.
        from backend import _post_error
        slow="Nhóm đang hạn chế gửi tin, chờ 120 giây."
        for exc in (errors.SlowModeWaitError(None,capture=120),
                    errors.FloodWaitError(None,capture=120),
                    errors.FloodPremiumWaitError(None,capture=120)):
            self.assertEqual(_post_error(exc),slow,type(exc).__name__)
        # A restriction carries no wait: same line, no number invented.
        for exc in (errors.ChatRestrictedError(None),errors.SlowModeWaitError(None)):
            self.assertEqual(_post_error(exc),"Nhóm đang hạn chế gửi tin.",type(exc).__name__)
        media="Nhóm không cho gửi ảnh hoặc tệp: chỉ gửi được chữ."
        for exc in (errors.ChatSendMediaForbiddenError(None),
                    errors.ChatSendGifsForbiddenError(None),
                    errors.ChatSendStickersForbiddenError(None),
                    errors.ChatSendPollForbiddenError(None)):
            self.assertEqual(_post_error(exc),media,type(exc).__name__)
        # Telegram codes newer than this Telethon's table arrive as a generic
        # ForbiddenError whose text still names the code: the card must never
        # show that English line.
        self.assertEqual(
            _post_error(errors.ForbiddenError(None, "CHAT_SEND_PHOTOS_FORBIDDEN")),
            media)
        # A public name nobody has comes back as a plain ValueError from
        # get_entity, not as UsernameNotOccupiedError.
        self.assertEqual(
            _post_error(ValueError('No user has "bocfan" as username')),
            "Không tìm thấy nhóm theo link này.")
        self.assertEqual(_post_error(errors.MessageTooLongError(None)),
                         "Bài đăng dài quá giới hạn của Telegram.")
        # The older wording still stands where it is more precise.
        self.assertEqual(_post_error(errors.ChatWriteForbiddenError(None)),
                         "Không có quyền gửi tin trong nhóm.")
        # An error with no wording of its own still names its class: a card is
        # never blank.
        self.assertIn("ValueError",_post_error(ValueError("boom")))

    async def test_forward_builds_a_client_telethon_accepts(self):
        # The fake client takes **opts and never looks inside them, so a typo in
        # a keyword only surfaced on a real run: "TelegramBaseClient.__init__()
        # got an unexpected keyword argument". Compare the options the run
        # passes with what the installed Telethon actually accepts.
        import inspect
        from telethon import TelegramClient
        allowed=set(inspect.signature(TelegramClient.__init__).parameters)
        await self.forward_queue(["@GiaDinh"])
        ForwardFake.stop_after=1
        code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
        self.assertEqual(code,202,body)
        await self.forward_finished()
        self.assertTrue(ForwardFake.opened_opts,"the run built a client")
        for opts in ForwardFake.opened_opts:
            unknown=set(opts)-allowed
            self.assertEqual(unknown,set(),"Telethon would reject: "+", ".join(sorted(unknown)))

    async def test_forward_call_timeout_is_patient(self):
        # A slow proxy once made every group in a cluster look unreachable: 25
        # seconds was shorter than the round trip through a busy proxy, so a
        # link that was alive got "Mất kết nối tới Telegram". Sixty seconds
        # gives a slow but working proxy the time it needs.
        import backend as _backend
        self.assertGreaterEqual(_backend.FORWARD_TIMEOUT,60,
                                "mỗi lượt gọi Telegram phải chờ ít nhất 60 giây")

    async def test_forward_joins_a_public_group_before_sending(self):
        # The links the user pastes are public groups the account is not in yet.
        # Telegram refuses that send, so the run has to join first, and a join it
        # is not allowed to make is a skip with a reason, not a silent loss.
        round_no=await self.forward_queue(["@GiaDinh","@ChoTot"])
        ForwardFake.stop_after=2
        code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
        self.assertEqual(code,202,body)
        await self.forward_finished()
        rows=self.forward_states(round_no)
        self.assertEqual(rows["username:giadinh"]["state"],"sent")
        self.assertEqual(rows["username:chotot"]["state"],"sent")
        # The round shuffles its groups, so only the pairing is fixed: each
        # group was joined, and the send for it happened after that join.
        self.assertEqual(set(ForwardFake.joins),{"giadinh","chotot"})
        self.assertEqual(set(ForwardFake.attempts),{"giadinh","chotot"})
        self.assertEqual(len(ForwardFake.joins),len(ForwardFake.attempts))

    async def test_forward_skips_a_group_it_cannot_join(self):
        # Checked at the join step itself: a whole round where nothing can be
        # joined is rebuilt immediately, so driving it through a run would only
        # prove that the round loops, not what the account is told.
        await self.forward_queue(["@GiaDinh"])
        ForwardFake.can_join=False
        client=ForwardFake(self.b.folder/"slot-5.session","1","2")
        with self.assertRaises(backend_module.ForwardSkip) as caught:
            await self.b._forward_chat(client,5,"username:giadinh")
        self.assertEqual(str(caught.exception),
                         "Tài khoản đã chạm giới hạn nhóm, không vào được nhóm này.")
        self.assertEqual(ForwardFake.sends,[])

    async def test_forward_private_id_link_finds_joined_group(self):
        round_no=await self.forward_queue(["https://t.me/c/1234567/9",
                                           "https://t.me/c/7654321/2","@ChoTot"])
        class Joined:
            def __init__(self,ident,title): self.id,self.title=ident,title
        joined=Joined(1234567,"Nhóm riêng")
        ForwardFake.dialogs=[joined]
        ForwardFake.stop_after=2
        from unittest.mock import patch
        # Keep the list order so the missing id is visited between the two
        # sends, and the second send stops the run before the round rebuilds.
        with patch.object(backend_module.random,"shuffle",lambda rows:None):
            code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
            self.assertEqual(code,202,body)
            await self.forward_finished()
        rows=self.forward_states(round_no)
        self.assertEqual(rows["id:1234567"]["state"],"sent")
        self.assertEqual(rows["id:7654321"]["state"],"skipped")
        self.assertEqual(rows["id:7654321"]["note"],
                         "Không tìm thấy nhóm trong danh sách đã tham gia.")
        self.assertEqual(rows["username:chotot"]["state"],"sent")
        self.assertIn(joined,ForwardFake.sends)
        self.assertEqual(len(ForwardFake.sends),2)

    async def test_forward_invite_links_expired_skipped_valid_sent(self):
        round_no=await self.forward_queue(["@GiaDinh","https://t.me/+GoodInviteHash",
                                           "https://t.me/+ExpiredHash99","@ChoTot"])
        ForwardFake.invites={"GoodInviteHash":"invite-chat",
                             "ExpiredHash99":errors.InviteHashExpiredError(None)}
        # 3 sends + 2 invite previews = 5 attempts in a full round.
        ForwardFake.stop_after=5
        code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
        self.assertEqual(code,202,body)
        await self.forward_finished()
        rows=self.forward_states(round_no)
        self.assertEqual(set(rows),{"username:giadinh","invite:GoodInviteHash",
                                    "invite:ExpiredHash99","username:chotot"})
        self.assertEqual(rows["invite:GoodInviteHash"]["state"],"sent")
        self.assertEqual(rows["invite:ExpiredHash99"]["state"],"skipped")
        self.assertEqual(rows["invite:ExpiredHash99"]["note"],"Link mời đã hết hạn.")
        self.assertIn("invite-chat",ForwardFake.sends)
        self.assertEqual(len(ForwardFake.sends),3)

    async def test_forward_revoked_session_halts_and_start_runs_fresh(self):
        round_no=await self.forward_queue(["@GiaDinh","@ChoTot","@MeVaBe"])
        ForwardFake.forward_fail={"mevabe":[errors.AuthKeyUnregisteredError(None)]}
        code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
        self.assertEqual(code,202,body)
        await self.forward_finished()
        status=self.forward_one()
        self.assertFalse(status["running"])
        self.assertEqual(status["phase"],"paused")
        self.assertEqual(status["reason"],"Phiên đã bị thu hồi. Đăng nhập lại tài khoản này.")
        state=self.b.db.execute("SELECT state FROM accounts WHERE slot=5").fetchone()[0]
        self.assertEqual(state,"reauth")
        rows=self.forward_states(round_no)
        done=sum(r["state"]=="sent" for r in rows.values())
        self.assertEqual(done,len(ForwardFake.sends))
        self.assertLess(done,3)
        # Sign in again and press Bắt đầu: the whole list runs from the top as
        # a new round, never resuming the half-finished one.
        ForwardFake.forward_fail={}
        ForwardFake.stop_after=3
        code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
        self.assertEqual(code,202,body)
        self.assertEqual(body["total"],3)
        fresh=body["round"]
        await self.forward_finished()
        rows=self.forward_states(fresh)
        self.assertEqual({r["state"] for r in rows.values()},{"sent"})
        self.assertEqual(len(ForwardFake.sends),done+3)
        self.assertEqual(len(set(ForwardFake.sends)),3)

    async def test_forward_protocol_read_error_retries_once(self):
        # A real run lost a group on "TypeNotFoundError: Could not find a
        # matching Constructor ID". That is Telethon failing to read a reply,
        # not the group refusing the post, so it gets the same one retry as a
        # dropped connection instead of being dropped for good.
        from telethon.errors.common import TypeNotFoundError
        round_no=await self.forward_queue(["@GiaDinh","@ChoTot"])
        ForwardFake.forward_fail={"giadinh":[TypeNotFoundError(int("d49f34",16),b""),None]}
        ForwardFake.stop_after=3
        code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
        self.assertEqual(code,202,body)
        await self.forward_finished()
        rows=self.forward_states(round_no)
        self.assertEqual(rows["username:giadinh"]["state"],"sent")
        self.assertEqual(ForwardFake.attempts.count("giadinh"),2)
        self.assertEqual(ForwardFake.sends.count("giadinh"),1)

    async def test_forward_network_error_retries_once(self):
        round_no=await self.forward_queue(["@GiaDinh","@ChoTot","@MeVaBe"])
        ForwardFake.forward_fail={"chotot":[ConnectionError("rớt mạng"),None],
                                 "mevabe":[ConnectionError("rớt 1"),ConnectionError("rớt 2")]}
        ForwardFake.stop_after=5
        code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
        self.assertEqual(code,202,body)
        await self.forward_finished()
        rows=self.forward_states(round_no)
        self.assertEqual(rows["username:giadinh"]["state"],"sent")
        self.assertEqual(rows["username:chotot"]["state"],"sent")
        # Even the retry lost the network: the group stays in the queue for the
        # next round instead of being dropped, while the other groups go on.
        self.assertEqual(rows["username:mevabe"]["state"],"pending")
        self.assertEqual(rows["username:mevabe"]["note"],"Mất kết nối tới Telegram.")
        self.assertEqual(ForwardFake.attempts.count("chotot"),2)
        self.assertEqual(ForwardFake.attempts.count("mevabe"),2)
        self.assertEqual(ForwardFake.sends.count("chotot"),1)
        self.assertEqual(len(ForwardFake.sends),2)

    async def test_forward_round_end_rebuilds_and_continues(self):
        round_no=await self.forward_queue(["@GiaDinh","@ChoTot"])
        ForwardFake.stop_after=3
        code,body=await self.request("/forward",{"do":"start","gap":[0,0],"retry_wait":0})
        self.assertEqual(code,202,body)
        await self.forward_finished()
        self.assertEqual(self.b.forward_restore()["round"],round_no+1)
        self.assertEqual(self.b.forward_rows(round_no),[])
        rows=self.forward_states(round_no+1)
        self.assertEqual(len(rows),2)
        self.assertEqual(sum(r["state"]=="sent" for r in rows.values()),1)
        self.assertEqual(sum(r["state"]=="pending" for r in rows.values()),1)
        self.assertEqual(len(ForwardFake.sends),3)
        self.assertEqual(len(set(ForwardFake.sends)),2)

    async def test_forward_all_refused_round_waits_instead_of_halting(self):
        # A protected source channel refuses every forward. The cluster must not
        # die instantly: it waits the normal gap and rebuilds a fresh round.
        round_no=await self.forward_queue(["@GiaDinh","@ChoTot"])
        ForwardFake.forward_fail={"giadinh":[errors.ChatForwardsRestrictedError(None)],
                                  "chotot":[errors.ChatForwardsRestrictedError(None)]}
        code,body=await self.request("/forward",{"do":"start","gap":[1,1],"retry_wait":0})
        self.assertEqual(code,202,body)
        # Wait for both rows to reach a terminal state. Filtering the pending
        # rows out made the condition `all([])`, which is vacuously true on an
        # untouched queue: the loop then exited before the run did any work,
        # and CI (slower scheduling) failed on the pending rows every time.
        for _ in range(300):
            rows=self.forward_states(round_no)
            if not ForwardFake.sends and all(r["state"]=="skipped" for r in rows.values()):
                break
            await asyncio.sleep(0.01)
        rows=self.forward_states(round_no)
        self.assertEqual({r["state"] for r in rows.values()},{"skipped"})
        self.assertIn("không cho chuyển tiếp",rows["username:giadinh"]["note"])
        status=self.forward_one()
        self.assertTrue(status["running"])
        self.assertGreater(status["next_in"],0)
        # Stop only so the background task does not outlive the test.
        await self.request("/forward",{"do":"stop"})
        await self.forward_finished()

    async def test_forward_stop_ends_long_wait_at_once(self):
        round_no=await self.forward_queue(["@GiaDinh","@ChoTot","@MeVaBe"])
        code,body=await self.request("/forward",{"do":"start"})
        self.assertEqual(code,202,body)
        for _ in range(300):
            if ForwardFake.sends:break
            await asyncio.sleep(0.01)
        self.assertEqual(len(ForwardFake.sends),1)
        task=next(iter(self.b.forward_tasks.values()))
        self.assertIsNotNone(task)
        started=time.monotonic()
        code,body=await self.request("/forward",{"do":"stop"})
        self.assertEqual(code,202,body)
        self.assertFalse(body["running"])
        await asyncio.wait_for(asyncio.gather(task,return_exceptions=True),2)
        self.assertLess(time.monotonic()-started,2)
        status=self.forward_one()
        self.assertFalse(status["running"])
        self.assertEqual(status["phase"],"paused")
        self.assertEqual(status["done"],1)
        self.assertEqual(status["pending"],2)
        self.assertEqual(status["total"],3)



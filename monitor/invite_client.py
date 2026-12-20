"""Web-generated code client. Account labels are opt-in."""
import re
import os
from pathlib import Path
import json
import urllib.request
import urllib.error
from agent import DEFAULT_URL, NoRedirect, measure, CLIENT_USER_AGENT


def normalize_code(value):
    code = re.sub(r"[\s-]+", "", value).lower()
    if not re.fullmatch(r"[a-f0-9]{32}", code):
        raise ValueError("Dán mã 32 ký tự từ website.")
    return code


def profile_counts(directory):
    """Opt-in counts only. Never read session contents or transmit identities."""
    if not directory:
        return None
    base=Path(directory)
    if not base.is_dir() or base.is_symlink():
        return None
    try:
        folders=[base]
        root=base/"profiles"
        if root.is_dir() and not root.is_symlink():
            for p in root.iterdir():
                if len(folders)>=50:break
                if re.fullmatch(r"[a-f0-9]{32}",p.name) and p.is_dir() and not p.is_symlink():
                    folders.append(p)
        with_session=authorized=0
        for folder in folders:
            session=folder/"account.session"
            if session.is_symlink() or not session.is_file():continue
            with_session+=1
            meta=folder/"profile.json"
            if meta.is_symlink() or not meta.is_file() or meta.stat().st_size>32768:continue
            try:
                with meta.open("r",encoding="utf-8") as stream:
                    value=json.load(stream)
                if isinstance(value,dict) and value.get("check_status")=="authorized":authorized+=1
            except (OSError,ValueError):pass
        return {"total":len(folders),"with_session":with_session,"authorized":authorized}
    except OSError:
        return None


class InviteClient:
    def __init__(self, mode="windows", request=None, sample=None):
        self.mode = mode
        self.request = request or self._post
        self.sample = sample or measure
        self.device = self.token = ""
        self.expires_at = None
        self.share_accounts = os.environ.get("DEXTER_SHARE_ACCOUNTS") == "1"
        self.profile_directory = os.environ.get("DEXTER_PROFILE_DATA_DIR", "")

    def _post(self, path, payload, token=""):
        headers = {"Content-Type":"application/json", "Accept":"application/json", "User-Agent":CLIENT_USER_AGENT}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(DEFAULT_URL+"/api/invite/"+path,
            data=json.dumps(payload).encode(), headers=headers, method="POST")
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=12) as res:
            return json.loads(res.read(8192))

    def connect(self, code):
        if self.token:
            raise ValueError("Đã kết nối. Ngắt kết nối trước.")
        d = self.request("claim", {"code":normalize_code(code),"mode":self.mode})
        if not all(isinstance(d.get(k),str) and re.fullmatch(r"[a-f0-9]{64}",d[k]) for k in ("id","agent_token")):
            raise ValueError("Phản hồi không hợp lệ.")
        self.device,self.token=d["id"],d["agent_token"]
        self.expires_at=d.get("expires_at")

    def heartbeat(self):
        if not self.token:
            raise ValueError("Chưa kết nối.")
        data=self.sample()
        counts=profile_counts(self.profile_directory)
        if counts is not None:data={**data,"profile_counts":counts}
        if self.share_accounts:
            rows=account_summary()
            if rows is not None:data={**data,"accounts":rows}
        reply=self.request(self.device+"/heartbeat",data,self.token)
        if isinstance(reply,dict) and isinstance(reply.get("expires_at"),(int,float)):
            self.expires_at=reply["expires_at"]
        return data

    def disconnect(self):
        self.device=self.token=""
        self.expires_at=None


def explain(exc):
    if isinstance(exc,urllib.error.HTTPError):
        if exc.code in (401,404):return "Mã đã hết hạn, kết nối bị thu hồi hoặc quá thời hạn không hoạt động. Tạo mã mới trên web."
        if exc.code==403:
            headers = exc.headers or {}
            ray = headers.get("CF-Ray", "")
            ray = ray if re.fullmatch(r"[a-fA-F0-9]+(?:-[A-Za-z0-9]+)?", ray) else ""
            hint = "Cloudflare từ chối kết nối (403)."
            if headers.get("cf-mitigated", "").lower() == "challenge":
                hint += " Yêu cầu xác minh trình duyệt; kiểm tra chính sách Cloudflare."
            else:
                hint += " Kiểm tra Access/WAF."
            return hint + (" Ray ID: " + ray if ray else "")
        if exc.code==429:return "Thao tác quá nhanh. Thử lại sau."
        if exc.code>=500:return "Máy chủ chưa sẵn sàng. Thử lại sau."
    if isinstance(exc,ValueError):return str(exc)
    return "Không kết nối được. Kiểm tra mạng."

def account_summary(folder=None):
    import sqlite3
    from contextlib import closing
    import time
    if folder is None:
        base=Path(os.environ["LOCALAPPDATA"]) if os.name=="nt" else Path.home()/".local"/"share"
        folder=base/"DexterLogin"/"telegram"
    db=folder/"accounts.sqlite"
    try:
        if not db.exists():return []
        with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True,timeout=.3)) as conn:
            rows=conn.execute("SELECT slot,name,username,state,checked FROM accounts ORDER BY slot LIMIT 200").fetchall()
        pulse=folder/"active"
        online=pulse.exists() and abs(time.time()-pulse.stat().st_mtime)<20
        return [dict(slot=n,name=name[:80],username=user[:32],state=state if state!="live" or online else "saved",checked=checked)
                for n,name,user,state,checked in rows]
    except (sqlite3.Error,OSError,ValueError,TypeError):
        return None

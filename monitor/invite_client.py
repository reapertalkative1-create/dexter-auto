"""Web-generated code client. Telemetry only; no local account data."""
import re
import json
import urllib.request
import urllib.error
from agent import DEFAULT_URL, NoRedirect, measure, CLIENT_USER_AGENT


def normalize_code(value):
    code = re.sub(r"[\s-]+", "", value).lower()
    if not re.fullmatch(r"[a-f0-9]{32}", code):
        raise ValueError("Dán mã 32 ký tự từ website.")
    return code


class InviteClient:
    def __init__(self, mode="windows", request=None, sample=None):
        self.mode = mode
        self.request = request or self._post
        self.sample = sample or measure
        self.device = self.token = ""
        self.expires_at = None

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

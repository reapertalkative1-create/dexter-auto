"""Single-flight monitor connection state; UI-independent, no remote commands."""
import json
import os
import re
import urllib.error
from agent import DEFAULT_URL, issue_code, measure, post
import vault


class ConnectError(Exception):
    def __init__(self, message, retry=False, reset=False):
        super().__init__(message)
        self.retry = retry
        self.reset = reset


def classify(exc):
    if isinstance(exc, ConnectError):
        return exc
    if isinstance(exc, urllib.error.HTTPError):
        status = exc.code
        if status == 403:
            return ConnectError("Cloudflare từ chối kết nối (403). Kiểm tra Access hoặc WAF.")
        if status == 401:
            return ConnectError("Thiết bị chưa được cấp quyền. Kiểm tra cấu hình cấp quyền.")
        if status == 404:
            return ConnectError("Không tìm thấy API. Kiểm tra bản deploy Worker.")
        if status == 429:
            return ConnectError("Máy chủ giới hạn yêu cầu. Đang chờ để thử lại.", retry=True)
        if status == 503:
            return ConnectError("Worker chưa sẵn sàng hoặc chưa cấu hình cấp quyền.", retry=True)
        if status >= 500:
            return ConnectError("Máy chủ đang gặp lỗi. Đang tự kết nối lại.", retry=True)
        return ConnectError("Yêu cầu kết nối bị từ chối. Kiểm tra cấu hình Worker.")
    if isinstance(exc, (OSError, TimeoutError)):
        return ConnectError("Mất kết nối mạng. Đang tự thử lại.", retry=True)
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return ConnectError("Phản hồi không hợp lệ. Kiểm tra bản deploy Worker.")
    return ConnectError("Không thể kết nối. Thử lại hoặc kiểm tra cấu hình.")


def enrollment_from_machine():
    value = os.environ.get("DEXTER_ENROLL_TOKEN", "").strip() or vault.load("enrollment")
    return value if re.fullmatch(r"[a-f0-9]{64}", value or "") else ""


def retry_delay(attempt):
    return min(60, 5 * (2 ** min(max(attempt - 1, 0), 4)))


class Connector:
    def __init__(self, mode="windows", url=DEFAULT_URL, load=None, save=None,
                 remove=None, enroll=None, issue=None, send=None, sample=None):
        self.mode = mode
        self.url = url
        self.load = load or vault.load
        self.save = save or vault.save
        self.remove = remove or vault.delete
        self.enroll = enroll or enrollment_from_machine
        self.issue = issue or issue_code
        self.send = send or post
        self.sample = sample or measure
        self.token = None  # loaded in the background worker, never at UI construction

    def _load_once(self):
        if self.token is None:
            self.token = self.load() or ""

    def _reset(self):
        self.token = ""
        self.remove()

    def generate(self):
        try:
            self._load_once()
            if self.token:
                try:
                    token, code, expiry = self.issue(self.url, self.mode, saved_token=self.token)
                    self.token = token
                    return code, expiry, ""
                except urllib.error.HTTPError as exc:
                    if exc.code not in (401, 404):
                        raise
                    self._reset()
            enrollment = self.enroll()
            if not enrollment:
                raise ConnectError("Chưa cấp quyền lần đầu. Chạy DEXTER-SETUP.exe hoặc SETUP-CONNECT.bat một lần.")
            token, code, expiry = self.issue(self.url, self.mode, enrollment=enrollment)
            self.token = token
            warning = ""
            try:
                self.save(token)
            except (OSError, ValueError):
                warning = "Không lưu được thiết bị; lần mở sau có thể cần đăng ký lại."
            return code, expiry, warning
        except (OSError, ValueError, KeyError, TypeError, ConnectError) as exc:
            raise classify(exc) from None

    def heartbeat(self):
        try:
            self._load_once()
            if not self.token:
                raise ConnectError("Chưa có thiết bị đã đăng ký.", reset=True)
            data = self.sample()
            self.send(self.url, self.mode, "heartbeat", self.token, data)
            return data
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 404):
                self._reset()
                raise ConnectError("Phiên thiết bị đã hết hiệu lực. Đang kết nối lại.", reset=True) from None
            raise classify(exc) from None
        except (OSError, ValueError, KeyError, TypeError, ConnectError) as exc:
            raise classify(exc) from None

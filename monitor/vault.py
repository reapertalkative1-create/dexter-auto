"""Windows current-user DPAPI storage for explicitly provisioned credentials."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import tempfile

TOKEN = re.compile(r"[a-f0-9]{64}\Z")


def path(kind="agent"):
    if kind not in ("agent", "enrollment"):
        raise ValueError("Invalid credential kind")
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "DEXTER" / (kind + ".dpapi")


class Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def crypt(data, encrypt):
    if os.name != "nt":
        raise OSError("DPAPI requires Windows")
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    result = Blob()
    lib = ctypes.WinDLL("crypt32", use_last_error=True)
    fn = lib.CryptProtectData if encrypt else lib.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        free(ctypes.cast(result.pbData, ctypes.c_void_p))


def load(kind="agent"):
    try:
        data = crypt(path(kind).read_bytes(), False).decode("ascii")
        return data if TOKEN.fullmatch(data) else ""
    except (OSError, UnicodeError, ValueError):
        return ""


def save(token, kind="agent"):
    if not TOKEN.fullmatch(token):
        raise ValueError("Invalid agent token")
    data = crypt(token.encode("ascii"), True)
    target = path(kind)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(temp, target)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def delete(kind="agent"):
    try:
        path(kind).unlink(missing_ok=True)
    except OSError:
        pass

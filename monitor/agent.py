"""Outbound read-only DEXTER monitor. No inbound port, account APIs or remote commands."""
import argparse
import getpass
import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request


def validate_url(value):
    p = urllib.parse.urlsplit(value.strip())
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.port not in (None, 443) or p.path not in ("", "/") or p.query or p.fragment:
        raise ValueError("Nhap URL HTTPS cua Worker, khong kem duong dan.")
    return f"https://{p.netloc}"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def post(base, mode, action, auth, data=None):
    req = urllib.request.Request(f"{base}/api/pair/{mode}/{action}", data=json.dumps(data or {}).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + auth})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=12) as res:
        return json.loads(res.read(8192))


def measure():
    start = time.monotonic()
    try:
        with socket.create_connection(("127.0.0.1", 8765), timeout=1):
            online = True
            latency = round((time.monotonic() - start) * 1000, 1)
    except OSError:
        online, latency = False, None
    cpu = ram = None
    try:
        import psutil
        cpu = psutil.cpu_percent(interval=0.15)
        ram = psutil.virtual_memory().percent
    except (ImportError, OSError):
        pass
    return {"online": online, "latency_ms": latency, "cpu_percent": cpu, "ram_percent": ram}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["windows", "vps"])
    p.add_argument("--url", default=os.environ.get("DEXTER_WEB_URL", ""))
    args = p.parse_args()
    try:
        base = validate_url(args.url or input("URL website DEXTER (HTTPS): "))
        enrollment = os.environ.get("DEXTER_ENROLL_TOKEN") or getpass.getpass("BACKEND_ENROLL_TOKEN (64 ky tu hex): ")
        if not re.fullmatch(r"[a-f0-9]{64}", enrollment):
            raise ValueError("Ma dang ky phai la 64 ky tu hex thuong.")
        reg = post(base, args.mode, "register", enrollment)
        agent, code = reg["agent_token"], reg["pair_code"]
        if not re.fullmatch(r"[a-f0-9]{64}", agent) or not re.fullmatch(r"[a-f0-9]{32}", code):
            raise ValueError("Phan hoi dang ky khong hop le.")
    except (ValueError, OSError, KeyError) as exc:
        print("Khong dang ky duoc:", exc)
        return 1
    print("\nMA GHEP NOI (dung mot lan, 10 phut): " + code, flush=True)
    print("Mo web DEXTER, chon dung thiet bi va dan ma. De cua so nay chay.", flush=True)
    print("Agent chi gui trang thai cong TCP va CPU/RAM may; khong gui du lieu Telegram.", flush=True)
    try:
        while True:
            try:
                result = measure()
                post(base, args.mode, "heartbeat", agent, result)
                print("Heartbeat OK | Backend " + ("ONLINE" if result["online"] else "OFFLINE"), flush=True)
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 404):
                    print("Phien agent da bi thay the. Khoi dong lai de ghep noi.", flush=True)
                    return 1
                print("Loi HTTP", exc.code, "- thu lai", flush=True)
            except (OSError, ValueError) as exc:
                print("Mat ket noi - thu lai:", type(exc).__name__, flush=True)
            time.sleep(30)
    except KeyboardInterrupt:
        print("\nDa dung agent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

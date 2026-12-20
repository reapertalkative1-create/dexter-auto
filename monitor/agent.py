"""Shared outbound client helpers for DEXTER monitor connections."""
import json
import socket
import time
import urllib.request


DEFAULT_URL = "https://dexter-auto.finnhr.workers.dev"
CLIENT_USER_AGENT = "DEXTER-Connect/1.0 (+https://github.com/reapertalkative1-create/dexter-auto)"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def measure(port=8765):
    start = time.monotonic()
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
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

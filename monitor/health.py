"""Read-only status companion; never opens the DEXTER database or API."""
import hmac
import json
import os
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def probe():
    started = time.monotonic()
    try:
        with socket.create_connection(('127.0.0.1', 8765), timeout=1):
            return {'online': True, 'latency_ms': round((time.monotonic() - started) * 1000)}
    except OSError:
        return {'online': False, 'latency_ms': None}


def make_handler(token, check=probe):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, status, payload):
            body = json.dumps(payload).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not hmac.compare_digest(self.headers.get('Authorization', '').encode(), ('Bearer ' + token).encode()):
                return self.reply(401, {'error': 'Unauthorized'})
            if self.path != '/health':
                return self.reply(404, {'error': 'Not found'})
            self.reply(200, check())

        def do_POST(self):
            self.reply(405, {'error': 'Read only'})

    return Handler


def main():
    token = os.environ.get('DEXTER_HEALTH_TOKEN', '')
    if len(token) < 32 or not token.isascii() or not token.isalnum():
        raise SystemExit('Set DEXTER_HEALTH_TOKEN to a random alphanumeric secret (32+ characters).')
    with ThreadingHTTPServer(('127.0.0.1', 8766), make_handler(token)) as server:
        print('DEXTER health companion: 127.0.0.1:8766', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()

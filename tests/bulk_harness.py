"""Loopback stand-ins for Telegram and for a shelf of proxies.

The throughput budget is about this process: how fast a batch of session files
is filed, how much memory it costs, how long a proxy sweep takes and whether the
panel poll stays cheap. None of that needs Telegram, and a measurement that
depends on the internet is a measurement that fails on a slow day.

So this module builds the two things the backend talks to:

* session files that are real Telethon SQLite sessions, written directly, so the
  import path does its real work (decode, validate, fingerprint, open);
* a SOCKS5 server on 127.0.0.1 that accepts every CONNECT and dials an echo
  server that answers HTTP 200 the way `_proxy_plain`/`_proxy_https` expect.

The echo server has a plain and a TLS face, because `_proxy_live` tries the TLS
endpoint first. `ca_bundle()` makes the test CA trusted for this process only,
so `ssl.create_default_context()` keeps verifying certificates for real.
"""
import asyncio
import datetime
import os
import socket
import sqlite3
import ssl
import sys
import threading
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control"), str(root / "monitor")]
import backend  # noqa: E402

# The shipped endpoints, kept so a measurement never leaves the module patched.
SHIPPED_ECHO = backend.PROXY_ECHO

# The name the TLS endpoint presents; `_proxy_https` verifies it, so the leaf
# certificate must carry it and the client must trust our CA for it.
TLS_HOST = "cloudflare.com"
# Destinations the fake proxy serves: the TLS face answers the 443 attempt and
# the plain face answers the 80 fallback, exactly as PROXY_ECHO is ordered.
TLS_PORT = 443
PLAIN_PORT = 80


def write_session(path, dc_id, auth_key):
    """One Telethon session file, in the schema this build reads."""
    db = sqlite3.connect(str(path))
    try:
        db.execute("CREATE TABLE sessions(dc_id integer primary key, server_address text,"
                   " port integer, auth_key blob, takeout_id integer)")
        db.execute("CREATE TABLE IF NOT EXISTS version (version integer primary key)")
        db.execute("INSERT OR REPLACE INTO version VALUES (?)", (backend.SESSION_SCHEMA,))
        db.execute("INSERT INTO sessions VALUES (?,?,?,?,NULL)",
                   (dc_id, "149.154.167.51", 443, auth_key))
        db.commit()
    finally:
        db.close()


def make_sessions(folder, count):
    """Write `count` distinct sessions into `folder`, named like the real ones.

    Each file gets its own auth key, so `session_key_id` stays unique and every
    import lands on a fresh slot instead of reusing an earlier row.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for n in range(1, count + 1):
        path = folder / f"slot-{n}.session"
        # 32 bytes of a readable counter: unique, stable, and long enough for
        # session_ok's 16-byte floor.
        key = n.to_bytes(4, "big") + bytes((n * 7 + i) % 256 for i in range(28))
        write_session(path, 2, key)
        paths.append(path)
    return paths


class EchoServer:
    """HTTP 200 on loopback, plain or TLS, plus a SOCKS5 door in front."""

    def __init__(self, tls=False, host=TLS_HOST):
        self.host = host
        self.tls = tls
        self.port = 0
        self._sock = None
        self._context = None

    def start(self, certificate=None, key_file=None):
        if self.tls:
            self._context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self._context.load_cert_chain(str(certificate), str(key_file))
        lsock = socket.socket()
        lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        lsock.bind(("127.0.0.1", 0))
        lsock.listen(256)
        self._sock = lsock
        self.port = lsock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()
        return self

    def _serve(self):
        while True:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            # One thread per connection: a single accept loop made the fake
            # Telegram the bottleneck and measured the harness, not the backend.
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        try:
            sock = (self._context.wrap_socket(conn, server_side=True)
                    if self._context else conn)
            self._answer(sock)
        except Exception:
            try:
                conn.close()
            except OSError:
                pass

    @staticmethod
    def _answer(sock):
        try:
            sock.settimeout(10)
            # Read the request head; the body is never needed.
            head = b""
            while b"\r\n\r\n" not in head and len(head) < 4096:
                chunk = sock.recv(1024)
                if not chunk:
                    break
                head += chunk
            body = b"ip=203.0.113.7\n"
            sock.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n"
                         b"Content-Length: " + str(len(body)).encode() + b"\r\n"
                         b"Connection: close\r\n\r\n" + body)
        finally:
            try:
                sock.close()
            except OSError:
                pass

    def stop(self):
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None


def echo_server():
    """The plain face only: `(host, port, stop)`, matching the plan's helper."""
    server = EchoServer(tls=False).start()
    return "127.0.0.1", server.port, server.stop


def make_ca(folder):
    """A throwaway CA plus a leaf for TLS_HOST; returns (bundle_path, leaf, key)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DEXTER Bulk Test CA")])
    ca_cert = (x509.CertificateBuilder()
               .subject_name(ca_name).issuer_name(ca_name)
               .public_key(ca_key.public_key())
               .serial_number(x509.random_serial_number())
               .not_valid_before(now - datetime.timedelta(days=1))
               .not_valid_after(now + datetime.timedelta(days=2))
               .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
               .sign(ca_key, hashes.SHA256()))
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    leaf_cert = (x509.CertificateBuilder()
                 .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, TLS_HOST)]))
                 .issuer_name(ca_cert.subject)
                 .public_key(leaf_key.public_key())
                 .serial_number(x509.random_serial_number())
                 .not_valid_before(now - datetime.timedelta(days=1))
                 .not_valid_after(now + datetime.timedelta(days=2))
                 .add_extension(x509.SubjectAlternativeName([x509.DNSName(TLS_HOST)]),
                                critical=False)
                 .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]),
                                critical=False)
                 .sign(ca_key, hashes.SHA256()))
    cert_file = folder / "leaf.pem"
    key_file = folder / "leaf.key"
    cert_file.write_bytes(leaf_cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(leaf_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    # The bundle keeps every CA the machine already trusts and adds ours, so
    # verification stays on: nothing is disabled to make the test pass.
    bundle = folder / "bundle.pem"
    parts = [ssl.DER_cert_to_PEM_cert(der)
             for der in ssl.create_default_context().get_ca_certs(binary_form=True)]
    parts.append(ca_cert.public_bytes(serialization.Encoding.PEM).decode("ascii"))
    bundle.write_text("".join(parts), encoding="ascii")
    return bundle, cert_file, key_file


def trust_ca(bundle, folder):
    """Point this process at the bundle. Must run before any TLS context is made."""
    os.environ["SSL_CERT_FILE"] = str(bundle)
    os.environ["SSL_CERT_DIR"] = str(Path(folder))
    return str(bundle)


class Socks5Server:
    """SOCKS5 that accepts any credentials and dials the echo faces.

    Every proxy row in the measurement uses its own username on the same port,
    which keeps the pool a single listener (one backlog, one thread) while still
    exercising the username/password sub-negotiation Telethon would use.
    """

    def __init__(self, routes):
        self.routes = routes          # {destination port: echo port}
        self.port = 0
        self._server = None
        self._loop = None

    async def start(self):
        self._loop = asyncio.get_running_loop()
        self._server = await asyncio.start_server(self._client, "127.0.0.1", 0, backlog=2048)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def _client(self, reader, writer):
        target = None
        try:
            version, count = await reader.readexactly(2)
            if version != 5:
                return
            offered = await reader.readexactly(count)
            if 0x00 in offered:
                writer.write(b"\x05\x00")
            elif 0x02 in offered:
                writer.write(b"\x05\x02")
                await writer.drain()
                await reader.readexactly(1)
                size = (await reader.readexactly(1))[0]
                await reader.readexactly(size)
                size = (await reader.readexactly(1))[0]
                await reader.readexactly(size)
                writer.write(b"\x01\x00")
            else:
                writer.write(b"\x05\xff")
                await writer.drain()
                return
            await writer.drain()
            version, command, _, kind = await reader.readexactly(4)
            if kind == 1:
                await reader.readexactly(4)
            elif kind == 3:
                size = (await reader.readexactly(1))[0]
                await reader.readexactly(size)
            else:
                await reader.readexactly(16)
            port = int.from_bytes(await reader.readexactly(2), "big")
            # Everything is served locally: the requested port picks the face.
            echo = self.routes.get(port) or next(iter(self.routes.values()))
            up_reader, up_writer = await asyncio.open_connection("127.0.0.1", echo)
            target = up_writer
            writer.write(b"\x05\x00\x00\x01" + socket.inet_aton("127.0.0.1")
                         + port.to_bytes(2, "big"))
            await writer.drain()
            await asyncio.gather(self._pump(reader, up_writer),
                                 self._pump(up_reader, writer))
        except (asyncio.IncompleteReadError, ConnectionResetError, OSError):
            pass
        finally:
            for item in (target, writer):
                if item is not None:
                    try:
                        item.close()
                    except Exception:
                        pass

    @staticmethod
    async def _pump(reader, writer):
        try:
            while True:
                chunk = await reader.read(65536)
                if not chunk:
                    break
                writer.write(chunk)
                await writer.drain()
        except (ConnectionResetError, OSError):
            pass
        finally:
            try:
                if writer.can_write_eof():
                    writer.write_eof()
            except Exception:
                pass

    def stop(self):
        if self._server is not None:
            self._server.close()


def proxy_rows(count, socks_port, host="127.0.0.1"):
    """`count` proxy rows that all reach the same fake SOCKS5 server.

    The table's UNIQUE(kind,host,port,user,secret) needs a different username per
    row, which is also how a real shelf of proxies looks.
    """
    return [("socks5", host, socks_port, f"user{n}", "") for n in range(1, count + 1)]


def point_echo_at(host="127.0.0.1", tls_port=None, plain_port=None):
    """Rewrite PROXY_ECHO so the backend checks our loopback faces.

    Order matters: the TLS face is tried first, then the plain one, exactly as
    the shipped constant is ordered.
    """
    entries = []
    if tls_port:
        entries.append((host, TLS_PORT, TLS_HOST, "/cdn-cgi/trace", True))
    if plain_port:
        entries.append((host, PLAIN_PORT, "example.com", "/", False))
    backend.PROXY_ECHO = tuple(entries)
    return backend.PROXY_ECHO


def rest_echo():
    """Put the shipped PROXY_ECHO back after a measurement."""
    backend.PROXY_ECHO = SHIPPED_ECHO
    return backend.PROXY_ECHO


def payload(paths):
    """The panel's shape: a list of {name, content} with base64 session bytes."""
    import base64
    return [{"name": Path(p).name,
             "content": base64.b64encode(Path(p).read_bytes()).decode("ascii")}
            for p in paths]

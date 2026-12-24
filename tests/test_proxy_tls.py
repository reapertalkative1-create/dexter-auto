"""One TLS context per process, not one per proxy.

`_proxy_https` used to build a fresh `ssl.create_default_context()` for every
proxy it checked. That call reads and parses the whole system trust store, which
measured 76 ms on this machine: a sweep of fifteen thousand proxies spent
nineteen minutes rebuilding the same object. A sweep has to reuse it.

The check still verifies certificates for real; only the parsing is shared.
"""
import asyncio
import ssl
import sys
import tempfile
import unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control"), str(root / "monitor"),
                str(root / "tests")]
import backend
import bulk_harness


class ContextReuse(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        folder = Path(self.tmp.name)
        ca, cert, key = bulk_harness.make_ca(folder / "certs")
        bulk_harness.trust_ca(ca, folder / "certs")
        self.tls = bulk_harness.EchoServer(tls=True).start(cert, key)
        self.plain = bulk_harness.EchoServer(tls=False).start()
        self.socks = await bulk_harness.Socks5Server(
            {bulk_harness.TLS_PORT: self.tls.port,
             bulk_harness.PLAIN_PORT: self.plain.port}).start()
        self.row = {"kind": "socks5", "host": "127.0.0.1", "port": self.socks.port,
                    "user": "u", "secret": ""}
        bulk_harness.point_echo_at(tls_port=bulk_harness.TLS_PORT,
                                   plain_port=bulk_harness.PLAIN_PORT)
        backend._TLS_CONTEXT = None
        self.built = 0
        self.original = ssl.create_default_context

    async def asyncTearDown(self):
        bulk_harness.rest_echo()
        self.socks.stop()
        self.tls.stop()
        self.plain.stop()
        backend._TLS_CONTEXT = None
        self.tmp.cleanup()

    def count_contexts(self):
        original = self.original

        def counting(*args, **kwargs):
            self.built += 1
            return original(*args, **kwargs)

        ssl.create_default_context = counting

    async def test_many_checks_build_the_context_once(self):
        self.count_contexts()
        try:
            for _ in range(3):
                ms, ip, country = await backend._proxy_live(self.row, "")
                # Loopback can finish under 1 ms, which rounds to zero; the
                # contract is a non-negative latency and the real exit IP.
                self.assertGreaterEqual(ms, 0)
                self.assertEqual(ip, "203.0.113.7")
        finally:
            ssl.create_default_context = self.original
        self.assertEqual(self.built, 1)

    async def test_a_certificate_that_does_not_verify_is_still_rejected(self):
        # Reuse must not turn verification off: a host the leaf does not name
        # has to fail the handshake with a certificate error, not something else.
        context = backend._tls_context()
        with self.assertRaises(ssl.SSLCertVerificationError):
            await asyncio.to_thread(self._connect, context)

    def _connect(self, context):
        import socket
        sock = socket.create_connection(("127.0.0.1", self.tls.port), timeout=5)
        try:
            context.wrap_socket(sock, server_hostname="wrong.example.com")
        finally:
            sock.close()


if __name__ == "__main__":
    unittest.main()

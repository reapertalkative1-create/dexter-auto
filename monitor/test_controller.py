import unittest
import urllib.error
from controller import Connector, ConnectError, retry_delay


def http_error(code):
    return urllib.error.HTTPError("https://dexter.example", code, "test", {}, None)


class ControllerTests(unittest.TestCase):
    def test_100_automatic_cycles(self):
        for i in range(100):
            with self.subTest(cycle=i+1):
                stored = {}
                removed = []
                calls = []
                code = f"{i:032x}"
                token = "b" * 64
                def issue(url, mode, saved_token="", enrollment=""):
                    calls.append((saved_token, enrollment))
                    if saved_token == "c" * 64:
                        raise http_error(401)
                    self.assertTrue(saved_token == token or enrollment == "a" * 64)
                    return token, code, 123456789
                def save(value):
                    stored["token"] = value
                def remove():
                    removed.append(True)
                    stored.pop("token", None)
                sample = lambda: {"online": True, "latency_ms": 2, "cpu_percent": 12, "ram_percent": 40}
                def sender(url, mode, action, auth, data):
                    self.assertEqual(action, "heartbeat")
                    self.assertEqual(auth, token)
                    self.assertTrue(data["online"])
                make = lambda: Connector(load=lambda: stored.get("token", ""), save=save, remove=remove, enroll=lambda: "a" * 64, issue=issue, send=sender, sample=sample)
                c = make()
                self.assertEqual(c.generate()[:2], (code, 123456789))
                self.assertEqual(calls[-1], ("", "a" * 64))
                self.assertEqual(c.heartbeat()["cpu_percent"], 12)
                c = make()
                self.assertEqual(c.generate()[0], code)
                self.assertEqual(calls[-1], (token, ""))
                stored["token"] = "c" * 64
                c = make()
                self.assertEqual(c.generate()[0], code)
                self.assertTrue(removed)
                self.assertEqual(calls[-1], ("", "a" * 64))
                c.send = lambda *args: (_ for _ in ()).throw(http_error(401))
                with self.assertRaises(ConnectError) as failure:
                    c.heartbeat()
                self.assertTrue(failure.exception.reset)
        print("DEXTER: 100 automated controller cycles completed")

    def test_missing_setup(self):
        c = Connector(load=lambda:"", enroll=lambda:"")
        with self.assertRaises(ConnectError) as failure:
            c.generate()
        self.assertIn("SETUP-CONNECT.bat", str(failure.exception))
        self.assertFalse(failure.exception.retry)

    def test_403_is_not_retried_or_bypassed(self):
        def blocked(*args, **kwargs):
            raise http_error(403)
        c = Connector(load=lambda:"b"*64, enroll=lambda:"a"*64, issue=blocked)
        with self.assertRaises(ConnectError) as failure:
            c.generate()
        self.assertIn("403", str(failure.exception))
        self.assertFalse(failure.exception.retry)

    def test_transient_and_backoff(self):
        for error in (OSError(), http_error(429), http_error(500), http_error(503)):
            def blocked(*args, **kwargs):
                raise error
            c = Connector(load=lambda:"b"*64, issue=blocked)
            with self.assertRaises(ConnectError) as failure:
                c.generate()
            self.assertTrue(failure.exception.retry)
        self.assertEqual([retry_delay(i) for i in range(1,8)], [5,10,20,40,60,60,60])

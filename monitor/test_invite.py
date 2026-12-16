import unittest
from unittest.mock import patch, MagicMock
import urllib.error
from agent import CLIENT_USER_AGENT
from invite_client import InviteClient, normalize_code, explain


class InviteClientTests(unittest.TestCase):
    def test_100_cycles(self):
        for i in range(100):
            calls=[]
            code=f"{i:032x}"
            def request(path,payload,token=""):
                calls.append((path,payload,token))
                return {"id":"a"*64,"agent_token":"b"*64} if path=="claim" else {"ok":True}
            client=InviteClient(request=request,sample=lambda:{"online":True})
            client.connect(code)
            self.assertEqual(calls[0],("claim",{"code":code,"mode":"windows"},""))
            client.heartbeat()
            self.assertEqual(calls[-1][2],"b"*64)
            client.disconnect()
            self.assertFalse(client.token)
    def test_validation(self):
        for code in ("", "a"*31, "g"*32):
            with self.assertRaises(ValueError):normalize_code(code)

    def test_http_identifies_real_application(self):
        with patch("invite_client.urllib.request.build_opener") as build:
            response = MagicMock()
            response.__enter__.return_value.read.return_value = b'{"ok":true}'
            build.return_value.open.return_value = response
            client = InviteClient()
            self.assertEqual(client._post("claim", {"code":"a"*32,"mode":"windows"}), {"ok":True})
            req = build.return_value.open.call_args.args[0]
            self.assertEqual(req.get_header("User-agent"), CLIENT_USER_AGENT)
            self.assertEqual(req.get_header("Accept"), "application/json")
            self.assertIsNone(req.get_header("Authorization"))
            client._post("a"*64+"/heartbeat", {"online":True}, "b"*64)
            req = build.return_value.open.call_args.args[0]
            self.assertEqual(req.get_header("User-agent"), CLIENT_USER_AGENT)
            self.assertEqual(req.get_header("Authorization"), "Bearer "+"b"*64)

    def test_403_reports_safe_ray(self):
        exc=urllib.error.HTTPError("https://example.test",403,"Forbidden",{"CF-Ray":"ab123-SIN","cf-mitigated":"challenge"},None)
        self.assertIn("ab123-SIN",explain(exc))
        self.assertIn("xác minh",explain(exc))
        exc=urllib.error.HTTPError("https://example.test",403,"Forbidden",{"CF-Ray":"invalid token"},None)
        self.assertNotIn("invalid token",explain(exc))

    def test_renewal_and_retry(self):
        replies=[{"id":"a"*64,"agent_token":"b"*64,"expires_at":1000},OSError("network"),{"ok":True,"expires_at":2000}]
        def request(*args):
            result=replies.pop(0)
            if isinstance(result,Exception):raise result
            return result
        client=InviteClient(request=request,sample=lambda:{"online":True})
        client.connect("c"*32)
        self.assertEqual(client.expires_at,1000)
        with self.assertRaises(OSError):client.heartbeat()
        self.assertEqual(client.token,"b"*64)
        client.heartbeat()
        self.assertEqual(client.expires_at,2000)
        client.disconnect()
        self.assertIsNone(client.expires_at)

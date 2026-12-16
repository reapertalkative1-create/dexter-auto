import unittest
from unittest.mock import patch
from agent import validate_url, measure, issue_code, DEFAULT_URL
import hashlib


class AgentTests(unittest.TestCase):
    def test_url(self):
        self.assertEqual(validate_url("https://dexter.example/"), "https://dexter.example")
        for value in ["http://dexter.example", "https://user:pass@dexter.example", "https://dexter.example/x", "https://dexter.example?x=1", "https://dexter.example:8765"]:
            with self.assertRaises(ValueError):
                validate_url(value)

    def test_backend_offline(self):
        with patch("socket.create_connection", side_effect=OSError):
            data = measure()
        self.assertFalse(data["online"])
        self.assertIsNone(data["latency_ms"])
        self.assertEqual(set(data), {"online", "latency_ms", "cpu_percent", "ram_percent"})

    def test_local_code(self):
        with patch("agent.post",return_value={"agent_token":"b"*64,"pair_expires_at":100}) as req:
            token,code,expires=issue_code(DEFAULT_URL,"windows",enrollment="a"*64)
        self.assertEqual(len(code),32)
        self.assertEqual(token,"b"*64)
        self.assertEqual(expires,100)
        self.assertEqual(req.call_args.args[-1],{"pair_hash":hashlib.sha256(code.encode()).hexdigest()})
        self.assertNotIn(code,str(req.call_args))

    def test_refresh(self):
        with patch("agent.post",return_value={"pair_expires_at":200}) as req:
            token,code,expires=issue_code(DEFAULT_URL,"windows",saved_token="b"*64)
        self.assertEqual(req.call_args.args[2],"refresh")
        self.assertEqual(token,"b"*64)

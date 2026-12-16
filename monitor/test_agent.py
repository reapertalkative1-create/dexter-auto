import unittest
from unittest.mock import patch
from agent import validate_url, measure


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

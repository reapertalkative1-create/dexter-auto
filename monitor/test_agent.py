import unittest
from unittest.mock import patch
from agent import measure


class AgentTests(unittest.TestCase):
    def test_backend_offline(self):
        with patch("socket.create_connection", side_effect=OSError):
            data = measure()
        self.assertFalse(data["online"])
        self.assertIsNone(data["latency_ms"])
        self.assertEqual(set(data), {"online", "latency_ms", "cpu_percent", "ram_percent"})

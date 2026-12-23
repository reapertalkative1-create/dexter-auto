"""Worker concurrency is read from the global app.cfg, not hard-coded.

app.cfg holds two whitespace-separated fields (API ID, API Hash) and is read
with split(). Worker tokens ride at the end of the same line, so an old file
still loads and a new one can raise the queues after measurement.
"""
import sys, tempfile, unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control"), str(root / "monitor")]
import backend
from backend import read_config, read_workers, resolve_workers, write_config

KEY = "abcdef0123456789abcdef0123456789"
NEW = "fedcba9876543210fedcba9876543210"


class Workers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "app.cfg"

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, text):
        # Written the way the backend writes it, so DPAPI is applied on Windows
        # exactly as it would be in a real folder.
        backend.atomic(self.path, text.encode("ascii"))

    def test_old_two_field_file_still_reads(self):
        self.put(f"12345 {KEY}")
        self.assertEqual(read_config(self.path), (12345, KEY))
        self.assertEqual(read_workers(self.path), {})

    def test_worker_tokens_are_read_and_old_fields_untouched(self):
        self.put(f"12345 {KEY} workers.proxy=250 workers.bulk=120")
        self.assertEqual(read_config(self.path), (12345, KEY))
        self.assertEqual(read_workers(self.path), {"proxy": 250, "bulk": 120})

    def test_garbage_worker_values_fall_back(self):
        self.put(f"12345 {KEY} workers.proxy=abc workers.bulk=0"
                 " workers.health=99999 workers.spambot=-4")
        self.assertEqual(resolve_workers(read_workers(self.path)), backend.WORKER_DEFAULTS)

    def test_unknown_worker_key_is_ignored(self):
        self.put(f"12345 {KEY} workers.nope=9 workers.import=7")
        self.assertEqual(read_workers(self.path), {"import": 7})

    def test_saving_config_keeps_worker_tokens(self):
        self.put(f"12345 {KEY} workers.proxy=250")
        write_config(self.path, (22222, NEW), read_workers(self.path))
        self.assertEqual(read_config(self.path), (22222, NEW))
        self.assertEqual(read_workers(self.path), {"proxy": 250})

    def test_saving_config_without_workers_writes_a_plain_file(self):
        write_config(self.path, (12345, KEY), {})
        self.assertEqual(read_config(self.path), (12345, KEY))
        self.assertEqual(read_workers(self.path), {})

    def test_limits_are_enforced(self):
        self.assertEqual(backend.WORKER_KEYS, ("proxy", "health", "bulk", "spambot", "import"))
        self.assertEqual(resolve_workers({"proxy": 5000})["proxy"], 800)
        self.assertEqual(resolve_workers({"proxy": 800})["proxy"], 800)
        self.assertEqual(resolve_workers({"import": 200})["import"], 200)
        # Fifty probes together is the shipped width: with AES in C (cryptg) a
        # 50-account wave was measured at 8 s, so the old ten is no longer the
        # stable ceiling. An explicit token may still raise it to the limit.
        self.assertEqual(resolve_workers({})["health"], 50)
        self.assertEqual(resolve_workers({})["spambot"], 50)
        self.assertEqual(resolve_workers({"health": 100})["health"], 100)
        self.assertEqual(resolve_workers({"health": 200})["health"], backend.WORKER_LIMITS["health"])
        # Above the limit is a typo, never a request: it falls back to the default.
        self.assertEqual(resolve_workers({"health": 500})["health"], backend.WORKER_DEFAULTS["health"])
        self.assertEqual(resolve_workers({"spambot": 5000})["spambot"], backend.WORKER_DEFAULTS["spambot"])

    def test_a_broken_file_never_raises(self):
        backend.atomic(self.path, b"\x00\x01 not a config")
        self.assertIsNone(read_config(self.path))
        self.assertEqual(read_workers(self.path), {})


if __name__ == "__main__":
    unittest.main()

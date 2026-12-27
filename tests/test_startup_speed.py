"""Starting up and filling the FORWARD picker must not cost one disk read per account.

Both paths used to walk every stored slot. On a full shelf (50,000 accounts)
that was ~4 s at launch and ~290 ms per picker refresh, while almost every slot
has no per-account config and no session file to show. These tests count the
work instead of timing it, so they cannot pass by accident on a fast machine.
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control"), str(root / "monitor")]
import backend as backend_mod  # noqa: E402

SLOTS = 5000
WITH_CONFIG = 3
WITH_SESSION = 7


class Shelf(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "telegram"
        be = backend_mod.Backend(self.folder)
        rows = [(n, f"Tên {n}", f"user{n}", "saved", 0, "", "", "", "", 0, 0, "")
                for n in range(1, SLOTS + 1)]
        be.registry.db.executemany(
            "INSERT INTO accounts(slot,name,username,state,checked,alias,label,health,"
            "health_note,health_at,health_until,key_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        be.registry.db.commit()
        be.registry.db.close()
        # A handful of accounts really are configured, and a handful really have
        # a session file on disk: the code must still find exactly those.
        for n in range(1, WITH_CONFIG + 1):
            cfg = self.folder / f"config-{n}"
            cfg.mkdir(parents=True)
            (cfg / "app.cfg").write_bytes(backend_mod.protect(b"12345 " + b"a" * 32, True))
        for n in range(1, WITH_SESSION + 1):
            (self.folder / f"slot-{n}.session").write_bytes(b"x" * 64)

    def tearDown(self):
        try:
            self.tmp.cleanup()
        except OSError:
            pass


class Startup(Shelf):
    def test_launch_reads_only_the_configs_that_exist(self):
        real = backend_mod.read_config
        reads = []

        def counting(path):
            if "config-" in str(path):
                reads.append(str(path))
            return real(path)

        with patch.object(backend_mod, "read_config", counting):
            be = backend_mod.Backend(self.folder)
        try:
            self.assertLessEqual(
                len(reads), WITH_CONFIG + 2,
                f"launch opened {len(reads)} per-account config files for {SLOTS} accounts")
            self.assertEqual(WITH_CONFIG, len(be.private))
            for n in range(1, WITH_CONFIG + 1):
                self.assertIn(n, be.private)
        finally:
            be.registry.db.close()


class ForwardPicker(Shelf):
    def test_picker_does_not_load_the_whole_shelf(self):
        be = backend_mod.Backend(self.folder)
        try:
            def refuse():
                raise AssertionError(
                    "the picker turned every stored account into a dict; only the "
                    "accounts with a session file can be offered")

            with patch.object(be.registry, "rows", refuse):
                items = be.forward_saved()
            self.assertEqual(WITH_SESSION, len(items), items)
            self.assertEqual([n for n in range(1, WITH_SESSION + 1)],
                             [item["slot"] for item in items])
        finally:
            be.registry.db.close()

    def test_picker_still_hides_accounts_without_credentials_or_session(self):
        be = backend_mod.Backend(self.folder)
        try:
            (self.folder / "app.cfg").write_bytes(
                backend_mod.protect(b"99999 " + b"b" * 32, True))
            be.config = backend_mod.read_config(self.folder / "app.cfg")
            self.assertTrue(be.config, "the shelf-wide config must apply to every account")
            items = be.forward_saved()
            self.assertEqual([n for n in range(1, WITH_SESSION + 1)],
                             [item["slot"] for item in items])
        finally:
            be.registry.db.close()


if __name__ == "__main__":
    unittest.main()

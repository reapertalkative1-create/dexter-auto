"""The forward account picker is only built for the tab that shows it.

`forward_saved()` walks every account and every session file to answer "which
accounts may the picker offer?". The panel polls once a second, but the picker
lives on the forward tab alone: while the user watches the account list or the
settings, that walk is wasted work at tens of thousands of accounts. The panel
now says which tab it is showing, and only the forward tab pays for the list.
"""
import sys, tempfile, unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control"), str(root / "monitor")]
import backend

KEY = "abcdef0123456789abcdef0123456789"


class User:
    first_name, last_name, username, deleted = "a", "", "", False


class SnapshotForward(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "telegram"
        self.folder.mkdir(parents=True)
        backend.atomic(self.folder / "app.cfg", f"12345 {KEY}".encode("ascii"))
        self.b = backend.Backend(self.folder)
        for n in (1, 2):
            self.b.registry.save(n, User())
            backend.atomic(self.folder / f"slot-{n}.session", b"session")

    def tearDown(self):
        self.b.db.close()
        self.tmp.cleanup()

    def spy(self):
        calls = []
        original = backend.Backend.forward_saved

        def fake(instance):
            calls.append(instance)
            return original(instance)

        backend.Backend.forward_saved = fake
        self.addCleanup(setattr, backend.Backend, "forward_saved", original)
        return calls

    def test_the_account_tab_does_not_walk_the_shelf(self):
        calls = self.spy()
        view = self.b.snapshot()
        self.assertEqual(calls, [])
        self.assertEqual(view["forward"]["saved"], [])
        # The clean cluster list still travels (counters live inside each
        # cluster); only the picker list waits. No mixed top-level counters.
        self.assertEqual(view["forward"]["clusters"], [])
        self.assertEqual(view["forward"]["count"], 0)
        self.assertFalse(view["forward"]["running"])
        self.assertEqual(view["forward"]["phase"], "idle")
        self.assertNotIn("total", view["forward"])

    def test_the_forward_tab_gets_the_picker_list(self):
        calls = self.spy()
        view = self.b.snapshot(view="forward")
        self.assertEqual(len(calls), 1)
        self.assertEqual([a["slot"] for a in view["forward"]["saved"]], [1, 2])

    def test_an_unknown_view_is_treated_as_the_plain_list(self):
        calls = self.spy()
        view = self.b.snapshot(view="nonsense")
        self.assertEqual(calls, [])
        self.assertEqual(view["forward"]["saved"], [])

    def test_the_rest_of_the_snapshot_is_unchanged(self):
        plain = self.b.snapshot()
        forward = self.b.snapshot(view="forward")
        for key in ("total", "stored", "labels", "counts", "max_slots", "bulk"):
            self.assertEqual(plain[key], forward[key])
        self.assertEqual(plain["accounts"], forward["accounts"])


if __name__ == "__main__":
    unittest.main()

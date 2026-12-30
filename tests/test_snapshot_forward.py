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

    def test_compact_manager_skips_queues_and_picker_is_opt_in(self):
        self.b.forward_add([1], "https://t.me/kenh/12", self.b.forward_links("@nhoma"))
        calls = self.spy()
        reads = []
        self.b.db.set_trace_callback(reads.append)
        manager = self.b.snapshot(compact=True)
        self.b.db.set_trace_callback(None)
        self.assertIsNone(manager["forward"])
        self.assertFalse(any("forward_group" in sql for sql in reads))
        cards = self.b.snapshot(view="forward", compact=True)["forward"]
        self.assertEqual(cards["saved"], [])
        self.assertEqual(calls, [])
        picker = self.b.snapshot(view="forward", compact=True, picker=True)["forward"]
        self.assertEqual(picker["slots"], [1, 2])
        self.assertEqual(len(calls), 1)
        self.assertNotIn("items", picker["clusters"][0]["sessions"][0])

    def test_compact_totals_follow_marks_rounds_edits_and_reused_ids(self):
        def totals():
            card = self.b.snapshot(view="forward", compact=True)["forward"]["clusters"][0]
            return card["total"], card["done"], card["skipped"], card["pending"]

        groups = self.b.forward_links("@nhoma\n@nhomb")
        cid = self.b.forward_add([1, 2], "https://t.me/kenh/12", groups)
        self.assertEqual(totals(), (4, 0, 0, 4))
        self.b.forward_mark(1, "username:nhoma", "sent")
        self.b.forward_mark(2, "username:nhomb", "skipped", "Không truy cập được.")
        self.assertEqual(totals(), (4, 1, 1, 2))
        self.b.forward_cycle(1)
        self.assertEqual(totals(), (4, 0, 1, 3))
        self.b.forward_replace(cid, "https://t.me/other/12", groups[:1])
        self.assertEqual(totals(), (2, 0, 0, 2))
        self.b.forward_remove(cid)
        self.b.forward_add([1], "https://t.me/kenh/12", groups[:1])
        self.assertEqual(totals(), (1, 0, 0, 1))
        self.b.forward_clear()
        self.assertEqual(self.b.snapshot(view="forward", compact=True)["forward"]["clusters"], [])

    def test_repeated_compact_reads_only_recount_the_changed_round(self):
        self.b.forward_add([1, 2], "https://t.me/kenh/12", self.b.forward_links("@nhoma\n@nhomb"))
        def count_reads():
            reads = []
            self.b.db.set_trace_callback(reads.append)
            self.b.snapshot(view="forward", compact=True)
            self.b.db.set_trace_callback(None)
            return [sql for sql in reads if "FROM forward_group" in sql]
        count_reads()
        self.assertEqual(count_reads(), [])
        self.b.forward_mark(2, "username:nhoma", "sent")
        self.assertLessEqual(len(count_reads()), 1)
        self.assertEqual(count_reads(), [])

    def test_rebuilding_rounds_does_not_load_details_or_keep_old_counters(self):
        self.b.forward_add([1], "https://t.me/kenh/12", self.b.forward_links("@nhoma\n@nhomb"))
        reads = []
        self.b.db.set_trace_callback(reads.append)
        for _ in range(20):
            self.assertEqual(self.b.forward_cycle(1), 2)
        self.b.db.set_trace_callback(None)
        self.assertFalse(any("SELECT key,link" in sql for sql in reads))
        self.assertLessEqual(len(self.b._forward_totals), 1)
        self.b.forward_clear()
        self.assertEqual(len(self.b._forward_totals), 0)


if __name__ == "__main__":
    unittest.main()

"""Account groups: many accounts per group, many groups per account.

A label is one per account and meant for filtering. A group is the thing the
user seeds from the session list and then ticks in one go on the forward tab,
so an account has to be able to sit in several: the same account can belong to
"ban hang" and to "can dang nhap lai".

Removing a group must never touch the accounts themselves, and the forward
picker must mark an account already owned by a cluster as taken even when it
was ticked through its group.
"""
import sys
import tempfile
import unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control"), str(root / "monitor")]

import backend as backend_mod  # noqa: E402

KEY = "abcdef0123456789abcdef0123456789"


class Group(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "telegram"
        self.folder.mkdir(parents=True)
        backend_mod.atomic(self.folder / "app.cfg", f"12345 {KEY}".encode("ascii"))
        self.b = backend_mod.Backend(self.folder)
        self.reg = self.b.registry
        for n in (1, 2, 3):
            self.account(n)

    def tearDown(self):
        try:
            self.b.db.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except OSError:
            pass

    def account(self, slot):
        with self.b.db:
            self.b.db.execute(
                "INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                " VALUES(?,?,?,'saved',0)", (slot, f"Tài khoản {slot}", f"user{slot}"))
        (self.folder / f"slot-{slot}.session").write_bytes(b"authorized")

    # --- creating and naming ---------------------------------------------

    def test_a_group_starts_empty_and_lists_its_count(self):
        gid = self.reg.group_create("ban-hang")
        self.assertEqual(self.reg.groups(), [{"id": gid, "name": "ban-hang", "count": 0}])

    def test_a_group_name_is_unique_and_trimmed(self):
        self.reg.group_create("  ban-hang  ")
        with self.assertRaises(backend_mod.Problem):
            self.reg.group_create("ban-hang")
        self.assertEqual([g["name"] for g in self.reg.groups()], ["ban-hang"])

    def test_an_empty_name_is_refused(self):
        with self.assertRaises(backend_mod.Problem):
            self.reg.group_create("   ")

    def test_a_group_can_be_renamed(self):
        gid = self.reg.group_create("cu")
        self.reg.group_rename(gid, "moi")
        self.assertEqual([g["name"] for g in self.reg.groups()], ["moi"])

    # --- membership -------------------------------------------------------

    def test_an_account_can_sit_in_two_groups_at_once(self):
        a = self.reg.group_create("ban-hang")
        b = self.reg.group_create("can-dang-nhap")
        self.reg.group_assign(a, [1, 2])
        self.reg.group_assign(b, [2, 3])
        self.assertEqual(sorted(self.reg.group_slots(a)), [1, 2])
        self.assertEqual(sorted(self.reg.group_slots(b)), [2, 3])
        self.assertEqual(self.reg.group_names([2]), {2: ["ban-hang", "can-dang-nhap"]})
        counts = {g["name"]: g["count"] for g in self.reg.groups()}
        self.assertEqual(counts, {"ban-hang": 2, "can-dang-nhap": 2})

    def test_assigning_twice_does_not_duplicate_membership(self):
        gid = self.reg.group_create("ban-hang")
        self.reg.group_assign(gid, [1, 2])
        self.reg.group_assign(gid, [2, 3])
        self.assertEqual(sorted(self.reg.group_slots(gid)), [1, 2, 3])

    def test_an_account_can_be_taken_out_of_a_group(self):
        gid = self.reg.group_create("ban-hang")
        self.reg.group_assign(gid, [1, 2, 3])
        self.reg.group_assign(gid, [2], on=False)
        self.assertEqual(sorted(self.reg.group_slots(gid)), [1, 3])

    def test_unknown_slots_and_groups_are_ignored(self):
        gid = self.reg.group_create("ban-hang")
        self.reg.group_assign(gid, [1, 99])
        self.assertEqual(self.reg.group_slots(gid), [1])
        self.reg.group_assign(9999, [1])
        self.assertEqual(self.reg.group_slots(9999), [])

    # --- removing ---------------------------------------------------------

    def test_removing_a_group_keeps_the_accounts(self):
        gid = self.reg.group_create("ban-hang")
        self.reg.group_assign(gid, [1, 2])
        self.reg.group_remove(gid)
        self.assertEqual(self.reg.groups(), [])
        self.assertEqual(sorted(self.reg.slots()), [1, 2, 3])
        self.assertEqual(self.reg.group_names([1]), {1: []})

    # --- filtering --------------------------------------------------------

    def test_the_list_can_be_filtered_by_group(self):
        gid = self.reg.group_create("ban-hang")
        self.reg.group_assign(gid, [1, 3])
        total, rows = self.reg.page(group=gid)
        self.assertEqual(total, 2)
        self.assertEqual([r["slot"] for r in rows], [1, 3])

    def test_group_and_label_filters_combine(self):
        gid = self.reg.group_create("ban-hang")
        self.reg.group_assign(gid, [1, 2])
        self.reg.annotate(2, "Nick hai", "vip")
        total, rows = self.reg.page(label="vip", group=gid)
        self.assertEqual(total, 1)
        self.assertEqual([r["slot"] for r in rows], [2])

    def test_select_matches_the_group_filter(self):
        gid = self.reg.group_create("ban-hang")
        self.reg.group_assign(gid, [1, 3])
        self.assertEqual(self.reg.select(group=gid), [1, 3])

    def test_search_finds_an_account_by_its_group_name(self):
        gid = self.reg.group_create("ban-hang")
        self.reg.group_assign(gid, [2])
        total, rows = self.reg.page(query="ban-hang")
        self.assertEqual(total, 1)
        self.assertEqual([r["slot"] for r in rows], [2])

    # --- snapshot and forward ---------------------------------------------

    def test_the_snapshot_carries_groups_and_membership(self):
        gid = self.reg.group_create("ban-hang")
        self.reg.group_assign(gid, [1])
        view = self.b.snapshot()
        self.assertEqual(view["groups"], [{"id": gid, "name": "ban-hang", "count": 1}])
        row = [r for r in view["accounts"] if r["slot"] == 1][0]
        self.assertEqual(row["groups"], ["ban-hang"])

    def test_the_forward_picker_can_be_asked_for_one_group(self):
        gid = self.reg.group_create("ban-hang")
        self.reg.group_assign(gid, [1, 2])
        self.b.forward_add(1, "https://t.me/kenh/12", "", self.b.forward_links("https://t.me/nhom1"))
        view = self.b.snapshot(view="forward")
        saved = {a["slot"]: a for a in view["forward"]["saved"]}
        # Every account shares the one API ID/Hash from app.cfg, so all three
        # with a session file are offered, in the group or not.
        self.assertEqual(sorted(saved), [1, 2, 3])
        # The account already in a cluster says which one, so the panel can lock it.
        self.assertEqual(saved[1]["cluster"], 1)
        self.assertEqual(saved[1]["groups"], ["ban-hang"])
        picked = self.b.forward_group_picks(gid)
        self.assertEqual([a["slot"] for a in picked], [1, 2])
        self.assertEqual([a["cluster"] for a in picked], [1, 0])
        out = self.b.forward_start({"do": "group", "group": gid})
        self.assertEqual(out["free"], [2])
        self.assertEqual(out["taken"], [1])

    def test_the_top_slot_session_file_is_still_offered(self):
        top = backend_mod.MAX_SLOTS
        self.account(top)
        gid = self.reg.group_create("cao")
        self.reg.group_assign(gid, [top])
        out = self.b.forward_start({"do": "group", "group": gid})
        self.assertEqual(out["free"], [top])
        self.assertEqual(out["taken"], [])

    def test_a_group_pick_refuses_a_group_that_is_gone(self):
        with self.assertRaises(backend_mod.Problem):
            self.b.forward_start({"do": "group", "group": 999})

    def test_a_group_pick_skips_accounts_without_a_session_file(self):
        gid = self.reg.group_create("ban-hang")
        self.reg.group_assign(gid, [1, 2])
        (self.folder / "slot-2.session").unlink()
        picked = self.b.forward_group_picks(gid)
        self.assertEqual([a["slot"] for a in picked], [1])

    def test_the_forward_form_still_refuses_two_clusters_for_one_account(self):
        gid = self.reg.group_create("ban-hang")
        self.reg.group_assign(gid, [1, 2])
        self.b.forward_add(1, "https://t.me/kenh/12", "", self.b.forward_links("https://t.me/nhom1"))
        with self.assertRaises(backend_mod.Problem):
            self.b.forward_add(1, "https://t.me/kenh/12", "", self.b.forward_links("https://t.me/nhom2"))


class GroupOps(unittest.TestCase):
    """The route the panel posts to: one entry point, validated."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "telegram"
        self.folder.mkdir(parents=True)
        backend_mod.atomic(self.folder / "app.cfg", f"12345 {KEY}".encode("ascii"))
        self.b = backend_mod.Backend(self.folder)
        with self.b.db:
            self.b.db.execute(
                "INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                " VALUES(1,'Một','u','saved',0)")
        (self.folder / "slot-1.session").write_bytes(b"authorized")

    def tearDown(self):
        try:
            self.b.db.close()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except OSError:
            pass

    def test_create_returns_the_new_group(self):
        out = self.b.groups_start({"do": "create", "name": "ban-hang"})
        self.assertEqual(out["group"]["name"], "ban-hang")
        self.assertEqual(len(out["groups"]), 1)

    def test_assign_reports_how_many_moved(self):
        gid = self.b.groups_start({"do": "create", "name": "ban-hang"})["group"]["id"]
        out = self.b.groups_start({"do": "assign", "id": gid, "slots": [1, 2], "on": True})
        self.assertEqual(out["assigned"], 1)
        self.assertIn("1 tài khoản", self.b.notice)

    def test_a_group_message_says_it_came_from_the_account_tab(self):
        # The panel shows a message only on the tab that caused it, so the
        # backend has to name that tab or a rename would surface over the
        # forwarding cards.
        self.b.groups_start({"do": "create", "name": "ban-hang"})
        self.assertEqual(self.b.notice_tab, "manager")
        self.assertEqual(self.b.snapshot()["note_tab"], "manager")

    def test_an_unknown_operation_is_refused(self):
        with self.assertRaises(backend_mod.Problem):
            self.b.groups_start({"do": "bogus"})

    def test_removing_an_unknown_group_is_refused(self):
        with self.assertRaises(backend_mod.Problem):
            self.b.groups_start({"do": "remove", "id": 999})


if __name__ == "__main__":
    unittest.main()

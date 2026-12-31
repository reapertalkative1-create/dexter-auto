"""Several forward clusters, each with its own account, post and group list.

A cluster is one sending account plus the post it shares plus the groups it
shares that post into. Clusters are independent: separate queue, separate
round, separate countdown, separate start/stop. They run side by side with no
hard cap, the way the user asked: the only limit is how many accounts have a
usable session.

These tests use a fake client that records what each connection sent, so an
assertion can tell "cluster A sent this group, cluster B sent that one" apart
without trusting the queue rows alone.
"""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control"), str(root / "monitor")]

import backend as backend_mod  # noqa: E402

KEY = "abcdef0123456789abcdef0123456789"


class Client:
    """Only what the forward loop touches."""

    made = []

    def __init__(self, path, *creds, **opts):
        self.path = path
        self.creds = creds
        self.opts = opts
        self.sent = []
        Client.made.append(self)

    async def connect(self):
        pass

    async def disconnect(self):
        pass

    async def is_user_authorized(self):
        return True

    async def get_entity(self, name):
        return name

    async def __call__(self, request):
        return True

    async def send_message(self, entity, message, **kw):
        self.sent.append(entity)
        return type("Message", (), {"id": len(self.sent)})()

    async def forward_messages(self, entity, message_ids, from_peer=None, **kw):
        self.sent.append(entity)
        return [type("Message", (), {"id": len(self.sent)})()]


class Joining(Client):
    """A client that records joins and can refuse one, the way Telegram does."""

    refusals = {}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.joins = []

    async def __call__(self, request):
        name = str(getattr(request, "channel", ""))
        self.joins.append(name)
        if name in self.refusals:
            raise self.refusals[name]
        return True


class Cluster(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "telegram"
        self.folder.mkdir(parents=True)
        backend_mod.atomic(self.folder / "app.cfg", f"12345 {KEY}".encode("ascii"))
        self.b = backend_mod.Backend(self.folder)
        Client.made = []
        self.b.factory = Client
        self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)
        # A real run rebuilds the round and keeps going for ever. These tests
        # only care about the first pass, so the cluster is stopped at the end
        # of its round instead of starting a fresh one.
        def one_pass(cid):
            self.b.forward_stop(cid)
            return 0
        self.b.forward_cycle = one_pass

    def tearDown(self):
        try:
            self.loop.run_until_complete(self.b.close())
            self.assertFalse(asyncio.all_tasks(self.loop))
        finally:
            self.tmp.cleanup()

    def account(self, slot):
        with self.b.db:
            self.b.db.execute(
                "INSERT OR IGNORE INTO accounts(slot,name,username,state,checked)"
                " VALUES(?,?,?,'saved',0)", (slot, f"Tài khoản {slot}", f"user{slot}"))
        (self.folder / f"slot-{slot}.session").write_bytes(b"authorized")

    def cluster(self, slot, groups, link="https://t.me/kenh/12"):
        self.account(slot)
        return self.b.forward_add(slot, link, self.b.forward_links("\n".join(groups)))

    def run_all(self, seconds=10):
        async def go():
            for _ in range(int(seconds / 0.01)):
                if not any(state.get("running") for state in self.b.forward_runs.values()):
                    return
                await asyncio.sleep(0.01)
            raise AssertionError("forward runs never stopped")
        self.loop.run_until_complete(go())

    def start(self, *cids):
        """_forward_begin starts the task on the running loop, so run it there.

        Every task lives on this one loop, so starting several clusters in one
        call is what keeps them alive together.
        """
        async def go():
            for cid in cids:
                self.b._forward_begin(cid, (0, 0), 0)
        self.loop.run_until_complete(go())
        return [self.b.forward_runs[cid] for cid in cids]

    def test_clusters_are_independent_records(self):
        first = self.cluster(1, ["https://t.me/nhoma1", "https://t.me/nhoma2"], "https://t.me/kenh/101")
        second = self.cluster(2, ["https://t.me/nhomb1", "https://t.me/nhomb2"], "https://t.me/kenh/202")
        self.assertNotEqual(first, second)
        one, two = self.b.forward_cluster(first), self.b.forward_cluster(second)
        self.assertEqual(one["sessions"][0]["slot"], 1)
        self.assertEqual(one["link"], "https://t.me/kenh/101")
        self.assertEqual(two["sessions"][0]["slot"], 2)
        self.assertEqual(two["link"], "https://t.me/kenh/202")
        self.assertEqual({i["key"] for i in one["sessions"][0]["items"]},
                         {"username:nhoma1", "username:nhoma2"})
        self.assertEqual({i["key"] for i in two["sessions"][0]["items"]},
                         {"username:nhomb1", "username:nhomb2"})

    def test_two_clusters_send_at_the_same_time_to_their_own_groups(self):
        first = self.cluster(1, ["https://t.me/nhoma1", "https://t.me/nhoma2"])
        second = self.cluster(2, ["https://t.me/nhomb1", "https://t.me/nhomb2"])
        self.start(first, second)
        # Both runs alive together: that is what "song song" means here.
        self.assertEqual(2, len(self.b.forward_tasks))
        self.assertTrue(all(not task.done() for task in self.b.forward_tasks.values()))
        self.run_all()
        sent = [set(client.sent) for client in Client.made]
        self.assertIn({"nhoma1", "nhoma2"}, sent, sent)
        self.assertIn({"nhomb1", "nhomb2"}, sent, sent)
        # No group was sent by both connections.
        for one in sent:
            for other in sent:
                if one is not other:
                    self.assertFalse(one & other, (one, other))

    def test_stopping_one_cluster_leaves_the_other_running(self):
        first = self.cluster(1, ["https://t.me/nhoma1", "https://t.me/nhoma2", "https://t.me/nhoma3"])
        second = self.cluster(2, ["https://t.me/nhomb1", "https://t.me/nhomb2", "https://t.me/nhomb3"])
        # A slow gap keeps both runs alive while the stop is asked for.
        self.start(first, second)
        self.b.forward_stop(first)
        self.run_all()
        self.assertFalse(self.b.forward_cluster(first)["running"])
        self.assertEqual("paused", self.b.forward_cluster(first)["phase"])
        done_a = self.b.forward_cluster(first)["done"]
        self.assertLess(done_a, 3, "the stopped cluster kept sending")
        second_view = self.b.forward_cluster(second)
        self.assertEqual(3, second_view["total"])
        self.assertGreaterEqual(sum(len(c.sent) for c in Client.made), 3)

    def test_a_public_group_is_joined_before_the_post_is_sent(self):
        # These are the links the user pastes: public groups by name. Telegram
        # refuses a send from an account that is not in the group, so the group
        # has to be joined first instead of being skipped.
        self.b.factory = Joining
        cid = self.cluster(1, ["https://t.me/asd123121233", "https://t.me/gfhfgh123132132"])
        self.start(cid)
        self.run_all()
        client = Client.made[0]
        self.assertEqual({"asd123121233", "gfhfgh123132132"}, set(client.joins))
        self.assertEqual({"asd123121233", "gfhfgh123132132"}, set(client.sent))
        self.assertEqual(2, self.b.forward_cluster(cid)["done"])

    def test_a_group_that_refuses_joining_is_skipped_and_the_run_goes_on(self):
        Joining.refusals = {"nhomday": backend_mod.errors.ChannelsTooMuchError(request=None)}
        self.addCleanup(setattr, Joining, "refusals", {})
        self.b.factory = Joining
        cid = self.cluster(1, ["https://t.me/nhomday", "https://t.me/nhomthu"])
        self.start(cid)
        self.run_all()
        rows = {r["key"]: r for r in self.b.forward_cluster(cid)["sessions"][0]["items"]}
        self.assertEqual("skipped", rows["username:nhomday"]["state"])
        self.assertIn("giới hạn", rows["username:nhomday"]["note"])
        self.assertEqual("sent", rows["username:nhomthu"]["state"])

    def test_joining_is_remembered_so_a_round_does_not_join_again(self):
        self.b.factory = Joining
        cid = self.cluster(1, ["https://t.me/nhoma1"])
        self.start(cid)
        self.run_all()
        client = Client.made[0]
        self.assertEqual(["nhoma1"], client.joins)
        # A new round of the same cluster sends to the same group again; it must
        # not ask Telegram to join a group this account is already in.
        self.loop.run_until_complete(self.b._forward_chat(client, 1, "username:nhoma1"))
        self.assertEqual(["nhoma1"], client.joins)

    def test_one_account_cannot_own_two_clusters(self):
        self.cluster(1, ["https://t.me/nhoma1"])
        with self.assertRaises(backend_mod.Problem):
            self.cluster(1, ["https://t.me/nhomb1"])

    def test_the_only_limit_is_usable_accounts(self):
        made = [self.cluster(slot, [f"https://t.me/nhom{slot}"]) for slot in (1, 2, 3, 4, 5)]
        self.assertEqual(5, len(self.b.forward_clusters()))
        self.start(*made)
        self.assertEqual(5, len(self.b.forward_tasks))
        self.run_all()
        for cid in made:
            view = self.b.forward_cluster(cid)
            self.assertEqual(1, view["done"], view)

    def test_clearing_one_cluster_keeps_the_others(self):
        first = self.cluster(1, ["https://t.me/nhoma1"])
        second = self.cluster(2, ["https://t.me/nhomb1"])
        self.b.forward_remove(first)
        self.assertEqual([second], self.b.forward_clusters())
        self.assertEqual(1, len(self.b.forward_cluster(second)["sessions"][0]["items"]))

    def test_each_cluster_keeps_its_own_round(self):
        first = self.cluster(1, ["https://t.me/nhoma1"])
        second = self.cluster(2, ["https://t.me/nhomb1"])
        self.start(first, second)
        self.run_all()
        one = self.b.forward_cluster(first)
        two = self.b.forward_cluster(second)
        # One counter per cluster: they never share a round number, and each
        # cluster's rows live under its own round.
        self.assertNotEqual(one["sessions"][0]["round"], two["sessions"][0]["round"])
        self.assertEqual(len(one["sessions"][0]["items"]), 1)
        self.assertEqual(len(two["sessions"][0]["items"]), 1)
        self.assertEqual("username:nhoma1", one["sessions"][0]["items"][0]["key"])
        self.assertEqual("username:nhomb1", two["sessions"][0]["items"][0]["key"])

    def test_cluster_messages_are_tagged_for_the_forward_tab(self):
        # The panel only shows a message on the tab that caused it, so the
        # "created clusters" line has to carry the forward tag. It is written by
        # the form route, which is what the dialog posts to.
        self.account(1)
        self.b.forward_check({"slots": [1], "link": "https://t.me/kenh/9",
                              "groups": "https://t.me/nhoma1"})
        self.assertTrue(self.b.notice)
        self.assertEqual(self.b.notice_tab, "forward")
        self.assertEqual(self.b.snapshot()["note_tab"], "forward")

    def test_legacy_single_queue_still_reads_cluster_zero(self):
        cid = self.cluster(1, ["https://t.me/nhoma1", "https://t.me/nhoma2"])
        self.assertGreater(cid, 0)
        self.assertEqual("https://t.me/kenh/12", self.b.forward_restore()["link"])
        self.assertEqual({"username:nhoma1", "username:nhoma2"},
                         {r["key"] for r in self.b.forward_rows(self.b.forward_restore()["round"])})
        self.assertEqual(cid, self.b.forward_clusters()[0])

    def test_skipped_group_does_not_write_a_top_notice(self):
        Joining.refusals = {"nhomday": backend_mod.errors.ChannelsTooMuchError(request=None)}
        self.addCleanup(setattr, Joining, "refusals", {})
        self.b.factory = Joining
        cid = self.cluster(1, ["https://t.me/nhomday", "https://t.me/nhomthu"])
        seen = []
        skip = self.b._forward_skip
        def spy(state, round_no, row, note):
            result = skip(state, round_no, row, note)
            seen.append((self.b.notice_tab, self.b.notice))
            return result
        self.b._forward_skip = spy
        self.b.notice_tab = ""
        self.b.notice = ""
        self.start(cid)
        self.run_all()
        self.assertTrue(seen, "no group was skipped")
        for tab, notice in seen:
            self.assertNotIn("Bỏ qua", notice)
            self.assertNotIn("nhomday", notice)

    def test_retry_does_not_put_a_group_link_in_the_notice(self):
        class Flaky(Client):
            failed = False
            async def forward_messages(self, entity, message_ids, from_peer=None, **kw):
                if entity == "nhomday" and not Flaky.failed:
                    Flaky.failed = True
                    raise ConnectionError("rớt mạng")
                return await super().forward_messages(entity, message_ids, from_peer, **kw)
        self.b.factory = Flaky
        cid = self.cluster(1, ["https://t.me/nhomday", "https://t.me/nhomthu"])
        notes = []
        wait = self.b._forward_wait
        async def spy(state, seconds):
            notes.append((self.b.notice_tab, self.b.notice))
            await wait(state, seconds)
        self.b._forward_wait = spy
        self.start(cid)
        self.run_all()
        self.assertTrue(notes)
        for _tab, notice in notes:
            self.assertNotIn("nhomday", notice)
            self.assertNotIn("http", notice)

    def test_disconnected_client_reconnect_keeps_top_notice_quiet(self):
        cid = self.cluster(1, ["https://t.me/nhoma1"])
        client = Client("x", "", "")
        client.connected = False
        client.is_connected = lambda: client.connected
        async def connect():
            client.connected = True
        client.connect = connect
        self.b.notice_tab = ""
        self.b.notice = ""
        result = self.loop.run_until_complete(self.b._forward_connect(client))
        self.assertTrue(result)
        self.assertEqual("", self.b.notice)


if __name__ == "__main__":
    unittest.main()

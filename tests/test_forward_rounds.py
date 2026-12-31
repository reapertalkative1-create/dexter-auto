"""Ten full rounds of one cluster: 4 groups, looped 10 times.

The live run on the user's machine reached round 33, so the round loop is the
part that matters when a post has to keep going into the same groups. This
walks exactly that shape with the gaps set to zero and a fake client, so the
count is what the loop promises and not a guess from a partial run.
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
    """Records every send, keyed by the group it went to."""

    made = []

    def __init__(self, path, *creds, **opts):
        self.path = path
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


class Rounds(unittest.TestCase):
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

    def test_four_groups_loop_ten_times(self):
        groups = ["https://t.me/asd123121233", "https://t.me/q4e65q",
                  "https://t.me/dada54654654156", "https://t.me/gfhfgh123132132"]
        self.account(1)
        cid = self.b.forward_add(1, "https://t.me/kenh/12",
                                 self.b.forward_links("\n".join(groups)))
        # Count the real cycles instead of cutting them short: the loop must
        # rebuild the same four groups ten times and then be stopped.
        cycles = []
        real_cycle = self.b.forward_cycle

        def counting(cid_):
            total = real_cycle(cid_)
            cycles.append(total)
            if len(cycles) >= 10:
                self.b.forward_stop(cid_)
            return total

        self.b.forward_cycle = counting

        async def go():
            self.b._forward_begin(cid, (0, 0), 0)
            for _ in range(20000):
                state = self.b.forward_runs.get(cid) or {}
                if not state.get("running"):
                    return
                await asyncio.sleep(0.005)
            raise AssertionError("the run never stopped")

        self.loop.run_until_complete(go())

        sent = Client.made[0].sent
        self.assertEqual(10, len(cycles), cycles)
        self.assertEqual([4] * 10, cycles)
        # Ten rounds of four groups: forty sends, ten to each group.
        self.assertEqual(40, len(sent), sent)
        for name in ("asd123121233", "q4e65q", "dada54654654156", "gfhfgh123132132"):
            self.assertEqual(10, sent.count(name), name)
        rows = self.b.forward_cluster(cid)
        self.assertEqual(4, rows["total"], rows)
        self.assertEqual(4, rows["pending"], rows)


if __name__ == "__main__":
    unittest.main()

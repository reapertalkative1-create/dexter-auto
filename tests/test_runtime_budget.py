"""Offline regression checks for long-running DEXTER sessions."""
import asyncio
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_local import Fake, ForwardFake, backend_module as backend
from telethon import types
from telethon._updates.session import SessionState


class RuntimeBudget(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b = backend.Backend(Path(tmp.name))
        self.addAsyncCleanup(self.b.close)
        self.b.config = (12345, "a" * 32)
        self.path = self.b.folder / "slot-1.session"
        self.path.write_bytes(b"authorized")
        self.cid = self.b.forward_add([1], "https://t.me/kenh/12",
                                      self.b.forward_links("@nhoma\n@nhomb"))
        self.session = self.b.forward_sessions(self.cid)[0]
        self.sid = self.session["id"]

    async def start(self, factory=ForwardFake):
        self.b.factory = factory
        ForwardFake.reset(self.b)
        self.b.forward_start({"do": "start", "id": self.cid})
        task = self.b.forward_tasks[self.sid]
        self.addAsyncCleanup(self.finish, task)
        async with asyncio.timeout(3):
            while not ForwardFake.sends:
                await asyncio.sleep(.01)
        return task, Fake.opened[-1]

    @staticmethod
    async def finish(task):
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def test_forward_uses_rpc_replies_without_subscribing_to_other_chats(self):
        _, client = await self.start()
        self.assertIs(client.opts.get("receive_updates", True), False)
        self.assertEqual(ForwardFake.forwards[0][1:], (12, "kenh"))

    async def test_login_releases_the_previous_held_socket(self):
        old = Fake(self.path)
        old._no_updates = True
        await old.connect()
        self.b.clients[1] = old
        self.b.factory = Fake
        result = await self.b.run("login", 1, "qr", False)
        self.assertTrue(result["ok"], result)
        self.assertFalse(old.is_connected())
        self.assertTrue(self.b.clients[1].is_connected())

    async def test_login_stops_listening_after_authorization(self):
        class Login(Fake):
            async def set_receive_updates(self, enabled):
                self._no_updates = not enabled

        self.b.factory = Login
        result = await self.b.run("login", 1, "qr", False)
        self.assertTrue(result["ok"], result)
        client = self.b.clients[1]
        self.assertTrue(client.opts.get("receive_updates"))
        self.assertTrue(getattr(client, "_no_updates", False))

    async def test_rpc_client_drains_own_updates_without_fetching_idle_history(self):
        # Telethon 1.42 asks for history after 900 s even with receive_updates
        # disabled. Exercise the real client with an expired clock and intercept
        # requests before the network. RPC replies also put a copy on this queue.
        requests = []

        class Offline(self.b.factory):
            def is_connected(self):
                return True

            async def __call__(self, request, *args, **kwargs):
                requests.append(type(request).__name__)
                await asyncio.Future()

        for login in (False, True):
            with self.subTest(after_login=login):
                requests.clear()
                c = Offline(None, 12345, "a" * 32, receive_updates=login)
                now = datetime.now(timezone.utc)
                c._message_box.load(SessionState(0, 0, 0, 5, 0, int(now.timestamp()), 0, 0), [])
                if login:
                    c._updates_handle = asyncio.create_task(c._update_loop())
                    await asyncio.sleep(0)
                    await c.set_receive_updates(False)
                for entry in c._message_box.map.values():
                    entry.deadline = 0
                if not login:
                    c._updates_handle = asyncio.create_task(c._update_loop())
                try:
                    for _ in range(64):
                        c._sender._store_own_updates(types.Updates([], [], [], now, 0))
                    for _ in range(10):
                        await asyncio.sleep(0)
                    self.assertEqual(requests, [])
                    self.assertTrue(c._updates_queue.empty())
                finally:
                    await self.finish(c._updates_handle)

    async def test_long_wait_sleeps_until_due_and_reads_remaining_time_on_demand(self):
        state = dict(running=True, hold="flood", next_in=180)
        self.b.forward_runs[self.sid] = state
        delays, remaining = [], []
        now = 1200.0
        clock = SimpleNamespace(monotonic=lambda: now, time=lambda: now)

        async def sleep(seconds):
            nonlocal now
            delays.append(seconds)
            now = 1290.25
            remaining.append(self.b.forward_cluster(self.cid)["sessions"][0]["next_in"])
            now = 1380.0

        with patch.object(backend, "time", clock), patch.object(backend.asyncio, "sleep", sleep):
            await self.b._forward_wait(state, 180)
        self.assertEqual(delays, [180])
        self.assertEqual(remaining, [90])
        self.assertEqual(self.b.forward_cluster(self.cid)["sessions"][0]["next_in"], 0)

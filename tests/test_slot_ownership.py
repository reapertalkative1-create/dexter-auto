"""Account operations must not outlive or take over a forwarding slot."""
import asyncio
import base64
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from test_local import Fake, ForwardFake, backend_module as backend, session_b64


class SlotOwnership(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b = backend.Backend(Path(tmp.name), ForwardFake)
        self.addAsyncCleanup(self.b.close)
        self.b.config = (12345, "a" * 32)
        ForwardFake.reset(self.b)
        with self.b.db:
            self.b.db.executemany("INSERT INTO accounts(slot,name,state) VALUES(?, '', 'saved')",
                                  [(1,), (2,)])
        self.files = {n: self.b.folder / f"slot-{n}.session" for n in (1, 2)}
        for path in self.files.values():
            path.write_bytes(b"authorized")
        self.groups = self.b.forward_links("@nhoma\n@nhomb")
        self.cid = self.b.forward_add([2], "https://t.me/kenh/12", self.groups)
        self.sid = self.b.forward_sessions(self.cid)[0]["id"]

    async def run_cluster(self):
        self.b.forward_start({"do": "start", "id": self.cid})
        async with asyncio.timeout(2):
            while not ForwardFake.sends:
                await asyncio.sleep(.005)
        return self.b.forward_tasks[self.sid]

    async def test_forget_drains_the_running_member_before_releasing_its_slot(self):
        entered, release = asyncio.Event(), asyncio.Event()

        class Slow(ForwardFake):
            async def disconnect(self):
                entered.set()
                await release.wait()
                await super().disconnect()

        self.b.factory = Slow
        task = await self.run_cluster()
        client = Fake.opened[-1]
        removal = asyncio.create_task(self.b.forget(2))
        try:
            await asyncio.wait([removal], timeout=.05)
            self.assertFalse(removal.done(), "the private copy is still connected")
            await asyncio.wait_for(entered.wait(), 1)
            self.assertTrue(self.files[2].is_file())
            self.assertEqual(self.b.next_free(), 3)
            with self.assertRaises(backend.Problem):
                self.b.forward_start({"do": "start", "id": self.cid})
        finally:
            release.set()
            await removal
        self.assertTrue(task.done())
        self.assertFalse(client.is_connected())
        self.assertFalse(client.path.exists())
        self.assertFalse(self.files[2].exists())
        self.assertFalse(self.b.forward_clusters())
        self.assertEqual(self.b.next_free(), 2)
        self.assertEqual(self.b.db.execute("SELECT COUNT(*) FROM forward_group").fetchone()[0], 0)

    async def test_bulk_forget_removes_paused_member_but_keeps_running_sibling(self):
        other = self.b.forward_session_add(self.cid, 1)
        await self.run_cluster()
        sibling = self.b.forward_tasks[other]
        async with asyncio.timeout(2):
            while len(ForwardFake.sends) < 2:
                await asyncio.sleep(.005)
        self.b.forward_stop(self.cid, self.sid)
        self.assertEqual(await self.b.forget_many({"slots": [2]}), 1)
        self.assertEqual(self.b.registry.slots(), {1})
        self.assertEqual(self.b._forward_accounts(), {1: self.cid})
        self.assertEqual(self.b.forward_cluster(self.cid)["done"], 1)
        self.assertFalse(sibling.done())
        self.assertEqual(self.b.next_free(), 2)
        self.assertEqual(self.b.db.execute("SELECT COUNT(*) FROM forward_group").fetchone()[0], 2)

    async def test_forget_removes_a_proxy_binding_before_slot_reuse(self):
        with self.b.db:
            self.b.db.execute("INSERT INTO bindings(slot,proxy) VALUES(1,123)")
        await self.b.forget(1)
        self.assertFalse(self.b.registry.proxy_bindings())

    async def test_legacy_orphan_cannot_be_handed_to_a_new_account(self):
        # The previous version allowed forgetting an assigned slot.
        self.b.registry.remove(2)
        self.files[2].unlink()
        self.assertEqual(self.b.next_free(), 3)
        self.b.forward_remove(self.cid)
        self.assertEqual(self.b.next_free(), 2)

    async def test_cannot_assign_an_account_while_forget_closes_its_client(self):
        entered, release = asyncio.Event(), asyncio.Event()

        class Held(Fake):
            async def disconnect(self):
                entered.set()
                await release.wait()
                await super().disconnect()

        held = self.b.clients[1] = Held(self.files[1])
        await held.connect()
        removal = asyncio.create_task(self.b.forget(1))
        try:
            await asyncio.wait_for(entered.wait(), 1)
            with self.assertRaises(backend.Problem):
                self.b.forward_check({"slot": 1, "groups": "@other", "link": "https://t.me/other/3"})
        finally:
            release.set()
            await removal
        self.assertFalse(held.is_connected())
        self.assertEqual(self.b.next_free(), 1)

    async def test_forward_closes_held_connection_before_copy(self):
        old = self.b.clients[2] = Fake(self.files[2])
        await old.connect()
        copied_while_live = []
        copy = self.b._copy_session

        def track(source, target):
            copied_while_live.append(old.is_connected())
            return copy(source, target)

        self.b._copy_session = track
        await self.run_cluster()
        self.assertEqual(copied_while_live, [False])
        self.assertNotIn(2, self.b.clients)
        self.assertFalse(old.logged_out)

    async def test_account_actions_are_refused_while_a_private_copy_is_live(self):
        await self.run_cluster()
        for op in ("check", "restore", "login", "import"):
            with self.subTest(op=op), self.assertRaises(backend.Problem):
                self.b.start(op, 2)
        with self.assertRaises(backend.Problem):
            self.b.bulk_start({"op": "health", "slots": [2]})
        with self.assertRaises(backend.Problem):
            await self.b.probe(2)
        self.assertNotIn(2, self.b.clients)
        self.assertTrue(self.b.forward_cluster(self.cid)["running"])

    async def test_removed_forward_job_keeps_the_slot_until_fully_closed(self):
        release = asyncio.Event()

        class Slow(ForwardFake):
            async def disconnect(self):
                await release.wait()
                await super().disconnect()

        self.b.factory = Slow
        task = await self.run_cluster()
        self.b.forward_remove(self.cid)
        try:
            with self.assertRaises(backend.Problem):
                self.b.start("restore", 2)
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)
        self.b.start("restore", 2)
        await self.b.tasks[2]
        self.assertTrue(self.b.clients[2].is_connected())

    async def test_health_check_reserves_its_slot_before_first_await(self):
        self.b.factory = Fake
        self.b.bulk_start({"op": "health", "slots": [2]})
        with self.assertRaises(backend.Problem):
            self.b.forward_start({"do": "start", "id": self.cid})
        with self.assertRaises(backend.Problem):
            self.b.start("check", 2)
        await self.b.bulk_task
        self.assertFalse(self.b.forward_tasks)
        self.b.factory = ForwardFake
        await self.run_cluster()

    async def test_busy_second_account_cannot_reset_or_start_the_first(self):
        self.b.forward_session_add(self.cid, 1)
        self.b.forward_mark(1, "username:nhoma", "sent")
        self.b.start("check", 1)
        with self.assertRaises(backend.Problem):
            self.b.forward_start({"do": "start", "id": self.cid})
        self.assertFalse(self.b.forward_tasks)
        self.assertEqual(self.b.forward_cluster(self.cid)["done"], 1)
        await self.b.tasks[1]

    async def test_a_busy_last_member_leaves_the_cluster_untouched_when_forgetting(self):
        self.b.start("restore", 2)
        with self.assertRaises(backend.Problem):
            await self.b.forget_many({"slots": [1, 2]})
        self.assertEqual(self.b.registry.slots(), {1, 2})
        await self.b.tasks[2]

    def import_data(self):
        content = session_b64(7)
        raw = base64.b64decode(content)
        self.files[2].write_bytes(raw)
        with self.b.db:
            self.b.db.execute("UPDATE accounts SET key_id=? WHERE slot=2",
                              (backend.session_key_id(raw),))
        return {"name": "test.session", "content": content}

    async def test_reimport_cannot_write_or_duplicate_a_forwarding_slot(self):
        data = self.import_data()
        await self.run_cluster()
        with self.assertRaises(backend.Problem):
            await self.b.import_session(data)
        self.assertEqual(self.b.registry.slots(), {1, 2})
        self.assertFalse(self.b.tasks)

    async def test_reimport_drains_a_held_client_and_owns_the_file_during_write(self):
        data = self.import_data()
        old = self.b.clients[2] = Fake(self.files[2])
        await old.connect()
        self.b.factory = Fake
        entered, release = threading.Event(), threading.Event()
        write = backend.write_session

        def blocked(path, raw):
            entered.set()
            if not release.wait(4):
                raise TimeoutError
            write(path, raw)

        with patch.object(backend, "write_session", blocked):
            job = asyncio.create_task(self.b.import_session(data))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                self.assertFalse(old.is_connected())
                with self.assertRaises(backend.Problem):
                    self.b.forward_start({"do": "start", "id": self.cid})
                with self.assertRaises(backend.Problem):
                    self.b.start("login", 2)
                with self.assertRaises(backend.Problem):
                    await self.b.forget(2)
            finally:
                release.set()
                slot = await job
        self.assertEqual(slot, 2)
        # All fake RPCs can finish before the file-writing task wakes us.
        await asyncio.gather(*self.b.tasks.values())
        self.assertTrue(self.b.last_result[slot]["ok"])
        self.assertTrue(self.b.clients[2].is_connected())
        self.assertFalse(self.b.reserved)

    async def test_two_imports_of_one_key_cannot_claim_different_slots(self):
        data = {"name": "same.session", "content": session_b64(9)}
        entered, release = threading.Event(), threading.Event()
        write = backend.write_session

        def blocked(path, raw):
            if not entered.is_set():
                entered.set()
                if not release.wait(4):
                    raise TimeoutError
            write(path, raw)

        with patch.object(backend, "write_session", blocked):
            first = asyncio.create_task(self.b.import_session(data))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                with self.assertRaises(backend.Problem):
                    await self.b.import_session(data)
            finally:
                release.set()
                slot = await first
        await asyncio.gather(*self.b.tasks.values())
        self.assertTrue(self.b.last_result[slot]["ok"])
        self.assertEqual(self.b.registry.slots(), {1, 2, 3})

    async def test_cancelled_reimport_keeps_the_existing_member_and_file(self):
        data = self.import_data()
        entered = asyncio.Event()

        class Waiting(Fake):
            async def connect(self):
                entered.set()
                await asyncio.Future()

        self.b.factory = Waiting
        await self.b.import_session(data)
        await asyncio.wait_for(entered.wait(), 1)
        job = self.b.tasks[2]
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)
        self.assertTrue(self.files[2].is_file())
        self.assertIn(2, self.b.registry.slots())
        self.assertEqual(self.b._forward_accounts(), {2: self.cid})

    async def test_cancelled_write_finishes_before_releasing_an_import_slot(self):
        data = {"name": "new.session", "content": session_b64(9)}
        entered, release = threading.Event(), threading.Event()
        write = backend.write_session

        def blocked(path, raw):
            entered.set()
            if not release.wait(4):
                raise TimeoutError
            write(path, raw)

        with patch.object(backend, "write_session", blocked):
            job = asyncio.create_task(self.b.import_session(data))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                job.cancel()
                await asyncio.wait([job], timeout=.05)
                self.assertEqual(self.b.next_free(), 4)
            finally:
                release.set()
                await asyncio.gather(job, return_exceptions=True)
        self.assertEqual(self.b.next_free(), 3)
        self.assertFalse((self.b.folder / "slot-3.session").exists())

    async def test_import_keeps_slot_during_transient_retry(self):
        entered, release = asyncio.Event(), asyncio.Event()
        sleep = asyncio.sleep

        async def pause(delay):
            if delay == 5:
                entered.set()
                await release.wait()
            else:
                await sleep(delay)

        class Flaky(Fake):
            async def connect(self):
                if not entered.is_set():
                    raise ConnectionError()
                await super().connect()

        self.b.factory = Flaky
        with patch.object(backend.asyncio, "sleep", pause):
            self.b.start("import", 2)
            job = self.b.tasks[2]
            try:
                await asyncio.wait_for(entered.wait(), 1)
                with self.assertRaises(backend.Problem):
                    self.b.forward_start({"do": "start", "id": self.cid})
            finally:
                release.set()
                await job
        self.assertTrue(self.b.clients[2].is_connected())

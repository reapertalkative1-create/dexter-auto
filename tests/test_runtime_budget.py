"""Offline regression checks for long-running DEXTER sessions."""
import asyncio
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_local import Fake, ForwardFake, backend_module as backend
from telethon import events, functions, types
from telethon._updates.session import SessionState


class SilentWire:
    """Transport that connects and accepts packets but never replies."""

    def __init__(self):
        self.reading = asyncio.Event()
        self.written = asyncio.Event()
        self.connecting = asyncio.Event()
        self.allowed = asyncio.Event()
        self.allowed.set()

    async def connect(self, timeout=None):
        self.connecting.set()
        await self.allowed.wait()
        self._connected = True

    async def disconnect(self):
        self._connected = False

    async def send(self, packet):
        self.written.set()

    async def recv(self):
        self.reading.set()
        await asyncio.Future()

    async def drop(self, client):
        self.reading.clear()
        self.written.clear()
        client._sender._start_reconnect(ConnectionError("offline"))
        await asyncio.wait_for(self.reading.wait(), 1)
        await asyncio.sleep(0)


class RuntimeBudget(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b = backend.Backend(Path(tmp.name))
        self.closed = False
        self.addAsyncCleanup(self.close)
        self.b.config = (12345, "a" * 32)
        self.path = self.b.folder / "slot-1.session"
        self.path.write_bytes(b"authorized")
        self.cid = self.b.forward_add([1], "https://t.me/kenh/12",
                                      self.b.forward_links("@nhoma\n@nhomb"))
        self.session = self.b.forward_sessions(self.cid)[0]
        self.sid = self.session["id"]

    async def close(self):
        if not self.closed:
            await self.b.close()
            self.closed = True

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

    async def test_reconnect_wait_on_source_is_not_shortened_to_the_normal_gap(self):
        state = dict(slot=1, cluster=self.cid, running=True, gap=(150, 180))
        waits = []

        class Limited(Fake):
            async def get_entity(self, name):
                raise ConnectionError("lost source")

            async def connect(self):
                raise backend.errors.FloodWaitError(None, capture=2703)

        async def pause(current, seconds):
            waits.append((current["hold"], seconds))
            if len(waits) == 2:
                current["running"] = False

        self.b._forward_wait = pause
        await self.b._forward_source(Limited(self.path), "https://t.me/kenh/12", state)
        self.assertEqual(waits[0][0], "source")
        self.assertIn(waits[0][1], range(150, 181))
        self.assertEqual(waits[1], ("flood", 2703))
        self.assertEqual(self.b.forward_cluster(self.cid)["pending"], 2)

    async def test_reconnect_wait_before_destination_preserves_pending_group(self):
        state = dict(slot=1, cluster=self.cid, running=True, sent=0, failed=0, hold="")
        waits = []

        class Limited(ForwardFake):
            async def connect(self):
                raise backend.errors.FloodWaitError(None, capture=915)

        async def pause(current, seconds):
            waits.append((current["hold"], seconds))
            current["running"] = False

        ForwardFake.reset(self.b)
        self.b._forward_wait = pause
        outcome = await self.b._forward_one(Limited(self.path), state, 1, "username:nhoma", ("kenh", 12))
        self.assertEqual(waits, [("flood", 915)])
        self.assertEqual(outcome, "halt")
        self.assertFalse(ForwardFake.attempts)
        self.assertEqual(self.b.forward_cluster(self.cid)["pending"], 2)

    async def test_reconnect_failure_cannot_resolve_join_or_send_on_a_dead_connection(self):
        state = dict(slot=1, cluster=self.cid, running=True, sent=0, failed=0, retry_wait=0)

        class Offline(ForwardFake):
            async def connect(self):
                raise ConnectionError("unreachable")

        ForwardFake.reset(self.b)
        outcome = await self.b._forward_one(Offline(self.path), state, 1, "username:nhoma", ("kenh", 12))
        self.assertEqual(outcome, "retry")
        self.assertFalse(ForwardFake.joins)
        self.assertFalse(ForwardFake.attempts)
        self.assertEqual(self.b.forward_cluster(self.cid)["pending"], 2)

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

    async def test_channel_bursts_never_queue_during_handshake_or_reconnect(self):
        # Telethon starts its sender before it can start the update loop.
        # It may also receive another burst while the transport reconnects.
        c = self.b.factory(None, 12345, "a" * 32, receive_updates=False)
        now = datetime.now(timezone.utc)
        for i in range(128):
            message = types.Message(i, types.PeerChannel(42), date=now, message="x" * 4096)
            update = types.UpdateNewChannelMessage(message, i, 1)
            batch = types.Updates([update], [], [], now, i)
            await c._sender._handle_update(SimpleNamespace(obj=batch))
        self.assertEqual(c._updates_queue.qsize(), 0)
        self.assertEqual(c._sender._updates_queue.qsize(), 0)

    async def test_disconnect_retires_a_dial_started_by_telethon(self):
        # A transport error starts an independent retry task. If the old
        # dial returns after disconnect(), its receive loop can live forever.
        entered, release = asyncio.Event(), asyncio.Event()

        class Wire:
            connected = True

            async def disconnect(self):
                self.connected = False

            async def connect(self, timeout=None):
                self.dial = asyncio.current_task()
                entered.set()
                await release.wait()
                self.connected = True

        c = self.b.factory(None, 12345, "a" * 32, receive_updates=False)
        wire = Wire()
        c._sender._connection = wire
        c._sender._user_connected = True
        c._sender._start_reconnect(ConnectionError("offline"))
        await asyncio.wait_for(entered.wait(), 1)
        try:
            await asyncio.wait_for(c.disconnect(), 1)
            self.assertTrue(wire.dial.done(), "an old dial can still open after stop")
            self.assertFalse(wire.connected)
        finally:
            await self.finish(wire.dial)
            release.set()

    async def test_stop_while_old_transport_is_closing_finishes_without_redial(self):
        entered, release = asyncio.Event(), asyncio.Event()
        calls = []

        class Wire:
            closing = False

            async def disconnect(self):
                if self.closing:
                    return
                self.closing = True
                entered.set()
                await release.wait()
                calls.append("closed")

            async def connect(self, timeout=None):
                calls.append("redial")
                raise ConnectionError("offline")

        c = self.b.factory(None, 12345, "a" * 32, receive_updates=False, retry_delay=0)
        c._sender._connection = Wire()
        c._sender._user_connected = True
        c._sender._start_reconnect(ConnectionError("offline"))
        await asyncio.wait_for(entered.wait(), 1)
        done = c.disconnect()
        try:
            for _ in range(5):
                await asyncio.sleep(0)
            self.assertFalse(done.done(), "the old transport still owns its writer")
        finally:
            release.set()
            await asyncio.wait_for(done, 1)
        self.assertEqual(calls, ["closed"])
        self.assertFalse(c.is_connected())

    async def open_silent_wire(self, login=False):
        c = self.b.factory(None, 12345, "a" * 32, receive_updates=login)
        wire = SilentWire()
        c._sender.auth_key.key = b"x" * 256
        await c._sender.connect(wire)
        self.addAsyncCleanup(backend._close_client, c)
        await asyncio.wait_for(wire.reading.wait(), 1)
        return c, wire

    def handshake_client(self):
        c = self.b.factory(None, 12345, "a" * 32, receive_updates=False, flood_sleep_threshold=0)
        wire = SilentWire()
        c._sender.auth_key.key = b"x" * 256
        c._connection = lambda *args, **kwargs: wire
        self.addAsyncCleanup(backend._close_client, c)
        return c, wire

    async def test_cancelled_initial_request_releases_socket_and_pending_rpc(self):
        c, wire = self.handshake_client()
        opening = asyncio.create_task(c.connect())
        await asyncio.wait_for(wire.written.wait(), 1)
        await self.finish(opening)
        self.assertTrue(opening.cancelled())
        self.assertFalse(wire._connected, "the initial request outlived connect()")
        self.assertFalse(c.is_connected())
        self.assertFalse(c._sender._pending_state)

    async def test_stop_during_failed_handshake_waits_for_socket_cleanup(self):
        c, wire = self.handshake_client()
        closing, release = asyncio.Event(), asyncio.Event()

        async def slow_disconnect():
            closing.set()
            await release.wait()
            wire._connected = False

        wire.disconnect = slow_disconnect
        opening = asyncio.create_task(c.connect())
        try:
            await asyncio.wait_for(wire.written.wait(), 1)
            _, state = c._sender._pending_state.popitem()
            state.future.set_exception(ConnectionError("offline"))
            async with asyncio.timeout(1):
                while not closing.is_set() and not opening.done():
                    await asyncio.sleep(0)
            self.assertTrue(closing.is_set(), "failed open abandoned its transport")
            opening.cancel()
            for _ in range(5):
                await asyncio.sleep(0)
            self.assertFalse(opening.done(), "stop interrupted an in-progress writer close")
        finally:
            release.set()
            await asyncio.gather(opening, return_exceptions=True)
        self.assertFalse(wire._connected)
        self.assertTrue(opening.cancelled())

    async def test_retry_after_interrupted_handshake_initializes_keepalive(self):
        # Telethon marks the sender connected before GetConfig has succeeded.
        # A retry on that same half-open socket skips the entire initialization.
        for failure in (backend.errors.FloodWaitError(None, capture=905), ConnectionError("offline")):
            with self.subTest(error=type(failure).__name__):
                c, wire = self.handshake_client()
                attempts = []

                async def reply(packet):
                    msg_id, state = next(iter(c._sender._pending_state.items()))
                    del c._sender._pending_state[msg_id]
                    if isinstance(state.request, functions.InvokeWithLayerRequest):
                        attempts.append(state.request)
                        if len(attempts) == 1:
                            state.future.set_exception(failure)
                            return
                        state.future.set_result(True)
                    else:
                        # An unsigned session has no current user.
                        state.future.set_exception(backend.errors.AuthKeyUnregisteredError(state.request))

                wire.send = reply
                if isinstance(failure, ConnectionError):
                    self.assertFalse(await self.b._forward_connect(c))
                else:
                    with self.assertRaises(backend.errors.FloodWaitError) as caught:
                        await self.b._forward_connect(c)
                    self.assertEqual(caught.exception.seconds, 905)
                self.assertTrue(await self.b._forward_connect(c))
                self.assertEqual(len(attempts), 2)
                self.assertIsNotNone(c._keepalive_handle)
                self.assertFalse(c._keepalive_handle.done())

    async def test_reconnect_does_not_stack_update_subscriptions_in_rpc_mode(self):
        c, wire = await self.open_silent_wire()
        for _ in range(10):
            await wire.drop(c)
        self.assertTrue(c.is_connected())
        self.assertFalse(wire.written.is_set(), "an idle reconnect must not subscribe to updates")
        self.assertEqual(len(c._sender._pending_state), 0)

    async def test_login_resubscribes_on_reconnect_only_until_qr_is_done(self):
        c, wire = await self.open_silent_wire(login=True)
        await wire.drop(c)
        await asyncio.wait_for(wire.written.wait(), 1)
        state, = c._sender._pending_state.values()
        self.assertIsInstance(state.request, functions.users.GetUsersRequest)
        state.future.set_result([types.User(5, is_self=True, access_hash=12)])
        c._sender._pending_state.clear()
        await asyncio.sleep(0)
        await c.set_receive_updates(False)
        await wire.drop(c)
        self.assertFalse(wire.written.is_set())

    async def test_repeated_drops_during_login_keep_one_subscription_request(self):
        c, wire = await self.open_silent_wire(login=True)
        for _ in range(4):
            await wire.drop(c)
        self.assertEqual(len(c._sender._pending_state), 1)
        await c.set_receive_updates(False)
        self.assertEqual(len(c._sender._pending_state), 0)

    async def test_timed_out_request_is_retired_while_transport_stays_open(self):
        c, wire = await self.open_silent_wire()
        request = asyncio.create_task(c(functions.updates.GetStateRequest()))
        await asyncio.wait_for(wire.written.wait(), 1)
        await self.finish(request)
        self.assertTrue(request.cancelled())
        self.assertFalse(c._sender._pending_state)

    async def test_reconnect_replays_only_outstanding_requests(self):
        c, wire = await self.open_silent_wire()
        sender = c._sender
        active = sender.send(functions.updates.GetStateRequest())
        expired = sender.send(functions.updates.GetStateRequest())
        await asyncio.wait_for(wire.written.wait(), 1)
        expired.cancel()
        await wire.drop(c)
        await asyncio.wait_for(wire.written.wait(), 1)
        self.assertEqual([s.future for s in sender._pending_state.values()], [active])
        self.assertFalse(active.done())

    async def test_requests_cancelled_while_dialing_never_go_on_the_wire(self):
        c, wire = await self.open_silent_wire()
        wire.allowed.clear()
        wire.connecting.clear()
        recovery = asyncio.create_task(wire.drop(c))
        try:
            await asyncio.wait_for(wire.connecting.wait(), 1)
            expired = c._sender.send(functions.updates.GetStateRequest())
            expired.cancel()
        finally:
            wire.allowed.set()
            await recovery
        self.assertFalse(wire.written.is_set())
        self.assertFalse(c._sender._pending_state)

    async def test_sender_keeps_real_rpc_result_but_never_queues_a_duplicate(self):
        c = self.b.factory(None, 12345, "a" * 32, receive_updates=False)
        now = datetime.now(timezone.utc)
        result = types.Updates([types.UpdateMessageID(id=27, random_id=1234)], [], [], now, 0)
        request = functions.messages.ForwardMessagesRequest(
            types.InputPeerSelf(), [12], types.InputPeerSelf(), random_id=[1234])
        future = asyncio.get_running_loop().create_future()
        c._sender._pending_state[99] = SimpleNamespace(request=request, future=future)
        packet = SimpleNamespace(req_msg_id=99, body=bytes(result), error=None)
        await c._sender._handle_rpc_result(SimpleNamespace(obj=packet))
        reply = await asyncio.wait_for(future, 1)
        self.assertEqual((reply.updates[0].id, reply.updates[0].random_id), (27, 1234))
        self.assertEqual(c._updates_queue.qsize(), 0)

    async def test_real_login_token_delivered_then_listener_and_backlog_retired(self):
        class Offline(self.b.factory):
            def is_connected(self):
                return True

        c = Offline(None, 12345, "a" * 32, receive_updates=True)
        c._mb_entity_cache.set_self_user(1, False, 42)
        now = datetime.now(timezone.utc)
        approved = asyncio.Event()

        async def on_token(update):
            approved.set()

        c.add_event_handler(on_token, events.Raw(types.UpdateLoginToken))
        c._updates_handle = asyncio.create_task(c._update_loop())
        self.addAsyncCleanup(self.finish, c._updates_handle)
        token = types.UpdateShort(types.UpdateLoginToken(), now)
        await c._sender._handle_update(SimpleNamespace(obj=token))
        await asyncio.wait_for(approved.wait(), 2)
        for _ in range(32):
            await c._sender._handle_update(SimpleNamespace(obj=types.Updates([], [], [], now, 0)))
        await c.set_receive_updates(False)
        self.addAsyncCleanup(self.finish, c._updates_handle)
        await c._sender._handle_update(SimpleNamespace(obj=token))
        self.assertEqual(c._updates_queue.qsize(), 0)
        await asyncio.sleep(0)
        self.assertTrue(c._updates_handle.done(), "RPC clients need no idle update listener")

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

    async def test_close_drains_running_sessions_before_closing_storage(self):
        task, client = await self.start()
        await self.close()
        self.assertTrue(task.done())
        self.assertFalse(client.connected)
        self.assertFalse(client.path.parent.exists())
        self.assertTrue(self.path.exists())
        reopened = backend.Backend(self.b.folder)
        try:
            s = reopened.forward_cluster(self.cid)["sessions"][0]
            self.assertEqual((s["phase"], s["done"], s["pending"]), ("paused", 1, 1))
        finally:
            await reopened.close()

    async def test_stop_before_first_task_step_releases_handle(self):
        self.b.factory = ForwardFake
        self.b.forward_start({"do": "start"})
        task = self.b.forward_tasks[self.sid]
        self.b.forward_stop()
        await asyncio.gather(task, return_exceptions=True)
        self.assertNotIn(self.sid, self.b.forward_tasks)
        self.assertEqual(self.b.forward_session(self.sid)["phase"], "paused")

    async def test_cancel_during_copy_waits_for_writer_before_cleanup(self):
        entered, release = threading.Event(), threading.Event()
        destination = []
        original = self.b._copy_session

        def copy(source, target):
            destination.append(target)
            entered.set()
            release.wait(5)
            return original(source, target)

        self.b._copy_session = copy
        self.b.factory = ForwardFake
        self.b.forward_start({"do": "start"})
        task = self.b.forward_tasks[self.sid]
        self.addAsyncCleanup(self.finish, task)
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 3))
            self.b.forward_stop()
            await asyncio.sleep(0)
            self.assertFalse(task.done(), "cleanup ran before the worker finished writing")
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)
        self.assertFalse(destination[0].parent.exists())

    async def test_restart_owns_its_own_task_and_phase(self):
        old, client = await self.start()
        self.b.forward_stop(self.cid)
        self.b.forward_start({"do": "start"})
        current = self.b.forward_tasks[self.sid]
        self.addAsyncCleanup(self.finish, current)
        await asyncio.gather(old, return_exceptions=True)
        self.assertFalse(client.connected)
        self.assertIs(self.b.forward_tasks.get(self.sid), current)
        self.assertEqual(self.b.forward_session(self.sid)["phase"], "running")
        async with asyncio.timeout(3):
            while len(ForwardFake.sends) < 2:
                await asyncio.sleep(.01)
        self.b.forward_stop()
        await asyncio.wait_for(asyncio.gather(current, return_exceptions=True), 2)
        self.assertFalse(Fake.opened[-1].connected)

    async def test_second_stop_cannot_cancel_a_disconnect(self):
        entered, release = asyncio.Event(), asyncio.Event()

        class Slow(ForwardFake):
            async def disconnect(self):
                entered.set()
                await release.wait()
                await super().disconnect()

        task, client = await self.start(Slow)
        self.b.forward_stop()
        await asyncio.wait_for(entered.wait(), 2)
        self.b.forward_stop()
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        try:
            self.assertFalse(client.is_connected())
            self.assertFalse(client.path.parent.exists())
        finally:
            self.b._wipe(client.path)
            if client.path.parent.exists():
                client.path.parent.rmdir()

    async def test_reconnect_cancellation_waits_for_shielded_session_close(self):
        entered, release, closed = asyncio.Event(), asyncio.Event(), asyncio.Event()

        class Dropped(ForwardFake):
            def disconnect(self):
                async def close():
                    entered.set()
                    await release.wait()
                    closed.set()
                # Telethon 1.42 protects disconnect from cancellation by a caller.
                return asyncio.shield(asyncio.create_task(close()))

        client = Dropped(self.path)
        retry = asyncio.create_task(self.b._forward_connect(client))
        await asyncio.wait_for(entered.wait(), 1)
        try:
            retry.cancel()
            for _ in range(4):
                await asyncio.sleep(0)
            self.assertFalse(retry.done(), "cannot release the slot while SQLite is still open")
        finally:
            release.set()
            await asyncio.gather(retry, return_exceptions=True)
            await asyncio.wait_for(closed.wait(), 1)
        self.assertTrue(retry.cancelled())
        self.assertFalse(client.is_connected())

    async def test_next_connection_waits_for_previous_disconnect_on_same_slot(self):
        released = asyncio.Event()
        overlap = []

        class Slow(ForwardFake):
            async def disconnect(self):
                await released.wait()
                await super().disconnect()

            async def connect(self):
                overlap.append(any(c.is_connected() for c in Fake.opened if isinstance(c, Slow)))
                await super().connect()

        _, old = await self.start(Slow)
        self.b.forward_stop()
        self.b.forward_start({"do": "start"})
        self.addAsyncCleanup(self.finish, self.b.forward_tasks[self.sid])
        asyncio.get_running_loop().call_later(.15, released.set)
        async with asyncio.timeout(3):
            while len(ForwardFake.sends) < 2:
                await asyncio.sleep(.01)
        self.assertEqual(overlap, [False, False])
        self.assertFalse(old.is_connected())

    async def test_scratch_failure_leaves_a_stoppable_session(self):
        self.b.factory = ForwardFake
        with patch.object(backend.tempfile, "mkdtemp", side_effect=OSError("no space")):
            self.b.forward_start({"do": "start"})
            task = self.b.forward_tasks[self.sid]
            await asyncio.gather(task, return_exceptions=True)
        view = self.b.forward_cluster(self.cid)["sessions"][0]
        self.assertFalse(view["running"])
        self.assertEqual(view["phase"], "paused")
        self.assertTrue(view["reason"])
        self.assertEqual(view["pending"], 2)

    async def test_close_waits_for_removed_session_with_reused_id(self):
        old, client = await self.start()
        self.b.forward_start({"do": "remove", "id": self.cid})
        cid = self.b.forward_add([1], "https://t.me/other/3", self.b.forward_links("@other"))
        self.assertEqual(self.b.forward_sessions(cid)[0]["id"], self.sid)
        await self.close()
        self.assertTrue(old.done())
        self.assertFalse(client.path.exists())
        reopened = backend.Backend(self.b.folder)
        try:
            self.assertEqual(reopened.forward_session(self.sid)["phase"], "ready")
        finally:
            await reopened.close()

    async def test_active_sibling_blocks_replacement_of_shared_queue(self):
        self.b.forward_session_add(self.cid, 2)
        (self.b.folder / "slot-2.session").write_bytes(b"authorized")
        with self.b.db:
            self.b.db.execute("INSERT INTO accounts(slot,name,state) VALUES(1,'','saved')")
        sid = self.b.forward_sessions(self.cid)[1]["id"]
        self.b.factory = ForwardFake
        self.b.forward_start({"do": "start", "session": sid})
        self.addAsyncCleanup(self.finish, self.b.forward_tasks[sid])
        with self.assertRaisesRegex(backend.Problem, "đang gửi"):
            self.b.forward_check({"id": self.cid, "slots": [1],
                                  "groups": "@other", "link": "https://t.me/other/3"})

    async def test_running_queue_reads_keys_without_materializing_detail_rows(self):
        self.b.factory = ForwardFake
        ForwardFake.reset(self.b)
        self.b.forward_start({"do": "start"})
        task = self.b.forward_tasks[self.sid]
        self.addAsyncCleanup(self.finish, task)
        reads = []
        self.b.db.set_trace_callback(reads.append)
        async with asyncio.timeout(3):
            while not ForwardFake.sends:
                await asyncio.sleep(.01)
        self.b.db.set_trace_callback(None)
        details = [sql for sql in reads if sql.startswith("SELECT") and
                   "FROM forward_group" in sql and "link" in sql]
        self.assertEqual(details, [])

    async def test_compact_restart_rebuilds_progress_without_loading_details(self):
        self.b.factory = ForwardFake
        self.b.forward_mark(1, "username:nhoma", "pending", "Lỗi mạng")
        reads = []
        self.b.db.set_trace_callback(reads.append)
        card = self.b.forward_cluster(self.cid, detail=0)
        self.b.forward_start({"do": "start", "compact": True, "id": self.cid,
                              "revision": card["revision"]})
        self.addAsyncCleanup(self.finish, self.b.forward_tasks[self.sid])
        self.b.db.set_trace_callback(None)
        self.assertFalse(any("SELECT key,link" in sql for sql in reads))
        current = self.b.forward_session(self.sid)
        self.assertNotEqual(current["round"], 1)
        self.assertEqual([r["note"] for r in self.b.forward_rows(current["round"])], ["", ""])

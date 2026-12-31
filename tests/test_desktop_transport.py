"""Real Telethon sender, TCP connection and codec; only the socket is offline."""
import asyncio
import unittest
from unittest.mock import patch

from test_local import backend_module as backend
from telethon import functions
from telethon.network.connection.tcpfull import FullPacketCodec


class Stream:
    """A controllable write buffer paired with an asyncio reader."""

    def __init__(self):
        self.reader = asyncio.StreamReader()
        self.writes = []
        self.written = asyncio.Event()
        self.draining = asyncio.Event()
        self.writable = asyncio.Event()
        self.writable.set()
        self.closing = asyncio.Event()
        self.released = asyncio.Event()
        self.released.set()
        self.closed = False
        self.aborted = False
        self.transport = self
        self.error = None

    def write(self, payload):
        self.writes.append(payload)
        self.written.set()

    async def drain(self):
        self.draining.set()
        await self.writable.wait()
        if self.error:
            raise self.error

    def close(self):
        self.closing.set()

    async def wait_closed(self):
        await self.released.wait()
        self.closed = True

    def abort(self):
        self.aborted = True


class DesktopTransport(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = backend._DesktopClient(None, 12345, "a" * 32, receive_updates=False,
                                              connection_retries=1, retry_delay=0)
        self.sender = self.client._sender
        self.sender.auth_key.key = b"x" * 256
        self.connection = self.client._connection("127.0.0.1", 1, 2, loggers=self.client._log)
        self.first, self.second = Stream(), Stream()
        self.opens = []

        async def open_stream(*args, **kwargs):
            stream = self.first if not self.opens else self.second
            self.opens.append(stream)
            return stream.reader, stream

        self.enterContext(patch.object(asyncio, "open_connection", open_stream))

    async def asyncTearDown(self):
        for stream in (self.first, self.second):
            stream.released.set()
            stream.writable.set()
        await backend._close_client(self.client)
        await self.connection.disconnect()

    async def congest(self):
        await self.sender.connect(self.connection)
        self.first.writable.clear()
        active = self.sender.send(functions.updates.GetStateRequest())
        await asyncio.wait_for(self.first.written.wait(), 2)
        return active

    async def expire_another_call(self):
        call = asyncio.create_task(self.client(functions.updates.GetStateRequest()))
        # Give the sender and transport a turn with the first drain still blocked.
        for _ in range(4):
            await asyncio.sleep(0)
        self.assertFalse(call.done())
        call.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await call

    async def test_timeout_behind_a_blocked_writer_cannot_send_later(self):
        active = await self.congest()
        await self.expire_another_call()
        self.first.writable.set()
        for _ in range(6):
            await asyncio.sleep(0)
        self.assertFalse(active.done())
        self.assertEqual(len(self.first.writes), 1, "an expired RPC reached the old socket")

    async def test_only_live_rpc_is_repacked_after_read_error_during_backpressure(self):
        active = await self.congest()
        await self.expire_another_call()
        self.first.reader.feed_eof()
        await asyncio.wait_for(self.second.written.wait(), 2)
        for _ in range(6):
            await asyncio.sleep(0)
        self.assertEqual(len(self.second.writes), 1, "the old serialized packet was replayed")
        self.assertTrue(self.first.closed)
        self.assertEqual([s.future for s in self.sender._pending_state.values()], [active])
        self.assertFalse(active.done())

    async def test_reader_failure_finishes_the_old_close_before_reconnecting(self):
        await self.sender.connect(self.connection)
        self.first.released.clear()
        self.first.reader.feed_eof()
        await asyncio.wait_for(self.first.closing.wait(), 2)
        for _ in range(8):
            await asyncio.sleep(0)
        self.assertEqual(len(self.opens), 1, "redial while the previous writer is still closing")
        self.first.released.set()
        async with asyncio.timeout(2):
            while len(self.opens) < 2:
                await asyncio.sleep(.001)
        self.assertTrue(self.first.closed)
        self.assertFalse(self.second.closing.is_set())

    async def test_cancelled_handshake_releases_a_partially_open_writer(self):
        self.first.writable.clear()
        opening = asyncio.create_task(self.sender.connect(self.connection))
        await asyncio.wait_for(self.first.draining.wait(), 2)
        opening.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await opening
        await backend._close_client(self.client)
        self.assertTrue(self.first.closed)

    async def test_close_timeout_aborts_transport_before_releasing_slot(self):
        async def stalled():
            raise asyncio.TimeoutError()

        self.first.wait_closed = stalled
        await self.sender.connect(self.connection)
        await backend._close_client(self.client)
        self.assertTrue(self.first.aborted)

    async def test_stop_during_read_failure_waits_for_the_writer_without_redial(self):
        await self.sender.connect(self.connection)
        self.first.released.clear()
        self.first.reader.feed_eof()
        await asyncio.wait_for(self.first.closing.wait(), 2)
        closing = self.client.disconnect()
        try:
            for _ in range(8):
                await asyncio.sleep(0)
            self.assertFalse(closing.done())
        finally:
            self.first.released.set()
            await asyncio.wait_for(closing, 2)
        self.assertTrue(self.first.closed)
        self.assertEqual(len(self.opens), 1)

    async def test_stop_releases_even_unpacked_requests_behind_a_blocked_writer(self):
        requests = [await self.congest()]
        for _ in range(5):
            requests.append(self.sender.send(functions.updates.GetStateRequest()))
            await asyncio.sleep(0)
        await asyncio.wait_for(backend._close_client(self.client), 2)
        self.assertTrue(self.first.closed)
        self.assertTrue(all(r.cancelled() for r in requests))
        self.assertFalse(self.sender._send_queue._deque)
        self.assertFalse(self.sender._pending_state)

    async def test_new_connection_never_reads_an_old_streams_buffered_reply(self):
        await self.connection.connect()
        self.first.reader.feed_data(FullPacketCodec(self.connection).encode_packet(b"old!"))
        for _ in range(3):
            await asyncio.sleep(0)
        await self.connection.disconnect()
        await self.connection.connect()
        self.second.reader.feed_data(FullPacketCodec(self.connection).encode_packet(b"new!"))
        self.assertEqual(await asyncio.wait_for(self.connection.recv(), 2), b"new!")

    async def test_write_failure_alone_wakes_reconnect_and_preserves_request(self):
        await self.sender.connect(self.connection)
        self.first.error = ConnectionResetError("writer failed")
        active = self.sender.send(functions.updates.GetStateRequest())
        await asyncio.wait_for(self.first.written.wait(), 2)
        for _ in range(30):
            if self.second.written.is_set():
                break
            await asyncio.sleep(0)
        self.assertTrue(self.second.written.is_set(), "sender was left waiting for a dead reader")
        self.assertTrue(self.first.closed)
        self.assertEqual([s.future for s in self.sender._pending_state.values()], [active])

    async def test_stopping_with_ping_outstanding_does_not_poison_the_next_connection(self):
        await self.sender.connect(self.connection)
        self.sender._keepalive_ping(100)
        await asyncio.wait_for(self.first.written.wait(), 2)
        await backend._close_client(self.client)
        await self.sender.connect(self.connection)
        self.sender._keepalive_ping(101)
        for _ in range(8):
            await asyncio.sleep(0)
        self.assertTrue(self.second.written.is_set(), "a stale ping triggered another reconnect")
        self.assertEqual(len(self.opens), 2)
        self.assertFalse(self.second.closing.is_set())

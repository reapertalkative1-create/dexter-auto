"""Windows idle sleep during unattended forwarding, with no live Windows changes."""
import asyncio
import ctypes
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_local import ForwardFake, backend_module as backend
import server


class Power:
    """The two Windows calls; record requests, leaving the machine alone."""

    def __init__(self):
        self.ac = 1
        self.requests = []

    def GetSystemPowerStatus(self, output):
        if self.ac == "error":
            raise OSError("power status unavailable")
        if self.ac is None:
            return 0
        # ACLineStatus is the first byte of SYSTEM_POWER_STATUS.
        ctypes.cast(output, ctypes.POINTER(ctypes.c_ubyte))[0] = self.ac
        return 1

    def SetThreadExecutionState(self, flags):
        self.requests.append(flags)
        return 0x80000000


class ForwardPower(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctrl = server.Controller(Path(tmp.name), 0)
        self.b = self.ctrl.backend = backend.Backend(self.ctrl.home / "telegram", factory=ForwardFake)
        self.addAsyncCleanup(self.b.close)
        self.ctrl.pulse = self.b.folder / "active"
        self.b.config = (12345, "a" * 32)
        for i in (1, 2):
            (self.b.folder / f"slot-{i}.session").write_bytes(b"authorized")
        ForwardFake.reset(self.b)
        self.cid = self.b.forward_add([1, 2], "https://t.me/kenh/12", self.b.forward_links("@nhoma"))
        self.power = Power()
        self.enterContext(patch.object(ctypes, "windll", SimpleNamespace(kernel32=self.power), create=True))

    async def tick(self, platform="nt"):
        async def end_tick(seconds):
            self.assertEqual(seconds, 5)
            raise asyncio.CancelledError

        # Cancel at the real maintenance loop's first sleep. The rest of the
        # event loop and the backend's own timers keep their normal behavior.
        with patch.object(server, "os", SimpleNamespace(name=platform)), \
                patch.object(server, "asyncio", SimpleNamespace(sleep=end_tick)), \
                self.assertRaises(asyncio.CancelledError):
            await self.ctrl.maintain()
        self.assertTrue(self.ctrl.pulse.exists())

    async def test_one_system_only_request_per_tick_until_the_last_run_stops(self):
        await self.tick()
        self.assertEqual(self.power.requests, [])
        ForwardFake.entity_fail["kenh"] = [ValueError("not found"),
                                            backend.errors.FloodWaitError(None, capture=300)]
        self.b.forward_start({"do": "start", "id": self.cid})
        async with asyncio.timeout(3):
            while any(not s["hold"] for s in self.b.forward_runs.values()):
                await asyncio.sleep(.01)
        self.assertEqual({s["hold"] for s in self.b.forward_runs.values()}, {"source", "flood"})
        await self.tick()
        self.assertEqual(self.power.requests, [1])
        self.b.forward_stop(sid=1)
        await self.tick()
        self.assertEqual(self.power.requests, [1, 1])
        self.b.forward_stop(sid=2)
        await self.tick()
        self.assertEqual(self.power.requests, [1, 1])
        self.b.forward_start({"do": "start", "id": self.cid})
        await self.tick()
        self.assertEqual(self.power.requests, [1, 1, 1])

    async def test_dropping_ac_or_losing_power_status_allows_sleep_until_plugged_in(self):
        self.b.forward_start({"do": "start", "id": self.cid})
        for ac in (1, 0, 255, None, "error", 1):
            self.power.ac = ac
            await self.tick()
        self.assertEqual(self.power.requests, [1, 1])

    async def test_other_platforms_do_not_request_windows_power_management(self):
        self.b.forward_start({"do": "start", "id": self.cid})
        await self.tick("posix")
        self.assertEqual(self.power.requests, [])

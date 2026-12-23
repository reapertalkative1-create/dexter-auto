"""Health checks run in waves at the configured width, then the next wave.

A ticked batch can be tens of thousands of accounts, so committing once per
account made the health queue wait for the disk instead of for Telegram. The
verdicts are collected and written once per wave, and the next wave starts only
after the previous one has finished and been written.
"""
import asyncio, sys, tempfile, unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control"), str(root / "monitor")]
import backend

KEY = "abcdef0123456789abcdef0123456789"
COUNT = 60


class User:
    first_name, last_name, username, deleted = "a", "", "", False


class HealthBatch(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.folder = self.home / "telegram"
        self.folder.mkdir(parents=True)
        backend.atomic(self.folder / "app.cfg",
                       f"12345 {KEY} workers.health=12".encode("ascii"))
        self.b = backend.Backend(self.folder)
        # No session files on purpose: every probe answers "missing", which is a
        # dead verdict and still has to be saved like any other.
        for n in range(1, COUNT + 1):
            self.b.registry.save(n, User())

    async def asyncTearDown(self):
        await self.b.close()
        self.tmp.cleanup()

    async def run_health(self):
        self.b.bulk_start({"op": "health", "slots": list(range(1, COUNT + 1))})
        for _ in range(600):
            job = self.b.bulk
            if job and not job["running"]:
                return job
            await asyncio.sleep(.005)
        self.fail(self.b.bulk)

    async def test_peak_matches_the_configured_width(self):
        state = {"active": 0, "peak": 0}
        original = self.b.probe
        async def probe(n, sink=None, client=None):
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
            try:
                await asyncio.sleep(.01)
                return await original(n, sink)
            finally:
                state["active"] -= 1
        self.b.probe = probe

        job = await self.run_health()

        self.assertEqual(state["peak"], 12)
        self.assertEqual(job["done"], COUNT)
        self.assertEqual(self.b.registry.health_summary()["missing"], COUNT)

    async def test_waves_are_split_with_a_full_first_wave(self):
        # The panel's request is that a pressed check runs a full width of
        # accounts together, then the rest. 60 accounts at 12 make five equal
        # waves; the split must never leave an empty or an over-full one.
        self.assertEqual(backend.wave_sizes(60, 12), [12, 12, 12, 12, 12])
        self.assertEqual(backend.wave_sizes(130, 50), [50, 40, 40])
        self.assertEqual(backend.wave_sizes(45, 50), [45])
        self.assertEqual(backend.wave_sizes(0, 50), [])
        self.assertEqual(backend.wave_sizes(51, 50), [50, 1])
        for total, width in ((7, 3), (100, 7), (10, 10), (1, 1)):
            sizes = backend.wave_sizes(total, width)
            self.assertEqual(sum(sizes), total)
            self.assertLessEqual(max(sizes), width)
            self.assertTrue(all(size > 0 for size in sizes))
            self.assertEqual(sizes[0], min(width, total))

    async def test_each_wave_is_written_before_the_next_starts(self):
        # A wave's verdicts are committed as one transaction when the wave ends,
        # so the next wave starts with the disk already quiet.
        events = []
        original_probe = self.b.probe
        async def probe(n, sink=None, client=None):
            events.append(("start", n))
            return await original_probe(n, sink)
        original_many = self.b.registry.health_many
        def health_many(items):
            events.append(("save", len(items)))
            original_many(items)
        self.b.probe = probe
        self.b.registry.health_many = health_many
        try:
            await self.run_health()
        finally:
            self.b.probe = original_probe
            self.b.registry.health_many = original_many

        saves = [count for kind, count in events if kind == "save"]
        self.assertEqual(saves, [12, 12, 12, 12, 12])
        # Every save comes after exactly one wave of starts, never in the middle.
        position = 0
        for size in saves:
            wave = events[position:position + size]
            self.assertEqual([kind for kind, _ in wave], ["start"] * size)
            self.assertEqual(events[position + size][0], "save")
            position += size + 1
        self.assertEqual(position, len(events))

    async def test_a_running_client_is_reused_for_the_probe(self):
        # A connected account already holds a client; opening a second
        # connection for the check doubles its cost, so the probe gets the live
        # one. The fake client stands in for one that is connected.
        class Live:
            def is_connected(self):
                return True
        self.b.clients[1] = Live()
        seen = {}
        original = self.b.probe
        async def probe(n, sink=None, client=None):
            if n == 1:
                seen["client"] = client
            return await original(n, sink)
        self.b.probe = probe
        try:
            await self.run_health()
        finally:
            self.b.probe = original
        self.assertIs(seen["client"], self.b.clients[1])

    async def test_verdicts_are_written_in_batches(self):
        batches = []
        original = self.b.registry.health_many
        def record(items):
            batches.append(len(items))
            original(items)
        self.b.registry.health_many = record

        try:
            await self.run_health()
        finally:
            self.b.registry.health_many = original

        self.assertEqual(sum(batches), COUNT)
        self.assertLessEqual(max(batches), backend.HEALTH_BATCH)
        self.assertLess(len(batches), COUNT)
        self.assertEqual(self.b.registry.health_summary()["missing"], COUNT)

    async def test_a_dead_verdict_still_moves_the_account_to_reauth(self):
        await self.run_health()

        self.assertEqual(self.b.registry.health_summary()["missing"], COUNT)
        self.assertEqual({row["state"] for row in self.b.registry.rows()}, {"reauth"})

    async def test_progress_shows_the_probes_in_flight_and_a_clock(self):
        self.b.workers["health"] = 3
        gate = asyncio.Event()
        started = asyncio.Event()
        original = self.b.probe
        seen = {"started": 0}
        async def probe(n, sink=None):
            seen["started"] += 1
            if seen["started"] >= 3:
                started.set()
            await gate.wait()
            return await original(n, sink)
        self.b.probe = probe

        self.b.bulk_start({"op": "health", "slots": list(range(1, COUNT + 1))})
        await asyncio.wait_for(started.wait(), 2)
        running = self.b.bulk_status()
        self.assertTrue(running["running"])
        self.assertEqual(running["active"], 3)
        self.assertEqual(running["done"], 0)
        self.assertEqual(running["total"], COUNT)
        self.assertGreater(running["started"], 0)

        gate.set()
        for _ in range(600):
            if self.b.bulk and not self.b.bulk["running"]:
                break
            await asyncio.sleep(.005)
        finished = self.b.bulk_status()
        self.assertFalse(finished["running"])
        self.assertEqual(finished["active"], 0)
        self.assertEqual(finished["done"], COUNT)


if __name__ == "__main__":
    unittest.main()

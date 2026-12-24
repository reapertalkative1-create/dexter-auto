"""Proxy checks run in parallel and their results are written in batches.

Every account has its own proxy and a proxy is verified before that account
logs in, so a slow check queue would hold back the whole import. The queue
therefore runs at the configured width and commits results 200 at a time
instead of once per proxy.
"""
import asyncio, sys, tempfile, unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control"), str(root / "monitor")]
import backend

KEY = "abcdef0123456789abcdef0123456789"


class ProxyQueue(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.folder = self.home / "telegram"
        self.folder.mkdir(parents=True)
        backend.atomic(self.folder / "app.cfg",
                       f"12345 {KEY} workers.proxy=12".encode("ascii"))
        self.b = backend.Backend(self.folder)

    async def asyncTearDown(self):
        await self.b.close()
        self.tmp.cleanup()

    def seed(self, count):
        text = "\n".join(f"10.0.{i // 250}.{i % 250 + 1}:8080" for i in range(count))
        self.b.proxy_import({"text": text})
        self.assertEqual(len(self.b.registry.proxy_rows()), count)

    async def run_check(self, fake_live):
        original = backend._proxy_live
        backend._proxy_live = fake_live
        try:
            self.b.proxy_check_start()
            for _ in range(600):
                job = self.b.proxy_job
                if job and not job["running"]:
                    return job
                await asyncio.sleep(.005)
            self.fail(self.b.proxy_job)
        finally:
            backend._proxy_live = original

    async def test_peak_matches_the_configured_width_and_no_row_is_skipped(self):
        seen, state = [], {"active": 0, "peak": 0}
        async def fake_live(row, password, timeout=backend.PROXY_TIMEOUT):
            seen.append(row["host"])
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
            try:
                await asyncio.sleep(.02)
                # The third field is the exit region the panel now shows.
                return 200, "203.0.113.9", "VN"
            finally:
                state["active"] -= 1

        self.seed(60)
        job = await self.run_check(fake_live)

        self.assertEqual(sorted(seen), sorted(r["host"] for r in self.b.registry.proxy_rows()))
        self.assertEqual(state["peak"], 12)
        self.assertEqual(job["done"], 60)
        self.assertEqual(job["alive"], 60)
        for row in self.b.registry.proxy_rows():
            self.assertEqual(row["state"], "alive")
            self.assertEqual(row["exit_ip"], "203.0.113.9")

    async def test_results_are_written_in_batches_not_per_proxy(self):
        batches = []
        original = self.b.registry.proxy_state_many
        def record(items):
            batches.append(len(items))
            original(items)
        self.b.registry.proxy_state_many = record

        async def fake_live(row, password, timeout=backend.PROXY_TIMEOUT):
            raise ValueError("Proxy từ chối kết nối.")

        try:
            self.seed(60)
            job = await self.run_check(fake_live)
        finally:
            self.b.registry.proxy_state_many = original

        self.assertEqual(job["dead"], 60)
        self.assertEqual(sum(batches), 60)
        self.assertLessEqual(max(batches), backend.PROXY_BATCH)
        self.assertLess(len(batches), 60)
        for row in self.b.registry.proxy_rows():
            self.assertEqual(row["state"], "dead")


if __name__ == "__main__":
    unittest.main()

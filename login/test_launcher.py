import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from backend import Backend

class StoreTest(unittest.IsolatedAsyncioTestCase):
    async def test_restart(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            b=Backend(folder)
            for i in range(1,4):
                b.registry.save(i,SimpleNamespace(first_name="QA",last_name=str(i),username="test",phone="private"))
            self.assertNotIn("private",str(b.snapshot()))
            b.registry.db.close()
            other=Backend(folder)
            self.assertEqual([row["state"] for row in other.snapshot()["accounts"]],["saved"]*3)
            other.registry.remove(2)
            self.assertEqual([row["slot"] for row in other.snapshot()["accounts"]],[1,3])
            other.registry.db.close()

    async def test_legacy(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            (folder/"slot-2.session").write_bytes(b"test")
            (folder/"slot-51.session").write_bytes(b"test")
            b=Backend(folder)
            self.assertEqual([row["slot"] for row in b.snapshot()["accounts"]],[2])
            b.registry.db.close()

class LoginCards(unittest.IsolatedAsyncioTestCase):
    async def test_two_independent_requests(self):
        import asyncio
        from backend import LoginJobs
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            owner=Backend(Path(tmp))
            jobs=LoginJobs(owner)
            signals=[asyncio.Event(),asyncio.Event()]
            folders=[]
            async def configure(folder,title,reset):
                folders.append(folder)
                await signals[len(folders)-1].wait()
                return None
            with patch("telegram_ui.config",configure):
                a,b="a"*32,"b"*32
                self.assertTrue(jobs.start(a))
                self.assertTrue(jobs.start(b))
                self.assertFalse(jobs.start(a))
                await asyncio.sleep(.02)
                self.assertEqual(len(set(folders)),2)
                self.assertEqual(jobs.slots,{1,2})
                signals[1].set()
                await asyncio.sleep(.05)
                self.assertFalse(jobs.snapshot()[b]["busy"])
                self.assertTrue(jobs.snapshot()[a]["busy"])
                self.assertEqual(jobs.slots,{1})
                signals[0].set()
                await asyncio.gather(*jobs.tasks.values())
                self.assertFalse(jobs.slots)
                self.assertEqual(owner.registry.rows(),[])
            owner.registry.db.close()

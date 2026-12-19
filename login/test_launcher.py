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

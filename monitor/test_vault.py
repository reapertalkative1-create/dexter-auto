import os
import unittest
from unittest.mock import patch
import tempfile
from pathlib import Path
import vault


@unittest.skipUnless(os.name=="nt","Windows DPAPI only")
class VaultTests(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("vault.path",return_value=Path(tmp)/"token.dpapi"):
                self.assertEqual(vault.load(),"")
                vault.save("b"*64)
                self.assertEqual(vault.load(),"b"*64)
                self.assertNotIn(b"b"*64,vault.path().read_bytes())

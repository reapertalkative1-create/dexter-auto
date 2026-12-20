import os
import unittest
import vault


@unittest.skipUnless(os.name=="nt","Windows DPAPI only")
class VaultTests(unittest.TestCase):
    def test_roundtrip(self):
        data = ("b"*64).encode("ascii")
        sealed = vault.crypt(data, True)
        self.assertNotIn(data, sealed)
        self.assertEqual(vault.crypt(sealed, False), data)

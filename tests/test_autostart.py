"""Whether DEXTER starts with Windows.

The Run entry under HKCU is the only record of the switch: there is no flag
file or cached copy that could disagree with what Windows runs at sign-in.
Every test registers under a throwaway value name and removes it afterwards,
so the real "DEXTER" entry on the machine running the suite is never touched.
"""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control"), str(root / "monitor")]
import backend
from backend import Problem

# The name these tests register under. The shipped switch uses "DEXTER".
TEST_NAME = "DEXTER-TEST-AUTOSTART"


class Autostart(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.patch = patch.object(backend, "AUTOSTART_NAME", TEST_NAME)
        self.patch.start()
        self.clear()

    def tearDown(self):
        self.clear()
        self.patch.stop()
        self.tmp.cleanup()

    def clear(self):
        """Remove the throwaway Run value, whatever a failed test left there."""
        if os.name != "nt":
            return
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, backend.AUTOSTART_RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, TEST_NAME)
        except FileNotFoundError:
            pass

    def put_value(self, text, kind=None):
        """Write the Run value directly, the way an older install would have.

        Creates the Run key when the profile has none, like the code under test.
        """
        import winreg
        kind = winreg.REG_SZ if kind is None else kind
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, backend.AUTOSTART_RUN_KEY, 0,
                                winreg.KEY_SET_VALUE | winreg.KEY_READ) as key:
            winreg.SetValueEx(key, TEST_NAME, 0, kind, text)

    def make_backend(self, name="home"):
        folder = self.home / name
        folder.mkdir(parents=True, exist_ok=True)
        return backend.Backend(folder)

    @staticmethod
    def shutdown(client):
        asyncio.run(client.close())

    @unittest.skipUnless(os.name == "nt", "the startup entry is Windows only")
    def test_no_entry_reads_as_off(self):
        self.assertFalse(backend.autostart_registered())

    @unittest.skipUnless(os.name == "nt", "the startup entry is Windows only")
    def test_switch_writes_and_removes_the_run_entry(self):
        self.assertTrue(backend.autostart_apply(True))
        self.assertTrue(backend.autostart_registered())
        # Idempotent: asking twice leaves one value, not two.
        self.assertTrue(backend.autostart_apply(True))
        self.assertTrue(backend.autostart_registered())
        self.assertFalse(backend.autostart_apply(False))
        self.assertFalse(backend.autostart_registered())
        # Turning off something already off is not an error.
        self.assertFalse(backend.autostart_apply(False))

    @unittest.skipUnless(os.name == "nt", "the startup entry is Windows only")
    def test_entry_names_the_running_build_quoted(self):
        backend.autostart_apply(True)
        value = backend._autostart_value()
        self.assertEqual(value, backend.autostart_command())
        self.assertTrue(value.endswith('" --background'), value)
        # At sign-in DEXTER must start in the tray, not pop its window open.
        self.assertTrue(value.startswith('"'), value)

    @unittest.skipUnless(os.name == "nt", "the startup entry is Windows only")
    def test_a_legacy_bare_entry_still_reads_as_on(self):
        # Builds before the desktop window registered '"<exe>"'. Updating must
        # not flip the switch off; flipping it on writes the quiet command.
        legacy = backend._autostart_forms()[1]
        self.put_value(legacy)
        self.assertTrue(backend.autostart_registered())
        self.assertTrue(backend.autostart_apply(True))
        self.assertEqual(backend._autostart_value(), backend.autostart_command())

    @unittest.skipUnless(os.name == "nt", "the startup entry is Windows only")
    def test_an_entry_for_another_path_reads_as_off_and_is_rewritten(self):
        # The machine moved the EXE, or a rebuild landed elsewhere.
        self.put_value('"C:\\Old\\Folder\\DEXTER.exe"')
        self.assertFalse(backend.autostart_registered())
        self.assertTrue(backend.autostart_apply(True))
        self.assertEqual(backend._autostart_value(), backend.autostart_command())
        self.assertTrue(backend.autostart_registered())

    @unittest.skipUnless(os.name == "nt", "the startup entry is Windows only")
    def test_a_refused_registry_write_is_a_clear_error(self):
        with patch.object(backend, "_autostart_key", side_effect=PermissionError(13, "denied")):
            with self.assertRaises(Problem) as caught:
                backend.autostart_apply(True)
        self.assertIn("Không sửa được mục khởi động cùng Windows", str(caught.exception))

    @unittest.skipIf(os.name == "nt", "the panel offers this on Windows only")
    def test_the_switch_says_it_is_windows_only(self):
        with self.assertRaises(Problem) as caught:
            backend.autostart_apply(True)
        self.assertIn("Windows", str(caught.exception))

    @unittest.skipUnless(os.name == "nt", "the startup entry is Windows only")
    def test_snapshot_reads_the_registry_not_a_cached_flag(self):
        client = self.make_backend()
        try:
            self.assertFalse(client.snapshot()["autostart"])
            self.assertTrue(client.set_autostart(True))
            self.assertTrue(client.snapshot()["autostart"])
            self.assertIn("Đã bật tự khởi động", client.snapshot()["note"])
            # A cleaner or a person removing the entry outside the panel is
            # visible on the next poll without restarting the backend.
            self.clear()
            self.assertFalse(client.snapshot()["autostart"])
            self.assertFalse(client.set_autostart(False))
            self.assertIn("Đã tắt tự khởi động", client.snapshot()["note"])
        finally:
            self.shutdown(client)

    @unittest.skipUnless(os.name == "nt", "the startup entry is Windows only")
    def test_a_wrong_value_is_rejected_before_the_registry(self):
        client = self.make_backend("typed")
        try:
            for bad in (1, "on", None):
                with self.assertRaises(Problem):
                    client.set_autostart(bad)
            self.assertFalse(backend.autostart_registered())
        finally:
            self.shutdown(client)

    @unittest.skipUnless(os.name == "nt", "the startup entry is Windows only")
    def test_a_write_that_did_not_stick_is_an_error(self):
        client = self.make_backend("refused")
        try:
            with patch.object(backend, "autostart_apply", return_value=False):
                with self.assertRaises(Problem):
                    client.set_autostart(True)
            self.assertFalse(self.snapshot_autostart(client))
        finally:
            self.shutdown(client)

    def snapshot_autostart(self, client):
        return client.snapshot()["autostart"]

    @unittest.skipUnless(os.name == "nt", "the startup entry is Windows only")
    def test_a_fresh_profile_without_the_run_key_still_works(self):
        # CI runners start with no Run key at all; writing must create it.
        import winreg
        path = r"Software\DEXTER-TEST-AUTOSTART-KEY"
        def drop():
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
            except OSError:
                pass
        drop()
        try:
            with patch.object(backend, "AUTOSTART_RUN_KEY", path):
                self.assertFalse(backend.autostart_registered())
                self.assertTrue(backend.autostart_apply(True))
                self.assertTrue(backend.autostart_registered())
                self.assertFalse(backend.autostart_apply(False))
                self.assertFalse(backend.autostart_registered())
        finally:
            drop()

    @unittest.skipUnless(os.name == "nt", "the startup entry is Windows only")
    def test_a_damaged_type_in_the_run_key_reads_as_off(self):
        import winreg
        self.put_value(1, winreg.REG_DWORD)
        self.assertFalse(backend.autostart_registered())


if __name__ == "__main__":
    unittest.main()

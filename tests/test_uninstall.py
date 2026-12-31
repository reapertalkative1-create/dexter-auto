"""Removing DEXTER from the machine the way the window's button promises.

The control window offers "Gỡ cài đặt" (uninstall). Option A: switch the
Windows startup entry off, delete the data folder and delete DEXTER.exe, so the
machine is back to how it was before the first run.

Windows locks the running binary, so the deletion happens in a detached script
that waits for this process to exit. These tests drive that plan with a fake
spawn and throwaway paths, never touching the installed copy or the live data
folder (which holds the real accounts).
"""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control"), str(root / "monitor")]
import backend
from backend import Problem


class UninstallPlan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(patch.object(tempfile, "tempdir", self.tmp.name))
        self.enterContext(patch.object(backend, "autostart_apply", return_value=False))
        self.home = Path(self.tmp.name) / "DexterLogin"
        (self.home / "telegram").mkdir(parents=True)
        (self.home / "telegram" / "accounts.sqlite").write_bytes(b"db")
        (self.home / "control.token").write_text("a" * 64)
        self.exe = Path(self.tmp.name) / "DEXTER.exe"
        self.exe.write_bytes(b"MZ")

    def tearDown(self):
        self.tmp.cleanup()

    def test_plan_names_the_data_folder_and_the_running_binary(self):
        folders, binary = backend.uninstall_targets(self.home, exe=self.exe)
        self.assertEqual(self.home, folders)
        self.assertEqual(self.exe, binary)

    def test_default_binary_is_the_one_running(self):
        with patch.object(backend.sys, "frozen", True, create=True), \
             patch.object(backend.sys, "executable", str(self.exe)):
            _, binary = backend.uninstall_targets(self.home)
        self.assertEqual(self.exe, binary)

    def test_script_waits_for_the_process_before_deleting(self):
        script = backend.uninstall_script(self.home, self.exe, pid=4321)
        text = script.read_text(encoding="utf-8-sig")
        self.assertLess(script.stat().st_size, 4096)
        # The wait must come before the deletions: the binary is still locked.
        self.assertLess(text.index("4321"), text.index("Remove-Item"))

    def test_script_deletes_data_then_binary_then_itself(self):
        script = backend.uninstall_script(self.home, self.exe, pid=7)
        text = script.read_text(encoding="utf-8-sig")
        data = text.index(str(self.home))
        binary = text.index(str(self.exe))
        self.assertLess(data, binary, "the folder goes first, the program last")
        self.assertIn("$PSCommandPath", text[text.rindex("Remove-Item"):])
        # A hidden, windowless run: nothing may flash on screen.
        self.assertNotIn("Write-Host", text)
        self.assertNotIn("Read-Host", text)

    def test_script_ends_the_process_if_it_refuses_to_leave(self):
        script = backend.uninstall_script(self.home, self.exe, pid=99)
        text = script.read_text(encoding="utf-8-sig")
        self.assertIn("Stop-Process", text)
        self.assertLess(text.index("4321") if "4321" in text else text.index("99"),
                        text.index("Stop-Process"))

    def test_uninstall_spawns_the_script_and_reports_what_it_will_remove(self):
        spawned = []
        report = backend.uninstall(self.home, exe=self.exe, spawn=spawned.append)
        self.assertEqual(1, len(spawned))
        self.assertTrue(spawned[0].exists())
        self.assertEqual({"data": str(self.home), "exe": str(self.exe)},
                         {k: report[k] for k in ("data", "exe")})

    def test_uninstall_turns_the_startup_entry_off_first(self):
        applied = []
        order = []
        with patch.object(backend, "autostart_apply", lambda on: applied.append(on) or False):
            backend.uninstall(self.home, exe=self.exe,
                              spawn=lambda path: order.append(len(applied)))
        self.assertEqual([False], applied)
        self.assertEqual([1], order, "the Run entry is switched off before anything is spawned")

    def test_a_refused_startup_entry_still_removes_the_files(self):
        def refuse(on):
            raise Problem("Không sửa được mục khởi động cùng Windows.")
        spawned = []
        with patch.object(backend, "autostart_apply", refuse):
            backend.uninstall(self.home, exe=self.exe, spawn=spawned.append)
        self.assertEqual(1, len(spawned), "a blocked registry must not cancel the removal")

    def test_a_missing_binary_or_folder_is_fine(self):
        spawned = []
        gone = Path(self.tmp.name) / "not-there.exe"
        report = backend.uninstall(self.home / "missing", exe=gone, spawn=spawned.append)
        self.assertEqual(str(gone), report["exe"])
        self.assertEqual(1, len(spawned))

    def test_script_only_mentions_existing_targets(self):
        script = backend.uninstall_script(self.home / "missing", self.exe, pid=1)
        text = script.read_text(encoding="utf-8-sig")
        self.assertNotIn(str(self.home / "missing"), text)
        self.assertIn(str(self.exe), text)


@unittest.skipUnless(os.name == "nt", "PowerShell is the Windows remover")
class DetachedLaunch(unittest.TestCase):
    """The script has to actually run once DEXTER is gone.

    A flag combination that starts PowerShell but never executes the body looks
    fine from Python — the process exits 0 — while the files stay behind. Only a
    real launch can tell the difference, so this drives it for real and watches
    the files disappear.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(patch.object(tempfile, "tempdir", self.tmp.name))
        self.home = Path(self.tmp.name) / "DexterLogin"
        (self.home / "telegram").mkdir(parents=True)
        (self.home / "telegram" / "accounts.sqlite").write_bytes(b"db")
        self.exe = Path(self.tmp.name) / "DEXTER.exe"
        self.exe.write_bytes(b"MZ")

    def tearDown(self):
        self.tmp.cleanup()

    def test_script_deletes_itself_and_both_targets(self):
        # pid 0 never matches, so the wait gives up at once.
        script = backend.uninstall_script(self.home, self.exe, pid=0, wait=1)
        # Keep the real detached process alive in the test until it has exited.
        launch = subprocess.Popen

        def track(*args, **kwargs):
            child = launch(*args, **kwargs)
            self.addCleanup(child.wait, timeout=10)
            return child

        with patch.object(subprocess, "Popen", track):
            backend._spawn_detached(script)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if not self.home.exists() and not self.exe.exists() and not script.exists():
                break
            time.sleep(0.25)
        self.assertFalse(self.home.exists(), "the data folder survived the uninstall")
        self.assertFalse(self.exe.exists(), "the binary survived the uninstall")
        self.assertFalse(script.exists(), "the script left itself behind")


if __name__ == "__main__":
    unittest.main()

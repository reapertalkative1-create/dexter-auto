"""The tray icon: bundled asset, click rules and launcher wiring.

The launcher tests drive main() with a fake tray so they never touch the real
notification area (and never bind the production port). The Win32 tests only
run on Windows.
"""
import asyncio
import ctypes
import os
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "login" / "control"), str(ROOT / "monitor"), str(ROOT / "tests")]
import tray as tray_mod
from launcher import main
from server import WEB_ORIGIN


class FakeTray:
    """Stands in for tray.Tray: records calls and exposes the callbacks."""

    def __init__(self, started=True):
        self.on_open = None
        self.on_quit = None
        self.started = started
        self.starts = 0
        self.stops = 0
        self.ready = threading.Event()

    def start(self):
        self.starts += 1
        self.ready.set()
        return self.started

    def stop(self):
        self.stops += 1
        return True


class TrayMenu(unittest.TestCase):
    def test_one_click_opens_and_double_click_is_swallowed(self):
        opened = []
        tray = tray_mod.Tray(on_open=lambda: opened.append(1))
        self.assertTrue(tray.open_now())
        self.assertFalse(tray.open_now())
        self.assertEqual(1, len(opened))
        tray._last_open -= tray_mod.OPEN_COOLDOWN + 1
        self.assertTrue(tray.open_now())
        self.assertEqual(2, len(opened))

    def test_menu_commands_open_and_quit(self):
        calls = []
        tray = tray_mod.Tray(on_open=lambda: calls.append("open"),
                             on_quit=lambda: calls.append("quit"))
        tray._command(tray_mod.OPEN_MENU_ID)
        tray._command(tray_mod.QUIT_MENU_ID)
        self.assertEqual(["open", "quit"], calls)

    def test_callback_failures_never_break_the_window(self):
        def boom():
            raise RuntimeError("no browser")
        tray = tray_mod.Tray(on_open=boom, on_quit=boom)
        self.assertTrue(tray.open_now())
        tray._command(tray_mod.QUIT_MENU_ID)

    def test_non_windows_has_no_tray_thread(self):
        if os.name == "nt":
            self.skipTest("Windows uses the real notification area")
        tray = tray_mod.Tray()
        self.assertFalse(tray.start())
        self.assertTrue(tray.stop())


def ico_entries(path):
    data = Path(path).read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    entries = []
    for i in range(count):
        w, h, _colors, _pad, _planes, bits, size, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + 16 * i)
        entries.append(dict(width=w or 256, height=h or 256, bits=bits,
                            blob=data[offset:offset + size]))
    return reserved, kind, entries


def dib_pixel(blob, width, x, y):
    """BGRA of a top-down pixel in a 32-bit icon bitmap (stored bottom-up)."""
    start = 40 + ((width - 1 - y) * width + x) * 4
    blue, green, red, alpha = blob[start:start + 4]
    return red, green, blue, alpha


class TrayIconAsset(unittest.TestCase):
    def test_bundled_ico_carries_the_tray_sizes(self):
        path = tray_mod.icon_file()
        self.assertIsNotNone(path, "login/control/dexter.ico is missing")
        reserved, kind, entries = ico_entries(path)
        self.assertEqual((0, 1), (reserved, kind))
        sizes = sorted({(e["width"], e["height"]) for e in entries})
        for side in (16, 20, 24, 32, 48, 64, 256):
            self.assertIn((side, side), sizes)
        self.assertTrue(all(e["bits"] == 32 for e in entries))
        for e in entries:
            self.assertEqual(e["width"], e["height"])
            blob = e["blob"]
            if e["width"] == 256:
                self.assertTrue(blob.startswith(b"\x89PNG\r\n\x1a\n"))
            else:
                size, width, height, planes, bits = struct.unpack_from("<IiiHH", blob, 0)
                self.assertEqual((40, e["width"], e["width"] * 2, 1, 32),
                                 (size, width, height, planes, bits))
                mask = ((e["width"] + 31) // 32) * 4 * e["width"]
                self.assertEqual(40 + e["width"] * e["width"] * 4 + mask, len(blob))

    def test_icon_pixels_are_the_orange_tile_with_a_white_d(self):
        _reserved, _kind, entries = ico_entries(tray_mod.icon_file())
        blob = next(e["blob"] for e in entries if e["width"] == 32)
        red, green, blue, alpha = dib_pixel(blob, 32, 0, 0)
        self.assertEqual(0, alpha, "tile corners must be transparent")
        # x = 10 and 11 of 32 fall on the left stem of the D, y = 16 on its waist.
        for x in (10, 11):
            red, green, blue, alpha = dib_pixel(blob, 32, x, 16)
            self.assertEqual((255, 255, 255, 255), (red, green, blue, alpha))
        # x = 7 sits just left of the straight stem: tile colour, no white bulge.
        red, green, blue, alpha = dib_pixel(blob, 32, 7, 16)
        self.assertEqual(255, alpha)
        self.assertGreater(red, 200)
        self.assertLess(blue, 110)
        # x = 18, y = 16 sits inside the open counter of the D.
        red, green, blue, alpha = dib_pixel(blob, 32, 18, 16)
        self.assertEqual(255, alpha)
        self.assertGreater(red, 200)
        self.assertLess(blue, 110)


@unittest.skipUnless(os.name == "nt", "Win32 notification area")
class WindowsTray(unittest.TestCase):
    def test_notify_icon_data_matches_the_windows_sdk(self):
        expected = 976 if ctypes.sizeof(ctypes.c_void_p) == 8 else 956
        self.assertEqual(expected, ctypes.sizeof(tray_mod.NOTIFYICONDATAW))

    def test_window_starts_and_stops_cleanly(self):
        tray = tray_mod.Tray()
        self.assertTrue(tray.start())
        try:
            self.assertTrue(tray.hwnd)
            self.assertTrue(tray_mod._IsWindow(tray.hwnd))
        finally:
            self.assertTrue(tray.stop())
        self.assertFalse(tray._thread.is_alive())

    def test_icon_loads_from_the_bundled_file(self):
        handle, owns = tray_mod.load_icon()
        try:
            self.assertTrue(handle)
            self.assertTrue(owns, "the bundled dexter.ico should load, not the fallback")
        finally:
            if owns and handle:
                tray_mod._DestroyIcon(handle)


class TrayLauncher(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def wait_for(self, predicate, timeout=5.0):
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while not predicate():
            if loop.time() > end:
                self.fail("timed out waiting for condition")
            await asyncio.sleep(0.02)

    async def test_tray_click_opens_the_dashboard_again(self):
        pages = []
        tray = FakeTray()
        job = asyncio.create_task(main(self.home, True, 0, pages.append, tray))
        try:
            await self.wait_for(tray.ready.is_set)
            self.assertEqual(1, tray.starts)
            self.assertEqual([], pages, "a background launch must stay quiet")
            worker = threading.Thread(target=tray.on_open)   # the tray thread
            worker.start()
            worker.join(5)
            await self.wait_for(lambda: pages)
            self.assertEqual(1, len(pages))
            self.assertTrue(pages[0].startswith(WEB_ORIGIN + "/#attach/"))
        finally:
            tray.on_quit()
            await asyncio.wait_for(job, 10)
        self.assertEqual(1, tray.stops)
        self.assertFalse((self.home / "controller.key").exists())

    async def test_tray_quit_from_another_thread_ends_main(self):
        tray = FakeTray()
        job = asyncio.create_task(main(self.home, True, 0, lambda url: None, tray))
        await self.wait_for(tray.ready.is_set)
        worker = threading.Thread(target=tray.on_quit)
        worker.start()
        worker.join(5)
        await asyncio.wait_for(job, 10)
        self.assertEqual(1, tray.stops)
        self.assertFalse((self.home / "controller.key").exists())

    async def test_failed_tray_start_leaves_the_backend_running(self):
        tray = FakeTray(started=False)
        job = asyncio.create_task(main(self.home, True, 0, lambda url: None, tray))
        try:
            await self.wait_for(tray.ready.is_set)
            await asyncio.sleep(0.05)
            self.assertFalse(job.done(), "no tray icon must not kill the backend")
            self.assertTrue((self.home / "controller.key").exists())
        finally:
            tray.on_quit()
            await asyncio.wait_for(job, 10)
        self.assertEqual(1, tray.stops)


if __name__ == "__main__":
    unittest.main()

"""DEXTER's own desktop window: server routes, the pywebview wrapper, launcher.

DEXTER.exe now shows its UI in a WebView2 window instead of opening the browser.
These tests cover the server routes that let the local panel run top-level, the
second-launch activation handshake, the window wrapper (with a fake webview so
no real GUI is needed), and the launcher wiring with a fake window and tray, so
nothing here touches the real notification area or the production port.
"""
import asyncio
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "login" / "control"), str(ROOT / "monitor"), str(ROOT / "tests")]
from test_local import Fake
from server import Controller, WEB_ORIGIN
import backend as backend_mod
import window as window_mod
from launcher import main, run_desktop


def wait_for(predicate, timeout=15.0):
    end = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > end:
            raise AssertionError("timed out waiting for condition")
        time.sleep(0.02)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class DesktopServer(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.pages = []
        self.ctrl = Controller(self.home, 0, self.pages.append)
        await self.ctrl.open(True, Fake)

    async def asyncTearDown(self):
        await self.ctrl.close()
        self.tmp.cleanup()

    async def request(self, verb, path, headers, body=b""):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.ctrl.port)
        writer.write((f"{verb} {path} HTTP/1.1\r\n" +
                      "".join(f"{k}: {v}\r\n" for k, v in headers.items()) +
                      f"Content-Length: {len(body)}\r\n\r\n").encode() + body)
        await writer.drain()
        raw = await reader.read()
        writer.close()
        await writer.wait_closed()
        head, payload = raw.split(b"\r\n\r\n", 1)
        return int(head.split()[1]), payload

    async def test_local_panel_loads_as_a_desktop_document(self):
        headers = {"host": self.ctrl.host, "sec-fetch-dest": "document", "sec-fetch-site": "none"}
        code, html = await self.request("GET", "/desktop/panel", headers)
        self.assertEqual(200, code)
        self.assertIn(b'id="tgPhone"', html)
        self.assertIn(b'id="appNav"', html)
        self.assertNotIn(self.ctrl.token.encode(), html)

    async def test_panel_stays_closed_to_unrelated_requests(self):
        for extra in ({"sec-fetch-dest": "script"}, {"sec-fetch-dest": "empty"}, {}):
            headers = {"host": self.ctrl.host, **extra}
            code, _ = await self.request("GET", "/desktop/panel", headers)
            self.assertEqual(403, code, extra)
        # The embedded dashboard path keeps working exactly as before.
        code, _ = await self.request("GET", "/desktop/panel", {
            "host": self.ctrl.host, "sec-fetch-dest": "iframe", "sec-fetch-site": "cross-site"})
        self.assertEqual(200, code)

    async def test_second_launch_can_bring_the_window_back(self):
        calls = []
        self.ctrl.on_activate = lambda: calls.append(1)
        good = {"host": self.ctrl.host, "x-dexter-key": self.ctrl.authority}
        code, body = await self.request("POST", "/desktop/activate", good)
        self.assertEqual(200, code)
        self.assertEqual({"ok": True}, json.loads(body))
        self.assertEqual(1, len(calls))
        for headers, verb in (
            ({"host": self.ctrl.host, "x-dexter-key": "0" * 64}, "POST"),
            ({"host": self.ctrl.host}, "POST"),
            (good, "GET"),
        ):
            code, _ = await self.request(verb, "/desktop/activate", headers)
            self.assertEqual(403, code, (verb, headers))
        self.assertEqual(1, len(calls))
        # A browser fallback instance has no window to activate.
        self.ctrl.on_activate = None
        code, _ = await self.request("POST", "/desktop/activate", good)
        self.assertEqual(403, code)


class DesktopControl(unittest.IsolatedAsyncioTestCase):
    """The window's own page: backend functions only, never the panel."""

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.pages = []
        self.ctrl = Controller(self.home, 0, self.pages.append)
        await self.ctrl.open(True, Fake)
        self.auth = {"host": self.ctrl.host, "x-dexter": self.ctrl.token,
                     "origin": self.ctrl.origin, "content-type": "application/json"}

    async def asyncTearDown(self):
        await self.ctrl.close()
        self.tmp.cleanup()

    async def request(self, verb, path, headers, body=b""):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.ctrl.port)
        writer.write((f"{verb} {path} HTTP/1.1\r\n" +
                      "".join(f"{k}: {v}\r\n" for k, v in headers.items()) +
                      f"Content-Length: {len(body)}\r\n\r\n").encode() + body)
        await writer.drain()
        raw = await reader.read()
        writer.close()
        await writer.wait_closed()
        head, payload = raw.split(b"\r\n\r\n", 1)
        return int(head.split()[1]), payload

    async def post(self, path, data, headers=None):
        body = json.dumps(data).encode()
        return await self.request("POST", path, headers or self.auth, body)

    def document(self):
        return {"host": self.ctrl.host, "sec-fetch-dest": "document", "sec-fetch-site": "none"}

    async def test_control_page_replaces_the_panel_in_the_window(self):
        code, html = await self.request("GET", "/desktop/control", self.document())
        self.assertEqual(200, code)
        text = html.decode()
        # A backend control surface, not the account manager pasted in.
        self.assertNotIn('id="tgQr"', text)
        self.assertNotIn('id="accountsPage"', text)
        for ident in ("status", "autostart", "swapKey", "pairCode", "pairSave",
                      "openPanel", "uninstall", "stats", "confirmUninstall"):
            self.assertIn(f'id="{ident}"', text, ident)
        # The page carries no token and never talks to another origin.
        self.assertNotIn(self.ctrl.token.encode(), html)
        self.assertIn("connect-src 'self'", text)

    async def test_control_page_ignores_requests_that_are_not_the_window(self):
        for extra in ({"sec-fetch-dest": "iframe"}, {"sec-fetch-dest": "empty"}, {}):
            code, _ = await self.request("GET", "/desktop/control", {"host": self.ctrl.host, **extra})
            self.assertEqual(403, code, extra)

    async def test_window_pages_need_the_token_while_health_stays_open(self):
        code, _ = await self.request("GET", "/desktop/control", self.document())
        self.assertEqual(200, code)
        self.assertIn("dexter", await self.ctrl.control_page())
        # The page is served without a secret: it unlocks itself from the
        # fragment grant, so an empty page is never a privilege.
        self.assertIn('id="status"', await self.ctrl.control_page(key="0" * 64))
        self.assertIn("dexter", await self.ctrl.control_page(key=self.ctrl.token))
        code, body = await self.request("GET", "/health", {"host": self.ctrl.host})
        self.assertEqual(200, code)
        self.assertEqual("dexter-local-background", json.loads(body)["service"])

    async def test_control_page_asks_for_a_session_ticket(self):
        text = await self.ctrl.control_page()
        # The window unlocks the panel with a ticket built from its own key.
        self.assertIn('/desktop/ticket', text)
        self.assertIn('"x-dexter-key"', text)

    async def test_ticket_trades_the_controller_key_for_the_panel_token(self):
        asked = []
        proof = "1700000000." + "a" * 32 + "." + "b" * 64
        self.ctrl.proof = lambda auth: asked.append(auth) or proof
        key = {"host": self.ctrl.host, "x-dexter-key": self.ctrl.authority,
               "sec-fetch-site": "same-origin"}
        code, body = await self.request("GET", "/desktop/ticket", key)
        self.assertEqual(200, code)
        self.assertEqual({"grant": proof}, json.loads(body))
        self.assertEqual([self.ctrl.authority], asked)
        # A wrong key is refused; a page with no key at all is the embedded
        # panel, which is already same-origin and may ask without one.
        for headers in ({**key, "x-dexter-key": "0" * 64},
                        {**key, "sec-fetch-site": "cross-site"}):
            code, _ = await self.request("GET", "/desktop/ticket", headers)
            self.assertEqual(403, code, headers)
        code, _ = await self.request("GET", "/desktop/ticket",
                                     {"host": self.ctrl.host, "sec-fetch-site": "same-origin"})
        self.assertEqual(200, code)

    async def test_stats_feed_the_quick_figures(self):
        code, body = await self.request("GET", "/desktop/stats", self.auth)
        self.assertEqual(200, code)
        data = json.loads(body)
        for name in ("version", "accounts", "live", "proxies", "alive", "paired", "share"):
            self.assertIn(name, data)
        self.assertEqual(0, data["accounts"])
        self.assertIsInstance(data["version"], str)

    async def test_autostart_switch_from_the_window(self):
        # This HTTP test must leave the signed-in user's Run entry untouched.
        # test_autostart exercises the real registry under a disposable name.
        apply = self.enterContext(patch.object(backend_mod, "autostart_apply", return_value=True))
        code, body = await self.post("/autostart", {"enabled": True})
        self.assertEqual(202, code)
        self.assertEqual(True, json.loads(body)["autostart"])
        code, _ = await self.post("/autostart", {"enabled": "yes"})
        self.assertEqual(409, code)
        apply.assert_called_once_with(True)

    async def test_pairing_code_from_the_window(self):
        # No real network: the invite client is replaced with one that answers
        # as the Worker would, so the test proves our own wiring.
        fake = lambda *args: {"id": "a" * 64, "agent_token": "b" * 64}
        self.ctrl.monitor.link.request = fake
        code, body = await self.post("/link", {"code": "e" * 32})
        self.assertEqual(202, code, body)
        self.assertIn("paired", json.loads(body))
        # A short code is refused with DEXTER's own wording.
        self.ctrl.monitor.link.disconnect()
        self.ctrl.monitor.link.request = fake
        code, body = await self.post("/link", {"code": "abc"})
        self.assertEqual(409, code)
        self.assertTrue(json.loads(body)["error"])

    async def test_open_panel_hands_the_dashboard_to_the_window(self):
        code, body = await self.post("/desktop/open-panel", {})
        self.assertEqual(202, code)
        self.assertTrue(json.loads(body)["ok"])
        from server import dashboard_url
        # A single-use grant, so the URL is compared by shape, not by value.
        self.assertEqual(1, len(self.pages))
        want = dashboard_url(self.ctrl.authority)
        self.assertEqual(want.split("#")[0], self.pages[0].split("#")[0])
        self.assertRegex(self.pages[0].split("#")[1],
                         r"^attach/[0-9]{10}\.[a-f0-9]{32}\.[a-f0-9]{64}$")

    async def test_control_actions_stay_behind_the_token(self):
        for path in ("/desktop/stats",):
            code, _ = await self.request("GET", path, {"host": self.ctrl.host})
            self.assertEqual(403, code, path)
        for path in ("/autostart", "/link", "/desktop/open-panel", "/desktop/uninstall"):
            code, _ = await self.post(path, {}, headers={"host": self.ctrl.host,
                                                        "origin": self.ctrl.origin,
                                                        "content-type": "application/json"})
            self.assertEqual(403, code, path)

    async def test_uninstall_removes_the_startup_entry_and_stops_dexter(self):
        from unittest.mock import patch
        calls = []
        def fake(home, exe=None):
            calls.append((Path(home), exe))
            return {"data": "x"}
        with patch.object(backend_mod, "uninstall", fake):
            code, body = await self.post("/desktop/uninstall", {"confirm": True})
        self.assertEqual(202, code, body)
        self.assertEqual("x", json.loads(body)["data"])
        self.assertEqual([(self.home, None)], calls)
        way = self.ctrl.on_uninstall
        self.assertIsNotNone(way)
        import asyncio as aio
        await aio.wait_for(self.ctrl.exit.wait(), 2)
        self.assertTrue(way)


class FakeLevels:
    """Mirrors a pythonnet enum: members hang off the enum type itself."""

    def __init__(self, name="Normal"):
        self.name = name

    def __str__(self):
        return self.name


FakeLevels.Normal = FakeLevels("Normal")
FakeLevels.Low = FakeLevels("Low")


class FakeCore:
    """The WebView2 controller bits window.py touches, on the fake UI thread."""

    def __init__(self):
        self.MemoryUsageTargetLevel = FakeLevels.Normal


class FakeNative:
    """Stands in for the WinForms form behind pywebview's window."""

    def __init__(self, core=None):
        self.webview = SimpleNamespace(CoreWebView2=core)
        self.WindowState = 0

    def Invoke(self, action):
        action()


class FakeEvent:
    """A pywebview Event: handlers appended with += and fired on the GUI thread."""

    def __init__(self):
        self._items = []

    def __iadd__(self, handler):
        self._items.append(handler)
        return self

    def fire(self):
        for handler in list(self._items):
            handler()


class FakeUI:
    """Just enough of a pywebview Window for the wrapper."""

    def __init__(self, native=None):
        self.native = native
        self.events = SimpleNamespace(
            closing=self, minimized=FakeEvent(), restored=FakeEvent())
        self.handlers = []
        self.calls = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def load_url(self, url):
        self.calls.append(("load", url))

    def show(self):
        self.calls.append(("show",))

    def restore(self):
        self.calls.append(("restore",))

    def minimize(self):
        self.calls.append(("minimize",))

    def hide(self):
        self.calls.append(("hide",))

    def destroy(self):
        self.calls.append(("destroy",))

    def _fire(self, name):
        getattr(self.events, name).fire()

    def request_close(self):
        """What pywebview asks the closing handlers: True cancels the close."""
        return any(handler() is False for handler in self.handlers)


class FakeWebView:
    def __init__(self, ui=None):
        self.settings = {"ALLOW_DOWNLOADS": False}
        self.ui = ui or FakeUI()
        self.created = []
        self.started = None

    def create_window(self, title, url=None, **options):
        self.created.append((title, url, options))
        return self.ui

    def start(self, func=None, **options):
        self.started = (func, options)
        if func is not None:
            func()


class WindowWrapper(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.fake = FakeWebView()
        self.window = window_mod.DesktopWindow(self.home, webview=self.fake)

    def tearDown(self):
        self.tmp.cleanup()

    def test_window_is_hidden_until_its_panel_url_is_loaded(self):
        ui = self.window.create()
        self.assertEqual(1, len(self.fake.created))
        title, url, options = self.fake.created[0]
        self.assertEqual("DEXTER", title)
        self.assertIsNone(url, "the panel URL is only known once the backend is up")
        self.assertEqual((window_mod.WIDTH, window_mod.HEIGHT), (options["width"], options["height"]))
        self.assertEqual((window_mod.MIN_WIDTH, window_mod.MIN_HEIGHT), tuple(options["min_size"]))
        self.assertTrue(options["hidden"])
        self.assertEqual("#0e0e0e", options["background_color"])
        # Closing the window is routed through the closing event.
        self.assertEqual([self.window._on_closing], ui.handlers)

    def test_downloads_are_enabled_for_the_proxy_export(self):
        self.window.create()
        self.assertIs(True, self.fake.settings["ALLOW_DOWNLOADS"])

    def test_gui_loop_uses_webview2_with_persistent_profile_and_icon(self):
        icon = self.home / "dexter.ico"
        icon.write_bytes(b"ico")
        window = window_mod.DesktopWindow(self.home, webview=self.fake, icon=icon)
        window.create()
        ran = []
        window.run(lambda: ran.append(1))
        self.assertEqual([1], ran)
        func, options = self.fake.started
        self.assertEqual("edgechromium", options["gui"])
        self.assertIs(False, options["private_mode"])
        self.assertEqual(str(self.home / "webview"), options["storage_path"])
        self.assertEqual(str(icon), options["icon"])

    def test_icon_falls_back_to_the_bundled_ico(self):
        fake = FakeWebView()
        window = window_mod.DesktopWindow(self.home, webview=fake)
        window.create()
        window.run()
        _, options = fake.started
        self.assertTrue(options["icon"].endswith("dexter.ico"), options)

    def test_load_and_show_drive_the_webview_window(self):
        ui = self.window.create()
        self.assertTrue(self.window.load("http://127.0.0.1:18769/desktop/panel#grant"))
        self.assertTrue(self.window.show())
        self.assertEqual([("load", "http://127.0.0.1:18769/desktop/panel#grant"),
                          ("show",), ("restore",)], ui.calls)

    def test_close_button_hides_to_the_tray_unless_quitting(self):
        ui = self.window.create()
        # The X button: the window hides and the close is cancelled.
        self.assertTrue(ui.request_close())
        # Directly hiding a normal WinForms window left WebView2 visible
        # to the document. Only a minimize before hiding stopped its timer.
        self.assertEqual([("minimize",), ("hide",)], ui.calls)
        self.assertFalse(self.window.quitting)
        # From the tray the window comes back.
        ui.calls.clear()
        self.assertTrue(self.window.show())
        self.assertEqual([("show",), ("restore",)], ui.calls)
        # Without a tray nothing could bring it back: the X must close it.
        self.window.hide_on_close = False
        ui.calls.clear()
        self.assertFalse(ui.request_close())
        self.assertEqual([], ui.calls)
        self.window.hide_on_close = True
        # Quitting lets the close through and show() refuses afterwards.
        self.window.close()
        self.assertTrue(self.window.quitting)
        self.assertIn(("destroy",), ui.calls)
        ui.calls.clear()
        self.assertFalse(ui.request_close())
        self.assertEqual([], ui.calls)
        self.assertFalse(self.window.show())

    def test_a_dead_window_never_raises(self):
        ui = self.window.create()
        def boom(*args):
            raise RuntimeError("cửa sổ đã đóng")
        ui.show = boom
        ui.hide = boom
        self.assertFalse(self.window.show())
        self.assertTrue(ui.request_close())   # hiding failed, close still cancelled
        self.window.close()                    # destroy errors are swallowed

    def test_tray_still_hides_if_minimize_is_unavailable(self):
        ui = self.window.create()
        def fail():
            raise RuntimeError("no minimize")
        ui.minimize = fail
        self.assertTrue(ui.request_close())
        self.assertIn(("hide",), ui.calls)

    def test_hidden_window_asks_webview2_for_low_memory_and_restores_normal(self):
        core = FakeCore()
        window = window_mod.DesktopWindow(
            self.home, webview=self.fake, native=FakeNative(core))
        ui = window.create()
        self.assertEqual("Normal", str(core.MemoryUsageTargetLevel))
        # The X button: minimized, hidden, then WebView2 is told to shed memory.
        self.assertTrue(ui.request_close())
        self.assertEqual("Low", str(core.MemoryUsageTargetLevel))
        # Raised again from the tray it must not stay low.
        ui.calls.clear()
        self.assertTrue(window.show())
        self.assertEqual("Normal", str(core.MemoryUsageTargetLevel))
        # Minimizing from the taskbar button counts as hidden too.
        ui._fire("minimized")
        self.assertEqual("Low", str(core.MemoryUsageTargetLevel))
        ui._fire("restored")
        self.assertEqual("Normal", str(core.MemoryUsageTargetLevel))
        # Quitting drops back to Normal so the next launch never inherits Low.
        ui._fire("minimized")
        window.close()
        self.assertEqual("Normal", str(core.MemoryUsageTargetLevel))

    def test_low_memory_waits_for_the_webview2_controller(self):
        # CoreWebView2 is None until WebView2 finishes initializing: no crash,
        # and a later hide still lowers memory once the controller exists.
        core = FakeCore()
        native = FakeNative(None)
        window = window_mod.DesktopWindow(self.home, webview=self.fake, native=native)
        ui = window.create()
        self.assertTrue(ui.request_close())
        native.webview.CoreWebView2 = core
        self.assertTrue(window.show())
        self.assertTrue(ui.request_close())
        self.assertEqual("Low", str(core.MemoryUsageTargetLevel))

    def test_low_memory_survives_a_runtime_without_the_api(self):
        window = window_mod.DesktopWindow(
            self.home, webview=self.fake, native=FakeNative("no controller"))
        ui = window.create()
        self.assertTrue(ui.request_close())
        self.assertIn(("hide",), ui.calls)
        self.assertTrue(window.show())
        self.assertFalse(window.quitting)


class FakeWinreg:
    HKEY_LOCAL_MACHINE, HKEY_CURRENT_USER = 1, 2

    def __init__(self, present):
        self.present = present

    def OpenKey(self, hive, path):
        if path not in self.present:
            raise FileNotFoundError(path)
        values = self.present[path]
        class Key:
            def __enter__(self): return self
            def __exit__(self, *exc): return False
            def __init__(inner): inner.values = values
        return Key()

    def QueryValueEx(self, key, name):
        return key.values[name], 1


class RuntimeProbe(unittest.TestCase):
    def test_non_windows_has_no_desktop_window(self):
        with patch.object(window_mod, "os", SimpleNamespace(name="posix")):
            self.assertFalse(window_mod.webview2_installed())
            self.assertFalse(window_mod.available())

    def test_runtime_is_read_from_the_edge_update_registry(self):
        key = (r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients"
               + "\\" + window_mod.WEBVIEW2_CLIENT)
        windows = SimpleNamespace(name="nt")
        with patch.object(window_mod, "os", windows):
            with patch.dict(sys.modules, {"winreg": FakeWinreg({key: {"pv": "159.0.4402.78"}})}):
                self.assertTrue(window_mod.webview2_installed())
            # A machine where Edge never installed the runtime: empty version.
            with patch.dict(sys.modules, {"winreg": FakeWinreg({key: {"pv": "0.0.0.0"}})}):
                self.assertFalse(window_mod.webview2_installed())
            with patch.dict(sys.modules, {"winreg": FakeWinreg({})}):
                self.assertFalse(window_mod.webview2_installed())

    def test_available_needs_pywebview_too(self):
        windows = SimpleNamespace(name="nt")
        with patch.object(window_mod, "os", windows):
            with patch.object(window_mod, "_webview", side_effect=ImportError("no pywebview")):
                self.assertFalse(window_mod.available())
            with patch.object(window_mod, "_webview", return_value=object()), \
                 patch.object(window_mod, "webview2_installed", return_value=False):
                self.assertFalse(window_mod.available())
            with patch.object(window_mod, "_webview", return_value=object()), \
                 patch.object(window_mod, "webview2_installed", return_value=True):
                self.assertTrue(window_mod.available())


class FakeTray:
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


class FakeWindow:
    """Stands in for window.DesktopWindow: a GUI loop that ends on close()."""

    def __init__(self):
        self.created = 0
        self.loaded = []
        self.shows = 0
        self.hides = 0
        self.closes = 0
        self.quitting = False
        self.hide_on_close = True
        self.error = None
        self.fail_run = None
        self._closed = threading.Event()

    def create(self):
        if self.error:
            raise self.error
        self.created += 1
        return self

    def run(self, driver):
        if self.fail_run:
            raise self.fail_run
        threading.Thread(target=self._drive, args=(driver,), daemon=True).start()
        if not self._closed.wait(20):
            raise RuntimeError("cửa sổ thử nghiệm không đóng")

    def _drive(self, driver):
        try:
            driver()
        finally:
            self._closed.set()

    def load(self, url):
        self.loaded.append(url)

    def show(self):
        self.shows += 1

    def hide(self):
        self.hides += 1

    def close(self):
        self.closes += 1
        self.quitting = True
        self._closed.set()

    def click_close(self):
        """The window's own X button; True when the close was allowed through."""
        if self.hide_on_close and not self.quitting:
            self.hides += 1
            return False
        self._closed.set()
        return True


class DesktopLauncher(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"

    def tearDown(self):
        self.tmp.cleanup()

    def launch(self, background=False, port=0, opener=None, tray=None, window=None):
        pages = [] if opener is None else opener
        tray = tray or FakeTray()
        window = window or FakeWindow()
        result = []
        job = threading.Thread(
            target=lambda: result.append(run_desktop(self.home, background, port, pages.append, tray, window)),
            name="desktop-test", daemon=True)
        job.start()
        return job, result, tray, window, pages

    def test_normal_launch_opens_the_window_on_the_control_page(self):
        job, result, tray, window, pages = self.launch()
        try:
            wait_for(lambda: window.loaded and window.shows == 1 and tray.ready.is_set())
            url = window.loaded[0]
            self.assertEqual(1, window.created)
            # The window is the backend control surface, not the account manager.
            self.assertRegex(url, r"^http://127\.0\.0\.1:\d+/desktop/control#[0-9]{10}\.[a-f0-9]{32}\.[a-f0-9]{64}$")
            self.assertEqual([], pages, "the window replaces the browser dashboard")
            self.assertTrue((self.home / "controller.key").exists())
            # Closing the window hides it and leaves DEXTER (and its tray) alive.
            self.assertFalse(window.click_close())
            wait_for(lambda: window.hides == 1)
            self.assertTrue(job.is_alive())
            self.assertTrue((self.home / "controller.key").exists())
            # A tray click brings the same window back from the tray thread.
            worker = threading.Thread(target=tray.on_open)
            worker.start(); worker.join(5)
            wait_for(lambda: window.shows == 2)
            tray.on_quit()
            job.join(15)
        finally:
            if job.is_alive():
                tray.on_quit(); job.join(5)
        self.assertEqual([True], result)
        self.assertEqual(1, tray.starts)
        self.assertEqual(1, tray.stops)
        self.assertFalse((self.home / "controller.key").exists())

    def test_background_launch_stays_in_the_tray_until_clicked(self):
        job, result, tray, window, pages = self.launch(background=True)
        try:
            wait_for(lambda: window.loaded and tray.ready.is_set())
            self.assertEqual(0, window.shows, "a background launch must stay quiet")
            self.assertEqual([], pages)
            worker = threading.Thread(target=tray.on_open)
            worker.start(); worker.join(5)
            wait_for(lambda: window.shows == 1)
            tray.on_quit()
            job.join(15)
        finally:
            if job.is_alive():
                tray.on_quit(); job.join(5)
        self.assertEqual([True], result)
        self.assertEqual(1, tray.stops)

    def test_without_a_tray_the_close_button_ends_dexter(self):
        tray = FakeTray(started=False)
        job, result, tray, window, pages = self.launch(tray=tray)
        try:
            wait_for(lambda: window.loaded and window.shows == 1)
            self.assertFalse(window.hide_on_close,
                             "without a tray icon, hiding would strand the app")
            # The X button now goes through and the backend shuts down with it.
            self.assertTrue(window.click_close())
            job.join(15)
        finally:
            if job.is_alive():
                tray.on_quit(); job.join(5)
        self.assertEqual([True], result)
        self.assertEqual(1, tray.stops)
        self.assertFalse((self.home / "controller.key").exists())

    def test_second_launch_brings_the_running_window_back(self):
        port = free_port()
        first_tray = FakeTray()
        first = FakeWindow()
        pages = []
        running = []
        thread = threading.Thread(
            target=lambda: running.append(run_desktop(self.home, False, port, pages.append, first_tray, first)),
            name="first-desktop", daemon=True)
        thread.start()
        second = FakeWindow()
        second_tray = FakeTray()
        try:
            wait_for(lambda: first.loaded and first.shows == 1 and first_tray.ready.is_set())
            self.assertTrue(run_desktop(self.home, False, port, pages.append, second_tray, second))
            wait_for(lambda: first.shows == 2)
            self.assertEqual([], second.loaded, "the second copy never needs the panel")
            self.assertEqual(0, second.shows)
            self.assertEqual([], pages, "the running desktop window is used, not the browser")
            self.assertEqual(0, second_tray.starts, "the second copy must not take the tray icon")
            self.assertTrue(first_tray.ready.is_set())
            first_tray.on_quit()
            thread.join(15)
        finally:
            if thread.is_alive():
                first_tray.on_quit(); thread.join(5)
        self.assertEqual([True], running)
        self.assertTrue(first.quitting)
        self.assertFalse((self.home / "controller.key").exists())

    def test_second_launch_of_a_background_copy_stays_quiet(self):
        port = free_port()
        first_tray = FakeTray()
        first = FakeWindow()
        pages = []
        running = []
        thread = threading.Thread(
            target=lambda: running.append(run_desktop(self.home, True, port, pages.append, first_tray, first)),
            name="first-desktop", daemon=True)
        thread.start()
        second = FakeWindow()
        second_tray = FakeTray()
        try:
            wait_for(lambda: first.loaded and first_tray.ready.is_set())
            self.assertTrue(run_desktop(self.home, True, port, pages.append, second_tray, second))
            self.assertEqual(0, first.shows, "a background second launch must not pop the window")
            self.assertEqual(0, second.shows)
            self.assertEqual([], pages)
            first_tray.on_quit()
            thread.join(15)
        finally:
            if thread.is_alive():
                first_tray.on_quit(); thread.join(5)
        self.assertEqual([True], running)

    def test_second_launch_against_a_browser_copy_opens_the_dashboard(self):
        port = free_port()
        pages = []
        tray = FakeTray()
        browser = []
        thread = threading.Thread(
            target=lambda: browser.append(asyncio.run(main(self.home, True, port, pages.append, tray))),
            name="browser-mode", daemon=True)
        thread.start()
        window = FakeWindow()
        try:
            wait_for(tray.ready.is_set)
            self.assertTrue(run_desktop(self.home, False, port, pages.append, FakeTray(), window))
            self.assertEqual(1, len(pages), "an older or browser-mode copy falls back to the browser link")
            self.assertTrue(pages[0].startswith(WEB_ORIGIN + "/#attach/"))
            self.assertEqual([], window.loaded)
            self.assertEqual(0, window.shows)
            tray.on_quit()
            thread.join(15)
        finally:
            if thread.is_alive():
                tray.on_quit(); thread.join(5)
        self.assertEqual([None], browser)
        self.assertFalse((self.home / "controller.key").exists())

    def test_no_window_means_fall_back_to_the_browser(self):
        broken = FakeWindow()
        broken.error = RuntimeError("thiếu WebView2")
        pages = []
        self.assertFalse(run_desktop(self.home, True, 0, pages.append, FakeTray(), broken))
        self.assertEqual([], pages)
        self.assertFalse((self.home / "controller.key").exists())

    def test_a_gui_that_never_starts_leaves_no_backend_behind(self):
        broken = FakeWindow()
        broken.fail_run = RuntimeError("pywebview must be run on a main thread.")
        tray = FakeTray()
        self.assertFalse(run_desktop(self.home, True, 0, lambda url: None, tray, broken))
        self.assertEqual(0, tray.starts)
        self.assertFalse((self.home / "controller.key").exists())


if __name__ == "__main__":
    unittest.main()

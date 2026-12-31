"""DEXTER's own window: the local panel page inside the system WebView2.

The page runs top-level here, so the app no longer needs a browser tab or the
web dashboard to be usable. Closing the window hides it to the notification
area; the tray icon, or starting DEXTER.exe again, brings it back.

pywebview is imported lazily: without the package, off Windows or without the
WebView2 runtime, available() is False and the launcher keeps the browser
dashboard as before. Everything here is a thin wrapper so the launcher can be
driven with a fake webview in tests and no real GUI.
"""
import os
from pathlib import Path

TITLE = "DEXTER"
WIDTH, HEIGHT = 1180, 820
MIN_WIDTH, MIN_HEIGHT = 900, 620
BACKGROUND = "#0e0e0e"
# The EdgeUpdate client id Microsoft documents for the WebView2 Runtime.
WEBVIEW2_CLIENT = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
WEBVIEW2_KEYS = (
    r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients" + "\\" + WEBVIEW2_CLIENT,
    r"SOFTWARE\Microsoft\EdgeUpdate\Clients" + "\\" + WEBVIEW2_CLIENT,
    r"Software\Microsoft\EdgeUpdate\Clients" + "\\" + WEBVIEW2_CLIENT,
)


def storage_path(home):
    """Where WebView2 keeps DEXTER's profile (localStorage, cookies)."""
    return Path(home) / "webview"


def webview2_installed():
    """Whether the WebView2 Runtime is present. Edge ships it with Windows 11."""
    if os.name != "nt":
        return False
    import winreg
    for index, path in enumerate(WEBVIEW2_KEYS):
        hive = winreg.HKEY_CURRENT_USER if index == 2 else winreg.HKEY_LOCAL_MACHINE
        try:
            with winreg.OpenKey(hive, path) as key:
                version = str(winreg.QueryValueEx(key, "pv")[0]).strip()
        except OSError:
            continue
        if version and version != "0.0.0.0":
            return True
    return False


def _webview():
    import webview
    return webview


def available():
    """pywebview can draw DEXTER's window here: Windows, package and runtime."""
    if os.name != "nt":
        return False
    try:
        _webview()
    except Exception:
        return False
    try:
        return webview2_installed()
    except Exception:
        return False


def icon_path():
    from tray import icon_file
    return icon_file()


class DesktopWindow:
    """The pywebview window, driven from the backend and tray threads.

    pywebview's window methods hop onto its GUI thread themselves (WinForms
    Invoke), so show(), load() and close() are safe to call from anywhere.
    create() and run() belong to the main thread, as pywebview requires.
    """

    def __init__(self, home, webview=None, icon=None, native=None):
        self.home = Path(home)
        self.ui = None
        self._webview = webview
        self._icon = icon
        # Tests pass the WinForms form directly; in production it hangs off
        # the created window as ui.native once WebView2 finishes initializing.
        self._native_hint = native
        self.quitting = False
        # Closing the window hides it to the tray, unless the launcher saw the
        # tray fail: then no icon could bring a hidden window back, so closing
        # must end DEXTER instead.
        self.hide_on_close = True

    def _load(self):
        if self._webview is None:
            self._webview = _webview()
        return self._webview

    def icon(self):
        if self._icon is not None:
            return self._icon
        try:
            return icon_path()
        except Exception:
            return None

    def create(self):
        if self.ui is not None:
            return self.ui
        wv = self._load()
        # pywebview blocks downloads by default; the proxy export is a download
        # (pywebview answers it with the system Save dialog).
        try:
            wv.settings["ALLOW_DOWNLOADS"] = True
        except Exception:
            pass
        self.ui = wv.create_window(
            TITLE, None, width=WIDTH, height=HEIGHT,
            min_size=(MIN_WIDTH, MIN_HEIGHT), hidden=True,
            background_color=BACKGROUND, text_select=True)
        self.ui.events.closing += self._on_closing
        # A minimized window is hidden from the screen just like a tray window,
        # so WebView2 may drop its memory there too; restoring reverses it.
        for name, handler in (("minimized", self._on_minimized),
                              ("restored", self._on_restored)):
            try:
                event = getattr(self.ui.events, name)
                event += handler
            except Exception:
                pass
        return self.ui

    def _on_closing(self):
        # pywebview cancels the close when a closing handler answers False.
        if self.quitting or not self.hide_on_close:
            return True
        # Hiding a normal WinForms window alone can leave document.hidden
        # false in WebView2. Minimize first so the page pauses its timer.
        # show() restores the normal state when the tray is clicked.
        try:
            self.ui.minimize()
        except Exception:
            pass
        try:
            self.ui.hide()
        except Exception:
            pass
        self._memory_level("Low")
        return False

    def _on_minimized(self):
        self._memory_level("Low")

    def _on_restored(self):
        self._memory_level("Normal")

    def _native(self):
        native = getattr(self.ui, "native", None)
        return native if native is not None else self._native_hint

    def _memory_level(self, name):
        """Ask WebView2 to shed memory while hidden, and to come back when shown.

        Microsoft's recommendation for a hidden WebView2 is
        MemoryUsageTargetLevel.Low (TrySuspend must not be mixed in). The
        property must be set on the UI thread, the controller only exists once
        WebView2 has initialized, and older runtimes lack the property: every
        case falls back to leaving the level alone. Hiding a window is no
        reason to fail, so nothing here raises.
        """
        native = self._native()
        if native is None:
            return False
        try:
            # pythonnet only exposes System once its runtime is loaded; in
            # DEXTER that happens when pywebview builds the WinForms form.
            import clr  # noqa: F401
            from System import Action
        except Exception:
            return False
        done = []

        def on_ui():
            try:
                core = getattr(getattr(native, "webview", None), "CoreWebView2", None)
                if core is None:
                    return
                # The enum type is only reachable through a current value, as
                # pythonnet exposes no static access from the type name.
                levels = type(core.MemoryUsageTargetLevel)
                target = getattr(levels, name, None)
                if target is not None:
                    core.MemoryUsageTargetLevel = target
                    done.append(True)
            except Exception:
                pass

        try:
            native.Invoke(Action(on_ui))
        except Exception:
            return False
        return bool(done)

    def run(self, driver=None):
        """Block the calling (main) thread on the GUI loop.

        `driver` runs in a thread pywebview starts once the GUI is ready, which
        is where the launcher puts the backend: a GUI that fails to initialize
        never starts it.
        """
        wv = self._load()
        options = {"gui": "edgechromium", "private_mode": False,
                   "storage_path": str(storage_path(self.home))}
        icon = self.icon()
        if icon is not None:
            options["icon"] = str(icon)
        if driver is None:
            wv.start(**options)
        else:
            wv.start(driver, **options)

    def load(self, url):
        ui = self.ui
        if ui is None:
            return False
        ui.load_url(url)
        return True

    def show(self):
        ui = self.ui
        if ui is None or self.quitting:
            return False
        try:
            ui.show()
            ui.restore()
            # Windows remembers SHOWMINIMIZED from the previous session, so a
            # restored window can come back as a taskbar button with no visible
            # frame. The WinForms form is the real window: force it to Normal.
            self._normal_state()
        except Exception:
            return False
        self._memory_level("Normal")
        return True

    def _normal_state(self):
        """Undo a remembered minimized/maximized state on the native window."""
        native = getattr(self.ui, "native", None)
        state = getattr(native, "WindowState", None)
        if state is None:
            return
        try:
            if int(getattr(state, "value__", state)) != 0:   # FormWindowState.Normal is 0
                native.WindowState = type(state)(0)
        except Exception:
            pass

    def close(self):
        """Let the next close through and end the GUI loop."""
        self.quitting = True
        ui = self.ui
        if ui is None:
            return
        # Never leave the persistent WebView2 profile on the low target.
        self._memory_level("Normal")
        try:
            ui.destroy()
        except Exception:
            pass

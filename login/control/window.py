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

    def __init__(self, home, webview=None, icon=None):
        self.home = Path(home)
        self.ui = None
        self._webview = webview
        self._icon = icon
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
        return False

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
        try:
            ui.destroy()
        except Exception:
            pass

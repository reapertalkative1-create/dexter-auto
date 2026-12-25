"""System-tray icon and menu for the desktop build.

Windows only. Every Win32 call goes through ctypes, so the shipped EXE carries
no extra package. Importing this module stays safe on other systems: the
Windows tables exist only there and Tray.start() simply answers False.

The icon lives in the notification area like Telegram's: one click opens the
dashboard in the default browser, right click offers the same and a way out.
"""
import ctypes
import os
import sys
import threading
import time
from pathlib import Path

OPEN_MENU_ID = 1001
QUIT_MENU_ID = 1002
WM_TRAY = 0x8001          # WM_APP + 1
TOOLTIP = "DEXTER đang chạy"
# A double click delivers two button-ups; opening twice would leave duplicate
# dashboard tabs, so a click that lands this soon after the last one is eaten.
OPEN_COOLDOWN = 0.8


def icon_file():
    """The bundled .ico: beside this file in a checkout, under _MEIPASS frozen."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    path = base / "dexter.ico"
    return path if path.is_file() else None


if os.name == "nt":
    from ctypes import wintypes

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                                 wintypes.WPARAM, wintypes.LPARAM)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    LR_LOADFROMFILE = 0x10
    IMAGE_ICON = 1
    SM_CXSMICON, SM_CYSMICON = 49, 50
    NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
    NIF_MESSAGE, NIF_ICON, NIF_TIP = 0x1, 0x2, 0x4
    MF_STRING, MF_SEPARATOR = 0x0, 0x800
    TPM_RIGHTBUTTON = 0x2
    WM_COMMAND, WM_CLOSE, WM_DESTROY, WM_NULL = 0x111, 0x10, 0x2, 0x0
    WM_LBUTTONUP, WM_RBUTTONUP, WM_CONTEXTMENU = 0x202, 0x205, 0x7B
    WM_TIMER = 0x113
    TIMER_ID = 7
    IDI_APPLICATION = 32512

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", GUID),
            ("hBalloonIcon", wintypes.HICON),
        ]

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
            ("hIconSm", wintypes.HICON),
        ]

    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("message", wintypes.UINT),
            ("wParam", wintypes.WPARAM),
            ("lParam", wintypes.LPARAM),
            ("time", wintypes.DWORD),
            ("pt", POINT),
            ("lPrivate", wintypes.DWORD),
        ]

    def _proto(lib, name, restype, *argtypes):
        fn = getattr(lib, name)
        fn.restype = restype
        fn.argtypes = list(argtypes)
        return fn

    _RegisterClassEx = _proto(user32, "RegisterClassExW", wintypes.ATOM,
                              ctypes.POINTER(WNDCLASSEXW))
    _UnregisterClass = _proto(user32, "UnregisterClassW", wintypes.BOOL,
                              wintypes.LPCWSTR, wintypes.HINSTANCE)
    _CreateWindowEx = _proto(user32, "CreateWindowExW", wintypes.HWND,
                             wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                             wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                             ctypes.c_int, ctypes.c_int, wintypes.HWND,
                             wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p)
    _DefWindowProc = _proto(user32, "DefWindowProcW", LRESULT, wintypes.HWND,
                            wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    _DestroyWindow = _proto(user32, "DestroyWindow", wintypes.BOOL, wintypes.HWND)
    _IsWindow = _proto(user32, "IsWindow", wintypes.BOOL, wintypes.HWND)
    _PostMessage = _proto(user32, "PostMessageW", wintypes.BOOL, wintypes.HWND,
                          wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    _GetMessage = _proto(user32, "GetMessageW", ctypes.c_int,
                         ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
    _TranslateMessage = _proto(user32, "TranslateMessage", wintypes.BOOL, ctypes.POINTER(MSG))
    _DispatchMessage = _proto(user32, "DispatchMessageW", LRESULT, ctypes.POINTER(MSG))
    _PostQuitMessage = _proto(user32, "PostQuitMessage", None, ctypes.c_int)
    _RegisterWindowMessage = _proto(user32, "RegisterWindowMessageW", wintypes.UINT,
                                    wintypes.LPCWSTR)
    _LoadIcon = _proto(user32, "LoadIconW", wintypes.HICON, wintypes.HINSTANCE, ctypes.c_void_p)
    _LoadImage = _proto(user32, "LoadImageW", wintypes.HANDLE, wintypes.HINSTANCE,
                        ctypes.c_void_p, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                        wintypes.UINT)
    _DestroyIcon = _proto(user32, "DestroyIcon", wintypes.BOOL, wintypes.HICON)
    _GetSystemMetrics = _proto(user32, "GetSystemMetrics", ctypes.c_int, ctypes.c_int)
    _CreatePopupMenu = _proto(user32, "CreatePopupMenu", wintypes.HMENU)
    _AppendMenu = _proto(user32, "AppendMenuW", wintypes.BOOL, wintypes.HMENU,
                         wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR)
    _SetMenuDefaultItem = _proto(user32, "SetMenuDefaultItem", wintypes.BOOL,
                                 wintypes.HMENU, wintypes.UINT, wintypes.UINT)
    _TrackPopupMenu = _proto(user32, "TrackPopupMenu", wintypes.BOOL, wintypes.HMENU,
                             wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             wintypes.HWND, ctypes.c_void_p)
    _DestroyMenu = _proto(user32, "DestroyMenu", wintypes.BOOL, wintypes.HMENU)
    _GetCursorPos = _proto(user32, "GetCursorPos", wintypes.BOOL, ctypes.POINTER(POINT))
    _SetForegroundWindow = _proto(user32, "SetForegroundWindow", wintypes.BOOL, wintypes.HWND)
    _SetTimer = _proto(user32, "SetTimer", ctypes.c_size_t, wintypes.HWND,
                       ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p)
    _KillTimer = _proto(user32, "KillTimer", wintypes.BOOL, wintypes.HWND, ctypes.c_size_t)
    _ShellNotifyIcon = _proto(shell32, "Shell_NotifyIconW", wintypes.BOOL,
                              wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW))
    _GetModuleHandle = _proto(kernel32, "GetModuleHandleW", wintypes.HMODULE, wintypes.LPCWSTR)

    def load_icon():
        """An HICON for the tray, and whether this module owns (must free) it."""
        cx = _GetSystemMetrics(SM_CXSMICON) or 16
        cy = _GetSystemMetrics(SM_CYSMICON) or 16
        path = icon_file()
        if path:
            handle = _LoadImage(None, str(path), IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
            if handle:
                return handle, True
        if getattr(sys, "frozen", False):
            # PyInstaller writes the .ico passed to --icon as resource 1.
            handle = _LoadImage(_GetModuleHandle(None), ctypes.c_void_p(1), IMAGE_ICON,
                                cx, cy, 0)
            if handle:
                return handle, True
        return _LoadIcon(None, ctypes.c_void_p(IDI_APPLICATION)), False


class Tray:
    """One icon in the notification area with a two-item right-click menu.

    The Win32 window is a hidden top-level window rather than a message-only
    one so it hears Explorer's TaskbarCreated broadcast and puts the icon back
    after a shell restart. Callbacks run on the tray thread; the launcher wraps
    them to hop onto the asyncio loop.
    """

    def __init__(self, on_open=None, on_quit=None, tooltip=TOOLTIP):
        self.on_open = on_open
        self.on_quit = on_quit
        self.tooltip = tooltip[:127]
        self.hwnd = None
        self.ready = threading.Event()
        self._thread = None
        self._icon = None
        self._owns_icon = False
        self._data = None
        self._wndproc = None
        self._class_name = "DexterTrayWindow-%d-%x" % (os.getpid(), id(self))
        self._taskbar_created = 0
        self._last_open = 0.0

    # -- public ---------------------------------------------------------
    def start(self):
        if os.name != "nt":
            return False
        self._thread = threading.Thread(target=self._run, name="dexter-tray", daemon=True)
        self._thread.start()
        self.ready.wait(3)
        return bool(self.hwnd)

    def stop(self, timeout=3.0):
        if os.name == "nt" and self.hwnd:
            _PostMessage(self.hwnd, WM_CLOSE, 0, 0)
        thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout)
        return not thread or not thread.is_alive()

    # -- actions --------------------------------------------------------
    def open_now(self):
        """Ask for the dashboard, ignoring a click that is just a double click."""
        now = time.monotonic()
        if now - self._last_open < OPEN_COOLDOWN:
            return False
        self._last_open = now
        self._call(self.on_open)
        return True

    def _call(self, callback):
        if callback is None:
            return
        try:
            callback()
        except Exception:
            pass

    def _command(self, ident):
        if ident == OPEN_MENU_ID:
            self.open_now()
        elif ident == QUIT_MENU_ID:
            self._call(self.on_quit)
            if self.hwnd:
                _PostMessage(self.hwnd, WM_CLOSE, 0, 0)

    # -- the window -----------------------------------------------------
    def _run(self):
        wndproc = WNDPROC(self._window_proc)
        self._wndproc = wndproc
        hinst = None
        try:
            hinst = _GetModuleHandle(None)
            self._taskbar_created = _RegisterWindowMessage("TaskbarCreated")
            cls = WNDCLASSEXW()
            cls.cbSize = ctypes.sizeof(WNDCLASSEXW)
            cls.lpfnWndProc = wndproc
            cls.hInstance = hinst
            cls.lpszClassName = self._class_name
            _RegisterClassEx(ctypes.byref(cls))
            self.hwnd = _CreateWindowEx(0, self._class_name, "DEXTER", 0, 0, 0, 0, 0,
                                        None, None, hinst, None)
            if not self.hwnd:
                return
            self._icon, self._owns_icon = load_icon()
            self.ready.set()
            self._add_icon()
            msg = MSG()
            while _GetMessage(ctypes.byref(msg), None, 0, 0) > 0:
                _TranslateMessage(ctypes.byref(msg))
                _DispatchMessage(ctypes.byref(msg))
        except Exception:
            pass
        finally:
            self.ready.set()
            self._remove_icon()
            if self.hwnd and _IsWindow(self.hwnd):
                _DestroyWindow(self.hwnd)
            self.hwnd = None
            if self._icon and self._owns_icon:
                _DestroyIcon(self._icon)
            self._icon = None
            if hinst is not None:
                _UnregisterClass(self._class_name, hinst)

    def _add_icon(self):
        if not self.hwnd:
            return False
        if self._data is None:
            data = NOTIFYICONDATAW()
            data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            data.hWnd = self.hwnd
            data.uID = 1
            data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            data.uCallbackMessage = WM_TRAY
            data.hIcon = self._icon
            data.szTip = self.tooltip
            self._data = data
        ok = _ShellNotifyIcon(NIM_ADD, ctypes.byref(self._data))
        if ok:
            _KillTimer(self.hwnd, TIMER_ID)
        else:
            # Explorer may not be up yet on a fresh sign-in: try again shortly.
            _SetTimer(self.hwnd, TIMER_ID, 2000, None)
        return bool(ok)

    def _remove_icon(self):
        if self._data is not None and self.hwnd:
            _ShellNotifyIcon(NIM_DELETE, ctypes.byref(self._data))
        self._data = None
        if self.hwnd:
            _KillTimer(self.hwnd, TIMER_ID)

    def _menu(self):
        menu = _CreatePopupMenu()
        _AppendMenu(menu, MF_STRING, OPEN_MENU_ID, "Mở bảng điều khiển")
        _AppendMenu(menu, MF_SEPARATOR, 0, None)
        _AppendMenu(menu, MF_STRING, QUIT_MENU_ID, "Thoát DEXTER")
        _SetMenuDefaultItem(menu, OPEN_MENU_ID, 0)
        return menu

    def _show_menu(self):
        menu = self._menu()
        if not menu:
            return
        try:
            point = POINT()
            _GetCursorPos(ctypes.byref(point))
            # The shell docs require this, or the menu stays up when clicking away.
            _SetForegroundWindow(self.hwnd)
            _TrackPopupMenu(menu, TPM_RIGHTBUTTON, point.x, point.y, 0, self.hwnd, None)
            _PostMessage(self.hwnd, WM_NULL, 0, 0)
        finally:
            _DestroyMenu(menu)

    def _window_proc(self, hwnd, message, wparam, lparam):
        try:
            if message == WM_TRAY:
                event = lparam & 0xFFFF
                if event == WM_LBUTTONUP:
                    self.open_now()
                    return 0
                if event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._show_menu()
                    return 0
                return 0
            if message == WM_COMMAND:
                self._command(wparam & 0xFFFF)
                return 0
            if message == WM_TIMER and wparam == TIMER_ID:
                if self._data is not None:
                    self._data = None
                self._add_icon()
                return 0
            if self._taskbar_created and message == self._taskbar_created:
                # Explorer restarted: the old icon is gone, add it back.
                self._data = None
                self._add_icon()
                return 0
            if message in (WM_CLOSE, WM_DESTROY):
                _PostQuitMessage(0)
                return 0
        except Exception:
            pass
        return _DefWindowProc(hwnd, message, wparam, lparam)

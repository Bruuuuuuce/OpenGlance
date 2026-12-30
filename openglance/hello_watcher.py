from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
from typing import Callable, List, Optional, Set, Tuple


EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_OBJECT_CREATE = 0x8000
EVENT_OBJECT_DESTROY = 0x8001
EVENT_OBJECT_SHOW = 0x8002
EVENT_OBJECT_HIDE = 0x8003

OBJID_WINDOW = 0
CHILDID_SELF = 0

WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

_CRED_CLASS = "Credential Dialog Xaml Host"
_CANDIDATE_CLASSES = frozenset({
    _CRED_CLASS,
    "Windows.UI.Core.CoreWindow",
    "Xaml_WindowedPopupClass",
    "ApplicationFrameWindow",
    "#32770",
})
# CredentialUIBroker triggers immediately even on CREATE (before SHOW) to beat WbioSrvc (~150ms).
# BioEnrollmentHost stays cached/hidden in background, so it only triggers when visible/foreground.
_INSTANT_EXES = frozenset({"credentialuibroker.exe"})
_VISIBLE_EXES = frozenset({"bioenrollmenthost.exe", "consent.exe"})
_ALL_HELLO_EXES = _INSTANT_EXES | _VISIBLE_EXES

_WINEVENTPROC = ctypes.WINFUNCTYPE(
    None,
    wt.HANDLE,  # hWinEventHook
    wt.DWORD,   # event
    wt.HWND,    # hwnd
    wt.LONG,    # idObject
    wt.LONG,    # idChild
    wt.DWORD,   # idEventThread
    wt.DWORD,   # dwmsEventTime
)


def _init_win32_apis():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.SetWinEventHook.argtypes = [
        wt.DWORD, wt.DWORD, wt.HMODULE, _WINEVENTPROC, wt.DWORD, wt.DWORD, wt.DWORD
    ]
    user32.SetWinEventHook.restype = wt.HANDLE

    user32.UnhookWinEvent.argtypes = [wt.HANDLE]
    user32.UnhookWinEvent.restype = wt.BOOL

    user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
    user32.FindWindowW.restype = wt.HWND

    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wt.HWND

    user32.IsWindow.argtypes = [wt.HWND]
    user32.IsWindow.restype = wt.BOOL

    user32.IsWindowVisible.argtypes = [wt.HWND]
    user32.IsWindowVisible.restype = wt.BOOL

    user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int

    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowThreadProcessId.restype = wt.DWORD

    kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel32.OpenProcess.restype = wt.HANDLE

    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    kernel32.CloseHandle.restype = wt.BOOL

    kernel32.QueryFullProcessImageNameW.argtypes = [
        wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)
    ]
    kernel32.QueryFullProcessImageNameW.restype = wt.BOOL

    return user32, kernel32


_USER32, _KERNEL32 = _init_win32_apis()


def _get_class_name(hwnd: int) -> str:
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(128)
    n = _USER32.GetClassNameW(hwnd, buf, 128)
    return buf.value if n > 0 else ""


def _get_exe_basename(hwnd: int) -> str:
    if not hwnd:
        return ""
    pid = wt.DWORD(0)
    _USER32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    hproc = _KERNEL32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not hproc:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        sz = wt.DWORD(512)
        if _KERNEL32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(sz)):
            return buf.value.rsplit("\\", 1)[-1].lower()
    finally:
        _KERNEL32.CloseHandle(hproc)
    return ""


class WindowsHelloWatcher:
    """Zero-CPU, millisecond-latency detector for Windows Hello / Passkey / Windows Security prompts.

    Uses out-of-context SetWinEventHook on the Qt GUI thread message loop so OpenGlance can
    release exclusive IR camera control within milliseconds—before WbioSrvc attempts to open the
    IR sensor—and automatically resume monitoring once the dialog closes.
    """

    def __init__(
        self,
        on_hello_started: Optional[Callable[[str], None]] = None,
        on_hello_ended: Optional[Callable[[], None]] = None,
    ) -> None:
        self._on_started = on_hello_started
        self._on_ended = on_hello_ended
        self._hooks: List[int] = []
        self._cb_ref = _WINEVENTPROC(self._handle_win_event)
        self._active_hwnds: Set[int] = set()
        self._running = False

    def start(self) -> bool:
        if self._running:
            return True
        flags = WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS
        ranges = [
            (EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND),
            (EVENT_OBJECT_CREATE, EVENT_OBJECT_HIDE),
        ]
        self._hooks.clear()
        for lo, hi in ranges:
            h = _USER32.SetWinEventHook(lo, hi, None, self._cb_ref, 0, 0, flags)
            if h:
                self._hooks.append(int(h))
        self._running = bool(self._hooks)
        return self._running

    def stop(self) -> None:
        for h in self._hooks:
            try:
                _USER32.UnhookWinEvent(h)
            except Exception:
                pass
        self._hooks.clear()
        self._active_hwnds.clear()
        self._running = False

    def _is_hello_window(self, hwnd: int, event: int) -> Tuple[bool, str]:
        if not hwnd:
            return False, ""
        cls = _get_class_name(hwnd)
        if cls == _CRED_CLASS:
            return True, _CRED_CLASS
        if event != EVENT_SYSTEM_FOREGROUND and cls not in _CANDIDATE_CLASSES:
            return False, ""
        exe = _get_exe_basename(hwnd)
        if exe in _INSTANT_EXES:
            return True, exe
        if exe in _VISIBLE_EXES:
            if event in (EVENT_OBJECT_SHOW, EVENT_SYSTEM_FOREGROUND) or _USER32.IsWindowVisible(hwnd):
                return True, exe
        return False, ""

    def _handle_win_event(
        self,
        _hook: int,
        event: int,
        hwnd: int,
        id_object: int,
        id_child: int,
        _thread_id: int,
        _event_time: int,
    ) -> None:
        if id_object != OBJID_WINDOW or id_child != CHILDID_SELF or not hwnd:
            return
        try:
            if event in (EVENT_OBJECT_DESTROY, EVENT_OBJECT_HIDE):
                if hwnd in self._active_hwnds:
                    self._active_hwnds.discard(hwnd)
                    if not self.is_windows_hello_active() and self._on_ended:
                        self._on_ended()
                return

            matched, reason = self._is_hello_window(hwnd, event)
            if matched:
                self._active_hwnds.add(int(hwnd))
                if self._on_started:
                    self._on_started(reason)
        except Exception:
            pass

    def is_windows_hello_active(self) -> bool:
        """Ultra-fast (<0.02 ms) check whether any Windows Hello / Passkey prompt is currently visible."""
        try:
            cred_hwnd = _USER32.FindWindowW(_CRED_CLASS, None)
            if cred_hwnd and _USER32.IsWindowVisible(cred_hwnd):
                self._active_hwnds.add(int(cred_hwnd))
                return True

            fg = _USER32.GetForegroundWindow()
            if fg:
                cls = _get_class_name(fg)
                if cls == _CRED_CLASS:
                    self._active_hwnds.add(int(fg))
                    return True
                if cls in _CANDIDATE_CLASSES:
                    exe = _get_exe_basename(fg)
                    if exe in _ALL_HELLO_EXES and _USER32.IsWindowVisible(fg):
                        self._active_hwnds.add(int(fg))
                        return True

            # Verify tracked HWNDs and prune hidden/destroyed ones
            still_alive: Set[int] = set()
            for h in list(self._active_hwnds):
                if _USER32.IsWindow(h) and _USER32.IsWindowVisible(h):
                    still_alive.add(h)
            self._active_hwnds = still_alive
            return bool(still_alive)
        except Exception:
            return False

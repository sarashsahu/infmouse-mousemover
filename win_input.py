"""Thin Win32 ctypes helpers for idle detection, cursor control, and global hotkeys."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import sys
import uuid
import winreg

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
ole32 = ctypes.OleDLL("ole32")
wtsapi32 = ctypes.WinDLL("wtsapi32", use_last_error=True)

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
MONITOR_DEFAULTTONEAREST = 2

WM_HOTKEY = 0x0312
WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 0x7
WTS_SESSION_UNLOCK = 0x8
NOTIFY_FOR_THIS_SESSION = 0
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_VALUE_NAME = "InfMouse"

ULONG_PTR = ctypes.c_size_t


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("dwTime", wintypes.DWORD),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
user32.GetLastInputInfo.restype = wintypes.BOOL
kernel32.GetTickCount.argtypes = []
kernel32.GetTickCount.restype = wintypes.DWORD
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL
user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.RegisterWindowMessageW.restype = wintypes.UINT
user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.DestroyIcon.restype = wintypes.BOOL
shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [wintypes.LPCWSTR]
shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
kernel32.SetThreadExecutionState.argtypes = [wintypes.DWORD]
kernel32.SetThreadExecutionState.restype = wintypes.DWORD
wtsapi32.WTSRegisterSessionNotification.argtypes = [wintypes.HWND, wintypes.DWORD]
wtsapi32.WTSRegisterSessionNotification.restype = wintypes.BOOL
wtsapi32.WTSUnRegisterSessionNotification.argtypes = [wintypes.HWND]
wtsapi32.WTSUnRegisterSessionNotification.restype = wintypes.BOOL


def get_idle_info() -> tuple[int, int]:
    """Return (idle_ms, last_input_tick) from Windows GetLastInputInfo."""
    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0, 0
    now_tick = kernel32.GetTickCount()
    # Mask to 32-bit so GetTickCount wrap-around (~49.7 days) stays accurate.
    idle_ms = (now_tick - lii.dwTime) & 0xFFFFFFFF
    return idle_ms, int(lii.dwTime)


def get_cursor_pos() -> tuple[int, int]:
    """Return current cursor position (x, y) in physical virtual-screen coordinates."""
    pt = wintypes.POINT()
    if not user32.GetCursorPos(ctypes.byref(pt)):
        return 0, 0
    return int(pt.x), int(pt.y)


def get_virtual_screen_bounds() -> tuple[int, int, int, int]:
    """Return (left, top, right, bottom) covering all connected monitors."""
    left = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    top = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    width = max(1, user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
    height = max(1, user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
    return left, top, left + width - 1, top + height - 1


def get_monitor_bounds_at(x: int, y: int) -> tuple[int, int, int, int]:
    """Return inclusive (left, top, right, bottom) bounds of the monitor nearest (x, y)."""
    hmon = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), MONITOR_DEFAULTTONEAREST)
    if hmon:
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            return int(r.left), int(r.top), int(r.right) - 1, int(r.bottom) - 1
    return get_virtual_screen_bounds()


def move_mouse_to(x: int, y: int) -> bool:
    """Move cursor via SendInput (counts as real OS input so idle timer resets)."""
    left, top, right, bottom = get_virtual_screen_bounds()
    width = max(1, right - left)
    height = max(1, bottom - top)
    clamped_x = max(left, min(right, int(x)))
    clamped_y = max(top, min(bottom, int(y)))

    norm_x = round((clamped_x - left) * 65535 / width)
    norm_y = round((clamped_y - top) * 65535 / height)

    inp = INPUT(
        type=INPUT_MOUSE,
        union=_INPUT_UNION(
            mi=MOUSEINPUT(
                dx=norm_x,
                dy=norm_y,
                mouseData=0,
                dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                time=0,
                dwExtraInfo=0,
            )
        ),
    )
    sent = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    return sent == 1


def register_hotkey(hwnd: int, hotkey_id: int, modifiers: int, vk: int) -> bool:
    """Register a system-wide hotkey bound to hwnd."""
    return bool(user32.RegisterHotKey(wintypes.HWND(hwnd), hotkey_id, modifiers | MOD_NOREPEAT, vk))


def unregister_hotkey(hwnd: int, hotkey_id: int) -> None:
    """Unregister a previously registered system-wide hotkey."""
    user32.UnregisterHotKey(wintypes.HWND(hwnd), hotkey_id)


def register_session_notification(hwnd: int) -> bool:
    """Subscribe hwnd to WM_WTSSESSION_CHANGE notifications for this session."""
    return bool(wtsapi32.WTSRegisterSessionNotification(wintypes.HWND(hwnd), NOTIFY_FOR_THIS_SESSION))


def unregister_session_notification(hwnd: int) -> None:
    """Unsubscribe hwnd from WM_WTSSESSION_CHANGE notifications."""
    wtsapi32.WTSUnRegisterSessionNotification(wintypes.HWND(hwnd))


def send_zero_move() -> bool:
    """Send a zero-displacement mouse input so OS idle resets without moving the cursor."""
    inp = INPUT(
        type=INPUT_MOUSE,
        union=_INPUT_UNION(
            mi=MOUSEINPUT(
                dx=0,
                dy=0,
                mouseData=0,
                dwFlags=MOUSEEVENTF_MOVE,
                time=0,
                dwExtraInfo=0,
            )
        ),
    )
    return user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) == 1


def set_keep_awake(enabled: bool) -> bool:
    """Prevent Windows system sleep and display off while enabled."""
    flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED if enabled else 0)
    return kernel32.SetThreadExecutionState(flags) != 0


def get_startup_command(app_script: str | None = None) -> str:
    """Build the command registered under HKCU Run for launching InfMouse minimized."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    exe_dir = os.path.dirname(sys.executable)
    pythonw = os.path.join(exe_dir, "pythonw.exe")
    runner = pythonw if os.path.isfile(pythonw) else sys.executable
    script_path = os.path.abspath(app_script or sys.argv[0])
    return f'"{runner}" "{script_path}" --minimized'


def is_autostart_enabled(value_name: str = STARTUP_VALUE_NAME, subkey: str = RUN_KEY_PATH) -> bool:
    """Return True if the Windows Run entry for InfMouse exists."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, value_name)
            return bool(val)
    except OSError:
        return False


def set_autostart_enabled(
    enabled: bool,
    command: str | None = None,
    value_name: str = STARTUP_VALUE_NAME,
    subkey: str = RUN_KEY_PATH,
) -> bool:
    """Add or remove the per-user Windows startup entry."""
    try:
        if enabled:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, command or get_startup_command())
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, value_name)
            except FileNotFoundError:
                pass
        return True
    except OSError:
        return False


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, text: str) -> "_GUID":
        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)


_CLSID_TASKBAR_LIST = _GUID.from_str("56FDF344-FD6D-11d0-958A-006097C9A090")
_IID_ITASKBAR_LIST3 = _GUID.from_str("EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF")
_CLSCTX_INPROC_SERVER = 1


def set_app_user_model_id(app_id: str) -> bool:
    """Bind process windows to an explicit Windows AppUserModelID before UI creation."""
    try:
        return shell32.SetCurrentProcessExplicitAppUserModelID(app_id) == 0
    except OSError:
        return False


def register_window_message(name: str) -> int:
    """Register a Windows broadcast message ID such as TaskbarButtonCreated."""
    return int(user32.RegisterWindowMessageW(name))


def destroy_icon(hicon: int) -> None:
    """Release a Win32 HICON handle safely."""
    if hicon:
        user32.DestroyIcon(wintypes.HICON(hicon))


class TaskbarOverlay:
    """Minimal COM wrapper around ITaskbarList3::SetOverlayIcon for live taskbar badges."""

    def __init__(self) -> None:
        self._ptr: ctypes.c_void_p | None = None
        self._hr_init = None
        self._set_overlay = None
        self._release = None
        self._ready = False
        self._owned_hicon: int = 0

    def _ensure_ready(self) -> bool:
        if self._ready and self._ptr is not None:
            return True
        try:
            ptr = ctypes.c_void_p()
            hr = ole32.CoCreateInstance(
                ctypes.byref(_CLSID_TASKBAR_LIST),
                None,
                _CLSCTX_INPROC_SERVER,
                ctypes.byref(_IID_ITASKBAR_LIST3),
                ctypes.byref(ptr),
            )
            if hr != 0 or not ptr.value:
                return False
            vtbl = ctypes.cast(
                ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0],
                ctypes.POINTER(ctypes.c_void_p),
            )
            hr_init = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtbl[3])
            set_overlay = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, wintypes.HWND, wintypes.HICON, wintypes.LPCWSTR
            )(vtbl[18])
            release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
            if hr_init(ptr) != 0:
                release(ptr)
                return False
            self._ptr = ptr
            self._hr_init = hr_init
            self._set_overlay = set_overlay
            self._release = release
            self._ready = True
            return True
        except OSError:
            return False

    def set_overlay_icon(self, hwnd: int, hicon: int, description: str) -> bool:
        """Apply an HICON overlay badge on hwnd's taskbar button; takes ownership of hicon."""
        prev = self._owned_hicon
        self._owned_hicon = int(hicon) if hicon else 0
        ok = False
        if hwnd and self._ensure_ready() and self._ptr is not None and self._set_overlay is not None:
            try:
                ok = self._set_overlay(self._ptr, wintypes.HWND(hwnd), wintypes.HICON(self._owned_hicon), description) == 0
            except OSError:
                ok = False
        if prev and prev != self._owned_hicon:
            destroy_icon(prev)
        return ok

    def dispose(self) -> None:
        if self._owned_hicon:
            destroy_icon(self._owned_hicon)
            self._owned_hicon = 0
        if self._ptr is not None and self._release is not None:
            try:
                self._release(self._ptr)
            except OSError:
                pass
        self._ptr = None
        self._ready = False

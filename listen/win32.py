"""Win32 pieces: a low-level mouse hook, windows under the pointer, synthetic keys, hotkeys, title bars."""
import ctypes
import os
import winreg
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
shell32 = ctypes.WinDLL("shell32")
LRESULT = ctypes.c_ssize_t


def _sig(fn, args, res):
    fn.argtypes, fn.restype = args, res


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wt.POINT), ("mouseData", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
ENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

_sig(user32.SetWindowsHookExW, [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD], wt.HHOOK)
_sig(user32.CallNextHookEx, [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM], LRESULT)
_sig(user32.UnhookWindowsHookEx, [wt.HHOOK], wt.BOOL)
_sig(user32.GetForegroundWindow, [], wt.HWND)
_sig(user32.SetForegroundWindow, [wt.HWND], wt.BOOL)
_sig(user32.BringWindowToTop, [wt.HWND], wt.BOOL)
_sig(user32.IsWindow, [wt.HWND], wt.BOOL)
_sig(user32.IsWindowVisible, [wt.HWND], wt.BOOL)
_sig(user32.IsIconic, [wt.HWND], wt.BOOL)
_sig(user32.WindowFromPoint, [wt.POINT], wt.HWND)
_sig(user32.GetAncestor, [wt.HWND, wt.UINT], wt.HWND)
_sig(user32.GetWindowRect, [wt.HWND, ctypes.POINTER(wt.RECT)], wt.BOOL)
_sig(user32.GetClassNameW, [wt.HWND, wt.LPWSTR, ctypes.c_int], ctypes.c_int)
_sig(user32.EnumWindows, [ENUMPROC, wt.LPARAM], wt.BOOL)
_sig(user32.GetWindowThreadProcessId, [wt.HWND, ctypes.POINTER(wt.DWORD)], wt.DWORD)
_sig(user32.AttachThreadInput, [wt.DWORD, wt.DWORD, wt.BOOL], wt.BOOL)
_sig(user32.GetAsyncKeyState, [ctypes.c_int], ctypes.c_short)
_sig(user32.GetClipboardSequenceNumber, [], wt.DWORD)
_sig(user32.GetDoubleClickTime, [], wt.UINT)
_sig(user32.RegisterHotKey, [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT], wt.BOOL)
_sig(user32.UnregisterHotKey, [wt.HWND, ctypes.c_int], wt.BOOL)
_sig(kernel32.GetModuleHandleW, [wt.LPCWSTR], wt.HMODULE)
_sig(kernel32.GetCurrentThreadId, [], wt.DWORD)
_sig(kernel32.OpenProcess, [wt.DWORD, wt.BOOL, wt.DWORD], wt.HANDLE)
_sig(kernel32.QueryFullProcessImageNameW, [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)], wt.BOOL)
_sig(kernel32.CloseHandle, [wt.HANDLE], wt.BOOL)
_sig(kernel32.CreateMutexW, [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR], wt.HANDLE)
_sig(dwmapi.DwmSetWindowAttribute, [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD], ctypes.c_long)
_sig(dwmapi.DwmGetWindowAttribute, [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD], ctypes.c_long)
_sig(shell32.SetCurrentProcessExplicitAppUserModelID, [wt.LPCWSTR], ctypes.c_long)


def set_app_id(app_id):
    try:
        shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def _colorref(hex_color):
    h = hex_color.lstrip("#")
    return int(h[0:2], 16) | int(h[2:4], 16) << 8 | int(h[4:6], 16) << 16


def _dwm(hwnd, attr, value):
    v = ctypes.c_int(value)
    dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))


def style_titlebar(hwnd, caption, text, border, dark=True):
    _dwm(hwnd, 20, 1 if dark else 0)
    _dwm(hwnd, 35, _colorref(caption))
    _dwm(hwnd, 36, _colorref(text))
    _dwm(hwnd, 34, _colorref(border))


def round_corners(hwnd):
    _dwm(hwnd, 33, 2)


def apps_dark():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return True


# -- low-level mouse hook ----------------------------------------------------
WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONDOWN, WM_RBUTTONUP = 0x201, 0x202, 0x204, 0x205
_hook = {"handle": None, "proc": None}


def install_mouse_hook(on_event):
    """Call on_event(message, x, y) for button presses anywhere (physical pixels). Mouse moves are ignored
    straight away so the hook never slows the pointer down."""
    def proc(code, wparam, lparam):
        if code == 0 and wparam in (WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONDOWN, WM_RBUTTONUP):
            info = MSLLHOOKSTRUCT.from_address(lparam)
            try:
                on_event(wparam, info.pt.x, info.pt.y)
            except Exception:
                pass
        return user32.CallNextHookEx(None, code, wparam, lparam)

    _hook["proc"] = HOOKPROC(proc)
    _hook["handle"] = user32.SetWindowsHookExW(14, _hook["proc"], kernel32.GetModuleHandleW(None), 0)
    return bool(_hook["handle"])


def remove_mouse_hook():
    if _hook["handle"]:
        user32.UnhookWindowsHookEx(_hook["handle"])
        _hook["handle"] = None


def double_click_ms():
    return user32.GetDoubleClickTime()


# -- windows ---------------------------------------------------------------
def foreground():
    return user32.GetForegroundWindow()


def window_pid(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def process_exe(pid):
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(520), wt.DWORD(520)
        ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        return os.path.basename(buf.value).lower() if ok else ""
    finally:
        kernel32.CloseHandle(handle)


def root_window_at(x, y):
    hwnd = user32.WindowFromPoint(wt.POINT(x, y))
    return user32.GetAncestor(hwnd, 2) if hwnd else None  # GA_ROOT


def class_name(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _bounds(hwnd):
    r = wt.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:  # extended frame bounds
        user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _cloaked(hwnd):
    v = ctypes.c_int()
    dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(v), ctypes.sizeof(v))
    return v.value != 0


def window_rect_at(x, y, skip_pid):
    """Bounds (physical px) of the top visible app window under a point, skipping our own windows."""
    found = []

    def visit(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd) or _cloaked(hwnd) or window_pid(hwnd) == skip_pid:
            return True
        l, t, r, b = _bounds(hwnd)
        if l <= x < r and t <= y < b and r - l > 40 and b - t > 40:
            found.append((l, t, r, b))
            return False
        return True

    user32.EnumWindows(ENUMPROC(visit), 0)  # top of the z-order first
    return found[0] if found else None


def force_foreground(hwnd):
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    if user32.GetForegroundWindow() == hwnd:
        return True
    fg = user32.GetForegroundWindow()
    me = kernel32.GetCurrentThreadId()
    other = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = bool(other and other != me and user32.AttachThreadInput(me, other, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(me, other, False)
    return user32.GetForegroundWindow() == hwnd


# -- synthetic keys ------------------------------------------------------------
class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


_sig(user32.SendInput, [wt.UINT, ctypes.POINTER(_INPUT), ctypes.c_int], wt.UINT)
VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN, VK_C = 0x10, 0x11, 0x12, 0x5B, 0x5C, 0x43
TERMINALS = {"windowsterminal.exe", "wt.exe", "conhost.exe", "openconsole.exe", "mintty.exe", "alacritty.exe",
             "wezterm-gui.exe", "kitty.exe"}


def _keys(*events):
    arr = (_INPUT * len(events))()
    for i, (vk, up) in enumerate(events):
        arr[i].type = 1
        arr[i].u.ki = _KEYBDINPUT(vk, 0, 2 if up else 0, 0, 0)
    return user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT)) == len(events)


def send_copy(target):
    """Press Ctrl+C in `target` (Ctrl+Shift+C in terminals, where Ctrl+C would interrupt). Only if it has focus."""
    if user32.GetForegroundWindow() != target:
        return False
    held = [vk for vk in (VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN) if user32.GetAsyncKeyState(vk) & 0x8000]
    keys = [(vk, True) for vk in held] + [(VK_CONTROL, False)]
    terminal = process_exe(window_pid(target)) in TERMINALS
    if terminal:
        keys.append((VK_SHIFT, False))
    keys += [(VK_C, False), (VK_C, True)]
    if terminal:
        keys.append((VK_SHIFT, True))
    keys.append((VK_CONTROL, True))
    return _keys(*keys)


def clipboard_sequence():
    return user32.GetClipboardSequenceNumber()


def hold_named_mutex(name):
    """Create a named mutex (other apps can see it exists); close the handle to remove it."""
    return kernel32.CreateMutexW(None, False, name)


def release_handle(handle):
    if handle:
        kernel32.CloseHandle(handle)


# -- global hotkeys ----------------------------------------------------------
_MODS = {"ctrl": 0x2, "alt": 0x1, "shift": 0x4, "meta": 0x8, "win": 0x8}
_KEYNAMES = {"SPACE": 0x20, "PGUP": 0x21, "PGDOWN": 0x22, "END": 0x23, "HOME": 0x24, "LEFT": 0x25, "UP": 0x26,
             "RIGHT": 0x27, "DOWN": 0x28, "INS": 0x2D, "DEL": 0x2E, ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD,
             ".": 0xBE, "/": 0xBF, "`": 0xC0, "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE}


def parse_hotkey(text):
    parts = [p.strip() for p in (text or "").split("+") if p.strip()]
    if len(parts) < 2:
        return None
    mods = 0
    for p in parts[:-1]:
        if p.lower() not in _MODS:
            return None
        mods |= _MODS[p.lower()]
    key = parts[-1].upper()
    if len(key) == 1 and key.isalnum():
        vk = ord(key)
    elif key.startswith("F") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x6F + int(key[1:])
    else:
        vk = _KEYNAMES.get(key)
    return (mods, vk) if vk else None


def register_hotkey(hwnd, hotkey_id, text):
    parsed = parse_hotkey(text)
    if not parsed:
        return False
    mods, vk = parsed
    return bool(user32.RegisterHotKey(hwnd, hotkey_id, mods | 0x4000, vk))


def unregister_hotkey(hwnd, hotkey_id):
    user32.UnregisterHotKey(hwnd, hotkey_id)


_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def set_autostart(enabled, command, name="Listen"):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(k, name)
            except FileNotFoundError:
                pass

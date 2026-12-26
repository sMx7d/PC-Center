"""Thin ctypes wrappers around Win32 (no pywin32 needed). Safe to import on any OS;
on non-Windows every function returns a harmless default so the logic can be tested."""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes
from pathlib import Path

IS_WIN = os.name == "nt"

VK_VOLUME_MUTE, VK_VOLUME_DOWN, VK_VOLUME_UP = 0xAD, 0xAE, 0xAF
VK_MEDIA_NEXT, VK_MEDIA_PREV, VK_MEDIA_STOP, VK_MEDIA_PLAY = 0xB0, 0xB1, 0xB2, 0xB3

WM_CLOSE = 0x0010
WM_SYSCOMMAND = 0x0112
SC_MONITORPOWER = 0xF170
GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_MAXIMIZEBOX = 0x00010000
WS_EX_TOOLWINDOW = 0x00000080
GW_OWNER = 4
SW_MAXIMIZE = 3

_SHELL_CLASSES = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow",
    "XamlExplorerHostIslandWindow", "NotifyIconOverflowWindow", "DV2ControlHost", "NativeHWNDHost",
}

if IS_WIN:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    user32.OpenInputDesktop.restype = wintypes.HANDLE
    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
    user32.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]
    user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    dwmapi = ctypes.WinDLL("dwmapi")
    dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
else:  # pragma: no cover
    user32 = kernel32 = shell32 = dwmapi = None


# ── process / DPI ───────────────────────────────────────────────────────────
def init_process() -> None:
    """Make the process DPI-aware so screenshot and click coordinates match real pixels."""
    if not IS_WIN:
        return
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def primary_size() -> tuple[int, int]:
    if not IS_WIN:
        return 1920, 1080
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


_dll_cache: dict[str, ctypes.WinDLL] = {}


def _dll(name: str) -> ctypes.WinDLL:
    d = _dll_cache.get(name)
    if d is None:
        d = ctypes.WinDLL(name)
        _dll_cache[name] = d
    return d


def is_admin() -> bool:
    if not IS_WIN:
        return os.geteuid() == 0 if hasattr(os, "geteuid") else False
    try:
        return bool(_dll("shell32").IsUserAnAdmin())
    except Exception:
        return False


def safe_boot_mode() -> int:
    """0 = normal boot, 1 = Safe Mode, 2 = Safe Mode with networking."""
    return user32.GetSystemMetrics(67) if IS_WIN else 0


def screen_locked() -> bool:
    """True when the lock screen / UAC secure desktop is showing (screen is not capturable)."""
    if not IS_WIN:
        return False
    try:
        h = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
        if h:
            user32.CloseDesktop(h)
            return False
        # Couldn't open the input desktop: locked / UAC prompt... unless we can still see a
        # foreground window on our own desktop (then it was a permissions quirk, not a lock).
        return not user32.GetForegroundWindow()
    except Exception:
        return False


def trim_memory() -> None:
    """Ask Windows to trim this process's working set (lower RAM shown in Task Manager)."""
    if not IS_WIN:
        return
    try:
        psapi = _dll("psapi")
        psapi.EmptyWorkingSet.argtypes = [wintypes.HANDLE]
        psapi.EmptyWorkingSet(kernel32.GetCurrentProcess())
    except Exception:
        pass


def single_instance(name: str = "Local\\PCHeadquartersBot", wait: float = 0.0) -> bool:
    """Named-mutex guard. wait>0 lets a restarting instance wait for the old one to exit."""
    if not IS_WIN:
        return True
    deadline = time.time() + wait
    while True:
        h = kernel32.CreateMutexW(None, False, name)
        err = ctypes.get_last_error()
        if h and err != 183:  # ERROR_ALREADY_EXISTS
            _keep["mutex"] = h
            return True
        if h:
            kernel32.CloseHandle(h)
        if time.time() >= deadline:
            return False
        time.sleep(0.5)


_keep: dict = {}


# ── windows ─────────────────────────────────────────────────────────────────
def _title(hwnd) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _class(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _pid(hwnd) -> int:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _cloaked(hwnd) -> bool:
    try:
        val = wintypes.DWORD(0)
        dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(val), ctypes.sizeof(val))
        return bool(val.value)
    except Exception:
        return False


def foreground() -> dict | None:
    if not IS_WIN:
        return None
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    return {"hwnd": hwnd, "title": _title(hwnd), "pid": _pid(hwnd), "cls": _class(hwnd)}


def is_shell_window(info: dict | None) -> bool:
    if not info:
        return True
    cls = info.get("cls", "")
    return cls in _SHELL_CLASSES or any(p in cls for p in ("StartMenu", "SearchUI", "Cortana", "LauncherTip"))


def app_windows(exclude_pids=()) -> list[dict]:
    """Visible, top-level, user-facing windows (no tool windows, no shell, no cloaked UWP shells)."""
    if not IS_WIN:
        return []
    out: list[dict] = []
    skip = set(exclude_pids)

    def cb(hwnd, _lparam):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
                return True
            if user32.GetWindow(hwnd, GW_OWNER):
                return True
            title = _title(hwnd)
            if not title or _class(hwnd) in _SHELL_CLASSES or _cloaked(hwnd):
                return True
            pid = _pid(hwnd)
            if pid in skip:
                return True
            out.append({"hwnd": hwnd, "title": title, "pid": pid})
        except Exception:
            pass
        return True

    proc = WNDENUMPROC(cb)
    user32.EnumWindows(proc, 0)
    return out


def close_window(hwnd) -> bool:
    return bool(IS_WIN and user32.PostMessageW(hwnd, WM_CLOSE, 0, 0))


def focus_window(hwnd) -> bool:
    """Restore (if minimized) and bring a window to the foreground."""
    if not IS_WIN or not hwnd:
        return False
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        return bool(user32.SetForegroundWindow(hwnd))
    except Exception:
        return False


def minimize_window(hwnd) -> bool:
    if not IS_WIN or not hwnd:
        return False
    try:
        return bool(user32.ShowWindow(hwnd, 6))  # SW_MINIMIZE
    except Exception:
        return False


def is_zoomed(hwnd) -> bool:
    return bool(IS_WIN and user32.IsZoomed(hwnd))


def can_maximize(hwnd) -> bool:
    if not IS_WIN:
        return False
    style = user32.GetWindowLongW(hwnd, GWL_STYLE)
    ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    return bool(style & WS_MAXIMIZEBOX) and not (ex & WS_EX_TOOLWINDOW)


def maximize(hwnd) -> None:
    if IS_WIN:
        user32.ShowWindow(hwnd, SW_MAXIMIZE)


def covers_screen(hwnd) -> bool:
    """True for borderless-fullscreen windows (games, video players)."""
    if not IS_WIN:
        return False
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = primary_size()
    return (r.right - r.left) >= w and (r.bottom - r.top) >= h


# ── power ───────────────────────────────────────────────────────────────────
def lock_workstation() -> bool:
    return bool(IS_WIN and user32.LockWorkStation())


def suspend(hibernate: bool = False) -> None:
    """Sleep the PC. Called through ctypes (NOT rundll32) so it sleeps even when hibernation is enabled."""
    if not IS_WIN:
        return
    fn = _dll("powrprof").SetSuspendState
    fn.argtypes = [wintypes.BOOLEAN, wintypes.BOOLEAN, wintypes.BOOLEAN]
    fn(bool(hibernate), True, False)


def monitor_power(on: bool) -> None:
    if not IS_WIN:
        return
    user32.PostMessageW(0xFFFF, WM_SYSCOMMAND, SC_MONITORPOWER, -1 if on else 2)
    if on:
        user32.mouse_event(0x0001, 1, 1, 0, 0)  # tiny mouse move wakes the panel
        user32.mouse_event(0x0001, -1, -1, 0, 0)


def message_box(text: str, title: str = "PC Headquarters") -> None:
    """Blocking, always-on-top message box (run it in a thread)."""
    if IS_WIN:
        user32.MessageBoxW(None, text, title, 0x40 | 0x10000 | 0x40000)


def error_box(text: str) -> None:
    if IS_WIN:
        user32.MessageBoxW(None, text, "PC Headquarters", 0x10 | 0x10000)


def tap_vk(vk: int) -> None:
    if IS_WIN:
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, 2, 0)


# ── USB (cfgmgr32, no extra packages) ───────────────────────────────────────
def usb_devices() -> dict[str, str]:
    """Present USB devices as {device_instance_id: ''} (composite interfaces filtered out)."""
    if not IS_WIN:
        return {}
    try:
        cfg = _dll("cfgmgr32")
        flags = 0x1 | 0x100  # FILTER_ENUMERATOR | FILTER_PRESENT
        n = wintypes.ULONG(0)
        if cfg.CM_Get_Device_ID_List_SizeW(ctypes.byref(n), "USB", flags) != 0 or n.value <= 1:
            return {}
        buf = ctypes.create_unicode_buffer(n.value)
        if cfg.CM_Get_Device_ID_ListW("USB", buf, n.value, flags) != 0:
            return {}
        out = {}
        for did in buf[: n.value].split("\0"):
            up = did.upper()
            if up.startswith("USB\\VID_") and "&MI_" not in up:
                out[did] = ""
        return out
    except Exception:
        return {}


def usb_describe(device_id: str) -> str:
    """Best-effort human name for a USB device id."""
    short = device_id.split("\\")[1] if "\\" in device_id else device_id
    short = short.replace("VID_", "VID:").replace("&PID_", " PID:")
    if not IS_WIN:
        return short
    try:
        cfg = _dll("cfgmgr32")
        inst = wintypes.DWORD(0)
        if cfg.CM_Locate_DevNodeW(ctypes.byref(inst), device_id, 0) != 0:
            return short
        for prop in (0x0D, 0x01):  # FRIENDLYNAME, DEVICEDESC
            size = wintypes.ULONG(512)
            buf = ctypes.create_unicode_buffer(256)
            if cfg.CM_Get_DevNode_Registry_PropertyW(inst, prop, None, buf, ctypes.byref(size), 0) == 0 and buf.value:
                return f"{buf.value} ({short})"
    except Exception:
        pass
    return short


# ── known folders ───────────────────────────────────────────────────────────
_KF = {
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
    "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
}
KNOWN_FOLDERS = tuple(_KF)


def known_folder(name: str) -> Path:
    """Real location of Desktop/Downloads/... (works with OneDrive-redirected folders)."""
    name = name.lower()
    if IS_WIN and name in _KF:
        try:
            ole32 = _dll("ole32")
            guid = ctypes.create_string_buffer(16)
            ole32.CLSIDFromString.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p]
            if ole32.CLSIDFromString(_KF[name], guid) == 0:
                out = ctypes.c_wchar_p()
                shell32.SHGetKnownFolderPath.argtypes = [
                    ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
                if shell32.SHGetKnownFolderPath(guid, 0, None, ctypes.byref(out)) == 0:
                    path = out.value
                    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
                    ole32.CoTaskMemFree(ctypes.cast(out, ctypes.c_void_p))
                    if path:
                        return Path(path)
        except Exception:
            pass
    return Path.home() / name.capitalize()

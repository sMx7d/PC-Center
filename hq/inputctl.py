"""Keyboard input shared by the bot's remote-control features and the desktop agent.

pyautogui is imported lazily (it is heavy) - the bot idles at low memory until you use it.
Typing order: clipboard paste (explicit Ctrl down/up, fixes the 'types v' bug)
              -> SendInput Unicode -> pyautogui.write (ASCII).
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes

from . import winapi
from .i18n import t
from .logs import log


class ScreenLocked(Exception):
    """The PC is locked, so screen/keyboard control is impossible."""


def ensure_unlocked() -> None:
    if winapi.screen_locked():
        raise ScreenLocked(t("inputctl.locked"))


_pag = None


def pag():
    global _pag
    if _pag is None:
        import pyautogui
        pyautogui.FAILSAFE = False   # the agent turns this on while it runs
        pyautogui.PAUSE = 0.01
        _pag = pyautogui
    return _pag


KEY_ALIASES = {
    "control": "ctrl", "ctl": "ctrl", "windows": "win", "super": "win", "meta": "win", "cmd": "win",
    "return": "enter", "escape": "esc", "del": "delete", "ins": "insert", "pgup": "pageup", "pgdn": "pagedown",
    "prtsc": "printscreen", "printscr": "printscreen", "spacebar": "space", "caps": "capslock",
    "option": "alt", "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right",
    "menu": "apps",
}


def norm_key(k: str) -> str:
    k = str(k).strip().lower()
    return KEY_ALIASES.get(k, k)


def parse_keys(spec) -> list[str]:
    """'ctrl+shift+esc' / ['ctrl','c'] -> ['ctrl','shift','esc'] (validated)."""
    if isinstance(spec, str):
        parts = [p for p in spec.replace(",", "+").replace(" ", "+").split("+") if p]
    else:
        parts = list(spec)
    keys = [norm_key(p) for p in parts]
    if not keys:
        raise ValueError(t("inputctl.no_keys"))
    valid = set(pag().KEYBOARD_KEYS)
    for k in keys:
        if k not in valid:
            raise ValueError(t("inputctl.unknown_key", key=k))
    return keys


def press(spec) -> list[str]:
    ensure_unlocked()
    keys = parse_keys(spec)
    if len(keys) == 1:
        pag().press(keys[0])
    else:
        pag().hotkey(*keys)
    return keys


def release_modifiers() -> None:
    for k in ("ctrl", "alt", "shift", "win"):
        try:
            pag().keyUp(k)
        except Exception:
            pass


# ── SendInput (Unicode) ─────────────────────────────────────────────────────
if winapi.IS_WIN:
    _ULONG_PTR = ctypes.c_size_t

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = (("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", _ULONG_PTR))

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = (("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", _ULONG_PTR))

    class _INPUTUNION(ctypes.Union):
        _fields_ = (("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT))

    class _INPUT(ctypes.Structure):
        _fields_ = (("type", wintypes.DWORD), ("u", _INPUTUNION))


def _send_unicode(text: str) -> None:
    if not winapi.IS_WIN:
        raise RuntimeError("SendInput is Windows-only")
    raw = text.encode("utf-16-le")
    units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
    events = []
    for u in units:
        for flags in (0x0004, 0x0004 | 0x0002):   # KEYEVENTF_UNICODE (+ KEYUP)
            events.append(_INPUT(type=1, u=_INPUTUNION(ki=_KEYBDINPUT(0, u, flags, 0, 0))))
    arr = (_INPUT * len(events))(*events)
    sent = ctypes.WinDLL("user32").SendInput(len(events), arr, ctypes.sizeof(_INPUT))
    if sent != len(events):
        raise RuntimeError("SendInput injected fewer events than requested")


def _unicode_type(text: str) -> None:
    lines = text.split("\n")
    for i, line in enumerate(lines):
        line = line.replace("\r", "")
        if line:
            _send_unicode(line)
        if i < len(lines) - 1:
            pag().press("enter")


_paste_lock = threading.Lock()


def _paste(text: str) -> None:
    import pyperclip
    with _paste_lock:
        old = ""
        try:
            old = pyperclip.paste()
        except Exception:
            pass
        try:
            pyperclip.copy(text)
            time.sleep(0.10)
            release_modifiers()
            time.sleep(0.05)
            p = pag()
            p.keyDown("ctrl")
            time.sleep(0.10)
            p.press("v")
            time.sleep(0.10)
            p.keyUp("ctrl")
            time.sleep(0.30)            # let the target app read the clipboard before we restore it
            release_modifiers()
        finally:
            try:
                pyperclip.copy(old)
            except Exception:
                pass


def type_text(text: str, enter: bool = False) -> str:
    """Type text into whatever has focus. Returns the method used."""
    ensure_unlocked()
    if not text:
        return "none"
    method = "paste"
    try:
        _paste(text)
    except Exception as e:
        log.warning("paste failed (%s) - trying SendInput", e)
        release_modifiers()
        try:
            _unicode_type(text)
            method = "sendinput"
        except Exception as e2:
            log.warning("SendInput failed (%s) - ASCII fallback", e2)
            ascii_text = "".join(c for c in text if ord(c) < 128)
            if ascii_text:
                pag().write(ascii_text, interval=0.03)
            method = "ascii"
    finally:
        release_modifiers()
    if enter:
        time.sleep(0.15)
        pag().press("enter")
    return method

"""Remote-control primitives used by both the menus and the AI tools."""
from __future__ import annotations

import io
import os
import subprocess
import threading
import time
import wave

import psutil

from . import config, inputctl, store, winapi
from .logs import log
from .i18n import t

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

NEVER_AUTOKILL = {"explorer.exe"}      # auto-closing the shell in a loop would make the PC unusable

PROTECTED = {
    "system", "system idle process", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe",
    "services.exe", "lsass.exe", "svchost.exe", "dwm.exe", "fontdrvhost.exe", "memory compression",
    "secure system", "lsaiso.exe",
}


# ── screenshots ─────────────────────────────────────────────────────────────
def _mss():
    import mss
    return (getattr(mss, "MSS", None) or mss.mss)()


def monitors() -> list[dict]:
    """[{'idx':0,'w':..,'h':..}, ...]  idx 0 = all screens combined, 1.. = each monitor."""
    with _mss() as sct:
        return [{"idx": i, "w": m["width"], "h": m["height"]} for i, m in enumerate(sct.monitors)]


def screenshot(monitor: int = 0, *, as_file: bool = False, max_side: int = 2560) -> io.BytesIO:
    """Capture a screen. JPEG (small, for photo messages) or PNG (lossless, for files)."""
    inputctl.ensure_unlocked()
    from PIL import Image
    with _mss() as sct:
        mons = sct.monitors
        shot = sct.grab(mons[monitor if 0 <= monitor < len(mons) else 0])
        im = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    buf = io.BytesIO()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    if as_file:
        im.save(buf, "PNG", optimize=False)
        buf.name = f"screenshot_{stamp}.png"
    else:
        if max(im.size) > max_side:
            im.thumbnail((max_side, max_side))
        im.save(buf, "JPEG", quality=85)
        buf.name = f"screenshot_{stamp}.jpg"
    im.close()
    buf.seek(0)
    return buf


def screenshot_for_ai(max_side: int = 1600) -> bytes:
    buf = screenshot(0, max_side=max_side)
    return buf.getvalue()


# ── volume & media ──────────────────────────────────────────────────────────
def _endpoint():
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    from comtypes import CLSCTX_ALL
    import ctypes
    dev = AudioUtilities.GetSpeakers()
    ev = getattr(dev, "EndpointVolume", None)       # newer pycaw
    if ev is not None:
        return ev
    iface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return ctypes.cast(iface, ctypes.POINTER(IAudioEndpointVolume))


def _with_endpoint(fn):
    """Run fn(endpoint) with COM initialised for this thread. Returns None if pycaw isn't available."""
    try:
        import comtypes
    except ImportError:
        return None
    comtypes.CoInitialize()
    try:
        return fn(_endpoint())
    except Exception as e:
        log.warning("pycaw failed: %s", e)
        return None
    finally:
        try:
            comtypes.CoUninitialize()
        except Exception:
            pass


def get_volume() -> tuple[int | None, bool | None]:
    r = _with_endpoint(lambda ev: (round(ev.GetMasterVolumeLevelScalar() * 100), bool(ev.GetMute())))
    return r if r else (None, None)


def _tap(vk: int, n: int) -> None:
    for _ in range(n):
        winapi.tap_vk(vk)
        time.sleep(0.004)


def set_volume(level: int) -> None:
    level = max(0, min(100, int(level)))
    ok = _with_endpoint(lambda ev: (ev.SetMasterVolumeLevelScalar(level / 100.0, None), ev.SetMute(0, None)) and True)
    if ok is None:                                  # fallback: media keys, 2% per press
        _tap(winapi.VK_VOLUME_DOWN, 50)
        _tap(winapi.VK_VOLUME_UP, round(level / 2))


def change_volume(delta: int) -> None:
    def fn(ev):
        cur = round(ev.GetMasterVolumeLevelScalar() * 100)
        ev.SetMasterVolumeLevelScalar(max(0, min(100, cur + delta)) / 100.0, None)
        if delta > 0:
            ev.SetMute(0, None)
        return True
    if _with_endpoint(fn) is None:
        _tap(winapi.VK_VOLUME_UP if delta > 0 else winapi.VK_VOLUME_DOWN, max(1, round(abs(delta) / 2)))


def set_mute(state: bool | None = None) -> None:
    """state None = toggle."""
    def fn(ev):
        new = (not bool(ev.GetMute())) if state is None else bool(state)
        ev.SetMute(1 if new else 0, None)
        return True
    if _with_endpoint(fn) is None:
        winapi.tap_vk(winapi.VK_VOLUME_MUTE)


MEDIA_KEYS = {"play_pause": winapi.VK_MEDIA_PLAY, "next": winapi.VK_MEDIA_NEXT,
              "previous": winapi.VK_MEDIA_PREV, "stop": winapi.VK_MEDIA_STOP}


def media(key: str) -> None:
    if key not in MEDIA_KEYS:
        raise ValueError(f"unknown media key {key}")
    winapi.tap_vk(MEDIA_KEYS[key])


# ── clipboard ───────────────────────────────────────────────────────────────
def clip_get() -> str:
    import pyperclip
    return pyperclip.paste() or ""


def clip_set(text: str) -> None:
    import pyperclip
    pyperclip.copy(text)


# ── popup / speech ──────────────────────────────────────────────────────────
def popup(text: str) -> None:
    threading.Thread(target=winapi.message_box, args=(text[:1500],), daemon=True).start()


def speak(text: str) -> None:
    script = ("Add-Type -AssemblyName System.Speech; "
              "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.Speak($env:HQ_TTS_TEXT)")
    subprocess.Popen(
        ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script],
        env={**os.environ, "HQ_TTS_TEXT": text[:1500]}, creationflags=CREATE_NO_WINDOW,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ── launching ───────────────────────────────────────────────────────────────
def launch(target: str, as_user: bool | None = None) -> None:
    """Start an app / file / shell: target. With 'launch without admin rights' on, Explorer starts it,
    so apps open at normal user level even though the bot itself runs elevated."""
    path = os.path.expandvars(target.strip().strip('"'))
    if not path:
        raise ValueError("nothing to launch")
    if as_user is None:
        as_user = bool(store.settings.get("launch.as_user"))
    if as_user:
        subprocess.Popen(["explorer.exe", path], creationflags=CREATE_NO_WINDOW)
    else:
        os.startfile(path)  # type: ignore[attr-defined]  # Windows: exe, URL, shell:AppsFolder\..., document


def open_url(url: str) -> str:
    url = url.strip()
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    if config.BROWSER_PATH and os.path.isfile(config.BROWSER_PATH):
        subprocess.Popen([config.BROWSER_PATH, url], creationflags=CREATE_NO_WINDOW)
    else:
        os.startfile(url)  # type: ignore[attr-defined]
    return url


# ── processes ───────────────────────────────────────────────────────────────
def _own_pids() -> set[int]:
    pids = {os.getpid()}
    try:
        pids.update(p.pid for p in psutil.Process().parents())
    except Exception:
        pass
    return pids


def _match(target: str) -> list[psutil.Process]:
    target = target.strip().strip('"')
    if target.isdigit():
        try:
            return [psutil.Process(int(target))]
        except psutil.NoSuchProcess:
            return []
    want = target.lower()
    wants = {want} if want.endswith(".exe") else {want, want + ".exe"}
    return [p for p in psutil.process_iter(["name"]) if (p.info.get("name") or "").lower() in wants]


def kill(target: str) -> dict:
    """Terminate a process (and its children) by name or PID."""
    matches = _match(target)
    if not matches:
        return {"ok": False, "killed": 0, "not_running": True, "error": t("control.is_not_running", target=target)}
    own = _own_pids()
    killed = denied = 0
    protected: list[str] = []
    for p in matches:
        try:
            name = (p.name() or "").lower()
            if p.pid in own or name in PROTECTED:
                protected.append(name)
                continue
            group = [p] + p.children(recursive=True)
            term_ok = False
            for c in group:
                try:
                    c.terminate()
                    term_ok = True
                except psutil.NoSuchProcess:
                    pass
                except psutil.AccessDenied:
                    denied += 1
            _, alive = psutil.wait_procs(group, timeout=2)
            for c in alive:
                try:
                    c.kill()
                    term_ok = True
                except psutil.NoSuchProcess:
                    pass
                except psutil.AccessDenied:
                    denied += 1
            if term_ok:
                killed += 1
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            denied += 1
    res = {"ok": killed > 0, "killed": killed, "denied": denied, "protected": protected}
    if denied and not killed:
        res["error"] = t("control.access_denied_run_the_bot")
    elif protected and not killed:
        res["error"] = t("control.that_process_is_protected")
    return res


def close_app(name: str, force: bool = False, wait: float = 4.0) -> dict:
    """Ask an app to close its windows (like clicking X); optionally kill it if it stays."""
    procs = _match(name)
    if not procs:
        return {"ok": False, "not_running": True, "error": t("control.is_not_running_2", name=name)}
    pids = {p.pid for p in procs}
    wins = [w for w in winapi.app_windows(exclude_pids=_own_pids()) if w["pid"] in pids]
    for w in wins:
        winapi.close_window(w["hwnd"])
    deadline = time.time() + wait
    while time.time() < deadline and any(p.is_running() for p in procs):
        time.sleep(0.4)
    still = [p for p in procs if p.is_running()]
    res = {"ok": True, "windows_closed": len(wins), "still_running": bool(still)}
    if still and force:
        res["kill"] = kill(name)
        res["still_running"] = False
    return res


def graceful_close_apps(timeout: float = 10.0) -> tuple[int, list[str]]:
    """WM_CLOSE to every user-facing window. Returns (windows asked, titles still open)."""
    own = _own_pids()
    wins = winapi.app_windows(exclude_pids=own)
    for w in wins:
        winapi.close_window(w["hwnd"])
    deadline = time.time() + timeout
    remaining = wins
    while time.time() < deadline:
        time.sleep(0.5)
        remaining = winapi.app_windows(exclude_pids=own)
        if not remaining:
            break
    return len(wins), [w["title"][:60] for w in remaining]


def minimize_all() -> None:
    inputctl.press("win+m")


def focus_window(query: str) -> dict:
    """Bring the first open window whose title contains query (case-insensitive) to the foreground."""
    q = (query or "").strip().lower()
    wins = winapi.app_windows(exclude_pids=_own_pids())
    if q:
        hit = next((w for w in wins if q in w["title"].lower()), None)
        if hit:
            ok = winapi.focus_window(hit["hwnd"])
            return {"ok": ok, "title": hit["title"]}
    return {"ok": False, "error": "no matching window found", "open_windows": [w["title"] for w in wins[:15]]}


def minimize_window(hwnd: int) -> bool:
    return winapi.minimize_window(hwnd)


# ── microphone ──────────────────────────────────────────────────────────────
def record_mic(seconds: int, cancel: threading.Event | None = None) -> str:
    """Record from the default microphone to a 16 kHz mono WAV. Returns the file path."""
    import sounddevice as sd
    rate = 16000
    seconds = max(1, min(int(seconds), 600))
    path = config.TMP_DIR / f"mic_{time.strftime('%Y%m%d_%H%M%S')}.wav"
    frames: list[bytes] = []
    with sd.RawInputStream(samplerate=rate, channels=1, dtype="int16") as stream:
        end = time.time() + seconds
        while time.time() < end and not (cancel and cancel.is_set()):
            data, _overflow = stream.read(rate // 4)
            frames.append(bytes(data))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(frames))
    return str(path)

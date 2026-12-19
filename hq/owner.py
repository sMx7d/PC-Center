"""Who owns this bot?

* If OWNER_ID is set in .env, that account is the owner (and pairing is skipped).
* Otherwise the FIRST person who sends the one-time pairing code shown on the PC becomes the owner.
  The code is short-lived, 5 wrong tries lock pairing for 10 minutes, and it is never written to the log.
"""
from __future__ import annotations

import json
import secrets
import threading
import time

from . import config

OWNER_FILE = config.DATA_DIR / "owner.json"
CODE_FILE = config.DATA_DIR / "PAIRING_CODE.txt"
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"        # no 0/O/1/I to avoid typos
CODE_TTL = 30 * 60
MAX_TRIES = 5
LOCK_SECONDS = 600

_lock = threading.Lock()
_state = {"code": "", "made": 0.0, "tries": 0, "locked_until": 0.0}


def _read() -> dict:
    try:
        data = json.loads(OWNER_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get() -> int:
    """Telegram user id of the owner (0 = not paired yet)."""
    if config.OWNER_ID:
        return config.OWNER_ID
    try:
        return int(_read().get("id", 0) or 0)
    except (TypeError, ValueError):
        return 0


def is_paired() -> bool:
    return bool(get())


def source() -> str:
    if config.OWNER_ID:
        return "env"
    return "pairing" if get() else "none"


def display_name() -> str:
    d = _read()
    name = d.get("name") or ""
    return f"{name} (@{d['username']})".strip() if d.get("username") else name


def _clear_state_locked() -> None:
    _state.update(code="", tries=0, locked_until=0.0)


def set_owner(user_id: int, name: str = "", username: str = "") -> None:
    with _lock:
        tmp = OWNER_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"id": int(user_id), "name": name, "username": username, "paired": time.time()},
                                  ensure_ascii=False), encoding="utf-8")
        tmp.replace(OWNER_FILE)
        _clear_state_locked()
    try:
        CODE_FILE.unlink()
    except FileNotFoundError:
        pass


def clear() -> bool:
    """Forget the paired owner. Returns False if the owner comes from .env (edit that file instead)."""
    if config.OWNER_ID:
        return False
    try:
        OWNER_FILE.unlink()
    except FileNotFoundError:
        pass
    return True


# ── pairing code ────────────────────────────────────────────────────────────
def _fmt(raw: str) -> str:
    return f"{raw[:3]}-{raw[3:]}"


def _norm(text: str) -> str:
    return "".join(ch for ch in (text or "").upper() if ch.isalnum())


def new_code() -> str:
    with _lock:
        raw = "".join(secrets.choice(ALPHABET) for _ in range(6))
        _state.update(code=raw, made=time.time(), tries=0)
        return _fmt(raw)


def current_code() -> str:
    with _lock:
        code = _state["code"]
        fresh = bool(code and time.time() - _state["made"] < CODE_TTL)
    return _fmt(code) if fresh else new_code()


def check(text: str) -> str:
    """'ok' | 'bad' | 'locked'  (constant-time comparison)."""
    with _lock:
        now = time.time()
        if _state["locked_until"] > now:
            return "locked"
        if not _state["code"] or now - _state["made"] > CODE_TTL:
            raw = ""
        else:
            raw = _state["code"]
        if raw and secrets.compare_digest(_norm(text).encode(), raw.encode()):
            _state["code"] = ""                 # one-time use: consume atomically under lock
            return "ok"
        _state["tries"] += 1
        if _state["tries"] >= MAX_TRIES:
            _state["locked_until"] = now + LOCK_SECONDS
            _state["code"] = ""                 # a fresh code is made after the lock
            return "locked"
        return "bad"


def finish() -> None:
    with _lock:
        _clear_state_locked()
    try:
        CODE_FILE.unlink()
    except FileNotFoundError:
        pass


def announcement(bot_username: str = "") -> str:
    code = current_code()
    lines = ["Welcome! Let's connect this PC to YOUR Telegram account.", "",
             "1) Open your bot in Telegram.", f"2) Send this message:   /pair {code}"]
    if bot_username:
        lines += ["", f"Shortcut: https://t.me/{bot_username}?start={code.replace('-', '')}"]
    lines += ["", f"The code works for {CODE_TTL // 60} minutes and only the first person to use it becomes the owner.",
              "You can close this window."]
    return "\n".join(lines)


def write_code_file(text: str) -> None:
    try:
        CODE_FILE.write_text(text + "\n", encoding="utf-8")
    except OSError:
        pass

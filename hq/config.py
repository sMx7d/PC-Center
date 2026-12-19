"""Paths and environment configuration.

Everything secret or machine-specific lives in the `.env` file next to
shutdownBot.pyw.  The AI model is read from ONE place (OPENAI_MODEL) and used
by every AI feature in the project.
"""
from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "PC Headquarters"
VERSION = "1.0.0"

BASE_DIR = Path(__file__).resolve().parent.parent


def _read_env_file(path: Path) -> None:
    """Tiny .env parser: KEY=VALUE, optional quotes, # comments."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        elif " #" in val:
            val = val.split(" #", 1)[0].strip()
        if key:
            os.environ[key] = val


_read_env_file(BASE_DIR / ".env")

DATA_DIR = Path(os.environ.get("HQ_DATA_DIR") or BASE_DIR / "data")
LOG_DIR = DATA_DIR / "logs"
SESSIONS_DIR = DATA_DIR / "sessions"
TMP_DIR = DATA_DIR / "tmp"
for _d in (DATA_DIR, LOG_DIR, SESSIONS_DIR, TMP_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def _str(name: str, default: str = "") -> str:
    return os.environ.get(name, "").strip() or default


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name, "").strip().lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on", "y")


# ── Telegram ────────────────────────────────────────────────────────────────
TELEGRAM_TOKEN = _str("TELEGRAM_TOKEN")
OWNER_ID = _int("OWNER_ID", 0)          # optional: leave empty and PAIR with the code shown on first start
THREADS = _int("THREADS", 8)

# ── OpenAI (one model for everything) ───────────────────────────────────────
OPENAI_API_KEY = _str("OPENAI_API_KEY")
OPENAI_MODEL = _str("OPENAI_MODEL", "gpt-6-luna")
OPENAI_TRANSCRIBE_MODEL = _str("OPENAI_TRANSCRIBE_MODEL", "gpt-4o-mini-transcribe")
OPENAI_REASONING_EFFORT = _str("OPENAI_REASONING_EFFORT")   # optional: low / medium / high
AI_LANGUAGE = _str("AI_LANGUAGE", "auto")                    # language for AI reports ("auto" = your Telegram language)

# ── Desktop agent (computer use) ────────────────────────────────────────────
AGENT_MAX_STEPS = _int("AGENT_MAX_STEPS", 120)
AGENT_MAX_MINUTES = _int("AGENT_MAX_MINUTES", 20)
AGENT_MAX_SAME_SCREEN = _int("AGENT_MAX_SAME_SCREEN", 4)
AGENT_SAVE_SESSIONS = _bool("AGENT_SAVE_SESSIONS", True)
AGENT_KEEP_SESSIONS = _int("AGENT_KEEP_SESSIONS", 15)
AGENT_AUTO_MAXIMIZE = _bool("AGENT_AUTO_MAXIMIZE", True)
AGENT_FINAL_SUMMARY = _bool("AGENT_FINAL_SUMMARY", True)
AGENT_SUMMARY_LANGUAGE = _str("AGENT_SUMMARY_LANGUAGE", "auto")

# ── Misc ────────────────────────────────────────────────────────────────────
TIMEZONE = _str("TIMEZONE")             # e.g. Asia/Riyadh (empty = Windows local time)
BROWSER_PATH = _str("BROWSER_PATH")     # optional: full path to brave.exe for "open URL"
LOG_LEVEL = _str("LOG_LEVEL", "INFO")
REPO_URL = _str("REPO_URL", "")           # shown in Help -> About (optional)


def problems() -> list[str]:
    out = []
    if not TELEGRAM_TOKEN or TELEGRAM_TOKEN.upper() == "TOKEN" or TELEGRAM_TOKEN.startswith("PUT_YOUR"):
        out.append("TELEGRAM_TOKEN is missing in .env (create a bot with @BotFather and paste its token)")
    return out

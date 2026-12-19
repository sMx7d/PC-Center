"""Rotating application log + JSONL audit log (everything the AI executes)."""
from __future__ import annotations

import json
import logging
import re
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import config

log = logging.getLogger("hq")

# ── secrets never reach a log file, a Telegram message or a debug bundle ─────
_PATTERNS = [
    (re.compile(r"\bbot\d{5,12}:[\w-]{5,}", re.I), "bot<telegram-token>"),
    (re.compile(r"\b\d{8,12}:[A-Za-z0-9_-]{30,}\b"), "<telegram-token>"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), "<openai-key>"),
]


def redact(text: str) -> str:
    """Remove the Telegram token and the OpenAI key (known values + common shapes)."""
    text = str(text)
    for secret in (config.TELEGRAM_TOKEN, config.OPENAI_API_KEY):
        if secret and len(secret) >= 8:
            text = text.replace(secret, "<secret>")
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))
_audit_logger = logging.getLogger("hq.audit")

APP_LOG = config.LOG_DIR / "hq.log"
AUDIT_LOG = config.LOG_DIR / "audit.jsonl"
_configured = False


def setup() -> None:
    global _configured
    if _configured:
        return
    _configured = True
    level = getattr(logging, config.LOG_LEVEL.upper(), logging.INFO)

    fmt = RedactingFormatter("%(asctime)s %(levelname)-7s %(threadName)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    fh = RotatingFileHandler(APP_LOG, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)

    log.setLevel(level)
    log.addHandler(fh)
    log.propagate = False
    try:
        if sys.stderr is not None and sys.stderr.isatty():
            ch = logging.StreamHandler(sys.stderr)
            ch.setFormatter(fmt)
            log.addHandler(ch)
    except Exception:
        pass

    tb = logging.getLogger("TeleBot")
    tb.setLevel(logging.ERROR)
    tb.addHandler(fh)

    ah = RotatingFileHandler(AUDIT_LOG, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    ah.setFormatter(RedactingFormatter("%(message)s"))
    _audit_logger.setLevel(logging.INFO)
    _audit_logger.addHandler(ah)
    _audit_logger.propagate = False


def audit(kind: str, **fields) -> None:
    """Append one JSON line to the audit log."""
    try:
        rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind}
        for k, v in fields.items():
            s = v if isinstance(v, (int, float, bool)) or v is None else str(v)
            if isinstance(s, str) and len(s) > 600:
                s = s[:600] + "…"
            rec[k] = s
        _audit_logger.info(json.dumps(rec, ensure_ascii=False))
    except Exception:
        pass


def tail_lines(path: Path, n: int = 30) -> list[str]:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()[-n:]
    except FileNotFoundError:
        return []


def audit_tail(n: int = 15) -> list[dict]:
    out = []
    for line in tail_lines(AUDIT_LOG, n):
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out

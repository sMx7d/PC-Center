"""OpenAI client wrapper. The model name comes from ONE place: OPENAI_MODEL in .env."""
from __future__ import annotations

import threading
from typing import Any

from . import config
from .logs import log

_client = None
_lock = threading.Lock()
_reasoning_ok = True


def configured() -> bool:
    key = config.OPENAI_API_KEY
    return bool(key) and key.upper() != "TOKEN" and not key.startswith("PUT_YOUR")


def client():
    global _client
    with _lock:
        if _client is None:
            from openai import OpenAI
            _client = OpenAI(api_key=config.OPENAI_API_KEY, timeout=180.0, max_retries=2)
        return _client


def reasoning(summary: bool = False) -> dict | None:
    """Reasoning options for models that support them (dropped automatically if the model rejects them)."""
    r: dict = {}
    if summary:
        r["summary"] = "auto"
    if config.OPENAI_REASONING_EFFORT:
        r["effort"] = config.OPENAI_REASONING_EFFORT
    return r or None


def create(**kw) -> Any:
    """responses.create with the configured model. If you switch to a model that doesn't
    support the `reasoning` option, it is dropped transparently."""
    global _reasoning_ok
    kw.setdefault("model", config.OPENAI_MODEL)
    if kw.get("reasoning") is None or not _reasoning_ok:
        kw.pop("reasoning", None)
    try:
        return client().responses.create(**kw)
    except Exception as e:
        if "reasoning" in kw and "reasoning" in str(e).lower() and getattr(e, "status_code", 0) == 400:
            log.warning("model %s rejected 'reasoning' - disabling it: %s", kw.get("model"), e)
            _reasoning_ok = False
            kw.pop("reasoning")
            return client().responses.create(**kw)
        raise


def transcribe(data: bytes, filename: str = "voice.ogg") -> str:
    r = client().audio.transcriptions.create(model=config.OPENAI_TRANSCRIBE_MODEL, file=(filename, data))
    return (getattr(r, "text", "") or "").strip()

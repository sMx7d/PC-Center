"""Translate the English catalog into another language with OpenAI (one-time, then cached as a file).

Used by Admin -> Language -> "Translate with AI" and by tools/translate_locale.py.  Every string is checked:
placeholders like {name} and HTML tags must survive, otherwise that string is retried and finally left in English.
"""
from __future__ import annotations

import json
import re
import time
from typing import Callable

from . import config, i18n, oai
from .logs import log

BATCH = 40

_RULES = """You are a professional UI translator for a Telegram bot that remotely controls a Windows PC.
Translate the VALUES of the JSON object from English into {language}. Return ONLY a JSON object with exactly the same keys.
Rules:
- Keep placeholders such as {{name}}, {{value:.0f}}, {{count}} EXACTLY as written (do not translate or reorder their names).
- Keep every HTML tag (<b>, <i>, <code>, <pre>, <a href=...>) and its nesting; translate only the text between tags.
- Do not translate text inside <code>...</code> (commands, paths, file names, key names).
- Keep emoji, bullets, line breaks (\\n) and punctuation style.
- Keep product/technical words as they are: Telegram, OpenAI, Windows, CPU, RAM, USB, PC, Wi-Fi, Safe Mode (translate it if your language has a standard term).
- Button labels must stay short. Use a warm, friendly, natural tone; address the user directly.
- Text in a right-to-left language must still keep placeholders and tags in their original left-to-right form."""


def _parse(text: str) -> dict:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    start, end = text.find("{"), text.rfind("}")
    data = json.loads(text[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


def _ask(language: str, batch: dict) -> dict:
    resp = oai.create(instructions=_RULES.format(language=language), input=json.dumps(batch, ensure_ascii=False),
                      reasoning=oai.reasoning(), truncation="auto")
    return _parse(getattr(resp, "output_text", "") or "")


def translate(code: str, progress: Callable[[int, int], None] | None = None) -> dict:
    """Translate everything into ``code``. Returns {'total','ok','left_in_english'} and writes data/locales/<code>.json."""
    code = i18n.normalize(code)
    if not re.fullmatch(r"[a-z]{2,3}(-[a-z0-9]{2,8})*", code):
        raise ValueError(f"invalid language code: {code!r}")
    language = i18n.language_name(code)
    english = {k: v for k, v in i18n.english().items() if not k.startswith("_") and isinstance(v, str)}
    result: dict[str, str] = {}
    keys = list(english)
    for i in range(0, len(keys), BATCH):
        chunk = {k: english[k] for k in keys[i:i + BATCH]}
        for attempt in (1, 2):
            try:
                got = _ask(language, {k: v for k, v in chunk.items() if k not in result})
            except Exception as e:
                log.warning("translation batch failed (attempt %d): %s", attempt, e)
                time.sleep(1.5)
                continue
            for k, v in got.items():
                if k in chunk and k not in result:
                    problem = i18n.validate(chunk[k], v)
                    if problem is None:
                        result[k] = v
                    else:
                        log.info("rejected translation of %s: %s", k, problem)
            if all(k in result for k in chunk):
                break
        if progress:
            progress(min(i + BATCH, len(keys)), len(keys))
    if not result:
        raise RuntimeError("nothing could be translated (check OPENAI_API_KEY / OPENAI_MODEL)")
    meta = {"code": code, "name": language, "native": i18n.native_name(code), "auto": True,
            "model": config.OPENAI_MODEL, "generated": time.strftime("%Y-%m-%d")}
    out = {"_meta": meta, **{k: result[k] for k in keys if k in result}}
    i18n.USER_DIR.mkdir(parents=True, exist_ok=True)
    (i18n.USER_DIR / f"{code}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    i18n.invalidate(code)
    return {"total": len(keys), "ok": len(result), "left_in_english": len(keys) - len(result)}

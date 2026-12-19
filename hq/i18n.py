"""Translations: ``t("key", **values)`` with automatic English fallback.

Catalogs are plain JSON files:
    locales/<code>.json        shipped with the project (en, ar, ...)
    data/locales/<code>.json   generated on this PC by the bot (Admin -> Language -> Translate with AI)
A key that starts with "_" holds metadata.  Placeholders are ``{name}`` (a literal brace is ``{{`` / ``}}``).
Strings WITHOUT values are returned as they are; strings WITH values are passed through str.format().
The bot is single-user, so one active language is enough: it follows the owner's Telegram language.
"""
from __future__ import annotations

import json
import re
import string
import threading
from pathlib import Path

from . import config, store
from .logs import log

DEFAULT_CODE = "en"
SHIPPED_DIR = config.BASE_DIR / "locales"
USER_DIR = config.DATA_DIR / "locales"

# English names (used in AI prompts) and native names (shown in the language picker)
NAMES_EN = {
    "ar": "Arabic", "en": "English", "es": "Spanish", "fr": "French", "de": "German", "pt": "Portuguese",
    "ru": "Russian", "tr": "Turkish", "it": "Italian", "fa": "Persian", "ur": "Urdu", "hi": "Hindi",
    "id": "Indonesian", "zh": "Chinese", "ja": "Japanese", "ko": "Korean", "nl": "Dutch", "pl": "Polish",
    "uk": "Ukrainian", "vi": "Vietnamese", "th": "Thai", "he": "Hebrew", "bn": "Bengali", "sv": "Swedish",
    "cs": "Czech", "el": "Greek", "ro": "Romanian", "hu": "Hungarian", "ms": "Malay", "fil": "Filipino",
    "sw": "Swahili", "ku": "Kurdish", "da": "Danish", "fi": "Finnish", "no": "Norwegian", "bg": "Bulgarian",
}
NAMES_NATIVE = {
    "ar": "العربية", "en": "English", "es": "Español", "fr": "Français", "de": "Deutsch", "pt": "Português",
    "ru": "Русский", "tr": "Türkçe", "it": "Italiano", "fa": "فارسی", "ur": "اردو", "hi": "हिन्दी",
    "id": "Bahasa Indonesia", "zh": "中文", "ja": "日本語", "ko": "한국어", "nl": "Nederlands", "pl": "Polski",
    "uk": "Українська", "vi": "Tiếng Việt", "th": "ไทย", "he": "עברית", "bn": "বাংলা", "sv": "Svenska",
    "cs": "Čeština", "el": "Ελληνικά", "ro": "Română", "hu": "Magyar", "ms": "Bahasa Melayu", "fil": "Filipino",
    "sw": "Kiswahili", "ku": "Kurdî", "da": "Dansk", "fi": "Suomi", "no": "Norsk", "bg": "Български",
}

_lock = threading.RLock()
_cache: dict[str, dict | None] = {}
_state: dict = {"code": DEFAULT_CODE, "cat": {}}
_missing_logged: set[str] = set()


# ── catalog files ───────────────────────────────────────────────────────────
def normalize(code: str | None) -> str:
    """'pt_BR' -> 'pt-br', None -> ''."""
    return (code or "").strip().lower().replace("_", "-")


def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except FileNotFoundError:
        return None
    except Exception:
        log.exception("could not read translation file %s", path)
        return None


def load(code: str) -> dict | None:
    """Catalog for exactly this code (your edits in data/locales win over the shipped file)."""
    code = normalize(code)
    if not code or not re.fullmatch(r"[a-z]{2,3}(-[a-z0-9]{2,8})*", code):
        return None
    with _lock:
        if code not in _cache:
            _cache[code] = _read(USER_DIR / f"{code}.json") or _read(SHIPPED_DIR / f"{code}.json")
        return _cache[code]


def invalidate(code: str | None = None) -> None:
    with _lock:
        if code:
            _cache.pop(normalize(code), None)
        else:
            _cache.clear()
    if code is None or normalize(code) == _state["code"]:
        set_active(_state["code"])


def english() -> dict:
    return load(DEFAULT_CODE) or {}


def resolve(code: str | None) -> str:
    """Best available catalog for a Telegram language code ('pt-br' -> 'pt-br' | 'pt' | 'en')."""
    code = normalize(code)
    if not code:
        return DEFAULT_CODE
    for candidate in (code, code.split("-")[0]):
        if load(candidate) is not None:
            return candidate
    return DEFAULT_CODE


def has_catalog(code: str | None) -> bool:
    code = normalize(code)
    return bool(code) and (load(code) is not None or load(code.split("-")[0]) is not None)


def available() -> list[dict]:
    """Every installed catalog: [{'code','native','auto'}], English first."""
    codes = set()
    for d in (SHIPPED_DIR, USER_DIR):
        if d.is_dir():
            codes.update(p.stem for p in d.glob("*.json"))
    out = []
    for code in sorted(codes, key=lambda c: (c != DEFAULT_CODE, c)):
        cat = load(code)
        if cat is None:
            continue
        meta = cat.get("_meta", {}) if isinstance(cat.get("_meta"), dict) else {}
        out.append({"code": code, "native": meta.get("native") or NAMES_NATIVE.get(code, code),
                    "auto": bool(meta.get("auto"))})
    return out


# ── active language ─────────────────────────────────────────────────────────
def set_active(code: str) -> None:
    code = normalize(code) or DEFAULT_CODE
    with _lock:
        _state["code"] = code
        _state["cat"] = load(code) or {}


def current() -> str:
    return _state["code"]


def is_rtl(code: str | None = None) -> bool:
    return (normalize(code) or _state["code"]).split("-")[0] in ("ar", "fa", "he", "ur", "ku")


def init() -> None:
    """Pick the language at startup: your manual choice, else the last Telegram language seen, else English."""
    choice = store.settings.get("language") or "auto"
    if choice == "auto":
        choice = store.settings.get("language_last") or DEFAULT_CODE
    set_active(resolve(choice))


def observe(code: str | None) -> None:
    """Call with message.from_user.language_code of the owner; follows it while language == 'auto'."""
    code = normalize(code)
    if not code:
        return
    if store.settings.get("language_last") != code:
        store.settings.set("language_last", code)
    if (store.settings.get("language") or "auto") == "auto":
        target = resolve(code)
        if target != _state["code"]:
            set_active(target)


def wants_offer(code: str | None) -> bool:
    """True once per language: the owner uses a language we have no catalog for."""
    code = normalize(code)
    if not code or code.split("-")[0] == DEFAULT_CODE or has_catalog(code):
        return False
    offered = store.settings.get("language_offered") or []
    base = code.split("-")[0]
    if base in offered:
        return False
    store.settings.set("language_offered", offered + [base])
    return True


def language_name(code: str | None = None) -> str:
    """English name of a language, for AI prompts and messages."""
    code = normalize(code) or _state["code"]
    return NAMES_EN.get(code) or NAMES_EN.get(code.split("-")[0]) or code


def native_name(code: str | None = None) -> str:
    code = normalize(code) or _state["code"]
    return NAMES_NATIVE.get(code) or NAMES_NATIVE.get(code.split("-")[0]) or code


def _pick(override: str) -> str:
    return language_name() if override.strip().lower() in ("", "auto") else override.strip()


def ai_language() -> str:
    """Language for AI-written reports/explanations: AI_LANGUAGE from .env, or the owner's language."""
    return _pick(config.AI_LANGUAGE)


def agent_language() -> str:
    return _pick(config.AGENT_SUMMARY_LANGUAGE)


# ── translating ─────────────────────────────────────────────────────────────
def t(key: str, /, **values) -> str:
    """Translate ``key``. Falls back to English, then to the key itself; never raises."""
    text = _state["cat"].get(key)
    if not isinstance(text, str):
        text = english().get(key)
        if not isinstance(text, str):
            if key not in _missing_logged:
                _missing_logged.add(key)
                log.warning("missing translation key: %s", key)
            return key
    if not values:
        return text
    try:
        return text.format(**values)
    except (KeyError, IndexError, ValueError):
        en = english().get(key)
        if isinstance(en, str) and en is not text:
            try:
                return en.format(**values)
            except Exception:
                pass
        return text


# ── validation (used by the translator, the checker tool and the tests) ─────
_TAG = re.compile(r"</?(?:b|i|u|s|code|pre|a|tg-spoiler)\b[^>]*>", re.I)


def placeholders(text: str) -> list[str] | None:
    """Sorted placeholder fields of a template, e.g. ['cpu:.0f', 'name:']; None if it is malformed."""
    out = []
    try:
        for _lit, field, spec, _conv in string.Formatter().parse(text):
            if field is not None:
                out.append(f"{field}:{spec or ''}")
    except ValueError:
        return None
    return sorted(out)


def tags(text: str) -> list[str]:
    return sorted(re.sub(r"\s.*?>", ">", m.group(0).lower()) for m in _TAG.finditer(text))


def validate(english_text: str, translated: str) -> str | None:
    """None if the translation is safe, else a short reason."""
    if not isinstance(translated, str) or not translated.strip():
        return "empty"
    pe, pt = placeholders(english_text), placeholders(translated)
    if pt is None:
        return "broken braces"
    if pe != pt:
        return f"placeholders differ: {pe} vs {pt}"
    if tags(english_text) != tags(translated):
        return "HTML tags differ"
    return None

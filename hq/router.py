"""Callback routing, inline-keyboard helpers, "ask the user for text" flow, short tokens."""
from __future__ import annotations

import collections
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Optional

from telebot import types

from . import features, i18n, owner, tg
from .logs import log
from .i18n import t

SUBS: dict[str, dict[str, Callable]] = {}


def action(prefix: str, name: str):
    """Register fn(ctx) for callback data 'prefix:name[:arg...]'."""
    def deco(fn):
        SUBS.setdefault(prefix, {})[name] = fn
        return fn
    return deco


# ── keyboards ───────────────────────────────────────────────────────────────
def B(text: str, data: str | None = None, url: str | None = None):
    if url:
        return types.InlineKeyboardButton(text, url=url)
    d = data or "x:noop"
    if len(d.encode("utf-8")) > 64:
        raise ValueError(f"callback data too long: {d}")
    return types.InlineKeyboardButton(text, callback_data=d)


def B_if(fid: str, text: str, data: str):
    """Button that disappears when the feature is disabled in the admin panel."""
    return B(text, data) if features.enabled(fid) else None


def kb(*rows):
    m = types.InlineKeyboardMarkup()
    for r in rows:
        r = [b for b in (r or []) if b is not None]
        if r:
            m.row(*r)
    return m


def back(to: str = "m:main", text: str | None = None):
    return [B(text or t("common.back"), to)]


def is_owner(obj) -> bool:
    u = getattr(obj, "from_user", None)
    oid = owner.get()
    return bool(u and oid and u.id == oid)


# ── context ─────────────────────────────────────────────────────────────────
class Ctx:
    def __init__(self, call):
        self.call = call
        self.parts = (call.data or "").split(":")
        self.args = self.parts[2:]
        self.chat_id = call.message.chat.id
        self.msg_id = call.message.message_id
        self._answered = False

    def arg(self, i: int, default: str = "") -> str:
        return self.args[i] if len(self.args) > i else default

    def answer(self, text: str | None = None, alert: bool = False) -> None:
        if self._answered and not text:
            return
        try:
            tg.bot.answer_callback_query(self.call.id, text=text, show_alert=alert)
        except Exception:
            pass
        self._answered = True

    def show(self, text: str, markup=None) -> None:
        if not tg.edit(self.chat_id, self.msg_id, text, markup):
            tg.send(text, markup, chat_id=self.chat_id)

    def send(self, text: str, markup=None, **kw):
        return tg.send(text, markup, chat_id=self.chat_id, **kw)


def dispatch(call) -> None:
    if not getattr(call, "message", None):
        try:
            tg.bot.answer_callback_query(call.id)
        except Exception:
            pass
        return
    ctx = Ctx(call)
    i18n.observe(getattr(call.from_user, "language_code", None))     # follow the owner's Telegram language
    prefix = ctx.parts[0]
    sub = ctx.parts[1] if len(ctx.parts) > 1 else "menu"
    # pressing any menu button disarms a pending "send me your reply" prompt, so a later
    # chat message can never be typed/executed by an old, forgotten question
    if prefix != "x" and not (prefix == "ai" and sub in ("yes", "no", "stop")):
        clear_pending(ctx.chat_id)
    try:
        fn = SUBS.get(prefix, {}).get(sub)
        if fn is None:
            ctx.answer()
            return
        fn(ctx)
    except features.FeatureOff:
        ctx.answer(t("router.disabled_in_admin_features"), alert=True)
    except Exception as e:  # never let a handler kill the polling thread
        log.exception("callback %s failed", call.data)
        try:
            tg.send(t("common.error", e=tg.esc(str(e))[:500]), kb(back()), chat_id=ctx.chat_id)
        except Exception:
            pass
    finally:
        ctx.answer()


@action("x", "noop")
def _noop(ctx: Ctx) -> None:
    ctx.answer()


# ── background work ─────────────────────────────────────────────────────────
_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="hq-bg")


def bg(fn: Callable, *args, **kw) -> None:
    def run():
        try:
            fn(*args, **kw)
        except features.FeatureOff:
            tg.send(t("common.that_feature_is_disabled_in"))
        except Exception as e:
            log.exception("background task %s failed", getattr(fn, "__name__", fn))
            try:
                tg.send(t("common.error", e=tg.esc(str(e))[:500]))
            except Exception:
                pass
    _pool.submit(run)


# ── "send me your answer" flow ──────────────────────────────────────────────
@dataclass
class Pending:
    handler: Callable
    accept: tuple
    expires: float


_pending: dict[int, Pending] = {}
_pending_lock = threading.Lock()


def ask(prompt: str, handler: Callable, *, accept=("text",), ttl: int = 300, extra_rows=None,
        chat_id: int | None = None) -> None:
    chat = chat_id or owner.get()
    rows = list(extra_rows or []) + [[B(t("common.cancel"), "x:cancel")]]
    entry = Pending(handler, tuple(accept), time.time() + ttl)
    with _pending_lock:
        _pending[chat] = entry
    try:
        tg.send(t("router.send_your_reply_as_a", prompt=prompt), kb(*rows), chat_id=chat)
    except Exception:
        with _pending_lock:
            if _pending.get(chat) is entry:
                _pending.pop(chat, None)
        raise


def has_pending(chat_id: int, content_type: str) -> bool:
    with _pending_lock:
        p = _pending.get(chat_id)
        if not p:
            return False
        if p.expires < time.time():
            _pending.pop(chat_id, None)
            return False
        return content_type in p.accept


def take_pending(chat_id: int, content_type: str) -> Optional[Pending]:
    with _pending_lock:
        p = _pending.get(chat_id)
        if not p:
            return None
        if p.expires < time.time():
            _pending.pop(chat_id, None)
            return None
        if content_type not in p.accept:
            return None
        _pending.pop(chat_id, None)
        return p


def clear_pending(chat_id: int) -> bool:
    with _pending_lock:
        return _pending.pop(chat_id, None) is not None


@action("x", "cancel")
def _cancel(ctx: Ctx) -> None:
    clear_pending(ctx.chat_id)
    ctx.answer(t("common.cancelled"))
    from .ui import main
    ctx.show(main.main_text(), main.main_markup())


# ── short tokens for long callback payloads (paths, process names) ──────────
_tokens: "collections.OrderedDict[str, str]" = collections.OrderedDict()
_tok_lock = threading.Lock()


def put_token(value: str) -> str:
    tok = uuid.uuid4().hex[:8]
    with _tok_lock:
        _tokens[tok] = value
        while len(_tokens) > 200:
            _tokens.popitem(last=False)
    return tok


def get_token(tok: str) -> Optional[str]:
    with _tok_lock:
        return _tokens.get(tok)

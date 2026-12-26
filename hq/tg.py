"""Telegram plumbing: the bot object, resilient send/edit helpers, and an outbound
notification queue that retries (e.g. right after wake-from-sleep, before Wi-Fi is back)."""
from __future__ import annotations

import html
import queue
import re
import threading
import time

import telebot
from telebot import apihelper

from . import config, owner, store, timeutil
from .logs import log, redact
from .i18n import t

esc = html.escape
apihelper.CONNECT_TIMEOUT = 15
apihelper.READ_TIMEOUT = 40

bot = telebot.TeleBot(config.TELEGRAM_TOKEN or "0:missing", parse_mode="HTML", threaded=True,
                      num_threads=max(2, config.THREADS))


# ── mute / quiet hours ──────────────────────────────────────────────────────
def mute_active() -> bool:
    a = store.settings.get("alerts") or {}
    now = time.time()
    if a.get("mute") or float(a.get("mute_until", 0) or 0) > now:
        return True
    if a.get("quiet_enabled"):
        try:
            cur = timeutil.now()
            mins = cur.hour * 60 + cur.minute
            s = timeutil.hm_to_minutes(a.get("quiet_start", "23:00"))
            e = timeutil.hm_to_minutes(a.get("quiet_end", "08:00"))
            return (s <= mins < e) if s <= e else (mins >= s or mins < e)
        except Exception:
            return False
    return False


def mute_status() -> str:
    a = store.settings.get("alerts") or {}
    until = float(a.get("mute_until", 0) or 0)
    if a.get("mute"):
        return t("tg.muted")
    if until > time.time():
        return t("tg.muted_until", clock=timeutil.fmt_clock(until)[:5])
    if mute_active():
        return t("tg.quiet_hours")
    return t("tg.sound_on")


def _silent(kind: str) -> bool:
    return kind in ("alert", "info") and mute_active()


# ── retry wrapper ───────────────────────────────────────────────────────────
def _retry(fn, *args, tries: int = 3, **kw):
    delay = 1.0
    for attempt in range(tries):
        try:
            return fn(*args, **kw)
        except apihelper.ApiTelegramException as e:
            code = getattr(e, "error_code", 0) or 0
            if code == 429:
                try:
                    wait = int((e.result_json or {}).get("parameters", {}).get("retry_after", 2))
                except Exception:
                    wait = 2
                time.sleep(min(wait + 1, 30))
                continue
            if 400 <= code < 500 or attempt == tries - 1:
                raise
            time.sleep(delay)
            delay *= 2
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(delay)
            delay *= 2


def _is_parse_error(e: Exception) -> bool:
    return isinstance(e, apihelper.ApiTelegramException) and "parse" in str(e).lower()


def _strip_tags(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text))


_TAG_RE = re.compile(r"<(/?)([a-zA-Z0-9-]+)(?:\s[^>]*)?>")


def _update_tag_stack(chunk: str, stack: list[tuple[str, str]]) -> None:
    for m in _TAG_RE.finditer(chunk):
        closing, name = m.group(1) == "/", m.group(2).lower()
        if closing:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][0] == name:
                    stack.pop(i)
                    break
        else:
            stack.append((name, m.group(0)))


def _safe_cut(line: str, limit: int) -> int:
    cut = min(len(line), limit)
    lt = line.rfind("<", 0, cut)
    if lt != -1 and ">" not in line[lt:cut]:
        cut = lt
    amp = line.rfind("&", 0, cut)
    if amp != -1 and ";" not in line[amp:cut] and cut - amp < 12:
        cut = amp
    return cut if cut > 0 else min(len(line), limit)


def _split(text: str, limit: int = 3900) -> list[str]:
    if len(text) <= limit:
        return [text]
    raw_parts, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            if cur:
                raw_parts.append(cur)
                cur = ""
            cut = _safe_cut(line, limit)
            raw_parts.append(line[:cut])
            line = line[cut:]
        if len(cur) + len(line) + 1 > limit:
            raw_parts.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        raw_parts.append(cur)
    # Balance any HTML tags split across chunks so Telegram doesn't reject them
    out: list[str] = []
    stack: list[tuple[str, str]] = []
    for chunk in raw_parts:
        prefix = "".join(open_tag for _, open_tag in stack)
        _update_tag_stack(chunk, stack)
        suffix = "".join(f"</{name}>" for name, _ in reversed(stack))
        out.append(prefix + chunk + suffix)
    return out


# ── send / edit ─────────────────────────────────────────────────────────────
def send(text: str, markup=None, *, kind: str = "reply", chat_id: int | None = None, tries: int = 3):
    chat = chat_id or owner.get()
    silent = _silent(kind)
    parts = _split(redact(text))
    last = None
    for i, part in enumerate(parts):
        mk = markup if i == len(parts) - 1 else None
        try:
            last = _retry(bot.send_message, chat, part, reply_markup=mk, disable_notification=silent, tries=tries)
        except Exception as e:
            if _is_parse_error(e):
                last = _retry(bot.send_message, chat, _strip_tags(part), reply_markup=mk, parse_mode="",
                              disable_notification=silent, tries=tries)
            else:
                raise
    return last


def edit(chat_id: int, message_id: int, text: str, markup=None) -> bool:
    text = redact(text)[:4000]
    try:
        _retry(bot.edit_message_text, text, chat_id, message_id, reply_markup=markup, tries=2)
        return True
    except Exception as e:
        if "not modified" in str(e).lower():     # Telegram's own (English) error text
            return True
        if _is_parse_error(e):
            try:
                _retry(bot.edit_message_text, _strip_tags(text), chat_id, message_id, reply_markup=markup,
                       parse_mode="", tries=2)
                return True
            except Exception:
                return False
        return False


def delete(chat_id: int, message_id: int) -> None:
    try:
        bot.delete_message(chat_id, message_id)
    except Exception:
        pass


def _send_file(method, file_obj, *, caption=None, markup=None, name=None, kind="reply", chat_id=None, tries=3, **kw):
    chat = chat_id or owner.get()
    last: Exception | None = None
    for attempt in range(tries):
        try:
            if hasattr(file_obj, "seek"):
                file_obj.seek(0)
            return method(chat, file_obj, caption=redact(caption)[:1000] if caption else None, reply_markup=markup,
                          disable_notification=_silent(kind), **({"visible_file_name": name} if name else {}), **kw)
        except Exception as e:
            last = e
            if _is_parse_error(e):
                caption = _strip_tags(caption or "")
                kw["parse_mode"] = ""
            elif isinstance(e, apihelper.ApiTelegramException) and e.error_code == 429:
                wait = (e.result_json or {}).get("parameters", {}).get("retry_after", 2)
                time.sleep(min(int(wait) + 1, 30))
                continue
            elif isinstance(e, apihelper.ApiTelegramException) and 400 <= (e.error_code or 0) < 500:
                raise
            time.sleep(1.5 * (attempt + 1))
    assert last is not None
    raise last


def send_photo(photo, caption=None, markup=None, **kw):
    return _send_file(bot.send_photo, photo, caption=caption, markup=markup, **kw)


def send_document(doc, caption=None, markup=None, name=None, **kw):
    return _send_file(bot.send_document, doc, caption=caption, markup=markup, name=name, **kw)


# ── notification queue ──────────────────────────────────────────────────────
_q: queue.Queue = queue.Queue(maxsize=300)
_sender_started = False


def notify(text: str, kind: str = "alert", markup=None) -> None:
    """Queue a message from a background thread. Retries until Telegram is reachable."""
    try:
        _q.put_nowait((time.time(), text, kind, markup))
    except queue.Full:
        log.warning("notification queue full - dropped: %s", text[:60])


def _sender_loop() -> None:
    deferred: list[tuple[float, float, str, str, object, float]] = []
    while True:
        now = time.time()
        item = None
        if deferred:
            deferred.sort(key=lambda x: x[0])
            if deferred[0][0] <= now:
                _, ts, text, kind, markup, delay = deferred.pop(0)
                item = (ts, text, kind, markup, delay)
        if item is None:
            timeout = max(0.2, min(2.0, deferred[0][0] - now)) if deferred else None
            try:
                ts, text, kind, markup = _q.get(timeout=timeout)
                item = (ts, text, kind, markup, 2.0)
            except queue.Empty:
                continue
        ts, text, kind, markup, delay = item
        if not owner.get():              # not paired yet: re-queue briefly without blocking new items forever
            deferred.append((time.time() + 2.0, ts, text, kind, markup, delay))
            continue
        try:
            body = text if time.time() - ts < 60 else t("tg.delayed", clock=timeutil.fmt_clock(ts), text=text)
            send(body, markup, kind=kind, tries=1)
        except apihelper.ApiTelegramException as e:
            if (e.error_code or 0) in (400, 403):
                log.warning("notification dropped (%s): %s", e, text[:60])
            elif time.time() - ts <= 6 * 3600:
                deferred.append((time.time() + delay, ts, text, kind, markup, min(delay * 2, 60.0)))
        except Exception:
            if time.time() - ts <= 6 * 3600:
                deferred.append((time.time() + delay, ts, text, kind, markup, min(delay * 2, 60.0)))


def start_sender() -> None:
    global _sender_started
    if not _sender_started:
        _sender_started = True
        threading.Thread(target=_sender_loop, name="hq-notify", daemon=True).start()


# ── AI markdown → Telegram HTML ─────────────────────────────────────────────
def md_to_html(text: str) -> str:
    text = html.escape(text or "")
    blocks: list[str] = []

    def _stash(html_snip: str) -> str:
        idx = len(blocks)
        blocks.append(html_snip)
        return f"\x00CODE{idx}\x00"

    text = re.sub(r"```(?:\w+)?\n?(.*?)```", lambda m: _stash(f"<pre>{m.group(1).strip()}</pre>"), text, flags=re.S)
    text = re.sub(r"`([^`\n]+)`", lambda m: _stash(f"<code>{m.group(1)}</code>"), text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?m)^#{1,6}\s*(.+)$", r"<b>\1</b>", text)
    text = re.sub(r"(?m)^(\s*)[-*]\s+", r"\1• ", text)
    for idx, snip in enumerate(blocks):
        text = text.replace(f"\x00CODE{idx}\x00", snip)
    return text.strip()

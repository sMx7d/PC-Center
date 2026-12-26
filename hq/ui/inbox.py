"""Incoming messages: owner-only guard, commands, text/voice → AI, files → upload, pending replies."""
from __future__ import annotations

import time
import types

from .. import ai_core, features, filesvc, i18n, monitors, owner, router, store, tg
from ..logs import log
from ..router import B, kb
from . import help as help_ui
from . import language, main
from ..i18n import t

ALL_TYPES = ["text", "photo", "audio", "document", "video", "voice", "video_note", "sticker", "animation",
             "location", "contact"]
_intruders: dict[int, float] = {}
_stale_notice = {"t": 0.0}
STALE_SECONDS = 300


def _stale(m) -> bool:
    """Ignore messages that were sent while the PC/bot was offline (never run old commands late)."""
    if time.time() - getattr(m, "date", time.time()) > STALE_SECONDS:
        if time.time() - _stale_notice["t"] > 60:
            _stale_notice["t"] = time.time()
            tg.send(t("inbox.ignored_an_old_message_that"))
        return True
    return False


def _seen(m) -> None:
    """Follow the owner's Telegram language and (once) offer an AI translation if we don't have it."""
    code = getattr(m.from_user, "language_code", None)
    i18n.observe(code)
    language.maybe_offer(code)


def _pair_attempt(m) -> None:
    """Before an owner exists only a valid pairing code does anything (everything else gets a polite hint)."""
    code = getattr(m.from_user, "language_code", None)
    i18n.set_active(i18n.resolve(code))                  # answer in the visitor's language (not saved)
    parts = (m.text or "").strip().split(maxsplit=1)
    cmd = parts[0].split("@")[0].lower() if parts else ""
    arg = parts[1] if len(parts) > 1 else ""
    if cmd not in ("/pair", "/start") or not arg:
        tg.send(t("inbox.this_bot_isn_t_paired"),
                chat_id=m.chat.id)
        return
    result = owner.check(arg)
    if result == "ok":
        name = " ".join(filter(None, [getattr(m.from_user, "first_name", ""), getattr(m.from_user, "last_name", "")]))
        owner.set_owner(m.from_user.id, name, getattr(m.from_user, "username", "") or "")
        i18n.observe(code)
        tg.delete(m.chat.id, m.message_id)               # tidy: remove the message that contains the code
        tg.send(t("inbox.paired_hi_from_now_on", name=tg.esc(name)), chat_id=m.chat.id)
        help_ui.send_welcome()
        monitors.notify_startup()
    elif result == "locked":
        tg.send(t("inbox.too_many_wrong_codes_pairing"), chat_id=m.chat.id)
    else:
        tg.send(t("inbox.that_code_isn_t_right"), chat_id=m.chat.id)


def _run_pending(p, m) -> None:
    try:
        p.handler(m)
    except features.FeatureOff:
        tg.send(t("common.that_feature_is_disabled_in"))
    except Exception as e:
        log.exception("pending handler failed")
        tg.send(t("common.error", e=tg.esc(str(e))[:400]))


def register() -> None:
    bot = tg.bot

    # ── 0. nobody is paired yet: only the one-time code counts ──────────────
    @bot.message_handler(func=lambda m: not owner.is_paired(), content_types=ALL_TYPES)
    def _unpaired(m):
        _pair_attempt(m)

    # ── 1. everyone who is not the owner is blocked FIRST ───────────────────
    @bot.message_handler(func=lambda m: not router.is_owner(m), content_types=ALL_TYPES)
    def _intruder(m):
        uid = m.from_user.id if m.from_user else 0
        log.warning("blocked message from user %s", uid)
        if time.time() - _intruders.get(uid, 0) > 600:
            _intruders[uid] = time.time()
            name = tg.esc(" ".join(filter(None, [getattr(m.from_user, "first_name", ""), getattr(m.from_user, "last_name", "")])))
            tg.notify(t("inbox.unauthorized_access_attempt_user_i", name=name, value=getattr(m.from_user, 'username', None) or '-', uid=uid), kind="alert")

    @bot.callback_query_handler(func=lambda c: not router.is_owner(c))
    def _intruder_cb(c):
        log.warning("blocked callback from user %s", c.from_user.id if c.from_user else 0)

    # ── 2. buttons ──────────────────────────────────────────────────────────
    @bot.callback_query_handler(func=lambda c: True)
    def _callback(c):
        router.dispatch(c)

    # ── 3. commands ─────────────────────────────────────────────────────────
    @bot.message_handler(commands=["start", "menu", "help"], func=router.is_owner)
    def _start(m):
        _seen(m)
        router.clear_pending(m.chat.id)
        if (m.text or "").startswith("/help"):
            tg.send(*help_ui._menu_view())
        elif not store.settings.get("onboarded"):
            help_ui.send_welcome()
        else:
            main.send_main()

    @bot.message_handler(commands=["stop"], func=router.is_owner)
    def _stop(m):
        tg.send(t("inbox.stopping_the_ai") if ai_core.stop_active() else t("inbox.nothing_is_running"))

    @bot.message_handler(commands=["cancel"], func=router.is_owner)
    def _cancel(m):
        router.clear_pending(m.chat.id)
        tg.send(t("common.cancelled"), kb([B(t("common.menu"), "m:main")]))

    # ── 4. text → pending question, otherwise AI ────────────────────────────
    @bot.message_handler(content_types=["text"], func=router.is_owner)
    def _text(m):
        _seen(m)
        if _stale(m):
            return
        if (m.text or "").startswith("/"):
            main.send_main()
            return
        p = router.take_pending(m.chat.id, "text")
        if p:
            _run_pending(p, m)
            return
        if not features.enabled("ai.chat"):
            tg.send(t("inbox.ai_chat_is_switched_off"), main.main_markup())
            return
        ai_core.start_run(m.text)

    # ── 5. voice → transcribe → AI ──────────────────────────────────────────
    @bot.message_handler(content_types=["voice"], func=router.is_owner)
    def _voice(m):
        _seen(m)
        if _stale(m):
            return
        router.bg(_handle_voice, m)

    # ── 6. files / photos → pending flow, otherwise saved to the PC ─────────
    @bot.message_handler(content_types=["document", "photo", "video", "audio", "video_note", "animation"],
                         func=router.is_owner)
    def _files(m):
        _seen(m)
        if _stale(m):
            return
        p = router.take_pending(m.chat.id, m.content_type)
        if p:
            _run_pending(p, m)
            return
        router.bg(_save_upload, m)


def _handle_voice(m) -> None:
    features.need("ai.voice")
    if not ai_core._guard_ready():
        return
    pending_text = router.has_pending(m.chat.id, "text")
    if not pending_text and ai_core.is_busy():
        tg.send(t("ai_core.still_working_on_the_previous"), kb([B(t("ai_core.stop"), "ai:stop")]))
        return
    if (m.voice.file_size or 0) > filesvc.MAX_RECEIVE:
        tg.send(t("inbox.that_voice_message_is_too"))
        return
    info = tg.bot.get_file(m.voice.file_id)
    text = ai_core.transcribe_voice(tg.bot.download_file(info.file_path))
    if not text:
        tg.send(t("inbox.i_couldn_t_make_out"))
        return
    tg.send(f"🎙 <i>{tg.esc(text)}</i>")
    p = router.take_pending(m.chat.id, "text")
    if p:
        proxy = types.SimpleNamespace(chat=m.chat, from_user=m.from_user, message_id=m.message_id,
                                      text=text, content_type="text")
        _run_pending(p, proxy)
        return
    ai_core.start_run(text)


def _save_upload(m) -> None:
    features.need("files.upload")
    try:
        path = filesvc.save_upload(m)
    except ValueError as e:
        tg.send(f"❌ {tg.esc(str(e))}")
        return
    tok = router.put_token(str(path))
    tg.send(t("inbox.saved_to_the_pc", path=tg.esc(str(path)), size=filesvc.human_size(path.stat().st_size)),
            kb([B(t("inbox.open_it_on_the_pc"), f"fl:openf:{tok}")], [B(t("common.files"), "fl:menu"), B(t("common.menu"), "m:main")]))

"""🌍 Language picker and the one-time "translate with AI" offer."""
from __future__ import annotations

import threading

from .. import i18n, oai, router, store, tg, translate
from ..router import B, action, back, kb
from ..i18n import t

_busy = threading.Lock()


def _view():
    mode = store.settings.get("language") or "auto"
    last = store.settings.get("language_last") or ""
    active = i18n.current()
    follow = t("language.auto_follows_your_telegram_app", value=last or '?') if mode == "auto" else t("language.chosen_by_you")
    text = (t("language.language_i_m_speaking_mode", native_name=tg.esc(i18n.native_name(active)), follow=follow))
    rows = [[B(("✅ " if mode == "auto" else "") + t("language.auto_follow_telegram"), "lg:auto")]]
    langs = i18n.available()
    btns = [B(f"{'✅ ' if mode != 'auto' and l['code'] == active else ''}{l['native']}{' 🤖' if l['auto'] else ''}",
              f"lg:set:{l['code']}") for l in langs]
    rows += [btns[i:i + 2] for i in range(0, len(btns), 2)]
    if last and not i18n.has_catalog(last) and oai.configured():
        rows.append([B(t("language.translate_to_with_ai", native_name=i18n.native_name(last)), f"lg:gen:{last}")])
    rows.append(back("ad:menu"))
    return text, kb(*rows)


@action("lg", "menu")
def _menu(ctx):
    ctx.show(*_view())


@action("lg", "auto")
def _auto(ctx):
    store.settings.set("language", "auto")
    i18n.set_active(i18n.resolve(store.settings.get("language_last")))
    ctx.show(*_view())


@action("lg", "set")
def _set(ctx):
    code = ctx.arg(0)
    if i18n.load(code) is None:
        ctx.answer(t("language.not_available"), alert=True)
        return
    store.settings.set("language", code)
    i18n.set_active(code)
    ctx.show(*_view())


@action("lg", "keep")
def _keep(ctx):
    ctx.show(t("language.okay_staying_in_english_you"), kb(back("m:main", t("common.menu"))))


@action("lg", "gen")
def _gen(ctx):
    code = i18n.normalize(ctx.arg(0))
    if not oai.configured():
        ctx.answer(t("language.add_your_openai_key_to"), alert=True)
        return
    if not _busy.acquire(blocking=False):
        ctx.answer(t("language.a_translation_is_already_running"), alert=True)
        return
    name = i18n.native_name(code)
    ctx.show(t("language.translating_me_into_this_takes", name=tg.esc(name)))

    def job():
        try:
            def progress(done: int, total: int) -> None:
                ctx.show(t("language.translating_into", name=tg.esc(name), value=done * 100 // max(total, 1)))
            res = translate.translate(code, progress)
            if (store.settings.get("language") or "auto") == "auto" and i18n.resolve(store.settings.get("language_last")) == code:
                i18n.set_active(code)
            left = t("language.left_in_english", count=res["left_in_english"]) if res["left_in_english"] else ""
            ctx.show(t("language.done", name=tg.esc(name), ok=res["ok"], total=res["total"], left=left, code=code),
                     kb([B(t("common.menu"), "m:main")]))
        except Exception as e:
            ctx.show(t("language.translation_failed", e=tg.esc(str(e))[:200]), kb(back("lg:menu")))
        finally:
            _busy.release()
    router.bg(job)


def maybe_offer(code: str | None) -> None:
    """Once per unknown language: offer to translate with AI."""
    if not oai.configured() or not i18n.wants_offer(code):
        return
    code = i18n.normalize(code)
    tg.send(t("language.your_telegram_language_is_i", language_name=tg.esc(i18n.language_name(code))),
            kb([B(t("language.translate_to", native_name=i18n.native_name(code)), f"lg:gen:{code}")], [B(t("language.keep_english"), "lg:keep")]))

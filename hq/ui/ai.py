"""🤖 AI menu + confirmation buttons + Stop."""
from __future__ import annotations

from .. import ai_core, config, control, features, inputctl, oai, router, store, tg, timeutil
from ..router import B, B_if, action, ask, back, bg, kb
from ..i18n import t


@action("ai", "menu")
def _menu(ctx):
    ai = store.settings.get("ai") or {}
    key = "✅" if oai.configured() else t("ai.missing_openai_api_key")
    mode = t("ai.chat_only") if ai.get("chat_only") else t("ai.control_pc")
    ctx.show(t("ai.ai_assistant_model_set_in", openai_model=tg.esc(config.OPENAI_MODEL), key=key, mode=mode, value=t('common.state_on') if ai.get('confirm', True) else t('common.state_off'), value2=t('common.state_on') if ai.get('enabled', True) else t('common.state_off').upper()),
             kb([B_if("ai.agent", t("ai.desktop_agent_task"), "ai:agent"), B_if("ai.screen", t("ai.what_s_on_my_screen"), "ai:screen")],
                [B_if("ai.explain", t("ai.explain_a_process"), "ai:explain"), B_if("ai.explain", t("ai.explain_an_error"), "ai:err")],
                [B_if("ai.summary", t("ai.daily_summary"), "ai:summary"), B(t("common.clear_memory"), "ai:mem")],
                [B(t("ai.switch_mode"), "ai:mode"), B(t("common.ai_settings"), "ad:ai")],
                back()))


@action("ai", "stop")
def _stop(ctx):
    ctx.answer(t("ai.stopping") if ai_core.stop_active() else t("ai.nothing_is_running"))


@action("ai", "yes")
def _yes(ctx):
    ctx.answer(t("ai.allowed") if ai_core.resolve_confirm(ctx.arg(0), True) else t("common.expired"))


@action("ai", "no")
def _no(ctx):
    ctx.answer(t("ai.denied") if ai_core.resolve_confirm(ctx.arg(0), False) else t("common.expired"))


@action("ai", "mem")
def _mem(ctx):
    ai_core.clear_memory()
    ctx.answer(t("ai.memory_cleared"))


@action("ai", "mode")
def _mode(ctx):
    store.settings.set("ai.chat_only", not store.settings.get("ai.chat_only"))
    _menu(ctx)


@action("ai", "agent")
def _agent(ctx):
    features.need("ai.agent")
    ask(t("ai.desktop_agent_describe_the_task"),
        lambda m: ai_core.start_agent_task(m.text or ""))


@action("ai", "screen")
def _screen(ctx):
    features.need("ai.screen")
    ask(t("ai.what_should_i_look_for"), lambda m: bg(_describe, (m.text or "").strip()))


def _describe(q: str) -> None:
    if not ai_core._guard_ready():
        return
    try:
        buf = control.screenshot(0, max_side=1600)
    except inputctl.ScreenLocked:
        tg.send(t("ai.the_pc_is_locked_nothing"))
        return
    jpeg = buf.getvalue()
    tg.send_photo(buf, caption="👀 " + timeutil.fmt_stamp())
    answer = ai_core.describe_screen("" if q in (".", "") else q, jpeg=jpeg)
    tg.send(tg.md_to_html(answer) or t("ai.no_answer"), kb([B(t("ai.again"), "ai:screen"), B(t("common.ai"), "ai:menu")]))


@action("ai", "explain")
def _explain(ctx):
    features.need("ai.explain")

    def got(m):
        def job():
            if ai_core._guard_ready():
                tg.send(tg.md_to_html(ai_core.explain_process((m.text or "").strip())), kb([B(t("ai.another"), "ai:explain"), B(t("common.ai"), "ai:menu")]))
        bg(job)
    ask(t("ai.which_process_e_g_svchost"), got)


@action("ai", "err")
def _err(ctx):
    features.need("ai.explain")

    def got(m):
        def job():
            if not ai_core._guard_ready():
                return
            if m.content_type == "photo":
                info = tg.bot.get_file(m.photo[-1].file_id)
                text = ai_core.explain_error_image(tg.bot.download_file(info.file_path), m.caption or "")
            else:
                text = ai_core.explain_text(m.text or "")
            tg.send(tg.md_to_html(text), kb([B(t("ai.another_2"), "ai:err"), B(t("common.ai"), "ai:menu")]))
        bg(job)
    ask(t("ai.paste_the_error_text_or"), got, accept=("text", "photo"),
        extra_rows=[[B(t("ai.use_my_current_screen"), "ai:errscreen")]])


@action("ai", "errscreen")
def _errscreen(ctx):
    features.need("ai.explain")
    router.clear_pending(ctx.chat_id)
    ctx.answer(t("ai.looking_at_your_screen"))

    def job():
        if not ai_core._guard_ready():
            return
        try:
            jpg = control.screenshot_for_ai()
        except inputctl.ScreenLocked:
            tg.send(t("ai.the_pc_is_locked"))
            return
        tg.send(tg.md_to_html(ai_core.explain_error_image(jpg)), kb([B(t("common.ai"), "ai:menu")]))
    bg(job)


@action("ai", "summary")
def _summary(ctx):
    features.need("ai.summary")
    ctx.answer(t("ai.writing"))

    def job():
        if not ai_core._guard_ready():
            return
        from .. import monitors
        monitors.send_report(with_ai=True)
    bg(job)

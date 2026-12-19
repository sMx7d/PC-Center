"""❓ Help, tips and the first-run tour."""
from __future__ import annotations

from .. import config, store
from ..router import B, action, back, kb
from .. import tg
from ..i18n import t

TOPICS = ("start", "ai", "alerts", "safety", "language", "about")


def _topic_text(topic: str) -> str:
    if topic == "start":
        return (t("help.getting_started_tap_a_section"))
    if topic == "ai":
        return (t("help.talk_to_the_ai_type"))
    if topic == "alerts":
        return (t("help.alerts_mute_i_tell_you"))
    if topic == "safety":
        return (t("help.safety_only_you_can_use"))
    if topic == "language":
        return (t("help.language_i_follow_your_telegram"))
    repo = f"\n🔗 {tg.esc(config.REPO_URL)}" if config.REPO_URL else ""
    return (t("help.about_v_free_and_open", app_name=config.APP_NAME, version=config.VERSION, repo=repo))


def _menu_view():
    return (t("help.help_tips_pick_a_topic"),
            kb([B(t("help.getting_started"), "hp:t:start"), B(t("help.talk_to_the_ai"), "hp:t:ai")],
               [B(t("help.alerts_mute"), "hp:t:alerts"), B(t("help.safety"), "hp:t:safety")],
               [B(t("common.language"), "hp:t:language"), B(t("help.about"), "hp:t:about")],
               [B(t("help.take_the_tour"), "hp:tour:1")], back()))


@action("hp", "menu")
def _menu(ctx):
    ctx.show(*_menu_view())


@action("hp", "t")
def _topic(ctx):
    topic = ctx.arg(0, "start")
    rows = [[B(t("help.open_language_settings"), "lg:menu")]] if topic == "language" else []
    ctx.show(_topic_text(topic if topic in TOPICS else "start"), kb(*rows, back("hp:menu", t("help.help"))))


# ── tour ────────────────────────────────────────────────────────────────────
def _tour_view(page: int):
    pages = {
        1: (t("help.hi_i_m_i_m", app_name=config.APP_NAME)),
        2: (t("help.the_main_menu_power_shutdown")),
        3: (t("help.just_talk_to_it_type")),
        4: (t("help.you_re_in_control_only")),
    }
    page = max(1, min(page, 4))
    nav = []
    if page > 1:
        nav.append(B(t("help.back"), f"hp:tour:{page - 1}"))
    nav.append(B(t("help.next"), f"hp:tour:{page + 1}") if page < 4 else B(t("help.open_the_menu"), "m:main"))
    return pages[page], kb(nav, [B(t("help.skip"), "m:main")] if page < 4 else [])


@action("hp", "tour")
def _tour(ctx):
    ctx.show(*_tour_view(int(ctx.arg(0, "1"))))


def send_welcome() -> None:
    """First /start after pairing: a friendly hello with the tour."""
    store.settings.set("onboarded", True)
    tg.send(*_tour_view(1))

"""Main menu."""
from __future__ import annotations

import socket

from .. import config, store, sysinfo, tg, timeutil
from ..router import B, action, kb
from ..i18n import t


def main_text() -> str:
    ai = store.settings.get("ai") or {}
    ai_state = t("common.state_off") if not ai.get("enabled", True) else (t("main.state_chat_only") if ai.get("chat_only") else t("common.state_on"))
    return (t("main.up_ai_choose_a_section", app_name=config.APP_NAME, host=tg.esc(socket.gethostname()), duration=timeutil.fmt_duration(sysinfo.uptime()), mute_status=tg.mute_status(), ai_state=ai_state))


def main_markup():
    n = sysinfo.attention_count_cached()
    badge = f" ({n})" if n else ""
    return kb(
        [B(t("common.power"), "pw:menu"), B(t("main.monitor"), "mo:menu")],
        [B(t("main.apps_watcher"), "wt:menu"), B(t("common.remote"), "rc:menu")],
        [B(t("common.files"), "fl:menu"), B(t("common.ai"), "ai:menu")],
        [B(t("main.attention", badge=badge), "mo:attn"), B(t("common.reminders"), "rm:menu")],
        [B(t("common.admin"), "ad:menu"), B(t("main.help"), "hp:menu")],
    )


def send_main() -> None:
    tg.send(main_text(), main_markup())


@action("m", "main")
def _main(ctx):
    ctx.show(main_text(), main_markup())

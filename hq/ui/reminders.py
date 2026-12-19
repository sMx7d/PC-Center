"""⏰ Reminders menu."""
from __future__ import annotations

import time

from .. import features, reminders, router, scheduler, tg, timeutil
from ..router import B, action, ask, back, kb
from ..i18n import t


def _view():
    jobs = reminders.pending()
    if not jobs:
        text = t("reminders.reminders_no_pending_reminders")
    else:
        text = t("reminders.reminders") + "\n".join(
            t("reminders.in", id=j['id'], dt=timeutil.fmt_dt(j['when']), duration=timeutil.fmt_duration(j['when'] - time.time()), text=tg.esc(j['payload'].get('text', '')))
            for j in jobs)
    rows = [[B(f"🗑 #{j['id']}", f"rm:del:{j['id']}")] for j in jobs[:8]]
    return text, kb([B(t("reminders.new_reminder"), "rm:new")], *rows, back())


@action("rm", "menu")
def _menu(ctx):
    features.need("extra.reminders")
    ctx.show(*_view())


@action("rm", "new")
def _new(ctx):
    features.need("extra.reminders")

    def got(m):
        try:
            ts, rest = timeutil.parse_when_prefix(m.text or "")
            if not rest:
                raise ValueError(t("remind.add_text_error"))
            reminders.add(rest, ts)
            tg.send(t("reminders.i_ll_remind_you_at", dt=timeutil.fmt_dt(ts), duration=timeutil.fmt_duration(ts - time.time()), rest=tg.esc(rest)),
                    kb([B(t("common.reminders"), "rm:menu")]))
        except ValueError as e:
            tg.send(f"❌ {tg.esc(str(e))}", kb([B(t("reminders.try_again"), "rm:new")]))
    ask(t("reminders.send_time_then_text_examples"), got)


@action("rm", "del")
def _del(ctx):
    scheduler.cancel(int(ctx.arg(0)))
    ctx.show(*_view())


@action("rm", "done")
def _done(ctx):
    ctx.show(t("common.reminders_done"), None)


@action("rm", "snooze")
def _snooze(ctx):
    text = router.get_token(ctx.arg(0)) or t("remind.default_text")
    reminders.add(text, time.time() + 600)
    ctx.show(t("reminders.snoozed_minutes", text=tg.esc(text)), None)

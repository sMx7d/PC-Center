"""⚡ Power menu: shutdown / restart / sleep / lock / monitor / safe mode / timers."""
from __future__ import annotations

import time

from .. import features, powerctl, store, sysinfo, tg, timeutil, winapi
from ..router import B, B_if, action, back, kb, ask
from ..i18n import t


def _menu_view():
    jobs = powerctl.pending_jobs()
    safe = winapi.safe_boot_mode()
    text = t("power.power")
    text += t("power.pc_up", duration=timeutil.fmt_duration(sysinfo.uptime()))
    if safe:
        text += t("power.safe_mode_is_active")
    if jobs:
        text += t("power.scheduled_action_s", jobs=len(jobs))
    rows = [
        [B_if("power.shutdown", t("power.shutdown"), "pw:ask:shutdown"), B_if("power.restart", t("power.restart"), "pw:ask:restart")],
        [B_if("power.sleep", t("power.sleep"), "pw:ask:sleep"), B_if("power.lock", t("power.lock"), "pw:do:lock:n")],
        [B_if("power.monitor", t("power.monitor_off"), "pw:do:monitor_off:n"), B_if("power.monitor", t("power.monitor_on"), "pw:do:monitor_on:n")],
        [B_if("power.timer", t("power.timer_schedule"), "pw:tm"), B_if("power.timer", t("power.scheduled", jobs=len(jobs)), "pw:list")],
        [B_if("power.safemode", t("power.safe_mode"), "pw:safe")],
        back(),
    ]
    if safe:
        rows.insert(-1, [B(t("power.exit_safe_mode"), "pw:ask:exitsafe")])
    return text, kb(*rows)


@action("pw", "menu")
def _menu(ctx):
    ctx.show(*_menu_view())


@action("pw", "ask")
def _ask(ctx):
    act = ctx.arg(0)
    if act in ("shutdown", "restart"):
        features.need(powerctl.FEATURE[act])
        title = t("power.ask_shutdown_title") if act == "shutdown" else t("power.ask_restart_title")
        ctx.show(t("power.the_pc_graceful_asks_every", title=title),
                 kb([B(t("power.graceful"), f"pw:do:{act}:g"), B(t("power.force"), f"pw:do:{act}:f")], [B(t("common.cancel"), "pw:menu")]))
    elif act == "sleep":
        features.need("power.sleep")
        ctx.show(t("power.put_the_pc_to_sleep"),
                 kb([B(t("power.sleep"), "pw:do:sleep:n"), B(t("common.cancel"), "pw:menu")]))
    elif act == "exitsafe":
        ctx.show(t("power.leave_safe_mode"), kb([B(t("power.remove_flag_restart"), "pw:exitgo:r")],
                                              [B(t("power.remove_flag_only"), "pw:exitgo:n"), B(t("common.cancel"), "pw:menu")]))


@action("pw", "do")
def _do(ctx):
    act, mode = ctx.arg(0), ctx.arg(1, "n")
    force = mode == "f"
    label = powerctl.do(act, force=force, graceful=not force, source="menu")
    note = {"f": t("power.force_2"), "g": t("power.graceful_2")}.get(mode, "")
    if act in ("lock", "monitor_off", "monitor_on"):
        ctx.answer(f"{label} ✓")
        return
    ctx.show(f"⏳ <b>{label}</b>{note}\n🕒 {timeutil.fmt_stamp()}")


@action("pw", "safe")
def _safe(ctx):
    features.need("power.safemode")
    ctx.show(t("power.restart_into_safe_mode_read"),
             kb([B(t("power.safe_mode_networking"), "pw:safego:net")], [B(t("power.minimal_safe_mode"), "pw:safego:min")],
                [B(t("common.cancel"), "pw:menu")]))


@action("pw", "safego")
def _safego(ctx):
    label = powerctl.do("safe_mode", graceful=True, source="menu", safe_network=ctx.arg(0) == "net")
    ctx.show(t("power.restarting", label=label, stamp=timeutil.fmt_stamp()))


@action("pw", "exitgo")
def _exitgo(ctx):
    ctx.show(powerctl.exit_safe_mode(restart=ctx.arg(0) == "r"), kb(back("pw:menu")))


# ── timers ──────────────────────────────────────────────────────────────────
def _timer_mode_label() -> str:
    return t("power.force") if store.settings.get("power.timer_force") else t("power.graceful")


@action("pw", "tm")
def _tm(ctx):
    features.need("power.timer")
    ctx.show(t("power.timer_schedule_what_should_happen"),
             kb([B(t("power.shutdown"), "pw:tm2:shutdown"), B(t("power.restart"), "pw:tm2:restart")],
                [B(t("power.sleep"), "pw:tm2:sleep"), B(t("power.lock"), "pw:tm2:lock")],
                [B(t("power.mode_tap_to_switch", mode=_timer_mode_label()), "pw:tg")], back("pw:menu")))


@action("pw", "tg")
def _tg(ctx):
    store.settings.set("power.timer_force", not store.settings.get("power.timer_force"))
    _tm(ctx)


@action("pw", "tm2")
def _tm2(ctx):
    act = ctx.arg(0)
    ctx.show(t("power.when", action=powerctl.LABELS[act]),
             kb([B(t("power.min"), f"pw:ts:{act}:900"), B(t("power.min_2"), f"pw:ts:{act}:1800"), B(t("power.h"), f"pw:ts:{act}:3600")],
                [B(t("power.h_2"), f"pw:ts:{act}:7200"), B(t("power.h_3"), f"pw:ts:{act}:10800"), B(t("power.custom"), f"pw:tc:{act}")],
                back("pw:tm")))


def _created(act: str, ts: float, ctx=None):
    jid = powerctl.schedule(act, ts, force=bool(store.settings.get("power.timer_force")), source="timer")
    text = (t("power.scheduled_for_in", action=powerctl.LABELS[act], dt=timeutil.fmt_dt(ts), duration=timeutil.fmt_duration(ts - time.time()), mode=_timer_mode_label()))
    markup = kb([B(t("common.cancel_it"), f"pw:cx:{jid}")], [B(t("power.scheduled_2"), "pw:list"), B(t("common.power"), "pw:menu")])
    if ctx:
        ctx.show(text, markup)
    else:
        tg.send(text, markup)


@action("pw", "ts")
def _ts(ctx):
    _created(ctx.arg(0), time.time() + int(ctx.arg(1)), ctx)


@action("pw", "tc")
def _tc(ctx):
    act = ctx.arg(0)

    def got(m):
        try:
            _created(act, timeutil.parse_when(m.text or ""))
        except ValueError as e:
            tg.send(f"❌ {tg.esc(str(e))}", kb(back("pw:tm")))
    ask(t("power.send_the_time_m_h30m"), got)


@action("pw", "list")
def _list(ctx):
    jobs = powerctl.pending_jobs()
    if not jobs:
        ctx.show(t("power.no_scheduled_power_actions"), kb(back("pw:menu")))
        return
    rows = [[B(f"❌ #{j['id']} {powerctl.LABELS.get(j['payload']['action'], '')}", f"pw:cx:{j['id']}")] for j in jobs]
    rows.append([B(t("power.cancel_all"), "pw:cxall")])
    rows.append(back("pw:menu"))
    ctx.show(t("power.scheduled_3") + "\n".join(f"#{j['id']} {powerctl.describe_job(j)}" for j in jobs), kb(*rows))


@action("pw", "cx")
def _cx(ctx):
    ok = powerctl.cancel(int(ctx.arg(0)))
    ctx.answer(t("power.cancelled") if ok else t("power.already_gone"))
    ctx.show(t("power.cancelled_2") if ok else t("power.that_job_no_longer_exists"), kb(back("pw:menu")))


@action("pw", "cxall")
def _cxall(ctx):
    n = powerctl.cancel_all()
    ctx.show(t("power.cancelled_scheduled_action_s", n=n), kb(back("pw:menu")))

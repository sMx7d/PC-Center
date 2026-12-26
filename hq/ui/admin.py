"""⚙️ Admin panel: features, apps, alerts & mute, thresholds, AI, reports, paths, logs, backup, restart."""
from __future__ import annotations

import io
import json
import time

from .. import config, diagnostics, features, logs, oai, owner, store, tg, timeutil
from ..router import B, action, ask, back, bg, kb
from ..i18n import t

PAGE = 8


def _tog(label: str, on: bool, data: str):
    return B(f"{'✅' if on else '❌'} {label}", data)


@action("ad", "menu")
def _menu(ctx):
    ctx.show(t("admin.admin_panel_v_change_how", version=config.VERSION), kb(
        [B(t("admin.features"), "ad:ft:0"), B(t("admin.watcher_apps"), "wt:menu")],
        [B(t("admin.alerts_mute"), "ad:al"), B(t("admin.thresholds"), "ad:th")],
        [B(t("admin.ai_settings"), "ad:ai"), B(t("admin.reports"), "ad:rp")],
        [B(t("admin.paths"), "ad:paths"), B(t("admin.misc"), "ad:misc")],
        [B(t("common.language"), "lg:menu"), B(t("admin.owner"), "ad:owner")],
        [B(t("admin.logs_audit"), "ad:logs"), B(t("admin.backup_restore"), "ad:backup")],
        [B(t("admin.restart_bot"), "ad:restart"), B(t("admin.stop_bot"), "ad:stop")],
        back()))


# ═══ Features ═══════════════════════════════════════════════════════════════
def _features_view(page: int):
    ids = list(features.FEATURES)
    pages = max(1, -(-len(ids) // PAGE))
    page = max(0, min(page, pages - 1))
    chunk = ids[page * PAGE:(page + 1) * PAGE]
    rows = []
    for fid in chunk:
        rows.append([_tog(f"{features.icon(fid)} {features.label(fid)}", features.enabled(fid), f"ad:tf:{fid}:{page}")])
    nav = []
    if page > 0:
        nav.append(B("◀️", f"ad:ft:{page - 1}"))
    nav.append(B(f"{page + 1}/{pages}", "x:noop"))
    if page < pages - 1:
        nav.append(B("▶️", f"ad:ft:{page + 1}"))
    rows += [nav, back("ad:menu")]
    off = len(store.settings.get("disabled_features") or [])
    return t("admin.features_disabled_tap_to_switch", off=off), kb(*rows)


@action("ad", "ft")
def _ft(ctx):
    ctx.show(*_features_view(int(ctx.arg(0, "0"))))


@action("ad", "tf")
def _tf(ctx):
    features.toggle(ctx.arg(0))
    where = ctx.arg(1, "0")
    if where == "al":
        _al(ctx)
    else:
        ctx.show(*_features_view(int(where)))


# ═══ Alerts & mute ══════════════════════════════════════════════════════════
def _al_view():
    a = store.settings.get("alerts") or {}
    muted_manual = a.get("mute") or float(a.get("mute_until", 0) or 0) > time.time()
    text = (t("admin.alerts_mute_status_quiet_hours", mute_status=tg.mute_status(), value=t('common.state_on').upper() if a.get('quiet_enabled') else t('common.state_off'), quiet_start=a.get('quiet_start'), quiet_end=a.get('quiet_end')))
    rows = [
        [B(t("admin.unmute") if muted_manual else t("admin.mute_now"), "ad:mute:off" if muted_manual else "ad:mute:on")],
        [B(t("admin.hour"), "ad:mute:60"), B(t("admin.hours"), "ad:mute:480")],
        [_tog(t("admin.quiet_hours"), bool(a.get("quiet_enabled")), "ad:qh"), B(t("admin.set_hours"), "ad:qhset")],
    ]
    types_ = [("alert.cpu", "CPU"), ("alert.ram", "RAM"), ("alert.internet", t("admin.alert_internet")), ("alert.usb", "USB"),
              ("alert.wake", t("admin.alert_wake")), ("files.downloads", t("admin.alert_downloads")), ("watch.notify", t("admin.app_start_stop"))]
    btns = [_tog(label, features.enabled(fid), f"ad:tf:{fid}:al") for fid, label in types_]
    rows += [btns[i:i + 2] for i in range(0, len(btns), 2)]
    rows.append(back("ad:menu"))
    return text, kb(*rows)


@action("ad", "al")
def _al(ctx):
    ctx.show(*_al_view())


@action("ad", "mute")
def _mute(ctx):
    op = ctx.arg(0)
    if op == "on":
        store.settings.set("alerts.mute_until", 0)
        store.settings.set("alerts.mute", True)
    elif op == "off":
        store.settings.set("alerts.mute", False)
        store.settings.set("alerts.mute_until", 0)
    else:
        store.settings.set("alerts.mute", False)
        store.settings.set("alerts.mute_until", time.time() + int(op) * 60)
    _al(ctx)


@action("ad", "qh")
def _qh(ctx):
    store.settings.set("alerts.quiet_enabled", not store.settings.get("alerts.quiet_enabled"))
    _al(ctx)


@action("ad", "qhset")
def _qhset(ctx):
    def got(m):
        try:
            a, b = (m.text or "").replace(" ", "").split("-")
            timeutil.hm_to_minutes(a), timeutil.hm_to_minutes(b)
            store.settings.set("alerts.quiet_start", a)
            store.settings.set("alerts.quiet_end", b)
            store.settings.set("alerts.quiet_enabled", True)
            tg.send(*_al_view())
        except Exception:
            tg.send(t("admin.use_the_format"), kb(back("ad:al")))
    ask(t("admin.send_quiet_hours_as_alerts"), got)


# ═══ Thresholds ═════════════════════════════════════════════════════════════
def _th_table() -> dict:
    """key: (label, min, max, unit) - built per call so it follows the language."""
    return {
        "cpu": (t("admin.th_cpu"), 50, 100, "%"), "ram": (t("admin.th_ram"), 50, 100, "%"),
        "disk": (t("admin.th_disk"), 50, 99, "%"), "sustain_sec": (t("admin.th_sustain"), 10, 600, t("admin.unit_s")),
        "cooldown_min": (t("admin.th_cooldown"), 1, 240, t("admin.unit_min")), "uptime_days": (t("admin.th_uptime"), 1, 90, t("admin.unit_days")),
    }


def _th_view():
    th = store.settings.get("thresholds") or {}
    rows = [[B(f"{label}: {th.get(k)}{unit}", f"ad:thset:{k}")] for k, (label, _lo, _hi, unit) in _th_table().items()]
    return (t("admin.thresholds_cpu_ram_alerts_fire")), kb(*rows, back("ad:menu"))


@action("ad", "th")
def _th(ctx):
    ctx.show(*_th_view())


@action("ad", "thset")
def _thset(ctx):
    key = ctx.arg(0)
    label, lo, hi, unit = _th_table()[key]

    def got(m):
        try:
            v = int((m.text or "").strip())
            if not lo <= v <= hi:
                raise ValueError
            store.settings.set(f"thresholds.{key}", v)
            tg.send(*_th_view())
        except ValueError:
            tg.send(t("admin.send_a_whole_number_between", lo=lo, hi=hi), kb(back("ad:th")))
    ask(t("admin.send_a_number", label=label, lo=lo, hi=hi, unit=unit), got)


# ═══ AI settings ════════════════════════════════════════════════════════════
def _ai_view():
    ai = store.settings.get("ai") or {}
    text = (t("admin.ai_settings_model_change_it", openai_model=tg.esc(config.OPENAI_MODEL), openai_transcribe_model=tg.esc(config.OPENAI_TRANSCRIBE_MODEL), value=t("admin.set") if oai.configured() else t("admin.missing"), memory_turns=ai.get('memory_turns', 10)))
    return text, kb(
        [_tog(t("admin.ai_enabled_kill_switch"), ai.get("enabled", True), "ad:ait:enabled")],
        [_tog(t("admin.confirm_risky_actions"), ai.get("confirm", True), "ad:ait:confirm")],
        [_tog(t("admin.ai_may_run_shell_commands"), ai.get("shell", False), "ad:ait:shell")],
        [_tog(t("admin.chat_only_mode_no_pc"), ai.get("chat_only", False), "ad:ait:chat_only")],
        [B(t("admin.memory_length"), "ad:aimem"), B(t("common.clear_memory"), "ai:mem")],
        [B(t("admin.ai_audit_log"), "ad:log:audit"), B(t("admin.ai_features"), "ad:ft:4")],
        back("ad:menu"))


@action("ad", "ai")
def _ai(ctx):
    ctx.show(*_ai_view())


@action("ad", "ait")
def _ait(ctx):
    key = ctx.arg(0)
    store.settings.set(f"ai.{key}", not store.settings.get(f"ai.{key}", key in ("enabled", "confirm")))
    _ai(ctx)


@action("ad", "aimem")
def _aimem(ctx):
    def got(m):
        try:
            v = int((m.text or "").strip())
            if not (0 <= v <= 40):
                raise ValueError
            store.settings.set("ai.memory_turns", v)
            tg.send(*_ai_view())
        except Exception:
            tg.send(t("admin.send_a_number_between_and"), kb(back("ad:ai")))
    ask(t("admin.how_many_past_exchanges_should"), got)


# ═══ Reports ════════════════════════════════════════════════════════════════
def _rp_view():
    r = store.settings.get("report") or {}
    when = t("admin.every_day_at", time=r.get('time')) if r.get("mode") == "daily" else t("admin.every_h", every_hours=r.get('every_hours'))
    last = timeutil.fmt_dt(r["last_ts"]) if r.get("last_ts") else t("common.never")
    return (t("admin.scheduled_report_sends_system_info", when=when, last=last)), kb(
        [_tog(t("admin.report_enabled"), bool(r.get("enabled")), "ad:rpt:enabled")],
        [_tog(t("admin.include_ai_summary"), bool(r.get("ai_summary", True)), "ad:rpt:ai_summary")],
        [B(t("admin.mode_tap", value=t("admin.daily_at_a_time") if r.get('mode') == 'daily' else t("admin.every_n_hours")), "ad:rpmode")],
        [B(t("admin.set_time_daily"), "ad:rptime"), B(t("admin.set_hours_interval"), "ad:rpevery")],
        [B(t("admin.send_one_now"), "ad:rpnow")], back("ad:menu"))


@action("ad", "rp")
def _rp(ctx):
    ctx.show(*_rp_view())


@action("ad", "rpt")
def _rpt(ctx):
    key = ctx.arg(0)
    store.settings.set(f"report.{key}", not store.settings.get(f"report.{key}"))
    _rp(ctx)


@action("ad", "rpmode")
def _rpmode(ctx):
    cur = store.settings.get("report.mode")
    store.settings.set("report.mode", "interval" if cur == "daily" else "daily")
    _rp(ctx)


@action("ad", "rptime")
def _rptime(ctx):
    def got(m):
        try:
            timeutil.hm_to_minutes(m.text or "")
            store.settings.set("report.time", (m.text or "").strip())
            store.settings.set("report.mode", "daily")
            tg.send(*_rp_view())
        except Exception:
            tg.send(t("admin.use_hh_mm_e_g"), kb(back("ad:rp")))
    ask(t("admin.send_the_daily_report_time"), got)


@action("ad", "rpevery")
def _rpevery(ctx):
    def got(m):
        try:
            v = int((m.text or "").strip())
            if not (1 <= v <= 168):
                raise ValueError
            store.settings.set("report.every_hours", v)
            store.settings.set("report.mode", "interval")
            tg.send(*_rp_view())
        except Exception:
            tg.send(t("admin.send_a_number_of_hours"), kb(back("ad:rp")))
    ask(t("admin.send_the_interval_in_hours"), got)


@action("ad", "rpnow")
def _rpnow(ctx):
    from .. import monitors
    ctx.answer(t("common.sending"))
    bg(monitors.send_report, None)


# ═══ Paths ══════════════════════════════════════════════════════════════════
def _paths_view():
    from .. import filesvc
    roots = store.settings.get("paths.search_roots") or []
    rows = [[B(f"🗑 {r[:40]}", f"ad:prm:{i}")] for i, r in enumerate(roots)]
    text = (t("admin.paths_downloads_folder_watched_upl", download_dir=tg.esc(str(filesvc.download_dir())), upload_dir=tg.esc(str(filesvc.upload_dir())), roots=len(roots)))
    return text, kb([B(t("admin.downloads_folder"), "ad:pdl"), B(t("admin.upload_folder"), "ad:pup")], [B(t("admin.add_search_folder"), "ad:padd")],
                    *rows, back("ad:menu"))


@action("ad", "paths")
def _paths(ctx):
    ctx.show(*_paths_view())


def _ask_path(key: str, prompt: str):
    def got(m):
        v = (m.text or "").strip().strip('"')
        store.settings.set(key, "" if v == "-" else v)
        tg.send(*_paths_view())
    ask(prompt + t("admin.send_to_restore_the_default"), got)


@action("ad", "pdl")
def _pdl(ctx):
    _ask_path("paths.download_dir", t("admin.send_the_full_path_of"))


@action("ad", "pup")
def _pup(ctx):
    _ask_path("paths.upload_dir", t("admin.send_the_full_path_of_2"))


@action("ad", "padd")
def _padd(ctx):
    def got(m):
        v = (m.text or "").strip().strip('"')
        if v:
            def fn(d):
                d["paths"]["search_roots"].append(v)
            store.settings.mutate(fn)
        tg.send(*_paths_view())
    ask(t("admin.send_a_folder_to_include"), got)


@action("ad", "prm")
def _prm(ctx):
    i = int(ctx.arg(0))
    store.settings.mutate(lambda d: d["paths"]["search_roots"].pop(i) if 0 <= i < len(d["paths"]["search_roots"]) else None)
    _paths(ctx)


# ═══ Misc ═══════════════════════════════════════════════════════════════════
def _misc_view():
    w = store.settings.get("intervals.watch_sec", 3)
    return (t("admin.misc_2"), kb(
        [_tog(t("admin.screenshots_as_lossless_file"), bool(store.settings.get("screenshot.as_file")), "ad:misct:screenshot.as_file")],
        [_tog(t("admin.timers_use_force_mode"), bool(store.settings.get("power.timer_force")), "ad:misct:power.timer_force")],
        [_tog(t("admin.launch_apps_without_admin_rights"), bool(store.settings.get("launch.as_user")), "ad:misct:launch.as_user")],
        [B(t("admin.app_watcher_check_every_s", w=w), "ad:watchsec")], back("ad:menu")))


@action("ad", "misc")
def _misc(ctx):
    ctx.show(*_misc_view())


@action("ad", "misct")
def _misct(ctx):
    key = ctx.arg(0)
    store.settings.set(key, not store.settings.get(key))
    _misc(ctx)


@action("ad", "watchsec")
def _watchsec(ctx):
    def got(m):
        try:
            v = int((m.text or "").strip())
            if not (1 <= v <= 30):
                raise ValueError
            store.settings.set("intervals.watch_sec", v)
            tg.send(*_misc_view())
        except Exception:
            tg.send(t("admin.send_a_number_of_seconds"), kb(back("ad:misc")))
    ask(t("admin.how_often_should_the_app"), got)


# ═══ Logs & audit ═══════════════════════════════════════════════════════════
@action("ad", "logs")
def _logs(ctx):
    ctx.show(t("admin.logs_audit_2"), kb(
        [B(t("admin.app_log_last"), "ad:log:app"), B(t("admin.ai_audit_last"), "ad:log:audit")],
        [B(t("admin.download_app_log"), "ad:logf:app"), B(t("admin.download_audit"), "ad:logf:audit")],
        [B(t("admin.debug_bundle_safe_to_share"), "ad:bundle")], back("ad:menu")))


@action("ad", "log")
def _log(ctx):
    if ctx.arg(0) == "audit":
        items = logs.audit_tail(12)
        body = "\n".join(f"{i.get('ts', '')[11:]} {i.get('kind', '')}: " + " ".join(
            f"{k}={v}" for k, v in i.items() if k not in ("ts", "kind"))[:160] for i in items) or "(empty)"
        title = t("admin.ai_audit")
    else:
        body = "\n".join(l[:180] for l in logs.tail_lines(logs.APP_LOG, 25)) or "(empty)"
        title = t("admin.app_log")
    ctx.show(f"{title}\n<pre>{tg.esc(body)[-3300:]}</pre>", kb([B(t("common.refresh"), f"ad:log:{ctx.arg(0)}")], back("ad:logs")))


@action("ad", "logf")
def _logf(ctx):
    path = logs.AUDIT_LOG if ctx.arg(0) == "audit" else logs.APP_LOG
    if not path.exists():
        ctx.answer(t("admin.file_is_empty"), alert=True)
        return
    ctx.answer(t("common.sending"))
    with open(path, "rb") as f:
        tg.send_document(io.BytesIO(f.read()), caption=path.name, name=path.name)


# ═══ Backup / restore ═══════════════════════════════════════════════════════
@action("ad", "backup")
def _backup(ctx):
    ctx.show(t("admin.backup_restore_settings_features_a"),
             kb([B(t("admin.export_settings"), "ad:export"), B(t("admin.restore_from_file"), "ad:restore")], back("ad:menu")))


@action("ad", "export")
def _export(ctx):
    data = json.dumps(store.settings.snapshot(), ensure_ascii=False, indent=2).encode("utf-8")
    name = f"pc_hq_settings_{time.strftime('%Y%m%d_%H%M')}.json"
    buf = io.BytesIO(data)
    buf.name = name
    ctx.answer(t("common.sending"))
    tg.send_document(buf, caption=t("admin.settings_backup"), name=name)


@action("ad", "restore")
def _restore(ctx):
    def got(m):
        try:
            doc = m.document
            if doc.file_size and doc.file_size > 2 * 1024 * 1024:
                raise ValueError(t("admin.restore_too_big"))
            data = json.loads(tg.bot.download_file(tg.bot.get_file(doc.file_id).file_path).decode("utf-8-sig"))
            if not isinstance(data, dict) or not ({"apps", "thresholds", "alerts"} & set(data)):
                raise ValueError(t("admin.restore_bad_file"))
            store.settings.replace(data)
            tg.send(t("admin.settings_restored"), kb([B(t("common.admin"), "ad:menu")]))
        except Exception as e:
            tg.send(t("admin.restore_failed", e=tg.esc(str(e))[:200]), kb(back("ad:backup")))
    ask(t("admin.send_the_settings_json_file"), got, accept=("document",))


# ═══ Restart / stop ═════════════════════════════════════════════════════════
@action("ad", "restart")
def _restart(ctx):
    ctx.show(t("admin.restart_the_bot_it_will"),
             kb([B(t("admin.restart"), "ad:restartgo"), B(t("common.cancel"), "ad:menu")]))


@action("ad", "restartgo")
def _restartgo(ctx):
    ctx.show(t("admin.restarting"))
    from .. import app
    app.restart_bot()


@action("ad", "stop")
def _stop(ctx):
    ctx.show(t("admin.stop_the_bot_you_will"),
             kb([B(t("admin.stop"), "ad:stopgo"), B(t("common.cancel"), "ad:menu")]))


@action("ad", "stopgo")
def _stopgo(ctx):
    ctx.show(t("admin.bot_stopped"))
    from .. import app
    app.stop_bot()


# ═══ Owner & pairing ════════════════════════════════════════════════════════
@action("ad", "owner")
def _owner(ctx):
    src = owner.source()
    who = owner.display_name() or "—"
    note = (t("admin.it_is_set_by_owner")
            if src == "env" else t("admin.paired_with_the_one_time"))
    rows = [[B(t("admin.unpair_pair_again_with_a"), "ad:unpair")]] if src == "pairing" else []
    ctx.show(t("admin.owner_account_telegram_id", who=tg.esc(who), telegram_id=owner.get(), note=note), kb(*rows, back("ad:menu")))


@action("ad", "unpair")
def _unpair(ctx):
    ctx.show(t("admin.unpair_this_bot_the_bot"), kb([B(t("admin.unpair"), "ad:unpairgo"), B(t("common.cancel"), "ad:owner")]))


@action("ad", "unpairgo")
def _unpairgo(ctx):
    if owner.clear():
        ctx.show(t("admin.unpaired_restarting_look_for_the"))
        from .. import app
        app.restart_bot()
    else:
        ctx.show(t("admin.the_owner_comes_from_env"), kb(back("ad:owner")))


# ═══ Debug bundle ═══════════════════════════════════════════════════════════
@action("ad", "bundle")
def _bundle(ctx):
    ctx.answer(t("admin.preparing"))

    def job():
        data = diagnostics.build_bundle()
        buf = io.BytesIO(data)
        name = f"pc_hq_debug_{time.strftime('%Y%m%d_%H%M')}.zip"
        buf.name = name
        tg.send_document(buf, caption=t("admin.debug_bundle_tokens_keys_your"), name=name)
    bg(job)

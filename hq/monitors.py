"""Background monitors. Two light threads:

  hq-fast : app watcher + auto-closer, CPU/RAM alerts, USB, downloads folder,
            wake-from-sleep detection, scheduled report, heartbeat, memory housekeeping
  hq-net  : internet down/up detection (can block on timeouts, so it has its own thread)

Alerts go through tg.notify() (queued, retried, mute-aware).
"""
from __future__ import annotations

import gc
import json
import os
import threading
import time
from collections import deque

import psutil

from . import config, control, features, filesvc, journal, router, store, sysinfo, tg, timeutil, winapi
from .logs import log
from .router import B, kb
from .i18n import t

_stop = threading.Event()
_threads: list[threading.Thread] = []
_net_reset = threading.Event()

_app_state: dict[str, dict] = {}
_hist: dict[str, deque] = {"cpu": deque(), "ram": deque()}
_last_alert: dict[str, float] = {}
_usb: dict = {"ids": None, "names": {}}
_dl: dict = {"seen": None, "pending": {}}


# ── apps: watcher + auto-closer ─────────────────────────────────────────────
def _tick_watch(now: float) -> None:
    apps = [a for a in store.settings.get("apps") or [] if a.get("exe") and (a.get("watch") or a.get("autokill"))]
    if not apps:
        return
    names = sysinfo.running_names()
    paused = float(store.settings.get("autokill_paused_until", 0) or 0) > now
    can_kill = features.enabled("watch.autokill") and not paused
    can_notify = features.enabled("watch.notify")
    for a in apps:
        exe = a["exe"].lower()
        label = a.get("label") or a["exe"]
        running = exe in names
        st = _app_state.setdefault(exe, {"run": None, "since": 0.0, "msg": 0.0})

        if a.get("autokill") and running and can_kill and exe not in control.NEVER_AUTOKILL:
            res = control.kill(a["exe"])
            if res.get("killed"):
                journal.add("autokill", f"auto-closed {label}")
                if now - st["msg"] > 60:
                    st["msg"] = now
                    tg.notify(t("monitors.auto_closed", label=tg.esc(label), clock=timeutil.fmt_clock(now)), kind="alert",
                              markup=kb([B(t("common.pause_auto_close_min"), "wt:pause:30")]))
                st.update(run=False, since=0.0)
                continue

        if st["run"] is None:                      # first look: just remember, don't alert
            st.update(run=running, since=now if running else 0.0)
            continue
        if running and not st["run"]:
            st.update(run=True, since=now)
            journal.add("app", f"{label} started")
            if a.get("watch") and can_notify:
                tg.notify(t("monitors.started", label=tg.esc(label), clock=timeutil.fmt_clock(now)), kind="alert")
        elif not running and st["run"]:
            ran = now - (st["since"] or now)
            st.update(run=False, since=0.0)
            journal.add("app", f"{label} stopped (ran {timeutil.fmt_duration(ran)})")
            if a.get("watch") and can_notify:
                tg.notify(t("monitors.stopped_ran", label=tg.esc(label), duration=timeutil.fmt_duration(ran)), kind="alert")


# ── CPU / RAM ───────────────────────────────────────────────────────────────
def _tick_resources(now: float) -> None:
    th = store.settings.get("thresholds") or {}
    sustain = max(10, int(th.get("sustain_sec", 60)))
    cooldown = max(1, int(th.get("cooldown_min", 15))) * 60
    samples = {"cpu": sysinfo.cpu_percent(), "ram": psutil.virtual_memory().percent}
    journal.peak("cpu_peak", samples["cpu"])
    journal.peak("ram_peak", samples["ram"])
    for kind, val in samples.items():
        h = _hist[kind]
        h.append((now, val))
        while h and now - h[0][0] > sustain + 15:
            h.popleft()
        if not features.enabled(f"alert.{kind}"):
            continue
        thr = th.get(kind, 90)
        window = [v for ts, v in h if now - ts <= sustain]
        spans_full = h and (now - h[0][0]) >= sustain - 6
        if spans_full and len(window) >= 3 and min(window) >= thr and now - _last_alert.get(kind, 0) > cooldown:
            _last_alert[kind] = now
            threading.Thread(target=_resource_alert, args=(kind, val, sustain), daemon=True).start()


def _resource_alert(kind: str, val: float, sustain: int) -> None:
    try:
        top = sysinfo.top_processes("cpu" if kind == "cpu" else "ram", 3)
        lines = []
        for p in top:
            extra = f"{p['cpu']:.0f}%" if kind == "cpu" else t("common.mb", value=p['mem'] / 1024 ** 2)
            lines.append(f"• {tg.esc(p['name'])} ({extra})")
        icon, name = ("🧠", "CPU") if kind == "cpu" else ("💾", "RAM")
        journal.add("alert", f"{name} high ({val:.0f}%)")
        tg.notify(t("monitors.high_for_s", icon=icon, name=name, val=val, sustain=sustain) + "\n".join(lines),
                  kind="alert", markup=kb([B(t("common.top_processes"), "mo:top:" + ("cpu" if kind == "cpu" else "ram"))]))
    except Exception:
        log.exception("resource alert failed")


# ── USB ─────────────────────────────────────────────────────────────────────
def _tick_usb() -> None:
    if not features.enabled("alert.usb"):
        _usb["ids"] = None
        return
    cur = set(winapi.usb_devices())
    if _usb["ids"] is None:
        if cur:                     # a real PC always has USB devices; empty = enumeration failed, retry
            _usb["ids"] = cur
        return
    for did in cur - _usb["ids"]:
        name = winapi.usb_describe(did)
        _usb["names"][did] = name
        journal.add("usb", f"connected: {name}")
        tg.notify(t("monitors.usb_connected", name=tg.esc(name)), kind="alert")
    for did in _usb["ids"] - cur:
        name = _usb["names"].pop(did, None) or winapi.usb_describe(did)
        journal.add("usb", f"removed: {name}")
        tg.notify(t("monitors.usb_removed", name=tg.esc(name)), kind="alert")
    _usb["ids"] = cur


# ── downloads folder ────────────────────────────────────────────────────────
def _tick_downloads() -> None:
    d = filesvc.download_dir()
    if not features.enabled("files.downloads") or not d.is_dir():
        _dl["seen"] = None
        return
    entries: dict[str, tuple] = {}
    try:
        with os.scandir(d) as it:
            for e in it:
                if e.is_file(follow_symlinks=False):
                    try:
                        st = e.stat()
                    except OSError:
                        continue
                    entries[e.name] = (st.st_size, st.st_mtime)
    except OSError:
        return
    if _dl["seen"] is None:
        _dl["seen"], _dl["pending"] = set(entries), {}
        return
    for name, sig in entries.items():
        if name in _dl["seen"] or name.lower().endswith(filesvc.TEMP_EXT):
            continue
        if _dl["pending"].get(name) == sig and sig[0] > 0:          # size stable across two ticks
            _dl["seen"].add(name)
            _dl["pending"].pop(name, None)
            path = d / name
            journal.add("download", f"{name} ({filesvc.human_size(sig[0])})")
            markup = None
            if sig[0] <= filesvc.MAX_SEND:
                markup = kb([B(t("monitors.send_to_me", size=filesvc.human_size(sig[0])), f"fl:getf:{router.put_token(str(path))}")])
            tg.notify(t("monitors.new_download", name=tg.esc(name), size=filesvc.human_size(sig[0])), kind="info", markup=markup)
        else:
            _dl["pending"][name] = sig
    _dl["seen"] &= set(entries)
    for name in list(_dl["pending"]):
        if name not in entries:
            _dl["pending"].pop(name)


# ── wake from sleep ─────────────────────────────────────────────────────────
def _on_wake(gap: float) -> None:
    _net_reset.set()
    _hist["cpu"].clear()
    _hist["ram"].clear()
    for st in _app_state.values():
        st["run"] = None
    _usb["ids"] = None
    journal.add("wake", f"woke after ~{timeutil.fmt_duration(gap)}")
    if features.enabled("alert.wake"):
        tg.notify(t("monitors.pc_woke_up_slept", duration=timeutil.fmt_duration(gap), clock=timeutil.fmt_clock(time.time())), kind="alert")


# ── scheduled report ────────────────────────────────────────────────────────
def build_report(with_ai: bool | None = None) -> str:
    r = store.settings.get("report") or {}
    lines = [t("monitors.pc_status_report"), f"🕒 {timeutil.fmt_stamp()}", "", sysinfo.info_text()]
    attn = sysinfo.attention(check_net=False)
    if attn:
        lines += ["", t("monitors.needs_attention")] + [f"• {txt}" for _lvl, txt in attn]
    m = journal.metrics
    lines += ["", t("monitors.peaks_since_last_report_cpu", cpu_peak=m['cpu_peak'], ram_peak=m['ram_peak'])]
    events = journal.since(max(1.0, (time.time() - m["since"]) / 3600))
    counts: dict[str, int] = {}
    for e in events:
        counts[e["k"]] = counts.get(e["k"], 0) + 1
    if counts:
        lines.append(t("monitors.events") + ", ".join(f"{k} ×{v}" for k, v in sorted(counts.items())))
    use_ai = r.get("ai_summary", True) if with_ai is None else with_ai
    if use_ai and config.OPENAI_API_KEY and features.enabled("ai.summary"):
        try:
            from . import ai_core
            summary = ai_core.daily_summary()
            if summary:
                lines += ["", t("monitors.ai_summary"), tg.md_to_html(summary)]
        except Exception:
            log.exception("AI summary for report failed")
    return "\n".join(lines)


def send_report(with_ai: bool | None = None) -> None:
    text = build_report(with_ai)
    tg.send(text, kb([B(t("common.refresh"), "mo:info"), B(t("common.menu"), "m:main")]), kind="info")
    journal.reset_metrics()


def _tick_report(now: float) -> None:
    r = store.settings.get("report") or {}
    if not r.get("enabled") or not features.enabled("alert.report"):
        return
    last = float(r.get("last_ts", 0) or 0)
    due = False
    try:
        if r.get("mode", "daily") == "daily":
            hm = timeutil.hm_to_minutes(r.get("time", "21:00"))
            cur = timeutil.now()
            target = cur.replace(hour=hm // 60, minute=hm % 60, second=0, microsecond=0)
            due = cur >= target and last < target.timestamp()
        else:
            due = now - last >= max(1, int(r.get("every_hours", 6))) * 3600
    except Exception:
        return
    if due:
        store.settings.set("report.last_ts", now)
        router.bg(send_report, None)


# ── heartbeat / housekeeping ────────────────────────────────────────────────
_HB_FILE = config.DATA_DIR / "heartbeat.json"
_hb_lock = threading.Lock()


def _write_heartbeat(data: dict) -> None:
    with _hb_lock:
        try:
            tmp = _HB_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, _HB_FILE)
        except OSError:
            pass


def _read_heartbeat() -> dict:
    with _hb_lock:
        try:
            data = json.loads(_HB_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return store.state.get("heartbeat") or {}


def _heartbeat(now: float) -> None:
    lp = store.state.get("last_power") or {}
    planned = lp.get("action") in ("shutdown", "restart", "safe_mode") and now - float(lp.get("ts", 0) or 0) < 180
    _write_heartbeat({"alive": now, "clean": bool(planned)})


def mark_clean_exit() -> None:
    _write_heartbeat({"alive": time.time(), "clean": True})


def _cleanup_tmp(max_age: float = 3600.0) -> None:
    cutoff = time.time() - max_age
    try:
        with os.scandir(config.TMP_DIR) as it:
            for e in it:
                try:
                    if e.is_file(follow_symlinks=False) and e.stat().st_mtime < cutoff:
                        os.unlink(e.path)
                except OSError:
                    continue
    except OSError:
        pass


# ── threads ─────────────────────────────────────────────────────────────────
def _fast_loop() -> None:
    sysinfo.cpu_percent()
    last = time.time()
    nxt = {"watch": 0.0, "usb": 0.0, "dl": 0.0, "res": 0.0, "report": 0.0, "hb": 0.0, "gc": time.time() + 600}
    while not _stop.wait(1.0):
        now = time.time()
        gap, last = now - last, now
        if gap > 20:
            _on_wake(gap)
        for name, fn, every in (
            ("watch", lambda: _tick_watch(now), max(1, int(store.settings.get("intervals.watch_sec", 3)))),
            ("usb", _tick_usb, 3),
            ("dl", _tick_downloads, 5),
            ("res", lambda: _tick_resources(now), 5),
            ("report", lambda: _tick_report(now), 30),
            ("hb", lambda: _heartbeat(now), 30),
        ):
            if now >= nxt[name]:
                nxt[name] = now + every
                try:
                    fn()
                except Exception:
                    log.exception("monitor task %s failed", name)
        if now >= nxt["gc"]:
            nxt["gc"] = now + 600
            _cleanup_tmp()
            gc.collect()
            winapi.trim_memory()


def _net_loop() -> None:
    fails, down_since, interval = 0, None, 15.0
    while not _stop.wait(interval if not fails else 5.0):
        if _net_reset.is_set():
            _net_reset.clear()
            fails, down_since = 0, None
        if not features.enabled("alert.internet"):
            fails, down_since = 0, None
            continue
        if sysinfo.internet_ok():
            if down_since:
                dur = time.time() - down_since
                journal.add("internet", f"was down for {timeutil.fmt_duration(dur)}")
                tg.notify(t("monitors.internet_is_back_down_from", clock=timeutil.fmt_clock(down_since), clock2=timeutil.fmt_clock(time.time()), duration=timeutil.fmt_duration(dur)), kind="alert")
            fails, down_since = 0, None
        else:
            fails += 1
            if fails >= 2 and down_since is None:
                down_since = time.time() - 10
                journal.add("internet", "went down")


def _guard(fn, name: str):
    def runner():
        while not _stop.is_set():
            try:
                fn()
                return
            except Exception:
                log.exception("%s crashed - restarting it in 5 s", name)
                time.sleep(5)
    return runner


def start() -> None:
    if any(th.is_alive() for th in _threads):
        return
    _threads.clear()
    _stop.clear()
    for fn, name in ((_fast_loop, "hq-fast"), (_net_loop, "hq-net")):
        th = threading.Thread(target=_guard(fn, name), name=name, daemon=True)
        th.start()
        _threads.append(th)


def stop() -> None:
    _stop.set()


# ── startup notice ──────────────────────────────────────────────────────────
def _unexpected_shutdown() -> bool | None:
    """Windows logs event 6008 at boot after a dirty shutdown (power loss / crash / hard reset)."""
    if not winapi.IS_WIN:
        return None
    try:
        import subprocess
        r = subprocess.run(
            ["wevtutil", "qe", "System", "/q:*[System[(EventID=6008) and TimeCreated[timediff(@SystemTime) <= 1800000]]]",
             "/c:1", "/f:text"], capture_output=True, text=True, timeout=15, creationflags=0x08000000, errors="replace")
        if r.returncode != 0:
            return None
        return bool(r.stdout.strip())
    except Exception:
        return None


def startup_text() -> tuple[str, list]:
    hb = _read_heartbeat()
    last_power = store.state.get("last_power") or {}
    boot = psutil.boot_time()
    now = time.time()
    lines = [t("monitors.is_online", app_name=config.APP_NAME),
             f"🖥 {tg.esc(os.environ.get('COMPUTERNAME', ''))} · {timeutil.fmt_stamp()}",
             t("monitors.pc_booted_ago", duration=timeutil.fmt_duration(now - boot), dt=timeutil.fmt_dt(boot))]
    alive = float(hb.get("alive", 0) or 0)
    if alive:
        if boot > alive:                                   # the PC restarted since the bot was last alive
            by_bot = last_power.get("ts", 0) and abs(last_power["ts"] - alive) < 900
            if by_bot:
                lines.append(t("monitors.last_power_action_at", action=tg.esc(last_power.get('action', '')), source=tg.esc(last_power.get('source', '')), clock=timeutil.fmt_clock(last_power['ts'])))
            elif _unexpected_shutdown():
                lines.append(t("monitors.the_pc_went_off_unexpectedly", dt=timeutil.fmt_dt(alive)))
            else:
                lines.append(t("monitors.the_pc_was_shut_down", dt=timeutil.fmt_dt(alive)))
        elif now - alive > 600:        # Fast-Startup shutdown, hibernate, or the bot was simply off for a while
            lines.append(t("monitors.the_bot_was_offline_from", dt=timeutil.fmt_dt(alive), duration=timeutil.fmt_duration(now - alive)))
        elif not hb.get("clean"):
            lines.append(t("monitors.the_bot_stopped_unexpectedly_the", dt=timeutil.fmt_dt(alive)))
    rows = [[B(t("monitors.open_menu"), "m:main")]]
    if winapi.safe_boot_mode():
        lines.append(t("monitors.windows_is_in_safe_mode"))
        rows.insert(0, [B(t("monitors.exit_safe_mode_restart"), "pw:ask:exitsafe")])
    if winapi.IS_WIN and not winapi.is_admin():
        lines.append(t("monitors.not_running_as_administrator_safe"))
    if winapi.screen_locked():
        lines.append(t("monitors.the_pc_is_locked_screenshots"))
    lines.append(t("monitors.alerts", mute_status=tg.mute_status()))
    return "\n".join(lines), rows


def notify_startup() -> None:
    if not features.enabled("extra.startup"):
        return
    text, rows = startup_text()
    tg.notify(text, kind="reply", markup=kb(*rows))   # queued: retries until the network is up

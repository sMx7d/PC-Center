"""Power control: shutdown / restart / sleep / lock / monitor / safe mode, timers and schedules.

Improvements over the old script:
  * Sleep uses SetSuspendState directly - no more `powercfg /hibernate off`.
  * Graceful mode asks every app to close (WM_CLOSE) first and reports what is still open.
  * Force mode uses `shutdown /f`.
  * Timers/schedules are persistent, cancellable, warn 60 s ahead, and are never executed late
    (e.g. if the PC was asleep through the scheduled time).
"""
from __future__ import annotations

import subprocess
import threading
import time

from . import control, features, journal, scheduler, store, tg, timeutil, winapi
from .logs import log, audit
from .router import B, kb
from .i18n import t

CREATE_NO_WINDOW = 0x08000000
ACTIONS = ("shutdown", "restart", "sleep", "lock", "monitor_off", "monitor_on", "safe_mode")


class _Labels:
    """LABELS[action] -> the button/message label in the current language."""
    def __getitem__(self, action: str) -> str:
        if action not in ACTIONS:
            raise KeyError(action)
        return t(f"powerctl.label_{action}")

    def get(self, action: str, default: str = "") -> str:
        return t(f"powerctl.label_{action}") if action in ACTIONS else default


LABELS = _Labels()
FEATURE = {
    "shutdown": "power.shutdown", "restart": "power.restart", "sleep": "power.sleep", "lock": "power.lock",
    "monitor_off": "power.monitor", "monitor_on": "power.monitor", "safe_mode": "power.safemode",
}
SCHEDULABLE = ("shutdown", "restart", "sleep", "lock")


def _run(cmd: list[str], timeout: int = 20) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          creationflags=CREATE_NO_WINDOW, errors="replace")


def _mark_clean(action: str, source: str) -> None:
    store.state.set("last_power", {"action": action, "ts": time.time(), "source": source})
    store.state.set("heartbeat.clean", True)     # so the next start knows this was planned


def do(action: str, *, force: bool = False, graceful: bool = True, source: str = "menu",
       safe_network: bool = True, announce: bool = False) -> str:
    """Start a power action (runs ~1.5 s later so Telegram can show the confirmation)."""
    if action not in ACTIONS:
        raise ValueError(f"unknown power action {action}")
    features.need(FEATURE[action])
    label = LABELS[action]
    mode = "force" if force else ("graceful" if graceful and action in ("shutdown", "restart", "safe_mode") else "")
    audit("power", action=action, mode=mode, source=source)
    journal.add("power", f"{label} ({source}{', ' + mode if mode else ''})")
    if announce:
        tg.send(f"<b>{label}</b> {('· ' + mode) if mode else ''}\n🕒 {timeutil.fmt_stamp()}")
    threading.Thread(target=_execute, args=(action, force, graceful, source, safe_network),
                     name=f"hq-power-{action}", daemon=True).start()
    return label


def _execute(action: str, force: bool, graceful: bool, source: str, safe_network: bool) -> None:
    try:
        time.sleep(1.5)
        if action in ("shutdown", "restart", "safe_mode"):
            _mark_clean(action, source)
            if graceful and not force:
                asked, remaining = control.graceful_close_apps(timeout=10)
                if remaining:
                    tg.send(t("powerctl.these_windows_are_still_open")
                            + "\n• ".join(tg.esc(title) for title in remaining[:8])
                            + t("powerctl.use_force_if_the_pc"))
            if action == "safe_mode":
                r = _run(["bcdedit", "/set", "{current}", "safeboot", "network" if safe_network else "minimal"])
                if r.returncode != 0:
                    store.state.set("heartbeat.clean", False)
                    tg.send(t("powerctl.could_not_enable_safe_mode", details=tg.esc((r.stdout + r.stderr).strip()[:300])))
                    return
                cmd = ["shutdown", "/r", "/t", "0"] + (["/f"] if force else [])
            else:
                cmd = ["shutdown", "/s" if action == "shutdown" else "/r", "/t", "0"] + (["/f"] if force else [])
            r = _run(cmd)
            if r.returncode != 0:
                store.state.set("heartbeat.clean", False)
                tg.send(t("powerctl.shutdown_failed", details=tg.esc((r.stdout + r.stderr).strip()[:300])))
        elif action == "sleep":
            winapi.suspend(False)          # blocks until the PC wakes up
        elif action == "lock":
            winapi.lock_workstation()
        elif action == "monitor_off":
            winapi.monitor_power(False)
        elif action == "monitor_on":
            winapi.monitor_power(True)
    except Exception as e:
        log.exception("power action %s failed", action)
        tg.send(t("powerctl.failed", action=LABELS.get(action, action), e=tg.esc(str(e))[:300]))


def exit_safe_mode(restart: bool = False) -> str:
    r = _run(["bcdedit", "/deletevalue", "{current}", "safeboot"])
    if r.returncode != 0:
        return f"❌ <code>{tg.esc((r.stdout + r.stderr).strip()[:300])}</code>"
    if restart:
        do("restart", graceful=True, source="exit-safe-mode")
        return t("powerctl.safe_mode_flag_removed_restarting")
    return t("powerctl.safe_mode_flag_removed_the")


# ── timers & schedules ──────────────────────────────────────────────────────
def schedule(action: str, when: float, *, force: bool = False, source: str = "timer") -> int:
    if action not in SCHEDULABLE:
        raise ValueError("only shutdown / restart / sleep / lock can be scheduled")
    features.need("power.timer")
    features.need(FEATURE[action])
    now = time.time()
    warn = when - 60 if when - now > 120 and action != "lock" else 0.0
    jid = scheduler.add_job("power", when, {"action": action, "force": force, "source": source}, warn_at=warn)
    audit("power_schedule", action=action, when=timeutil.fmt_dt(when), force=force, source=source)
    journal.add("power", f"scheduled {action} for {timeutil.fmt_dt(when)}")
    return jid


def pending_jobs() -> list[dict]:
    return scheduler.list_jobs("power")


def describe_job(job: dict) -> str:
    p = job["payload"]
    left = timeutil.fmt_duration(job["when"] - time.time())
    mode = "force" if p.get("force") else "graceful"
    return t("powerctl.in", action=LABELS.get(p['action'], p['action']), dt=timeutil.fmt_dt(job['when']), left=left, mode=mode)


def cancel(jid: int) -> bool:
    ok = scheduler.cancel(jid)
    if ok:
        journal.add("power", f"cancelled scheduled job #{jid}")
    return ok


def cancel_all() -> int:
    n = scheduler.cancel_kind("power")
    if n:
        journal.add("power", f"cancelled {n} scheduled power job(s)")
    return n


def _job_due(job: dict) -> None:
    p = job["payload"]
    action = p["action"]
    if job.get("late", 0) > 120:
        tg.notify(t("powerctl.missed_scheduled_was_due_the", action=LABELS.get(action, action), dt=timeutil.fmt_dt(job['when'])), kind="info")
        return
    do(action, force=bool(p.get("force")), graceful=not p.get("force"), source=p.get("source", "timer"),
       announce=True)


def _job_warn(job: dict) -> None:
    p = job["payload"]
    tg.notify(t("powerctl.in_about_minute", action=LABELS.get(p['action'], p['action'])),
              kind="alert", markup=kb([B(t("common.cancel_it"), f"pw:cx:{job['id']}")]))


scheduler.HANDLERS["power"] = _job_due
scheduler.WARN_HANDLERS["power"] = _job_warn

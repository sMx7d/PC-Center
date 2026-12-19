"""Reminders (stored as scheduler jobs of kind 'reminder')."""
from __future__ import annotations

from . import features, journal, router, scheduler, tg, timeutil
from .router import B, kb
from .i18n import t


def add(text: str, when: float, repeat: int = 0) -> int:
    features.need("extra.reminders")
    jid = scheduler.add_job("reminder", when, {"text": text.strip()[:500]}, repeat=repeat)
    journal.add("reminder", f"set for {timeutil.fmt_dt(when)}: {text[:60]}")
    return jid


def pending() -> list[dict]:
    return scheduler.list_jobs("reminder")


def _fire(job: dict) -> None:
    text = job["payload"].get("text", "")
    late = job.get("late", 0)
    note = t("remind.was_due_the_pc_was", clock=timeutil.fmt_clock(job['when'])) if late > 120 else ""
    tok = router.put_token(text)
    tg.notify(t("remind.reminder", text=tg.esc(text), note=note), kind="reminder",
              markup=kb([B(t("common.done"), "rm:done"), B(t("remind.snooze_min"), f"rm:snooze:{tok}")]))
    journal.add("reminder", f"fired: {text[:60]}")


scheduler.HANDLERS["reminder"] = _fire

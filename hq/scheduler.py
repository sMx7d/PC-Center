"""Persistent one-shot / repeating jobs (scheduled power actions, reminders).

Jobs survive bot restarts (state.json). A single thread sleeps until the next job is due,
so it costs nothing while idle. Stale power jobs (PC was asleep/off) are NOT executed late.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

from . import store
from .logs import log

HANDLERS: dict[str, Callable[[dict], None]] = {}        # kind -> fn(job) when due
WARN_HANDLERS: dict[str, Callable[[dict], None]] = {}   # kind -> fn(job) shortly before

_wake = threading.Event()
_stop = threading.Event()
_thread: threading.Thread | None = None


def add_job(kind: str, when: float, payload: dict | None = None, *, warn_at: float = 0.0,
            repeat: int = 0) -> int:
    def fn(d: dict) -> int:
        jid = d["next_job_id"]
        d["next_job_id"] = jid + 1
        d["jobs"].append({"id": jid, "kind": kind, "when": float(when), "warn_at": float(warn_at),
                          "warned": False, "repeat": int(repeat), "payload": payload or {}})
        return jid
    jid = store.state.mutate(fn)
    _wake.set()
    return jid


def get_job(jid: int) -> dict | None:
    for j in store.state.get("jobs", []):
        if j["id"] == jid:
            return j
    return None


def list_jobs(kind: str | None = None) -> list[dict]:
    jobs = store.state.get("jobs", [])
    jobs = [j for j in jobs if kind is None or j["kind"] == kind]
    return sorted(jobs, key=lambda j: j["when"])


def cancel(jid: int) -> bool:
    def fn(d: dict) -> bool:
        before = len(d["jobs"])
        d["jobs"] = [j for j in d["jobs"] if j["id"] != jid]
        return len(d["jobs"]) != before
    ok = store.state.mutate(fn)
    _wake.set()
    return ok


def cancel_kind(kind: str) -> int:
    def fn(d: dict) -> int:
        before = len(d["jobs"])
        d["jobs"] = [j for j in d["jobs"] if j["kind"] != kind]
        return before - len(d["jobs"])
    n = store.state.mutate(fn)
    _wake.set()
    return n


def _mark_warned(jid: int) -> None:
    def fn(d: dict) -> None:
        for j in d["jobs"]:
            if j["id"] == jid:
                j["warned"] = True
    store.state.mutate(fn)


def _pop_due(now: float) -> list[dict]:
    def fn(d: dict) -> list[dict]:
        due, keep = [], []
        for j in d["jobs"]:
            if j["when"] <= now:
                due.append(dict(j, late=now - j["when"]))
                if j.get("repeat", 0) > 0:
                    nxt = j["when"] + j["repeat"]
                    while nxt <= now:
                        nxt += j["repeat"]
                    if j.get("warn_at", 0) > 0:
                        lead = j["when"] - j["warn_at"]
                        j["warn_at"] = nxt - lead
                    j["when"], j["warned"] = nxt, False
                    keep.append(j)
            else:
                keep.append(j)
        d["jobs"] = keep
        return due
    return store.state.mutate(fn)


def _loop() -> None:
    while not _stop.is_set():
        try:
            now = time.time()
            for j in store.state.get("jobs", []):
                if not j.get("warned") and j.get("warn_at") and j["warn_at"] <= now < j["when"]:
                    _mark_warned(j["id"])
                    _call(WARN_HANDLERS.get(j["kind"]), j)
            for j in _pop_due(now):
                _call(HANDLERS.get(j["kind"]), j)

            times = []
            for j in store.state.get("jobs", []):
                times.append(j["when"])
                if j.get("warn_at") and not j.get("warned"):
                    times.append(j["warn_at"])
            timeout = 30.0 if not times else max(0.5, min(30.0, min(times) - time.time()))
            _wake.wait(timeout)
            _wake.clear()
        except Exception:
            log.exception("scheduler loop error - retrying in 2 s")
            _stop.wait(2.0)


def _call(fn, job: dict) -> None:
    if fn is None:
        log.warning("no handler for job kind %s", job.get("kind"))
        return
    try:
        fn(job)
    except Exception:
        log.exception("job handler failed: %s", job)


def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="hq-scheduler", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
    _wake.set()

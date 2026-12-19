"""Event journal: what happened on the PC (feeds the daily report and AI summary)."""
from __future__ import annotations

import json
import threading
import time
from collections import deque

from . import config, timeutil

_FILE = config.DATA_DIR / "journal.jsonl"
_lock = threading.Lock()
_items: deque = deque(maxlen=1500)

# running peaks since the last report
metrics: dict = {"cpu_peak": 0.0, "ram_peak": 0.0, "since": time.time()}


def _load() -> None:
    try:
        cutoff = time.time() - 48 * 3600
        keep = []
        for line in _FILE.read_text(encoding="utf-8").splitlines():
            try:
                it = json.loads(line)
            except Exception:
                continue
            if it.get("t", 0) >= cutoff:
                keep.append(it)
        keep = keep[-1500:]
        _items.extend(keep)
        _FILE.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in keep), encoding="utf-8")
    except FileNotFoundError:
        pass
    except Exception:
        pass


_load()


def add(kind: str, text: str) -> None:
    item = {"t": time.time(), "k": kind, "m": text}
    with _lock:
        _items.append(item)
        try:
            with open(_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")
        except Exception:
            pass


def peak(name: str, value: float) -> None:
    with _lock:
        if value > metrics.get(name, 0.0):
            metrics[name] = value


def reset_metrics() -> None:
    with _lock:
        metrics.update({"cpu_peak": 0.0, "ram_peak": 0.0, "since": time.time()})


def get_metrics() -> dict:
    with _lock:
        return dict(metrics)


def since(hours: float) -> list[dict]:
    cutoff = time.time() - hours * 3600
    with _lock:
        return [i for i in _items if i["t"] >= cutoff]


def as_text(hours: float = 24, limit: int = 80) -> str:
    items = since(hours)[-limit:]
    if not items:
        return "(no events recorded)"
    return "\n".join(f"{timeutil.fmt_clock(i['t'])[:5]} [{i['k']}] {i['m']}" for i in items)

"""Thread-safe JSON stores.

settings.json  - everything editable from the Admin panel (backed up / restored)
state.json     - runtime state (scheduled jobs, heartbeat, AI memory)
"""
from __future__ import annotations

import copy
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import config


def _merge(base: dict, over: Any) -> dict:
    if not isinstance(over, dict):
        return base
    for k, v in over.items():
        if k in base and isinstance(base[k], dict) and isinstance(v, dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


class Store:
    def __init__(self, path: Path, defaults: dict):
        self.path = Path(path)
        self._defaults = defaults
        self._lock = threading.RLock()
        self._data = self._load()

    # ── persistence ─────────────────────────────────────────────────────────
    def _load(self) -> dict:
        data: Any = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
        except Exception:
            try:  # keep the broken file for inspection, start clean
                self.path.rename(self.path.with_suffix(f".corrupt-{int(time.time())}"))
            except Exception:
                pass
        return _merge(copy.deepcopy(self._defaults), data)

    def save(self) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
            for attempt in range(5):
                try:
                    os.replace(tmp, self.path)
                    return
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.05 * (attempt + 1))

    # ── access ──────────────────────────────────────────────────────────────
    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            cur: Any = self._data
            for part in key.split("."):
                if isinstance(cur, dict) and part in cur:
                    cur = cur[part]
                else:
                    return default
            return copy.deepcopy(cur)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            cur = self._data
            parts = key.split(".")
            for part in parts[:-1]:
                if not isinstance(cur.get(part), dict):
                    cur[part] = {}
                cur = cur[part]
            cur[parts[-1]] = copy.deepcopy(value)
            self.save()

    def mutate(self, fn: Callable[[dict], Any]) -> Any:
        """Run fn(data) under the lock, then save.  Returns fn's result."""
        with self._lock:
            result = fn(self._data)
            self.save()
            return result

    def snapshot(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._data)

    def replace(self, data: dict) -> None:
        with self._lock:
            self._data = _merge(copy.deepcopy(self._defaults), data)
            self.save()


DEFAULT_APPS: list = []        # your app list starts empty: add apps from Apps & Watcher

SETTINGS_DEFAULTS: dict = {
    "language": "auto", "language_last": "", "language_offered": [], "onboarded": False,
    "alerts": {
        "mute": False, "mute_until": 0,
        "quiet_enabled": False, "quiet_start": "23:00", "quiet_end": "08:00",
    },
    "disabled_features": [],
    "apps": DEFAULT_APPS,
    "autokill_paused_until": 0,
    "thresholds": {"cpu": 90, "ram": 90, "disk": 90, "sustain_sec": 60, "cooldown_min": 15, "uptime_days": 7},
    "intervals": {"watch_sec": 3},
    "report": {"enabled": False, "mode": "daily", "time": "21:00", "every_hours": 6, "ai_summary": True, "last_ts": 0},
    "ai": {"enabled": True, "confirm": True, "chat_only": False, "shell": False, "memory_turns": 10},
    "power": {"timer_force": False},
    "launch": {"as_user": False},
    "screenshot": {"as_file": False},
    "paths": {"download_dir": "", "upload_dir": "", "search_roots": []},
}

STATE_DEFAULTS: dict = {
    "jobs": [],
    "next_job_id": 1,
    "heartbeat": {"alive": 0, "clean": True},
    "last_power": {"action": "", "ts": 0, "source": ""},
    "ai_memory": [],
}

settings = Store(config.DATA_DIR / "settings.json", SETTINGS_DEFAULTS)
state = Store(config.DATA_DIR / "state.json", STATE_DEFAULTS)

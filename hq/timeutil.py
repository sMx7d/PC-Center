"""Time helpers: local clock, durations, and a forgiving "when" parser."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, tzinfo

from . import config
from .i18n import t

_tz: tzinfo | None = None
_tz_loaded = False


def _get_tz() -> tzinfo | None:
    global _tz, _tz_loaded
    if not _tz_loaded:
        _tz_loaded = True
        if config.TIMEZONE:
            try:
                from zoneinfo import ZoneInfo
                _tz = ZoneInfo(config.TIMEZONE)
            except Exception:
                _tz = None
    return _tz


def now() -> datetime:
    tz = _get_tz()
    return datetime.now(tz) if tz else datetime.now().astimezone()


def from_ts(ts: float) -> datetime:
    tz = _get_tz()
    return datetime.fromtimestamp(ts, tz) if tz else datetime.fromtimestamp(ts).astimezone()


def fmt_clock(ts: float) -> str:
    return from_ts(ts).strftime("%H:%M:%S")


def fmt_dt(ts: float) -> str:
    return from_ts(ts).strftime("%Y-%m-%d %H:%M")


def fmt_stamp() -> str:
    return now().strftime("%Y-%m-%d · %H:%M:%S")


def fmt_duration(sec: float) -> str:
    sec = int(max(0, sec))
    d, r = divmod(sec, 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    if d:
        return f"{d}d {h}h {m:02d}m"
    if h:
        return f"{h}h {m:02d}m"
    if m:
        return f"{m}m {s:02d}s"
    return f"{s}s"


def hm_to_minutes(text: str) -> int:
    h, m = text.strip().split(":")
    h, m = int(h), int(m)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(t("timeutil.err_hhmm"))
    return h * 60 + m


# ── "when" parsing ──────────────────────────────────────────────────────────
_UNIT = {"d": 86400, "h": 3600, "m": 60, "s": 1}
_REL = re.compile(
    r"(\d+(?:\.\d+)?)\s*(days?|hours?|hrs?|minutes?|mins?|seconds?|secs?|d|h|m|s)(?![A-Za-z])", re.I)
_CLOCK = re.compile(r"(?:at\s+)?(tomorrow\s+)?(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?(?![\d:A-Za-z])", re.I)
_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})\s+(\d{1,2}):(\d{2})")


def parse_when_prefix(text: str) -> tuple[float, str]:
    """Parse a time at the START of text. Returns (epoch_seconds, remaining_text).

    Accepts: "30m", "1h30m", "in 2 hours", "18:30", "6pm", "tomorrow 09:00",
             "2026-11-02 08:00".
    """
    s = text.strip()
    if not s:
        raise ValueError(t("timeutil.err_empty"))
    cur = now()

    m = _DATE.match(s)
    if m:
        y, mo, d, h, mi = (int(x) for x in m.groups())
        tz = _get_tz()
        target = datetime(y, mo, d, h, mi, tzinfo=tz) if tz else datetime(y, mo, d, h, mi).astimezone()
        return target.timestamp(), s[m.end():].strip()

    pos = 3 if s.lower().startswith("in ") else 0
    total, found = 0.0, False
    while True:
        m = _REL.match(s, pos)
        if not m:
            break
        total += float(m.group(1)) * _UNIT[m.group(2)[0].lower()]
        found = True
        pos = m.end()
        while pos < len(s):
            if s[pos] in " ,&":
                pos += 1
            elif re.match(r"and(?=\s)", s[pos:], re.I):
                pos += 3
            else:
                break
    if found:
        return cur.timestamp() + total, s[pos:].strip()

    m = _CLOCK.match(s)
    if m:
        tomorrow, h, mi, ap = m.group(1), int(m.group(2)), m.group(3), m.group(4)
        if mi is None and not ap:
            raise ValueError(t("timeutil.err_unclear"))
        mi = int(mi or 0)
        if ap:
            ap = ap.lower()
            if not 1 <= h <= 12:
                raise ValueError(t("timeutil.err_hour12"))
            h = (h % 12) + (12 if ap == "pm" else 0)
        if not (0 <= h < 24 and 0 <= mi < 60):
            raise ValueError(t("timeutil.err_clock"))
        target = cur.replace(hour=h, minute=mi, second=0, microsecond=0)
        if tomorrow:
            target += timedelta(days=1)
        elif target <= cur:
            target += timedelta(days=1)
        return target.timestamp(), s[m.end():].strip()

    raise ValueError(t("timeutil.err_hint"))


def parse_when(text: str) -> float:
    ts, rest = parse_when_prefix(text)
    if rest:
        raise ValueError(t("timeutil.err_extra", rest=repr(rest)))
    return ts

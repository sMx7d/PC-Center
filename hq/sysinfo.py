"""Read-only system information: stats, processes, disks, "needs attention", speedtest."""
from __future__ import annotations

import getpass
import os
import socket
import threading
import time

import psutil

from . import store, timeutil, winapi
from .tg import esc
from .i18n import t

_attn_cache: dict = {"t": 0.0, "v": []}
_cpu_lock = threading.Lock()
_cpu_cache: dict = {"t": 0.0, "v": 0.0}


def cpu_percent(interval: float = 0.0) -> float:
    """Serialized CPU% reader so concurrent monitors/menus/reports don't reset each other's baseline."""
    with _cpu_lock:
        now = time.time()
        if interval > 0:
            val = float(psutil.cpu_percent(interval=interval))
            _cpu_cache["t"], _cpu_cache["v"] = time.time(), val
            return val
        if _cpu_cache["t"] > 0 and now - _cpu_cache["t"] < 2.0:
            return float(_cpu_cache["v"])
        val = float(psutil.cpu_percent(None))
        _cpu_cache["t"], _cpu_cache["v"] = now, val
        return val


def bar(percent: float, width: int = 10) -> str:
    filled = max(0, min(width, round(percent / 100 * width)))
    return "▰" * filled + "▱" * (width - filled)


def gb(n: float) -> str:
    return f"{n / 1024 ** 3:.1f}"


def uptime() -> float:
    return time.time() - psutil.boot_time()


def bot_rss_mb() -> float:
    try:
        return psutil.Process().memory_info().rss / 1024 ** 2
    except Exception:
        return 0.0


def running_names() -> set[str]:
    """Lower-cased names of all running processes."""
    names = set()
    for p in psutil.process_iter(["name"]):
        n = p.info.get("name")
        if n:
            names.add(n.lower())
    return names


def disks() -> list[dict]:
    out = []
    for p in psutil.disk_partitions(all=False):
        if "cdrom" in p.opts.lower() or not p.fstype:
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
        except Exception:
            continue
        out.append({"mount": p.mountpoint.rstrip("\\/") or p.mountpoint, "total": u.total, "used": u.used,
                    "free": u.free, "percent": u.percent, "fstype": p.fstype})
    return out


def _user() -> str:
    try:
        return getpass.getuser()
    except Exception:
        return "?"


def info_text() -> str:
    cpu = cpu_percent(interval=0.3)
    vm = psutil.virtual_memory()
    try:
        freq = psutil.cpu_freq()
    except Exception:
        freq = None
    up = uptime()
    lines = [f"🖥 <b>{esc(socket.gethostname())}</b> · {esc(_user())}", ""]
    lines.append(t("sysinfo.cpu", cpu=cpu, bar=bar(cpu)) + (t("sysinfo.ghz", value=freq.current / 1000) if freq else ""))
    lines.append(t("sysinfo.ram_gb", percent=vm.percent, bar=bar(vm.percent), gb=gb(vm.used), gb2=gb(vm.total)))
    for d in disks():
        lines.append(t("sysinfo.gb_free", mount=esc(d['mount']), percent=d['percent'], bar=bar(d['percent']), gb=gb(d['free'])))
    boot = timeutil.from_ts(psutil.boot_time()).strftime("%a %H:%M")
    lines.append("")
    lines.append(t("sysinfo.uptime_since", duration=timeutil.fmt_duration(up), boot=boot))
    lines.append(t("sysinfo.processes", pids=len(psutil.pids())))
    lines.append(t("sysinfo.bot_using_mb", bot_rss_mb=bot_rss_mb()))
    return "\n".join(lines)


def info_dict() -> dict:
    """Compact machine-readable snapshot (used by the AI)."""
    vm = psutil.virtual_memory()
    return {
        "host": socket.gethostname(), "user": _user(),
        "cpu_percent": cpu_percent(interval=0.3),
        "ram_percent": vm.percent, "ram_used_gb": round(vm.used / 1024 ** 3, 1),
        "ram_total_gb": round(vm.total / 1024 ** 3, 1),
        "disks": [{"drive": d["mount"], "percent": d["percent"], "free_gb": round(d["free"] / 1024 ** 3, 1)}
                  for d in disks()],
        "uptime": timeutil.fmt_duration(uptime()), "processes": len(psutil.pids()),
    }


# ── processes ───────────────────────────────────────────────────────────────
def top_processes(by: str = "ram", n: int = 10) -> list[dict]:
    """Processes grouped by name (Chrome = one line), sorted by RAM or CPU."""
    procs = list(psutil.process_iter(["pid", "name", "memory_info"]))
    ncpu = psutil.cpu_count() or 1
    if by == "cpu":
        for p in procs:
            try:
                p.cpu_percent(None)
            except Exception:
                pass
        time.sleep(1.0)
    agg: dict[str, dict] = {}
    for p in procs:
        try:
            name = p.info.get("name") or "?"
            if name == "System Idle Process" or p.info.get("pid") == 0:
                continue
            mi = p.info.get("memory_info")
            mem = mi.rss if mi else 0
            cpu = (p.cpu_percent(None) / ncpu) if by == "cpu" else 0.0
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        a = agg.setdefault(name, {"name": name, "count": 0, "mem": 0, "cpu": 0.0})
        a["count"] += 1
        a["mem"] += mem
        a["cpu"] += cpu
    key = "cpu" if by == "cpu" else "mem"
    return sorted(agg.values(), key=lambda a: a[key], reverse=True)[:n]


def process_facts(name: str) -> dict:
    """Facts about the first few processes with this name (for 'explain this process')."""
    want = name.lower().strip()
    if not want.endswith(".exe") and "." not in want:
        want += ".exe"
    found = []
    for p in psutil.process_iter(["pid", "name", "exe", "cmdline", "username", "create_time", "memory_info", "ppid"]):
        if (p.info.get("name") or "").lower() != want:
            continue
        i = p.info
        parent = ""
        try:
            parent = psutil.Process(i["ppid"]).name()
        except Exception:
            pass
        found.append({
            "pid": i["pid"], "exe": i.get("exe"), "cmdline": " ".join(i.get("cmdline") or [])[:300],
            "user": i.get("username"), "parent": parent,
            "started": timeutil.fmt_dt(i["create_time"]) if i.get("create_time") else None,
            "ram_mb": round((i["memory_info"].rss if i.get("memory_info") else 0) / 1024 ** 2, 1),
        })
        if len(found) >= 3:
            break
    return {"name": name, "instances": found, "running": bool(found)}


def active_window_text() -> str:
    fg = winapi.foreground()
    if not fg:
        return t("sysinfo.no_active_window_pc_locked")
    exe = ""
    try:
        exe = psutil.Process(fg["pid"]).name()
    except Exception:
        pass
    title = fg["title"] or t("sysinfo.no_title")
    return t("sysinfo.active_window_pid", title=esc(title), exe=esc(exe), pid=fg['pid'])


# ── internet / reboot checks ────────────────────────────────────────────────
def internet_ok(timeout: float = 2.5) -> bool:
    for host in ("1.1.1.1", "8.8.8.8", "9.9.9.9"):
        try:
            with socket.create_connection((host, 443), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def pending_reboot() -> bool:
    try:
        import winreg
    except ImportError:
        return False
    keys = (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending",
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired")
    for path in keys:
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path))
            return True
        except OSError:
            continue
    return False


# ── needs attention ─────────────────────────────────────────────────────────
def attention(check_net: bool = True) -> list[tuple[str, str]]:
    """List of (level, text); level is 'crit' | 'warn' | 'info'. Empty = all good."""
    th = store.settings.get("thresholds") or {}
    out: list[tuple[str, str]] = []
    for d in disks():
        if d["percent"] >= 97:
            out.append(("crit", t("sysinfo.drive_is_almost_full_gb", mount=esc(d['mount']), percent=d['percent'], gb=gb(d['free']))))
        elif d["percent"] >= th.get("disk", 90):
            out.append(("warn", t("sysinfo.drive_is_full_gb_free", mount=esc(d['mount']), percent=d['percent'], gb=gb(d['free']))))
    vm = psutil.virtual_memory()
    if vm.percent >= th.get("ram", 90):
        out.append(("warn", t("sysinfo.ram_is_at", percent=vm.percent)))
    cpu = cpu_percent()
    if cpu >= th.get("cpu", 90):
        out.append(("warn", t("sysinfo.cpu_is_at", cpu=cpu)))
    days = uptime() / 86400
    if days >= th.get("uptime_days", 7):
        out.append(("info", t("sysinfo.up_for_days_a_restart", days=days)))
    if pending_reboot():
        out.append(("warn", t("sysinfo.windows_is_waiting_for_a")))
    if winapi.safe_boot_mode():
        out.append(("crit", t("sysinfo.windows_is_running_in_safe")))
    if winapi.IS_WIN and not winapi.is_admin():
        out.append(("info", t("sysinfo.bot_is_not_running_as")))
    if bot_rss_mb() > 300:
        out.append(("info", t("sysinfo.bot_is_using_mb_consider", bot_rss_mb=bot_rss_mb())))
    if check_net and not internet_ok():
        out.append(("crit", t("sysinfo.internet_looks_unreachable_from_th")))
    return out


def attention_count_cached() -> int:
    if time.time() - _attn_cache["t"] > 30:
        try:
            _attn_cache["v"] = [a for a in attention(check_net=False) if a[0] != "info"]
        except Exception:
            _attn_cache["v"] = []
        _attn_cache["t"] = time.time()
    return len(_attn_cache["v"])


# ── speedtest (Cloudflare, no extra packages) ───────────────────────────────
def speedtest() -> dict:
    import urllib.request
    host = "speed.cloudflare.com"
    ua = {"User-Agent": "Mozilla/5.0 PCHeadquarters"}

    pings = []
    for _ in range(5):
        started = time.perf_counter()
        try:
            with socket.create_connection((host, 443), timeout=4):
                pings.append((time.perf_counter() - started) * 1000)
        except OSError:
            pass
    if not pings:
        raise RuntimeError("Could not reach speed.cloudflare.com")

    def run_threads(worker, n=4):
        results = [0] * n
        threads = [threading.Thread(target=worker, args=(results, i)) for i in range(n)]
        t0 = time.perf_counter()
        for th in threads:
            th.start()
        for th in threads:
            th.join(60)
        return sum(results), max(time.perf_counter() - t0, 0.001)

    def down(results, i):
        try:
            req = urllib.request.Request(f"https://{host}/__down?bytes=30000000", headers=ua)
            with urllib.request.urlopen(req, timeout=30) as r:
                while True:
                    chunk = r.read(262144)
                    if not chunk:
                        break
                    results[i] += len(chunk)
        except Exception:
            pass

    payload = os.urandom(8 * 1024 * 1024)

    def up(results, i):
        try:
            req = urllib.request.Request(f"https://{host}/__up", data=payload, method="POST",
                                         headers={**ua, "Content-Type": "application/octet-stream"})
            with urllib.request.urlopen(req, timeout=30) as r:
                r.read()
            results[i] = len(payload)
        except Exception:
            pass

    d_bytes, d_time = run_threads(down)
    u_bytes, u_time = run_threads(up)
    return {"ping_ms": min(pings), "down_mbps": d_bytes * 8 / 1e6 / d_time, "up_mbps": u_bytes * 8 / 1e6 / u_time}

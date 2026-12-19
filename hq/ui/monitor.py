"""📊 Monitor menu: info, top processes, disks, active window, speedtest, needs-attention."""
from __future__ import annotations

from .. import control, features, router, sysinfo, tg, timeutil
from ..router import B, B_if, action, back, bg, kb
from ..i18n import t


@action("mo", "menu")
def _menu(ctx):
    n = sysinfo.attention_count_cached()
    ctx.show(t("monitor.monitor"), kb(
        [B_if("mon.info", t("monitor.system_info"), "mo:info"), B_if("mon.top", t("common.top_processes"), "mo:top:ram")],
        [B_if("mon.disks", t("monitor.disks"), "mo:disks"), B_if("mon.window", t("monitor.active_window"), "mo:win")],
        [B_if("mon.speedtest", t("monitor.speedtest"), "mo:speed"), B_if("mon.attention", t("monitor.needs_attention", value=f' ({n})' if n else ''), "mo:attn")],
        back()))


@action("mo", "info")
def _info(ctx):
    features.need("mon.info")
    ctx.show(sysinfo.info_text(), kb([B(t("common.refresh"), "mo:info")], [B(t("common.top_processes"), "mo:top:ram"), B(t("monitor.disks"), "mo:disks")], back("mo:menu")))


@action("mo", "disks")
def _disks(ctx):
    features.need("mon.disks")
    lines = [t("monitor.disks_2"), ""]
    for d in sysinfo.disks():
        lines.append(t("monitor.used_gb_free_gb_total", mount=tg.esc(d['mount']), fstype=d['fstype'], percent=d['percent'], bar=sysinfo.bar(d['percent']), used=sysinfo.gb(d['used']), free=sysinfo.gb(d['free']), total=sysinfo.gb(d['total'])))
    ctx.show("\n".join(lines), kb([B(t("common.refresh"), "mo:disks")], back("mo:menu")))


@action("mo", "win")
def _win(ctx):
    features.need("mon.window")
    ctx.show(sysinfo.active_window_text(), kb([B(t("common.refresh"), "mo:win")], back("mo:menu")))


@action("mo", "top")
def _top(ctx):
    features.need("mon.top")
    by = ctx.arg(0, "ram")
    ctx.answer(t("monitor.measuring") if by == "cpu" else None)

    def job():
        top = sysinfo.top_processes(by, 10)
        lines = [t("monitor.top_processes_by", value='CPU' if by == 'cpu' else 'RAM'), ""]
        rows = []
        for i, p in enumerate(top, 1):
            val = f"{p['cpu']:.1f}%" if by == "cpu" else t("common.mb", value=p['mem'] / 1024 ** 2)
            inst = f" ×{p['count']}" if p["count"] > 1 else ""
            lines.append(f"{i}. <b>{tg.esc(p['name'])}</b>{inst} — {val}")
            if i <= 6:
                rows.append(B(f"☠️ {p['name'][:22]}", f"mo:kill:{router.put_token(p['name'])}"))
        pairs = [rows[i:i + 2] for i in range(0, len(rows), 2)]
        ctx.show("\n".join(lines), kb(
            [B(t("monitor.by_ram"), "mo:top:ram"), B(t("monitor.by_cpu"), "mo:top:cpu")], *pairs, [B(t("common.refresh"), f"mo:top:{by}")], back("mo:menu")))
    bg(job)


@action("mo", "kill")
def _kill(ctx):
    features.need("rc.kill")
    name = router.get_token(ctx.arg(0)) or ""
    ctx.show(t("monitor.kill_and_its_child_processes", name=tg.esc(name)),
             kb([B(t("monitor.kill"), f"mo:killgo:{ctx.arg(0)}"), B(t("common.cancel"), "mo:top:ram")]))


@action("mo", "killgo")
def _killgo(ctx):
    features.need("rc.kill")
    name = router.get_token(ctx.arg(0)) or ""
    res = control.kill(name)
    msg = (t("monitor.killed_process_es", name=tg.esc(name), killed=res['killed'], stamp=timeutil.fmt_stamp()) if res.get("ok")
           else f"❌ {tg.esc(res.get('error', 'failed'))}")
    ctx.show(msg, kb([B(t("common.top_processes"), "mo:top:ram")], back("mo:menu")))


@action("mo", "speed")
def _speed(ctx):
    features.need("mon.speedtest")
    ctx.show(t("monitor.running_speedtest_about_seconds_us"))

    def job():
        try:
            r = sysinfo.speedtest()
            text = (t("monitor.speedtest_mbps_mbps_ping_ms", down_mbps=r['down_mbps'], up_mbps=r['up_mbps'], ping_ms=r['ping_ms']))
        except Exception as e:
            text = t("monitor.speedtest_failed", e=tg.esc(str(e))[:200])
        ctx.show(text, kb([B(t("monitor.again"), "mo:speed")], back("mo:menu")))
    bg(job)


@action("mo", "attn")
def _attn(ctx):
    features.need("mon.attention")
    ctx.answer(t("monitor.checking"))

    def job():
        items = sysinfo.attention(check_net=True)
        if not items:
            text = t("monitor.everything_looks_good_no_full")
        else:
            icon = {"crit": "🔴", "warn": "🟠", "info": "🔵"}
            text = t("monitor.needs_attention_2") + "\n".join(f"{icon[l]} {txt}" for l, txt in items)
        ctx.show(text, kb([B(t("monitor.re_check"), "mo:attn"), B(t("common.top_processes"), "mo:top:ram")], back()))
    bg(job)

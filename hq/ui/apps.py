"""👁 Apps & Watcher: YOUR app list.

The list starts empty. Add the apps you care about (from the installed-apps catalog, from what is running now, or by
typing a process name) and for each one choose: 🔔 alert when it starts/stops, 🔪 auto-close the moment it starts,
launch / kill / close it, rename it, reorder it. The same list feeds the quick-launch buttons in Remote.
"""
from __future__ import annotations

import time

from .. import appcatalog, control, features, router, store, sysinfo, tg, timeutil, winapi
from ..router import B, action, ask, back, kb
from ..i18n import t

# apps people commonly want - offered as one-tap suggestions (only the ones installed here are shown)
SUGGESTIONS = ("Google Chrome", "Brave", "Firefox", "Microsoft Edge", "Steam", "Discord", "Spotify", "WhatsApp",
               "Telegram", "VLC media player", "OBS Studio", "Epic Games Launcher", "Visual Studio Code")
CAT_PAGE = 10


def _apps() -> list[dict]:
    return store.settings.get("apps") or []


def _get(i: int) -> dict | None:
    apps = _apps()
    return apps[i] if 0 <= i < len(apps) else None


def _index_of(entry: dict) -> int | None:
    """Position in YOUR list of a catalog entry (matched by process name, else by name)."""
    for i, a in enumerate(_apps()):
        if (entry.get("exe") and a["exe"].lower() == entry["exe"].lower()) or a["label"].lower() == entry["name"].lower():
            return i
    return None


def _status_line(a: dict, names: set[str]) -> str:
    return t("apps.running") if a["exe"].lower() in names else t("apps.not_running")


# ═══ main screen ════════════════════════════════════════════════════════════
def _suggestions() -> list[dict]:
    out = []
    for name in SUGGESTIONS:
        entry = appcatalog.find_by_name(name)
        if entry and _index_of(entry) is None:
            out.append(entry)
        if len(out) >= 6:
            break
    return out


def _menu_view():
    apps, names = _apps(), sysinfo.running_names()
    paused = float(store.settings.get("autokill_paused_until", 0) or 0)
    if not apps:
        text = (t("apps.apps_watcher_your_app_list"))
        sug = [B(f"⭐ {e['name'][:26]}", f"wt:addc:{router.put_token(e['name'])}:m:0") for e in _suggestions()]
        rows = [sug[i:i + 2] for i in range(0, len(sug), 2)]
        rows += [[B(t("apps.pick_from_installed_apps"), "wt:cat:0:0")], [B(t("apps.pick_from_running_apps"), "wt:addrun")],
                 [B(t("apps.type_a_process_name"), "wt:addtype")], back()]
        return text, kb(*rows)
    btns = []
    for i, a in enumerate(apps):
        flags = ("🔔" if a.get("watch") else "") + ("🔪" if a.get("autokill") else "")
        btns.append(B(f"{'🟢' if a['exe'].lower() in names else '⚪'} {a['label']} {flags}".strip(), f"wt:app:{i}"))
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    rows.append([B(t("apps.add_apps"), "wt:add")])
    if paused > time.time():
        rows.append([B(t("apps.resume_auto_close_paused_until", clock=timeutil.fmt_clock(paused)[:5]), "wt:resume")])
    elif any(a.get("autokill") for a in apps):
        rows.append([B(t("common.pause_auto_close_min"), "wt:pause:30")])
    rows.append(back())
    return (t("apps.apps_watcher") + t("apps.app_s_alert_on_start", apps=len(apps))), kb(*rows)


@action("wt", "menu")
def _menu(ctx):
    ctx.show(*_menu_view())


# ═══ one app ════════════════════════════════════════════════════════════════
def _app_view(i: int):
    a = _get(i)
    if a is None:
        return t("apps.that_app_is_no_longer"), kb(back("wt:menu"))
    names = sysinfo.running_names()
    how = tg.esc(appcatalog.resolve_launch(a))
    text = (t("apps.process_launch", label=tg.esc(a['label']), status_line=_status_line(a, names), exe=tg.esc(a['exe']), how=how) + ("" if a.get("path") else t("apps.from_the_installed_apps_list")))
    n = len(_apps())
    move = []
    if i > 0:
        move.append(B(t("apps.up"), f"wt:mv:{i}:-1"))
    if i < n - 1:
        move.append(B(t("apps.down"), f"wt:mv:{i}:1"))
    return text, kb(
        [B(t("apps.launch"), f"wt:launch:{i}"), B(t("apps.kill"), f"wt:kill:{i}"), B(t("apps.close"), f"wt:close:{i}")],
        [B(t("apps.alerts", value=t("apps.on") if a.get('watch') else t("apps.off")), f"wt:nt:{i}")],
        [B(t("apps.auto_close", value=t("apps.on") if a.get('autokill') else t("apps.off")), f"wt:ak:{i}")],
        [B(t("apps.rename"), f"wt:ren:{i}"), B(t("apps.launch_path"), f"wt:path:{i}")],
        move,
        [B(t("apps.remove_from_my_list"), f"wt:rm:{i}")],
        [B(t("common.refresh"), f"wt:app:{i}")], back("wt:menu"))


@action("wt", "app")
def _app(ctx):
    ctx.show(*_app_view(int(ctx.arg(0))))


@action("wt", "launch")
def _launch(ctx):
    features.need("rc.open")
    i = int(ctx.arg(0))
    a = _get(i)
    if a:
        try:
            control.launch(appcatalog.resolve_launch(a))
            ctx.answer(t("common.launching", label=a['label']))
        except Exception as e:
            ctx.answer(t("apps.couldn_t_launch_set_a"), alert=True)
            tg.send(t("apps.launch_failed_set_the_full", e=tg.esc(str(e))[:200]))
    ctx.show(*_app_view(i))


@action("wt", "kill")
def _kill(ctx):
    features.need("rc.kill")
    i = int(ctx.arg(0))
    a = _get(i)
    if a:
        res = control.kill(a["exe"])
        if res.get("ok"):
            ctx.answer(t("apps.killed", label=a['label']))
        else:
            ctx.answer(t("apps.isn_t_running", label=a['label']) if res.get("not_running") else res.get("error", "failed"), alert=True)
    ctx.show(*_app_view(i))


@action("wt", "close")
def _close(ctx):
    features.need("rc.kill")
    i = int(ctx.arg(0))
    a = _get(i)
    if a:
        res = control.close_app(a["exe"], force=False, wait=3)
        ctx.answer(res.get("error") or (t("apps.closed") if not res.get("still_running") else t("apps.still_running_maybe_in_the")),
                   alert=bool(res.get("still_running")))
    ctx.show(*_app_view(i))


def _toggle(ctx, key: str) -> None:
    i = int(ctx.arg(0))

    def fn(d):
        apps = d["apps"]
        if 0 <= i < len(apps):
            apps[i][key] = not apps[i].get(key)
    store.settings.mutate(fn)
    ctx.show(*_app_view(i))


@action("wt", "nt")
def _nt(ctx):
    _toggle(ctx, "watch")


@action("wt", "ak")
def _ak(ctx):
    a = _get(int(ctx.arg(0)))
    if a and not a.get("autokill") and a["exe"].lower() in control.NEVER_AUTOKILL:
        ctx.answer(t("apps.explorer_exe_can_t_be"), alert=True)
        return
    _toggle(ctx, "autokill")


@action("wt", "ren")
def _ren(ctx):
    i = int(ctx.arg(0))

    def got(m):
        name = (m.text or "").strip()[:40]
        if name:
            def fn(d):
                if 0 <= i < len(d["apps"]):
                    d["apps"][i]["label"] = name
            store.settings.mutate(fn)
        tg.send(*_app_view(i))
    ask(t("apps.send_the_new_name_for"), got)


@action("wt", "path")
def _path(ctx):
    i = int(ctx.arg(0))

    def got(m):
        val = (m.text or "").strip().strip('"')

        def fn(d):
            if 0 <= i < len(d["apps"]):
                d["apps"][i]["path"] = "" if val == "-" else val
        store.settings.mutate(fn)
        tg.send(*_app_view(i))
    ask(t("apps.send_the_full_launch_path"), got)


@action("wt", "mv")
def _mv(ctx):
    i, step = int(ctx.arg(0)), int(ctx.arg(1))

    def fn(d):
        apps = d["apps"]
        j = i + step
        if 0 <= i < len(apps) and 0 <= j < len(apps):
            apps[i], apps[j] = apps[j], apps[i]
    store.settings.mutate(fn)
    ctx.show(*_app_view(max(0, min(i + step, len(_apps()) - 1))))


@action("wt", "rm")
def _rm(ctx):
    a = _get(int(ctx.arg(0)))
    ctx.show(t("apps.remove_from_your_list_the", value=tg.esc(a['label']) if a else '?'),
             kb([B(t("apps.remove"), f"wt:rmgo:{ctx.arg(0)}"), B(t("common.cancel"), f"wt:app:{ctx.arg(0)}")]))


@action("wt", "rmgo")
def _rmgo(ctx):
    i = int(ctx.arg(0))
    store.settings.mutate(lambda d: d["apps"].pop(i) if 0 <= i < len(d["apps"]) else None)
    ctx.show(*_menu_view())


# ═══ adding apps ════════════════════════════════════════════════════════════
def _add_app(exe: str, label: str | None = None) -> str:     # the launch path comes from the installed-apps list
    exe = exe.strip().strip('"')
    if not exe:
        return t("apps.empty_name")
    if "." not in exe:
        exe += ".exe"

    def fn(d):
        if any(a["exe"].lower() == exe.lower() for a in d["apps"]):
            return False
        d["apps"].append({"label": label or exe.rsplit(".", 1)[0].title(), "exe": exe, "path": "", "watch": True, "autokill": False})
        return True
    return t("apps.added_alerts_on", exe=tg.esc(exe)) if store.settings.mutate(fn) else t("apps.is_already_in_the_list", exe=tg.esc(exe))


@action("wt", "add")
def _add(ctx):
    ctx.show(t("apps.add_apps_how_do_you"),
             kb([B(t("apps.from_installed_apps"), "wt:cat:0:0")], [B(t("apps.from_running_apps"), "wt:addrun")],
                [B(t("apps.type_a_process_name"), "wt:addtype")], back("wt:menu")))


@action("wt", "addtype")
def _addtype(ctx):
    ask(t("apps.send_the_process_name_e"),
        lambda m: tg.send(_add_app(m.text or ""), kb([B(t("apps.my_apps"), "wt:menu")])))


@action("wt", "addrun")
def _addrun(ctx):
    import psutil
    seen: dict[str, str] = {}
    for w in winapi.app_windows(exclude_pids=control._own_pids()):
        try:
            seen.setdefault(psutil.Process(w["pid"]).name(), w["title"])
        except Exception:
            pass
    known = {a["exe"].lower() for a in _apps()}
    names = [n for n in seen if n.lower() not in known][:20]
    if not names:
        ctx.show(t("apps.no_new_apps_with_open"), kb(back("wt:add")))
        return
    btns = [B(n[:28], f"wt:pick:{router.put_token(n)}") for n in names]
    ctx.show(t("apps.pick_an_app"), kb(*[btns[i:i + 2] for i in range(0, len(btns), 2)], back("wt:add")))


@action("wt", "pick")
def _pick(ctx):
    ctx.show(_add_app(router.get_token(ctx.arg(0)) or ""), kb([B(t("apps.my_apps"), "wt:menu")]))


# ── the installed-apps picker: tap = add ➕ / remove ✅ and stay on the page ──
def _cat_entries(qtok: str) -> list[dict]:
    q = router.get_token(qtok) if qtok and qtok != "0" else ""
    return appcatalog.search(q, 300) if q else appcatalog.apps()


def _cat_view(page: int, qtok: str):
    entries = _cat_entries(qtok)
    if not entries:
        return (t("apps.nothing_here_yet_the_installed")), kb([B(t("common.scan_now"), "rc:refresh")], back("wt:add"))
    pages = max(1, -(-len(entries) // CAT_PAGE))
    page = max(0, min(page, pages - 1))
    chunk = entries[page * CAT_PAGE:(page + 1) * CAT_PAGE]
    rows = [[B(f"{'✅' if _index_of(e) is not None else '➕'} {e['name'][:36]}", f"wt:addc:{router.put_token(e['name'])}:{page}:{qtok}")]
            for e in chunk]
    nav = []
    if page > 0:
        nav.append(B("◀️", f"wt:cat:{page - 1}:{qtok}"))
    nav.append(B(f"{page + 1}/{pages}", "x:noop"))
    if page < pages - 1:
        nav.append(B("▶️", f"wt:cat:{page + 1}:{qtok}"))
    rows += [nav, [B(t("common.search"), "wt:catq"), B(t("common.done"), "wt:menu")]]
    return (t("apps.pick_your_apps_found_tap", entries=len(entries), apps=len(_apps()))), kb(*rows)


@action("wt", "cat")
def _cat(ctx):
    ctx.show(*_cat_view(int(ctx.arg(0, "0")), ctx.arg(1, "0")))


@action("wt", "catq")
def _catq(ctx):
    def got(m):
        q = (m.text or "").strip()
        tg.send(*_cat_view(0, router.put_token(q) if q else "0"))
    ask(t("apps.type_part_of_the_app"), got)


@action("wt", "addc")
def _addc(ctx):
    entry = appcatalog.find_by_name(router.get_token(ctx.arg(0)) or "")
    page, qtok = ctx.arg(1, "0"), ctx.arg(2, "0")
    if not entry:
        ctx.answer(t("apps.that_button_expired"), alert=True)
        return

    def back_to_where():
        if page == "m":
            return _menu_view()
        return _cat_view(int(page or 0), qtok)

    i = _index_of(entry)
    if i is not None:                                    # already in my list → remove
        store.settings.mutate(lambda d: d["apps"].pop(i) if 0 <= i < len(d["apps"]) else None)
        ctx.answer(t("apps.removed", name=entry['name']))
        ctx.show(*back_to_where())
        return
    if entry.get("exe"):
        _add_app(entry["exe"], entry["name"])
        ctx.answer(t("apps.added", name=entry['name']))
        ctx.show(*back_to_where())
        return

    def got(m):
        tg.send(_add_app(m.text or "", entry["name"]))
        tg.send(*back_to_where())
    ask(t("apps.i_found_but_store_apps", name=tg.esc(entry['name'])), got)


# ═══ auto-close pause ═══════════════════════════════════════════════════════
@action("wt", "pause")
def _pause(ctx):
    mins = int(ctx.arg(0, "30"))
    store.settings.set("autokill_paused_until", time.time() + mins * 60)
    ctx.answer(t("apps.auto_close_paused_min", mins=mins))
    _menu(ctx)


@action("wt", "resume")
def _resume(ctx):
    store.settings.set("autokill_paused_until", 0)
    _menu(ctx)

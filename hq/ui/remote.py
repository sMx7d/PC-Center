"""🎮 Remote control: screenshot, mic, volume, media, clipboard, typing, hotkeys, launch, kill, popup, TTS."""
from __future__ import annotations

import os

from telebot import types

import time

from .. import appcatalog, control, features, inputctl, router, store, sysinfo, tg, timeutil, winapi
from ..router import B, B_if, action, ask, back, bg, kb
from ..i18n import t


@action("rc", "menu")
def _menu(ctx):
    ctx.show(t("remote.remote_control"), kb(
        [B_if("rc.screenshot", t("remote.screenshot"), "rc:shot"), B_if("rc.mic", t("remote.record_mic"), "rc:mic")],
        [B_if("rc.volume", t("remote.volume"), "rc:vol"), B_if("rc.media", t("remote.media"), "rc:media")],
        [B_if("rc.clipboard", t("remote.clipboard"), "rc:clip"), B_if("rc.type", t("remote.type_text"), "rc:type")],
        [B_if("rc.keys", t("remote.hotkeys"), "rc:keys"), B_if("rc.open", t("remote.open_launch"), "rc:open")],
        [B_if("rc.kill", t("remote.kill_app"), "rc:kill"), B_if("rc.popup", t("remote.popup"), "rc:popup")],
        [B_if("rc.tts", t("remote.speak"), "rc:say"), B_if("rc.minimize", t("remote.minimize_all"), "rc:minall")],
        [B_if("rc.open", t("remote.windows"), "rc:wins"), B_if("rc.closeall", t("remote.close_all_windows"), "rc:closeall")],
        back()))


def _locked_msg() -> str:
    return t("remote.the_pc_is_locked_this")


# ── screenshot ──────────────────────────────────────────────────────────────
@action("rc", "shot")
def _shot(ctx):
    features.need("rc.screenshot")
    if ctx.args:
        _do_shot(ctx, int(ctx.arg(0)), False)
        return
    mons = control.monitors()
    if len(mons) <= 2:
        _do_shot(ctx, 0, False)
        return
    rows = [[B(t("remote.all_screens"), "rc:shot:0")]]
    for m in mons[1:]:
        rows.append([B(t("remote.screen", idx=m['idx'], w=m['w'], h=m['h']), f"rc:shot:{m['idx']}")])
    ctx.show(t("remote.which_screen"), kb(*rows, back("rc:menu")))


@action("rc", "shotf")
def _shotf(ctx):
    features.need("rc.screenshot")
    _do_shot(ctx, int(ctx.arg(0, "0")), True)


def _do_shot(ctx, idx: int, as_file: bool) -> None:
    ctx.answer(t("remote.capturing"))
    as_file = as_file or bool(store.settings.get("screenshot.as_file"))

    def job():
        try:
            buf = control.screenshot(idx, as_file=as_file)
        except inputctl.ScreenLocked:
            tg.send(_locked_msg())
            return
        caption = f"📸 {timeutil.fmt_stamp()}"
        markup = kb([B(t("remote.again"), f"rc:shot:{idx}"), B(t("remote.full_quality"), f"rc:shotf:{idx}")],
                    [B(t("remote.screens"), "rc:shot"), B(t("common.remote"), "rc:menu")])
        if not as_file and getattr(ctx.call.message, "content_type", "") == "photo":
            try:                                     # swap the photo in place (no chat clutter)
                tg.bot.edit_message_media(types.InputMediaPhoto(buf, caption=caption, parse_mode="HTML"),
                                          ctx.chat_id, ctx.msg_id, reply_markup=markup)
                return
            except Exception:
                buf.seek(0)
        if as_file:
            tg.send_document(buf, caption=caption, markup=markup, name=buf.name)
        else:
            tg.send_photo(buf, caption=caption, markup=markup)
    bg(job)


# ── microphone ──────────────────────────────────────────────────────────────
@action("rc", "mic")
def _mic(ctx):
    features.need("rc.mic")
    if ctx.arg(0):
        secs = int(ctx.arg(0))
        ctx.show(t("remote.recording_s", secs=secs))

        def job():
            path = control.record_mic(secs)
            try:
                with open(path, "rb") as f:
                    tg.send_document(f, caption=t("remote.s", secs=secs, stamp=timeutil.fmt_stamp()), name=os.path.basename(path),
                                     markup=kb([B(t("remote.again_2"), f"rc:mic:{secs}"), B(t("common.remote"), "rc:menu")]))
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass
        bg(job)
        return
    ctx.show(t("remote.record_the_microphone_for_how"),
             kb([B(t("remote.s_2"), "rc:mic:10"), B(t("remote.s_3"), "rc:mic:30"), B(t("remote.min"), "rc:mic:60")],
                [B(t("remote.min_2"), "rc:mic:120"), B(t("remote.min_3"), "rc:mic:300")], back("rc:menu")))


# ── volume ──────────────────────────────────────────────────────────────────
def _vol_view():
    lvl, muted = control.get_volume()
    if lvl is None:
        text = t("remote.volume_level_unknown_install_pycaw")
    else:
        text = t("remote.volume_2", lvl=lvl, bar=sysinfo.bar(lvl)) + (t("remote.muted") if muted else "")
    return text, kb(
        [B(t("remote.mute_unmute"), "rc:vol:mute")],
        [B("−10", "rc:vol:chg:-10"), B("−5", "rc:vol:chg:-5"), B("+5", "rc:vol:chg:5"), B("+10", "rc:vol:chg:10")],
        [B("0", "rc:vol:set:0"), B("25", "rc:vol:set:25"), B("50", "rc:vol:set:50"), B("75", "rc:vol:set:75"), B("100", "rc:vol:set:100")],
        back("rc:menu"))


@action("rc", "vol")
def _vol(ctx):
    features.need("rc.volume")
    op = ctx.arg(0)
    if op == "set":
        control.set_volume(int(ctx.arg(1)))
    elif op == "chg":
        control.change_volume(int(ctx.arg(1)))
    elif op == "mute":
        control.set_mute(None)
    ctx.show(*_vol_view())


# ── media ───────────────────────────────────────────────────────────────────
@action("rc", "media")
def _media(ctx):
    features.need("rc.media")
    key = ctx.arg(0)
    if key:
        control.media(key)
        ctx.answer("✓")
        return
    ctx.show(t("remote.media_keys"), kb(
        [B("⏮", "rc:media:previous"), B("⏯", "rc:media:play_pause"), B("⏭", "rc:media:next"), B("⏹", "rc:media:stop")],
        [B(t("remote.volume"), "rc:vol")], back("rc:menu")))


# ── clipboard ───────────────────────────────────────────────────────────────
@action("rc", "clip")
def _clip(ctx):
    features.need("rc.clipboard")
    ctx.show(t("remote.clipboard_2"), kb([B(t("remote.show_clipboard"), "rc:clipget"), B(t("remote.set_clipboard"), "rc:clipset")], back("rc:menu")))


@action("rc", "clipget")
def _clipget(ctx):
    features.need("rc.clipboard")
    text = control.clip_get()
    if not text.strip():
        ctx.show(t("remote.the_clipboard_is_empty_or"), kb(back("rc:clip")))
    elif len(text) > 3500:
        ctx.show(t("remote.clipboard_is_long_chars_sending", text=len(text)), kb(back("rc:clip")))
        import io
        buf = io.BytesIO(text.encode("utf-8"))
        tg.send_document(buf, caption=t("remote.clipboard_txt"), name="clipboard.txt")
    else:
        ctx.show(t("remote.clipboard_3", text=tg.esc(text)), kb([B(t("common.refresh"), "rc:clipget")], back("rc:clip")))


@action("rc", "clipset")
def _clipset(ctx):
    features.need("rc.clipboard")

    def got(m):
        control.clip_set(m.text or "")
        tg.send(t("remote.clipboard_set"), kb(back("rc:clip")))
    ask(t("remote.send_the_text_to_put"), got)


# ── typing & hotkeys ────────────────────────────────────────────────────────
@action("rc", "type")
def _type(ctx):
    features.need("rc.type")
    if not ctx.arg(0):
        ctx.show(t("remote.type_text_on_the_pc"),
                 kb([B(t("remote.type"), "rc:type:0"), B(t("remote.type_enter"), "rc:type:1")], back("rc:menu")))
        return
    enter = ctx.arg(0) == "1"

    def got(m):
        def job():
            try:
                method = inputctl.type_text(m.text or "", enter=enter)
                tg.send(t("remote.typed_chars", value=len(m.text or ''), value2=t("remote.enter") if enter else '', method=method), kb([B(t("remote.again_3"), f"rc:type:{ctx.arg(0)}"), B(t("common.remote"), "rc:menu")]))
            except inputctl.ScreenLocked:
                tg.send(_locked_msg())
        bg(job)
    ask(t("remote.send_the_text_to_type"), got)


_KEYS = [("Enter", "enter"), ("Esc", "esc"), ("Tab", "tab"), ("Space", "space"), ("⌫", "backspace"), ("Del", "delete"),
         ("↑", "up"), ("↓", "down"), ("←", "left"), ("→", "right"),
         ("Alt+Tab", "alt+tab"), ("Alt+F4", "alt+f4"), ("Win+D", "win+d"), ("Win", "win"),
         ("Ctrl+C", "ctrl+c"), ("Ctrl+V", "ctrl+v"), ("Ctrl+A", "ctrl+a"), ("Ctrl+Z", "ctrl+z"),
         ("Ctrl+W", "ctrl+w"), ("Ctrl+Tab", "ctrl+tab"), ("F5", "f5"), ("F11", "f11"),
         ("Task Mgr", "ctrl+shift+esc"), ("PrtSc", "printscreen")]


@action("rc", "keys")
def _keys(ctx):
    features.need("rc.keys")
    btns = [B(label, f"rc:key:{spec}") for label, spec in _KEYS]
    rows = [btns[i:i + 4] for i in range(0, len(btns), 4)]
    ctx.show(t("remote.hotkeys_2"), kb(*rows, [B(t("remote.custom_combo"), "rc:keyc")], back("rc:menu")))


@action("rc", "key")
def _key(ctx):
    features.need("rc.keys")
    try:
        keys = inputctl.press(ctx.arg(0))
        ctx.answer("+".join(keys) + " ✓")
    except inputctl.ScreenLocked:
        ctx.answer(_locked_msg(), alert=True)
    except ValueError as e:
        ctx.answer(str(e), alert=True)


@action("rc", "keyc")
def _keyc(ctx):
    features.need("rc.keys")

    def got(m):
        try:
            keys = inputctl.press(m.text or "")
            tg.send(t("remote.pressed", keys='+'.join(keys)), kb([B(t("remote.hotkeys"), "rc:keys")]))
        except (ValueError, inputctl.ScreenLocked) as e:
            tg.send(f"❌ {tg.esc(str(e))}", kb([B(t("remote.hotkeys"), "rc:keys")]))
    ask(t("remote.send_a_combo_like_ctrl"), got)


# ── open / launch ───────────────────────────────────────────────────────────
APP_PAGE = 10


def _looks_like_path(text: str) -> bool:
    low = text.strip().lower()
    return any(c in low for c in ("\\", "/", ":")) or low.endswith((".exe", ".lnk", ".bat", ".msc"))


def _launch_entry(entry: dict) -> str | None:
    """Launch a catalog entry; returns an error text or None."""
    try:
        control.launch(entry["launch"])
        return None
    except Exception as e:
        return str(e)[:200]


def _after_launch_markup():
    return kb([B(t("remote.screenshot"), "rc:shot"), B(t("remote.launch_more"), "rc:open")], [B(t("common.remote"), "rc:menu")])


@action("rc", "open")
def _open(ctx):
    features.need("rc.open")
    apps = store.settings.get("apps") or []
    btns = [B(f"▶️ {a['label']}", f"rc:launchapp:{i}") for i, a in enumerate(apps)]
    n = appcatalog.count()
    age = t("remote.updated", dt=timeutil.fmt_dt(appcatalog.updated_at())) if appcatalog.updated_at() else ""
    ctx.show(t("remote.open_launch_installed_apps_known", n=n, age=age),
             kb([B(t("remote.open_a_url"), "rc:openurl"), B(t("remote.launch_by_name"), "rc:launchtype")],
                [B(t("remote.all_apps", n=n), "rc:apps:0"), B(t("remote.search_apps"), "rc:appsearch")],
                *[btns[i:i + 2] for i in range(0, len(btns), 2)],
                [B(t("remote.refresh_list"), "rc:refresh"), B(t("remote.download_list"), "rc:applist")], back("rc:menu")))


@action("rc", "openurl")
def _openurl(ctx):
    features.need("rc.open")

    def got(m):
        url = control.open_url(m.text or "")
        tg.send(t("remote.opened", url=tg.esc(url)), kb([B(t("remote.screenshot"), "rc:shot"), B(t("common.remote"), "rc:menu")]))
    ask(t("remote.send_the_url_to_open"), got)


def _choice_buttons(entries: list[dict]):
    return [[B(e["name"][:40], f"rc:lc:{router.put_token(e['name'])}")] for e in entries]


@action("rc", "launchtype")
def _launchtype(ctx):
    features.need("rc.open")

    def got(m):
        text = (m.text or "").strip()
        if _looks_like_path(text):                         # a path / exe / shell: target → launch as typed
            try:
                control.launch(text)
                tg.send(t("remote.launched", text=tg.esc(text)), _after_launch_markup())
            except Exception as e:
                tg.send(f"❌ <code>{tg.esc(str(e))[:300]}</code>", kb(back("rc:open")))
            return
        entry, cands = appcatalog.best_match(text)
        if entry:
            err = _launch_entry(entry)
            tg.send(f"❌ {tg.esc(err)}" if err else t("remote.launched_2", name=tg.esc(entry['name'])), _after_launch_markup())
        elif cands:
            tg.send(t("remote.which_one_did_you_mean", text=tg.esc(text)), kb(*_choice_buttons(cands[:8]), back("rc:open")))
        else:
            try:                                           # not in the list: try it as a raw command (notepad, calc ...)
                control.launch(text)
                tg.send(t("remote.launched", text=tg.esc(text)), _after_launch_markup())
            except Exception:
                tg.send(t("remote.no_installed_app_matches_try", text=tg.esc(text)), kb([B(t("remote.refresh_list"), "rc:refresh")], back("rc:open")))
    ask(t("remote.send_the_app_name_e"), got)


@action("rc", "appsearch")
def _appsearch(ctx):
    features.need("rc.open")

    def got(m):
        res = appcatalog.search(m.text or "", 10)
        if not res:
            tg.send(t("remote.no_installed_app_matches_that"), kb([B(t("common.search_again"), "rc:appsearch")], back("rc:open")))
        else:
            tg.send(t("remote.match_es_tap_to_launch", res=len(res)), kb(*_choice_buttons(res), [B(t("common.search_again"), "rc:appsearch")], back("rc:open")))
    ask(t("remote.search_installed_apps_by_name"), got)


@action("rc", "apps")
def _apps(ctx):
    features.need("rc.open")
    entries = appcatalog.apps()
    if not entries:
        ctx.show(t("remote.the_app_list_is_empty"),
                 kb([B(t("common.scan_now"), "rc:refresh")], back("rc:open")))
        return
    pages = max(1, -(-len(entries) // APP_PAGE))
    page = max(0, min(int(ctx.arg(0, "0")), pages - 1))
    chunk = entries[page * APP_PAGE:(page + 1) * APP_PAGE]
    nav = []
    if page > 0:
        nav.append(B("◀️", f"rc:apps:{page - 1}"))
    nav.append(B(f"{page + 1}/{pages}", "x:noop"))
    if page < pages - 1:
        nav.append(B("▶️", f"rc:apps:{page + 1}"))
    ctx.show(t("remote.installed_apps_tap_one_to", entries=len(entries)),
             kb(*_choice_buttons(chunk), nav, [B(t("common.search"), "rc:appsearch")], back("rc:open")))


@action("rc", "lc")
def _lc(ctx):
    """Launch a catalog app (token → name)."""
    features.need("rc.open")
    name = router.get_token(ctx.arg(0)) or ""
    entry = appcatalog.find_by_name(name)
    if not entry:
        ctx.answer(t("common.that_button_expired_search_again"), alert=True)
        return
    err = _launch_entry(entry)
    if err:
        ctx.answer(t("remote.couldn_t_launch_it"), alert=True)
        tg.send(f"❌ <b>{tg.esc(name)}</b>: <code>{tg.esc(err)}</code>")
    else:
        ctx.answer(f"🚀 {name}")
        tg.send(t("remote.launched_3", name=tg.esc(name), clock=timeutil.fmt_clock(time.time())), _after_launch_markup())


@action("rc", "refresh")
def _refresh(ctx):
    features.need("rc.open")
    ctx.answer(t("remote.scanning"))

    def job():
        try:
            r = appcatalog.refresh()
            if r.get("busy"):
                tg.send(t("remote.a_scan_is_already_running"))
                return
            extra = t("remote.new", apps=', '.join((tg.esc(n) for n in r['added'][:12]))) if r["added"] else ""
            tg.send(t("remote.found_apps_new_gone_saved", count=r['count'], added=len(r['added']), removed=r['removed'], extra=extra, catalog_json=tg.esc(str(appcatalog.CATALOG_JSON))), kb([B(t("remote.all_apps_2"), "rc:apps:0"), B(t("remote.launch"), "rc:open")]))
        except Exception as e:
            tg.send(t("remote.scan_failed", e=tg.esc(str(e))[:300]))
    bg(job)


@action("rc", "applist")
def _applist(ctx):
    if not appcatalog.CATALOG_TXT.exists():
        ctx.answer(t("remote.no_list_yet_tap_refresh"), alert=True)
        return
    ctx.answer(t("common.sending"))
    with open(appcatalog.CATALOG_TXT, "rb") as f:
        tg.send_document(f, caption=t("remote.installed_apps_txt"), name="installed_apps.txt")


@action("rc", "launchapp")
def _launchapp(ctx):
    features.need("rc.open")
    apps = store.settings.get("apps") or []
    i = int(ctx.arg(0))
    if 0 <= i < len(apps):
        try:
            control.launch(appcatalog.resolve_launch(apps[i]))
            ctx.answer(t("common.launching", label=apps[i]['label']))
        except Exception as e:
            ctx.answer(t("remote.failed_try_launch_by_name"), alert=True)
            tg.send(f"❌ <code>{tg.esc(str(e))[:300]}</code>")


# ── kill ────────────────────────────────────────────────────────────────────
@action("rc", "kill")
def _kill(ctx):
    features.need("rc.kill")
    ctx.show(t("remote.kill_an_app"), kb([B(t("remote.pick_from_top_processes"), "mo:top:ram")], [B(t("remote.type_name_or_pid"), "rc:killtype")],
                                       [B(t("remote.my_app_list"), "wt:menu")], back("rc:menu")))


@action("rc", "killtype")
def _killtype(ctx):
    features.need("rc.kill")

    def got(m):
        res = control.kill(m.text or "")
        tg.send(t("remote.killed_process_es", killed=res['killed']) if res.get("ok") else f"❌ {tg.esc(res.get('error', 'failed'))}",
                kb([B(t("remote.again_4"), "rc:kill"), B(t("common.remote"), "rc:menu")]))
    ask(t("remote.send_a_process_name_chrome"), got)


# ── popup / speech ──────────────────────────────────────────────────────────
@action("rc", "popup")
def _popup(ctx):
    features.need("rc.popup")

    def got(m):
        control.popup(m.text or "")
        tg.send(t("remote.popup_shown_on_the_pc"), kb([B(t("remote.another"), "rc:popup"), B(t("common.remote"), "rc:menu")]))
    ask(t("remote.send_the_message_to_show"), got)


@action("rc", "say")
def _say(ctx):
    features.need("rc.tts")

    def got(m):
        control.speak(m.text or "")
        tg.send(t("remote.speaking_on_the_pc"), kb([B(t("remote.another_2"), "rc:say"), B(t("common.remote"), "rc:menu")]))
    ask(t("remote.send_the_text_the_pc"), got)


# ── windows ─────────────────────────────────────────────────────────────────
@action("rc", "wins")
def _wins(ctx):
    features.need("rc.open")
    wins = winapi.app_windows(exclude_pids=control._own_pids())
    if not wins:
        ctx.show(t("remote.no_open_windows"), kb([B(t("common.refresh"), "rc:wins")], back("rc:menu")))
        return
    rows = [[B(f"🪟 {w['title'][:45]}", f"rc:win:{w['hwnd']}")] for w in wins[:12]]
    rows.append([B(t("common.refresh"), "rc:wins"), B(t("common.back"), "rc:menu")])
    ctx.show(t("remote.open_windows_title", n=len(wins)), kb(*rows))


@action("rc", "win")
def _win_detail(ctx):
    features.need("rc.open")
    hwnd = int(ctx.arg(0, "0") or 0)
    win = next((w for w in winapi.app_windows(exclude_pids=control._own_pids()) if w["hwnd"] == hwnd), None)
    if not win:
        ctx.answer(t("remote.window_not_found"), alert=True)
        _wins(ctx)
        return
    ctx.show(f"🪟 <b>{tg.esc(win['title'])}</b>", kb(
        [B(t("remote.window_focus"), f"rc:wact:focus:{hwnd}"),
         B(t("remote.window_minimize"), f"rc:wact:min:{hwnd}"),
         B(t("remote.window_close"), f"rc:wact:close:{hwnd}")],
        back("rc:wins")))


@action("rc", "wact")
def _win_act(ctx):
    op, hwnd = ctx.arg(0), int(ctx.arg(1, "0") or 0)
    if op == "focus":
        features.need("rc.open")
        ok = winapi.focus_window(hwnd)
        ctx.answer(t("remote.window_focused") if ok else t("remote.window_not_found"), alert=not ok)
        _wins(ctx)
    elif op == "min":
        features.need("rc.minimize")
        ok = winapi.minimize_window(hwnd)
        ctx.answer(t("remote.minimized") if ok else t("remote.window_not_found"), alert=not ok)
        _wins(ctx)
    elif op == "close":
        features.need("rc.closeall")
        ok = winapi.close_window(hwnd)
        ctx.answer(t("remote.window_closed") if ok else t("remote.window_not_found"), alert=not ok)
        _wins(ctx)


@action("rc", "minall")
def _minall(ctx):
    features.need("rc.minimize")
    try:
        control.minimize_all()
        ctx.answer(t("remote.minimized"))
    except inputctl.ScreenLocked:
        ctx.answer(_locked_msg(), alert=True)


@action("rc", "closeall")
def _closeall(ctx):
    features.need("rc.closeall")
    wins = winapi.app_windows(exclude_pids=control._own_pids())
    ctx.show(t("remote.ask_open_window_s_to", wins=len(wins)),
             kb([B(t("remote.close_them"), "rc:closego"), B(t("common.cancel"), "rc:menu")]))


@action("rc", "closego")
def _closego(ctx):
    features.need("rc.closeall")
    ctx.show(t("remote.closing_windows"))

    def job():
        asked, remaining = control.graceful_close_apps(timeout=8)
        left = t("remote.still_open") + ", ".join(tg.esc(title) for title in remaining[:6]) if remaining else ""
        ctx.show(t("remote.asked_window_s_to_close", asked=asked, left=left), kb([B(t("remote.screenshot"), "rc:shot")], back("rc:menu")))
    bg(job)

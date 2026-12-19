"""📁 Files: get a file from the PC, recent files, search, upload (just send a file to the bot)."""
from __future__ import annotations

import os

from .. import control, features, filesvc, router, tg
from ..router import B, B_if, action, ask, back, bg, kb
from ..i18n import t


@action("fl", "menu")
def _menu(ctx):
    up = filesvc.upload_dir()
    dl_on = features.enabled("files.downloads")
    ctx.show(t("files.files_send_to_pc_just", up=tg.esc(str(up)), value=t("files.on") if dl_on else t("files.off")),
             kb([B_if("files.get", t("files.get_a_file"), "fl:get"), B_if("files.get", t("files.recent_files"), "fl:recent")],
                [B_if("files.search", t("files.search_files"), "fl:search")], back()))


@action("fl", "get")
def _get(ctx):
    features.need("files.get")

    def got(m):
        p = filesvc.resolve(m.text or "")
        bg(lambda: tg.send(filesvc.send_path(p) if p else t("files.empty_path"), kb([B(t("common.files"), "fl:menu")])))
    ask(t("files.send_the_path_of_a"), got)


def _file_buttons(paths):
    rows = []
    for p in paths:
        icon = "📁" if p.is_dir() else "📄"
        rows.append([B(f"{icon} {p.name[:40]}", f"fl:getf:{router.put_token(str(p))}")])
    return rows


@action("fl", "recent")
def _recent(ctx):
    features.need("files.get")
    files = filesvc.recent(8)
    if not files:
        ctx.show(t("files.no_recent_files_found"), kb(back("fl:menu")))
        return
    ctx.show(t("files.recent_files_downloads_desktop_doc"), kb(*_file_buttons(files), back("fl:menu")))


@action("fl", "search")
def _search(ctx):
    features.need("files.search")

    def got(m):
        q = (m.text or "").strip()

        def job():
            res = filesvc.search(q, 12, 25)
            if not res:
                tg.send(t("files.nothing_found_for", q=tg.esc(q)), kb([B(t("common.search_again"), "fl:search"), B(t("common.files"), "fl:menu")]))
            else:
                tg.send(t("files.result_s_for_tap_to", res=len(res), q=tg.esc(q)),
                        kb(*_file_buttons(res), [B(t("common.search_again"), "fl:search"), B(t("common.files"), "fl:menu")]))
        bg(job)
    ask(t("files.what_are_you_looking_for"), got)


@action("fl", "getf")
def _getf(ctx):
    features.need("files.get")
    path = router.get_token(ctx.arg(0))
    if not path:
        ctx.answer(t("common.that_button_expired_search_again"), alert=True)
        return
    ctx.answer(t("files.sending"))
    bg(lambda: tg.send(filesvc.send_path(path), kb([B(t("common.files"), "fl:menu")])))


@action("fl", "openf")
def _openf(ctx):
    features.need("rc.open")
    path = router.get_token(ctx.arg(0))
    if path and os.path.exists(path):
        control.launch(path)
        ctx.answer(t("files.opened_on_the_pc"))
    else:
        ctx.answer(t("files.file_not_found"), alert=True)

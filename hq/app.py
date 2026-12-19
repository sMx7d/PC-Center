"""Application bootstrap: single instance, handlers, background workers, supervised polling."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time

from . import config, logs
from .logs import log

_quit = threading.Event()


def restart_bot() -> None:
    """Start a fresh copy of the bot and exit this one."""
    from . import monitors
    log.info("restarting bot")
    monitors.mark_clean_exit()
    script = str(config.BASE_DIR / "shutdownBot.pyw")
    flags = 0x00000008 | 0x00000200 | 0x08000000      # DETACHED | NEW_PROCESS_GROUP | NO_WINDOW
    subprocess.Popen([sys.executable, script, "--restarted"], cwd=str(config.BASE_DIR),
                     creationflags=flags if os.name == "nt" else 0, close_fds=True)
    time.sleep(0.5)
    os._exit(1)     # non-zero on purpose: if Task Scheduler's job kills the new copy, its "restart on failure" brings the bot back


def stop_bot() -> None:
    from . import monitors
    log.info("stopping bot on request")
    monitors.mark_clean_exit()
    time.sleep(0.5)
    os._exit(0)


def _excepthook(args) -> None:
    log.error("unhandled exception in thread %s", getattr(args.thread, "name", "?"),
              exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


def _announce_pairing() -> None:
    """First run: show the one-time pairing code on the PC (popup + console + data/PAIRING_CODE.txt)."""
    from . import owner, tg, winapi
    username = ""
    for _ in range(6):                                   # the network may still be coming up at logon
        try:
            username = tg.bot.get_me().username or ""
            break
        except Exception:
            time.sleep(5)
    text = owner.announcement(username)
    owner.write_code_file(text)
    log.info("not paired yet - pairing code shown on screen and saved in data/PAIRING_CODE.txt")
    try:
        if sys.stderr is not None and sys.stderr.isatty():
            print("\n" + text + "\n", file=sys.stderr)
    except Exception:
        pass
    threading.Thread(target=winapi.message_box, args=(text, "PC Headquarters - pairing"), daemon=True).start()


def _poll_forever() -> None:
    from . import tg
    fails = 0
    first = True
    while not _quit.is_set():
        started = time.time()
        try:
            log.info("polling started")
            tg.bot.infinity_polling(timeout=20, long_polling_timeout=20, skip_pending=first,
                                    allowed_updates=["message", "callback_query"], logger_level=logging.ERROR)
        except Exception:
            log.exception("polling crashed")
        first = False
        fails = 0 if time.time() - started > 120 else fails + 1
        if fails >= 10:
            log.error("polling keeps failing - restarting the whole bot")
            restart_bot()
        time.sleep(min(60, 2 ** min(fails, 6)))


def main() -> None:
    logs.setup()
    try:
        _main()
    except SystemExit:
        raise
    except BaseException as e:      # pythonw has no console: make startup failures visible
        log.exception("fatal error during startup")
        try:
            from . import winapi
            hint = ""
            if isinstance(e, ImportError):
                hint = "\n\nA package is missing. Run:  pip install -r requirements.txt"
            winapi.error_box(f"PC Headquarters crashed while starting:\n{type(e).__name__}: {e}{hint}\n\nDetails: data\\logs\\hq.log")
        except Exception:
            pass
        raise


def _main() -> None:
    log.info("=== %s %s starting (pid %s) ===", config.APP_NAME, config.VERSION, os.getpid())
    from . import winapi
    probs = config.problems()
    if probs:
        msg = "Cannot start:\n• " + "\n• ".join(probs) + f"\n\nEdit: {config.BASE_DIR / '.env'}"
        log.error(msg)
        winapi.error_box(msg)
        return
    winapi.init_process()
    restarted = "--restarted" in sys.argv
    if not winapi.single_instance(wait=25 if restarted else 0):
        log.error("another instance is already running - exiting")
        return
    threading.excepthook = _excepthook

    # importing the modules registers every menu/handler
    from . import appcatalog, i18n, monitors, owner, powerctl, reminders, scheduler, tg      # noqa: F401  (powerctl/reminders register job handlers)
    from .ui import admin, ai, apps, files, inbox, main as ui_main, monitor, power, remote   # noqa: F401  (import = register menus)
    from .ui import reminders as ui_reminders                                               # noqa: F401
    i18n.init()
    inbox.register()

    tg.start_sender()
    scheduler.start()
    monitors.start()
    appcatalog.refresh_in_background()      # rebuild the installed-apps list at every start
    if owner.is_paired():
        monitors.notify_startup()
    else:
        threading.Thread(target=_announce_pairing, name="hq-pairing", daemon=True).start()
    _poll_forever()

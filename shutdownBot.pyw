# -*- coding: utf-8 -*-
"""PC Headquarters - Telegram remote control for this Windows PC.

Run silently at logon with Task Scheduler (see install_task.ps1), or for debugging:
    python shutdownBot.pyw
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

# pythonw.exe has no console: give libraries a harmless stdout/stderr
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from hq import app  # noqa: E402

if __name__ == "__main__":
    app.main()

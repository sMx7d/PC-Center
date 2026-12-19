"""Debug bundle: a zip you can safely attach to a GitHub issue.

Removed before anything is written: bot token, OpenAI key, your Windows user name, PC name, home folder,
launch paths, AI memory and everything the AI typed.  Still, look inside before you share it.
"""
from __future__ import annotations

import getpass
import io
import json
import platform
import re
import socket
import sys
import time
import zipfile
from importlib import metadata
from pathlib import Path

from . import appcatalog, config, i18n, logs, owner, store, winapi

PACKAGES = ("pyTelegramBotAPI", "psutil", "mss", "Pillow", "pyautogui", "pyperclip", "openai", "sounddevice", "pycaw", "tzdata")


def _identity() -> list[tuple[str, str]]:
    items = []
    try:
        home = str(Path.home())
        items.append((home, "<home>"))
        if "\\" in home:
            items.append((home.replace("\\", "\\\\"), "<home>"))
    except Exception:
        pass
    for value, label in ((_safe(getpass.getuser), "<user>"), (_safe(socket.gethostname), "<pc>")):
        if value and len(value) >= 3:
            items.append((value, label))
    return sorted(items, key=lambda x: -len(x[0]))


def _safe(fn):
    try:
        return fn()
    except Exception:
        return ""


def sanitize(text: str) -> str:
    text = logs.redact(text)
    for needle, repl in _identity():
        if needle.startswith(("/", "\\")) or ":" in needle:             # a path: plain replacement
            text = re.sub(re.escape(needle), repl, text, flags=re.I)
        else:                                                         # a name: whole words only
            text = re.sub(r"(?<![\w])" + re.escape(needle) + r"(?![\w])", repl, text, flags=re.I)
    return text


def system_report() -> str:
    versions = []
    for name in PACKAGES:
        try:
            versions.append(f"  {name}: {metadata.version(name)}")
        except metadata.PackageNotFoundError:
            versions.append(f"  {name}: not installed")
    off = store.settings.get("disabled_features") or []
    lines = [
        f"{config.APP_NAME} {config.VERSION}",
        f"generated: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"python: {sys.version.split()[0]}  ({platform.python_implementation()})",
        f"platform: {platform.platform()}",
        f"admin rights: {winapi.is_admin()}   safe mode: {winapi.safe_boot_mode()}   screen locked: {winapi.screen_locked()}",
        f"paired: {owner.is_paired()} ({owner.source()})",
        f"language: setting={store.settings.get('language')} active={i18n.current()} telegram={store.settings.get('language_last')}",
        f"AI: model={config.OPENAI_MODEL} key_set={bool(config.OPENAI_API_KEY)} shell={store.settings.get('ai.shell')} "
        f"confirm={store.settings.get('ai.confirm')}",
        f"installed apps known: {appcatalog.count()}   my app list: {len(store.settings.get('apps') or [])}",
        f"disabled features ({len(off)}): {', '.join(off) or '-'}",
        "packages:", *versions,
    ]
    return "\n".join(lines)


def settings_snapshot() -> dict:
    data = store.settings.snapshot()
    paths = data.get("paths", {})
    for key in ("download_dir", "upload_dir"):
        paths[key] = "<set>" if paths.get(key) else ""
    paths["search_roots"] = [f"<{len(paths.get('search_roots', []))} folder(s)>"]
    for app in data.get("apps", []):
        app["path"] = "<set>" if app.get("path") else ""
    return data


def audit_summary(n: int = 100) -> list[dict]:
    keep = ("ts", "kind", "tool", "title", "allowed", "action", "mode", "source", "completed", "steps")
    return [{k: v for k, v in item.items() if k in keep} for item in logs.audit_tail(n)]


def build_bundle() -> bytes:
    log_lines = [sanitize(line) for line in logs.tail_lines(logs.APP_LOG, 400)]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", "PC Headquarters debug bundle\n\nSecrets, your user name, PC name and folders were removed.\n"
                                 "Please glance through the files before sharing them publicly.\n")
        z.writestr("system.txt", sanitize(system_report()))
        z.writestr("settings.json", sanitize(json.dumps(settings_snapshot(), ensure_ascii=False, indent=2)))
        z.writestr("log_last_400_lines.txt", "\n".join(log_lines))
        z.writestr("audit_summary.json", sanitize(json.dumps(audit_summary(), ensure_ascii=False, indent=1)))
    return buf.getvalue()

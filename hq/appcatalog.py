"""Catalog of every app in the Windows Start menu.

* Rebuilt in the background EVERY time the bot starts (and on demand), then saved to
    data/apps_catalog.json   (used by the bot)
    data/installed_apps.txt  (human-readable list)
  The previous file is loaded instantly at start, so launching works before the new scan finishes.
* Sources: `Get-StartApps` (classic + Microsoft Store apps like WhatsApp) and the Start-menu
  shortcuts (.lnk) which also tell us each app's .exe name (needed for kill / watcher).
* Launch by name:  find_by_name / search / best_match  →  control.launch(entry['launch']).
"""
from __future__ import annotations

import difflib
import json
import ntpath
import os
import re
import shutil
import subprocess
import threading
import time

from . import config
from .logs import log

CATALOG_JSON = config.DATA_DIR / "apps_catalog.json"
CATALOG_TXT = config.DATA_DIR / "installed_apps.txt"
CREATE_NO_WINDOW = 0x08000000

_lock = threading.RLock()
_apps: list[dict] = []
_loaded = False
_scan_lock = threading.Lock()

_PS_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new()
$apps = @(Get-StartApps | ForEach-Object { @{ name = $_.Name; appid = $_.AppID } })
$sh = New-Object -ComObject WScript.Shell
$roots = @("$env:ProgramData\Microsoft\Windows\Start Menu\Programs", "$env:APPDATA\Microsoft\Windows\Start Menu\Programs")
$links = foreach ($r in $roots) {
  if (Test-Path $r) {
    Get-ChildItem -Path $r -Filter *.lnk -Recurse -File | ForEach-Object {
      $s = $sh.CreateShortcut($_.FullName)
      @{ name = $_.BaseName; lnk = $_.FullName; target = $s.TargetPath }
    }
  }
}
$links = @($links | Where-Object { $_ })
@{ apps = $apps; links = $links } | ConvertTo-Json -Depth 4 -Compress
"""

_JUNK = re.compile(r"\b(uninstall|uninst|readme|release notes|license|documentation|user guide|user manual|web ?site)\b", re.I)


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^\w\s]|_", " ", s.lower()).split())


def _is_subsequence(needle: str, hay: str) -> bool:
    it = iter(hay)
    return all(ch in it for ch in needle)


def _exe_of(path: str) -> str:
    base = ntpath.basename(path or "")
    return base if base.lower().endswith(".exe") else ""


# ── building ────────────────────────────────────────────────────────────────
def build(raw: dict) -> list[dict]:
    """Turn the raw PowerShell JSON into catalog entries (pure function, easy to test)."""
    links: dict[str, tuple[str, str, str]] = {}
    for l in raw.get("links") or []:
        name, lnk, target = (l.get("name") or "").strip(), l.get("lnk") or "", l.get("target") or ""
        if not name or not lnk or _JUNK.search(name):
            continue
        if target and not target.lower().endswith(".exe"):     # skip folders, URLs, documents
            continue
        links.setdefault(_norm(name), (name, lnk, target))

    entries: dict[str, dict] = {}
    for a in raw.get("apps") or []:
        name, appid = (a.get("name") or "").strip(), a.get("appid") or ""
        if not name or not appid or _JUNK.search(name):
            continue
        key = _norm(name)
        hit = links.pop(key, None)
        if hit:
            launch, target, kind = hit[1], hit[2], "shortcut"
        else:
            launch = "shell:AppsFolder\\" + appid
            target = appid if appid.lower().endswith(".exe") else ""
            kind = "store" if "!" in appid else "classic"
        entries[key] = {"name": name, "launch": launch, "exe": _exe_of(target), "target": target, "kind": kind}
    for key, (name, lnk, target) in links.items():            # shortcuts Get-StartApps didn't list
        entries.setdefault(key, {"name": name, "launch": lnk, "exe": _exe_of(target), "target": target, "kind": "shortcut"})
    return sorted(entries.values(), key=lambda e: e["name"].lower())


def _scan_raw() -> dict:
    r = subprocess.run([shutil.which("pwsh") or "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS_SCRIPT],
                       capture_output=True, timeout=90, creationflags=CREATE_NO_WINDOW)
    out = r.stdout.decode("utf-8-sig", "replace").strip()
    if not out:
        raise RuntimeError("PowerShell returned nothing: " + r.stderr.decode("utf-8", "replace")[:200])
    return json.loads(out)


def _save(apps: list[dict]) -> None:
    payload = {"updated": time.time(), "count": len(apps), "apps": apps}
    tmp = CATALOG_JSON.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, CATALOG_JSON)
    lines = [f"# Installed apps - updated {time.strftime('%Y-%m-%d %H:%M:%S')} - {len(apps)} apps",
             "# name | exe | how it is launched", ""]
    lines += [f"{e['name']} | {e['exe'] or '?'} | {e['launch']}" for e in apps]
    CATALOG_TXT.write_text("\n".join(lines), encoding="utf-8")


def load() -> list[dict]:
    """Load the saved catalog (cached)."""
    global _loaded, _apps
    with _lock:
        if not _loaded:
            _loaded = True
            try:
                _apps = json.loads(CATALOG_JSON.read_text(encoding="utf-8")).get("apps", [])
            except FileNotFoundError:
                _apps = []
            except Exception:
                log.exception("could not read the apps catalog")
                _apps = []
        return _apps


def apps() -> list[dict]:
    return list(load())


def count() -> int:
    return len(load())


def updated_at() -> float:
    try:
        return float(json.loads(CATALOG_JSON.read_text(encoding="utf-8")).get("updated", 0))
    except Exception:
        return 0.0


def refresh() -> dict:
    """Scan the PC and save the catalog. Returns {'count', 'added': [...], 'removed': n}."""
    global _apps, _loaded
    if not _scan_lock.acquire(blocking=False):
        return {"count": count(), "added": [], "removed": 0, "busy": True}
    try:
        old = {e["name"] for e in load()}
        new = build(_scan_raw())
        if not new:
            raise RuntimeError("the scan found no apps")
        with _lock:
            _apps, _loaded = new, True
        _save(new)
        names = {e["name"] for e in new}
        res = {"count": len(new), "added": sorted(names - old), "removed": len(old - names)}
        log.info("apps catalog refreshed: %d apps (%d new, %d gone)", len(new), len(res["added"]), res["removed"])
        return res
    finally:
        _scan_lock.release()


def refresh_in_background() -> None:
    def run():
        try:
            refresh()
        except Exception:
            log.exception("apps catalog scan failed (the previous list stays in use)")
    threading.Thread(target=run, name="hq-appscan", daemon=True).start()


# ── lookup ──────────────────────────────────────────────────────────────────
def find_by_name(name: str) -> dict | None:
    n = _norm(name)
    return next((e for e in load() if _norm(e["name"]) == n), None)


def find_by_exe(exe: str) -> dict | None:
    want = ntpath.basename(exe or "").lower()
    if not want:
        return None
    return next((e for e in load() if e.get("exe", "").lower() == want), None)


def search_scored(query: str, limit: int = 10) -> list[tuple[float, dict]]:
    q = _norm(query)
    if not q:
        return []
    words = q.split()
    scored: list[tuple[float, dict]] = []
    for e in load():
        n = _norm(e["name"])
        stem = ntpath.splitext(e.get("exe", ""))[0].lower()
        if n == q or (stem and stem == q):
            s = 100.0
        elif n.startswith(q):
            s = 90.0 - min(len(n) - len(q), 30) * 0.3
        elif q in n:
            s = 78.0 - min(len(n) - len(q), 30) * 0.3
        elif all(w in n for w in words):
            s = 70.0
        elif len(q) >= 3 and q == "".join(w[0] for w in n.split()):          # "vsc" -> Visual Studio Code
            s = 85.0
        elif len(q) >= 4 and _is_subsequence(q.replace(" ", ""), n.replace(" ", "")):   # "vscode" -> Visual Studio Code
            s = 55.0
        else:
            r = difflib.SequenceMatcher(None, q, n).ratio()
            s = r * 62 if r >= 0.62 else 0.0
        if s > 0:
            scored.append((s, e))
    scored.sort(key=lambda x: (-x[0], x[1]["name"].lower()))
    return scored[:limit]


def search(query: str, limit: int = 10) -> list[dict]:
    return [e for _s, e in search_scored(query, limit)]


def best_match(query: str) -> tuple[dict | None, list[dict]]:
    """(entry, candidates): entry is set when exactly one app clearly matches; otherwise candidates to choose from."""
    res = search_scored(query, 8)
    if not res:
        return None, []
    top = res[0][0]
    if top >= 90 and (len(res) == 1 or top - res[1][0] >= 8):
        return res[0][1], []
    if len(res) == 1 and top >= 70:
        return res[0][1], []
    return None, [e for _s, e in res]


def resolve_launch(app: dict) -> str:
    """What to start for an entry of YOUR app list: your own path, else the catalog, else the exe name."""
    if app.get("path"):
        return app["path"]
    entry = find_by_exe(app.get("exe", "")) or find_by_name(app.get("label", ""))
    return entry["launch"] if entry else app.get("exe", "")

"""File helpers: send files from the PC, search, recent files, save uploads.

Telegram bot limits: bots can SEND up to 50 MB and RECEIVE up to 20 MB per file.
Folders are zipped; files over 49 MB are split into parts (join with `copy /b`).
"""
from __future__ import annotations

import fnmatch
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from . import config, store, tg, winapi
from .i18n import t

MAX_SEND = 49 * 1024 * 1024
MAX_RECEIVE = 20 * 1024 * 1024
MAX_PARTS = 8
SKIP_DIRS = {"$recycle.bin", "system volume information", "windows", "program files", "program files (x86)",
             "programdata", "appdata", "node_modules", ".git", "__pycache__", "site-packages", ".venv", "venv"}
TEMP_EXT = (".crdownload", ".part", ".tmp", ".download", ".partial", ".opdownload")


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def download_dir() -> Path:
    p = (store.settings.get("paths.download_dir") or "").strip()
    return Path(os.path.expandvars(p)) if p else winapi.known_folder("downloads")


def upload_dir() -> Path:
    p = (store.settings.get("paths.upload_dir") or "").strip()
    d = Path(os.path.expandvars(p)) if p else download_dir() / "TelegramUploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def search_roots() -> list[Path]:
    roots = [winapi.known_folder(n) for n in ("desktop", "downloads", "documents", "pictures", "videos", "music")]
    for extra in store.settings.get("paths.search_roots") or []:
        roots.append(Path(os.path.expandvars(extra)))
    seen, out = set(), []
    for r in roots:
        key = str(r).lower()
        if key not in seen and r.is_dir():
            seen.add(key)
            out.append(r)
    return out


def resolve(text: str) -> Path | None:
    """Turn user text into a path. Understands 'downloads\\file.pdf', '%USERPROFILE%\\x', quotes."""
    raw = text.strip().strip('"').strip("'")
    if not raw:
        return None
    m = re.match(r"^([^\\/]+)(?:[\\/](.*))?$", raw)
    first, rest = (m.group(1), m.group(2) or "") if m else (raw, "")
    key = first.strip().lower().rstrip(":")
    if key in winapi.KNOWN_FOLDERS:
        base = winapi.known_folder(key)
        return base / rest.lstrip("\\/") if rest else base
    return Path(os.path.expandvars(os.path.expanduser(raw)))


def search(query: str, limit: int = 15, time_cap: float = 25.0) -> list[Path]:
    q = query.lower().strip()
    pattern = "*" in q or "?" in q
    deadline = time.time() + time_cap
    results: list[Path] = []
    for root in search_roots():
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")]
            for name in filenames + dirnames:
                low = name.lower()
                if (fnmatch.fnmatch(low, q) if pattern else q in low):
                    results.append(Path(dirpath) / name)
                    if len(results) >= limit * 3:
                        break
            if time.time() > deadline or len(results) >= limit * 3:
                break
        if time.time() > deadline or len(results) >= limit * 3:
            break

    def mtime(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0
    return sorted(results, key=mtime, reverse=True)[:limit]


def recent(n: int = 8) -> list[Path]:
    files: list[tuple[float, Path]] = []
    for name in ("downloads", "desktop", "documents"):
        base = winapi.known_folder(name)
        try:
            with os.scandir(base) as it:
                for e in it:
                    if e.is_file(follow_symlinks=False) and not e.name.lower().endswith(TEMP_EXT) \
                            and not e.name.startswith(("~", ".")) and e.name.lower() != "desktop.ini":
                        files.append((e.stat().st_mtime, Path(e.path)))
        except OSError:
            continue
    files.sort(key=lambda x: x[0], reverse=True)
    return [p for _, p in files[:n]]


def _zip_folder(folder: Path) -> Path:
    if not folder.name or folder == folder.parent:
        raise ValueError(t("filesvc.err_folder_big"))
    total = 0
    for dp, _dn, fn in os.walk(folder):
        for f in fn:
            try:
                total += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
        if total > 400 * 1024 * 1024:
            raise ValueError(t("filesvc.err_folder_big"))
    base = config.TMP_DIR / f"{folder.name}_{int(time.time())}_{uuid.uuid4().hex[:8]}"
    return Path(shutil.make_archive(str(base), "zip", root_dir=folder.parent, base_dir=folder.name))


def send_path(path: Path | str, chat_id: int | None = None) -> str:
    """Send a file (or zipped folder) to Telegram. Returns a short status message."""
    p = Path(path)
    if not p.exists():
        return t("filesvc.not_found", p=tg.esc(str(p)))
    temp: Path | None = None
    try:
        if p.is_dir():
            temp = _zip_folder(p)
            p = temp
        size = p.stat().st_size
        if size == 0:
            return t("filesvc.the_file_is_empty")
        if size <= MAX_SEND:
            with open(p, "rb") as f:
                tg.send_document(f, caption=f"📎 {tg.esc(p.name)} · {human_size(size)}", name=p.name, chat_id=chat_id)
            return t("filesvc.sent", name=tg.esc(p.name), size=human_size(size))
        parts = -(-size // MAX_SEND)
        if parts > MAX_PARTS:
            return (t("filesvc.is_too_big_for_telegram", name=tg.esc(p.name), size=human_size(size), value=MAX_PARTS * 49))
        with open(p, "rb") as src:
            for i in range(parts):
                chunk = src.read(MAX_SEND)
                part_name = f"{p.name}.{i + 1:03d}"
                part_path = config.TMP_DIR / f"{p.name}.{uuid.uuid4().hex[:8]}.{i + 1:03d}"
                part_path.write_bytes(chunk)
                try:
                    with open(part_path, "rb") as f:
                        tg.send_document(f, caption=t("filesvc.part", value=i + 1, parts=parts), name=part_name, chat_id=chat_id)
                finally:
                    part_path.unlink(missing_ok=True)
        return (t("filesvc.sent_parts_of_join_on", parts=parts, name=tg.esc(p.name)))
    finally:
        if temp:
            temp.unlink(missing_ok=True)


# ── uploads (Telegram → PC) ─────────────────────────────────────────────────
_RESERVED_WIN_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def _safe_name(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "file"
    if Path(name).stem.upper() in _RESERVED_WIN_NAMES:
        name = f"_{name}"
    return name[:150]


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(1, 1000):
        cand = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not cand.exists():
            return cand
    return path.with_name(f"{path.stem}_{int(time.time())}{path.suffix}")


def save_upload(m) -> Path:
    """Save any file/photo/video/audio/voice message into the upload folder."""
    stamp = time.strftime("%Y%m%d_%H%M%S")
    if m.document:
        f, name = m.document, m.document.file_name or f"file_{stamp}"
    elif m.photo:
        f, name = m.photo[-1], f"photo_{stamp}.jpg"
    elif m.video:
        f, name = m.video, getattr(m.video, "file_name", None) or f"video_{stamp}.mp4"
    elif m.audio:
        f, name = m.audio, getattr(m.audio, "file_name", None) or f"audio_{stamp}.mp3"
    elif m.voice:
        f, name = m.voice, f"voice_{stamp}.ogg"
    elif getattr(m, "video_note", None):
        f, name = m.video_note, f"videonote_{stamp}.mp4"
    else:
        raise ValueError(t("filesvc.err_unsupported"))
    if (getattr(f, "file_size", 0) or 0) > MAX_RECEIVE:
        raise ValueError(t("filesvc.err_tg_limit", limit=MAX_RECEIVE // 1024 // 1024, size=human_size(f.file_size)))
    info = tg.bot.get_file(f.file_id)
    data = tg.bot.download_file(info.file_path)
    dest = _unique(upload_dir() / _safe_name(name))
    dest.write_bytes(data)
    return dest

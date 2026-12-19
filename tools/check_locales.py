#!/usr/bin/env python3
"""Check the translation catalogs.  Run from the project folder:   python tools/check_locales.py [--strict]

Errors (exit code 1):
  * a translation changes a {placeholder} or an HTML tag of the English text
  * t("key") is used in the code but the key is missing from locales/en.json
  * a catalog has a key that does not exist in en.json
Warnings: missing translations (an error with --strict) and unused English keys.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("TELEGRAM_TOKEN", "0:check")
os.environ.setdefault("HQ_DATA_DIR", str(Path(tempfile.gettempdir()) / "hq_check_locales"))
sys.path.insert(0, str(ROOT))

from hq import i18n  # noqa: E402


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def used_keys() -> tuple[set[str], set[str]]:
    """(literal keys, dynamic prefixes) found in the code."""
    literal, prefixes = set(), set()
    for py in (ROOT / "hq").rglob("*.py"):
        if py.name == "i18n.py":            # its docstring contains example calls
            continue
        text = py.read_text(encoding="utf-8")
        literal.update(re.findall(r"""\bt\(\s*["']([\w.]+)["']""", text))
        prefixes.update(re.findall(r"""\bt\(\s*f["']([\w.]+)\{""", text))
    return literal, prefixes


def main() -> int:
    strict = "--strict" in sys.argv
    en = load(ROOT / "locales" / "en.json")
    errors = warnings = 0

    literal, prefixes = used_keys()
    for key in sorted(literal - set(en)):
        print(f"ERROR   code uses t({key!r}) but it is not in en.json")
        errors += 1
    for key in sorted(k for k in en if not k.startswith("_") and k not in literal and not any(k.startswith(p) for p in prefixes)):
        print(f"warning en.json key never used in the code: {key}")
        warnings += 1

    for path in sorted((ROOT / "locales").glob("*.json")):
        if path.stem == "en":
            continue
        cat = load(path)
        bad = missing = 0
        for key, text in cat.items():
            if key.startswith("_"):
                continue
            if key not in en:
                print(f"ERROR   {path.name}: unknown key {key}")
                errors += 1
                continue
            problem = i18n.validate(en[key], text)
            if problem:
                print(f"ERROR   {path.name}: {key}: {problem}")
                errors += 1
                bad += 1
        keys = [k for k in en if not k.startswith("_")]
        missing = [k for k in keys if k not in cat]
        done = len(keys) - len(missing)
        flag = "ok " if not bad and not missing else "!! "
        print(f"{flag}{path.name:10} {done}/{len(keys)} translated ({done * 100 // len(keys)}%), {bad} invalid")
        if missing:
            if strict:
                errors += len(missing)
            else:
                warnings += len(missing)
            for key in missing[:5]:
                print(f"warning {path.name}: missing {key}")
            if len(missing) > 5:
                print(f"warning {path.name}: ... and {len(missing) - 5} more missing")
    print(f"\n{errors} error(s), {warnings} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Translate the English catalog into a new language with OpenAI.

    python tools/translate_locale.py fr            # writes data/locales/fr.json   (this PC only)
    python tools/translate_locale.py fr --ship     # also copies it to locales/fr.json (to contribute it on GitHub)

Needs OPENAI_API_KEY in .env.  The result is marked "auto": please have a native speaker review it before you
open a pull request.  Every string is validated (placeholders and HTML tags must survive).
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    from hq import i18n, oai, translate
    code = i18n.normalize(args[0])
    if not oai.configured():
        print("OPENAI_API_KEY is missing in .env")
        return 1
    print(f"Translating into {i18n.language_name(code)} ({code}) with {translate.config.OPENAI_MODEL} ...")
    res = translate.translate(code, lambda done, total: print(f"  {done}/{total}", end="\r"))
    print(f"\nDone: {res['ok']}/{res['total']} translated, {res['left_in_english']} left in English.")
    out = i18n.USER_DIR / f"{code}.json"
    print(f"Saved {out}")
    if "--ship" in sys.argv:
        dest = ROOT / "locales" / f"{code}.json"
        shutil.copy(out, dest)
        print(f"Copied to {dest} - review it, then run: python tools/check_locales.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())

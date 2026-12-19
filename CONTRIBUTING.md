# Contributing

Thanks for helping! 💛

## Run the tests
```
pip install -r requirements.txt
python -m unittest discover -s tests -v
python tools/check_locales.py
```

## Add or improve a language
1. Copy `locales/en.json` to `locales/<code>.json` (for example `fr.json`), or run
   `python tools/translate_locale.py fr --ship` to start from an AI translation.
2. Translate the **values** only. Keep `{placeholders}` and HTML tags exactly as they are.
3. Run `python tools/check_locales.py`. It must report 0 errors.
4. Open a pull request. Mention that you are a native speaker, if you are.

## Code guidelines
- Put every user-facing text in `locales/en.json` and use `t("key", **values)`. Never hard-code text.
- Keep Windows-only calls in `winapi.py`, `inputctl.py` or `control.py`, and cover them in `tests/test_windows_api.py`.
- Never log or send secrets. Use `logs.redact()` for anything that might contain one.
- Keep the code lint-clean (`python -m pyflakes hq`).

## Reporting bugs
Attach a **debug bundle** (Admin → Debug bundle). Read it first and remove anything private.

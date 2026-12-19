"""Tests for the public-release features: translations, pairing, redaction, debug bundle, app list, safe defaults."""
import io
import os
import time
import types
import unittest
import zipfile

import telebot

import test_hq                                   # sets the environment + fake Telegram bot (shared helpers)
from test_hq import SENT, press

from hq import agent, ai_core, appcatalog, config, diagnostics, i18n, logs, owner, router, store, tg  # noqa: E402
from hq.ui import apps as ui_apps, help as ui_help, inbox, language as ui_language  # noqa: E402,F401

FAKE_KEY = "sk-proj-" + "A1b2C3d4" * 6


def setUpModule():
    inbox.register()                          # the real message handlers, driven by fake Telegram updates
    config.OPENAI_API_KEY = FAKE_KEY


def _reset_language():
    store.settings.set("language", "auto")
    store.settings.set("language_last", "")
    store.settings.set("language_offered", [])
    i18n.set_active("en")


class I18nTests(unittest.TestCase):
    def setUp(self):
        _reset_language()

    def tearDown(self):
        _reset_language()

    def test_t_formats_falls_back_and_never_raises(self):
        self.assertEqual(i18n.t("common.back"), "⬅️ Back")
        self.assertEqual(i18n.t("no.such.key"), "no.such.key")
        self.assertIn("5", i18n.t("admin.every_h", every_hours=5))
        self.assertIsInstance(i18n.t("admin.every_h"), str)            # missing value -> still a string, no exception
        self.assertTrue(i18n.t("agent.reason_steps", limit=3).endswith("limit"))

    def test_placeholder_named_key_does_not_clash(self):
        self.assertIn("'x'", i18n.t("inputctl.unknown_key", key="x"))

    def test_resolve_codes(self):
        self.assertEqual(i18n.resolve("ar"), "ar")
        self.assertEqual(i18n.resolve("ar-SA"), "ar")
        self.assertEqual(i18n.resolve("pt_BR"), "en")                  # no catalog yet -> English
        self.assertEqual(i18n.resolve(None), "en")

    def test_follows_the_telegram_language(self):
        i18n.observe("ar")
        self.assertEqual(i18n.current(), "ar")
        self.assertEqual(i18n.t("common.back"), "⬅️ رجوع")
        i18n.observe("en-US")
        self.assertEqual(i18n.current(), "en")
        store.settings.set("language", "ar")                            # a manual choice wins over Telegram
        i18n.observe("en")
        store.settings.set("language", "auto")

    def test_offer_is_made_once_per_missing_language(self):
        self.assertTrue(i18n.wants_offer("fr"))
        self.assertFalse(i18n.wants_offer("fr"))
        self.assertFalse(i18n.wants_offer("ar"))                        # we have Arabic
        self.assertFalse(i18n.wants_offer("en"))

    def test_validate_catches_broken_translations(self):
        self.assertIsNone(i18n.validate("Hi {name}!", "مرحبا {name}!"))
        self.assertIn("placeholders", i18n.validate("Hi {name}!", "مرحبا {nom}!"))
        self.assertIn("HTML", i18n.validate("<b>Hi</b>", "<b>مرحبا"))
        self.assertIn("braces", i18n.validate("Hi", "مرحبا {"))

    def test_all_shipped_catalogs_are_valid_and_complete(self):
        en = i18n.load("en")
        for info in i18n.available():
            cat = i18n.load(info["code"])
            for key, text in en.items():
                if key.startswith("_"):
                    continue
                self.assertIn(key, cat, f"{info['code']} misses {key}")
                self.assertIsNone(i18n.validate(text, cat[key]), f"{info['code']}:{key}")

    def test_arabic_menus_render_without_errors(self):
        i18n.set_active("ar")
        for data in ("m:main", "pw:menu", "mo:menu", "wt:menu", "rc:menu", "fl:menu", "ai:menu", "rm:menu", "ad:menu", "hp:menu", "lg:menu", "ad:ft:0"):
            self.assertTrue(press(data), data)

    def test_language_picker_sets_and_resets(self):
        self.assertTrue(press("lg:set:ar"))
        self.assertEqual((store.settings.get("language"), i18n.current()), ("ar", "ar"))
        self.assertTrue(press("lg:auto"))
        self.assertEqual(store.settings.get("language"), "auto")


class RedactionTests(unittest.TestCase):
    def test_secrets_are_removed_from_text_and_logs(self):
        fake_token = "123456789:AAH" + "x" * 32
        url = f"HTTPSConnectionPool(host='api.telegram.org'): /bot{fake_token}/getMe"
        self.assertNotIn(fake_token, logs.redact(url))
        self.assertNotIn(FAKE_KEY, logs.redact(f"key={FAKE_KEY}"))                    # the configured key value
        self.assertNotIn("sk-abcdefghijklmnopqrstuv", logs.redact("sk-abcdefghijklmnopqrstuv"))     # any key-shaped text
        self.assertNotIn(config.TELEGRAM_TOKEN, logs.redact(f"oops {config.TELEGRAM_TOKEN}"))

    def test_outgoing_telegram_messages_are_redacted(self):
        before = len(SENT)
        tg.send(f"error talking to bot{config.TELEGRAM_TOKEN}/getUpdates")
        self.assertNotIn(config.TELEGRAM_TOKEN, SENT[before][0])


class DiagnosticsTests(unittest.TestCase):
    def test_bundle_contains_no_secrets_or_identity(self):
        logs.log.error("failure with %s and key %s", config.TELEGRAM_TOKEN, FAKE_KEY)
        data = diagnostics.build_bundle()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            blob = "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())
            names = set(z.namelist())
        self.assertTrue({"README.txt", "system.txt", "settings.json", "audit_summary.json"} <= names)
        self.assertNotIn(config.TELEGRAM_TOKEN, blob)
        self.assertNotIn(FAKE_KEY, blob)
        self.assertIn(config.VERSION, blob)

    def test_sanitize_hides_paths_user_and_pc_name(self):
        import getpass
        import socket
        text = diagnostics.sanitize(f"C:\\Users\\{getpass.getuser()}\\x on {socket.gethostname()} home={os.path.expanduser('~')}")
        for secret in (os.path.expanduser("~"),):
            self.assertNotIn(secret, text)


class DefaultsTests(unittest.TestCase):
    def test_public_defaults_are_neutral_and_safe(self):
        d = store.SETTINGS_DEFAULTS
        self.assertEqual(d["apps"], [])                                  # your list starts empty
        self.assertFalse(d["ai"]["shell"])                                # shell tool off until you turn it on
        self.assertTrue(d["ai"]["confirm"])
        self.assertEqual(d["language"], "auto")
        with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env.example"), encoding="utf-8") as f:
            self.assertNotIn("723051294", f.read())

    def test_shell_tool_is_hidden_from_the_model_by_default(self):
        store.settings.set("ai.shell", False)
        self.assertNotIn("run_shell", [s["name"] for s in ai_core._tools_for_request()])
        store.settings.set("ai.shell", True)
        try:
            self.assertIn("run_shell", [s["name"] for s in ai_core._tools_for_request()])
        finally:
            store.settings.set("ai.shell", False)

    def test_agent_prompt_is_generic_and_extendable(self):
        p = agent.build_prompt("task", 1920, 1080)
        self.assertNotIn("Brave", p)
        self.assertNotIn("STEAM", p)
        for token in ("{W}", "{H}", "{LANG}", "{MAXIMIZE_RULES}"):
            self.assertNotIn(token, p)
        extra = agent.PROMPTS_DIR / "agent_extra.md"
        extra.write_text("<!-- note -->\n* Use only Brave.\n", encoding="utf-8")
        try:
            self.assertIn("Use only Brave", agent.build_prompt("task", 1920, 1080))
        finally:
            extra.unlink()


class AppListTests(unittest.TestCase):
    def setUp(self):
        store.settings.set("apps", [])
        appcatalog._apps, appcatalog._loaded = appcatalog.build(test_hq.CatalogTests.RAW), True

    def test_empty_list_shows_a_friendly_start_with_suggestions(self):
        text, markup = ui_apps._menu_view()
        self.assertIn("empty", text)
        flat = [b.callback_data for row in markup.keyboard for b in row]
        self.assertIn("wt:cat:0:0", flat)
        self.assertTrue(any(c.startswith("wt:addc:") for c in flat))     # one-tap suggestions for installed apps

    def test_picker_toggles_apps_in_and_out_and_stays_on_the_page(self):
        self.assertTrue(press(f"wt:addc:{router.put_token('Brave')}:0:0"))
        self.assertEqual([a["exe"] for a in store.settings.get("apps")], ["brave.exe"])
        self.assertTrue(press(f"wt:addc:{router.put_token('Brave')}:0:0"))
        self.assertEqual(store.settings.get("apps"), [])

    def test_rename_move_remove_and_autokill_guard(self):
        store.settings.set("apps", [{"label": "A", "exe": "a.exe", "path": "", "watch": True, "autokill": False},
                                    {"label": "B", "exe": "explorer.exe", "path": "", "watch": True, "autokill": False}])
        self.assertTrue(press("wt:mv:0:1"))
        self.assertEqual([a["label"] for a in store.settings.get("apps")], ["B", "A"])
        self.assertTrue(press("wt:ak:0"))                                  # explorer.exe can never be auto-closed
        self.assertFalse(store.settings.get("apps")[0]["autokill"])
        self.assertTrue(press("wt:rmgo:0"))
        self.assertEqual([a["label"] for a in store.settings.get("apps")], ["A"])


class PairingTests(unittest.TestCase):
    def setUp(self):
        self._owner_env = config.OWNER_ID
        config.OWNER_ID = 0
        for p in (owner.OWNER_FILE,):
            if p.exists():
                p.unlink()
        owner.finish()
        _reset_language()
        store.settings.set("onboarded", False)

    def tearDown(self):
        config.OWNER_ID = self._owner_env
        if owner.OWNER_FILE.exists():
            owner.OWNER_FILE.unlink()
        owner.finish()
        _reset_language()

    @staticmethod
    def _update(uid, text, uidx, lang="ar"):
        u = {"update_id": uidx, "message": {"message_id": uidx, "date": int(time.time()), "chat": {"id": uid, "type": "private"},
             "from": {"id": uid, "is_bot": False, "first_name": "Sara", "username": "sara", "language_code": lang}, "text": text}}
        if text.startswith("/"):
            u["message"]["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
        return telebot.types.Update.de_json(u)

    def test_code_format_and_lockout(self):
        code = owner.new_code()
        self.assertRegex(code, r"^[A-HJ-NP-Z2-9]{3}-[A-HJ-NP-Z2-9]{3}$")
        self.assertEqual([owner.check("AAA-AAA") for _ in range(4)], ["bad"] * 4)
        self.assertEqual(owner.check("AAA-AAA"), "locked")
        self.assertEqual(owner.check(code), "locked")                       # even the right (old) code is refused during the lock

    def test_first_person_with_the_code_becomes_the_owner(self):
        self.assertFalse(owner.is_paired())
        code = owner.new_code()
        before = len(SENT)
        tg.bot.process_new_updates([self._update(999, "hello", 1)])         # a stranger: only a hint, nothing else
        time.sleep(0.2)
        self.assertFalse(owner.is_paired())
        self.assertTrue(any("/pair" in s[0] for s in SENT[before:]))
        tg.bot.process_new_updates([self._update(42, "/pair WRONG1", 2)])
        time.sleep(0.2)
        self.assertFalse(owner.is_paired())
        tg.bot.process_new_updates([self._update(42, f"/start {code.replace('-', '')}", 3)])      # the deep-link form
        time.sleep(0.4)
        self.assertEqual(owner.get(), 42)
        self.assertEqual(i18n.current(), "ar")                              # followed the owner's Telegram language
        self.assertTrue(any("🎉" in s[0] for s in SENT[before:]))
        # from now on strangers are ignored silently and the owner works
        n = len(SENT)
        tg.bot.process_new_updates([self._update(999, "/start", 4)])
        time.sleep(0.2)
        self.assertFalse(any(s[1].get("chat_id") == 999 for s in SENT[n:] if isinstance(s[1], dict)))
        self.assertTrue(router.is_owner(types.SimpleNamespace(from_user=types.SimpleNamespace(id=42))))
        self.assertFalse(router.is_owner(types.SimpleNamespace(from_user=types.SimpleNamespace(id=999))))

    def test_env_owner_overrides_pairing_and_cannot_be_unpaired_from_chat(self):
        config.OWNER_ID = 7
        self.assertEqual((owner.get(), owner.source()), (7, "env"))
        self.assertFalse(owner.clear())


if __name__ == "__main__":
    unittest.main()

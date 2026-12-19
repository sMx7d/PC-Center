"""Logic tests for PC Headquarters (run from the project folder):  python -m unittest discover -s tests -v
No Telegram / OpenAI / Windows needed: Telegram is replaced by a recorder, Windows-only calls return defaults."""
import atexit
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest

_TEST_DATA_DIR = tempfile.mkdtemp(prefix="hq_test_")
atexit.register(shutil.rmtree, _TEST_DATA_DIR, ignore_errors=True)
os.environ["HQ_DATA_DIR"] = _TEST_DATA_DIR
os.environ.update(TELEGRAM_TOKEN="123456:TEST", OWNER_ID="1", OPENAI_API_KEY="sk-test")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hq import logs  # noqa: E402
logs.setup()
from hq import ai_core, appcatalog, control, features, filesvc, oai, router, scheduler, store, timeutil, tg  # noqa: E402
from hq.ui import admin, apps, files, inbox, main as ui_main, monitor, power, remote  # noqa: E402,F401
from hq.ui import ai as ui_ai, reminders as ui_rem  # noqa: E402,F401

SENT, EDITED = [], []


class FakeMsg:
    message_id = 9
    content_type = "text"

    def __init__(self):
        self.chat = types.SimpleNamespace(id=1)


def _send(chat, text, **kw):
    SENT.append((text, kw))
    return FakeMsg()


tg.bot.send_message = _send
tg.bot.edit_message_text = lambda text, chat, mid, **kw: EDITED.append((text, kw)) or FakeMsg()
tg.bot.answer_callback_query = lambda *a, **k: None
tg.bot.delete_message = lambda *a, **k: None


def press(data: str) -> bool:
    """Dispatch a button press. Returns False if the handler reported an error."""
    n = sum("⚠️ <b>Error</b>" in s[0] for s in SENT)
    c = types.SimpleNamespace(id="x", data=data, from_user=types.SimpleNamespace(id=1), message=FakeMsg())
    router.dispatch(c)
    return sum("⚠️ <b>Error</b>" in s[0] for s in SENT) == n


class TimeTests(unittest.TestCase):
    def test_relative_and_clock(self):
        for text in ("30m", "1h30m", "in 2 hours", "45s", "18:30", "6pm", "tomorrow 09:00", "2030-01-02 08:00"):
            self.assertGreater(timeutil.parse_when(text), 0, text)
        ts, rest = timeutil.parse_when_prefix("1h30m check the oven")
        self.assertEqual(rest, "check the oven")
        self.assertAlmostEqual(ts - time.time(), 5400, delta=5)

    def test_rejects_garbage(self):
        for text in ("banana", "5 more apples", ""):
            with self.assertRaises(ValueError):
                timeutil.parse_when_prefix(text)


class StoreAndFeatureTests(unittest.TestCase):
    def test_defaults_merge_and_toggle(self):
        self.assertEqual(store.settings.get("thresholds.cpu"), 90)
        self.assertTrue(features.enabled("power.shutdown"))
        self.assertFalse(features.toggle("power.shutdown"))
        with self.assertRaises(features.FeatureOff):
            features.need("power.shutdown")
        self.assertTrue(features.toggle("power.shutdown"))

    def test_disabled_feature_hides_button_and_blocks_callback(self):
        features.toggle("mon.info")
        try:
            self.assertTrue(press("mo:info"))      # blocked silently with an alert, not an error
            flat = [b.callback_data for row in monitor.kb([monitor.B_if("mon.info", "x", "mo:info")]).keyboard for b in row]
            self.assertEqual(flat, [])
        finally:
            features.toggle("mon.info")


class SchedulerTests(unittest.TestCase):
    def test_fires_and_never_runs_stale_power_jobs(self):
        scheduler.start()
        fired, ran = [], []
        scheduler.HANDLERS["t"] = lambda j: fired.append(j["id"])
        jid = scheduler.add_job("t", time.time() + 0.2)
        from hq import powerctl
        orig = powerctl.do
        powerctl.do = lambda *a, **k: ran.append(1)
        try:
            scheduler.add_job("power", time.time() - 600, {"action": "shutdown"})
            time.sleep(1.3)
        finally:
            powerctl.do = orig
        self.assertEqual(fired, [jid])
        self.assertEqual(ran, [])


class CatalogTests(unittest.TestCase):
    RAW = {"apps": [{"name": "Brave", "appid": "{X}\\Brave\\brave.exe"}, {"name": "WhatsApp", "appid": "5319275A.WhatsApp!App"},
                    {"name": "Visual Studio Code", "appid": "{X}\\Code.exe"}, {"name": "Steam Uninstall", "appid": "u.exe"}],
           "links": [{"name": "Brave", "lnk": "C:\\Menu\\Brave.lnk", "target": "C:\\Brave\\brave.exe"},
                     {"name": "Docs", "lnk": "C:\\Menu\\Docs.lnk", "target": "C:\\Docs"}]}

    def setUp(self):
        appcatalog._apps, appcatalog._loaded = appcatalog.build(self.RAW), True

    def test_build_filters_junk_and_maps_exe(self):
        names = [e["name"] for e in appcatalog.apps()]
        self.assertNotIn("Steam Uninstall", names)
        self.assertNotIn("Docs", names)
        self.assertEqual(appcatalog.find_by_name("Brave")["exe"], "brave.exe")
        self.assertTrue(appcatalog.find_by_name("WhatsApp")["launch"].startswith("shell:AppsFolder"))

    def test_matching(self):
        for query, expected in (("whats app", "WhatsApp"), ("vsc", "Visual Studio Code"), ("brave", "Brave")):
            entry, _ = appcatalog.best_match(query)
            self.assertEqual(entry and entry["name"], expected, query)
        self.assertEqual(appcatalog.best_match("zzzzzz"), (None, []))

    def test_resolve_launch_needs_no_path(self):
        self.assertTrue(appcatalog.resolve_launch({"label": "Brave", "exe": "brave.exe", "path": ""}).endswith("Brave.lnk"))
        self.assertEqual(appcatalog.resolve_launch({"label": "X", "exe": "x.exe", "path": "D:\\x.exe"}), "D:\\x.exe")

    def test_ai_launch_tool(self):
        launched = []
        orig = control.launch
        control.launch = lambda t, as_user=None: launched.append(t)
        try:
            self.assertTrue(ai_core.t_launch({"target": "whats app"}, ai_core.Run("chat"))["ok"])
        finally:
            control.launch = orig
        self.assertTrue(launched[0].startswith("shell:AppsFolder"))


class SafetyTests(unittest.TestCase):
    def test_shell_confirmation_classifier(self):
        for cmd in ("del C:\\x.txt", "Get-ChildItem | Remove-Item", "reg add HKLM\\x", "echo hi > f.txt", "shutdown /s", "format D:"):
            self.assertTrue(ai_core.shell_needs_confirm(cmd, False), cmd)
        for cmd in ("Get-Process", "ipconfig /all", "whoami", "Get-Service | Where Name -eq x"):
            self.assertFalse(ai_core.shell_needs_confirm(cmd, False), cmd)
        self.assertTrue(ai_core.shell_needs_confirm("whoami", True))

    def test_tool_schemas_are_valid_json(self):
        names = [s["name"] for s in ai_core.SCHEMAS]
        self.assertEqual(len(names), len(set(names)))
        for s in ai_core.SCHEMAS:
            json.dumps(s)
            self.assertFalse(s["strict"])

    def test_typed_text_is_not_written_to_audit_log(self):
        ai_core.TOOLS["type_text"], orig = (lambda a, r: {"ok": True}), ai_core.TOOLS["type_text"]
        try:
            ai_core.execute_tool("type_text", json.dumps({"text": "hunter2-secret"}), ai_core.Run("chat"))
        finally:
            ai_core.TOOLS["type_text"] = orig
        self.assertNotIn("hunter2", logs.AUDIT_LOG.read_text(encoding="utf-8"))

    def test_callback_data_limit(self):
        with self.assertRaises(ValueError):
            router.B("x", "a" * 70)

    def test_explorer_cannot_be_autokilled(self):
        self.assertIn("explorer.exe", control.NEVER_AUTOKILL)


class TelegramTests(unittest.TestCase):
    def test_every_menu_opens_without_error(self):
        for data in ("m:main", "pw:menu", "pw:ask:shutdown", "pw:safe", "pw:tm", "pw:list", "mo:menu", "mo:info", "mo:disks",
                     "wt:menu", "wt:app:0", "wt:add", "wt:cat:0", "rc:menu", "rc:keys", "rc:open", "rc:apps:0", "fl:menu",
                     "ai:menu", "rm:menu", "ad:menu", "ad:ft:0", "ad:ft:4", "ad:al", "ad:th", "ad:ai", "ad:rp", "ad:paths",
                     "ad:misc", "ad:logs", "ad:backup", "ad:restart", "ad:stop"):
            self.assertTrue(press(data), data)

    def test_mute_modes(self):
        store.settings.set("alerts.mute", True)
        self.assertTrue(tg.mute_active())
        store.settings.set("alerts.mute", False)
        self.assertFalse(tg.mute_active())
        store.settings.set("alerts.mute_until", time.time() + 60)
        self.assertTrue(tg.mute_active())
        store.settings.set("alerts.mute_until", 0)

    def test_plain_text_fallback_really_disables_html(self):
        calls = []

        def flaky(chat, text, **kw):
            calls.append(kw.get("parse_mode", "<unset>"))
            if len(calls) == 1:
                raise tg.apihelper.ApiTelegramException("sendMessage", None, {"error_code": 400, "description": "can't parse entities"})
            return FakeMsg()
        orig, tg.bot.send_message = tg.bot.send_message, flaky
        try:
            tg.send("<b>broken <i>html</b>")
        finally:
            tg.bot.send_message = orig
        self.assertEqual(calls[-1], "")      # "" (not None!) switches the default HTML mode off

    def test_pending_prompt_is_disarmed_by_a_menu_press(self):
        got = []
        router.ask("name?", lambda m: got.append(m.text))
        press("rc:menu")
        self.assertIsNone(router.take_pending(1, "text"))
        router.ask("name?", lambda m: got.append(m.text))
        self.assertIsNotNone(router.take_pending(1, "text"))

    def test_stale_messages_are_ignored(self):
        self.assertTrue(inbox._stale(types.SimpleNamespace(date=int(time.time()) - 3600)))
        self.assertFalse(inbox._stale(types.SimpleNamespace(date=int(time.time()))))


class AIControllerTests(unittest.TestCase):
    def test_tool_loop_with_denied_shutdown(self):
        class Item:
            def __init__(self, **kw): self.__dict__.update(kw)

        class Resp:
            def __init__(self, output, text="", rid="r"): self.output, self.output_text, self.id = output, text, rid
        calls = []

        def fake_create(**kw):
            calls.append(kw)
            if len(calls) == 1:
                return Resp([Item(type="function_call", name="power", arguments='{"action":"shutdown"}', call_id="c1")], rid="r1")
            return Resp([Item(type="message")], text="Shutdown was denied.", rid="r2")
        orig_create, oai.create = oai.create, fake_create
        run = ai_core.Run("chat")
        threading.Thread(target=lambda: [time.sleep(0.2), ai_core.resolve_confirm(next(iter(ai_core._CONFIRMS)), False)], daemon=True).start()
        try:
            answer = ai_core.controller(run, "shut down")
        finally:
            oai.create = orig_create
        self.assertEqual(answer, "Shutdown was denied.")
        self.assertEqual(calls[1]["previous_response_id"], "r1")
        self.assertIn("denied", calls[1]["input"][0]["output"])

    def test_chat_only_sends_no_tools(self):
        store.settings.set("ai.chat_only", True)
        try:
            self.assertEqual(ai_core._tools_for_request(), [])
        finally:
            store.settings.set("ai.chat_only", False)


class FileTests(unittest.TestCase):
    def test_resolve_and_search(self):
        from pathlib import Path
        self.assertEqual(filesvc.resolve("downloads\\x.pdf").name, "x.pdf")
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "report.pdf"), "w", encoding="utf-8"):
                pass
            orig_roots = filesvc.search_roots
            filesvc.search_roots = lambda: [Path(d)]
            try:
                self.assertIn("report.pdf", [p.name for p in filesvc.search("report")])
                self.assertIn("report.pdf", [p.name for p in filesvc.search("*.pdf")])
            finally:
                filesvc.search_roots = orig_roots


if __name__ == "__main__":
    unittest.main()

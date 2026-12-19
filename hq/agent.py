"""Desktop agent: OpenAI computer-use loop that sees the screen and clicks/types.

Ported from your PC controller script. Changes:
  * model / API key come from .env (OPENAI_MODEL / OPENAI_API_KEY)
  * screen size auto-detected (DPI-aware) instead of hard-coded 1920x1080
  * progress goes to Telegram (edited status message) + log file, with a Stop button
  * hard limits: max steps, max minutes, stuck-screen detection, lock-screen detection
  * old sessions are cleaned up automatically
  * auto-maximize only touches normal windows (skips dialogs, tool windows and fullscreen games)
  * model safety checks are shown to you in Telegram instead of being ignored
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import random
import re
import shutil
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from . import config, i18n, inputctl, oai, winapi
from .i18n import t
from .logs import audit, log

COMPUTER_TOOL = {"type": "computer"}

ACTION_DELAY = {
    "click": (0.12, 0.30), "double_click": (0.15, 0.35), "move": (0.03, 0.10), "type": (0.05, 0.15),
    "keypress": (0.12, 0.30), "scroll": (0.08, 0.20), "drag": (0.25, 0.55), "wait": (0.0, 0.0),
    "screenshot": (0.0, 0.0),
}
MAX_WAIT_SEC = 10.0


def to_plain(obj: Any) -> Dict:
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if hasattr(obj, "__dict__"):
        return dict(obj.__dict__)
    return {}


def extract_thinking(response: Any) -> str:
    """Pull the reasoning summary out of a response."""
    if not response:
        return ""
    try:
        for item in (getattr(response, "output", []) or []):
            if getattr(item, "type", None) == "reasoning" or hasattr(item, "summary"):
                summaries = getattr(item, "summary", []) or []
                if isinstance(summaries, str):
                    return summaries.strip()
                parts = []
                for s in summaries:
                    t = s.text if hasattr(s, "text") else (s.get("text", "") if isinstance(s, dict) else str(s))
                    if t and t.strip():
                        parts.append(t.strip())
                if parts:
                    return " ".join(parts)
    except Exception:
        pass
    r_obj = getattr(response, "reasoning", None)
    if r_obj is not None:
        for attr in ("text", "content", "summary"):
            v = getattr(r_obj, attr, None)
            if isinstance(v, str) and v.strip():
                return v.strip()
    return ""


def thinking_to_filename(thinking: str, max_len: int = 55) -> str:
    if not thinking:
        return "no_thinking"
    first = re.split(r"[.!?\n]", thinking)[0].strip()
    safe = re.sub(r"[^\w\s-]", " ", first)
    safe = re.sub(r"\s+", "_", safe).strip("_")
    return (safe[:max_len] or "thinking").lower()


def extract_computer_call(response: Any) -> Optional[Any]:
    for item in (getattr(response, "output", []) or []):
        if getattr(item, "type", None) == "computer_call":
            return item
    return None


PROMPTS_DIR = config.BASE_DIR / "prompts"
_FALLBACK_PROMPT = ("You are an expert Windows 11 desktop automation agent. You see and control a {W}x{H} primary monitor "
                    "via screenshots and actions (coordinates map 1:1 to pixels). Work in small steps, click the centre of "
                    "targets, finish with a short {LANG} summary. {MAXIMIZE_RULES}")


def _read_prompt(name: str) -> str:
    try:
        return (PROMPTS_DIR / name).read_text(encoding="utf-8")
    except OSError:
        return ""


def system_prompt() -> str:
    """prompts/agent_system.md + your own rules from prompts/agent_extra.md (optional)."""
    base = _read_prompt("agent_system.md") or _FALLBACK_PROMPT
    extra = re.sub(r"<!--.*?-->", "", _read_prompt("agent_extra.md"), flags=re.S).strip()
    if extra:
        base += "\n\n" + "━" * 55 + "\nOWNER'S EXTRA RULES\n" + "━" * 55 + "\n" + extra + "\n"
    return base


MAXIMIZE_AUTO = ("• NEVER send keypress [\"win\",\"up\"] — causes half-screen snap.\n"
                 "• The system maximizes normal windows after every step automatically.")
MAXIMIZE_MANUAL = ("• Windows are NOT maximized automatically. Use the maximize button in the title bar when you need room.\n"
                   "• NEVER send keypress [\"win\",\"up\"] — causes half-screen snap.")


def build_prompt(task: str, w: int, h: int) -> str:
    sp = (system_prompt().replace("{W}", str(w)).replace("{H}", str(h)).replace("{WM}", str(w - 1))
          .replace("{HM}", str(h - 1)).replace("{LANG}", i18n.agent_language())
          .replace("{MAXIMIZE_RULES}", MAXIMIZE_AUTO if config.AGENT_AUTO_MAXIMIZE else MAXIMIZE_MANUAL))
    bar = "━" * 55
    return (f"{sp}\n\n{bar}\nTASK\n{bar}\n{task}\n\n{bar}\nCURRENT SCREEN\n{bar}\n"
            "The screenshot above shows the current screen state.\n"
            "Analyze it carefully, then execute the task step by step.\n")


class DesktopAgent:
    """One agent run. Create, call run(), read the returned dict."""

    def __init__(self, task: str, cancel: threading.Event,
                 on_update: Callable[[int, str], None] | None = None,
                 confirm: Callable[[str, str], bool] | None = None):
        self.task = task
        self.cancel = cancel
        self.on_update = on_update or (lambda step, text: None)
        self.confirm = confirm
        self.w, self.h = winapi.primary_size()
        self.session_dir = ""
        self.action_log: List[Dict] = []
        self.n_actions = 0

    # ── session / screenshots ────────────────────────────────────────────────
    def _init_session(self) -> None:
        if not config.AGENT_SAVE_SESSIONS:
            return
        try:
            root = config.SESSIONS_DIR
            root.mkdir(parents=True, exist_ok=True)
            dirs = sorted([d for d in root.iterdir() if d.is_dir()], key=lambda d: d.name)
            for old in dirs[: max(0, len(dirs) - config.AGENT_KEEP_SESSIONS + 1)]:
                shutil.rmtree(old, ignore_errors=True)
            path = root / time.strftime("%Y%m%d_%H%M%S")
            path.mkdir(parents=True, exist_ok=True)
            self.session_dir = str(path)
        except Exception:
            log.exception("could not create agent session dir")

    def _save(self, b64: str, step: int, label: str) -> None:
        if not self.session_dir:
            return
        try:
            with open(os.path.join(self.session_dir, f"step{step:03d}_{label}.png"), "wb") as f:
                f.write(base64.b64decode(b64))
        except Exception as e:
            log.warning("save screenshot failed: %s", e)

    def _capture(self) -> str:
        import mss
        import mss.tools
        with (getattr(mss, "MSS", None) or mss.mss)() as sct:
            img = sct.grab({"left": 0, "top": 0, "width": self.w, "height": self.h})
            png = mss.tools.to_png(img.rgb, img.size)
        return base64.b64encode(png).decode()

    # ── window management ────────────────────────────────────────────────────
    def _maximize_if_needed(self) -> None:
        if not config.AGENT_AUTO_MAXIMIZE:
            return
        fg = winapi.foreground()
        if not fg or winapi.is_shell_window(fg):
            return
        hwnd = fg["hwnd"]
        if winapi.is_zoomed(hwnd) or winapi.covers_screen(hwnd) or not winapi.can_maximize(hwnd):
            return
        winapi.maximize(hwnd)
        time.sleep(0.15)

    # ── actions ──────────────────────────────────────────────────────────────
    def _clamp(self, x: Any, y: Any) -> tuple[int, int]:
        x = self.w // 2 if x is None else x
        y = self.h // 2 if y is None else y
        return max(0, min(int(x), self.w - 1)), max(0, min(int(y), self.h - 1))

    def _execute(self, action: Any) -> None:
        p = inputctl.pag()
        action = to_plain(action)
        atype = action.get("type", "unknown")
        self.action_log.append({"t": atype})
        try:
            if atype == "click":
                x, y = self._clamp(action.get("x", self.w // 2), action.get("y", self.h // 2))
                p.click(x=x, y=y, button=action.get("button", "left"))
            elif atype == "double_click":
                x, y = self._clamp(action.get("x", self.w // 2), action.get("y", self.h // 2))
                p.doubleClick(x=x, y=y, button=action.get("button", "left"))
            elif atype == "move":
                x, y = self._clamp(action.get("x", self.w // 2), action.get("y", self.h // 2))
                p.moveTo(x, y, duration=random.uniform(0.06, 0.16))
            elif atype == "drag":
                path = action.get("path")
                if path and isinstance(path, list) and len(path) >= 2:
                    s, e = to_plain(path[0]), to_plain(path[-1])
                    sx, sy = self._clamp(s.get("x", 0), s.get("y", 0))
                    ex, ey = self._clamp(e.get("x", 0), e.get("y", 0))
                else:
                    sx, sy = self._clamp(action.get("startX", 0), action.get("startY", 0))
                    ex, ey = self._clamp(action.get("x", 0), action.get("y", 0))
                p.moveTo(sx, sy, duration=0.08)
                p.dragTo(ex, ey, duration=random.uniform(0.15, 0.40), button=action.get("button", "left"))
            elif atype == "type":
                inputctl.type_text(action.get("text", ""))
            elif atype == "keypress":
                keys = [inputctl.norm_key(k) for k in action.get("keys", [])]
                if keys:
                    if any(k == "enter" for k in keys):
                        time.sleep(random.uniform(0.15, 0.32))
                    inputctl.press(keys)
            elif atype == "scroll":
                amount = int(action.get("scroll_y") or action.get("scrollY") or 0) * -1   # model: +down, OS: -down
                if 0 < abs(amount) < 10:
                    amount *= 120
                sx, sy = action.get("x"), action.get("y")
                if sx is not None and sy is not None:
                    cx, cy = self._clamp(sx, sy)
                    p.moveTo(cx, cy)
                    time.sleep(0.04)
                if amount:
                    p.scroll(amount)
                hx = int(action.get("scroll_x", action.get("scrollX", 0)) or 0)
                if hx:
                    p.hscroll(hx * (120 if abs(hx) < 10 else 1))
            elif atype == "switch_language":
                p.hotkey("alt", "shift")
                time.sleep(0.28)
            elif atype == "wait":
                time.sleep(min(float(action.get("seconds") or 2.0), MAX_WAIT_SEC))
            elif atype == "screenshot":
                pass   # captured automatically after each step
            else:
                log.warning("agent: unknown action type %s", atype)
        except inputctl.ScreenLocked:
            raise
        except Exception as e:
            if type(e).__name__ == "FailSafeException":
                self.cancel.set()
                raise
            log.warning("agent action %s failed: %s", atype, e)
        lo, hi = ACTION_DELAY.get(atype, (0.10, 0.28))
        if hi > 0:
            time.sleep(random.uniform(lo, hi))

    # ── API ──────────────────────────────────────────────────────────────────
    def _first_call(self, b64: str) -> Any:
        return oai.create(
            tools=[COMPUTER_TOOL], reasoning=oai.reasoning(summary=True), truncation="auto",
            input=[{"role": "user", "content": [
                {"type": "input_text", "text": build_prompt(self.task, self.w, self.h)},
                {"type": "input_image", "image_url": f"data:image/png;base64,{b64}", "detail": "high"},
            ]}])

    def _continue(self, response: Any, call_id: str, b64: str, ack: list | None) -> Any:
        item: dict = {"call_id": call_id, "type": "computer_call_output",
                      "output": {"type": "computer_screenshot", "image_url": f"data:image/png;base64,{b64}",
                                 "detail": "original"}}
        if ack:
            item["acknowledged_safety_checks"] = ack
        return oai.create(tools=[COMPUTER_TOOL], reasoning=oai.reasoning(summary=True),
                          previous_response_id=response.id, input=[item], truncation="auto")

    # ── main loop ────────────────────────────────────────────────────────────
    def run(self) -> dict:
        inputctl.ensure_unlocked()
        p = inputctl.pag()
        p.FAILSAFE = False
        p.moveTo(self.w // 2, self.h // 2)      # neutral start position (never leaves the mouse in the corner)
        time.sleep(0.25)
        p.FAILSAFE = True                        # from now on: slam the mouse into the TOP-LEFT corner to abort
        try:
            return self._run()
        finally:
            p.FAILSAFE = False
            inputctl.release_modifiers()

    def _run(self) -> dict:
        audit("agent_start", task=self.task)
        self._init_session()
        init_b64 = self._capture()
        self._save(init_b64, 0, "first_pic")
        response = self._first_call(init_b64)

        step, stuck, prev_hash = 0, 0, ""
        reason, completed, final_text = "", False, ""
        deadline = time.time() + config.AGENT_MAX_MINUTES * 60

        while True:
            step += 1
            if self.cancel.is_set():
                reason = t("agent.reason_stopped")
                break
            if step > config.AGENT_MAX_STEPS:
                reason = t("agent.reason_steps", limit=config.AGENT_MAX_STEPS)
                break
            if time.time() > deadline:
                reason = t("agent.reason_minutes", limit=config.AGENT_MAX_MINUTES)
                break
            if winapi.screen_locked():
                reason = t("agent.reason_locked")
                break

            text = (getattr(response, "output_text", "") or "").strip()
            thinking = extract_thinking(response)
            tag = thinking_to_filename(thinking)
            self.on_update(step, text or thinking)
            if thinking:
                log.info("agent step %d thinking: %s", step, thinking[:300])

            call = extract_computer_call(response)
            if call is None:
                completed, final_text = True, text
                break
            call_id = getattr(call, "call_id", None)
            if not call_id:
                reason = t("agent.reason_no_call_id")
                break

            ack = None
            checks = list(getattr(call, "pending_safety_checks", None) or [])
            if checks:
                desc = "; ".join(f"{getattr(c, 'code', '')}: {getattr(c, 'message', '')}" for c in checks)
                if not (self.confirm and self.confirm(t("agent.safety_title"), desc)):
                    reason = t("agent.reason_safety")
                    break
                ack = [to_plain(c) for c in checks]

            actions = list(getattr(call, "actions", None) or [])
            if not actions and getattr(call, "action", None) is not None:
                actions = [call.action]

            filtered, seen_wait = [], False
            for a in actions:
                ap = to_plain(a)
                if ap.get("type") == "wait":
                    if seen_wait:
                        continue
                    seen_wait = True
                if ap.get("type") == "keypress":
                    if {inputctl.norm_key(k) for k in ap.get("keys", [])} == {"win", "up"}:
                        continue
                filtered.append(a)

            try:
                for a in filtered:
                    if self.cancel.is_set():
                        break
                    self._execute(a)
                    self.n_actions += 1
            except inputctl.ScreenLocked:
                reason = t("agent.reason_locked")
                break
            except Exception as e:
                if type(e).__name__ == "FailSafeException":
                    reason = t("agent.reason_failsafe")
                    break
                raise
            if self.cancel.is_set():
                reason = t("agent.reason_stopped")
                break

            time.sleep(random.uniform(0.40, 0.80))
            self._maximize_if_needed()

            b64 = self._capture()
            h = hashlib.md5(base64.b64decode(b64)).hexdigest()
            self._save(b64, step, tag)
            stuck = stuck + 1 if h == prev_hash else 0
            prev_hash = h
            if stuck >= config.AGENT_MAX_SAME_SCREEN:
                reason = t("agent.reason_stuck")
                break
            response = self._continue(response, call_id, b64, ack)

        if not final_text:
            final_text = (getattr(response, "output_text", "") or "").strip()
        result = {"completed": completed, "text": final_text, "steps": step, "actions": self.n_actions,
                  "reason": reason, "session": self.session_dir, "summary": ""}
        if config.AGENT_FINAL_SUMMARY and not self.cancel.is_set():
            result["summary"] = self._final_summary(final_text, completed, reason)
        audit("agent_end", completed=completed, steps=step, reason=reason)
        return result

    def _final_summary(self, last: str, completed: bool, reason: str) -> str:
        try:
            compact = [{"s": i + 1, "t": e["t"]} for i, e in enumerate(self.action_log)][-60:]
            r = oai.create(
                truncation="auto",
                input=(f"Task: {self.task}\nLast model output: {last}\n"
                       f"Finished normally: {completed}. Stop reason: {reason or 'n/a'}\n"
                       f"Actions taken: {json.dumps(compact, ensure_ascii=False)}\n\n"
                       f"Write a 4-8 line {i18n.agent_language()} summary:\n"
                       "- What was opened/done\n- Whether the task completed\n- Any issues"))
            return (getattr(r, "output_text", "") or "").strip()
        except Exception as e:
            log.warning("agent summary failed: %s", e)
            return ""

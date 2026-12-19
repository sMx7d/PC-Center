"""Registry of every switchable feature (Admin → Features)."""
from __future__ import annotations

from . import store
from .i18n import t

# id -> (group, label)
FEATURES: dict[str, tuple[str, str]] = {
    # Power
    "power.shutdown": ("⚡ Power", "Shutdown"),
    "power.restart": ("⚡ Power", "Restart"),
    "power.sleep": ("⚡ Power", "Sleep"),
    "power.lock": ("⚡ Power", "Lock screen"),
    "power.monitor": ("⚡ Power", "Monitor on / off"),
    "power.timer": ("⚡ Power", "Timers & scheduled power"),
    "power.safemode": ("⚡ Power", "Restart to Safe Mode"),
    # Monitoring
    "mon.info": ("📊 Monitor", "System info"),
    "mon.top": ("📊 Monitor", "Top processes"),
    "mon.disks": ("📊 Monitor", "Disk space"),
    "mon.speedtest": ("📊 Monitor", "Speedtest"),
    "mon.window": ("📊 Monitor", "Active window"),
    "mon.attention": ("📊 Monitor", "Needs-attention menu"),
    "alert.cpu": ("🔔 Alerts", "High CPU alert"),
    "alert.ram": ("🔔 Alerts", "High RAM alert"),
    "alert.internet": ("🔔 Alerts", "Internet down / up"),
    "alert.usb": ("🔔 Alerts", "USB plug / unplug"),
    "alert.wake": ("🔔 Alerts", "Woke-from-sleep notice"),
    "alert.report": ("🔔 Alerts", "Scheduled status report"),
    # Apps
    "watch.notify": ("👁 Apps", "App start / stop alerts"),
    "watch.autokill": ("👁 Apps", "Auto-close listed apps"),
    # Remote
    "rc.screenshot": ("🎮 Remote", "Screenshot"),
    "rc.mic": ("🎮 Remote", "Microphone recording"),
    "rc.volume": ("🎮 Remote", "Volume / mute"),
    "rc.media": ("🎮 Remote", "Media keys"),
    "rc.clipboard": ("🎮 Remote", "Clipboard"),
    "rc.type": ("🎮 Remote", "Type text"),
    "rc.keys": ("🎮 Remote", "Hotkeys"),
    "rc.open": ("🎮 Remote", "Open URL / launch app"),
    "rc.kill": ("🎮 Remote", "Kill app / process"),
    "rc.popup": ("🎮 Remote", "Popup message"),
    "rc.tts": ("🎮 Remote", "Text-to-speech"),
    "rc.minimize": ("🎮 Remote", "Minimize all"),
    "rc.closeall": ("🎮 Remote", "Close all windows"),
    # Files
    "files.get": ("📁 Files", "Download from PC"),
    "files.upload": ("📁 Files", "Upload to PC"),
    "files.search": ("📁 Files", "Search files"),
    "files.downloads": ("📁 Files", "Downloads-folder watcher"),
    # AI
    "ai.chat": ("🤖 AI", "Chat / natural language"),
    "ai.voice": ("🤖 AI", "Voice messages"),
    "ai.control": ("🤖 AI", "AI can control the PC (tools)"),
    "ai.agent": ("🤖 AI", "Desktop agent (clicks & typing)"),
    "ai.screen": ("🤖 AI", "What's on my screen"),
    "ai.explain": ("🤖 AI", "Explain process / error"),
    "ai.summary": ("🤖 AI", "Daily AI summary"),
    # Extras
    "extra.reminders": ("✨ Extras", "Reminders"),
    "extra.startup": ("✨ Extras", "Startup notice"),
}


class FeatureOff(Exception):
    """Raised when a disabled feature is used."""

    def __init__(self, fid: str):
        super().__init__(fid)
        self.fid = fid


def enabled(fid: str) -> bool:
    return fid not in (store.settings.get("disabled_features") or [])


def need(fid: str) -> None:
    if not enabled(fid):
        raise FeatureOff(fid)


def toggle(fid: str) -> bool:
    """Flip a feature; returns the new enabled state."""
    def fn(d: dict) -> bool:
        lst = d.setdefault("disabled_features", [])
        if fid in lst:
            lst.remove(fid)
            return True
        lst.append(fid)
        return False
    return store.settings.mutate(fn)


def label(fid: str) -> str:
    """Feature name in the current language."""
    return t(f"feature.{fid}") if fid in FEATURES else fid


def icon(fid: str) -> str:
    """The emoji of the feature's group."""
    return FEATURES.get(fid, ("•",))[0].split()[0]

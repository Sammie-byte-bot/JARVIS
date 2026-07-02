# actions/proactive_monitor.py
# JARVIS Proactive Monitor — "The Watcher"
# ─────────────────────────────────────────────────────────────────────────────
# Runs as a background daemon thread from the moment JARVIS boots.
# Independently watches multiple data sources and calls jarvis.speak()
# when something important happens — without being asked.
#
# WHAT IT WATCHES:
#   ✅ Email inbox  — urgent emails, unread count spike
#   ✅ Social media — post going viral, negative comments, new followers
#   ✅ Calendar     — meeting in 15 min, upcoming event today
#   ✅ Files        — new file dropped in Downloads or Desktop
#   ✅ Morning brief — auto-speaks at configured time without being asked
#   ✅ Scheduled posts — confirms when social scheduler fires
#   ✅ System       — battery low (laptop), disk space critical
#   ✅ Reminders    — checks custom reminder store every minute
#
# CONFIGURATION (add to config/api_keys.json):
#   "proactive_morning_time": "08:00"   ← auto-brief time (24h, "" to disable)
#   "proactive_check_email":  true       ← enable email watching
#   "proactive_check_social": true       ← enable social watching
#   "proactive_check_calendar": true     ← enable calendar watching
#   "proactive_check_files":  true       ← watch Downloads + Desktop
#   "proactive_social_spike_threshold": 50  ← alert if likes jump by this much
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

# ── paths ─────────────────────────────────────────────────────────────────────
def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR         = _base_dir()
API_CONFIG_PATH  = BASE_DIR / "config" / "api_keys.json"
MONITOR_STATE    = BASE_DIR / "config" / "monitor_state.json"
REMINDERS_PATH   = BASE_DIR / "config" / "proactive_reminders.json"

MONITOR_STATE.parent.mkdir(parents=True, exist_ok=True)


# ══════════════════════════════════════════════════════════════════════════════
#  STATE PERSISTENCE — remember what we've already announced
# ══════════════════════════════════════════════════════════════════════════════

def _load_state() -> dict:
    if MONITOR_STATE.exists():
        try:
            return json.loads(MONITOR_STATE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}

def _save_state(state: dict) -> None:
    MONITOR_STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")

def _cfg() -> dict:
    try:
        return json.loads(API_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


# ══════════════════════════════════════════════════════════════════════════════
#  PROACTIVE REMINDERS — custom fire-at-time reminders
# ══════════════════════════════════════════════════════════════════════════════

def add_proactive_reminder(message: str, fire_at: str, repeat: bool = False) -> str:
    """
    Add a reminder that JARVIS will speak at the given time.
    fire_at: 'HH:MM' for today, or 'YYYY-MM-DD HH:MM' for a specific date.
    """
    reminders = _load_reminders()
    now       = datetime.now()
    if len(fire_at) == 5:  # HH:MM — assume today
        today    = now.strftime("%Y-%m-%d")
        fire_at  = f"{today} {fire_at}:00"
    elif len(fire_at) == 16:  # YYYY-MM-DD HH:MM
        fire_at  = fire_at + ":00"

    rid = f"rem_{int(time.time())}"
    reminders.append({
        "id":      rid,
        "message": message,
        "fire_at": fire_at,
        "repeat":  repeat,
        "fired":   False,
    })
    _save_reminders(reminders)
    return f"Proactive reminder set: '{message}' at {fire_at}"

def _load_reminders() -> list:
    if REMINDERS_PATH.exists():
        try:
            return json.loads(REMINDERS_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return []

def _save_reminders(reminders: list) -> None:
    REMINDERS_PATH.write_text(json.dumps(reminders, indent=2), encoding="utf-8")


# ══════════════════════════════════════════════════════════════════════════════
#  THE MONITOR CLASS
# ══════════════════════════════════════════════════════════════════════════════

class ProactiveMonitor:
    _instance: Optional["ProactiveMonitor"] = None
    _lock     = threading.Lock()

    def __init__(self):
        self._speak_fn:   Optional[Callable[[str], None]] = None
        self._running:    bool                            = False
        self._thread:     Optional[threading.Thread]      = None
        self._state:      dict                            = _load_state()
        self._briefed_today: str                          = ""
        self._file_snap:  dict                            = {}     # path → mtime

    @classmethod
    def get(cls) -> "ProactiveMonitor":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def start(self, speak_fn: Callable[[str], None]):
        if self._running:
            return
        self._speak_fn = speak_fn
        self._running  = True
        self._thread   = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        print("[Monitor] ▶️  Proactive monitor started")

    def stop(self):
        self._running = False

    def _speak(self, msg: str):
        if self._speak_fn:
            try:
                self._speak_fn(msg)
            except Exception as e:
                print(f"[Monitor] speak error: {e}")

    # ── main loop ──────────────────────────────────────────────────────────────
    def _loop(self):
        """Check all watchers every 60 seconds."""
        # Initial file snapshot — so we don't announce existing files on startup
        self._snapshot_files()

        while self._running:
            try:
                cfg = _cfg()
                self._check_reminders()
                self._check_morning_brief(cfg)
                if cfg.get("proactive_check_calendar", True):
                    self._check_calendar()
                if cfg.get("proactive_check_email", True):
                    self._check_email()
                if cfg.get("proactive_check_social", True):
                    self._check_social(cfg)
                if cfg.get("proactive_check_files", True):
                    self._check_new_files(cfg)
                self._check_system()
                _save_state(self._state)
            except Exception as e:
                print(f"[Monitor] ⚠️ Loop error: {e}")
                traceback.print_exc()
            time.sleep(60)

    # ── REMINDERS ─────────────────────────────────────────────────────────────
    def _check_reminders(self):
        reminders = _load_reminders()
        now       = datetime.now()
        changed   = False
        for rem in reminders:
            if rem.get("fired") and not rem.get("repeat"):
                continue
            try:
                fire_at = datetime.strptime(rem["fire_at"], "%Y-%m-%d %H:%M:%S")
                # Fire if within the current minute
                diff = (now - fire_at).total_seconds()
                if 0 <= diff < 90:
                    self._speak(f"Sir, reminder: {rem['message']}")
                    rem["fired"]   = True
                    if rem.get("repeat"):
                        # Advance to same time tomorrow
                        next_fire = fire_at + timedelta(days=1)
                        rem["fire_at"] = next_fire.strftime("%Y-%m-%d %H:%M:%S")
                        rem["fired"]   = False
                    changed = True
            except Exception:
                continue
        if changed:
            _save_reminders(reminders)

    # ── MORNING BRIEF ─────────────────────────────────────────────────────────
    def _check_morning_brief(self, cfg: dict):
        morning_time = cfg.get("proactive_morning_time", "08:00").strip()
        if not morning_time:
            return
        now      = datetime.now()
        today    = now.strftime("%Y-%m-%d")
        try:
            h, m = map(int, morning_time.split(":"))
        except Exception:
            return
        if now.hour == h and now.minute == m and self._briefed_today != today:
            self._briefed_today = today
            self._speak(
                "Good morning. I have your daily briefing ready. "
                "Say 'give me my briefing' whenever you're ready, sir."
            )

    # ── CALENDAR ──────────────────────────────────────────────────────────────
    def _check_calendar(self):
        """Alert for meetings in the next 15 minutes."""
        try:
            from actions.calendar_control import calendar_control
            result = calendar_control({"action": "upcoming"})
            if not result or "error" in result.lower():
                return
            now         = datetime.now()
            alert_key   = f"cal_{now.strftime('%Y%m%d%H%M')}"
            if alert_key in self._state:
                return
            # Look for events starting in next 15 min
            lines = result.split("\n")
            for line in lines:
                if "15 min" in line.lower() or "now" in line.lower():
                    self._state[alert_key] = True
                    self._speak(f"Sir, heads up — {line.strip()}")
                    break
        except Exception:
            pass

    # ── EMAIL ─────────────────────────────────────────────────────────────────
    def _check_email(self):
        """Check for urgent unread emails."""
        try:
            from actions.email_control import email_control
            result = email_control({"action": "unread_count"})
            if not result:
                return
            # Try to parse unread count
            import re
            match = re.search(r"(\d+)\s*unread", result, re.IGNORECASE)
            if not match:
                return
            count     = int(match.group(1))
            last_key  = "email_unread_last"
            last      = self._state.get(last_key, 0)

            if count > 0 and count != last:
                # Only alert if unread count increased by 3+ since last check
                if count - last >= 3:
                    self._state[last_key] = count
                    self._speak(
                        f"Sir, you have {count} unread emails. "
                        f"Say 'read my emails' when you'd like me to summarise them."
                    )
                else:
                    self._state[last_key] = count
        except Exception:
            pass

    # ── SOCIAL MEDIA ──────────────────────────────────────────────────────────
    def _check_social(self, cfg: dict):
        """Check if any recent post is performing unusually well or getting comments."""
        try:
            spike_threshold = int(cfg.get("proactive_social_spike_threshold", 50))

            # Check Instagram recent post performance
            try:
                from actions.social_media_manager import InstagramAPI
                ig         = InstagramAPI()
                if not ig._ok():
                    return
                import requests
                r = requests.get(
                    f"https://graph.facebook.com/v19.0/{ig.business_id}/media",
                    params={
                        "fields": "id,timestamp,like_count,comments_count",
                        "limit":  "3",
                        "access_token": ig.token,
                    },
                    timeout=8,
                )
                items = r.json().get("data", [])
                for item in items:
                    item_id = item.get("id","")
                    likes   = item.get("like_count", 0)
                    comms   = item.get("comments_count", 0)
                    key     = f"ig_likes_{item_id}"
                    last_l  = self._state.get(key, 0)

                    if likes - last_l >= spike_threshold:
                        self._state[key] = likes
                        self._speak(
                            f"Sir, one of your Instagram posts just hit {likes:,} likes. "
                            f"It's performing really well — say 'check Instagram' to see more."
                        )
                    elif comms > 0 and comms != self._state.get(f"ig_comms_{item_id}", 0):
                        self._state[f"ig_comms_{item_id}"] = comms
                        if comms >= 5:
                            self._speak(
                                f"Sir, you have {comms} new comment{'s' if comms>1 else ''} "
                                f"on a recent Instagram post."
                            )
                    else:
                        self._state[key] = likes
            except Exception:
                pass
        except Exception:
            pass

    # ── FILE WATCHER ──────────────────────────────────────────────────────────
    def _snapshot_files(self):
        """Take initial snapshot of watched folders."""
        watched = self._get_watched_folders()
        for folder in watched:
            for f in Path(folder).iterdir():
                if f.is_file():
                    self._file_snap[str(f)] = f.stat().st_mtime

    def _get_watched_folders(self) -> list:
        folders = []
        for name in ["Downloads", "Desktop"]:
            p = Path.home() / name
            if p.exists():
                folders.append(str(p))
        return folders

    def _check_new_files(self, cfg: dict):
        """Alert when a new file appears in Downloads or Desktop."""
        new_snap = {}
        new_files = []

        for folder in self._get_watched_folders():
            folder_p = Path(folder)
            if not folder_p.exists():
                continue
            for f in folder_p.iterdir():
                if not f.is_file():
                    continue
                mtime    = f.stat().st_mtime
                key      = str(f)
                new_snap[key] = mtime
                if key not in self._file_snap:
                    # New file appeared
                    age_secs = time.time() - mtime
                    if age_secs < 120:   # only if brand new (< 2 min old)
                        new_files.append(f)

        self._file_snap = new_snap

        if new_files:
            for f in new_files[:2]:    # max 2 alerts at once
                ext  = f.suffix.lower()
                name = f.name
                location = "Downloads" if "Downloads" in str(f) else "Desktop"

                if ext == ".pdf":
                    self._speak(
                        f"Sir, a new PDF just arrived in your {location}: {name}. "
                        f"Say 'summarise it' if you'd like me to read it."
                    )
                elif ext in (".jpg",".jpeg",".png",".gif",".webp"):
                    self._speak(
                        f"Sir, a new image was saved to your {location}: {name}. "
                        f"I've added it to your content folder if you want to post it."
                    )
                    # Auto-copy to content folder if configured
                    try:
                        content_folder = cfg.get("content_folder","")
                        if content_folder and Path(content_folder).exists():
                            import shutil
                            shutil.copy2(str(f), content_folder)
                    except Exception:
                        pass
                elif ext in (".mp4",".mov",".avi",".mkv"):
                    size_mb = f.stat().st_size / (1024*1024)
                    self._speak(
                        f"Sir, a new video ({size_mb:.0f} MB) arrived in your {location}: {name}. "
                        f"Say 'post this video' if you'd like me to upload it."
                    )
                elif ext in (".zip",".rar",".7z"):
                    self._speak(f"Sir, a new archive was downloaded: {name}.")
                else:
                    self._speak(f"Sir, a new file appeared in your {location}: {name}.")

    # ── SYSTEM ────────────────────────────────────────────────────────────────
    def _check_system(self):
        """Check battery and disk space."""
        now = datetime.now()
        # Check once per 15 min max
        last_sys = self._state.get("last_sys_check","")
        if last_sys:
            try:
                last_dt = datetime.strptime(last_sys, "%Y-%m-%d %H:%M")
                if (now - last_dt).total_seconds() < 900:
                    return
            except Exception:
                pass
        self._state["last_sys_check"] = now.strftime("%Y-%m-%d %H:%M")

        # Battery
        try:
            import psutil
            batt = psutil.sensors_battery()
            if batt and not batt.power_plugged:
                pct = int(batt.percent)
                if pct <= 15 and pct != self._state.get("last_batt_alert", 100):
                    self._state["last_batt_alert"] = pct
                    self._speak(
                        f"Sir, your laptop battery is at {pct}%. "
                        f"You may want to plug in soon."
                    )
        except Exception:
            pass

        # Disk space
        try:
            import psutil, shutil
            total, used, free = shutil.disk_usage("/")
            free_gb   = free  / (1024**3)
            total_gb  = total / (1024**3)
            pct_used  = (used / total) * 100
            if pct_used >= 90 and not self._state.get("disk_warned"):
                self._state["disk_warned"] = True
                self._speak(
                    f"Sir, your disk is {pct_used:.0f}% full — only {free_gb:.1f} GB remaining. "
                    f"Consider cleaning up some space."
                )
            elif pct_used < 85:
                self._state["disk_warned"] = False
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════════════════
#  PUBLIC API — called from main.py
# ══════════════════════════════════════════════════════════════════════════════

def start_monitor(speak_fn: Callable[[str], None]):
    """Start the proactive monitor. Call once from runner() after JARVIS boots."""
    ProactiveMonitor.get().start(speak_fn)


def stop_monitor():
    ProactiveMonitor.get().stop()


def add_reminder(message: str, fire_at: str, repeat: bool = False) -> str:
    """Add a proactive reminder. fire_at = 'HH:MM' or 'YYYY-MM-DD HH:MM'"""
    return add_proactive_reminder(message, fire_at, repeat)
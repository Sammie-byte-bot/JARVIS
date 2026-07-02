# actions/social_scheduler.py
# JARVIS Social Media Scheduler
# Background thread — runs scheduled posts daily at configured times.
# Jobs persist to disk so they survive restarts.
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import json
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR      = _base_dir()
SCHEDULE_PATH = BASE_DIR / "config" / "social_schedule.json"
HISTORY_PATH  = BASE_DIR / "logs"   / "social_schedule_history.json"

SCHEDULE_PATH.parent.mkdir(parents=True, exist_ok=True)
HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)


# ══════════════════════════════════════════════════════════════════════════════
#  PERSISTENCE
# ══════════════════════════════════════════════════════════════════════════════

def _load_jobs() -> list:
    if SCHEDULE_PATH.exists():
        try:
            return json.loads(SCHEDULE_PATH.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []

def _save_jobs(jobs: list) -> None:
    SCHEDULE_PATH.write_text(json.dumps(jobs, indent=2, ensure_ascii=False), encoding="utf-8")

def _load_history() -> list:
    if HISTORY_PATH.exists():
        try:
            return json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []

def _append_history(entry: dict) -> None:
    history = _load_history()
    history.append({**entry, "ran_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
    if len(history) > 500:
        history = history[-500:]
    HISTORY_PATH.write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")


# ══════════════════════════════════════════════════════════════════════════════
#  JOB SCHEMA
# ══════════════════════════════════════════════════════════════════════════════
#
#  {
#    "id":          "uuid",
#    "platform":    "instagram" | "facebook" | "youtube" | "tiktok" | "whatsapp",
#    "action":      "post" | "image_status" | "video_status",
#    "time":        "09:00",        ← HH:MM 24h
#    "days":        ["mon","tue","wed","thu","fri","sat","sun"] | ["daily"],
#    "content": {
#       "text":        "caption text",
#       "file_path":   "C:/path/to/file.jpg",
#       "topic":       "topic for AI caption generation",
#       "language":    "bilingual",
#       "title":       "YouTube video title",
#       "tags":        ["tag1","tag2"],
#    },
#    "enabled":     true,
#    "last_run":    "2025-01-01 09:00:00" | null,
#    "run_count":   0,
#    "label":       "Morning Instagram post",
#  }


# ══════════════════════════════════════════════════════════════════════════════
#  SCHEDULER ENGINE
# ══════════════════════════════════════════════════════════════════════════════

class SocialScheduler:
    _instance: Optional["SocialScheduler"] = None
    _lock = threading.Lock()

    def __init__(self):
        self._running   = False
        self._thread:   Optional[threading.Thread] = None
        self._post_fn:  Optional[Callable] = None   # injected from social_media_manager
        self._speak_fn: Optional[Callable] = None

    @classmethod
    def get(cls) -> "SocialScheduler":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def start(self, post_fn: Callable = None, speak_fn: Callable = None):
        """Start the background scheduler thread."""
        if self._running:
            return
        self._post_fn  = post_fn
        self._speak_fn = speak_fn
        self._running  = True
        self._thread   = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        print("[Scheduler] ▶️  Social scheduler started")

    def stop(self):
        self._running = False

    def _loop(self):
        """Check every 30 seconds if any job is due."""
        while self._running:
            try:
                self._tick()
            except Exception as e:
                print(f"[Scheduler] ⚠️  Tick error: {e}")
            time.sleep(30)

    def _tick(self):
        now      = datetime.now()
        jobs     = _load_jobs()
        modified = False

        for job in jobs:
            if not job.get("enabled", True):
                continue
            if not self._is_due(job, now):
                continue

            print(f"[Scheduler] ⏰ Running job: {job.get('label', job['id'])}")
            result = self._run_job(job)
            _append_history({
                "job_id":   job["id"],
                "label":    job.get("label", ""),
                "platform": job.get("platform", ""),
                "result":   result,
            })

            job["last_run"]  = now.strftime("%Y-%m-%d %H:%M:%S")
            job["run_count"] = job.get("run_count", 0) + 1
            modified = True

            if self._speak_fn:
                self._speak_fn(
                    f"Scheduled post complete for {job.get('platform', 'social media')}. "
                    f"{result[:120]}"
                )

        if modified:
            _save_jobs(jobs)

    def _is_due(self, job: dict, now: datetime) -> bool:
        """Returns True if this job should run right now (within the current minute)."""
        scheduled_time = job.get("time", "09:00")
        try:
            h, m = map(int, scheduled_time.split(":"))
        except Exception:
            return False

        if now.hour != h or now.minute != m:
            return False

        # Check if already ran this minute
        last_run = job.get("last_run")
        if last_run:
            try:
                lr = datetime.strptime(last_run, "%Y-%m-%d %H:%M:%S")
                if (now - lr).total_seconds() < 60:
                    return False
            except Exception:
                pass

        # Check day-of-week
        days = job.get("days", ["daily"])
        if "daily" in days:
            return True
        day_map = {"mon":0,"tue":1,"wed":2,"thu":3,"fri":4,"sat":5,"sun":6}
        return day_map.get(now.strftime("%a").lower()[:3], -1) in [
            day_map.get(d.lower()[:3], -1) for d in days
        ]

    def _run_job(self, job: dict) -> str:
        """Execute a scheduled job by calling the post function."""
        if not self._post_fn:
            return "No post function registered."
        try:
            platform = job.get("platform", "instagram")
            content  = job.get("content", {})
            action   = job.get("action", "post")

            params = {
                "platform":  platform,
                "action":    action,
                "text":      content.get("text", ""),
                "file_path": content.get("file_path", ""),
                "topic":     content.get("topic", ""),
                "language":  content.get("language", "bilingual"),
                "title":     content.get("title", ""),
                "tags":      content.get("tags", []),
            }
            return self._post_fn(params)
        except Exception as e:
            return f"Job failed: {e}"


# ══════════════════════════════════════════════════════════════════════════════
#  PUBLIC API
# ══════════════════════════════════════════════════════════════════════════════

def add_job(
    platform:  str,
    action:    str,
    time_str:  str,
    content:   dict,
    days:      list  = None,
    label:     str   = "",
    enabled:   bool  = True,
) -> str:
    """Add a recurring scheduled post. Returns job ID."""
    if days is None:
        days = ["daily"]

    # Validate time format
    try:
        h, m = map(int, time_str.split(":"))
        assert 0 <= h <= 23 and 0 <= m <= 59
        time_str = f"{h:02d}:{m:02d}"
    except Exception:
        return f"Invalid time format: '{time_str}'. Use HH:MM (e.g. 09:30)"

    job = {
        "id":        str(uuid.uuid4())[:8],
        "platform":  platform.lower(),
        "action":    action,
        "time":      time_str,
        "days":      days,
        "content":   content,
        "enabled":   enabled,
        "last_run":  None,
        "run_count": 0,
        "label":     label or f"{platform} {action} at {time_str}",
        "created":   datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    jobs = _load_jobs()
    jobs.append(job)
    _save_jobs(jobs)
    return job["id"]


def remove_job(job_id: str) -> str:
    jobs    = _load_jobs()
    before  = len(jobs)
    jobs    = [j for j in jobs if j["id"] != job_id]
    if len(jobs) == before:
        return f"No job found with ID: {job_id}"
    _save_jobs(jobs)
    return f"Job {job_id} removed."


def toggle_job(job_id: str, enabled: bool) -> str:
    jobs = _load_jobs()
    for j in jobs:
        if j["id"] == job_id:
            j["enabled"] = enabled
            _save_jobs(jobs)
            return f"Job {job_id} {'enabled' if enabled else 'disabled'}."
    return f"Job {job_id} not found."


def list_jobs() -> str:
    jobs = _load_jobs()
    if not jobs:
        return "No scheduled social media jobs. Say 'schedule a daily Instagram post' to add one."
    lines = ["Scheduled Social Media Jobs:", "─" * 40]
    for j in jobs:
        status = "✅" if j.get("enabled", True) else "⏸️"
        days   = ", ".join(j.get("days", ["daily"]))
        last   = j.get("last_run") or "never"
        lines.append(
            f"{status} [{j['id']}] {j['label']}\n"
            f"   Platform: {j['platform']} | Action: {j['action']} | "
            f"Time: {j['time']} | Days: {days}\n"
            f"   Last run: {last} | Run count: {j.get('run_count',0)}"
        )
    return "\n".join(lines)


def get_history(limit: int = 20) -> str:
    history = _load_history()
    if not history:
        return "No scheduled posts have run yet."
    recent = history[-limit:][::-1]
    lines  = [
        f"[{e['ran_at']}] {e['platform']} — {e['label']} → {e['result'][:80]}"
        for e in recent
    ]
    return "\n".join(lines)


def start_scheduler(post_fn: Callable = None, speak_fn: Callable = None):
    """Called once at JARVIS startup to start the background scheduler."""
    SocialScheduler.get().start(post_fn=post_fn, speak_fn=speak_fn)

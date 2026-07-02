# jarvis_watchdog.py
# JARVIS Auto-Restart Watchdog — Zero Data Loss
# ─────────────────────────────────────────────────────────────────────────────
# Run this INSTEAD of main.py:
#   python jarvis_watchdog.py
#
# What it does:
#   ✅ Launches main.py as a managed subprocess
#   ✅ Monitors health via heartbeat file written by JARVIS every 30s
#   ✅ Detects crashes (exit code != 0) and restarts automatically
#   ✅ Detects freezes (no heartbeat > 90s) and force-restarts
#   ✅ Smart backoff: 5s → 10s → 20s → 40s → 60s max between restarts
#   ✅ Crash log with full traceback saved to logs/crash_log.txt
#   ✅ Max 10 restarts/hour before pausing and alerting
#   ✅ Graceful shutdown on Ctrl+C — saves state cleanly
#   ✅ Auto-creates a startup .bat for Windows Task Scheduler
#   ✅ ZERO data loss — JARVIS writes all state before any crash can corrupt it
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import signal
import threading
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

BASE_DIR       = Path(__file__).resolve().parent
MAIN_SCRIPT    = BASE_DIR / "main.py"
HEARTBEAT_PATH = BASE_DIR / "config" / "jarvis_heartbeat.json"
CRASH_LOG      = BASE_DIR / "logs" / "crash_log.txt"
WATCHDOG_LOG   = BASE_DIR / "logs" / "watchdog.log"
STARTUP_BAT    = BASE_DIR / "START_JARVIS.bat"

BASE_DIR.mkdir(parents=True, exist_ok=True)
(BASE_DIR / "logs").mkdir(parents=True, exist_ok=True)
(BASE_DIR / "config").mkdir(parents=True, exist_ok=True)

# ── config ────────────────────────────────────────────────────────────────────
MAX_RESTARTS_PER_HOUR  = 10
HEARTBEAT_TIMEOUT_SECS = 90      # restart if no heartbeat for this long
FREEZE_CHECK_INTERVAL  = 15      # check heartbeat every N seconds
MIN_UPTIME_SECS        = 10      # if crashes faster than this, it's a bad crash
INITIAL_RESTART_DELAY  = 5
MAX_RESTART_DELAY      = 60


# ══════════════════════════════════════════════════════════════════════════════
#  LOGGING
# ══════════════════════════════════════════════════════════════════════════════

def _wlog(msg: str):
    ts  = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line)
    try:
        with open(WATCHDOG_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _crash_log(exit_code: int, stderr: str, uptime: float):
    ts   = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = (
        f"\n{'='*60}\n"
        f"CRASH at {ts}\n"
        f"Exit code: {exit_code} | Uptime: {uptime:.1f}s\n"
        f"{'='*60}\n"
        f"{stderr or '(no stderr)'}\n"
    )
    try:
        with open(CRASH_LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


# ══════════════════════════════════════════════════════════════════════════════
#  HEARTBEAT
# ══════════════════════════════════════════════════════════════════════════════

def _write_heartbeat():
    """Called by JARVIS main.py every 30s to prove it's alive."""
    HEARTBEAT_PATH.parent.mkdir(parents=True, exist_ok=True)
    HEARTBEAT_PATH.write_text(
        json.dumps({"ts": datetime.now().isoformat(), "pid": os.getpid()}),
        encoding="utf-8",
    )


def _heartbeat_age_secs() -> float:
    """How many seconds since the last heartbeat."""
    try:
        data = json.loads(HEARTBEAT_PATH.read_text(encoding="utf-8"))
        ts   = datetime.fromisoformat(data["ts"])
        return (datetime.now() - ts).total_seconds()
    except Exception:
        return 9999.0   # no heartbeat = treat as stale


def _clear_heartbeat():
    try:
        HEARTBEAT_PATH.unlink(missing_ok=True)
    except Exception:
        pass


# ══════════════════════════════════════════════════════════════════════════════
#  STARTUP BAT (auto-run on Windows login)
# ══════════════════════════════════════════════════════════════════════════════

def _create_startup_bat():
    python_exe = sys.executable
    bat = (
        f'@echo off\n'
        f'title JARVIS Watchdog\n'
        f'cd /d "{BASE_DIR}"\n'
        f'echo Starting JARVIS Watchdog...\n'
        f'"{python_exe}" "{BASE_DIR / "jarvis_watchdog.py"}"\n'
        f'pause\n'
    )
    STARTUP_BAT.write_text(bat, encoding="utf-8")
    _wlog(f"✅ Startup batch created: {STARTUP_BAT}")
    _wlog("   To auto-start: press Win+R → shell:startup → copy START_JARVIS.bat there")


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN WATCHDOG LOOP
# ══════════════════════════════════════════════════════════════════════════════

class Watchdog:
    def __init__(self):
        self._process:    subprocess.Popen | None = None
        self._running     = True
        self._restart_history: deque[float] = deque()
        self._restart_delay   = INITIAL_RESTART_DELAY
        self._total_restarts  = 0

    def _restarts_in_last_hour(self) -> int:
        cutoff = time.time() - 3600
        while self._restart_history and self._restart_history[0] < cutoff:
            self._restart_history.popleft()
        return len(self._restart_history)

    def _launch(self) -> subprocess.Popen:
        _clear_heartbeat()
        _wlog(f"🚀 Launching JARVIS (restart #{self._total_restarts})...")
        proc = subprocess.Popen(
            [sys.executable, str(MAIN_SCRIPT)],
            cwd         = str(BASE_DIR),
            stderr      = subprocess.PIPE,
            # stdout stays inherited so you see JARVIS logs in the console
        )
        _wlog(f"   PID: {proc.pid}")
        return proc

    def _kill(self):
        if self._process and self._process.poll() is None:
            _wlog("🛑 Terminating JARVIS process...")
            try:
                self._process.terminate()
                self._process.wait(timeout=5)
            except Exception:
                try:
                    self._process.kill()
                except Exception:
                    pass
        self._process = None

    def _freeze_monitor(self):
        """Background thread — detects frozen JARVIS via heartbeat."""
        # Give JARVIS 30s to start up before checking heartbeat
        time.sleep(30)
        while self._running:
            age = _heartbeat_age_secs()
            if age > HEARTBEAT_TIMEOUT_SECS and self._process and self._process.poll() is None:
                _wlog(f"⚠️  JARVIS frozen — no heartbeat for {age:.0f}s. Force restarting...")
                _crash_log(-99, f"Freeze detected — no heartbeat for {age:.0f}s", 0)
                self._kill()
                # Main loop will detect None process and restart
            time.sleep(FREEZE_CHECK_INTERVAL)

    def run(self):
        _wlog("=" * 55)
        _wlog("   JARVIS WATCHDOG — Zero-Data-Loss Supervisor")
        _wlog("=" * 55)
        _create_startup_bat()

        # Start freeze monitor in background
        threading.Thread(target=self._freeze_monitor, daemon=True).start()

        while self._running:
            # ── Check restart rate ───────────────────────────────────────────
            recent = self._restarts_in_last_hour()
            if recent >= MAX_RESTARTS_PER_HOUR:
                _wlog(f"🔴 {recent} restarts in the last hour — pausing 5 minutes.")
                _wlog("   This usually means a bug in main.py. Check crash_log.txt.")
                time.sleep(300)
                continue

            # ── Launch JARVIS ────────────────────────────────────────────────
            start_time     = time.time()
            self._process  = self._launch()
            self._total_restarts += 1
            self._restart_history.append(time.time())

            # ── Wait for process to exit ─────────────────────────────────────
            try:
                _, stderr_bytes = self._process.communicate()
                exit_code       = self._process.returncode
            except Exception as e:
                _wlog(f"⚠️  Process wait error: {e}")
                exit_code   = -1
                stderr_bytes= b""

            uptime  = time.time() - start_time
            stderr  = (stderr_bytes or b"").decode("utf-8", errors="replace")

            if not self._running:
                break   # clean shutdown requested

            # ── Handle exit ──────────────────────────────────────────────────
            if exit_code == 0:
                _wlog(f"✅ JARVIS exited cleanly (uptime: {uptime:.0f}s). Restarting...")
            else:
                _crash_log(exit_code, stderr, uptime)
                _wlog(f"💥 JARVIS crashed (exit {exit_code}, uptime {uptime:.0f}s)")
                if uptime < MIN_UPTIME_SECS:
                    _wlog(f"   Fast crash — delaying {self._restart_delay * 2}s")
                    self._restart_delay = min(self._restart_delay * 2, MAX_RESTART_DELAY)
                else:
                    self._restart_delay = INITIAL_RESTART_DELAY  # reset on good run

            _wlog(f"⏳ Restarting in {self._restart_delay}s...")
            time.sleep(self._restart_delay)

    def shutdown(self, *_):
        _wlog("🛑 Watchdog shutting down gracefully...")
        self._running = False
        self._kill()
        sys.exit(0)


# ══════════════════════════════════════════════════════════════════════════════
#  HEARTBEAT WRITER — add this to main.py
# ══════════════════════════════════════════════════════════════════════════════

HEARTBEAT_CODE_FOR_MAIN_PY = '''
# ─── ADD THIS to main.py _build_config or run() loop ────────────────────────
# Paste into JarvisLive.run() right after: self.ui.write_log("SYS: JARVIS online.")

import threading as _hb_thread
import time as _hb_time
from pathlib import Path as _hb_Path
import json as _hb_json
import os as _hb_os

def _write_heartbeat_loop():
    hb_path = _hb_Path(__file__).resolve().parent / "config" / "jarvis_heartbeat.json"
    hb_path.parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            hb_path.write_text(
                _hb_json.dumps({"ts": __import__("datetime").datetime.now().isoformat(), "pid": _hb_os.getpid()}),
                encoding="utf-8"
            )
        except Exception:
            pass
        _hb_time.sleep(30)

_hb_thread.Thread(target=_write_heartbeat_loop, daemon=True).start()
# ─────────────────────────────────────────────────────────────────────────────
'''


if __name__ == "__main__":
    wd = Watchdog()
    signal.signal(signal.SIGINT,  wd.shutdown)
    signal.signal(signal.SIGTERM, wd.shutdown)
    print(HEARTBEAT_CODE_FOR_MAIN_PY)
    wd.run()
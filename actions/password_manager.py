"""
actions/password_manager.py
─────────────────────────────────────────────────────────────────────────────
JARVIS Password Manager  (replaces face_recognition_manager.py)

• Set / change the startup password
• Verify a password attempt
• Enable / disable the gate
• Logs every access attempt to logs/password_log.json

Password is stored as a bcrypt hash in config/password.json.
If bcrypt is unavailable, falls back to SHA-256 (still salted).

Dependencies (optional but recommended):
    pip install bcrypt
─────────────────────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
import time
from datetime import datetime
from pathlib import Path

# ── paths ──────────────────────────────────────────────────────────────────
def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR      = _base_dir()
CONFIG_DIR    = BASE_DIR / "config"
PASSWORD_PATH = CONFIG_DIR / "password.json"
LOG_DIR       = BASE_DIR / "logs"
PASSWORD_LOG  = LOG_DIR / "password_log.json"

CONFIG_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)


# ── bcrypt / fallback ──────────────────────────────────────────────────────
try:
    import bcrypt
    _USE_BCRYPT = True
except ImportError:
    _USE_BCRYPT = False
    print("[PasswordManager] ℹ️  bcrypt not found — using SHA-256 fallback. "
          "Run: pip install bcrypt  for stronger hashing.")


def _hash_password(plain: str) -> dict:
    """Return a storable dict with the hashed credential."""
    if _USE_BCRYPT:
        hashed = bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()
        return {"method": "bcrypt", "hash": hashed}
    else:
        salt   = secrets.token_hex(32)
        digest = hashlib.sha256((salt + plain).encode()).hexdigest()
        return {"method": "sha256", "salt": salt, "hash": digest}


def _verify_hash(plain: str, stored: dict) -> bool:
    method = stored.get("method", "sha256")
    if method == "bcrypt" and _USE_BCRYPT:
        return bcrypt.checkpw(plain.encode(), stored["hash"].encode())
    # SHA-256 fallback
    salt   = stored.get("salt", "")
    digest = hashlib.sha256((salt + plain).encode()).hexdigest()
    return secrets.compare_digest(digest, stored["hash"])


# ══════════════════════════════════════════════════════════════════════════
#  STORAGE HELPERS
# ══════════════════════════════════════════════════════════════════════════

def _load_config() -> dict:
    if PASSWORD_PATH.exists():
        try:
            return json.loads(PASSWORD_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_config(cfg: dict) -> None:
    PASSWORD_PATH.write_text(
        json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def is_password_set() -> bool:
    cfg = _load_config()
    return bool(cfg.get("credential"))


def is_gate_enabled() -> bool:
    cfg = _load_config()
    # Gate is enabled by default once a password is set
    return cfg.get("gate_enabled", True) and is_password_set()


# ── log ────────────────────────────────────────────────────────────────────

def _log_attempt(success: bool, note: str = "") -> None:
    try:
        log = []
        if PASSWORD_LOG.exists():
            try:
                log = json.loads(PASSWORD_LOG.read_text(encoding="utf-8"))
            except Exception:
                log = []
        log.append({
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "success":   success,
            "note":      note,
        })
        if len(log) > 500:
            log = log[-500:]
        PASSWORD_LOG.write_text(
            json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    except Exception:
        pass


# ══════════════════════════════════════════════════════════════════════════
#  CORE FUNCTIONS
# ══════════════════════════════════════════════════════════════════════════

def set_password(new_password: str) -> str:
    """Hash and store a new password. Replaces any existing one."""
    new_password = new_password.strip()
    if len(new_password) < 4:
        return "Password must be at least 4 characters."

    cfg = _load_config()
    cfg["credential"]   = _hash_password(new_password)
    cfg["gate_enabled"] = True
    cfg["set_at"]       = datetime.now().isoformat()
    _save_config(cfg)
    _log_attempt(True, note="password_set")
    return "Password set successfully. The gate will be active on next startup."


def verify_password(attempt: str) -> bool:
    """Returns True if attempt matches the stored password."""
    cfg        = _load_config()
    credential = cfg.get("credential")
    if not credential:
        # No password set — always pass
        return True

    ok = _verify_hash(attempt.strip(), credential)
    _log_attempt(ok, note="startup_check")
    return ok


def change_password(old_password: str, new_password: str) -> str:
    if not verify_password(old_password):
        return "Current password is incorrect."
    return set_password(new_password)


def disable_gate() -> str:
    cfg = _load_config()
    cfg["gate_enabled"] = False
    _save_config(cfg)
    _log_attempt(True, note="gate_disabled")
    return "Password gate disabled. JARVIS will boot without verification."


def enable_gate() -> str:
    if not is_password_set():
        return "No password is set yet. Ask me to set a password first."
    cfg = _load_config()
    cfg["gate_enabled"] = True
    _save_config(cfg)
    return "Password gate enabled."


def get_log(limit: int = 20) -> str:
    if not PASSWORD_LOG.exists():
        return "No access attempts logged yet."
    try:
        log    = json.loads(PASSWORD_LOG.read_text(encoding="utf-8"))
        recent = log[-limit:][::-1]
        lines  = [
            f"[{e['timestamp']}] {'✅' if e['success'] else '❌'} {e.get('note', '')}"
            for e in recent
        ]
        return "\n".join(lines)
    except Exception as exc:
        return f"Could not read log: {exc}"


# ══════════════════════════════════════════════════════════════════════════
#  JARVIS ACTION ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════

def password_manager(
    parameters: dict,
    player=None,
    speak=None,
) -> str:
    """
    Called by main.py _execute_tool when tool name == 'password_manager'.

    parameters keys:
        action       : set | change | disable | enable | log
        password     : the new (or current) password
        old_password : required for 'change'
    """
    action       = parameters.get("action", "set").lower()
    password     = parameters.get("password", "").strip()
    old_password = parameters.get("old_password", "").strip()

    try:
        if action == "set":
            if not password:
                return "Please provide a password."
            return set_password(password)

        elif action == "change":
            if not old_password or not password:
                return "Please provide both the current and new password."
            return change_password(old_password, password)

        elif action == "disable":
            return disable_gate()

        elif action == "enable":
            return enable_gate()

        elif action == "log":
            limit = int(parameters.get("limit", 20))
            return get_log(limit)

        else:
            return (f"Unknown action '{action}'. "
                    "Use: set, change, disable, enable, log.")

    except Exception as e:
        return f"Password manager error: {e}"
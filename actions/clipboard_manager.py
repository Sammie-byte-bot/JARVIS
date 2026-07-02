"""
clipboard_manager.py  —  JARVIS Clipboard Manager
Maintains a history of clipboard entries in a local JSON file.
Actions: get, set, history, clear, search, paste_item, save, delete_item
Auto-watches clipboard for changes (starts background thread on first call).
"""

from __future__ import annotations
import json
import threading
import time
from datetime import datetime
from pathlib  import Path

BASE_DIR       = Path(__file__).resolve().parent.parent
HISTORY_PATH   = BASE_DIR / "config" / "clipboard_history.json"
MAX_HISTORY    = 50   # max items to keep

_monitor_started = False
_monitor_lock    = threading.Lock()


# ── History persistence ────────────────────────────────────────────────────────
def _load_history() -> list[dict]:
    if HISTORY_PATH.exists():
        try:
            return json.loads(HISTORY_PATH.read_text())
        except Exception:
            pass
    return []

def _save_history(history: list[dict]):
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(json.dumps(history, indent=2))

def _add_to_history(text: str, source: str = "clipboard"):
    if not text or not text.strip():
        return
    history = _load_history()
    # avoid duplicates at top
    if history and history[0].get("text") == text:
        return
    entry = {
        "text":      text,
        "source":    source,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "preview":   text[:80].replace("\n", " "),
    }
    history.insert(0, entry)
    _save_history(history[:MAX_HISTORY])


# ── Background monitor ─────────────────────────────────────────────────────────
def _start_monitor():
    global _monitor_started
    with _monitor_lock:
        if _monitor_started:
            return
        _monitor_started = True

    def _watch():
        try:
            import pyperclip
            last = ""
            while True:
                try:
                    current = pyperclip.paste()
                    if current and current != last and len(current) < 10_000:
                        last = current
                        _add_to_history(current, source="auto")
                except Exception:
                    pass
                time.sleep(1.5)
        except Exception as e:
            print(f"[Clipboard] Monitor error: {e}")

    t = threading.Thread(target=_watch, daemon=True)
    t.start()
    print("[Clipboard] 👁 Monitor started.")


# ── Clipboard helpers ──────────────────────────────────────────────────────────
def _get_clipboard() -> str:
    try:
        import pyperclip
        return pyperclip.paste() or ""
    except Exception:
        try:
            import subprocess
            result = subprocess.run(["powershell", "-command", "Get-Clipboard"],
                                    capture_output=True, text=True, timeout=5)
            return result.stdout.strip()
        except Exception:
            return ""

def _set_clipboard(text: str):
    try:
        import pyperclip
        pyperclip.copy(text)
    except Exception:
        try:
            import subprocess
            subprocess.run(["powershell", "-command", f"Set-Clipboard -Value '{text}'"],
                           timeout=5, shell=True)
        except Exception as e:
            raise RuntimeError(f"Could not set clipboard: {e}")


# ── Actions ────────────────────────────────────────────────────────────────────
def _action_get() -> str:
    text = _get_clipboard()
    if text:
        _add_to_history(text, source="manual")
        preview = text[:200] + ("..." if len(text) > 200 else "")
        return f"Clipboard content:\n{preview}"
    return "Clipboard is empty."

def _action_set(text: str) -> str:
    _set_clipboard(text)
    _add_to_history(text, source="jarvis")
    return f"Clipboard set to: {text[:60]}{'...' if len(text)>60 else ''}"

def _action_history(limit: int = 10) -> str:
    history = _load_history()
    if not history:
        return "Clipboard history is empty."
    lines = [f"Last {min(limit, len(history))} clipboard entries:"]
    for i, entry in enumerate(history[:limit], 1):
        ts      = entry.get("timestamp", "")
        preview = entry.get("preview", entry.get("text", "")[:80])
        lines.append(f"[{i}] {ts} — {preview}")
    return "\n".join(lines)

def _action_clear() -> str:
    _save_history([])
    _set_clipboard("")
    return "Clipboard history cleared."

def _action_search(query: str) -> str:
    history = _load_history()
    matches = [e for e in history if query.lower() in e.get("text", "").lower()]
    if not matches:
        return f"No clipboard entries matching '{query}'."
    lines = [f"Found {len(matches)} match(es) for '{query}':"]
    for i, entry in enumerate(matches[:10], 1):
        lines.append(f"[{i}] {entry.get('timestamp','')} — {entry.get('preview','')}")
    return "\n".join(lines)

def _action_paste_item(index: int) -> str:
    history = _load_history()
    if not history:
        return "Clipboard history is empty."
    if index < 1 or index > len(history):
        return f"Invalid index {index}. History has {len(history)} items."
    entry = history[index - 1]
    text  = entry.get("text", "")
    _set_clipboard(text)
    try:
        import pyautogui
        import time as _time
        _time.sleep(0.3)
        pyautogui.hotkey("ctrl", "v")
        return f"Pasted item [{index}]: {entry.get('preview', '')}."
    except Exception:
        return f"Item [{index}] copied to clipboard: {entry.get('preview', '')}."

def _action_save(label: str = "") -> str:
    text = _get_clipboard()
    if not text:
        return "Clipboard is empty — nothing to save."
    history = _load_history()
    for e in history:
        if e.get("text") == text:
            e["label"] = label or e.get("label", "")
            _save_history(history)
            return f"Label updated for existing entry."
    _add_to_history(text, source="saved")
    # Update label on the newly added item
    history = _load_history()
    if history and label:
        history[0]["label"] = label
        _save_history(history)
    return f"Saved current clipboard content{' as: ' + label if label else ''}."

def _action_delete_item(index: int) -> str:
    history = _load_history()
    if index < 1 or index > len(history):
        return f"Invalid index {index}."
    removed = history.pop(index - 1)
    _save_history(history)
    return f"Deleted clipboard entry [{index}]: {removed.get('preview','')}."


# ── Entry point ────────────────────────────────────────────────────────────────
def clipboard_manager(parameters: dict, player=None) -> str:
    # Start background monitor
    _start_monitor()

    action = parameters.get("action", "get").lower()
    text   = parameters.get("text", "")
    query  = parameters.get("query", "")
    index  = int(parameters.get("index", 1))
    limit  = int(parameters.get("limit", 10))
    label  = parameters.get("label", "")

    try:
        if action == "get":
            return _action_get()
        elif action == "set":
            if not text:
                return "Please provide text to set on the clipboard."
            return _action_set(text)
        elif action == "history":
            return _action_history(limit)
        elif action == "clear":
            return _action_clear()
        elif action == "search":
            if not query:
                return "Please provide a search query."
            return _action_search(query)
        elif action == "paste_item":
            return _action_paste_item(index)
        elif action == "save":
            return _action_save(label)
        elif action == "delete_item":
            return _action_delete_item(index)
        else:
            return f"Unknown clipboard action: {action}. Try: get, set, history, clear, search, paste_item, save, delete_item."
    except Exception as e:
        return f"Clipboard error: {e}"
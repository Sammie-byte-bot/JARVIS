# actions/call_manager.py
# Makes and manages calls via WhatsApp Desktop, Telegram Desktop, Skype, Phone Link
# Follows the exact same pattern as send_message.py:
#   open/focus desktop app → search contact → keyboard shortcut to call
# No browser, no web — desktop apps only.

import time
import threading
import json
import subprocess
from pathlib import Path

try:
    import pyautogui
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE    = 0.08
except ImportError:
    pyautogui = None

try:
    import pygetwindow as gw
except ImportError:
    gw = None

BASE_DIR      = Path(__file__).resolve().parent.parent
API_CONFIG    = BASE_DIR / "config" / "api_keys.json"
CONTACTS_PATH = BASE_DIR / "config" / "contacts.json"

# ── active call tracker ────────────────────────────────────────────────────────
_active_call: dict | None = None
_call_lock = threading.Lock()

def _set_active(call: dict | None):
    global _active_call
    with _call_lock:
        _active_call = call

def _get_active() -> dict | None:
    with _call_lock:
        return _active_call


# ── window helpers (copied from send_message.py) ──────────────────────────────
def _find_window(app_name: str):
    if gw is None:
        return None
    search = app_name.lower().strip()
    try:
        windows = gw.getWindowsWithTitle(app_name)
        if windows:
            return windows[0]
        for win in gw.getAllWindows():
            if search in win.title.lower():
                return win
    except Exception as e:
        print(f"[CallManager] window search failed: {e}")
    return None

def _activate_window(app_name: str) -> bool:
    window = _find_window(app_name)
    if not window:
        return False
    try:
        if getattr(window, "isMinimized", False):
            window.restore()
            time.sleep(0.3)
        window.activate()
        time.sleep(0.5)
        return True
    except Exception as e:
        print(f"[CallManager] window activate failed: {e}")
        return False

def _open_app(app_name: str) -> bool:
    """Opens an app via Windows search — identical to send_message.py."""
    try:
        pyautogui.press("win")
        time.sleep(0.4)
        pyautogui.write(app_name, interval=0.04)
        time.sleep(0.5)
        pyautogui.press("enter")
        time.sleep(2.5)
        return True
    except Exception as e:
        print(f"[CallManager] Could not open {app_name}: {e}")
        return False

def _open_or_focus_app(app_name: str) -> bool:
    if _activate_window(app_name):
        return True
    if not _open_app(app_name):
        return False
    time.sleep(1.8)
    return _activate_window(app_name) or True


# ── contacts helper ────────────────────────────────────────────────────────────
def _load_contacts() -> dict:
    if CONTACTS_PATH.exists():
        try:
            return json.loads(CONTACTS_PATH.read_text())
        except Exception:
            pass
    return {}

def _resolve_phone(contact: str) -> str:
    contacts = _load_contacts()
    for key, val in contacts.items():
        if key.lower() == contact.lower() or contact.lower() in key.lower():
            return val.get("phone", val.get("whatsapp", ""))
    if contact.startswith("+") or contact.replace(" ", "").replace("-", "").isdigit():
        return contact
    return ""


# ── WhatsApp Desktop call ──────────────────────────────────────────────────────
def _whatsapp_call(contact: str, video: bool = False) -> str:
    """
    Opens WhatsApp Desktop → search contact → open chat → call shortcut.
    Voice call:  Ctrl+Shift+U
    Video call:  Ctrl+Shift+V
    """
    try:
        if not _open_or_focus_app("WhatsApp"):
            return "Could not open or focus WhatsApp."

        time.sleep(1.5)

        # Search for contact — same as send_message.py
        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.4)
        pyautogui.hotkey("ctrl", "a")
        pyautogui.write(contact, interval=0.04)
        time.sleep(0.8)
        pyautogui.press("down")
        time.sleep(0.2)
        pyautogui.press("enter")
        time.sleep(1.2)

        if video:
            pyautogui.hotkey("ctrl", "shift", "v")
            call_type = "video call"
        else:
            pyautogui.hotkey("ctrl", "shift", "u")
            call_type = "voice call"

        time.sleep(0.8)
        _set_active({"platform": "whatsapp", "contact": contact,
                     "type": call_type, "start": time.time()})
        print(f"[CallManager] ✅ WhatsApp {call_type} → {contact}")
        return f"WhatsApp {call_type} started with {contact}."

    except Exception as e:
        return f"WhatsApp call error: {e}"


# ── Telegram Desktop call ──────────────────────────────────────────────────────
def _telegram_call(contact: str, video: bool = False) -> str:
    """
    Opens Telegram Desktop → search contact → open chat → call shortcut.
    Voice call:  Ctrl+Shift+V
    Video call:  Tab to video call button then Enter
    """
    try:
        if not _open_or_focus_app("Telegram"):
            return "Could not open or focus Telegram."

        time.sleep(1.5)

        # Search for contact
        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.4)
        pyautogui.write(contact, interval=0.04)
        time.sleep(0.8)
        pyautogui.press("down")
        time.sleep(0.2)
        pyautogui.press("enter")
        time.sleep(1.2)

        if video:
            # Tab through header buttons to reach video call icon
            for _ in range(2):
                pyautogui.press("tab")
                time.sleep(0.15)
            pyautogui.press("enter")
            call_type = "video call"
        else:
            pyautogui.hotkey("ctrl", "shift", "v")
            call_type = "voice call"

        time.sleep(0.8)
        _set_active({"platform": "telegram", "contact": contact,
                     "type": call_type, "start": time.time()})
        print(f"[CallManager] ✅ Telegram {call_type} → {contact}")
        return f"Telegram {call_type} started with {contact}."

    except Exception as e:
        return f"Telegram call error: {e}"


# ── Skype Desktop call ─────────────────────────────────────────────────────────
def _skype_call(contact: str, video: bool = False) -> str:
    """
    Opens Skype Desktop → search contact → open chat → call shortcut.
    Voice call:  Ctrl+Shift+P
    Video call:  Ctrl+Shift+K
    """
    try:
        if not _open_or_focus_app("Skype"):
            return "Could not open or focus Skype."

        time.sleep(2.0)

        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.4)
        pyautogui.write(contact, interval=0.04)
        time.sleep(0.8)
        pyautogui.press("down")
        time.sleep(0.3)
        pyautogui.press("enter")
        time.sleep(1.0)

        if video:
            pyautogui.hotkey("ctrl", "shift", "k")
            call_type = "video call"
        else:
            pyautogui.hotkey("ctrl", "shift", "p")
            call_type = "voice call"

        time.sleep(0.8)
        _set_active({"platform": "skype", "contact": contact,
                     "type": call_type, "start": time.time()})
        print(f"[CallManager] ✅ Skype {call_type} → {contact}")
        return f"Skype {call_type} started with {contact}."

    except Exception as e:
        return f"Skype call error: {e}"


# ── Phone Link (dial real numbers via paired Android/iPhone) ──────────────────
def _phone_link_call(contact: str) -> str:
    """
    Opens Windows Phone Link app and dials a contact's phone number.
    Phone Link must be installed and paired with your phone.
    """
    try:
        phone = _resolve_phone(contact)

        # Try Windows tel: URI first — Phone Link picks it up automatically
        if phone:
            subprocess.Popen(f'start tel:{phone}', shell=True)
            time.sleep(2.0)
            _set_active({"platform": "phone", "contact": contact,
                         "type": "phone call", "start": time.time()})
            print(f"[CallManager] ✅ Phone Link → {contact} ({phone})")
            return f"Phone call initiated to {contact} ({phone}) via Phone Link."

        # Fallback: open Phone Link app and search manually
        if not _open_or_focus_app("Phone Link"):
            return f"No phone number found for '{contact}' and Phone Link could not be opened."

        time.sleep(2.5)
        pyautogui.hotkey("ctrl", "2")   # Calls tab in Phone Link
        time.sleep(0.6)
        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.4)
        pyautogui.write(contact, interval=0.04)
        time.sleep(0.8)
        pyautogui.press("down")
        time.sleep(0.2)
        pyautogui.press("enter")
        time.sleep(0.8)

        _set_active({"platform": "phone", "contact": contact,
                     "type": "phone call", "start": time.time()})
        return f"Phone call initiated to {contact} via Phone Link."

    except Exception as e:
        return f"Phone Link error: {e}"


# ── Twilio (API-based real phone calls — no desktop app needed) ───────────────
def _twilio_call(contact: str, message: str = "") -> str:
    """
    Dials a real phone number via Twilio API.
    Requires: twilio_account_sid, twilio_auth_token, twilio_from_number in api_keys.json
    """
    try:
        from twilio.rest import Client

        cfg   = json.loads(API_CONFIG.read_text())
        sid   = cfg.get("twilio_account_sid")
        token = cfg.get("twilio_auth_token")
        from_ = cfg.get("twilio_from_number")

        if not all([sid, token, from_]):
            return ("Twilio not configured. Add twilio_account_sid, twilio_auth_token, "
                    "twilio_from_number to config/api_keys.json.")

        phone = _resolve_phone(contact)
        if not phone:
            return f"No phone number found for '{contact}'. Add them to config/contacts.json."

        client  = Client(sid, token)
        spoken  = message or "Hello, this is JARVIS calling on your behalf."
        call    = client.calls.create(
            to=phone, from_=from_,
            twiml=f"<Response><Say>{spoken}</Say></Response>"
        )
        _set_active({"platform": "twilio", "contact": contact,
                     "sid": call.sid, "type": "phone call", "start": time.time()})
        print(f"[CallManager] ✅ Twilio → {contact} ({phone})")
        return f"Phone call placed to {contact} ({phone}). SID: {call.sid}."

    except ImportError:
        return "Twilio not installed. Run: pip install twilio"
    except Exception as e:
        return f"Twilio call error: {e}"


# ── Answer incoming call ───────────────────────────────────────────────────────
def _answer_call(platform: str = "") -> str:
    """
    Answers an incoming call on the specified desktop app.
    Brings app to front then sends the accept keyboard shortcut.
    """
    platform = (platform or "whatsapp").lower()

    ANSWER_SHORTCUTS = {
        "whatsapp": lambda: pyautogui.hotkey("ctrl", "shift", "u"),
        "telegram": lambda: pyautogui.hotkey("ctrl", "shift", "v"),
        "skype":    lambda: pyautogui.hotkey("ctrl", "shift", "p"),
    }

    try:
        app_name = platform.capitalize()
        if not _activate_window(app_name):
            _open_or_focus_app(app_name)
            time.sleep(1.2)

        shortcut_fn = ANSWER_SHORTCUTS.get(platform)
        if shortcut_fn:
            shortcut_fn()
        else:
            pyautogui.press("enter")

        print(f"[CallManager] 📲 Answered {platform} call")
        return f"Answered {platform} call."

    except Exception as e:
        return f"Answer call error: {e}"


# ── Reject incoming call ───────────────────────────────────────────────────────
def _reject_call(platform: str = "") -> str:
    """
    Rejects/declines an incoming call.
    Escape key declines in WhatsApp, Telegram, and Skype Desktop.
    """
    platform = (platform or "whatsapp").lower()
    try:
        app_name = platform.capitalize()
        if not _activate_window(app_name):
            _open_or_focus_app(app_name)
            time.sleep(1.0)

        pyautogui.press("escape")
        time.sleep(0.2)
        print(f"[CallManager] 🚫 Rejected {platform} call")
        return f"{platform.capitalize()} call rejected."

    except Exception as e:
        return f"Reject call error: {e}"


# ── End active call ────────────────────────────────────────────────────────────
def _end_call() -> str:
    call = _get_active()
    if not call:
        return "No active call to end."

    platform = call.get("platform", "")
    contact  = call.get("contact", "contact")

    try:
        if platform == "twilio":
            try:
                from twilio.rest import Client
                cfg    = json.loads(API_CONFIG.read_text())
                client = Client(cfg.get("twilio_account_sid"), cfg.get("twilio_auth_token"))
                client.calls(call["sid"]).update(status="completed")
            except Exception as e:
                print(f"[CallManager] Twilio end error: {e}")
        else:
            if platform:
                _activate_window(platform.capitalize())
            time.sleep(0.3)
            # Escape ends the call in WhatsApp, Telegram, and Skype Desktop
            pyautogui.press("escape")
            time.sleep(0.2)

    except Exception as e:
        print(f"[CallManager] end_call error: {e}")

    elapsed    = int(time.time() - call.get("start", time.time()))
    mins, secs = divmod(elapsed, 60)
    _set_active(None)
    result = f"Call with {contact} ended. Duration: {mins}m {secs}s."
    print(f"[CallManager] 📵 {result}")
    return result


# ── Call status ────────────────────────────────────────────────────────────────
def _call_status() -> str:
    call = _get_active()
    if not call:
        return "No active call right now."
    elapsed    = int(time.time() - call.get("start", time.time()))
    mins, secs = divmod(elapsed, 60)
    return (f"Active {call.get('type','call')} with {call.get('contact','?')} "
            f"on {call.get('platform','?')} — {mins}m {secs}s elapsed.")


# ── Entry point ────────────────────────────────────────────────────────────────
def call_manager(parameters: dict, player=None) -> str:
    action   = parameters.get("action", "call").lower()
    contact  = parameters.get("contact", "").strip()
    platform = parameters.get("platform", "whatsapp").strip().lower()
    video    = bool(parameters.get("video", False))
    message  = parameters.get("message", "").strip()

    print(f"[CallManager] 📞 action={action} contact={contact} platform={platform} video={video}")
    if player:
        player.write_log(f"[call] {action} → {contact} via {platform}")

    try:
        if action == "call":
            if not contact:
                return "Please specify who to call."
            if platform in ("phone", "phone_link"):
                return _phone_link_call(contact)
            elif platform == "twilio":
                return _twilio_call(contact, message)
            elif platform in ("telegram", "tg"):
                return _telegram_call(contact, video)
            elif platform == "skype":
                return _skype_call(contact, video)
            else:
                return _whatsapp_call(contact, video)   # default

        elif action == "end_call":
            return _end_call()

        elif action == "answer":
            return _answer_call(platform)

        elif action == "reject":
            return _reject_call(platform)

        elif action == "status":
            return _call_status()

        else:
            return f"Unknown call action: {action}. Try: call, end_call, answer, reject, status."

    except Exception as e:
        result = f"Call manager error: {e}"
        print(f"[CallManager] ❌ {result}")
        if player:
            player.write_log(f"[call] ERROR: {result}")
        return result
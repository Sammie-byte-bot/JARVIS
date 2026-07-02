# actions/auto_reply.py
# Intelligent AI-powered auto-reply system.
# Monitors incoming messages on WhatsApp Desktop, Telegram Desktop, and Gmail.
# Uses Gemini AI to generate context-aware replies then sends them via
# send_message.py (same desktop app pattern — no browser, no web).
#
# Actions: enable, disable, status, set_rule, remove_rule,
#          list_rules, set_status, preview, reply_now

import json
import threading
import time
import re
from datetime import datetime
from pathlib  import Path
from memory.api_key_manager import get_action_key

BASE_DIR      = Path(__file__).resolve().parent.parent
API_CONFIG    = BASE_DIR / "config" / "api_keys.json"
RULES_PATH    = BASE_DIR / "config" / "auto_reply_rules.json"
LOG_PATH      = BASE_DIR / "config" / "auto_reply_log.json"

# ── shared state ───────────────────────────────────────────────────────────────
_state = {
    "enabled":    False,
    "status":     "away",          # away | busy | in_meeting | sleeping | custom
    "custom_msg": "",
    "platforms":  ["whatsapp", "telegram", "gmail"],
    "stop_event": None,
}
_state_lock = threading.Lock()


# ── config helpers ─────────────────────────────────────────────────────────────
def _load_rules() -> dict:
    """
    auto_reply_rules.json structure:
    {
        "contacts": {
            "mom":  {"always_reply": true, "tone": "warm and loving"},
            "boss": {"always_reply": true, "tone": "professional"},
            "spam": {"block": true}
        },
        "keywords": {
            "urgent":    {"auto_reply": "I'll respond as soon as possible."},
            "emergency": {"auto_reply": "Emergency flagged — responding now."}
        },
        "default": {"tone": "friendly and concise", "max_length": 80, "sign_off": ""}
    }
    """
    if RULES_PATH.exists():
        try:
            return json.loads(RULES_PATH.read_text())
        except Exception:
            pass
    return {"contacts": {}, "keywords": {}, "default": {"tone": "friendly and concise", "max_length": 80}}

def _save_rules(rules: dict):
    RULES_PATH.parent.mkdir(parents=True, exist_ok=True)
    RULES_PATH.write_text(json.dumps(rules, indent=2))

def _load_log() -> list:
    if LOG_PATH.exists():
        try:
            return json.loads(LOG_PATH.read_text())
        except Exception:
            pass
    return []

def _append_log(entry: dict):
    log = _load_log()
    log.insert(0, {**entry, "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
    LOG_PATH.write_text(json.dumps(log[:200], indent=2))

def _get_api_key() -> str:
    # Use Key 3 (actions) for auto-reply
    return get_action_key()


# ── AI reply generation ────────────────────────────────────────────────────────
def _generate_reply(sender: str, message: str, platform: str,
                    status: str, rules: dict, memory_str: str = "") -> str:
    """
    Asks Gemini to craft a natural, context-aware reply.
    Falls back to a simple template if API fails.
    """
    # Check for keyword-fixed override first
    for kw, kw_rule in rules.get("keywords", {}).items():
        if kw.lower() in message.lower() and kw_rule.get("auto_reply"):
            return kw_rule["auto_reply"]

    try:
        import google.generativeai as genai

        genai.configure(api_key=_get_api_key())
        model = genai.GenerativeModel("gemini-2.0-flash")

        contact_rule = rules.get("contacts", {}).get(sender.lower(), {})
        default_rule = rules.get("default", {})
        tone         = contact_rule.get("tone", default_rule.get("tone", "friendly and concise"))
        max_len      = default_rule.get("max_length", 80)
        sign_off     = default_rule.get("sign_off", "")

        status_text = {
            "away":       "currently away from phone",
            "busy":       "currently busy",
            "in_meeting": "currently in a meeting",
            "sleeping":   "currently asleep",
            "custom":     _state.get("custom_msg", "unavailable right now"),
        }.get(status, "unavailable right now")

        prompt = f"""You are JARVIS, replying on behalf of your user.

STATUS: {status_text}
PLATFORM: {platform}
SENDER: {sender}
TONE: {tone}
MAX: {max_len} words
{f"CONTEXT: {memory_str}" if memory_str else ""}

Incoming message:
"{message}"

Write a short, natural auto-reply that:
- Acknowledges the message naturally
- Briefly explains the user's status
- Sounds human, not robotic
- Stays under {max_len} words
- Matches {tone} tone
{f"- End with: {sign_off}" if sign_off else ""}

Reply text only — no labels, no quotes."""

        return model.generate_content(prompt).text.strip()

    except Exception as e:
        print(f"[AutoReply] AI error: {e}")
        return f"Hey! I'm {status.replace('_',' ')} right now. I'll get back to you soon."


# ── WhatsApp Desktop monitor ───────────────────────────────────────────────────
def _monitor_whatsapp(stop_event: threading.Event, rules: dict, memory_str: str):
    """
    Polls WhatsApp Desktop for unread message badges using pyautogui screen
    analysis. When a new message arrives, reads it via OCR, generates a reply,
    and sends it using the same flow as send_message.py.
    """
    try:
        import pyautogui
        try:
            import pygetwindow as gw
        except ImportError:
            gw = None

        print("[AutoReply] 📱 WhatsApp Desktop monitor started.")
        replied_hashes = set()

        def _activate_whatsapp() -> bool:
            if gw:
                for win in gw.getAllWindows():
                    if "whatsapp" in win.title.lower():
                        try:
                            if getattr(win, "isMinimized", False):
                                win.restore()
                                time.sleep(0.3)
                            win.activate()
                            time.sleep(0.5)
                            return True
                        except Exception:
                            pass
            return False

        while not stop_event.is_set():
            try:
                with _state_lock:
                    if not _state["enabled"]:
                        time.sleep(5)
                        continue

                # Bring WhatsApp to front briefly to check for unread
                if not _activate_whatsapp():
                    time.sleep(15)
                    continue

                time.sleep(0.8)

                # Take a screenshot and look for unread badge (green circle with number)
                screenshot = pyautogui.screenshot()

                # Use PIL to scan for green unread indicator pixels
                from PIL import Image
                img   = screenshot
                width, height = img.size

                # Scan left panel (~300px wide) for green badge colour
                # WhatsApp unread badge: roughly RGB(37, 211, 102) or similar green
                found_unread = False
                for x in range(0, min(320, width), 4):
                    for y in range(80, height - 80, 4):
                        r, g, b = img.getpixel((x, y))[:3]
                        if g > 150 and r < 100 and b < 100:   # greenish
                            found_unread = True
                            break
                    if found_unread:
                        break

                if not found_unread:
                    time.sleep(10)
                    continue

                # Click the first unread chat (top of list area, left panel)
                pyautogui.click(160, 150)
                time.sleep(1.0)

                # OCR the chat header to get sender name
                try:
                    import pytesseract
                    header_region = pyautogui.screenshot(region=(320, 55, 700, 80))
                    sender = pytesseract.image_to_string(header_region).strip().split("\n")[0]
                    sender = re.sub(r"[^a-zA-Z0-9 ]", "", sender).strip()
                except Exception:
                    sender = "Unknown"

                if not sender:
                    sender = "Unknown"

                # OCR the last message bubble
                try:
                    msg_region = pyautogui.screenshot(region=(320, height - 250, width - 320, 180))
                    last_msg   = pytesseract.image_to_string(msg_region).strip()
                    last_msg   = last_msg.split("\n")[0][:300]
                except Exception:
                    last_msg = ""

                if not last_msg:
                    time.sleep(10)
                    continue

                msg_hash = hash(f"{sender}:{last_msg}")
                if msg_hash in replied_hashes:
                    time.sleep(10)
                    continue

                # Check rules
                contact_rule = rules.get("contacts", {}).get(sender.lower(), {})
                if contact_rule.get("block"):
                    replied_hashes.add(msg_hash)
                    time.sleep(10)
                    continue

                with _state_lock:
                    status = _state["status"]

                reply = _generate_reply(sender, last_msg, "whatsapp", status, rules, memory_str)

                # Send via same method as send_message.py
                pyautogui.write(reply, interval=0.03)
                time.sleep(0.2)
                pyautogui.press("enter")

                replied_hashes.add(msg_hash)
                print(f"[AutoReply] ✅ WhatsApp → {sender}: {reply[:50]}...")
                _append_log({"platform": "whatsapp", "sender": sender,
                              "message": last_msg, "reply": reply})

            except Exception as e:
                print(f"[AutoReply] ⚠️ WhatsApp loop error: {e}")

            time.sleep(12)

    except Exception as e:
        print(f"[AutoReply] ❌ WhatsApp monitor fatal: {e}")


# ── Telegram Desktop monitor ───────────────────────────────────────────────────
def _monitor_telegram(stop_event: threading.Event, rules: dict, memory_str: str):
    """
    Polls Telegram Desktop for unread messages using OCR.
    Sends replies via the same keyboard flow as send_message.py.
    """
    try:
        import pyautogui
        try:
            import pytesseract
        except ImportError:
            print("[AutoReply] pytesseract not installed — Telegram OCR monitor disabled.")
            return

        try:
            import pygetwindow as gw
        except ImportError:
            gw = None

        print("[AutoReply] 🤖 Telegram Desktop monitor started.")
        replied_hashes = set()

        def _activate_telegram() -> bool:
            if gw:
                for win in gw.getAllWindows():
                    if "telegram" in win.title.lower():
                        try:
                            if getattr(win, "isMinimized", False):
                                win.restore()
                                time.sleep(0.3)
                            win.activate()
                            time.sleep(0.5)
                            return True
                        except Exception:
                            pass
            return False

        while not stop_event.is_set():
            try:
                with _state_lock:
                    if not _state["enabled"]:
                        time.sleep(5)
                        continue

                if not _activate_telegram():
                    time.sleep(15)
                    continue

                time.sleep(0.8)
                screenshot    = pyautogui.screenshot()
                width, height = screenshot.size

                # Look for Telegram's unread blue badge in left panel
                found_unread = False
                for x in range(0, min(380, width), 4):
                    for y in range(80, height - 80, 4):
                        r, g, b = screenshot.getpixel((x, y))[:3]
                        if b > 150 and r < 100 and g < 130:   # blueish
                            found_unread = True
                            break
                    if found_unread:
                        break

                if not found_unread:
                    time.sleep(10)
                    continue

                # Click top unread chat
                pyautogui.click(190, 150)
                time.sleep(1.0)

                # OCR sender name from header
                try:
                    header_region = pyautogui.screenshot(region=(380, 55, 700, 75))
                    sender = pytesseract.image_to_string(header_region).strip().split("\n")[0]
                    sender = re.sub(r"[^a-zA-Z0-9 ]", "", sender).strip()
                except Exception:
                    sender = "Unknown"

                # OCR last message
                try:
                    msg_region = pyautogui.screenshot(region=(380, height - 240, width - 380, 160))
                    last_msg   = pytesseract.image_to_string(msg_region).strip().split("\n")[0][:300]
                except Exception:
                    last_msg = ""

                if not last_msg:
                    time.sleep(10)
                    continue

                msg_hash = hash(f"{sender}:{last_msg}")
                if msg_hash in replied_hashes:
                    time.sleep(10)
                    continue

                contact_rule = rules.get("contacts", {}).get(sender.lower(), {})
                if contact_rule.get("block"):
                    replied_hashes.add(msg_hash)
                    time.sleep(10)
                    continue

                with _state_lock:
                    status = _state["status"]

                reply = _generate_reply(sender, last_msg, "telegram", status, rules, memory_str)

                # Type and send — same as send_message.py
                pyautogui.write(reply, interval=0.03)
                time.sleep(0.2)
                pyautogui.press("enter")

                replied_hashes.add(msg_hash)
                print(f"[AutoReply] ✅ Telegram → {sender}: {reply[:50]}...")
                _append_log({"platform": "telegram", "sender": sender,
                              "message": last_msg, "reply": reply})

            except Exception as e:
                print(f"[AutoReply] ⚠️ Telegram loop error: {e}")

            time.sleep(12)

    except Exception as e:
        print(f"[AutoReply] ❌ Telegram monitor fatal: {e}")


# ── Telegram Bot monitor (API-based — more reliable than OCR) ─────────────────
def _monitor_telegram_bot(stop_event: threading.Event, rules: dict, memory_str: str):
    """
    If a Telegram Bot token is configured, this is used instead of the OCR monitor.
    More reliable: receives messages via Telegram Bot API, replies via send_message.py.
    """
    try:
        cfg     = json.loads(API_CONFIG.read_text())
        bot_tok = cfg.get("telegram_bot_token", "")
        owner_id = str(cfg.get("telegram_owner_id", ""))

        if not bot_tok:
            return  # no bot configured — OCR monitor will be used instead

        import requests
        print("[AutoReply] 🤖 Telegram Bot API monitor started.")

        offset       = None
        replied_ids  = set()

        while not stop_event.is_set():
            try:
                with _state_lock:
                    if not _state["enabled"]:
                        time.sleep(5)
                        continue

                params = {"timeout": 10, "allowed_updates": ["message"]}
                if offset:
                    params["offset"] = offset

                resp = requests.get(
                    f"https://api.telegram.org/bot{bot_tok}/getUpdates",
                    params=params, timeout=15
                )
                data = resp.json()

                for update in data.get("result", []):
                    offset  = update["update_id"] + 1
                    msg     = update.get("message", {})
                    user_id = str(msg.get("from", {}).get("id", ""))
                    text    = msg.get("text", "")
                    mid     = msg.get("message_id")

                    if not text or user_id == owner_id or mid in replied_ids:
                        continue

                    sender = msg.get("from", {}).get("first_name", "Unknown")
                    contact_rule = rules.get("contacts", {}).get(sender.lower(), {})
                    if contact_rule.get("block"):
                        replied_ids.add(mid)
                        continue

                    with _state_lock:
                        status = _state["status"]

                    reply = _generate_reply(sender, text, "telegram", status, rules, memory_str)

                    # Send reply via Telegram Bot API (no desktop automation needed here)
                    chat_id = msg["chat"]["id"]
                    requests.post(
                        f"https://api.telegram.org/bot{bot_tok}/sendMessage",
                        json={"chat_id": chat_id, "text": reply},
                        timeout=10
                    )

                    replied_ids.add(mid)
                    print(f"[AutoReply] ✅ Telegram Bot → {sender}: {reply[:50]}...")
                    _append_log({"platform": "telegram_bot", "sender": sender,
                                  "message": text, "reply": reply})

            except Exception as e:
                print(f"[AutoReply] ⚠️ Telegram bot loop error: {e}")
                time.sleep(5)

            time.sleep(2)

    except Exception as e:
        print(f"[AutoReply] ❌ Telegram bot monitor fatal: {e}")


# ── Gmail monitor ──────────────────────────────────────────────────────────────
def _monitor_gmail(stop_event: threading.Event, rules: dict, memory_str: str):
    """
    Polls Gmail for new unread emails and auto-replies using Gmail API.
    Uses email_control.py's Gmail OAuth under the hood.
    """
    try:
        import sys
        sys.path.insert(0, str(BASE_DIR))
        from actions.email_control import _get_gmail_service
        import base64
        from email.mime.text      import MIMEText
        from email.mime.multipart import MIMEMultipart

        service = _get_gmail_service()
        if not service:
            print("[AutoReply] Gmail not authenticated — skipping Gmail monitor.")
            return

        print("[AutoReply] 📧 Gmail monitor started.")
        replied_ids = set()

        while not stop_event.is_set():
            try:
                with _state_lock:
                    if not _state["enabled"]:
                        time.sleep(10)
                        continue

                results  = service.users().messages().list(
                    userId="me", q="is:unread", maxResults=5
                ).execute()

                for m in results.get("messages", []):
                    if m["id"] in replied_ids:
                        continue

                    msg     = service.users().messages().get(
                        userId="me", id=m["id"], format="full"
                    ).execute()
                    headers = {h["name"]: h["value"] for h in msg["payload"]["headers"]}
                    subject = headers.get("Subject", "(no subject)")
                    sender  = headers.get("From", "Unknown")
                    snippet = msg.get("snippet", "")

                    sender_name = re.sub(r"<.*?>", "", sender).strip().split()[0]
                    contact_rule = rules.get("contacts", {}).get(sender_name.lower(), {})
                    if contact_rule.get("block"):
                        replied_ids.add(m["id"])
                        continue

                    with _state_lock:
                        status = _state["status"]

                    reply_body = _generate_reply(
                        sender_name, f"Subject: {subject}\n{snippet}",
                        "gmail", status, rules, memory_str
                    )

                    reply_msg                = MIMEMultipart()
                    reply_msg["to"]          = sender
                    reply_msg["subject"]     = f"Re: {subject}"
                    reply_msg["In-Reply-To"] = headers.get("Message-ID", "")
                    reply_msg.attach(MIMEText(reply_body, "plain"))
                    raw = base64.urlsafe_b64encode(reply_msg.as_bytes()).decode()

                    service.users().messages().send(
                        userId="me",
                        body={"raw": raw, "threadId": msg["threadId"]}
                    ).execute()
                    service.users().messages().modify(
                        userId="me", id=m["id"],
                        body={"removeLabelIds": ["UNREAD"]}
                    ).execute()

                    replied_ids.add(m["id"])
                    print(f"[AutoReply] ✅ Gmail → {sender_name}: {reply_body[:50]}...")
                    _append_log({"platform": "gmail", "sender": sender_name,
                                  "message": f"{subject}: {snippet}", "reply": reply_body})

            except Exception as e:
                print(f"[AutoReply] ⚠️ Gmail loop error: {e}")

            time.sleep(30)

    except Exception as e:
        print(f"[AutoReply] ❌ Gmail monitor fatal: {e}")


# ── Start / stop monitors ──────────────────────────────────────────────────────
def _start_monitors(platforms: list):
    with _state_lock:
        if _state.get("stop_event") and not _state["stop_event"].is_set():
            return  # already running

    try:
        from memory.memory_manager import load_memory, format_memory_for_prompt
        memory_str = format_memory_for_prompt(load_memory())
    except Exception:
        memory_str = ""

    rules      = _load_rules()
    stop_event = threading.Event()

    with _state_lock:
        _state["stop_event"] = stop_event

    if "whatsapp" in platforms:
        threading.Thread(target=_monitor_whatsapp,
                         args=(stop_event, rules, memory_str), daemon=True).start()

    if "telegram" in platforms:
        # Try Bot API first; OCR desktop as fallback (both start, bot exits fast if no token)
        threading.Thread(target=_monitor_telegram_bot,
                         args=(stop_event, rules, memory_str), daemon=True).start()
        threading.Thread(target=_monitor_telegram,
                         args=(stop_event, rules, memory_str), daemon=True).start()

    if "gmail" in platforms:
        threading.Thread(target=_monitor_gmail,
                         args=(stop_event, rules, memory_str), daemon=True).start()


def _stop_monitors():
    with _state_lock:
        ev = _state.get("stop_event")
        if ev:
            ev.set()
        _state["stop_event"] = None


# ── Actions ────────────────────────────────────────────────────────────────────
def _action_enable(platforms: list) -> str:
    with _state_lock:
        _state["enabled"]   = True
        _state["platforms"] = platforms
    _start_monitors(platforms)
    with _state_lock:
        status = _state["status"]
    return f"Auto-reply enabled on {', '.join(platforms)}. Current status: {status}."

def _action_disable() -> str:
    _stop_monitors()
    with _state_lock:
        _state["enabled"] = False
    return "Auto-reply disabled. No more automatic responses will be sent."

def _action_status() -> str:
    with _state_lock:
        enabled   = _state["enabled"]
        status    = _state["status"]
        platforms = _state["platforms"]
    log   = _load_log()
    rules = _load_rules()
    return (
        f"Auto-reply: {'🟢 ENABLED' if enabled else '🔴 DISABLED'}\n"
        f"Status:     {status}\n"
        f"Platforms:  {', '.join(platforms)}\n"
        f"Rules:      {len(rules.get('contacts',{}))} contact(s), "
        f"{len(rules.get('keywords',{}))} keyword(s)\n"
        f"Replies sent (logged): {len(log)}"
    )

def _action_set_rule(contact="", keyword="", rule_type="", value="", tone="") -> str:
    rules = _load_rules()
    if contact:
        entry = rules.setdefault("contacts", {}).get(contact.lower(), {})
        if tone:        entry["tone"]         = tone
        if rule_type == "block":        entry["block"]        = True
        if rule_type == "always_reply": entry["always_reply"] = True
        if value:       entry["auto_reply"]   = value
        rules["contacts"][contact.lower()] = entry
        _save_rules(rules)
        return f"Rule set for contact '{contact}'."
    elif keyword:
        rules.setdefault("keywords", {})[keyword.lower()] = {
            "auto_reply": value or "",
            "priority":   rule_type or "normal"
        }
        _save_rules(rules)
        return f"Keyword rule set for '{keyword}'."
    return "Please specify a contact or keyword."

def _action_remove_rule(contact="", keyword="") -> str:
    rules = _load_rules()
    if contact and contact.lower() in rules.get("contacts", {}):
        del rules["contacts"][contact.lower()]
        _save_rules(rules)
        return f"Rule for '{contact}' removed."
    if keyword and keyword.lower() in rules.get("keywords", {}):
        del rules["keywords"][keyword.lower()]
        _save_rules(rules)
        return f"Keyword rule for '{keyword}' removed."
    return "Rule not found."

def _action_list_rules() -> str:
    rules    = _load_rules()
    contacts = rules.get("contacts", {})
    keywords = rules.get("keywords", {})
    default  = rules.get("default", {})
    lines    = ["Auto-Reply Rules:"]
    if contacts:
        lines.append("\nContacts:")
        for name, r in contacts.items():
            lines.append(f"  • {name}: {json.dumps(r)}")
    if keywords:
        lines.append("\nKeywords:")
        for kw, r in keywords.items():
            lines.append(f"  • '{kw}': {r.get('auto_reply','')[:60]}")
    lines.append(f"\nDefault tone: {default.get('tone','friendly')}")
    return "\n".join(lines)

def _action_set_status(status: str, custom_msg: str = "") -> str:
    with _state_lock:
        _state["status"]     = status
        _state["custom_msg"] = custom_msg
    return f"Auto-reply status set to: {status}." + (f" ({custom_msg})" if custom_msg else "")

def _action_preview(sender: str, message: str, platform: str = "whatsapp") -> str:
    rules  = _load_rules()
    with _state_lock:
        status = _state["status"]
    reply  = _generate_reply(sender, message, platform, status, rules)
    return f"Preview reply to '{sender}':\n\n{reply}"

def _action_reply_now(sender: str, message: str, platform: str = "whatsapp") -> str:
    """Manually trigger an AI reply right now via send_message.py."""
    rules  = _load_rules()
    with _state_lock:
        status = _state["status"]
    reply  = _generate_reply(sender, message, platform, status, rules)

    try:
        from actions.send_message import send_message
        send_message(
            parameters={
                "receiver":     sender,
                "message_text": reply,
                "platform":     platform,
            },
            response=None, player=None, session_memory=None
        )
        _append_log({"platform": platform, "sender": sender,
                      "message": message, "reply": reply, "manual": True})
        return f"Reply sent to {sender} via {platform}: {reply}"
    except Exception as e:
        return f"Generated reply (send failed: {e}):\n{reply}"


# ── Entry point ────────────────────────────────────────────────────────────────
def auto_reply(parameters: dict, player=None) -> str:
    action     = parameters.get("action", "status").lower()
    platforms  = parameters.get("platforms", ["whatsapp", "telegram", "gmail"])
    contact    = parameters.get("contact", "")
    keyword    = parameters.get("keyword", "")
    rule_type  = parameters.get("rule_type", "")
    value      = parameters.get("value", "")
    tone       = parameters.get("tone", "")
    status     = parameters.get("status", "away")
    custom_msg = parameters.get("custom_msg", "")
    sender     = parameters.get("sender", "")
    message    = parameters.get("message", "")
    platform   = parameters.get("platform", "whatsapp")

    if isinstance(platforms, str):
        platforms = [p.strip() for p in platforms.split(",")]

    print(f"[AutoReply] action={action}")
    if player:
        player.write_log(f"[auto_reply] {action}")

    try:
        if action == "enable":
            return _action_enable(platforms)
        elif action == "disable":
            return _action_disable()
        elif action == "status":
            return _action_status()
        elif action == "set_rule":
            return _action_set_rule(contact, keyword, rule_type, value, tone)
        elif action == "remove_rule":
            return _action_remove_rule(contact, keyword)
        elif action == "list_rules":
            return _action_list_rules()
        elif action == "set_status":
            return _action_set_status(status, custom_msg)
        elif action == "preview":
            if not sender or not message:
                return "Please provide sender and message to preview."
            return _action_preview(sender, message, platform)
        elif action == "reply_now":
            if not sender or not message:
                return "Please provide sender and message."
            return _action_reply_now(sender, message, platform)
        else:
            return (f"Unknown auto_reply action: {action}. "
                    "Try: enable, disable, status, set_rule, remove_rule, "
                    "list_rules, set_status, preview, reply_now.")
    except Exception as e:
        result = f"Auto-reply error: {e}"
        print(f"[AutoReply] ❌ {result}")
        if player:
            player.write_log(f"[auto_reply] ERROR: {result}")
        return result
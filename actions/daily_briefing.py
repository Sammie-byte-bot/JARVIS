# actions/daily_briefing.py
# JARVIS Daily Briefing — combines weather, calendar, email, news,
# reminders, tasks, M-Pesa summary, and a motivational close
# into one smooth spoken morning report.
#
# Trigger phrases:
#   "JARVIS, good morning"
#   "JARVIS, give me my daily briefing"
#   "JARVIS, what's my morning report"
#   "JARVIS, brief me on weather and news only"
#   "JARVIS, what's on my schedule today"

import json
from datetime import datetime
from pathlib  import Path
from memory.api_key_manager import get_action_key

BASE_DIR   = Path(__file__).resolve().parent.parent
API_CONFIG = BASE_DIR / "config" / "api_keys.json"


# ── helpers ────────────────────────────────────────────────────────────────────
def _get_api_key() -> str:
    # Use Key 3 (actions) for daily briefing
    return get_action_key()

def _safe(fn, label: str) -> str:
    """Run a section — never crash the whole briefing."""
    try:
        result = fn()
        return (result or "").strip()
    except Exception as e:
        print(f"[Briefing] ⚠️  {label}: {e}")
        return ""

def _get_user_name() -> str:
    try:
        from memory.memory_manager import load_memory
        return load_memory().get("identity", {}).get("name", {}).get("value", "")
    except Exception:
        return ""

def _get_user_city() -> str:
    try:
        from memory.memory_manager import load_memory
        return load_memory().get("identity", {}).get("city", {}).get("value", "Nairobi")
    except Exception:
        return "Nairobi"


# ── sections ───────────────────────────────────────────────────────────────────
def _greeting() -> str:
    hour = datetime.now().hour
    tod  = "Good morning" if hour < 12 else ("Good afternoon" if hour < 17 else "Good evening")
    name = _get_user_name()
    day  = datetime.now().strftime("%A, %B %d, %Y")
    t    = datetime.now().strftime("%I:%M %p")
    return f"{tod}{', ' + name if name else ''}. It is {t} on {day}."


def _weather(city: str = "") -> str:
    from actions.weather_report import weather_action
    city   = city or _get_user_city()
    result = weather_action(parameters={"city": city}, player=None)
    return f"Weather in {city}: {result}" if result else ""


def _calendar() -> str:
    from actions.calendar_control import calendar_control
    result = calendar_control(parameters={"action": "today"}, player=None)
    return result or "No events scheduled for today."


def _email() -> str:
    from actions.email_control import email_control
    count   = email_control(parameters={"action": "unread_count"}, player=None) or ""
    summary = email_control(parameters={"action": "summarize", "max_results": 3}, player=None) or ""
    parts   = [p for p in [count, summary] if p and "unavailable" not in p.lower()]
    return "\n".join(parts) if parts else "Your inbox is clear."


def _news(category: str = "general", max_items: int = 3) -> str:
    from actions.news_briefing import news_briefing
    return news_briefing(
        parameters={"action": "headlines", "category": category, "max_items": max_items},
        player=None
    ) or "No headlines available."


def _reminders() -> str:
    for p in [BASE_DIR / "config" / "reminders.json",
              BASE_DIR / "data"   / "reminders.json"]:
        if p.exists():
            today   = datetime.now().date().isoformat()
            data    = json.loads(p.read_text())
            todays  = [r for r in data if r.get("date", "").startswith(today)]
            if not todays:
                return "No reminders set for today."
            lines = ["Today's reminders:"]
            for r in todays:
                lines.append(f"  • {r.get('time','')} — {r.get('message','')}")
            return "\n".join(lines)
    return ""   # no reminders file — skip silently


def _tasks() -> str:
    for p in [BASE_DIR / "config" / "tasks.json",
              BASE_DIR / "data"   / "tasks.json"]:
        if p.exists():
            tasks   = json.loads(p.read_text())
            pending = [t for t in tasks if not t.get("done", False)]
            if not pending:
                return "All tasks complete — nothing pending."
            lines = [f"{len(pending)} pending task(s):"]
            for t in pending[:5]:
                pri = t.get("priority", "")
                lines.append(f"  • {t.get('title','?')}" + (f" [{pri}]" if pri else ""))
            return "\n".join(lines)
    return ""   # no task file — skip silently


def _motivation(name: str = "") -> str:
    try:
        import google.generativeai as genai
        genai.configure(api_key=_get_api_key())
        model  = genai.GenerativeModel("gemini-2.0-flash")
        prompt = (
            f"Give one short powerful motivational sentence for today. "
            f"Be original and energetic. Max 20 words. No quotes or labels."
        )
        return model.generate_content(prompt).text.strip()
    except Exception:
        return "Make every moment count today."


# ── assembler ──────────────────────────────────────────────────────────────────
_SECTION_FNS = {
    "greeting":   _greeting,
    "weather":    _weather,
    "calendar":   _calendar,
    "reminders":  _reminders,
    "tasks":      _tasks,
    "email":      _email,
    "news":       _news,
    "motivation": _motivation,
}

_FULL_ORDER = ["greeting", "weather", "calendar", "reminders",
               "tasks", "email", "news", "mpesa", "motivation"]

# Shortcut: asking only for one topic
_SHORTCUT_MAP = {
    "weather":   ["greeting", "weather"],
    "calendar":  ["greeting", "calendar", "reminders"],
    "email":     ["greeting", "email"],
    "news":      ["greeting", "news"],
    "mpesa":     ["greeting", "mpesa"],
    "tasks":     ["greeting", "tasks", "reminders"],
    "reminders": ["greeting", "reminders"],
    "motivation":["motivation"],
}


def _build(sections: list, city: str = "") -> str:
    parts = []
    for sec in sections:
        fn = _SECTION_FNS.get(sec)
        if not fn:
            continue
        # Pass city to weather section
        if sec == "weather":
            text = _safe(lambda: _weather(city), "Weather")
        else:
            text = _safe(fn, sec.capitalize())

        if text:
            parts.append(text)

    # Wrap the motivation line
    if parts and sections[-1] == "motivation":
        parts[-1] = "And finally — " + parts[-1]

    return "\n\n".join(parts)


def _save_briefing(text: str):
    try:
        save_dir = BASE_DIR / "data" / "briefings"
        save_dir.mkdir(parents=True, exist_ok=True)
        fname = save_dir / f"briefing_{datetime.now().strftime('%Y%m%d_%H%M')}.txt"
        fname.write_text(text, encoding="utf-8")
        print(f"[Briefing] 💾 {fname.name}")
    except Exception as e:
        print(f"[Briefing] Save failed: {e}")


# ── entry point ────────────────────────────────────────────────────────────────
def daily_briefing(parameters: dict, player=None, speak=None) -> str:
    action   = parameters.get("action", "full").lower()
    city     = parameters.get("city", "").strip()
    save     = bool(parameters.get("save", False))
    sections = parameters.get("sections", None)   # explicit list override

    print(f"[Briefing] 🌅 action={action} city={city or 'auto'}")
    if player:
        player.write_log("[briefing] Assembling daily briefing...")
        player.set_state("THINKING")

    try:
        # Determine which sections to run
        if sections:
            run = sections
        elif action in _SHORTCUT_MAP:
            run = _SHORTCUT_MAP[action]
        else:
            run = _FULL_ORDER   # full briefing

        result = _build(run, city=city)

        if not result.strip():
            result = "I was unable to gather enough information for your briefing right now."

        if save:
            _save_briefing(result)

        print(f"[Briefing] ✅ {len(result)} chars, {len(result.splitlines())} lines")
        if player:
            player.write_log(f"[briefing] Done.")

        return result

    except Exception as e:
        err = f"Briefing error: {e}"
        print(f"[Briefing] ❌ {err}")
        if player:
            player.write_log(f"[briefing] ERROR: {err}")
        return err
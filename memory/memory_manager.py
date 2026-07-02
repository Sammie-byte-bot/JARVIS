# memory/memory_manager.py
# JARVIS Memory System — v3 "EPISODIC + LEARNING"
# ─────────────────────────────────────────────────────────────────────────────
# NEW IN v3:
#   ✅ Episodic memory  — logs WHAT JARVIS DID with outcomes
#                         "Last Tuesday you posted to Instagram, got 340 likes"
#   ✅ Action history   — every tool call + result stored with timestamp
#   ✅ Preference learning — tracks what user approved vs changed vs rejected
#   ✅ Context compression — rolls old turns into a paragraph so nothing drops
#   ✅ Smarter extraction — Groq primary (fast), Gemini fallback, never fails
#   ✅ Pattern detection — notices recurring requests and flags them
#   ✅ All original categories preserved + backward compatible
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import json
import re
import sys
import threading
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock
from .api_key_manager import get_jarvislive_key

# ── paths ─────────────────────────────────────────────────────────────────────
def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR          = get_base_dir()
MEMORY_PATH       = BASE_DIR / "memory" / "long_term.json"
EPISODES_PATH     = BASE_DIR / "memory" / "episodes.json"
ACTION_LOG_PATH   = BASE_DIR / "memory" / "action_history.json"
PREFERENCES_PATH  = BASE_DIR / "memory" / "learned_prefs.json"
CONTEXT_LOG_PATH  = BASE_DIR / "memory" / "context_log.json"

_lock             = Lock()
MAX_VALUE_LENGTH  = 400
MAX_EPISODES      = 500       # rolling window
MAX_ACTION_LOG    = 1000
MAX_CONTEXT_TURNS = 20        # compress when exceeding this


# ══════════════════════════════════════════════════════════════════════════════
#  BASE MEMORY (original system, backward compatible)
# ══════════════════════════════════════════════════════════════════════════════

def _empty_memory() -> dict:
    return {
        "identity":      {},
        "preferences":   {},
        "projects":      {},
        "relationships": {},
        "wishes":        {},
        "notes":         {},
    }


def load_memory() -> dict:
    if not MEMORY_PATH.exists():
        return _empty_memory()
    with _lock:
        try:
            data = json.loads(MEMORY_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                base = _empty_memory()
                for key in base:
                    if key not in data:
                        data[key] = {}
                return data
            return _empty_memory()
        except Exception as e:
            print(f"[Memory] ⚠️ Load error: {e}")
            return _empty_memory()


def save_memory(memory: dict) -> None:
    if not isinstance(memory, dict):
        return
    MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        MEMORY_PATH.write_text(
            json.dumps(memory, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )


def _truncate_value(val: str) -> str:
    if isinstance(val, str) and len(val) > MAX_VALUE_LENGTH:
        return val[:MAX_VALUE_LENGTH].rstrip() + "…"
    return val


def _recursive_update(target: dict, updates: dict) -> bool:
    changed = False
    for key, value in updates.items():
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, dict) and "value" not in value:
            if key not in target or not isinstance(target[key], dict):
                target[key] = {}
                changed = True
            if _recursive_update(target[key], value):
                changed = True
        else:
            if isinstance(value, dict) and "value" in value:
                new_val = _truncate_value(str(value["value"]))
            else:
                new_val = _truncate_value(str(value))
            entry    = {"value": new_val, "updated": datetime.now().strftime("%Y-%m-%d")}
            existing = target.get(key, {})
            if not isinstance(existing, dict) or existing.get("value") != new_val:
                target[key] = entry
                changed = True
    return changed


def update_memory(memory_update: dict) -> dict:
    if not isinstance(memory_update, dict) or not memory_update:
        return load_memory()
    memory = load_memory()
    if _recursive_update(memory, memory_update):
        save_memory(memory)
        print(f"[Memory] 💾 Saved: {list(memory_update.keys())}")
    return memory


# ══════════════════════════════════════════════════════════════════════════════
#  EPISODIC MEMORY — what JARVIS did, when, and what happened
# ══════════════════════════════════════════════════════════════════════════════

def _load_episodes() -> list:
    if not EPISODES_PATH.exists():
        return []
    try:
        return json.loads(EPISODES_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save_episodes(episodes: list) -> None:
    EPISODES_PATH.parent.mkdir(parents=True, exist_ok=True)
    if len(episodes) > MAX_EPISODES:
        episodes = episodes[-MAX_EPISODES:]
    EPISODES_PATH.write_text(json.dumps(episodes, indent=2, ensure_ascii=False), encoding="utf-8")


def log_episode(tool: str, action: str, result: str, details: dict = None) -> None:
    """
    Called from main.py _execute_tool after every successful tool call.
    Stores what JARVIS did so it can refer back to past actions.
    """
    episodes = _load_episodes()
    episode  = {
        "ts":      datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "date":    datetime.now().strftime("%A, %B %d"),
        "tool":    tool,
        "action":  action,
        "result":  str(result)[:300],
        "details": details or {},
    }
    episodes.append(episode)
    _save_episodes(episodes)


def get_recent_episodes(hours: int = 24, tool_filter: str = "") -> list:
    """Return episodes from the last N hours, optionally filtered by tool."""
    cutoff   = datetime.now() - timedelta(hours=hours)
    episodes = _load_episodes()
    out      = []
    for ep in reversed(episodes):
        try:
            ep_dt = datetime.strptime(ep["ts"], "%Y-%m-%d %H:%M:%S")
            if ep_dt < cutoff:
                break
            if tool_filter and ep.get("tool","") != tool_filter:
                continue
            out.append(ep)
        except Exception:
            continue
    return out


def format_episodes_for_prompt(hours: int = 48) -> str:
    """Format recent episodes so JARVIS can reference past actions naturally."""
    episodes = get_recent_episodes(hours=hours)
    if not episodes:
        return ""
    lines = ["[RECENT ACTIONS — refer to these naturally if relevant]"]
    seen_tools: dict[str, int] = defaultdict(int)
    for ep in episodes[:15]:   # cap at 15 to save tokens
        tool   = ep.get("tool","")
        action = ep.get("action","")
        result = ep.get("result","")[:120]
        date   = ep.get("date","")
        seen_tools[tool] += 1
        lines.append(f"• {date} — {tool}/{action}: {result}")
    return "\n".join(lines) + "\n"


# ══════════════════════════════════════════════════════════════════════════════
#  ACTION HISTORY — granular log of every tool call
# ══════════════════════════════════════════════════════════════════════════════

def _load_action_log() -> list:
    if not ACTION_LOG_PATH.exists():
        return []
    try:
        return json.loads(ACTION_LOG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []


def log_action(tool: str, args: dict, result: str) -> None:
    """Lightweight log of every tool call — called from _execute_tool."""
    log = _load_action_log()
    log.append({
        "ts":     datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "tool":   tool,
        "args":   {k: str(v)[:80] for k, v in args.items()},
        "result": str(result)[:200],
    })
    if len(log) > MAX_ACTION_LOG:
        log = log[-MAX_ACTION_LOG:]
    ACTION_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    ACTION_LOG_PATH.write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")


def get_action_history(tool: str = "", hours: int = 168) -> list:
    """Get action history for a specific tool in the last N hours (default 7 days)."""
    cutoff = datetime.now() - timedelta(hours=hours)
    log    = _load_action_log()
    out    = []
    for entry in reversed(log):
        try:
            dt = datetime.strptime(entry["ts"], "%Y-%m-%d %H:%M:%S")
            if dt < cutoff:
                break
            if tool and entry.get("tool","") != tool:
                continue
            out.append(entry)
        except Exception:
            continue
    return out


# ══════════════════════════════════════════════════════════════════════════════
#  PREFERENCE LEARNING — what the user approved, changed, or repeated
# ══════════════════════════════════════════════════════════════════════════════

def _load_prefs() -> dict:
    if not PREFERENCES_PATH.exists():
        return {}
    try:
        return json.loads(PREFERENCES_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_prefs(prefs: dict) -> None:
    PREFERENCES_PATH.parent.mkdir(parents=True, exist_ok=True)
    PREFERENCES_PATH.write_text(json.dumps(prefs, indent=2, ensure_ascii=False), encoding="utf-8")


def learn_preference(context: str, choice: str, outcome: str = "approved") -> None:
    """
    Record what the user preferred in a given context.
    context  : e.g. 'instagram_post_time', 'youtube_privacy', 'web_palette'
    choice   : e.g. '09:00', 'unlisted', 'midnight_gold'
    outcome  : 'approved' | 'changed' | 'rejected'
    """
    prefs = _load_prefs()
    if context not in prefs:
        prefs[context] = []
    prefs[context].append({
        "choice":  choice,
        "outcome": outcome,
        "ts":      datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })
    # Keep last 50 entries per context
    prefs[context] = prefs[context][-50:]
    _save_prefs(prefs)


def get_preferred_choice(context: str) -> str:
    """
    Return the most-approved choice for a given context.
    Used by tools to pre-fill defaults based on past behaviour.
    """
    prefs = _load_prefs()
    entries = prefs.get(context, [])
    if not entries:
        return ""
    # Score: approved=+2, changed=+1, rejected=-1
    scores: dict[str, float] = defaultdict(float)
    for e in entries:
        w = {"approved": 2.0, "changed": 1.0, "rejected": -1.0}.get(e["outcome"], 0)
        scores[e["choice"]] += w
    if not scores:
        return ""
    return max(scores, key=lambda k: scores[k])


def format_preferences_for_prompt() -> str:
    """Add learned preferences to the system prompt so JARVIS uses them automatically."""
    prefs = _load_prefs()
    if not prefs:
        return ""
    lines = ["[LEARNED PREFERENCES — apply these defaults silently]"]
    for context, entries in list(prefs.items())[:12]:
        best = get_preferred_choice(context)
        if best:
            lines.append(f"• {context.replace('_',' ')}: {best}")
    return "\n".join(lines) + "\n" if len(lines) > 1 else ""


# ══════════════════════════════════════════════════════════════════════════════
#  CONTEXT COMPRESSION — compress old turns into a summary paragraph
# ══════════════════════════════════════════════════════════════════════════════

def _load_context_log() -> list:
    if not CONTEXT_LOG_PATH.exists():
        return []
    try:
        return json.loads(CONTEXT_LOG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save_context_log(turns: list) -> None:
    CONTEXT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONTEXT_LOG_PATH.write_text(json.dumps(turns, indent=2, ensure_ascii=False), encoding="utf-8")


def append_context_turn(user: str, jarvis: str) -> None:
    """Add a conversation turn to the rolling context log."""
    turns = _load_context_log()
    turns.append({
        "ts":     datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "user":   user[:300],
        "jarvis": jarvis[:300],
    })
    _save_context_log(turns)


def get_compressed_context(groq_call_fn=None) -> str:
    """
    Return a compressed summary of recent conversation turns.
    If the log is short, return it verbatim.
    If it's long, compress older turns into a paragraph using Groq.
    """
    turns = _load_context_log()
    if not turns:
        return ""

    # Keep last N turns verbatim — always show these
    recent_count = 6
    recent_turns = turns[-recent_count:]
    older_turns  = turns[:-recent_count]

    recent_lines = []
    for t in recent_turns:
        recent_lines.append(f"User: {t['user']}")
        recent_lines.append(f"JARVIS: {t['jarvis']}")

    if not older_turns:
        return "[RECENT CONVERSATION]\n" + "\n".join(recent_lines) + "\n"

    # Compress older turns
    compressed_summary = ""
    if groq_call_fn and older_turns:
        try:
            raw_older = "\n".join(
                f"User: {t['user']} | JARVIS: {t['jarvis']}"
                for t in older_turns[-20:]  # compress up to 20 older turns
            )
            compressed_summary = groq_call_fn(
                f"Summarise this conversation history in 3-5 sentences. "
                f"Focus on: what was discussed, what JARVIS did, user preferences shown.\n\n"
                f"{raw_older}",
                model="llama-3.1-8b-instant",
                max_tokens=200,
            )
        except Exception:
            compressed_summary = ""

    parts = ["[CONVERSATION CONTEXT]"]
    if compressed_summary:
        parts.append(f"Earlier summary: {compressed_summary}")
    parts.append("Recent turns:")
    parts.extend(recent_lines)
    return "\n".join(parts) + "\n"


def trim_context_log(keep: int = 100) -> None:
    """Keep only the last N turns in the log file."""
    turns = _load_context_log()
    if len(turns) > keep:
        _save_context_log(turns[-keep:])


# ══════════════════════════════════════════════════════════════════════════════
#  PATTERN DETECTION — notice recurring requests
# ══════════════════════════════════════════════════════════════════════════════

def detect_patterns() -> str:
    """
    Analyse action history to find recurring patterns.
    Returns a string JARVIS can use to proactively offer suggestions.
    """
    log = _load_action_log()
    if len(log) < 5:
        return ""

    # Count tool usage in last 7 days
    cutoff = datetime.now() - timedelta(days=7)
    counts: dict[str, int] = defaultdict(int)
    hour_counts: dict[str, list] = defaultdict(list)

    for entry in log:
        try:
            dt = datetime.strptime(entry["ts"], "%Y-%m-%d %H:%M:%S")
            if dt < cutoff:
                continue
            tool = entry.get("tool","")
            counts[tool] += 1
            hour_counts[tool].append(dt.hour)
        except Exception:
            continue

    if not counts:
        return ""

    lines = ["[USAGE PATTERNS — use to proactively offer help]"]
    for tool, count in sorted(counts.items(), key=lambda x: -x[1])[:5]:
        hours = hour_counts[tool]
        if hours:
            avg_hour = int(sum(hours) / len(hours))
            time_str = f"{avg_hour:02d}:00"
            lines.append(f"• {tool}: used {count}x this week, usually around {time_str}")

    return "\n".join(lines) + "\n" if len(lines) > 1 else ""


# ══════════════════════════════════════════════════════════════════════════════
#  SMART MEMORY EXTRACTION (Groq primary, Gemini fallback)
# ══════════════════════════════════════════════════════════════════════════════

_last_memory_input  = ""
_memory_fail_count  = 0
_MAX_MEMORY_FAILS   = 5

_SKIP_STARTS = (
    "what time", "weather", "play ", "open ", "search for",
    "remind me", "set a", "turn on", "turn off", "volume",
    "thanks", "thank you", "ok", "okay", "yes", "no",
    "got it", "sure", "alright", "good morning", "hey",
    "what is", "how do", "can you", "please",
)


def _quick_ai(prompt: str, groq_call_fn=None, max_tokens: int = 8) -> str:
    """Fast AI call for YES/NO checks."""
    if groq_call_fn:
        try:
            return groq_call_fn(prompt, model="llama-3.1-8b-instant", max_tokens=max_tokens)
        except Exception:
            pass
    try:
        from google import genai as _genai
        # Use Key 1 (core) for memory extraction
        api_key = get_jarvislive_key()
        client = _genai.Client(api_key=api_key)
        resp   = client.models.generate_content(model="gemini-2.0-flash", contents=prompt)
        return resp.text.strip()
    except Exception:
        return ""


def _extract_ai(prompt: str, groq_call_fn=None, max_tokens: int = 500) -> str:
    """Full extraction AI call."""
    if groq_call_fn:
        try:
            return groq_call_fn(prompt, model="llama-3.3-70b-versatile", max_tokens=max_tokens)
        except Exception as e:
            print(f"[Memory] Groq extraction failed: {e} — trying Gemini")
    try:
        from google import genai as _genai
        # Use Key 1 (core) for memory extraction
        api_key = get_jarvislive_key()
        client = _genai.Client(api_key=api_key)
        resp   = client.models.generate_content(model="gemini-2.0-flash", contents=prompt)
        return resp.text.strip()
    except Exception as e:
        print(f"[Memory] Gemini extraction also failed: {e}")
        return ""


def should_extract_memory(user_text: str, jarvis_text: str, groq_call_fn=None) -> bool:
    """Stage 1: Fast YES/NO check — should we extract memories from this turn?"""
    ul = user_text.lower().strip()
    if len(ul) < 8:
        return False
    if any(ul.startswith(p) for p in _SKIP_STARTS):
        return False

    combined = f"User: {user_text[:300]}\nJARVIS: {jarvis_text[:200]}"
    result   = _quick_ai(
        f"Does this conversation contain ANY personal fact worth saving?\n"
        f"(name, age, city, job, preferences, hobbies, projects, relationships, plans, habits)\n"
        f"Reply ONLY: YES or NO\n\n{combined}",
        groq_call_fn=groq_call_fn,
        max_tokens=5,
    )
    return "YES" in result.upper()


def extract_memory(user_text: str, jarvis_text: str, groq_call_fn=None) -> dict:
    """Stage 2: Full extraction — returns memory_update dict."""
    combined = f"User: {user_text[:500]}\nJARVIS: {jarvis_text[:300]}"
    raw = _extract_ai(
        f"Extract ALL memorable personal facts from this conversation.\n"
        f"Return ONLY valid JSON. Use {{}} if truly nothing to save.\n\n"
        f"Categories:\n"
        f"  identity      → name, age, birthday, city, job, nationality, language, school\n"
        f"  preferences   → favorite food/color/music/sport/game/film/book/artist, hobbies, dislikes\n"
        f"  projects      → things being built, ongoing work, goals, active ideas\n"
        f"  relationships → friends, family, partner, colleagues (e.g. friend_mark: 'close friend')\n"
        f"  wishes        → future plans, things to buy, travel dreams\n"
        f"  notes         → habits, schedule, anything else worth remembering\n\n"
        f"Rules:\n"
        f"- Be generous: if it MIGHT be worth remembering, include it\n"
        f"- Extract from BOTH user and JARVIS turns\n"
        f"- Skip: one-time commands, weather, reminders, search results\n"
        f"- Values in concise English\n\n"
        f'Format: {{"identity":{{"name":{{"value":"Mark"}}}}}}\n\n'
        f"Conversation:\n{combined}\n\nJSON:",
        groq_call_fn=groq_call_fn,
        max_tokens=500,
    )
    if not raw:
        return {}
    try:
        raw = re.sub(r"```(?:json)?", "", raw).strip().rstrip("`").strip()
        m   = re.search(r"(\{[\s\S]*\})", raw)
        if m:
            raw = m.group(1)
        return json.loads(raw) if raw and raw != "{}" else {}
    except Exception:
        return {}


def update_memory_from_conversation(
    user_text:   str,
    jarvis_text: str,
    groq_call_fn = None,
) -> None:
    """
    Full pipeline: check → extract → save → log episode.
    Call this from main.py after every completed turn.
    Thread-safe, never raises.
    """
    global _last_memory_input, _memory_fail_count

    user_text   = (user_text   or "").strip()
    jarvis_text = (jarvis_text or "").strip()

    if len(user_text) < 5 or user_text == _last_memory_input:
        return
    _last_memory_input = user_text

    if _memory_fail_count >= _MAX_MEMORY_FAILS:
        print("[Memory] ⏸ Skipping — too many failures recently")
        return

    try:
        # Always log to context
        append_context_turn(user_text, jarvis_text)

        if not should_extract_memory(user_text, jarvis_text, groq_call_fn):
            _memory_fail_count = 0
            return

        data = extract_memory(user_text, jarvis_text, groq_call_fn)
        if data:
            update_memory(data)
            print(f"[Memory] ✅ Extracted: {list(data.keys())}")
            _memory_fail_count = 0

    except Exception as e:
        _memory_fail_count += 1
        e_str = str(e)
        if "429" in e_str or "rate" in e_str.lower() or "quota" in e_str.lower():
            print(f"[Memory] ⚠️ Rate limited ({_memory_fail_count}/{_MAX_MEMORY_FAILS})")
        else:
            print(f"[Memory] ⚠️ {e_str[:80]}")


# ══════════════════════════════════════════════════════════════════════════════
#  FORMAT FOR PROMPT — everything JARVIS needs to know about the user
# ══════════════════════════════════════════════════════════════════════════════

def format_memory_for_prompt(memory: dict | None = None, groq_call_fn=None) -> str:
    """
    Build the complete memory context block for the system prompt.
    Includes: personal facts + learned preferences + recent episodes + patterns.
    Capped at ~2500 tokens total.
    """
    if memory is None:
        memory = load_memory()

    parts = []

    # ── Personal facts ────────────────────────────────────────────────────────
    fact_lines = []
    identity  = memory.get("identity", {})
    id_fields = ["name","age","birthday","city","job","language","school","nationality"]
    for field in id_fields:
        entry = identity.get(field)
        if entry:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                fact_lines.append(f"{field.title()}: {val}")
    for key, entry in identity.items():
        if key in id_fields:
            continue
        val = entry.get("value") if isinstance(entry, dict) else entry
        if val:
            fact_lines.append(f"{key.replace('_',' ').title()}: {val}")

    prefs = memory.get("preferences", {})
    if prefs:
        fact_lines.append("\nPreferences:")
        for key, entry in list(prefs.items())[:12]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                fact_lines.append(f"  - {key.replace('_',' ').title()}: {val}")

    projects = memory.get("projects", {})
    if projects:
        fact_lines.append("\nActive Projects / Goals:")
        for key, entry in list(projects.items())[:6]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                fact_lines.append(f"  - {key.replace('_',' ').title()}: {val}")

    rels = memory.get("relationships", {})
    if rels:
        fact_lines.append("\nPeople in their life:")
        for key, entry in list(rels.items())[:8]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                fact_lines.append(f"  - {key.replace('_',' ').title()}: {val}")

    wishes = memory.get("wishes", {})
    if wishes:
        fact_lines.append("\nWishes / Plans:")
        for key, entry in list(wishes.items())[:6]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                fact_lines.append(f"  - {key.replace('_',' ').title()}: {val}")

    notes = memory.get("notes", {})
    if notes:
        fact_lines.append("\nNotes:")
        for key, entry in list(notes.items())[:6]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                fact_lines.append(f"  - {key}: {val}")

    if fact_lines:
        parts.append(
            "[WHAT YOU KNOW ABOUT THIS PERSON — use naturally, never recite as a list]\n"
            + "\n".join(fact_lines)
        )

    # ── Learned preferences ───────────────────────────────────────────────────
    pref_str = format_preferences_for_prompt()
    if pref_str:
        parts.append(pref_str)

    # ── Recent episodes ───────────────────────────────────────────────────────
    ep_str = format_episodes_for_prompt(hours=48)
    if ep_str:
        parts.append(ep_str)

    # ── Usage patterns ────────────────────────────────────────────────────────
    pat_str = detect_patterns()
    if pat_str:
        parts.append(pat_str)

    if not parts:
        return ""

    result = "\n\n".join(parts)
    if len(result) > 2500:
        result = result[:2497] + "…"

    return result + "\n"


# ══════════════════════════════════════════════════════════════════════════════
#  CONVENIENCE FUNCTIONS (unchanged API for backward compatibility)
# ══════════════════════════════════════════════════════════════════════════════

def remember(key: str, value: str, category: str = "notes") -> str:
    valid = {"identity","preferences","projects","relationships","wishes","notes"}
    if category not in valid:
        category = "notes"
    update_memory({category: {key: {"value": value}}})
    return f"Remembered: {category}/{key} = {value}"


def forget(key: str, category: str = "notes") -> str:
    memory = load_memory()
    cat    = memory.get(category, {})
    if key in cat:
        del cat[key]
        memory[category] = cat
        save_memory(memory)
        return f"Forgotten: {category}/{key}"
    return f"Not found: {category}/{key}"


# Aliases for backward compatibility
forget_memory = forget

def should_extract_memory_compat(user_text: str, jarvis_text: str, api_key: str) -> bool:
    """Backward-compatible wrapper for old Gemini-based signature."""
    return should_extract_memory(user_text, jarvis_text)

def extract_memory_compat(user_text: str, jarvis_text: str, api_key: str) -> dict:
    """Backward-compatible wrapper."""
    return extract_memory(user_text, jarvis_text)
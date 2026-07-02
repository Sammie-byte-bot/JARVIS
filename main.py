import asyncio
import threading
import json
import sys
import traceback
import time
from pathlib import Path

import pyaudio
from google import genai
from google.genai import types
from ui import JarvisUI
from memory.memory_manager import (
    load_memory, update_memory, format_memory_for_prompt,
    log_episode, log_action, update_memory_from_conversation,
)
from memory.api_key_manager import get_jarvislive_key

from actions.flight_finder        import flight_finder
from actions.open_app             import open_app
from actions.weather_report       import weather_action
from actions.send_message         import send_message
from actions.reminder             import reminder
from actions.computer_settings    import computer_settings
from actions.screen_processor     import screen_process
from actions.youtube_video        import youtube_video
from actions.cmd_control          import cmd_control
from actions.desktop              import desktop_control
from actions.browser_control      import browser_control
from actions.file_controller      import file_controller
from actions.code_helper          import code_helper
from actions.dev_agent            import dev_agent
from actions.web_search           import web_search as web_search_action
from actions.computer_control     import computer_control
from actions.game_updater         import game_updater
from actions.calendar_control     import calendar_control
from actions.email_control        import email_control
from actions.news_briefing        import news_briefing
from actions.music_control        import music_control
from actions.clipboard_manager    import clipboard_manager
from actions.call_manager         import call_manager
from actions.auto_reply           import auto_reply
from actions.daily_briefing       import daily_briefing
from actions.ecommerce_dashboard  import ecommerce_dashboard
from actions.password_manager     import password_manager
from actions.web_builder          import web_builder
from actions.social_media_manager import social_media_manager
from actions.social_scheduler     import start_scheduler
from startup_password_gate        import run_password_gate
from actions.proactive_monitor    import start_monitor
from actions.goal_planner         import goal_planner
from actions.document_intelligence import document_intelligence, start_document_watcher
from actions.analytics_reporter    import analytics_reporter
from agent.task_queue              import smart_agent, list_tasks, get_task_result


# ══════════════════════════════════════════════════════════════════════════════
#  PATHS & AUDIO CONSTANTS
# ══════════════════════════════════════════════════════════════════════════════

def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


BASE_DIR        = get_base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"
PROMPT_PATH     = BASE_DIR / "core"   / "prompt.txt"

LIVE_MODEL = "models/gemini-2.5-flash-native-audio-preview-12-2025"
FORMAT              = pyaudio.paInt16
CHANNELS            = 1
SEND_SAMPLE_RATE    = 16000
RECEIVE_SAMPLE_RATE = 24000
CHUNK_SIZE          = 1024

pya = pyaudio.PyAudio()


# ══════════════════════════════════════════════════════════════════════════════
#  CONFIG HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def _load_config() -> dict:
    with open(API_CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

def _get_gemini_key() -> str:
    return get_jarvislive_key()

def _get_groq_key() -> str:
    return _load_config().get("groq_api_key", "")

def _load_system_prompt() -> str:
    try:
        return PROMPT_PATH.read_text(encoding="utf-8")
    except Exception:
        return (
            "You are JARVIS, Tony Stark's AI assistant. "
            "Be concise, direct, and always use the provided tools to complete tasks. "
            "Never simulate or guess results — always call the appropriate tool."
        )


# ══════════════════════════════════════════════════════════════════════════════
#  GROQ — used for ALL text tasks (memory, briefing, auto-reply, etc.)
# ══════════════════════════════════════════════════════════════════════════════

def groq_call(
    prompt:     str,
    system:     str  = "",
    model:      str  = "llama-3.1-8b-instant",
    max_tokens: int  = 512,
    json_mode:  bool = False,
) -> str:
    groq_key = _get_groq_key()

    if groq_key:
        try:
            from groq import Groq
            client   = Groq(api_key=groq_key)
            messages = []
            if system:
                messages.append({"role": "system", "content": system})
            messages.append({"role": "user", "content": prompt})

            kwargs = dict(model=model, messages=messages,
                          max_tokens=max_tokens, temperature=0.7)
            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}

            resp = client.chat.completions.create(**kwargs)
            return resp.choices[0].message.content.strip()

        except Exception as e:
            err = str(e).lower()
            if any(x in err for x in ("rate", "429", "limit", "quota", "exceeded")):
                print(f"[Groq] ⚠️  Rate limited — falling back to Gemini: {e}")
            else:
                print(f"[Groq] ⚠️  Error — falling back to Gemini: {e}")

    try:
        import google.generativeai as gai
        gai.configure(api_key=_get_gemini_key())
        full = f"{system}\n\n{prompt}" if system else prompt
        m    = gai.GenerativeModel("gemini-2.0-flash")
        return m.generate_content(full).text.strip()
    except Exception as e:
        print(f"[AI] ❌ Both Groq and Gemini failed: {e}")
        raise


def groq_json(prompt: str, system: str = "", max_tokens: int = 512) -> dict:
    raw   = groq_call(prompt, system, max_tokens=max_tokens, json_mode=True)
    clean = raw.strip()
    if clean.startswith("```"):
        clean = "\n".join(clean.split("\n")[1:])
    if clean.endswith("```"):
        clean = "\n".join(clean.split("\n")[:-1])
    return json.loads(clean.strip())


# ══════════════════════════════════════════════════════════════════════════════
#  MEMORY — powered by Groq
# ══════════════════════════════════════════════════════════════════════════════

_last_memory_input = ""
_memory_fail_count = 0
_MEMORY_SKIP_STARTS = (
    "what time", "weather", "play ", "open ", "search for",
    "remind me", "set a", "turn on", "turn off", "volume",
    "thanks", "thank you", "ok", "okay", "yes", "no",
    "got it", "sure", "alright", "good morning", "hey",
)


def _should_extract(user_text: str, jarvis_text: str) -> bool:
    ul = user_text.lower().strip()
    if len(ul) < 8:
        return False
    if any(ul.startswith(p) for p in _MEMORY_SKIP_STARTS):
        return False
    try:
        result = groq_call(
            f'Does this conversation contain a personal fact worth saving long-term?\n'
            f'Facts = name, age, city, job, preferences, relationships, projects.\n'
            f'User: "{user_text}"\nAssistant: "{jarvis_text}"\n'
            f'Reply with ONLY: YES or NO',
            model="llama-3.1-8b-instant",
            max_tokens=5,
        ).upper()
        return "YES" in result
    except Exception:
        return False


def _extract_memory_data(user_text: str, jarvis_text: str) -> dict:
    try:
        data = groq_json(
            f'Extract personal facts from this conversation.\n'
            f'User: "{user_text}"\nAssistant: "{jarvis_text}"\n\n'
            f'Return ONLY valid JSON (omit empty categories):\n'
            f'{{"identity":{{"name":{{"value":"..."}},"city":{{"value":"..."}}}},'
            f'"preferences":{{"favorite_food":{{"value":"..."}}}},'
            f'"projects":{{"current_project":{{"value":"..."}}}},'
            f'"relationships":{{"partner_name":{{"value":"..."}}}},'
            f'"wishes":{{"travel_goal":{{"value":"..."}}}},'
            f'"notes":{{"habit":{{"value":"..."}}}}}}\n'
            f'Values in English. Return {{}} if nothing to save.',
            max_tokens=300,
        )
        return {k: v for k, v in data.items() if v}
    except Exception as e:
        print(f"[Memory] extract error: {e}")
        return {}


def _update_memory_async(user_text: str, jarvis_text: str) -> None:
    global _last_memory_input, _memory_fail_count

    update_memory_from_conversation(
        user_text   = user_text,
        jarvis_text = jarvis_text,
        groq_call_fn= groq_call,
    )

    if len(user_text) < 5 or user_text == _last_memory_input:
        return
    _last_memory_input = user_text

    if _memory_fail_count >= 5:
        print("[Memory] ⏸  Skipping — too many recent failures")
        return

    try:
        if not _should_extract(user_text, jarvis_text):
            return
        data = _extract_memory_data(user_text, jarvis_text)
        if data:
            update_memory(data)
            print(f"[Memory] ✅ {list(data.keys())}")
            _memory_fail_count = 0
    except Exception as e:
        _memory_fail_count += 1
        e_str = str(e)
        if "429" in e_str or "rate" in e_str.lower() or "quota" in e_str.lower():
            print(f"[Memory] ⚠️  Rate limited ({_memory_fail_count}/5)")
        else:
            print(f"[Memory] ⚠️  {e_str[:80]}")


# ══════════════════════════════════════════════════════════════════════════════
#  TOOL DECLARATIONS
# ══════════════════════════════════════════════════════════════════════════════

TOOL_DECLARATIONS = [
    {
        "name": "open_app",
        "description": (
            "Opens any application on the Windows computer. "
            "Use this whenever the user asks to open, launch, or start any app, "
            "website, or program. Always call this tool — never just say you opened it."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "app_name": {
                    "type": "STRING",
                    "description": "Exact name of the application (e.g. 'WhatsApp', 'Chrome', 'Spotify')"
                }
            },
            "required": ["app_name"]
        }
    },
    {
        "name": "web_search",
        "description": "Searches the web for any information.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query":  {"type": "STRING", "description": "Search query"},
                "mode":   {"type": "STRING", "description": "search (default) or compare"},
                "items":  {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Items to compare"},
                "aspect": {"type": "STRING", "description": "price | specs | reviews"},
            },
            "required": ["query"]
        }
    },
    {
        "name": "weather_report",
        "description": "Gets real-time weather information for a city.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "city": {"type": "STRING", "description": "City name"}
            },
            "required": ["city"]
        }
    },
    {
        "name": "send_message",
        "description": "Sends a text message via WhatsApp, Telegram, or other messaging platform.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "receiver":     {"type": "STRING", "description": "Recipient contact name"},
                "message_text": {"type": "STRING", "description": "The message to send"},
                "platform":     {"type": "STRING", "description": "Platform: WhatsApp, Telegram, etc."},
            },
            "required": ["receiver", "message_text", "platform"]
        }
    },
    {
        "name": "reminder",
        "description": "Sets a timed reminder using Windows Task Scheduler.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "date":    {"type": "STRING", "description": "Date in YYYY-MM-DD format"},
                "time":    {"type": "STRING", "description": "Time in HH:MM format (24h)"},
                "message": {"type": "STRING", "description": "Reminder message text"},
            },
            "required": ["date", "time", "message"]
        }
    },
    {
        "name": "youtube_video",
        "description": (
            "Controls YouTube. Use for: playing videos, summarizing a video's content, "
            "getting video info, or showing trending videos."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":  {"type": "STRING",  "description": "play | open_app | pause | resume | next | previous | describe | summarize | get_info | trending (default: play)"},
                "query":   {"type": "STRING",  "description": "Search query for play action or the video URL"},
                "use_app": {"type": "BOOLEAN", "description": "Prefer the YouTube app instead of browser when playing videos"},
                "save":    {"type": "BOOLEAN", "description": "Save summary to Notepad (summarize only)"},
                "region":  {"type": "STRING",  "description": "Country code for trending e.g. TR, US"},
                "url":     {"type": "STRING",  "description": "Video URL for get_info or describe actions"},
            },
            "required": []
        }
    },
    {
    "name": "screen_process",
        "description": (
            "Captures and analyzes the screen or webcam image using Gemini vision. "
            "MUST be called when user asks what is on screen, what you see, "
            "analyze my screen, look at camera, watch me, etc. "
            "You have NO visual ability without this tool. "
            "After calling this tool, stay SILENT — the vision module speaks directly."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "angle": {"type": "STRING",  "description": "'screen' to capture display, 'camera' for webcam. Auto-detected if omitted."},
                "text":  {"type": "STRING",  "description": "The question or instruction about the captured image"},
                "force": {"type": "BOOLEAN", "description": "Force re-analysis even if screen hasn't changed (default: false)"},
            },
            "required": ["text"]
        }
    },
    {
        "name": "computer_settings",
        "description": (
            "Controls the computer: volume, brightness, window management, keyboard shortcuts, "
            "typing text on screen, closing apps, fullscreen, dark mode, WiFi, restart, shutdown, "
            "scrolling, tab management, zoom, screenshots, lock screen, refresh/reload page. "
            "Use for ANY single computer control command. NEVER route to agent_task."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "The action to perform"},
                "description": {"type": "STRING", "description": "Natural language description of what to do"},
                "value":       {"type": "STRING", "description": "Optional value: volume level, text to type, etc."},
            },
            "required": []
        }
    },
    {
        "name": "browser_control",
        "description": (
            "Controls the web browser. Use for: opening websites, searching the web, "
            "clicking elements, filling forms, scrolling, any web-based task."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING",  "description": "go_to | search | click | type | scroll | fill_form | smart_click | smart_type | get_text | press | close"},
                "url":         {"type": "STRING",  "description": "URL for go_to action"},
                "query":       {"type": "STRING",  "description": "Search query for search action"},
                "selector":    {"type": "STRING",  "description": "CSS selector for click/type"},
                "text":        {"type": "STRING",  "description": "Text to click or type"},
                "description": {"type": "STRING",  "description": "Element description for smart_click/smart_type"},
                "direction":   {"type": "STRING",  "description": "up or down for scroll"},
                "key":         {"type": "STRING",  "description": "Key name for press action"},
                "incognito":   {"type": "BOOLEAN", "description": "Open in private/incognito mode"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "file_controller",
        "description": "Manages files and folders: list, create, delete, move, copy, rename, read, write, find, disk usage.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING",  "description": "list | create_file | create_folder | delete | move | copy | rename | read | write | find | largest | disk_usage | organize_desktop | info"},
                "path":        {"type": "STRING",  "description": "File/folder path or shortcut: desktop, downloads, documents, home"},
                "destination": {"type": "STRING",  "description": "Destination path for move/copy"},
                "new_name":    {"type": "STRING",  "description": "New name for rename"},
                "content":     {"type": "STRING",  "description": "Content for create_file/write"},
                "name":        {"type": "STRING",  "description": "File name to search for"},
                "extension":   {"type": "STRING",  "description": "File extension to search (e.g. .pdf)"},
                "count":       {"type": "INTEGER", "description": "Number of results for largest"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "cmd_control",
        "description": (
            "Runs CMD/terminal commands via natural language: disk space, processes, "
            "system info, network, find files, or anything in the command line."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "task":    {"type": "STRING",  "description": "Natural language description of what to do"},
                "visible": {"type": "BOOLEAN", "description": "Open visible CMD window. Default: true"},
                "command": {"type": "STRING",  "description": "Optional: exact command if already known"},
            },
            "required": ["task"]
        }
    },
    {
        "name": "desktop_control",
        "description": "Controls the desktop: wallpaper, organize, clean, list, stats.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "wallpaper | wallpaper_url | organize | clean | list | stats | task"},
                "path":   {"type": "STRING", "description": "Image path for wallpaper"},
                "url":    {"type": "STRING", "description": "Image URL for wallpaper_url"},
                "mode":   {"type": "STRING", "description": "by_type or by_date for organize"},
                "task":   {"type": "STRING", "description": "Natural language desktop task"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "code_helper",
        "description": "Writes, edits, explains, runs, or builds code files.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING",  "description": "write | edit | explain | run | build | auto (default: auto)"},
                "description": {"type": "STRING",  "description": "What the code should do or what change to make"},
                "language":    {"type": "STRING",  "description": "Programming language (default: python)"},
                "output_path": {"type": "STRING",  "description": "Where to save the file"},
                "file_path":   {"type": "STRING",  "description": "Path to existing file for edit/explain/run/build"},
                "code":        {"type": "STRING",  "description": "Raw code string for explain"},
                "args":        {"type": "STRING",  "description": "CLI arguments for run/build"},
                "timeout":     {"type": "INTEGER", "description": "Execution timeout in seconds (default: 30)"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "dev_agent",
        "description": "Builds complete multi-file projects from scratch: plans, writes files, installs deps, opens VSCode, runs and fixes errors.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "description":  {"type": "STRING",  "description": "What the project should do"},
                "language":     {"type": "STRING",  "description": "Programming language (default: python)"},
                "project_name": {"type": "STRING",  "description": "Optional project folder name"},
                "timeout":      {"type": "INTEGER", "description": "Run timeout in seconds (default: 30)"},
            },
            "required": ["description"]
        }
    },
    {
        "name": "agent_task",
        "description": (
            "Executes complex multi-step autonomous tasks using a ReAct reasoning loop. "
            "JARVIS thinks, acts, observes the result, and repeats until the goal is done. "
            "Tasks run in the background and survive JARVIS restarts. "
            "Use for: deep web research + save to file, find and organise documents, "
            "monitor a website for changes, send a report email after research, "
            "any multi-step workflow requiring multiple tools. "
            "NOT for single commands — use the specific tool directly for those."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":   {"type": "STRING", "description": "start (default) | list | status | cancel | resume"},
                "goal":     {"type": "STRING", "description": "Full description of what to accomplish, including any constraints or output format"},
                "priority": {"type": "STRING", "description": "low | normal | high (default: normal)"},
                "task_id":  {"type": "STRING", "description": "Task ID for status/cancel/resume actions"},
            },
            "required": []
        }
    },
    {
        "name": "computer_control",
        "description": "Direct computer control: type, click, hotkeys, scroll, move mouse, screenshots, find elements on screen.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING",  "description": "type | smart_type | click | double_click | right_click | hotkey | press | scroll | move | copy | paste | screenshot | wait | clear_field | focus_window | screen_find | screen_click | random_data | user_data"},
                "text":        {"type": "STRING",  "description": "Text to type or paste"},
                "x":           {"type": "INTEGER", "description": "X coordinate"},
                "y":           {"type": "INTEGER", "description": "Y coordinate"},
                "keys":        {"type": "STRING",  "description": "Key combination e.g. 'ctrl+c'"},
                "key":         {"type": "STRING",  "description": "Single key e.g. 'enter'"},
                "direction":   {"type": "STRING",  "description": "up | down | left | right"},
                "amount":      {"type": "INTEGER", "description": "Scroll amount (default: 3)"},
                "seconds":     {"type": "NUMBER",  "description": "Seconds to wait"},
                "title":       {"type": "STRING",  "description": "Window title for focus_window"},
                "description": {"type": "STRING",  "description": "Element description for screen_find/screen_click"},
                "type":        {"type": "STRING",  "description": "Data type for random_data"},
                "field":       {"type": "STRING",  "description": "Field for user_data: name|email|city"},
                "clear_first": {"type": "BOOLEAN", "description": "Clear field before typing (default: true)"},
                "path":        {"type": "STRING",  "description": "Save path for screenshot"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "game_updater",
        "description": (
            "THE ONLY tool for ANY Steam or Epic Games request. "
            "Use for: installing, downloading, updating games, listing installed games, "
            "checking download status, scheduling updates. "
            "ALWAYS call directly for any Steam/Epic/game request. "
            "NEVER use agent_task, browser_control, or web_search for Steam/Epic."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":             {"type": "STRING",  "description": "update | install | list | download_status | schedule | cancel_schedule | schedule_status (default: update)"},
                "platform":           {"type": "STRING",  "description": "steam | epic | both (default: both)"},
                "game_name":          {"type": "STRING",  "description": "Game name (partial match supported)"},
                "app_id":             {"type": "STRING",  "description": "Steam AppID for install (optional)"},
                "hour":               {"type": "INTEGER", "description": "Hour for scheduled update 0-23 (default: 3)"},
                "minute":             {"type": "INTEGER", "description": "Minute for scheduled update 0-59 (default: 0)"},
                "shutdown_when_done": {"type": "BOOLEAN", "description": "Shut down PC when download finishes"},
            },
            "required": []
        }
    },
    {
        "name": "flight_finder",
        "description": "Searches Google Flights and speaks the best options.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "origin":      {"type": "STRING",  "description": "Departure city or airport code"},
                "destination": {"type": "STRING",  "description": "Arrival city or airport code"},
                "date":        {"type": "STRING",  "description": "Departure date (any format)"},
                "return_date": {"type": "STRING",  "description": "Return date for round trips"},
                "passengers":  {"type": "INTEGER", "description": "Number of passengers (default: 1)"},
                "cabin":       {"type": "STRING",  "description": "economy | premium | business | first"},
                "save":        {"type": "BOOLEAN", "description": "Save results to Notepad"},
            },
            "required": ["origin", "destination", "date"]
        }
    },
    {
        "name": "save_memory",
        "description": (
            "Save an important personal fact about the user to long-term memory. "
            "Call this silently whenever the user reveals something worth remembering: "
            "name, age, city, job, preferences, hobbies, relationships, projects, or future plans. "
            "Do NOT call for: weather, reminders, searches, or one-time commands. "
            "Do NOT announce that you are saving — just call it silently. "
            "Values must be in English regardless of the conversation language."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {
                    "type": "STRING",
                    "description": (
                        "identity — name, age, birthday, city, job, language, nationality | "
                        "preferences — favorite food/color/music/film/game/sport, hobbies | "
                        "projects — active projects, goals, things being built | "
                        "relationships — friends, family, partner, colleagues | "
                        "wishes — future plans, things to buy, travel dreams | "
                        "notes — habits, schedule, anything else worth remembering"
                    )
                },
                "key":   {"type": "STRING", "description": "Short snake_case key (e.g. name, favorite_food, sister_name)"},
                "value": {"type": "STRING", "description": "Concise value in English (e.g. Fatih, pizza, older sister)"},
            },
            "required": ["category", "key", "value"]
        }
    },
    {
    "name": "calendar_control",
    "description": (
        "Manages the user's calendar. "
        "Use for: checking today's schedule, listing/searching events, adding events "
        "(with optional recurrence), deleting events, rescheduling missed or future events, "
        "checking missed events from the past 24 hours, and calendar stats."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action":      {"type": "STRING",  "description": "today | list | upcoming | add | delete | find | reschedule | missed | stats"},
            "title":       {"type": "STRING",  "description": "Event title (for add/delete/find/reschedule)"},
            "start":       {"type": "STRING",  "description": "Start time — ISO or natural: 'tomorrow at 3pm', 'next Monday 10:00', '2025-06-15 14:00'"},
            "end":         {"type": "STRING",  "description": "End time (optional, default: start + 1 hour)"},
            "new_start":   {"type": "STRING",  "description": "New start time for reschedule action"},
            "description": {"type": "STRING",  "description": "Event description"},
            "location":    {"type": "STRING",  "description": "Event location"},
            "recurrence":  {"type": "STRING",  "description": "Repeat rule: daily | weekly | monthly | every Monday | weekdays | weekends"},
            "query":       {"type": "STRING",  "description": "Search term for find action"},
            "max_results": {"type": "INTEGER", "description": "Max events to return (default: 10)"},
        },
        "required": ["action"]
    }
},
    {
        "name": "email_control",
        "description": (
            "Manages emails. Use for: reading inbox, sending emails, searching emails, "
            "summarizing unread messages, marking as read, or deleting emails."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING",  "description": "read | send | search | summarize | mark_read | delete | unread_count"},
                "to":          {"type": "STRING",  "description": "Recipient email address for send"},
                "subject":     {"type": "STRING",  "description": "Email subject for send"},
                "body":        {"type": "STRING",  "description": "Email body for send"},
                "query":       {"type": "STRING",  "description": "Search query or filter for read/search/delete"},
                "max_results": {"type": "INTEGER", "description": "Max emails to return (default: 5)"},
                "unread_only": {"type": "BOOLEAN", "description": "Only show unread emails"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "news_briefing",
        "description": "Gets news and headlines for any topic or category.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":    {"type": "STRING",  "description": "headlines | briefing | topic | trending"},
                "category":  {"type": "STRING",  "description": "general | technology | business | sports | health | science | entertainment | world"},
                "query":     {"type": "STRING",  "description": "Topic to search (for topic action)"},
                "country":   {"type": "STRING",  "description": "Country code e.g. us, gb, ke (default: us)"},
                "max_items": {"type": "INTEGER", "description": "Number of articles (default: 5)"},
                "city":      {"type": "STRING",  "description": "User's city for personalized briefing"},
            },
            "required": []
        }
    },
    {
        "name": "music_control",
        "description": "Controls music playback via Spotify or system player.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING",  "description": "play | pause | resume | next | previous | current | volume | search | queue | like | shuffle | repeat | playlist"},
                "query":  {"type": "STRING",  "description": "Song, artist, or playlist name to play/search"},
                "volume": {"type": "INTEGER", "description": "Volume level 0–100"},
                "name":   {"type": "STRING",  "description": "Playlist name to play"},
                "uri":    {"type": "STRING",  "description": "Spotify URI to play directly"},
                "type":   {"type": "STRING",  "description": "Search type: track | playlist | album | artist"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "clipboard_manager",
        "description": "Manages clipboard and clipboard history.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING",  "description": "get | set | history | clear | search | paste_item | save | delete_item"},
                "text":   {"type": "STRING",  "description": "Text to copy to clipboard (for set)"},
                "query":  {"type": "STRING",  "description": "Search term (for search)"},
                "index":  {"type": "INTEGER", "description": "Item index from history (for paste_item / delete_item)"},
                "limit":  {"type": "INTEGER", "description": "Max history items to show (default: 10)"},
                "label":  {"type": "STRING",  "description": "Label to tag a saved clipboard entry"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "call_manager",
        "description": "Makes and manages calls via WhatsApp, Telegram, Skype, or Phone Link.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":   {"type": "STRING",  "description": "call | end_call | answer | reject | status"},
                "contact":  {"type": "STRING",  "description": "Contact name or phone number"},
                "platform": {"type": "STRING",  "description": "whatsapp (default) | telegram | skype | phone | twilio"},
                "video":    {"type": "BOOLEAN", "description": "True for video call (default: False)"},
                "message":  {"type": "STRING",  "description": "Spoken message for Twilio automated calls"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "auto_reply",
        "description": "Manages AI-powered auto-replies for WhatsApp, Telegram, and Gmail.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":     {"type": "STRING", "description": "enable | disable | status | set_rule | remove_rule | list_rules | set_status | preview | reply_now"},
                "platforms":  {"type": "ARRAY",  "items": {"type": "STRING"}, "description": "['whatsapp','telegram','gmail'] — default: all three"},
                "contact":    {"type": "STRING", "description": "Contact name for set_rule / remove_rule"},
                "keyword":    {"type": "STRING", "description": "Keyword trigger for set_rule"},
                "rule_type":  {"type": "STRING", "description": "block | always_reply | normal"},
                "value":      {"type": "STRING", "description": "Fixed reply text (leave empty for AI-generated)"},
                "tone":       {"type": "STRING", "description": "Reply tone for this contact e.g. 'professional', 'warm'"},
                "status":     {"type": "STRING", "description": "away | busy | in_meeting | sleeping | custom"},
                "custom_msg": {"type": "STRING", "description": "Message when status=custom"},
                "sender":     {"type": "STRING", "description": "Sender name for preview / reply_now"},
                "message":    {"type": "STRING", "description": "Incoming message text for preview / reply_now"},
                "platform":   {"type": "STRING", "description": "whatsapp | telegram | gmail (for reply_now / preview)"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "daily_briefing",
        "description": (
            "Delivers JARVIS's daily briefing — weather, calendar, emails, news, reminders, "
            "tasks, M-Pesa summary, store notifications, and a motivational close. "
            "Use for: 'good morning', 'daily briefing', 'morning report', 'brief me'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":   {"type": "STRING", "description": "full (default) | weather | calendar | email | news | mpesa | tasks | reminders | store | motivation"},
                "city":     {"type": "STRING", "description": "City for weather (default: from memory or Nairobi)"},
                "sections": {"type": "ARRAY",  "items": {"type": "STRING"}, "description": "Explicit list of sections to include"},
                "save":     {"type": "BOOLEAN","description": "Save briefing to file (default: false)"},
            },
            "required": []
        }
    },
    {
        "name": "ecommerce_dashboard",
        "description": "Reads and manages your ecommerce store from Firebase Firestore.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":   {"type": "STRING",  "description": "summary | notifications | orders | new_orders | order_detail | update_order | customers | low_stock | out_of_stock | update_stock | revenue | top_products"},
                "period":   {"type": "STRING",  "description": "today (default) | week | month | last_month"},
                "order_id": {"type": "STRING",  "description": "Firestore document ID for order_detail or update_order"},
                "status":   {"type": "STRING",  "description": "New status: pending | processing | shipped | delivered"},
                "product":  {"type": "STRING",  "description": "Product name (partial match) for update_stock"},
                "quantity": {"type": "INTEGER", "description": "New stock quantity for update_stock"},
                "limit":    {"type": "INTEGER", "description": "Max results to return (default: 10)"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "password_manager",
        "description": "Manages the JARVIS startup password gate.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":       {"type": "STRING", "description": "set | change | disable | enable | log"},
                "password":     {"type": "STRING", "description": "The new (or current) password"},
                "old_password": {"type": "STRING", "description": "Current password (required for 'change')"},
                "limit":        {"type": "INTEGER", "description": "Max log entries to show (default: 20)"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "web_builder",
        "description": (
            "Builds complete, production-grade websites autonomously. "
            "Stack: HTML + Tailwind CSS + Vanilla JavaScript + Firebase. "
            "NEVER use dev_agent for websites — always use this tool."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "build | replica | plan | deploy | preview"},
                "description": {"type": "STRING", "description": "Full description of the website for 'build' action"},
                "site_name":   {"type": "STRING", "description": "Short kebab-case folder name (e.g. 'my-shop')"},
                "deploy":      {"type": "BOOLEAN","description": "Deploy to Firebase Hosting after build. Default: false."},
            },
            "required": []
        }
    },
    {
        "name": "social_media",
        "description": (
            "Full social media management — posts, reads, and monitors Instagram, Facebook, "
            "YouTube, TikTok, and WhatsApp. Use for channel stats, posting, scheduling, "
            "analytics, captions, inbox, comments, and notifications."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":        {"type": "STRING", "description": "post | story | reel | carousel | schedule | schedule_list | schedule_remove | schedule_enable | schedule_disable | analytics | caption | ideas | history | status | dashboard | notifications | messages | friend_requests | channel | videos | comments | connect_youtube | token_exchange | content_folder"},
                "platform":      {"type": "STRING", "description": "instagram | facebook | youtube | tiktok | whatsapp | all (default: instagram)"},
                "text":          {"type": "STRING", "description": "Post caption or message text"},
                "topic":         {"type": "STRING", "description": "Topic for AI caption generation"},
                "language":      {"type": "STRING", "description": "bilingual (default) | english | swahili"},
                "file_path":     {"type": "STRING", "description": "Local file path or filename"},
                "image_urls":    {"type": "ARRAY",  "items": {"type": "STRING"}, "description": "Public image URLs for carousel"},
                "title":         {"type": "STRING", "description": "YouTube video title"},
                "tags":          {"type": "ARRAY",  "items": {"type": "STRING"}, "description": "YouTube tags"},
                "privacy":       {"type": "STRING", "description": "public | unlisted | private (YouTube, default: public)"},
                "thumbnail":     {"type": "STRING", "description": "Local path to thumbnail image (YouTube)"},
                "is_video":      {"type": "BOOLEAN","description": "True if file is video (WhatsApp status)"},
                "post_type":     {"type": "STRING", "description": "feed (default) | reel | story | carousel"},
                "days":          {"type": "INTEGER","description": "Analytics period in days (default: 7)"},
                "count":         {"type": "INTEGER","description": "Number of items to fetch"},
                "time":          {"type": "STRING", "description": "Schedule time HH:MM (24h)"},
                "schedule_days": {"type": "STRING", "description": "'daily' or 'mon,wed,fri'"},
                "label":         {"type": "STRING", "description": "Friendly name for scheduled job"},
                "job_id":        {"type": "STRING", "description": "Job ID for schedule_remove/enable/disable"},
                "short_token":   {"type": "STRING", "description": "Facebook short-lived token for token_exchange"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "proactive_monitor",
        "description": (
            "Controls JARVIS's proactive monitoring and reminder system. "
            "Use for: setting a proactive reminder that JARVIS will speak at a specific time, "
            "enabling or disabling platform monitoring (email, social, calendar, files), "
            "checking what the monitor is currently watching."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":   {"type": "STRING",  "description": "add_reminder | status | enable | disable"},
                "message":  {"type": "STRING",  "description": "Reminder message text (for add_reminder)"},
                "fire_at":  {"type": "STRING",  "description": "Time to fire: 'HH:MM' for today, or 'YYYY-MM-DD HH:MM' for specific date"},
                "repeat":   {"type": "BOOLEAN", "description": "Repeat daily at the same time (default: false)"},
                "platform": {"type": "STRING",  "description": "email | social | calendar | files | all (for enable/disable)"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "document_intelligence",
        "description": (
            "Indexes, searches, summarises, and answers questions about documents on your PC. "
            "Reads: PDF, Word, Excel, PowerPoint, text files, Python, CSV, and more. "
            "Use for: finding a document by content or name, summarising any file, "
            "answering questions using document content, listing recent files, "
            "rebuilding the document index. "
            "All processing is LOCAL — no content leaves your PC."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": (
                        "search       — find documents by keyword or description\n"
                        "summarise    — read and summarise a specific document\n"
                        "answer       — answer a question using document content\n"
                        "build_index  — scan all folders and rebuild the search index\n"
                        "stats        — show index size and composition\n"
                        "list_recent  — list most recently modified documents"
                    )
                },
                "query":  {"type": "STRING",  "description": "Search query, question, or document description"},
                "path":   {"type": "STRING",  "description": "Full file path for summarise action"},
                "max":    {"type": "INTEGER", "description": "Max results to return (default: 5)"},
                "folder": {"type": "STRING",  "description": "Filter results to a specific folder name"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "analytics_reporter",
        "description": (
            "Generates comprehensive analytics reports and summaries. "
            "Creates a beautiful HTML report on your Desktop covering: "
            "JARVIS tool usage patterns, goal progress with visual bars, "
            "social media performance, memory growth, and AI insights. "
            "Use for: weekly report, productivity summary, tool usage stats, "
            "how is my YouTube doing this month, what did I use JARVIS for most."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": (
                        "report   — full HTML report (opens in browser)\n"
                        "summary  — spoken 2-3 sentence summary\n"
                        "tools    — tool usage breakdown\n"
                        "goals    — goal progress\n"
                        "social   — social media stats\n"
                        "memory   — memory growth stats"
                    )
                },
                "days": {"type": "INTEGER", "description": "Report period in days (default: 7)"},
                "open": {"type": "BOOLEAN", "description": "Open HTML report in browser (default: true)"},
            },
            "required": ["action"]
        }
    },
]


# ══════════════════════════════════════════════════════════════════════════════
#  JARVIS LIVE CLASS
# ══════════════════════════════════════════════════════════════════════════════

class JarvisLive:

    def __init__(self, ui: JarvisUI):
        self.ui                      = ui
        self.session                 = None
        self.audio_in_queue          = None
        self.out_queue               = None
        self._loop                   = None
        self._is_speaking            = False
        self._speaking_lock          = threading.Lock()
        self._awaiting_text_response = False
        self._session_alive          = False
        self._interrupted            = False
        self._interrupt_signal_time  = 0
        self._interrupt_debounce_ms  = 300
        self._speak_start_time       = 0
        self._min_speak_before_interrupt = 500
        self.ui.on_text_command      = self._on_text_command

    def _on_text_command(self, text: str):
        if not self._loop or not self.session:
            return
        self._awaiting_text_response = True
        self.ui.set_state("PROCESSING")
        asyncio.run_coroutine_threadsafe(
            self.session.send_client_content(
                turns={"parts": [{"text": text}]},
                turn_complete=True
            ),
            self._loop
        )

    def set_speaking(self, value: bool):
        with self._speaking_lock:
            was_speaking      = self._is_speaking
            self._is_speaking = value

        if not value and was_speaking:
            self._flush_audio_queue()

        if value:
            self._interrupted           = False
            self._interrupt_signal_time = 0
            self._speak_start_time      = time.time()
            self.ui.set_state("SPEAKING")
        elif not self.ui.muted:
            self.ui.set_state("LISTENING")

    def _flush_audio_queue(self):
        if self.audio_in_queue is None:
            return
        drained = 0
        while not self.audio_in_queue.empty():
            try:
                self.audio_in_queue.get_nowait()
                drained += 1
            except Exception:
                break
        if drained:
            print(f"[JARVIS] 🔇 Flushed {drained} stale audio chunks")

    def speak(self, text: str):
        if not self._loop or not self.session:
            return
        asyncio.run_coroutine_threadsafe(
            self.session.send_client_content(
                turns={"parts": [{"text": text}]},
                turn_complete=True
            ),
            self._loop
        )

    def speak_error(self, tool_name: str, error: str):
        short = str(error)[:120]
        self.ui.write_log(f"ERR: {tool_name} — {short}")
        self.speak(f"Sir, {tool_name} encountered an error. {short}")

    def _build_config(self) -> types.LiveConnectConfig:
        from datetime import datetime

        try:
            print("[JARVIS] 📋 Loading memory...", flush=True)
            memory  = load_memory()
            mem_str = format_memory_for_prompt(memory, groq_call_fn=groq_call)
            print("[JARVIS] 📋 Memory loaded", flush=True)
        except Exception as e:
            print(f"[JARVIS] ⚠️  Memory load error: {e}", flush=True)
            mem_str = ""

        try:
            print("[JARVIS] 📋 Loading system prompt...", flush=True)
            sys_prompt = _load_system_prompt()
            print("[JARVIS] 📋 System prompt loaded", flush=True)
        except Exception as e:
            print(f"[JARVIS] ⚠️  System prompt error: {e}", flush=True)
            sys_prompt = "You are JARVIS."

        now      = datetime.now()
        time_str = now.strftime("%A, %B %d, %Y — %I:%M %p")
        time_ctx = (
            f"[CURRENT DATE & TIME]\n"
            f"Right now it is: {time_str}\n"
            f"Use this to calculate exact times for reminders.\n\n"
        )

        parts = [time_ctx]
        if mem_str:
            parts.append(mem_str)
        parts.append(sys_prompt)

        print("[JARVIS] 📋 Building LiveConnectConfig...", flush=True)
        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            output_audio_transcription={},
            input_audio_transcription={},
            system_instruction="\n".join(parts),
            tools=[{"function_declarations": TOOL_DECLARATIONS}],
            session_resumption=types.SessionResumptionConfig(),
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name="Charon"
                    )
                )
            ),
        )

    # ── tool executor ──────────────────────────────────────────────────────────

    async def _execute_tool(self, fc) -> types.FunctionResponse:
        name = fc.name
        args = dict(fc.args or {})

        print(f"[JARVIS] 🔧 {name}  {args}")
        self.ui.set_state("THINKING")

        if name == "save_memory":
            category = args.get("category", "notes")
            key      = args.get("key", "")
            value    = args.get("value", "")
            if key and value:
                update_memory({category: {key: {"value": value}}})
                print(f"[Memory] 💾 save_memory: {category}/{key} = {value}")
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response={"result": "ok", "silent": True}
            )

        loop   = asyncio.get_event_loop()
        result = "Done."

        try:
            if name == "open_app":
                r      = await loop.run_in_executor(None, lambda: open_app(parameters=args, response=None, player=self.ui))
                result = r or f"Opened {args.get('app_name')}."
            elif name == "weather_report":
                r      = await loop.run_in_executor(None, lambda: weather_action(parameters=args, player=self.ui))
                result = r or "Weather delivered."
            elif name == "browser_control":
                r      = await loop.run_in_executor(None, lambda: browser_control(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "file_controller":
                r      = await loop.run_in_executor(None, lambda: file_controller(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "send_message":
                r      = await loop.run_in_executor(None, lambda: send_message(parameters=args, response=None, player=self.ui, session_memory=None))
                result = r or f"Message sent to {args.get('receiver')}."
            elif name == "reminder":
                r      = await loop.run_in_executor(None, lambda: reminder(parameters=args, response=None, player=self.ui))
                result = r or "Reminder set."
            elif name == "youtube_video":
                r      = await loop.run_in_executor(None, lambda: youtube_video(parameters=args, response=None, player=self.ui))
                result = r or "Done."
            elif name == "screen_process":
                threading.Thread(
                    target=screen_process,
                    kwargs={"parameters": args, "response": None,
                            "player": self.ui, "session_memory": None},
                    daemon=True
                ).start()
                result = "Vision module activated. Stay completely silent — vision module will speak directly."
            elif name == "computer_settings":
                r      = await loop.run_in_executor(None, lambda: computer_settings(parameters=args, response=None, player=self.ui))
                result = r or "Done."
            elif name == "cmd_control":
                r      = await loop.run_in_executor(None, lambda: cmd_control(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "desktop_control":
                r      = await loop.run_in_executor(None, lambda: desktop_control(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "code_helper":
                r      = await loop.run_in_executor(None, lambda: code_helper(parameters=args, player=self.ui, speak=self.speak))
                result = r or "Done."
            elif name == "dev_agent":
                r      = await loop.run_in_executor(None, lambda: dev_agent(parameters=args, player=self.ui, speak=self.speak))
                result = r or "Done."
            elif name == "agent_task":
                r      = await loop.run_in_executor(None, lambda: smart_agent(parameters=args, player=self.ui, speak=self.speak))
                result = r or "Done."
            elif name == "web_search":
                r      = await loop.run_in_executor(None, lambda: web_search_action(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "computer_control":
                r      = await loop.run_in_executor(None, lambda: computer_control(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "game_updater":
                r      = await loop.run_in_executor(None, lambda: game_updater(parameters=args, player=self.ui, speak=self.speak))
                result = r or "Done."
            elif name == "flight_finder":
                r      = await loop.run_in_executor(None, lambda: flight_finder(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "calendar_control":
                r      = await loop.run_in_executor(None, lambda: calendar_control(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "email_control":
                r      = await loop.run_in_executor(None, lambda: email_control(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "news_briefing":
                r      = await loop.run_in_executor(None, lambda: news_briefing(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "music_control":
                r      = await loop.run_in_executor(None, lambda: music_control(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "clipboard_manager":
                r      = await loop.run_in_executor(None, lambda: clipboard_manager(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "call_manager":
                r      = await loop.run_in_executor(None, lambda: call_manager(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "auto_reply":
                r      = await loop.run_in_executor(None, lambda: auto_reply(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "daily_briefing":
                r      = await loop.run_in_executor(None, lambda: daily_briefing(parameters=args, player=self.ui, speak=self.speak))
                result = r or "Done."
            elif name == "ecommerce_dashboard":
                r      = await loop.run_in_executor(None, lambda: ecommerce_dashboard(parameters=args, player=self.ui))
                result = r or "Done."
            elif name == "password_manager":
                r      = await loop.run_in_executor(None, lambda: password_manager(parameters=args, player=self.ui, speak=self.speak))
                result = r or "Done."
            elif name == "web_builder":
                r      = await loop.run_in_executor(None, lambda: web_builder(parameters=args, player=self.ui, speak=self.speak))
                result = r or "Done."
            elif name == "social_media":
                r      = await loop.run_in_executor(None, lambda: social_media_manager(parameters=args, player=self.ui, speak=self.speak))
                result = r or "Done."
            elif name == "document_intelligence":
                r      = await loop.run_in_executor(None, lambda: document_intelligence(parameters=args, player=self.ui, speak=self.speak))
                result = r or "Done."
            elif name == "analytics_reporter":
                r      = await loop.run_in_executor(None, lambda: analytics_reporter(parameters=args, player=self.ui, speak=self.speak))
                result = r or "Done."
            elif name == "goal_planner":
                r      = await loop.run_in_executor(None, lambda: goal_planner(parameters=args, player=self.ui, speak=self.speak))
                result = r or "Done."
            elif name == "proactive_monitor":
                from actions.proactive_monitor import add_reminder
                action  = args.get("action", "status")
                if action == "add_reminder":
                    msg     = args.get("message", "")
                    fire_at = args.get("fire_at", "")
                    repeat  = bool(args.get("repeat", False))
                    if msg and fire_at:
                        result = add_reminder(msg, fire_at, repeat)
                    else:
                        result = "Please provide both a message and a time (HH:MM)."
                elif action == "status":
                    result = (
                        "Proactive monitor is running. Watching: email, social media, "
                        "calendar, Downloads folder, Desktop, and system health."
                    )
                else:
                    result = f"Unknown monitor action: {action}"
            else:
                result = f"Unknown tool: {name}"

        except Exception as e:
            result = f"Tool '{name}' failed: {e}"
            traceback.print_exc()
            self.speak_error(name, e)

        if not self.ui.muted:
            self.ui.set_state("LISTENING")

        print(f"[JARVIS] 📤 {name} → {str(result)[:80]}")

        try:
            action_hint = str(args.get("action", args.get("goal", args.get("query", "")))).strip()[:60]
            log_episode(tool=name, action=action_hint, result=str(result)[:200], details={"args": {k: str(v)[:40] for k, v in args.items()}})
            log_action(tool=name, args=args, result=str(result)[:200])
        except Exception:
            pass

        return types.FunctionResponse(
            id=fc.id, name=name,
            response={"result": result}
        )

    # ── audio loops ────────────────────────────────────────────────────────────

    async def _send_realtime(self):
        """Forward mic audio to Gemini Live as properly typed Blob objects.

        ★ FIX: raw bytes are wrapped in types.Blob(data=..., mime_type='audio/pcm')
          before calling send_realtime_input(audio=...).
          This resolves the pydantic validation error:
          'Input should be a valid dictionary or object to extract fields from'
        """
        print("[JARVIS] 📤 Send started", flush=True)
        _FATAL_CODES = ("1011", "1008", "1006", "1001", "1000",
                        "internal error", "quota", "rate limit",
                        "connection closed", "connection reset")
        consecutive_errors = 0
        try:
            while self._session_alive:
                try:
                    msg = await asyncio.wait_for(self.out_queue.get(), timeout=2.0)
                except asyncio.TimeoutError:
                    continue

                if not self._session_alive:
                    break

                # ── ✅ FIX: wrap raw bytes in a Blob if needed ─────────────────
                if isinstance(msg, (bytes, bytearray)):
                    msg = types.Blob(data=bytes(msg), mime_type="audio/pcm")

                try:
                    await self.session.send_realtime_input(audio=msg)
                    consecutive_errors = 0
                except Exception as e:
                    err = str(e).lower()
                    consecutive_errors += 1
                    is_fatal = any(code in err for code in _FATAL_CODES)
                    if is_fatal or consecutive_errors >= 3:
                        print(f"[JARVIS] 🔴 Send fatal ({consecutive_errors}x): {e}")
                        self._session_alive = False
                        raise
                    else:
                        print(f"[JARVIS] ⚠️ Send transient #{consecutive_errors}: {e}")
                        await asyncio.sleep(0.2)

        except asyncio.CancelledError:
            pass
        except Exception as e:
            self._session_alive = False
            print(f"[JARVIS] ❌ Send loop terminated: {e}")
            raise

    async def _listen_audio(self):
        """Capture mic audio and push Blob objects to out_queue.

        ★ FIX: mic bytes are wrapped in types.Blob before queuing so
          _send_realtime always receives a properly typed object.
        ★ BARGE-IN: mic audio is sent even while Jarvis is speaking so
          Gemini Live's built-in VAD can detect interruptions.
        """
        print("[JARVIS] 🎤 Mic started", flush=True)
        stream = await asyncio.to_thread(
            pya.open,
            format=FORMAT, channels=CHANNELS,
            rate=SEND_SAMPLE_RATE, input=True,
            frames_per_buffer=CHUNK_SIZE,
        )
        try:
            while self._session_alive:
                try:
                    data = await asyncio.to_thread(
                        stream.read, CHUNK_SIZE, exception_on_overflow=False
                    )
                    if not self.ui.muted and self._session_alive:
                        # ── ✅ FIX: wrap bytes in Blob before queuing ──────────
                        blob = types.Blob(data=data, mime_type="audio/pcm")
                        try:
                            self.out_queue.put_nowait(blob)
                        except asyncio.QueueFull:
                            pass  # drop frame to prevent stale backlog
                except asyncio.CancelledError:
                    break
                except Exception as inner_e:
                    print(f"[JARVIS] ⚠️ Mic read error: {inner_e}")
                    await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"[JARVIS] ❌ Mic: {e}")
            raise
        finally:
            try:
                stream.close()
            except Exception:
                pass

    async def _receive_audio(self):
        """Receive server events from Gemini Live.

        ★ BARGE-IN: watches for server_content.interrupted = True.
          When Gemini detects your voice mid-speech:
            1. _interrupted = True  →  _play_audio drops incoming chunks
            2. set_speaking(False)  →  _flush_audio_queue() drains the queue
        """
        print("[JARVIS] 👂 Recv started", flush=True)
        out_buf, in_buf = [], []
        _FATAL_CODES = ("1011", "1008", "1006", "1001", "1000",
                        "internal error", "quota", "rate limit",
                        "connection closed", "connection reset")

        try:
            while self._session_alive:
                try:
                    async for response in self.session.receive():
                        if not self._session_alive:
                            return

                        if response.data:
                            try:
                                self.audio_in_queue.put_nowait(response.data)
                            except Exception as e:
                                print(f"[JARVIS] ⚠️ Audio queue error: {e}")

                        if response.server_content:
                            sc = response.server_content

                            if getattr(sc, "interrupted", False):
                                if self._interrupt_signal_time == 0:
                                    self._interrupt_signal_time = time.time()

                                elapsed_since_signal = (time.time() - self._interrupt_signal_time) * 1000
                                elapsed_speaking     = (time.time() - self._speak_start_time) * 1000 if self._speak_start_time else 0

                                if (elapsed_since_signal >= self._interrupt_debounce_ms and
                                        elapsed_speaking >= self._min_speak_before_interrupt):
                                    self._interrupted = True
                                    self.set_speaking(False)
                                    print("[JARVIS] 🤚 Barge-in — Jarvis silenced")
                            else:
                                if self._interrupt_signal_time > 0:
                                    self._interrupt_signal_time = 0

                            if sc.output_transcription and sc.output_transcription.text:
                                self.set_speaking(True)
                                txt = sc.output_transcription.text.strip()
                                if txt:
                                    out_buf.append(txt)

                            if sc.input_transcription and sc.input_transcription.text:
                                txt = sc.input_transcription.text.strip()
                                if txt:
                                    in_buf.append(txt)

                            if sc.turn_complete:
                                self._awaiting_text_response = False
                                self.set_speaking(False)

                                full_in = " ".join(in_buf).strip()
                                if full_in:
                                    self.ui.write_log(f"You: {full_in}")
                                in_buf = []

                                full_out = " ".join(out_buf).strip()
                                if full_out:
                                    self.ui.write_log(f"Jarvis: {full_out}")
                                out_buf = []

                                if full_in and len(full_in) > 5:
                                    threading.Thread(
                                        target=_update_memory_async,
                                        args=(full_in, full_out),
                                        daemon=True
                                    ).start()

                        if response.tool_call:
                            fn_responses = []
                            for fc in response.tool_call.function_calls:
                                print(f"[JARVIS] 📞 {fc.name}")
                                fr = await self._execute_tool(fc)
                                fn_responses.append(fr)
                            try:
                                await self.session.send_tool_response(
                                    function_responses=fn_responses
                                )
                            except Exception as te:
                                err = str(te).lower()
                                if any(c in err for c in _FATAL_CODES):
                                    print(f"[JARVIS] 🔴 Tool response fatal: {te}")
                                    self._session_alive = False
                                    raise

                except asyncio.CancelledError:
                    return
                except Exception as inner_e:
                    err = str(inner_e).lower()
                    if any(code in err for code in _FATAL_CODES):
                        print(f"[JARVIS] 🔴 Recv fatal: {inner_e}")
                        self._session_alive = False
                        raise
                    print(f"[JARVIS] ⚠️ Recv transient: {inner_e}")
                    await asyncio.sleep(0.5)

        except asyncio.CancelledError:
            pass
        except Exception as e:
            self._session_alive = False
            print(f"[JARVIS] ❌ Recv terminated: {e}")
            traceback.print_exc()
            raise

    async def _play_audio(self):
        """Write PCM to speaker. Drops chunks while _interrupted is True."""
        print("[JARVIS] 🔊 Play started", flush=True)
        stream = await asyncio.to_thread(
            pya.open,
            format=FORMAT, channels=CHANNELS,
            rate=RECEIVE_SAMPLE_RATE, output=True,
        )
        try:
            while self._session_alive:
                try:
                    chunk = await asyncio.wait_for(
                        self.audio_in_queue.get(), timeout=2.0
                    )
                    if self._interrupted:
                        continue
                    await asyncio.to_thread(stream.write, chunk)
                except asyncio.TimeoutError:
                    continue
                except asyncio.CancelledError:
                    break
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"[JARVIS] ❌ Play: {e}")
            raise
        finally:
            self.set_speaking(False)
            try:
                stream.close()
            except Exception:
                pass

    # ── main run loop with smart reconnect ────────────────────────────────────

    async def run(self):
        import random as _random

        print("[JARVIS] 🚀 run() method started!", flush=True)
        print("[JARVIS] 📡 Initializing Gemini client...", flush=True)
        try:
            api_key = _get_gemini_key()
            print(f"[JARVIS] 🔑 API key loaded: {api_key[:10]}...", flush=True)
            client = genai.Client(
                api_key=api_key,
                http_options={"api_version": "v1alpha"}
            )
            print("[JARVIS] ✅ Client initialized", flush=True)
        except Exception as key_err:
            print(f"[JARVIS] ❌ Failed to initialize client: {key_err}", flush=True)
            raise

        reconnect_delay     = 3
        attempt             = 0
        self.audio_in_queue = asyncio.Queue()
        self.out_queue      = asyncio.Queue(maxsize=5)

        while True:
            wait     = reconnect_delay
            attempt += 1
            self._session_alive = False

            try:
                print(f"[JARVIS] 🔌 Connecting... (attempt {attempt})", flush=True)
                self.ui.set_state("THINKING")
                config = self._build_config()
                print("[JARVIS] ✅ Config built, connecting to Gemini Live...", flush=True)

                async with (
                    client.aio.live.connect(model=LIVE_MODEL, config=config) as session,
                    asyncio.TaskGroup() as tg,
                ):
                    self.session        = session
                    self._loop          = asyncio.get_event_loop()
                    self._session_alive = True
                    self._interrupted   = False

                    print("[JARVIS] ✅ Connected.", flush=True)
                    self.ui.set_state("LISTENING")
                    self.ui.write_log("SYS: JARVIS online.")

                    reconnect_delay = 3
                    attempt         = 0

                    print("[JARVIS] 🔧 Creating tasks...", flush=True)
                    tg.create_task(self._send_realtime())
                    print("[JARVIS] ✅ _send_realtime started", flush=True)
                    tg.create_task(self._listen_audio())
                    print("[JARVIS] ✅ _listen_audio started", flush=True)
                    tg.create_task(self._receive_audio())
                    print("[JARVIS] ✅ _receive_audio started", flush=True)
                    tg.create_task(self._play_audio())
                    print("[JARVIS] ✅ _play_audio started", flush=True)

            except Exception as e:
                import builtins
                if isinstance(e, builtins.ExceptionGroup if hasattr(builtins, "ExceptionGroup") else type(None)):
                    causes = [str(ex) for ex in e.exceptions]
                    err    = " ".join(causes).lower()
                    print(f"[JARVIS] ⚠️  TaskGroup error (attempt {attempt}): {causes}")
                else:
                    err = str(e).lower()
                    print(f"[JARVIS] ⚠️  Error (attempt {attempt}): {e}")

                if "1011" in err or "internal error" in err or "inference" in err:
                    wait = min(reconnect_delay * 2, 60) + _random.uniform(1, 5)
                    print(f"[JARVIS] 🔴 1011/inference — waiting {wait:.1f}s")
                    self.ui.write_log(f"SYS: Gemini 1011 — retrying in {wait:.0f}s")
                elif "1008" in err or "429" in err or "quota" in err or "rate limit" in err:
                    wait = 90 + _random.uniform(5, 20)
                    print(f"[JARVIS] 🔴 Rate limited — waiting {wait:.1f}s")
                    self.ui.write_log(f"SYS: Rate limited — retrying in {wait:.0f}s")
                elif "1006" in err or "connect" in err or "timeout" in err or "network" in err:
                    wait = reconnect_delay + _random.uniform(0, 3)
                    print(f"[JARVIS] 🌐 Network issue — retrying in {wait:.1f}s")
                else:
                    wait = reconnect_delay + _random.uniform(0, 2)
                    print(f"[JARVIS] 🔄 Retrying in {wait:.1f}s")

                reconnect_delay = min(reconnect_delay * 2, 60)

            finally:
                self._session_alive = False
                self.set_speaking(False)
                self.ui.set_state("THINKING")
                self.session = None

            print(f"[JARVIS] 🔄 Reconnecting in {wait:.1f}s...")
            await asyncio.sleep(wait)


# ══════════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def runner(ui: JarvisUI) -> None:
    log_file = BASE_DIR / "jarvis_debug.log"
    log_f    = open(log_file, "w", encoding="utf-8", buffering=1)

    def log_msg(msg):
        print(msg, flush=True)
        log_f.write(msg + "\n")
        log_f.flush()

    try:
        log_msg("[RUNNER] 🚀 Runner thread started!")

        import threading as _hb_t, time as _hb_time, json as _hb_j, os as _hb_os
        from pathlib import Path as _hb_P

        def _start_heartbeat():
            _p = _hb_P(__file__).resolve().parent / "config" / "jarvis_heartbeat.json"
            _p.parent.mkdir(parents=True, exist_ok=True)
            while True:
                try:
                    _p.write_text(_hb_j.dumps({
                        "ts":  __import__("datetime").datetime.now().isoformat(),
                        "pid": _hb_os.getpid()
                    }))
                except Exception:
                    pass
                _hb_time.sleep(30)

        _hb_t.Thread(target=_start_heartbeat, daemon=True).start()
        log_msg("[RUNNER] ✅ Heartbeat started")

        log_msg("[RUNNER] ⏳ Waiting for API key...")
        ui.wait_for_api_key()
        log_msg("[RUNNER] ✅ API key set")

        log_msg("[RUNNER] ⏳ Checking password gate...")
        if not run_password_gate():
            log_msg("[RUNNER] ⛔ Password gate failed")
            return
        log_msg("[RUNNER] ✅ Password gate passed")

        def _scheduler_post(params: dict) -> str:
            return social_media_manager(params)

        log_msg("[RUNNER] ⏳ Starting scheduler...")
        start_scheduler(post_fn=_scheduler_post, speak_fn=None)
        log_msg("[RUNNER] ✅ Scheduler started")

        log_msg("[RUNNER] ⏳ Creating JarvisLive instance...")
        jarvis = JarvisLive(ui)
        log_msg("[RUNNER] ✅ JarvisLive instance created")

        from actions.social_scheduler import SocialScheduler
        log_msg("[RUNNER] ⏳ Wiring SocialScheduler...")
        SocialScheduler.get()._speak_fn = jarvis.speak
        log_msg("[RUNNER] ✅ SocialScheduler wired")

        log_msg("[RUNNER] ⏳ Starting proactive monitor...")
        start_monitor(speak_fn=jarvis.speak)
        log_msg("[RUNNER] ✅ Proactive monitor started")

        from actions.goal_planner import generate_weekly_report
        import datetime as _dt

        def _weekly_goal_check():
            while True:
                now = _dt.datetime.now()
                if now.weekday() == 6 and now.hour == 9 and now.minute == 0:
                    report = generate_weekly_report()
                    if report:
                        jarvis.speak(report)
                time.sleep(60)

        log_msg("[RUNNER] ⏳ Starting weekly goal thread...")
        threading.Thread(target=_weekly_goal_check, daemon=True).start()
        log_msg("[RUNNER] ✅ Weekly goal thread started")

        log_msg("[MAIN] 🚀 Starting JARVIS async loop...")
        asyncio.run(jarvis.run())

    except KeyboardInterrupt:
        log_msg("\n🔴 Shutting down...")
    except Exception as e:
        log_msg(f"\n❌ RUNNER ERROR: {e}\nType: {type(e).__name__}\n")
        traceback.print_exc(file=log_f)
        traceback.print_exc()
        try:
            ui.write_log(f"ERROR: {e}")
        except Exception:
            pass
    finally:
        try:
            log_f.close()
        except Exception:
            pass


def show_boot_sequence() -> None:
    import tkinter as tk
    from ui.boot_sequence import BootSequence

    root = tk.Tk()
    root.title("JARVIS — Starting up")
    root.resizable(False, False)

    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    W  = min(sw, 900)
    H  = min(sh, 600)
    root.geometry(f"{W}x{H}+{(sw-W)//2}+{(sh-H)//2}")
    root.configure(bg="#000000")

    boot = BootSequence(root, W, H)
    boot.start(on_complete=root.destroy)
    root.mainloop()


def main() -> None:
    try:
        print("[MAIN] 🚀 Starting JARVIS...", flush=True)
        show_boot_sequence()

        if not run_password_gate():
            print("[MAIN] ⛔ Password gate failed", flush=True)
            return

        print("[MAIN] Creating UI...", flush=True)
        ui = JarvisUI("face.png", boot_sequence=False)

        print("[MAIN] Starting runner thread...", flush=True)
        threading.Thread(target=runner, args=(ui,), daemon=False).start()

        print("[MAIN] Starting Tk mainloop...", flush=True)
        ui.root.mainloop()

    except KeyboardInterrupt:
        print("\n[MAIN] Shutting down...", flush=True)
    except Exception as e:
        print(f"\n[MAIN] FATAL ERROR: {e}", flush=True)
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[ENTRY] Keyboard interrupt", flush=True)
        sys.exit(0)
    except Exception as e:
        print(f"\n[ENTRY] FATAL ERROR: {e}", flush=True)
        traceback.print_exc()
        sys.exit(1)
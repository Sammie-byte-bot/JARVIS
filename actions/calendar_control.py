"""
calendar_control.py  —  JARVIS Calendar Integration  v2
Supports Google Calendar (OAuth) with a local JSON fallback.
Actions: today, list, upcoming, add, delete, find, missed, reschedule, stats

INTELLIGENCE FEATURES:
  - Past events detected → JARVIS proactively reports missed items
  - Smart reschedule: if an event is in the past, JARVIS suggests the next slot
  - Conflict detection when adding/rescheduling events
  - Recurring event support (daily, weekly, monthly, every Monday, etc.)
  - Natural-language time parsing: tomorrow, next Monday, in 2 hours, tonight, etc.
  - Urgency tags: ⚠️ OVERDUE  🔔 IN X MIN  🟡 SOON  🟢 TODAY  📅
  - Missed events log saved to config/missed_events.json for follow-up
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

# ── Constants ──────────────────────────────────────────────────────────────────
BASE_DIR       = Path(__file__).resolve().parent.parent
CREDS_PATH     = BASE_DIR / "config" / "google_creds.json"
TOKEN_PATH     = BASE_DIR / "config" / "google_token.json"
LOCAL_CAL_PATH = BASE_DIR / "config" / "local_calendar.json"
MISSED_LOG     = BASE_DIR / "config" / "missed_events.json"

SOON_THRESHOLD_MINUTES = 30   # minutes before event = "soon"


# ── Google auth ────────────────────────────────────────────────────────────────
def _get_google_service():
    try:
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build

        SCOPES = ["https://www.googleapis.com/auth/calendar"]
        creds  = None

        if TOKEN_PATH.exists():
            creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            elif CREDS_PATH.exists():
                flow  = InstalledAppFlow.from_client_secrets_file(str(CREDS_PATH), SCOPES)
                creds = flow.run_local_server(port=0)
                TOKEN_PATH.write_text(creds.to_json())
            else:
                return None

        return build("calendar", "v3", credentials=creds)
    except Exception as e:
        print(f"[Calendar] Google auth error: {e}")
        return None


# ── Smart datetime parser ──────────────────────────────────────────────────────
def _parse_dt(text: str) -> Optional[datetime]:
    """
    Full natural-language + standard date string parser.
    Handles: 'tomorrow', 'next Monday', 'in 2 hours', 'tonight',
             '3pm', '10:30am', 'today at 5', ISO formats, etc.
    """
    if not text:
        return None

    original = text
    text     = text.strip().lower()
    now      = datetime.now()

    # ── Direct keywords ────────────────────────────────────────────────────────
    shortcuts = {
        "now":           now,
        "today":         now.replace(hour=9,  minute=0, second=0, microsecond=0),
        "tomorrow":      (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0),
        "tonight":       now.replace(hour=20, minute=0, second=0, microsecond=0),
        "this evening":  now.replace(hour=18, minute=0, second=0, microsecond=0),
        "this morning":  now.replace(hour=8,  minute=0, second=0, microsecond=0),
        "this afternoon":now.replace(hour=14, minute=0, second=0, microsecond=0),
        "next week":     (now + timedelta(weeks=1)).replace(hour=9, minute=0, second=0, microsecond=0),
    }
    if text in shortcuts:
        return shortcuts[text]

    # ── "in X minutes/hours/days/weeks" ───────────────────────────────────────
    m = re.match(r"in\s+(\d+)\s+(minute|hour|day|week)s?", text)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        return now + {"minute": timedelta(minutes=n), "hour": timedelta(hours=n),
                      "day":    timedelta(days=n),    "week": timedelta(weeks=n)}[unit]

    # ── "next Monday" / weekday names ─────────────────────────────────────────
    days = ["monday","tuesday","wednesday","thursday","friday","saturday","sunday"]
    for i, day in enumerate(days):
        pattern = f"(?:next\\s+)?{day}"
        if re.match(pattern, text):
            diff = (i - now.weekday() + 7) % 7 or 7
            base = (now + timedelta(days=diff)).replace(hour=9, minute=0, second=0, microsecond=0)
            t_m  = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", text)
            if t_m:
                h = int(t_m.group(1))
                mi = int(t_m.group(2) or 0)
                ap = t_m.group(3)
                if ap == "pm" and h < 12: h += 12
                elif ap == "am" and h == 12: h = 0
                base = base.replace(hour=h, minute=mi, second=0, microsecond=0)
            return base

    # ── "today/tomorrow at HH:MM" or bare time ───────────────────────────────
    day_base = None
    rest     = text
    if text.startswith("tomorrow"):
        day_base = (now + timedelta(days=1)).date()
        rest     = re.sub(r"^tomorrow\s*(at\s*)?", "", text).strip()
    elif text.startswith("today"):
        day_base = now.date()
        rest     = re.sub(r"^today\s*(at\s*)?", "", text).strip()

    t_m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", rest.strip())
    if t_m and day_base is not None:
        h = int(t_m.group(1))
        mi = int(t_m.group(2) or 0)
        ap = t_m.group(3)
        if ap == "pm" and h < 12: h += 12
        elif ap == "am" and h == 12: h = 0
        return datetime(day_base.year, day_base.month, day_base.day, h, mi)

    # ── Standard format list ──────────────────────────────────────────────────
    for fmt in [
        "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d",
        "%d/%m/%Y %H:%M", "%d/%m/%Y", "%d-%m-%Y %H:%M", "%d-%m-%Y",
        "%B %d, %Y %I:%M %p", "%b %d %Y", "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M:%SZ",
    ]:
        try:
            return datetime.strptime(original.strip(), fmt)
        except ValueError:
            continue

    return None


def _fmt_event_time(raw: str) -> str:
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.strftime("%a %b %d, %I:%M %p")
    except Exception:
        return raw


def _now_utc() -> str:
    return datetime.utcnow().isoformat() + "Z"


# ── Intelligence helpers ───────────────────────────────────────────────────────
def _urgency_tag(dt: datetime) -> str:
    now   = datetime.now()
    delta = (dt - now).total_seconds()
    if delta < 0:
        return "⚠️ OVERDUE"
    if delta < SOON_THRESHOLD_MINUTES * 60:
        mins = max(1, int(delta / 60))
        return f"🔔 IN {mins} MIN"
    if delta < 3600:
        return "🟡 SOON"
    if delta < 86400:
        return "🟢 TODAY"
    return "📅"


def _log_missed(title: str, original_start: str):
    MISSED_LOG.parent.mkdir(parents=True, exist_ok=True)
    log = []
    if MISSED_LOG.exists():
        try:
            log = json.loads(MISSED_LOG.read_text())
        except Exception:
            pass
    existing = {e.get("title", "").lower() for e in log if not e.get("resolved")}
    if title.lower() not in existing:
        log.append({
            "title":    title,
            "original": original_start,
            "logged_at": datetime.now().isoformat(),
            "resolved": False,
        })
        MISSED_LOG.write_text(json.dumps(log, indent=2))


def _resolve_missed(title: str):
    if not MISSED_LOG.exists():
        return
    try:
        log = json.loads(MISSED_LOG.read_text())
        for e in log:
            if e.get("title", "").lower() == title.lower():
                e["resolved"] = True
        MISSED_LOG.write_text(json.dumps(log, indent=2))
    except Exception:
        pass


def _suggest_reschedule(title: str, original_start_str: str) -> str:
    original = _parse_dt(original_start_str)
    if not original:
        return f"Couldn't parse original time for '{title}'."

    candidate = original + timedelta(days=1)
    work_kws  = ("meeting","call","standup","review","interview",
                 "sync","session","presentation","demo","check-in","briefing")
    if any(kw in title.lower() for kw in work_kws):
        while candidate.weekday() >= 5:
            candidate += timedelta(days=1)

    return (
        f"'{title}' was missed (was {original.strftime('%a %b %d at %I:%M %p')}). "
        f"Suggested reschedule: {candidate.strftime('%A, %B %d at %I:%M %p')}. "
        f"Say 'reschedule {title}' to confirm."
    )


def _build_rrule(recurrence: str) -> list[str]:
    r = recurrence.lower().strip()
    if "daily"   in r: return ["RRULE:FREQ=DAILY"]
    if "weekly"  in r: return ["RRULE:FREQ=WEEKLY"]
    if "monthly" in r: return ["RRULE:FREQ=MONTHLY"]
    if "weekday" in r or "workday" in r:
        return ["RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"]
    if "weekend" in r:
        return ["RRULE:FREQ=WEEKLY;BYDAY=SA,SU"]
    day_map = {"monday":"MO","tuesday":"TU","wednesday":"WE","thursday":"TH",
               "friday":"FR","saturday":"SA","sunday":"SU"}
    for day, code in day_map.items():
        if day in r:
            return [f"RRULE:FREQ=WEEKLY;BYDAY={code}"]
    return []


def _check_conflicts_google(service, start_dt: datetime, end_dt: datetime, exclude: str = "") -> list[str]:
    try:
        items = service.events().list(
            calendarId="primary",
            timeMin=start_dt.isoformat() + "Z",
            timeMax=end_dt.isoformat()   + "Z",
            singleEvents=True, orderBy="startTime"
        ).execute().get("items", [])
        return [e.get("summary","?") for e in items if e.get("summary","") != exclude]
    except Exception:
        return []


# ── Google Calendar operations ─────────────────────────────────────────────────
def _google_today(service) -> str:
    today = datetime.utcnow().date()
    tmin  = datetime(today.year, today.month, today.day).isoformat() + "Z"
    tmax  = datetime(today.year, today.month, today.day, 23, 59, 59).isoformat() + "Z"
    items = service.events().list(
        calendarId="primary", timeMin=tmin, timeMax=tmax,
        singleEvents=True, orderBy="startTime"
    ).execute().get("items", [])

    local_today = datetime.now().date()
    header      = f"📅 Today's schedule ({local_today.strftime('%A, %B %d')}):"

    if not items:
        return f"{header}\nYour schedule is clear today, sir."

    lines  = [header]
    missed = []
    for e in items:
        raw   = e["start"].get("dateTime", e["start"].get("date", ""))
        dt    = _parse_dt(raw)
        tag   = _urgency_tag(dt) if dt else "📅"
        try:
            t = datetime.fromisoformat(raw.replace("Z", "+00:00")).strftime("%I:%M %p")
        except Exception:
            t = raw
        title = e.get("summary", "No title")
        loc   = f"  📍 {e['location']}" if e.get("location") else ""
        lines.append(f"  {tag} {t} — {title}{loc}")
        if dt and dt < datetime.now():
            missed.append((title, raw))

    if missed:
        lines.append("")
        lines.append("⚠️  Missed events from today:")
        for title, raw in missed:
            _log_missed(title, raw)
            lines.append(f"  • {_suggest_reschedule(title, raw)}")

    return "\n".join(lines)


def _google_list(service, max_results=10, query="") -> str:
    kwargs = dict(calendarId="primary", timeMin=_now_utc(), maxResults=max_results,
                  singleEvents=True, orderBy="startTime")
    if query:
        kwargs["q"] = query
    items = service.events().list(**kwargs).execute().get("items", [])
    if not items:
        return "No upcoming events found."
    lines = ["📅 Upcoming events:"]
    for e in items:
        raw = e["start"].get("dateTime", e["start"].get("date", ""))
        dt  = _parse_dt(raw)
        tag = _urgency_tag(dt) if dt else "📅"
        loc = f"  📍 {e['location']}" if e.get("location") else ""
        lines.append(f"  {tag} {e.get('summary','No title')} — {_fmt_event_time(raw)}{loc}")
    return "\n".join(lines)


def _google_missed(service) -> str:
    past_start = (datetime.utcnow() - timedelta(hours=24)).isoformat() + "Z"
    items      = service.events().list(
        calendarId="primary", timeMin=past_start, timeMax=_now_utc(),
        singleEvents=True, orderBy="startTime", maxResults=20
    ).execute().get("items", [])
    if not items:
        return "No missed events in the past 24 hours, sir."
    lines = ["⚠️ Missed events (past 24 h):"]
    for e in items:
        raw   = e["start"].get("dateTime", e["start"].get("date", ""))
        title = e.get("summary", "No title")
        _log_missed(title, raw)
        lines.append(f"  • {title} — was at {_fmt_event_time(raw)}")
    lines.append("\nSay 'reschedule [event name]' to book a new slot.")
    return "\n".join(lines)


def _google_add(service, title, start, end, description="", location="",
                recurrence=None) -> str:
    start_dt = _parse_dt(start)
    if not start_dt:
        return (f"Could not parse start time: '{start}'. "
                "Try: 'tomorrow at 3pm', 'next Monday 10:00', or '2025-06-15 14:00'.")
    end_dt = _parse_dt(end) if end else start_dt + timedelta(hours=1)

    # Past guard
    if start_dt < datetime.now():
        return (
            f"⚠️ Sir, {start_dt.strftime('%A %b %d at %I:%M %p')} has already passed. "
            f"Did you mean tomorrow? Say 'add {title} tomorrow at {start_dt.strftime('%I:%M %p')}'."
        )

    # Conflict check
    conflicts = _check_conflicts_google(service, start_dt, end_dt)
    if conflicts:
        return (
            f"⚠️ Scheduling conflict: {', '.join(repr(c) for c in conflicts)} already at that slot. "
            f"'{title}' was NOT added. Please choose a different time."
        )

    event = {
        "summary":     title,
        "description": description,
        "location":    location,
        "start":       {"dateTime": start_dt.isoformat(), "timeZone": "UTC"},
        "end":         {"dateTime": end_dt.isoformat(),   "timeZone": "UTC"},
    }
    if recurrence:
        event["recurrence"] = _build_rrule(recurrence)

    service.events().insert(calendarId="primary", body=event).execute()
    rec_note = f" (repeating {recurrence})" if recurrence else ""
    return (
        f"✅ '{title}' added for {start_dt.strftime('%A, %B %d at %I:%M %p')}{rec_note}. "
        f"I'll alert you when it's approaching, sir."
    )


def _google_reschedule(service, title: str, new_start: str, new_end: str = "") -> str:
    past_search = (datetime.utcnow() - timedelta(days=1)).isoformat() + "Z"
    items = service.events().list(
        calendarId="primary", timeMin=past_search, q=title,
        maxResults=10, singleEvents=True
    ).execute().get("items", [])
    if not items:
        return f"No event found matching '{title}'."

    event     = items[0]
    new_dt    = _parse_dt(new_start)
    if not new_dt:
        return f"Could not parse new time: '{new_start}'."
    if new_dt < datetime.now():
        return f"⚠️ New time ({new_start}) has already passed. Please provide a future time."

    # Preserve original duration
    try:
        s = datetime.fromisoformat(event["start"]["dateTime"].replace("Z","+00:00"))
        e = datetime.fromisoformat(event["end"]["dateTime"].replace("Z","+00:00"))
        duration = e - s
    except Exception:
        duration = timedelta(hours=1)

    end_dt    = _parse_dt(new_end) if new_end else new_dt + duration
    conflicts = _check_conflicts_google(service, new_dt, end_dt, exclude=event.get("summary",""))
    if conflicts:
        return (
            f"⚠️ Conflict at new time: {', '.join(repr(c) for c in conflicts)}. "
            f"Please pick a different slot."
        )

    event["start"] = {"dateTime": new_dt.isoformat(), "timeZone": "UTC"}
    event["end"]   = {"dateTime": end_dt.isoformat(), "timeZone": "UTC"}
    service.events().update(calendarId="primary", eventId=event["id"], body=event).execute()
    _resolve_missed(event.get("summary", title))
    return f"✅ '{event.get('summary', title)}' rescheduled to {new_dt.strftime('%A, %B %d at %I:%M %p')}."


def _google_stats(service) -> str:
    now      = datetime.utcnow()
    week_end = now + timedelta(days=7)
    items    = service.events().list(
        calendarId="primary",
        timeMin=now.isoformat() + "Z",
        timeMax=week_end.isoformat() + "Z",
        maxResults=50, singleEvents=True, orderBy="startTime"
    ).execute().get("items", [])
    if not items:
        return "Your calendar is clear for the next 7 days, sir."
    day_counts: dict[str, int] = {}
    soon_events = []
    for e in items:
        raw = e["start"].get("dateTime", e["start"].get("date", ""))
        dt  = _parse_dt(raw)
        if dt:
            d = dt.strftime("%A")
            day_counts[d] = day_counts.get(d, 0) + 1
            secs = (dt - datetime.now()).total_seconds()
            if 0 < secs < SOON_THRESHOLD_MINUTES * 60:
                soon_events.append(e.get("summary","?"))
    busiest = max(day_counts, key=day_counts.get)
    lines   = [
        f"📊 Next 7 days: {len(items)} event(s).",
        f"  Busiest day: {busiest} ({day_counts[busiest]} event(s)).",
    ]
    if soon_events:
        lines.append(f"  🔔 Starting soon: {', '.join(soon_events)}")
    return "\n".join(lines)


def _google_delete(service, title) -> str:
    past = (datetime.utcnow() - timedelta(hours=24)).isoformat() + "Z"
    items = service.events().list(
        calendarId="primary", timeMin=past, q=title,
        maxResults=5, singleEvents=True
    ).execute().get("items", [])
    if not items:
        return f"No event found matching '{title}'."
    event = items[0]
    service.events().delete(calendarId="primary", eventId=event["id"]).execute()
    _resolve_missed(event.get("summary", title))
    return f"✅ Deleted: '{event.get('summary', title)}'."


# ── Local fallback ─────────────────────────────────────────────────────────────
def _load_local() -> list[dict]:
    if LOCAL_CAL_PATH.exists():
        try:
            return json.loads(LOCAL_CAL_PATH.read_text())
        except Exception:
            pass
    return []


def _save_local(events: list[dict]):
    LOCAL_CAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOCAL_CAL_PATH.write_text(json.dumps(events, indent=2))


def _local_today() -> str:
    today  = datetime.now().date()
    events = [e for e in _load_local()
              if _parse_dt(e.get("start","")) and _parse_dt(e["start"]).date() == today]
    header = f"📅 Today's schedule ({today.strftime('%A, %B %d')}):"
    if not events:
        return f"{header}\nYour schedule is clear today, sir."
    lines  = [header]
    missed = []
    for e in sorted(events, key=lambda x: x["start"]):
        dt  = _parse_dt(e["start"])
        tag = _urgency_tag(dt) if dt else "📅"
        lines.append(f"  {tag} {e['start']} — {e['title']}")
        if dt and dt < datetime.now():
            missed.append((e["title"], e["start"]))
    if missed:
        lines.append("")
        lines.append("⚠️ Missed events (local):")
        for title, raw in missed:
            _log_missed(title, raw)
            lines.append(f"  • {_suggest_reschedule(title, raw)}")
    return "\n".join(lines)


def _local_list(query="") -> str:
    now    = datetime.now()
    events = [e for e in _load_local()
              if _parse_dt(e.get("start","")) and _parse_dt(e["start"]) >= now]
    if query:
        events = [e for e in events if query.lower() in e.get("title","").lower()]
    if not events:
        return "No upcoming events in local calendar."
    lines = ["📅 Upcoming events (local):"]
    for e in sorted(events, key=lambda x: x["start"]):
        dt  = _parse_dt(e["start"])
        tag = _urgency_tag(dt) if dt else "📅"
        lines.append(f"  {tag} {e['title']} — {e['start']}")
    return "\n".join(lines)


def _local_missed() -> str:
    now    = datetime.now()
    events = [e for e in _load_local()
              if _parse_dt(e.get("start","")) and _parse_dt(e["start"]) < now]
    if not events:
        return "No missed events in local calendar."
    lines = ["⚠️ Missed events (local):"]
    for e in events:
        _log_missed(e["title"], e["start"])
        lines.append(f"  • {_suggest_reschedule(e['title'], e['start'])}")
    lines.append("\nSay 'reschedule [name]' to book a new slot.")
    return "\n".join(lines)


def _local_add(title, start, end, description="", recurrence=None) -> str:
    start_dt = _parse_dt(start)
    if not start_dt:
        return f"Could not parse start time: '{start}'."
    if start_dt < datetime.now():
        return (
            f"⚠️ {start_dt.strftime('%A %b %d at %I:%M %p')} has already passed. "
            f"Did you mean tomorrow at the same time?"
        )
    end_dt = _parse_dt(end) if end else start_dt + timedelta(hours=1)
    events = _load_local()
    for ev in events:
        ev_s = _parse_dt(ev.get("start",""))
        ev_e = _parse_dt(ev.get("end","")) or (ev_s + timedelta(hours=1) if ev_s else None)
        if ev_s and ev_e and not (end_dt <= ev_s or start_dt >= ev_e):
            return (f"⚠️ Conflict with '{ev['title']}'. "
                    f"'{title}' was NOT added. Please choose a different time.")
    events.append({
        "title": title, "start": start_dt.isoformat(),
        "end":   end_dt.isoformat(), "description": description,
        "recurrence": recurrence or "",
    })
    _save_local(events)
    return f"✅ '{title}' saved locally at {start_dt.strftime('%A, %B %d at %I:%M %p')}."


def _local_delete(title) -> str:
    events  = _load_local()
    before  = len(events)
    events  = [e for e in events if title.lower() not in e.get("title","").lower()]
    _save_local(events)
    removed = before - len(events)
    if removed:
        _resolve_missed(title)
        return f"✅ Removed {removed} event(s) matching '{title}'."
    return f"No event found matching '{title}'."


def _local_reschedule(title: str, new_start: str, new_end: str = "") -> str:
    new_dt = _parse_dt(new_start)
    if not new_dt:
        return f"Could not parse new time: '{new_start}'."
    if new_dt < datetime.now():
        return "⚠️ That time has already passed. Please pick a future time."
    events  = _load_local()
    matched = False
    for e in events:
        if title.lower() in e.get("title","").lower():
            s = _parse_dt(e.get("start",""))
            d = _parse_dt(e.get("end",""))
            dur = (d - s) if (s and d) else timedelta(hours=1)
            e["start"] = new_dt.isoformat()
            e["end"]   = (_parse_dt(new_end) or new_dt + dur).isoformat()
            matched    = True
    if not matched:
        return f"No event found matching '{title}'."
    _save_local(events)
    _resolve_missed(title)
    return f"✅ '{title}' rescheduled to {new_dt.strftime('%A, %B %d at %I:%M %p')}."


# ── Entry point ────────────────────────────────────────────────────────────────
def calendar_control(parameters: dict, player=None) -> str:
    action      = parameters.get("action", "list").lower()
    title       = parameters.get("title", "")
    start       = parameters.get("start", "")
    end         = parameters.get("end", "")
    description = parameters.get("description", "")
    location    = parameters.get("location", "")
    query       = parameters.get("query", "")
    max_results = int(parameters.get("max_results", 10))
    recurrence  = parameters.get("recurrence", "")   # "daily", "weekly", "every Monday"
    new_start   = parameters.get("new_start", start) # for reschedule

    svc = _get_google_service()

    try:
        if action == "today":
            return _google_today(svc) if svc else _local_today()

        elif action in ("list", "upcoming"):
            return _google_list(svc, max_results, query) if svc else _local_list(query)

        elif action == "find":
            return _google_list(svc, max_results, query or title) if svc else _local_list(query or title)

        elif action == "missed":
            return _google_missed(svc) if svc else _local_missed()

        elif action == "stats":
            return _google_stats(svc) if svc else "Stats only available with Google Calendar connected."

        elif action == "add":
            if not title or not start:
                return "Please provide an event title and start time."
            return (_google_add(svc, title, start, end, description, location, recurrence or None)
                    if svc else _local_add(title, start, end, description, recurrence or None))

        elif action == "reschedule":
            if not title or not new_start:
                return "Please provide the event name and the new time."
            return (_google_reschedule(svc, title, new_start, end)
                    if svc else _local_reschedule(title, new_start, end))

        elif action == "delete":
            if not title:
                return "Please specify the event name to delete."
            return _google_delete(svc, title) if svc else _local_delete(title)

        else:
            return (
                f"Unknown calendar action: '{action}'. "
                "Available: today, list, upcoming, find, add, delete, reschedule, missed, stats."
            )

    except Exception as e:
        return f"Calendar error: {e}"
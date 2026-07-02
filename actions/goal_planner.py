# actions/goal_planner.py
# JARVIS Goal Planner — "The Strategist"
# ─────────────────────────────────────────────────────────────────────────────
# Turns ambitions into tracked, measurable plans.
# JARVIS breaks goals into weekly milestones, checks progress automatically,
# generates next-action suggestions, and reports weekly.
#
# VOICE COMMANDS:
#   "JARVIS, I want to grow my YouTube to 10,000 subscribers by December"
#   "JARVIS, my goal is to launch my website in 3 weeks"
#   "JARVIS, check my goals"
#   "JARVIS, update my YouTube goal — I'm at 4,500 subscribers now"
#   "JARVIS, what should I do this week for my YouTube goal?"
#   "JARVIS, I completed the website design milestone"
#   "JARVIS, delete my fitness goal"
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import json
import re
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from memory.api_key_manager import get_action_key

# ── paths ─────────────────────────────────────────────────────────────────────
def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR        = _base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"
GOALS_PATH      = BASE_DIR / "config" / "goals.json"
GOALS_PATH.parent.mkdir(parents=True, exist_ok=True)


# ══════════════════════════════════════════════════════════════════════════════
#  AI HELPER
# ══════════════════════════════════════════════════════════════════════════════

def _ai(prompt: str, system: str = "", max_tokens: int = 800) -> str:
    try:
        cfg = json.loads(API_CONFIG_PATH.read_text())
        if cfg.get("groq_api_key"):
            from groq import Groq
            client = Groq(api_key=cfg["groq_api_key"])
            msgs   = []
            if system:
                msgs.append({"role":"system","content":system})
            msgs.append({"role":"user","content":prompt})
            resp = client.chat.completions.create(
                model="llama-3.3-70b-versatile", messages=msgs,
                max_tokens=max_tokens, temperature=0.45,
            )
            return resp.choices[0].message.content.strip()
    except Exception as e:
        print(f"[GoalPlanner] Groq: {e} — trying Gemini")
    try:
        from google import genai as _genai
        # Use Key 3 (actions) for goal planning
        api_key = get_action_key()
        client = _genai.Client(api_key=api_key)
        full   = f"{system}\n\n{prompt}" if system else prompt
        resp   = client.models.generate_content(model="gemini-2.0-flash", contents=full)
        return resp.text.strip()
    except Exception as e:
        return f"AI error: {e}"


def _ai_json(prompt: str, system: str = "") -> dict:
    raw   = _ai(prompt, system, max_tokens=1000)
    clean = re.sub(r"```(?:json)?", "", raw).strip().rstrip("`").strip()
    m     = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", clean)
    if m:
        clean = m.group(1)
    try:
        return json.loads(clean)
    except Exception:
        return {}


# ══════════════════════════════════════════════════════════════════════════════
#  PERSISTENCE
# ══════════════════════════════════════════════════════════════════════════════

def _load_goals() -> list:
    if GOALS_PATH.exists():
        try:
            return json.loads(GOALS_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return []


def _save_goals(goals: list) -> None:
    GOALS_PATH.write_text(json.dumps(goals, indent=2, ensure_ascii=False), encoding="utf-8")


def _find_goal(goals: list, query: str) -> Optional[dict]:
    """Find a goal by ID prefix or title keyword."""
    query = query.lower().strip()
    for g in goals:
        if g["id"].startswith(query):
            return g
        if query in g["title"].lower():
            return g
    return None


# ══════════════════════════════════════════════════════════════════════════════
#  GOAL SCHEMA
# ══════════════════════════════════════════════════════════════════════════════
#
# {
#   "id":           "g_abc123",
#   "title":        "Grow YouTube to 10,000 subscribers",
#   "category":     "social_media | business | health | learning | finance | project | personal",
#   "metric":       "YouTube subscribers",
#   "target":       10000,
#   "current":      4200,
#   "unit":         "subscribers",
#   "deadline":     "2025-12-31",
#   "created":      "2025-04-09",
#   "status":       "active | paused | completed | abandoned",
#   "priority":     "high | medium | low",
#   "milestones": [
#     {"id":"m1","week":1,"title":"Post 2 videos","due":"2025-04-16","done":false,"done_date":""},
#     ...
#   ],
#   "weekly_actions": ["Upload 2 videos","Respond to all comments","Post 3 Shorts"],
#   "notes":         "Any extra context",
#   "last_check":    "2025-04-09",
#   "check_ins": [{"date":"2025-04-09","current":4200,"note":"Just started"}]
# }


# ══════════════════════════════════════════════════════════════════════════════
#  CREATE GOAL — AI generates the full plan
# ══════════════════════════════════════════════════════════════════════════════

def create_goal(description: str, deadline: str = "", priority: str = "medium") -> str:
    """
    Parse a natural language goal, generate a detailed plan with milestones
    and weekly actions using AI.
    """
    now     = datetime.now()
    today   = now.strftime("%Y-%m-%d")

    # Parse deadline
    if not deadline:
        # Try to extract from description
        for pattern, delta in [
            (r"in (\d+) weeks?", "weeks"),
            (r"in (\d+) months?", "months"),
            (r"by (january|february|march|april|may|june|july|august|september|october|november|december)", "month"),
            (r"by (\d{4}-\d{2}-\d{2})", "date"),
        ]:
            m = re.search(pattern, description, re.IGNORECASE)
            if m:
                if delta == "weeks":
                    deadline = (now + timedelta(weeks=int(m.group(1)))).strftime("%Y-%m-%d")
                elif delta == "months":
                    months = int(m.group(1))
                    deadline = (now + timedelta(days=months*30)).strftime("%Y-%m-%d")
                elif delta == "month":
                    month_map = {
                        "january":1,"february":2,"march":3,"april":4,"may":5,"june":6,
                        "july":7,"august":8,"september":9,"october":10,"november":11,"december":12
                    }
                    mn    = month_map.get(m.group(1).lower(), now.month)
                    year  = now.year if mn >= now.month else now.year + 1
                    deadline = f"{year}-{mn:02d}-01"
                elif delta == "date":
                    deadline = m.group(1)
                break

    if not deadline:
        # Default: 90 days
        deadline = (now + timedelta(days=90)).strftime("%Y-%m-%d")

    # Calculate weeks available
    try:
        deadline_dt = datetime.strptime(deadline, "%Y-%m-%d")
        weeks_left  = max(1, (deadline_dt - now).days // 7)
    except Exception:
        weeks_left  = 12

    system = (
        "You are a world-class productivity coach and goal strategist. "
        "You create realistic, actionable plans that people actually follow through on."
    )

    plan = _ai_json(
        f"Create a detailed goal plan for:\n\"{description}\"\n\n"
        f"Today: {today}\nDeadline: {deadline}\nWeeks available: {weeks_left}\n\n"
        f"Return ONLY valid JSON:\n"
        f'{{'
        f'"title":"Clear 5-10 word goal statement",'
        f'"category":"social_media|business|health|learning|finance|project|personal",'
        f'"metric":"what exactly is being measured (e.g. YouTube subscribers, kg lost, pages written)",'
        f'"target":1000,'
        f'"current":0,'
        f'"unit":"subscribers|kg|pages|dollars|etc",'
        f'"milestones":['
        f'  {{"week":1,"title":"Specific week 1 milestone","actions":["action1","action2"]}},'
        f'  ...one per week, max 8 milestones...'
        f'],'
        f'"weekly_actions":["3-5 recurring weekly actions that drive progress"],'
        f'"success_signals":["How you will know you are on track week by week"],'
        f'"risks":["2-3 things that could derail this goal"],'
        f'"notes":"Any important context or strategy"'
        f'}}',
        system=system,
    )

    if not plan:
        return "⚠️ Could not generate goal plan. Please try again."

    # Build goal object
    goal_id    = "g_" + str(uuid.uuid4())[:8]
    milestones = []
    for i, ms in enumerate(plan.get("milestones", [])[:8]):
        due_date = (now + timedelta(weeks=ms.get("week", i+1))).strftime("%Y-%m-%d")
        milestones.append({
            "id":       f"m{i+1}",
            "week":     ms.get("week", i+1),
            "title":    ms.get("title", f"Milestone {i+1}"),
            "actions":  ms.get("actions", []),
            "due":      due_date,
            "done":     False,
            "done_date":"",
        })

    goal = {
        "id":             goal_id,
        "title":          plan.get("title", description[:80]),
        "category":       plan.get("category", "personal"),
        "metric":         plan.get("metric", "progress"),
        "target":         plan.get("target", 100),
        "current":        plan.get("current", 0),
        "unit":           plan.get("unit", ""),
        "deadline":       deadline,
        "created":        today,
        "status":         "active",
        "priority":       priority,
        "milestones":     milestones,
        "weekly_actions": plan.get("weekly_actions", []),
        "success_signals":plan.get("success_signals", []),
        "risks":          plan.get("risks", []),
        "notes":          plan.get("notes", ""),
        "last_check":     today,
        "check_ins":      [{"date":today,"current":plan.get("current",0),"note":"Goal created"}],
    }

    goals = _load_goals()
    goals.append(goal)
    _save_goals(goals)

    # Format response
    pct     = 0
    target  = goal["target"]
    current = goal["current"]
    if target > 0:
        pct = int((current / target) * 100)

    ms_preview = "\n".join(
        f"  Week {ms['week']}: {ms['title']} (due {ms['due']})"
        for ms in milestones[:4]
    )
    if len(milestones) > 4:
        ms_preview += f"\n  ... and {len(milestones)-4} more milestones"

    return (
        f"✅ Goal created — ID: {goal_id}\n\n"
        f"🎯 {goal['title']}\n"
        f"  Category: {goal['category'].title()}\n"
        f"  Target:   {target:,} {goal['unit']}\n"
        f"  Current:  {current:,} ({pct}% complete)\n"
        f"  Deadline: {deadline} ({weeks_left} weeks)\n"
        f"  Priority: {priority}\n\n"
        f"📅 Milestones:\n{ms_preview}\n\n"
        f"📋 Weekly actions: {', '.join(goal['weekly_actions'][:3])}\n\n"
        f"Say 'check my goals' anytime to see progress, or "
        f"'update my {plan['category']} goal' when you have new numbers."
    )


# ══════════════════════════════════════════════════════════════════════════════
#  LIST & STATUS
# ══════════════════════════════════════════════════════════════════════════════

def list_goals(filter_status: str = "active") -> str:
    goals = _load_goals()
    if not goals:
        return (
            "No goals set yet, sir. Tell me what you want to achieve — "
            "for example: 'I want to grow my YouTube to 10,000 subscribers by December' "
            "and I'll build a complete plan for you."
        )

    if filter_status != "all":
        filtered = [g for g in goals if g.get("status","active") == filter_status]
    else:
        filtered = goals

    if not filtered:
        return f"No {filter_status} goals. Say 'show all goals' to see completed ones too."

    lines = [f"🎯 Your {filter_status.title()} Goals ({len(filtered)} total):\n"]
    for g in sorted(filtered, key=lambda x: x.get("priority","medium") == "high", reverse=True):
        target   = g.get("target", 100)
        current  = g.get("current", 0)
        pct      = int((current / max(target, 1)) * 100)
        deadline = g.get("deadline","")
        try:
            days_left = (datetime.strptime(deadline, "%Y-%m-%d") - datetime.now()).days
            time_str  = f"{days_left} days left" if days_left > 0 else "⚠️ OVERDUE"
        except Exception:
            time_str  = deadline

        # Progress bar
        bar_filled = min(20, int(pct / 5))
        bar        = "█" * bar_filled + "░" * (20 - bar_filled)

        # Upcoming milestone
        next_ms = next(
            (ms for ms in g.get("milestones",[]) if not ms.get("done")),
            None
        )
        ms_str = f"\n  Next: {next_ms['title']} (due {next_ms['due']})" if next_ms else ""

        priority_icon = {"high":"🔴","medium":"🟡","low":"🟢"}.get(g.get("priority","medium"),"🟡")

        lines.append(
            f"{priority_icon} [{g['id']}] {g['title']}\n"
            f"  Progress: {bar} {pct}% ({current:,}/{target:,} {g.get('unit','')})\n"
            f"  Deadline: {deadline} · {time_str}"
            f"{ms_str}\n"
        )

    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
#  UPDATE PROGRESS
# ══════════════════════════════════════════════════════════════════════════════

def update_goal_progress(query: str, new_current: float, note: str = "") -> str:
    """Update the current value of a goal metric."""
    goals = _load_goals()
    goal  = _find_goal(goals, query)
    if not goal:
        return f"⚠️ No goal found matching '{query}'. Say 'check my goals' to see all goal IDs."

    old_current = goal.get("current", 0)
    target      = goal.get("target", 100)
    goal["current"]    = new_current
    goal["last_check"] = datetime.now().strftime("%Y-%m-%d")
    goal["check_ins"].append({
        "date":    datetime.now().strftime("%Y-%m-%d"),
        "current": new_current,
        "note":    note or f"Updated from {old_current} to {new_current}",
    })

    # Check if goal completed
    if new_current >= target:
        goal["status"] = "completed"
        _save_goals(goals)
        return (
            f"🎉 Congratulations, sir! You've completed your goal: '{goal['title']}'!\n"
            f"You reached {new_current:,} {goal.get('unit','')} — target was {target:,}.\n"
            f"Say 'set a new goal' to keep the momentum going."
        )

    pct      = int((new_current / max(target, 1)) * 100)
    increase = new_current - old_current
    delta    = f"+{increase:,.0f}" if increase >= 0 else f"{increase:,.0f}"

    # Auto-complete passed milestones
    auto_completed = []
    for ms in goal["milestones"]:
        if not ms["done"]:
            try:
                due_dt = datetime.strptime(ms["due"], "%Y-%m-%d")
                if due_dt < datetime.now():
                    ms["done"]      = True
                    ms["done_date"] = datetime.now().strftime("%Y-%m-%d")
                    auto_completed.append(ms["title"])
            except Exception:
                pass

    _save_goals(goals)

    result = (
        f"✅ Goal updated: {goal['title']}\n"
        f"  Progress: {new_current:,}/{target:,} {goal.get('unit','')} "
        f"({pct}%) · {delta} this update\n"
    )
    if auto_completed:
        result += f"  Auto-completed milestones: {', '.join(auto_completed)}\n"

    return result


# ══════════════════════════════════════════════════════════════════════════════
#  COMPLETE MILESTONE
# ══════════════════════════════════════════════════════════════════════════════

def complete_milestone(goal_query: str, milestone_query: str = "") -> str:
    goals = _load_goals()
    goal  = _find_goal(goals, goal_query)
    if not goal:
        return f"⚠️ Goal not found: '{goal_query}'"

    # Find the milestone
    ms_to_complete = None
    if milestone_query:
        for ms in goal["milestones"]:
            if milestone_query.lower() in ms["title"].lower() or ms["id"] == milestone_query:
                ms_to_complete = ms
                break
    else:
        # Complete the next pending milestone
        ms_to_complete = next(
            (ms for ms in goal["milestones"] if not ms.get("done")), None
        )

    if not ms_to_complete:
        return f"⚠️ No matching milestone found."

    ms_to_complete["done"]      = True
    ms_to_complete["done_date"] = datetime.now().strftime("%Y-%m-%d")
    _save_goals(goals)

    # Check if all milestones done
    all_done = all(ms.get("done") for ms in goal["milestones"])
    next_ms  = next((ms for ms in goal["milestones"] if not ms.get("done")), None)

    result = f"✅ Milestone completed: '{ms_to_complete['title']}'\n"
    if all_done:
        result += "🎉 All milestones complete! You're crushing it, sir."
    elif next_ms:
        result += f"  Next milestone: {next_ms['title']} (due {next_ms['due']})"

    return result


# ══════════════════════════════════════════════════════════════════════════════
#  WEEKLY ACTION PLAN
# ══════════════════════════════════════════════════════════════════════════════

def get_weekly_plan(goal_query: str = "all") -> str:
    """Generate a concrete action plan for this week across goals."""
    goals = [g for g in _load_goals() if g.get("status") == "active"]
    if not goals:
        return "No active goals. Set a goal first — tell me what you want to achieve."

    if goal_query != "all":
        goals = [g for g in goals if goal_query.lower() in g["title"].lower() or g["id"].startswith(goal_query)]
        if not goals:
            return f"No active goal matching '{goal_query}'."

    lines = [f"📅 Your Weekly Action Plan — Week of {datetime.now().strftime('%B %d, %Y')}:\n"]

    for goal in goals:
        target  = goal.get("target", 1)
        current = goal.get("current", 0)
        pct     = int((current / max(target,1)) * 100)

        # Find this week's milestone
        now      = datetime.now()
        this_ms  = None
        for ms in goal.get("milestones",[]):
            if ms.get("done"):
                continue
            try:
                due = datetime.strptime(ms["due"], "%Y-%m-%d")
                if due <= now + timedelta(days=7):
                    this_ms = ms
                    break
            except Exception:
                pass

        lines.append(f"🎯 {goal['title']} ({pct}% done)")

        if this_ms:
            lines.append(f"  This week's milestone: {this_ms['title']}")
            for action in this_ms.get("actions", [])[:3]:
                lines.append(f"    ✓ {action}")

        lines.append("  Recurring weekly actions:")
        for action in goal.get("weekly_actions", [])[:3]:
            lines.append(f"    • {action}")

        # Days until deadline
        try:
            days_left = (datetime.strptime(goal["deadline"],"%Y-%m-%d") - now).days
            if days_left <= 7:
                lines.append(f"  ⚠️ DEADLINE IN {days_left} DAYS — push hard this week!")
            elif days_left <= 21:
                lines.append(f"  ⏰ {days_left} days until deadline — stay consistent.")
        except Exception:
            pass
        lines.append("")

    # AI-generated focus advice
    try:
        goals_summary = "\n".join(
            f"- {g['title']}: {g['current']}/{g['target']} {g.get('unit','')} ({int((g['current']/max(g['target'],1))*100)}%)"
            for g in goals
        )
        advice = _ai(
            f"Give 2 sentences of motivational, specific, actionable advice for this week "
            f"based on these goals:\n{goals_summary}\n\n"
            f"Be like Tony Stark's AI — direct, smart, and brief.",
            max_tokens=120,
        )
        if advice and not advice.startswith("AI error"):
            lines.append(f"💡 JARVIS says: {advice}")
    except Exception:
        pass

    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
#  WEEKLY PROGRESS REPORT (for proactive monitor)
# ══════════════════════════════════════════════════════════════════════════════

def generate_weekly_report() -> str:
    """
    Called by proactive monitor every Sunday/Monday morning.
    Returns a spoken summary of the week's goal progress.
    """
    goals = [g for g in _load_goals() if g.get("status") == "active"]
    if not goals:
        return ""

    lines = [f"Sir, here's your weekly goals report for {datetime.now().strftime('%B %d')}:"]

    for g in goals:
        target   = g.get("target",1)
        current  = g.get("current",0)
        pct      = int((current/max(target,1))*100)
        deadline = g.get("deadline","")
        try:
            days_left = (datetime.strptime(deadline,"%Y-%m-%d") - datetime.now()).days
            time_str  = f"{days_left} days remaining"
        except Exception:
            time_str  = ""

        # Check recent check-ins for trajectory
        check_ins = g.get("check_ins",[])
        if len(check_ins) >= 2:
            delta = check_ins[-1]["current"] - check_ins[-2]["current"]
            trend = f"up {delta:,.0f}" if delta > 0 else (f"down {abs(delta):,.0f}" if delta < 0 else "no change")
        else:
            trend = "first check-in"

        completed_ms = sum(1 for ms in g.get("milestones",[]) if ms.get("done"))
        total_ms     = len(g.get("milestones",[]))

        lines.append(
            f"• {g['title']}: {pct}% complete "
            f"({current:,}/{target:,} {g.get('unit','')}) · {trend} this week"
        )
        if completed_ms:
            lines.append(f"  {completed_ms}/{total_ms} milestones done · {time_str}")

    return " ".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
#  MANAGE GOALS
# ══════════════════════════════════════════════════════════════════════════════

def pause_goal(query: str) -> str:
    goals = _load_goals()
    goal  = _find_goal(goals, query)
    if not goal:
        return f"Goal not found: '{query}'"
    goal["status"] = "paused"
    _save_goals(goals)
    return f"⏸️ Goal paused: {goal['title']}"

def resume_goal(query: str) -> str:
    goals = _load_goals()
    goal  = _find_goal(goals, query)
    if not goal:
        return f"Goal not found: '{query}'"
    goal["status"] = "active"
    _save_goals(goals)
    return f"▶️ Goal resumed: {goal['title']}"

def delete_goal(query: str) -> str:
    goals = _load_goals()
    goal  = _find_goal(goals, query)
    if not goal:
        return f"Goal not found: '{query}'"
    goals = [g for g in goals if g["id"] != goal["id"]]
    _save_goals(goals)
    return f"🗑️ Goal deleted: {goal['title']}"


# ══════════════════════════════════════════════════════════════════════════════
#  JARVIS ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def goal_planner(parameters: dict, player=None, speak=None) -> str:
    """
    Main entry point called from main.py _execute_tool.

    parameters:
      action      : create | list | update | complete_milestone |
                    weekly_plan | weekly_report | pause | resume | delete | info
      description : goal description (for create)
      goal_id     : goal ID or title keyword (for update/complete/pause/resume/delete)
      current     : new current value (for update)
      milestone   : milestone title or ID (for complete_milestone)
      deadline    : target date YYYY-MM-DD or natural language
      priority    : high | medium | low
      note        : note for check-in
      filter      : active | completed | all (for list)
    """
    action      = str(parameters.get("action","list")).lower().strip()
    description = str(parameters.get("description","") or "")
    goal_id     = str(parameters.get("goal_id","")     or "")
    current_val = parameters.get("current", None)
    milestone   = str(parameters.get("milestone","")   or "")
    deadline    = str(parameters.get("deadline","")    or "")
    priority    = str(parameters.get("priority","medium") or "medium")
    note        = str(parameters.get("note","")        or "")
    filter_s    = str(parameters.get("filter","active")or "active")

    if player:
        player.write_log(f"[Goals] {action}")

    if action == "create":
        if not description:
            return "Please describe your goal. E.g. 'I want to grow my YouTube to 10,000 subscribers by December'"
        return create_goal(description, deadline, priority)

    elif action == "list":
        return list_goals(filter_s)

    elif action in ("update","progress","check_in"):
        if not goal_id:
            return "Please specify which goal to update — use its ID or title keyword."
        if current_val is None:
            return "Please provide your current progress number."
        return update_goal_progress(goal_id, float(current_val), note)

    elif action == "complete_milestone":
        if not goal_id:
            return "Please specify which goal."
        return complete_milestone(goal_id, milestone)

    elif action in ("weekly_plan","this_week","plan"):
        return get_weekly_plan(goal_id or "all")

    elif action == "weekly_report":
        report = generate_weekly_report()
        return report or "No active goals to report on."

    elif action == "pause":
        if not goal_id:
            return "Please specify which goal to pause."
        return pause_goal(goal_id)

    elif action == "resume":
        if not goal_id:
            return "Please specify which goal to resume."
        return resume_goal(goal_id)

    elif action in ("delete","remove"):
        if not goal_id:
            return "Please specify which goal to delete."
        return delete_goal(goal_id)

    elif action in ("info","detail","show"):
        goals = _load_goals()
        goal  = _find_goal(goals, goal_id) if goal_id else None
        if not goal:
            return list_goals(filter_s)
        ms_lines = "\n".join(
            f"  {'✅' if ms['done'] else '⏳'} Week {ms['week']}: {ms['title']} (due {ms['due']})"
            for ms in goal["milestones"]
        )
        return (
            f"🎯 {goal['title']}\n"
            f"  ID: {goal['id']} | Status: {goal['status']} | Priority: {goal['priority']}\n"
            f"  Progress: {goal['current']:,}/{goal['target']:,} {goal.get('unit','')} "
            f"({int((goal['current']/max(goal['target'],1))*100)}%)\n"
            f"  Deadline: {goal['deadline']}\n"
            f"  Milestones:\n{ms_lines}\n"
            f"  Weekly actions: {', '.join(goal.get('weekly_actions',[]))}\n"
            f"  Notes: {goal.get('notes','')}"
        )

    return (
        f"Unknown action '{action}'. Use: create, list, update, complete_milestone, "
        f"weekly_plan, weekly_report, pause, resume, delete, info"
    )
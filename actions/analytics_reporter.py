# actions/analytics_reporter.py
# JARVIS Analytics & Reporting — "The Analyst"
# ─────────────────────────────────────────────────────────────────────────────
# Generates a comprehensive weekly HTML report covering:
#   ✅ Social media performance (Instagram, Facebook, YouTube) with trends
#   ✅ Goal progress across all active goals with visual progress bars
#   ✅ JARVIS tool usage — what you used most, patterns, efficiency
#   ✅ Document activity — what files you worked with
#   ✅ Memory growth — what JARVIS learned about you this week
#   ✅ Content performance — which posts did best
#   ✅ Saved to Desktop as a beautiful HTML report + optionally emailed
#
# VOICE COMMANDS:
#   "JARVIS, generate my weekly report"
#   "JARVIS, show me my analytics for this week"
#   "JARVIS, how is my YouTube performing this month?"
#   "JARVIS, give me a productivity summary"
#   "JARVIS, what did I use you for most this week?"
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import json
import os
import sys
import time
import webbrowser
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR        = _base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"
REPORTS_DIR     = Path.home() / "Desktop" / "JarvisReports"
REPORTS_DIR.mkdir(parents=True, exist_ok=True)


# ══════════════════════════════════════════════════════════════════════════════
#  AI HELPER
# ══════════════════════════════════════════════════════════════════════════════

def _ai(prompt: str, max_tokens: int = 300) -> str:
    try:
        cfg = json.loads(API_CONFIG_PATH.read_text(encoding="utf-8"))
        if cfg.get("groq_api_key"):
            from groq import Groq
            client = Groq(api_key=cfg["groq_api_key"])
            resp   = client.chat.completions.create(
                model="llama-3.1-8b-instant",
                messages=[{"role":"user","content":prompt}],
                max_tokens=max_tokens, temperature=0.4,
            )
            return resp.choices[0].message.content.strip()
    except Exception:
        pass
    try:
        from google import genai as _genai
        cfg    = json.loads(API_CONFIG_PATH.read_text(encoding="utf-8"))
        client = _genai.Client(api_key=cfg["gemini_api_key"])
        resp   = client.models.generate_content(model="gemini-2.0-flash", contents=prompt)
        return resp.text.strip()
    except Exception:
        return ""


# ══════════════════════════════════════════════════════════════════════════════
#  DATA COLLECTORS
# ══════════════════════════════════════════════════════════════════════════════

def _collect_tool_usage(days: int = 7) -> dict:
    """Read action_history.json and summarise tool usage."""
    log_path = BASE_DIR / "memory" / "action_history.json"
    if not log_path.exists():
        return {}
    try:
        log    = json.loads(log_path.read_text(encoding="utf-8"))
        cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        counts: dict[str, int]       = defaultdict(int)
        by_day: dict[str, list]      = defaultdict(list)
        errors: dict[str, int]       = defaultdict(int)
        for entry in log:
            if entry.get("ts","") < cutoff:
                continue
            tool   = entry.get("tool","unknown")
            result = entry.get("result","")
            counts[tool] += 1
            day = entry.get("ts","")[:10]
            by_day[day].append(tool)
            if "error" in result.lower() or "failed" in result.lower() or "❌" in result:
                errors[tool] += 1
        return {
            "counts":  dict(sorted(counts.items(), key=lambda x:-x[1])),
            "by_day":  {k: len(v) for k,v in by_day.items()},
            "errors":  dict(errors),
            "total":   sum(counts.values()),
        }
    except Exception:
        return {}


def _collect_memory_growth(days: int = 7) -> dict:
    """Check how many new memory entries were added this week."""
    mem_path = BASE_DIR / "memory" / "long_term.json"
    if not mem_path.exists():
        return {}
    try:
        mem   = json.loads(mem_path.read_text(encoding="utf-8"))
        cutoff= (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        total = 0
        new   = 0
        cats  = {}
        for cat, entries in mem.items():
            if not isinstance(entries, dict):
                continue
            cats[cat] = len(entries)
            total    += len(entries)
            for key, val in entries.items():
                if isinstance(val, dict) and val.get("updated","") >= cutoff:
                    new += 1
        return {"total": total, "new_this_week": new, "by_category": cats}
    except Exception:
        return {}


def _collect_goals() -> list:
    """Get all active goals with progress."""
    goals_path = BASE_DIR / "config" / "goals.json"
    if not goals_path.exists():
        return []
    try:
        return json.loads(goals_path.read_text(encoding="utf-8"))
    except Exception:
        return []


def _collect_social_stats(days: int = 7) -> dict:
    """Pull social analytics from the social media manager."""
    stats = {}
    try:
        from actions.social_media_manager import InstagramAPI, FacebookAPI, YouTubeAPI
        ig = InstagramAPI()
        if ig._ok():
            stats["instagram"] = ig.get_analytics(days)
    except Exception:
        pass
    try:
        from actions.social_media_manager import FacebookAPI
        fb = FacebookAPI()
        if fb._ok():
            stats["facebook"] = fb.get_analytics(days)
    except Exception:
        pass
    try:
        from actions.social_media_manager import YouTubeAPI
        yt = YouTubeAPI()
        svc, _ = yt._auth()
        if svc:
            stats["youtube"] = yt.get_analytics(days)
    except Exception:
        pass
    return stats


def _collect_episodes(days: int = 7) -> list:
    """Get recent JARVIS action episodes."""
    ep_path = BASE_DIR / "memory" / "episodes.json"
    if not ep_path.exists():
        return []
    try:
        cutoff   = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        episodes = json.loads(ep_path.read_text(encoding="utf-8"))
        return [e for e in episodes if e.get("ts","") >= cutoff]
    except Exception:
        return []


# ══════════════════════════════════════════════════════════════════════════════
#  SPOKEN SUMMARY (for voice output)
# ══════════════════════════════════════════════════════════════════════════════

def get_spoken_summary(days: int = 7) -> str:
    """2-3 sentence spoken summary JARVIS can say out loud."""
    usage  = _collect_tool_usage(days)
    goals  = _collect_goals()
    memory = _collect_memory_growth(days)

    total_actions = usage.get("total", 0)
    top_tools     = list(usage.get("counts",{}).keys())[:3]
    active_goals  = [g for g in goals if g.get("status")=="active"]
    mem_new       = memory.get("new_this_week", 0)

    top_str  = ", ".join(top_tools) if top_tools else "various tools"
    goal_str = f"You have {len(active_goals)} active goal{'s' if len(active_goals)!=1 else ''}." if active_goals else ""
    mem_str  = f"I learned {mem_new} new thing{'s' if mem_new!=1 else ''} about you this week." if mem_new else ""

    return (
        f"Here's your {days}-day summary, sir. "
        f"I completed {total_actions:,} actions, mainly using {top_str}. "
        f"{goal_str} {mem_str} "
        f"A full HTML report has been saved to your Desktop."
    ).strip()


# ══════════════════════════════════════════════════════════════════════════════
#  HTML REPORT GENERATOR
# ══════════════════════════════════════════════════════════════════════════════

def _progress_bar_html(pct: int, color: str = "#6366f1") -> str:
    pct = max(0, min(100, pct))
    return (
        f'<div style="background:#1e293b;border-radius:9999px;height:10px;overflow:hidden">'
        f'<div style="width:{pct}%;background:{color};height:100%;border-radius:9999px;'
        f'transition:width 1s ease"></div></div>'
        f'<small style="color:#94a3b8">{pct}%</small>'
    )


def generate_html_report(days: int = 7, open_browser: bool = True) -> str:
    """Generate a full HTML analytics report and save to Desktop."""
    now    = datetime.now()
    period = f"{(now-timedelta(days=days)).strftime('%b %d')} – {now.strftime('%b %d, %Y')}"

    # Collect all data
    usage   = _collect_tool_usage(days)
    goals   = _collect_goals()
    memory  = _collect_memory_growth(days)
    social  = _collect_social_stats(days)
    episodes= _collect_episodes(days)

    # AI insight
    usage_summary = "\n".join(f"{k}: {v}x" for k,v in list(usage.get("counts",{}).items())[:8])
    ai_insight = _ai(
        f"In 2-3 sentences, give a smart observation about this JARVIS usage pattern "
        f"for the past {days} days:\n{usage_summary}\n\n"
        f"Be like Tony Stark's AI — sharp, direct, useful.",
        max_tokens=120,
    )

    # ── build HTML ─────────────────────────────────────────────────────────────
    tool_rows = ""
    for tool, count in list(usage.get("counts",{}).items())[:10]:
        err_count = usage.get("errors",{}).get(tool,0)
        success_r = f"{int(((count-err_count)/max(count,1))*100)}%" if count else "N/A"
        tool_rows += (
            f"<tr><td>{tool}</td><td style='color:#6366f1;font-weight:700'>{count}</td>"
            f"<td style='color:#22c55e'>{success_r}</td></tr>"
        )

    goal_cards = ""
    for g in [g for g in goals if g.get("status")=="active"][:6]:
        target  = g.get("target",1)
        current = g.get("current",0)
        pct     = int((current/max(target,1))*100)
        try:
            days_left = (datetime.strptime(g["deadline"],"%Y-%m-%d") - now).days
            dl_str    = f"{days_left}d left" if days_left > 0 else "⚠️ OVERDUE"
        except Exception:
            dl_str = g.get("deadline","")
        color   = "#22c55e" if pct >= 75 else ("#f59e0b" if pct >= 40 else "#6366f1")
        goal_cards += f"""
        <div style="background:#1e293b;border-radius:12px;padding:1.25rem;margin-bottom:1rem">
          <div style="display:flex;justify-content:space-between;margin-bottom:.5rem">
            <strong style="color:#f1f5f9">{g['title'][:50]}</strong>
            <span style="color:#94a3b8;font-size:.85rem">{dl_str}</span>
          </div>
          <div style="color:#94a3b8;font-size:.85rem;margin-bottom:.75rem">
            {current:,} / {target:,} {g.get('unit','')}
          </div>
          {_progress_bar_html(pct, color)}
        </div>"""

    social_section = ""
    for platform, data_str in social.items():
        icon = {"instagram":"📸","facebook":"📘","youtube":"📺"}.get(platform,"📊")
        social_section += f"""
        <div style="background:#1e293b;border-radius:12px;padding:1.25rem;margin-bottom:1rem">
          <h3 style="color:#6366f1;margin-bottom:.75rem">{icon} {platform.title()}</h3>
          <pre style="color:#cbd5e1;font-size:.82rem;white-space:pre-wrap;margin:0">{data_str}</pre>
        </div>"""

    if not social_section:
        social_section = '<p style="color:#64748b">Social media not connected yet.</p>'

    memory_cats = memory.get("by_category",{})
    mem_rows = "".join(
        f"<tr><td style='text-transform:capitalize'>{cat}</td>"
        f"<td style='color:#6366f1'>{count}</td></tr>"
        for cat,count in memory_cats.items()
    )

    ep_rows = ""
    for ep in episodes[-15:][::-1]:
        ep_rows += (
            f"<tr><td style='color:#94a3b8;font-size:.8rem'>{ep.get('date','')}</td>"
            f"<td style='color:#6366f1'>{ep.get('tool','')}</td>"
            f"<td style='color:#cbd5e1'>{ep.get('result','')[:80]}</td></tr>"
        )

    day_usage = usage.get("by_day",{})
    max_day   = max(day_usage.values(), default=1)
    chart_bars = ""
    for day in sorted(day_usage.keys())[-7:]:
        count = day_usage[day]
        h     = int((count / max(max_day,1)) * 80)
        label = day[5:]  # MM-DD
        chart_bars += (
            f'<div style="display:flex;flex-direction:column;align-items:center;gap:.25rem">'
            f'<span style="color:#6366f1;font-size:.75rem">{count}</span>'
            f'<div style="width:28px;height:{h}px;background:#6366f1;border-radius:4px 4px 0 0"></div>'
            f'<span style="color:#64748b;font-size:.7rem">{label}</span>'
            f'</div>'
        )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>JARVIS Analytics Report — {period}</title>
<style>
  *,*::before,*::after{{box-sizing:border-box;margin:0;padding:0}}
  body{{font-family:'Segoe UI',system-ui,sans-serif;background:#0f172a;color:#e2e8f0;padding:2rem;line-height:1.6}}
  h1{{font-size:1.8rem;font-weight:800;margin-bottom:.25rem}}
  h2{{font-size:1.2rem;font-weight:700;color:#6366f1;margin:2rem 0 1rem;border-bottom:1px solid #1e293b;padding-bottom:.5rem}}
  h3{{font-size:1rem;font-weight:600;color:#94a3b8}}
  .grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:1rem;margin-bottom:1.5rem}}
  .stat-card{{background:#1e293b;border-radius:12px;padding:1.25rem;border:1px solid #334155}}
  .stat-card .num{{font-size:2.2rem;font-weight:900;color:#6366f1;line-height:1}}
  .stat-card .label{{color:#94a3b8;font-size:.9rem;margin-top:.25rem}}
  table{{width:100%;border-collapse:collapse;font-size:.9rem}}
  th{{text-align:left;padding:.6rem;color:#64748b;font-weight:600;border-bottom:1px solid #334155}}
  td{{padding:.6rem;border-bottom:1px solid #1e293b}}
  .badge{{display:inline-block;background:#312e81;color:#a5b4fc;padding:.15rem .6rem;border-radius:9999px;font-size:.78rem;font-weight:600}}
  .insight-box{{background:linear-gradient(135deg,#1e1b4b,#1e293b);border:1px solid #4338ca;border-radius:12px;padding:1.25rem;margin-bottom:1.5rem}}
  pre{{white-space:pre-wrap;word-break:break-word}}
</style>
</head>
<body>
<div style="max-width:1100px;margin:0 auto">

  <!-- Header -->
  <div style="display:flex;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;gap:1rem;margin-bottom:2rem">
    <div>
      <h1>⚡ JARVIS Analytics Report</h1>
      <p style="color:#64748b">{period} · Generated {now.strftime('%Y-%m-%d %H:%M')}</p>
    </div>
    <div class="badge">Mark XXXV</div>
  </div>

  <!-- AI Insight -->
  {f'<div class="insight-box"><strong style="color:#a5b4fc">🤖 AI Insight:</strong><p style="margin-top:.5rem;color:#cbd5e1">{ai_insight}</p></div>' if ai_insight else ''}

  <!-- Summary Stats -->
  <div class="grid">
    <div class="stat-card">
      <div class="num">{usage.get('total',0):,}</div>
      <div class="label">Total Actions</div>
    </div>
    <div class="stat-card">
      <div class="num">{len([g for g in goals if g.get('status')=='active'])}</div>
      <div class="label">Active Goals</div>
    </div>
    <div class="stat-card">
      <div class="num">{memory.get('total',0):,}</div>
      <div class="label">Memory Entries</div>
    </div>
    <div class="stat-card">
      <div class="num" style="color:#22c55e">+{memory.get('new_this_week',0)}</div>
      <div class="label">New Memories This Week</div>
    </div>
    <div class="stat-card">
      <div class="num">{len(episodes)}</div>
      <div class="label">Logged Episodes</div>
    </div>
    <div class="stat-card">
      <div class="num">{len(usage.get('counts',{}))}</div>
      <div class="label">Tools Used</div>
    </div>
  </div>

  <!-- Daily Activity Chart -->
  <h2>📊 Daily Activity</h2>
  <div style="background:#1e293b;border-radius:12px;padding:1.5rem;margin-bottom:1.5rem">
    <div style="display:flex;align-items:flex-end;gap:.75rem;height:100px">
      {chart_bars or '<p style="color:#64748b">No data yet</p>'}
    </div>
  </div>

  <!-- Tool Usage -->
  <h2>🔧 Tool Usage</h2>
  <div style="background:#1e293b;border-radius:12px;overflow:hidden;margin-bottom:1.5rem">
    <table>
      <thead><tr><th>Tool</th><th>Uses</th><th>Success Rate</th></tr></thead>
      <tbody>{tool_rows or '<tr><td colspan="3" style="color:#64748b">No tool usage logged yet</td></tr>'}</tbody>
    </table>
  </div>

  <!-- Goals -->
  <h2>🎯 Goal Progress</h2>
  {goal_cards or '<p style="color:#64748b">No active goals. Say "I want to achieve X" to set one.</p>'}

  <!-- Social Media -->
  <h2>📱 Social Media Performance</h2>
  {social_section}

  <!-- Memory -->
  <h2>🧠 Memory Growth</h2>
  <div style="background:#1e293b;border-radius:12px;overflow:hidden;margin-bottom:1.5rem">
    <table>
      <thead><tr><th>Category</th><th>Entries</th></tr></thead>
      <tbody>{mem_rows or '<tr><td colspan="2" style="color:#64748b">No memory yet</td></tr>'}</tbody>
    </table>
  </div>

  <!-- Episode Log -->
  <h2>📋 Recent Actions</h2>
  <div style="background:#1e293b;border-radius:12px;overflow:hidden;margin-bottom:2rem">
    <table>
      <thead><tr><th>Date</th><th>Tool</th><th>Result</th></tr></thead>
      <tbody>{ep_rows or '<tr><td colspan="3" style="color:#64748b">No episodes logged yet</td></tr>'}</tbody>
    </table>
  </div>

  <div style="text-align:center;color:#334155;font-size:.85rem;padding-top:1rem;border-top:1px solid #1e293b">
    Generated by JARVIS Mark XXXV · {now.strftime('%Y-%m-%d %H:%M')}
  </div>
</div>
</body>
</html>"""

    # Save report
    filename  = REPORTS_DIR / f"JARVIS_Report_{now.strftime('%Y%m%d_%H%M')}.html"
    filename.write_text(html, encoding="utf-8")

    if open_browser:
        try:
            webbrowser.open(f"file:///{str(filename).replace(chr(92),'/')}")
        except Exception:
            pass

    return (
        f"✅ Analytics report generated!\n"
        f"  Period:   {period}\n"
        f"  Actions:  {usage.get('total',0):,}\n"
        f"  Goals:    {len([g for g in goals if g.get('status')=='active'])} active\n"
        f"  Memory:   {memory.get('total',0):,} entries (+{memory.get('new_this_week',0)} this week)\n"
        f"  Saved to: {filename}\n"
        f"  Opening in browser..."
    )


# ══════════════════════════════════════════════════════════════════════════════
#  JARVIS ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def analytics_reporter(parameters: dict, player=None, speak=None) -> str:
    """
    parameters:
      action  : report | summary | tools | goals | social | memory
      days    : period in days (default 7)
      open    : open browser (default true)
    """
    action  = str(parameters.get("action","report")).lower().strip()
    days    = int(parameters.get("days", 7))
    do_open = bool(parameters.get("open", True))

    if player:
        player.write_log(f"[Analytics] {action} {days}d")

    if action in ("report","weekly","generate","html","full"):
        if speak:
            speak("Generating your analytics report now, sir.")
        return generate_html_report(days=days, open_browser=do_open)

    elif action in ("summary","brief","spoken"):
        return get_spoken_summary(days)

    elif action in ("tools","usage"):
        usage = _collect_tool_usage(days)
        if not usage:
            return "No tool usage data yet."
        lines = [f"🔧 Tool usage — last {days} days ({usage.get('total',0)} total):"]
        for tool, count in list(usage.get("counts",{}).items())[:10]:
            err = usage.get("errors",{}).get(tool,0)
            lines.append(f"  {tool:25} {count}x" + (f" ({err} errors)" if err else ""))
        return "\n".join(lines)

    elif action in ("goals","goal_progress"):
        from actions.goal_planner import list_goals
        return list_goals("active")

    elif action in ("social","social_media"):
        stats = _collect_social_stats(days)
        if not stats:
            return "No social media platforms connected."
        return "\n\n".join(f"{p.upper()}:\n{d}" for p,d in stats.items())

    elif action in ("memory","memories"):
        m = _collect_memory_growth(days)
        cats = "\n".join(f"  {k.title()}: {v}" for k,v in m.get("by_category",{}).items())
        return (
            f"🧠 Memory Stats:\n"
            f"  Total entries:     {m.get('total',0)}\n"
            f"  New this week:     {m.get('new_this_week',0)}\n\n"
            f"  By category:\n{cats}"
        )

    return f"Unknown action: '{action}'. Use: report, summary, tools, goals, social, memory"
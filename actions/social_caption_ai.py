# actions/social_caption_ai.py
# JARVIS Social Caption AI
# Generates platform-optimised captions in English + Swahili using Groq.
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations
import json
import sys
from pathlib import Path


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR        = _base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"


# ── platform-specific caption rules ──────────────────────────────────────────
_PLATFORM_RULES = {
    "instagram": {
        "max_chars":  2200,
        "hashtags":   30,
        "style":      "Visual, aspirational, story-driven. Use line breaks for readability. Emoji encouraged.",
        "cta":        "Double tap if you agree! 👇 Save this for later.",
    },
    "facebook": {
        "max_chars":  63206,
        "hashtags":   10,
        "style":      "Conversational, warm, community-focused. Longer form is fine. Ask a question to drive comments.",
        "cta":        "Share this with someone who needs to see it!",
    },
    "tiktok": {
        "max_chars":  2200,
        "hashtags":   10,
        "style":      "Short, punchy, trend-aware. Use hooks. Make first line impossible to ignore.",
        "cta":        "Follow for more! 🔥",
    },
    "youtube": {
        "max_chars":  5000,
        "hashtags":   15,
        "style":      "SEO-optimised description. Include keywords naturally. Add timestamps if relevant.",
        "cta":        "Subscribe and hit the bell 🔔 so you never miss a video!",
    },
    "whatsapp": {
        "max_chars":  700,
        "hashtags":   0,
        "style":      "Personal, direct, like texting a friend. No hashtags. Emoji OK.",
        "cta":        "",
    },
}


def _ai_call(prompt: str, system: str = "", max_tokens: int = 1024) -> str:
    cfg      = json.loads(API_CONFIG_PATH.read_text())
    groq_key = cfg.get("groq_api_key", "")

    if groq_key:
        try:
            from groq import Groq
            client = Groq(api_key=groq_key)
            msgs   = []
            if system:
                msgs.append({"role": "system", "content": system})
            msgs.append({"role": "user", "content": prompt})
            resp = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=msgs,
                max_tokens=max_tokens,
                temperature=0.85,
            )
            return resp.choices[0].message.content.strip()
        except Exception as e:
            print(f"[CaptionAI] Groq error: {e} — falling back to Gemini")

    import google.genai as gai
    gai.configure(api_key=cfg["gemini_api_key"])
    full = f"{system}\n\n{prompt}" if system else prompt
    return gai.GenerativeModel("gemini-2.0-flash").generate_content(full).text.strip()


def generate_caption(
    topic:       str,
    platform:    str   = "instagram",
    tone:        str   = "engaging",
    language:    str   = "bilingual",   # "english" | "swahili" | "bilingual"
    include_hashtags: bool = True,
    custom_cta:  str   = "",
    brand_name:  str   = "",
) -> dict:
    """
    Generate a platform-optimised caption.

    Returns:
        {
          "english":   "...",
          "swahili":   "...",
          "combined":  "...",   ← English + Swahili together (for bilingual)
          "hashtags":  ["#tag1", ...],
          "platform":  "instagram",
        }
    """
    platform = platform.lower().strip()
    rules    = _PLATFORM_RULES.get(platform, _PLATFORM_RULES["instagram"])

    system = (
        "You are an expert social media copywriter for East African brands. "
        "You write viral, authentic captions in both English and Swahili. "
        "Your captions feel human, not AI-generated. "
        "You understand Kenyan, Tanzanian, and Ugandan social media culture deeply."
    )

    brand_ctx = f"Brand name: {brand_name}. " if brand_name else ""
    cta       = custom_cta or rules["cta"]
    hashtag_instruction = (
        f"End with {rules['hashtags']} relevant hashtags (mix popular + niche)."
        if include_hashtags and rules["hashtags"] > 0
        else "No hashtags."
    )

    prompt = f"""Write a {tone} social media caption for {platform.upper()} about this topic:

Topic: "{topic}"
{brand_ctx}
Platform rules:
- Style: {rules['style']}
- Max characters: {rules['max_chars']}
- CTA to include: {cta}
- {hashtag_instruction}

Write TWO versions:

[ENGLISH VERSION]
(Write the full caption in English)

[SWAHILI VERSION]
(Write the full caption in Swahili — natural, conversational Kiswahili, not Google Translate)

[HASHTAGS]
(List hashtags separated by spaces, relevant to the topic and platform)

Make both versions feel authentic and culturally resonant. 
The Swahili version should NOT be a literal translation — adapt it naturally."""

    raw = _ai_call(prompt, system=system, max_tokens=1500)

    # Parse the response
    english  = _extract_section(raw, "ENGLISH VERSION")
    swahili  = _extract_section(raw, "SWAHILI VERSION")
    hash_raw = _extract_section(raw, "HASHTAGS")

    hashtags = []
    if hash_raw and include_hashtags:
        hashtags = [
            w if w.startswith("#") else f"#{w}"
            for w in hash_raw.split()
            if w.strip() and len(w) > 1
        ][:rules["hashtags"]]

    hash_str  = " ".join(hashtags)
    combined  = f"{english}\n\n---\n\n{swahili}"
    if hash_str:
        combined += f"\n\n{hash_str}"

    return {
        "english":   english + (f"\n\n{hash_str}" if hash_str else ""),
        "swahili":   swahili + (f"\n\n{hash_str}" if hash_str else ""),
        "combined":  combined,
        "hashtags":  hashtags,
        "platform":  platform,
        "topic":     topic,
    }


def generate_content_ideas(topic: str, platforms: list, days: int = 7) -> list:
    """
    Generate a content calendar — one post idea per day per platform.
    Returns list of {"day": 1, "platform": "instagram", "idea": "...", "caption": "..."}
    """
    system = (
        "You are a social media strategist for East African brands. "
        "Generate diverse, engaging content ideas — no two ideas should be similar."
    )

    platform_str = ", ".join(p.upper() for p in platforms)

    prompt = f"""Create a {days}-day social media content calendar for: "{topic}"
Platforms: {platform_str}

For each day, give ONE idea per platform. Format EXACTLY as JSON array:
[
  {{
    "day": 1,
    "platform": "instagram",
    "format": "carousel | reel | story | post | video",
    "idea": "Brief content idea",
    "angle": "What makes this unique/engaging",
    "best_time": "HH:MM"
  }}
]

Make ideas varied: behind-the-scenes, educational, trending, personal story, product, community.
Return ONLY the JSON array."""

    try:
        raw   = _ai_call(prompt, system=system, max_tokens=2000)
        clean = raw.strip()
        if clean.startswith("```"):
            clean = "\n".join(clean.split("\n")[1:])
        if clean.endswith("```"):
            clean = "\n".join(clean.split("\n")[:-1])
        return json.loads(clean.strip())
    except Exception as e:
        print(f"[CaptionAI] Content ideas error: {e}")
        return []


def _extract_section(text: str, marker: str) -> str:
    """Extract text between [MARKER] blocks."""
    import re
    pattern = rf"\[{re.escape(marker)}\]\s*(.*?)(?=\[|\Z)"
    match   = re.search(pattern, text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    # Fallback — return full text if no markers found
    return text.strip()

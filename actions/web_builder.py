# actions/web_builder.py
# JARVIS Intelligent Web Builder — v5 "DESIGNER BRAIN"
#
# PHILOSOPHY:
#   Every website is unique. No hardcoded templates, no preset palettes, no
#   rigid section order. A pure AI-driven creative pipeline:
#
#   1. ANALYSE    — Deep business intelligence: audience, tone, visual language
#   2. DESIGN DNA — AI generates a fully custom design system (colors, fonts,
#                   spacing, motion, layout personality) from scratch
#   3. STRATEGY   — AI decides which pages, sections, and components fit THIS
#                   specific business — not a generic site map
#   4. GENERATE   — Each page is built with full creative freedom, guided only
#                   by the design DNA and business brief
#   5. CRITIQUE   — A second AI pass reviews quality; rewrites weak sections
#
#   Result: every output is architecturally, visually, and tonally distinct.

import json
import os
import re
import subprocess
import sys
import time
import base64
import io
from pathlib import Path
from memory.api_key_manager import get_realtime_key
from datetime import datetime

BASE_DIR        = Path(__file__).resolve().parent.parent
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"
WEBSITES_DIR    = Path.home() / "Desktop" / "JarvisWebsites"
MIN_HTML_LENGTH = 2000
MAX_FIX_ROUNDS  = 2

# ─────────────────────────────────────────────────────────────────────────────
#  AI HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _cfg():
    return json.loads(API_CONFIG_PATH.read_text())

def _ai_call(prompt, system="", big_model=True, temperature=0.72):
    """Call Groq (fast) → fallback to Gemini."""
    try:
        cfg      = _cfg()
        groq_key = cfg.get("groq_api_key", "")
        if groq_key:
            from groq import Groq
            client = Groq(api_key=groq_key)
            model  = "llama-3.3-70b-versatile" if big_model else "llama-3.1-8b-instant"
            msgs   = []
            if system:
                msgs.append({"role": "system", "content": system})
            msgs.append({"role": "user", "content": prompt})
            resp = client.chat.completions.create(
                model=model, messages=msgs,
                max_tokens=8192, temperature=temperature
            )
            return resp.choices[0].message.content.strip()
    except Exception as e:
        print(f"[WebBuilder] Groq: {e} — falling back to Gemini")

    import google.genai as gai
    # Use Key 4 (realtime) for web building
    gai.configure(api_key=get_realtime_key())
    mdl  = "gemini-2.5-flash" if big_model else "gemini-2.0-flash"
    full = f"{system}\n\n{prompt}" if system else prompt
    return gai.GenerativeModel(mdl).generate_content(full).text.strip()


def _ai_json(prompt, system=""):
    """Call AI, parse JSON, strip fences."""
    raw = _ai_call(prompt, system, temperature=0.4)
    clean = raw.strip()
    # strip code fences
    clean = re.sub(r"^```[a-zA-Z]*\r?\n?", "", clean)
    clean = re.sub(r"\r?\n?```\s*$", "", clean)
    # extract first {...} or [...] block
    m = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", clean)
    if m:
        clean = m.group(1)
    return json.loads(clean.strip())


def _strip_fences(text):
    text = text.strip()
    text = re.sub(r"^```[a-zA-Z]*\r?\n?", "", text)
    text = re.sub(r"\r?\n?```\s*$", "", text)
    return text.strip()


def _log(msg, player=None):
    print(f"[WebBuilder] {msg}")
    if player:
        player.write_log(f"[web] {msg}")


# ─────────────────────────────────────────────────────────────────────────────
#  STEP 1 — DEEP BUSINESS ANALYSIS
# ─────────────────────────────────────────────────────────────────────────────

def _analyse_business(description: str, site_name: str) -> dict:
    """
    Extract deep business intelligence. Returns a rich brief the designer uses.
    This is the single most important step — garbage in, garbage out.
    """
    prompt = f"""You are a senior brand strategist and UX director. 
Analyse this business deeply and return a JSON creative brief.

Business: "{description}"
Site name: "{site_name}"

Return ONLY valid JSON with this exact structure:
{{
  "site_name": "kebab-case-name",
  "title": "Brand Name",
  "tagline": "5-8 word memorable tagline",
  "description": "one clear sentence what this business does",
  "industry": "specific industry (e.g. 'artisan coffee roasting', not just 'food')",
  "site_type": "one of: landing|portfolio|ecommerce|saas|restaurant|agency|blog|startup|legal|health|education|real-estate|fashion|fitness|nonprofit|event|directory",
  "target_audience": "who visits this site and what do they want",
  "emotional_goal": "what emotion should the visitor feel (e.g. 'trust and sophistication', 'excitement and urgency', 'warmth and belonging')",
  "visual_personality": "2-3 adjectives that describe the visual language (e.g. 'bold, editorial, high-contrast')",
  "differentiator": "what makes this business different from competitors",
  "pages": [
    {{
      "name": "index",
      "filename": "index.html", 
      "title": "Home",
      "purpose": "what this page must achieve",
      "key_sections": ["hero", "...tailored to this business type..."],
      "is_home": true
    }}
  ],
  "has_auth": false,
  "has_ecommerce": false,
  "has_booking": false,
  "contact_email": "hello@brand.com",
  "contact_phone": "+1 (555) 000-0000",
  "contact_address": "City, Country",
  "social_platforms": ["instagram", "twitter", "linkedin"],
  "image_themes": {{
    "hero": "very specific visual description for hero (e.g. 'steaming espresso shot close-up dramatic lighting')",
    "about": "specific about section image",
    "feature_1": "specific image for first feature",
    "feature_2": "specific image for second feature", 
    "feature_3": "specific image for third feature",
    "gallery_1": "specific gallery image",
    "gallery_2": "specific gallery image",
    "gallery_3": "specific gallery image",
    "blog_1": "specific blog image",
    "blog_2": "specific blog image",
    "cta_bg": "dramatic background for call-to-action",
    "auth_bg": "image for auth pages"
  }}
}}

CRITICAL:
- image_themes must be HYPER-SPECIFIC to this exact business — 'artisan bread closeup steam rustic wood' not 'food'
- pages must be EXACTLY right for this type of business (3-6 pages)
- key_sections must be tailored — a restaurant gets 'menu', 'reservation', not 'pricing'
- has_auth/has_ecommerce/has_booking based on whether this type of business actually needs them"""

    try:
        result = _ai_json(prompt)
        # ensure site_name is kebab
        sn = result.get("site_name", site_name)
        result["site_name"] = re.sub(r"[^\w\-]", "-", str(sn).lower()).strip("-") or site_name
        return result
    except Exception as e:
        print(f"[WebBuilder] Business analysis failed: {e}")
        return {
            "site_name": site_name, "title": site_name, "tagline": "Welcome",
            "description": description, "industry": "business", "site_type": "landing",
            "target_audience": "general visitors", "emotional_goal": "trust",
            "visual_personality": "clean, modern, professional",
            "differentiator": "quality service",
            "pages": [{"name": "index", "filename": "index.html", "title": "Home",
                       "purpose": "convert visitors", "key_sections": ["hero", "features", "cta"],
                       "is_home": True}],
            "has_auth": False, "has_ecommerce": False, "has_booking": False,
            "contact_email": "hello@example.com", "contact_phone": "", "contact_address": "",
            "social_platforms": ["instagram", "twitter"],
            "image_themes": {"hero": "modern business professional", "about": "team working",
                             "feature_1": "service quality", "feature_2": "customer success",
                             "feature_3": "innovation", "gallery_1": "work showcase",
                             "gallery_2": "portfolio piece", "gallery_3": "project result",
                             "blog_1": "article topic", "blog_2": "insight",
                             "cta_bg": "dramatic background", "auth_bg": "professional scene"}
        }


# ─────────────────────────────────────────────────────────────────────────────
#  STEP 2 — AI-GENERATED DESIGN DNA
# ─────────────────────────────────────────────────────────────────────────────

def _generate_design_dna(brief: dict) -> dict:
    """
    The AI invents a completely unique design system for this specific business.
    No preset palettes. No preset font pairs. Pure creative intelligence.
    """
    prompt = f"""You are a world-class brand designer and creative director.
Create a completely unique, custom design system for this specific business.
Do NOT use generic defaults. Every choice must be intentional and specific.

Business: {brief['title']}
Industry: {brief['industry']}
Emotional Goal: {brief['emotional_goal']}
Visual Personality: {brief['visual_personality']}
Target Audience: {brief['target_audience']}
Site Type: {brief['site_type']}

Design a system that is MEMORABLE and DISTINCTIVE. Think of award-winning sites on Awwwards.

Return ONLY valid JSON:
{{
  "mode": "light OR dark (pick based on industry/emotion — dark for luxury, nightlife, tech; light for health, food, professional)",
  
  "colors": {{
    "primary": "#hex — the dominant brand color (NOT generic blue/green)",
    "secondary": "#hex — complementary, used for accents and CTAs",
    "accent": "#hex — pop color for highlights, badges, hover states",
    "bg": "#hex — page background",
    "surface": "#hex — card/panel background, slightly different from bg",
    "text": "#hex — main text color",
    "text_muted": "#hex — secondary text, captions",
    "border": "#hex — subtle borders",
    "gradient_start": "#hex",
    "gradient_end": "#hex",
    "overlay": "rgba(r,g,b,opacity) — hero image overlay",
    "glow": "rgba(r,g,b,0.3) — box shadow glow color"
  }},
  
  "typography": {{
    "heading_font": "A DISTINCTIVE Google Font — NOT Inter/Roboto/Arial/Open Sans/Lato/Nunito/Poppins. Think: Fraunces, Clash Display, Cabinet Grotesk, Satoshi, Plus Jakarta Sans, Cormorant Garamond, DM Serif Display, Syne, Space Grotesk, Outfit, Archivo, Raleway, Josefin Sans, Bebas Neue, Libre Baskerville, etc.",
    "body_font": "A CLEAN readable Google Font that pairs with heading",
    "heading_weight": "700 or 800 or 900",
    "heading_tracking": "-0.03em or -0.04em or -0.05em (tight for modern, slight for editorial)",
    "body_size": "16px or 17px",
    "line_height": "1.65 or 1.7 or 1.75"
  }},
  
  "layout": {{
    "style": "one of: centered|editorial|magazine|bento|asymmetric|fullbleed|minimal|grid",
    "max_width": "1200px or 1280px or 1440px",
    "section_spacing": "5rem or 6rem or 7rem or 8rem",
    "border_radius": "0px (sharp) or 8px (subtle) or 16px (rounded) or 24px (soft) or 9999px (pill)",
    "card_style": "flat|elevated|bordered|glassmorphism|neumorphic|outline"
  }},
  
  "motion": {{
    "style": "one of: bold-entrance|gentle-fade|parallax-heavy|stagger-grid|reveal-lines|none",
    "duration": "0.6s or 0.8s or 1.0s",
    "easing": "cubic-bezier(0.34,1.56,0.64,1) or cubic-bezier(0.16,1,0.3,1) or ease-out"
  }},
  
  "hero_style": "one of: fullscreen-image|split-screen|video-bg|gradient-mesh|typographic|geometric|minimal-centered|overlapping",
  
  "special_effects": ["list of 2-4 effects to use: noise-texture|mesh-gradient|floating-shapes|grid-pattern|dot-pattern|diagonal-sections|overlapping-cards|custom-cursor|progress-bar|parallax|glassmorphism|neon-glow|grain-overlay|animated-gradient|blob-shapes|marquee-strip"],
  
  "design_rationale": "2 sentences explaining why these choices fit this specific business"
}}

Be BOLD. A tattoo parlor should look nothing like a law firm. A children's education app should look nothing like a fintech startup. Make choices that are UNMISTAKABLY right for this business."""

    try:
        dna = _ai_json(prompt)
        # Validate critical fields
        if "colors" not in dna:
            raise ValueError("Missing colors")
        if "typography" not in dna:
            raise ValueError("Missing typography")
        print(f"[WebBuilder] Design DNA: {dna.get('design_rationale','')}")
        return dna
    except Exception as e:
        print(f"[WebBuilder] Design DNA failed: {e} — using intelligent fallback")
        # Even the fallback tries to be smart based on site_type
        site_type = brief.get("site_type", "landing")
        dark_types = ["saas", "startup", "agency", "fitness", "event"]
        is_dark = site_type in dark_types
        return {
            "mode": "dark" if is_dark else "light",
            "colors": {
                "primary": "#6366F1" if is_dark else "#1a1a2e",
                "secondary": "#8B5CF6" if is_dark else "#e63946",
                "accent": "#F59E0B",
                "bg": "#0F0F1A" if is_dark else "#FAFAF8",
                "surface": "#1A1A2E" if is_dark else "#F0EFE9",
                "text": "#F8FAFC" if is_dark else "#1A1A2E",
                "text_muted": "#94A3B8" if is_dark else "#6B7280",
                "border": "#1E293B" if is_dark else "#E2E0DA",
                "gradient_start": "#6366F1",
                "gradient_end": "#8B5CF6",
                "overlay": "rgba(10,10,26,0.55)" if is_dark else "rgba(10,10,30,0.50)",
                "glow": "rgba(99,102,241,0.35)"
            },
            "typography": {
                "heading_font": "Plus Jakarta Sans",
                "body_font": "DM Sans",
                "heading_weight": "800",
                "heading_tracking": "-0.03em",
                "body_size": "16px",
                "line_height": "1.7"
            },
            "layout": {
                "style": "centered",
                "max_width": "1200px",
                "section_spacing": "6rem",
                "border_radius": "16px",
                "card_style": "elevated"
            },
            "motion": {
                "style": "stagger-grid",
                "duration": "0.8s",
                "easing": "cubic-bezier(0.16,1,0.3,1)"
            },
            "hero_style": "fullscreen-image",
            "special_effects": ["noise-texture", "mesh-gradient", "custom-cursor", "progress-bar"],
            "design_rationale": "Clean modern design appropriate for professional services."
        }


# ─────────────────────────────────────────────────────────────────────────────
#  STEP 3 — RICH COPY GENERATION
# ─────────────────────────────────────────────────────────────────────────────

def _generate_copy(brief: dict, dna: dict) -> dict:
    """Generate all website copy — natural, specific, no Lorem ipsum."""
    prompt = f"""You are a world-class copywriter.
Write complete, natural, specific website copy for this business.

Business: {brief['title']}
Description: {brief['description']}
Industry: {brief['industry']}
Emotional Goal: {brief['emotional_goal']}
Audience: {brief['target_audience']}
Differentiator: {brief['differentiator']}

Return ONLY valid JSON — every string must be real, specific copy:
{{
  "hero_headline": "powerful 4-8 word headline",
  "hero_subheadline": "1-2 sentence value proposition",
  "hero_cta_primary": "action CTA",
  "hero_cta_secondary": "secondary CTA",
  "typed_words": ["word1", "word2", "word3", "word4"],
  "about_headline": "About section headline",
  "about_body": "2-3 genuine sentences about the business",
  "features_headline": "Features/services section headline",
  "features": [
    {{"icon": "fa-solid fa-ICON", "title": "Feature Name", "body": "2 sentence description", "image_key": "feature_1"}},
    {{"icon": "fa-solid fa-ICON", "title": "Feature Name", "body": "2 sentence description", "image_key": "feature_2"}},
    {{"icon": "fa-solid fa-ICON", "title": "Feature Name", "body": "2 sentence description", "image_key": "feature_3"}},
    {{"icon": "fa-solid fa-ICON", "title": "Feature Name", "body": "2 sentence description", "image_key": "feature_1"}}
  ],
  "stats": [
    {{"value": "2500", "suffix": "+", "label": "stat label", "icon": "fa-solid fa-users"}},
    {{"value": "98", "suffix": "%", "label": "stat label", "icon": "fa-solid fa-star"}},
    {{"value": "10", "suffix": "yr", "label": "stat label", "icon": "fa-solid fa-calendar"}},
    {{"value": "150", "suffix": "+", "label": "stat label", "icon": "fa-solid fa-globe"}}
  ],
  "testimonials": [
    {{"name": "Full Name", "role": "Job Title, Company", "quote": "genuine specific review 2-3 sentences", "rating": 5}},
    {{"name": "Full Name", "role": "Job Title, Company", "quote": "genuine specific review 2-3 sentences", "rating": 5}},
    {{"name": "Full Name", "role": "Job Title, Company", "quote": "genuine specific review 2-3 sentences", "rating": 5}}
  ],
  "team": [
    {{"name": "Full Name", "role": "Title", "bio": "1 sentence"}},
    {{"name": "Full Name", "role": "Title", "bio": "1 sentence"}},
    {{"name": "Full Name", "role": "Title", "bio": "1 sentence"}}
  ],
  "faqs": [
    {{"q": "Natural question customers ask?", "a": "Clear, helpful answer."}},
    {{"q": "Another real question?", "a": "Another clear answer."}},
    {{"q": "Common concern or question?", "a": "Reassuring answer."}},
    {{"q": "Pricing or process question?", "a": "Transparent answer."}}
  ],
  "pricing": [
    {{"name": "Starter", "price": "29", "period": "mo", "desc": "For individuals", "features": ["f1","f2","f3"], "cta": "Get Started", "highlight": false, "badge": ""}},
    {{"name": "Pro", "price": "79", "period": "mo", "desc": "For growing teams", "features": ["f1","f2","f3","f4","f5"], "cta": "Start Free Trial", "highlight": true, "badge": "Most Popular"}},
    {{"name": "Enterprise", "price": "199", "period": "mo", "desc": "For large orgs", "features": ["f1","f2","f3","f4","f5","f6"], "cta": "Contact Sales", "highlight": false, "badge": ""}}
  ],
  "cta_headline": "compelling final CTA headline",
  "cta_body": "1-2 sentences to drive action",
  "cta_button": "CTA button text",
  "newsletter_headline": "Newsletter section headline",
  "newsletter_sub": "One sentence reason to subscribe",
  "footer_tagline": "short memorable tagline",
  "nav_cta": "short nav button text"
}}"""

    try:
        return _ai_json(prompt)
    except Exception as e:
        print(f"[WebBuilder] Copy generation failed: {e}")
        return {
            "hero_headline": brief.get("tagline", brief["title"]),
            "hero_subheadline": brief["description"],
            "hero_cta_primary": "Get Started",
            "hero_cta_secondary": "Learn More",
            "typed_words": ["innovative", "reliable", "modern"],
            "about_headline": f"About {brief['title']}",
            "about_body": brief["description"],
            "features_headline": "What We Offer",
            "features": [
                {"icon": "fa-solid fa-star", "title": "Quality", "body": "We deliver excellence.", "image_key": "feature_1"},
                {"icon": "fa-solid fa-bolt", "title": "Speed", "body": "Fast and efficient.", "image_key": "feature_2"},
                {"icon": "fa-solid fa-shield", "title": "Trust", "body": "Reliable and secure.", "image_key": "feature_3"},
            ],
            "stats": [{"value": "1000", "suffix": "+", "label": "Happy clients", "icon": "fa-solid fa-users"}],
            "testimonials": [{"name": "Jane Smith", "role": "CEO, Acme", "quote": "Excellent service.", "rating": 5}],
            "team": [{"name": "John Doe", "role": "Founder", "bio": "Passionate about excellence."}],
            "faqs": [{"q": "How do I get started?", "a": "Contact us today."}],
            "pricing": [],
            "cta_headline": "Ready to Get Started?",
            "cta_body": "Join thousands of satisfied customers.",
            "cta_button": "Get Started Now",
            "newsletter_headline": "Stay Updated",
            "newsletter_sub": "Get the latest news.",
            "footer_tagline": brief.get("tagline", ""),
            "nav_cta": "Get Started"
        }


# ─────────────────────────────────────────────────────────────────────────────
#  IMAGE SYSTEM — semantic Unsplash queries
# ─────────────────────────────────────────────────────────────────────────────

def _img(query: str, w: int, h: int, seed: int) -> str:
    """Build a semantically-relevant Unsplash URL from natural language query."""
    # Convert natural language to URL-safe keywords
    q = re.sub(r"[^\w\s]", "", query.lower())
    keywords = ",".join(q.split()[:5])
    return f"https://source.unsplash.com/{w}x{h}/?{keywords}&sig={seed}"

def _picsum(w: int, h: int, seed: int) -> str:
    return f"https://picsum.photos/seed/{seed}/{w}/{h}"

def _avatar(seed: int) -> str:
    # DiceBear for consistent avatars
    return f"https://api.dicebear.com/8.x/personas/svg?seed={seed}&backgroundColor=b6e3f4,c0aede,d1d4f9"

def _build_images(brief: dict, user_images=None) -> dict:
    """Build image map from brief's image_themes — every URL is semantically relevant."""
    themes = brief.get("image_themes", {})
    title  = brief.get("title", "business")
    industry = brief.get("industry", "business")

    def t(key, fallback, w, h, seed):
        q = themes.get(key) or f"{fallback} {industry}"
        return _img(q, w, h, seed)

    images = {
        # Hero — biggest, most impactful
        "hero_bg":       t("hero",      f"{title} hero",     1920, 1080, 1),
        "hero_secondary":t("hero",      f"{title} scene",    1600,  700, 2),
        # Content
        "about_img":     t("about",     "team office",        900,  700, 6),
        "feature_1":     t("feature_1", f"{industry} quality",800,  600, 3),
        "feature_2":     t("feature_2", f"{industry} service",800,  600, 4),
        "feature_3":     t("feature_3", f"{industry} result", 800,  600, 5),
        # Gallery
        "gallery_1":     t("gallery_1", f"{industry} work",   800,  800, 18),
        "gallery_2":     t("gallery_2", f"{industry} project",800,  800, 19),
        "gallery_3":     t("gallery_3", f"{industry} detail", 800,  800, 20),
        "gallery_4":     t("gallery_1", f"{industry} showcase",800,  800, 21),
        "gallery_5":     t("gallery_2", f"{industry} process",800,  800, 22),
        "gallery_6":     t("gallery_3", f"{industry} craft",  800,  800, 23),
        # Blog
        "blog_1":        t("blog_1",    f"{industry} insight", 800,  500, 7),
        "blog_2":        t("blog_2",    f"{industry} guide",   800,  500, 8),
        "blog_3":        t("blog_3",    f"{industry} tips",    800,  500, 9),
        # Products
        "product_1":     t("feature_1", f"{industry} product", 600,  600, 10),
        "product_2":     t("feature_2", f"{industry} item",    600,  600, 11),
        "product_3":     t("feature_3", f"{industry} good",    600,  600, 12),
        "product_4":     t("gallery_1", f"{industry} store",   600,  600, 13),
        # CTA & Auth
        "cta_bg":        t("cta_bg",    f"{industry} dramatic",1600,  600, 24),
        "auth_bg":       t("auth_bg",   f"{industry} welcome", 900, 1200, 99),
        "page_header":   t("hero",      f"{title} banner",    1600,  500, 28),
        # Team / Testimonial avatars — DiceBear for consistency
        "team_1":        _avatar(14), "team_2": _avatar(15),
        "team_3":        _avatar(16), "team_4": _avatar(17),
        "testimonial_1": _avatar(25), "testimonial_2": _avatar(26),
        "testimonial_3": _avatar(27),
        # Favicon
        "favicon": "https://fav.farm/✨",
    }

    # User-provided images take priority
    if user_images and isinstance(user_images, list):
        priority = ["hero_bg","hero_secondary","about_img","cta_bg","auth_bg",
                    "feature_1","feature_2","feature_3","product_1","product_2",
                    "gallery_1","gallery_2","gallery_3"]
        for i, img in enumerate(user_images):
            img = str(img).strip()
            if not img: continue
            if os.path.exists(img):
                img = "file:///" + img.replace("\\", "/")
            if i < len(priority):
                images[priority[i]] = img
            if i == 0:
                images["hero_bg"] = img

    return images


# ─────────────────────────────────────────────────────────────────────────────
#  STEP 4 — CSS DESIGN SYSTEM BUILDER
# ─────────────────────────────────────────────────────────────────────────────

def _build_css_variables(dna: dict) -> str:
    """Convert DNA into CSS custom properties."""
    c   = dna.get("colors", {})
    t   = dna.get("typography", {})
    lay = dna.get("layout", {})
    mot = dna.get("motion", {})

    hf = t.get("heading_font", "Plus Jakarta Sans")
    bf = t.get("body_font", "DM Sans")

    return f"""
    :root {{
      /* Brand Colors */
      --primary:        {c.get('primary','#1a1a2e')};
      --secondary:      {c.get('secondary','#e63946')};
      --accent:         {c.get('accent','#f59e0b')};
      --bg:             {c.get('bg','#fafaf8')};
      --surface:        {c.get('surface','#f0efe9')};
      --text:           {c.get('text','#1a1a2e')};
      --text-muted:     {c.get('text_muted','#6b7280')};
      --border:         {c.get('border','#e2e0da')};
      --gradient-start: {c.get('gradient_start', c.get('primary','#1a1a2e'))};
      --gradient-end:   {c.get('gradient_end',   c.get('secondary','#e63946'))};
      --overlay:        {c.get('overlay','rgba(10,10,30,0.50)')};
      --glow:           {c.get('glow','rgba(99,102,241,0.3)')};

      /* Typography */
      --font-heading:   '{hf}', serif;
      --font-body:      '{bf}', sans-serif;
      --heading-weight: {t.get('heading_weight','800')};
      --heading-track:  {t.get('heading_tracking','-0.03em')};
      --body-size:      {t.get('body_size','16px')};
      --line-height:    {t.get('line_height','1.7')};

      /* Layout */
      --max-width:      {lay.get('max_width','1200px')};
      --section-space:  {lay.get('section_spacing','6rem')};
      --radius:         {lay.get('border_radius','16px')};
      --radius-sm:      calc({lay.get('border_radius','16px')} / 2);
      --radius-lg:      calc({lay.get('border_radius','16px')} * 1.5);
      --radius-xl:      calc({lay.get('border_radius','16px')} * 2);
      --radius-pill:    9999px;

      /* Shadows */
      --shadow-sm:  0 2px 8px rgba(0,0,0,0.06);
      --shadow-md:  0 8px 32px rgba(0,0,0,0.10);
      --shadow-lg:  0 24px 64px rgba(0,0,0,0.14);
      --shadow-glow: 0 0 40px var(--glow);

      /* Motion */
      --duration:   {mot.get('duration','0.8s')};
      --ease:       {mot.get('easing','cubic-bezier(0.16,1,0.3,1)')};
      --transition: all var(--duration) var(--ease);
      --transition-fast: all 0.2s ease;
    }}"""


def _get_google_fonts_url(dna: dict) -> str:
    t  = dna.get("typography", {})
    hf = t.get("heading_font", "Plus Jakarta Sans").replace(" ", "+")
    bf = t.get("body_font", "DM Sans").replace(" ", "+")
    return (f"https://fonts.googleapis.com/css2?"
            f"family={hf}:ital,wght@0,300;0,400;0,600;0,700;0,800;0,900;1,400&"
            f"family={bf}:wght@300;400;500;600;700&display=swap")


def _get_special_effects_css(dna: dict) -> str:
    """Generate CSS for selected special effects."""
    effects = dna.get("special_effects", [])
    css_parts = []

    if "noise-texture" in effects or "grain-overlay" in effects:
        css_parts.append("""
    /* Grain / noise overlay */
    body::after {
      content: '';
      position: fixed; inset: 0;
      background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='300' height='300'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.75' numOctaves='4' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='300' height='300' filter='url(%23n)' opacity='0.04'/%3E%3C/svg%3E");
      pointer-events: none; z-index: 9998; opacity: 0.4;
    }""")

    if "mesh-gradient" in effects:
        css_parts.append("""
    /* Mesh gradient background */
    body::before {
      content: '';
      position: fixed; inset: 0;
      background:
        radial-gradient(ellipse 70% 60% at 15% 5%,  color-mix(in srgb, var(--primary) 12%, transparent), transparent),
        radial-gradient(ellipse 60% 50% at 85% 90%, color-mix(in srgb, var(--secondary) 10%, transparent), transparent),
        radial-gradient(ellipse 50% 40% at 50% 50%, color-mix(in srgb, var(--accent) 6%, transparent), transparent);
      pointer-events: none; z-index: 0;
    }
    body > * { position: relative; z-index: 1; }""")

    if "dot-pattern" in effects:
        css_parts.append("""
    /* Dot pattern background */
    body::before {
      content: '';
      position: fixed; inset: 0;
      background-image: radial-gradient(circle, var(--border) 1px, transparent 1px);
      background-size: 28px 28px;
      pointer-events: none; z-index: 0; opacity: 0.5;
    }
    body > * { position: relative; z-index: 1; }""")

    if "grid-pattern" in effects:
        css_parts.append("""
    /* Grid pattern background */
    body::before {
      content: '';
      position: fixed; inset: 0;
      background-image: linear-gradient(var(--border) 1px, transparent 1px),
                        linear-gradient(90deg, var(--border) 1px, transparent 1px);
      background-size: 40px 40px;
      pointer-events: none; z-index: 0; opacity: 0.4;
    }
    body > * { position: relative; z-index: 1; }""")

    if "diagonal-sections" in effects:
        css_parts.append("""
    /* Diagonal section dividers */
    .section-diagonal {
      clip-path: polygon(0 0, 100% 0, 100% calc(100% - 4rem), 0 100%);
      padding-bottom: calc(var(--section-space) + 4rem);
    }
    .section-diagonal-reverse {
      clip-path: polygon(0 0, 100% 4rem, 100% 100%, 0 100%);
      padding-top: calc(var(--section-space) + 4rem);
    }""")

    if "glassmorphism" in effects:
        css_parts.append("""
    /* Glassmorphism cards */
    .glass {
      background: rgba(255,255,255,0.07);
      backdrop-filter: blur(20px);
      -webkit-backdrop-filter: blur(20px);
      border: 1px solid rgba(255,255,255,0.12);
    }""")

    if "neon-glow" in effects:
        css_parts.append("""
    /* Neon glow effects */
    .neon-text {
      text-shadow: 0 0 20px var(--primary), 0 0 40px var(--primary), 0 0 80px var(--primary);
    }
    .neon-btn:hover {
      box-shadow: 0 0 20px var(--glow), 0 0 40px var(--glow), inset 0 0 20px rgba(255,255,255,0.05);
    }""")

    if "animated-gradient" in effects:
        css_parts.append("""
    /* Animated gradient text */
    @keyframes gradient-shift {
      0%   { background-position: 0%   50%; }
      50%  { background-position: 100% 50%; }
      100% { background-position: 0%   50%; }
    }
    .gradient-animated {
      background: linear-gradient(135deg, var(--primary), var(--secondary), var(--accent), var(--primary));
      background-size: 300% 300%;
      animation: gradient-shift 4s ease infinite;
      -webkit-background-clip: text;
      -webkit-text-fill-color: transparent;
      background-clip: text;
    }
    .bg-gradient-animated {
      background: linear-gradient(135deg, var(--gradient-start), var(--gradient-end), var(--accent));
      background-size: 300% 300%;
      animation: gradient-shift 6s ease infinite;
    }""")

    if "blob-shapes" in effects:
        css_parts.append("""
    /* Blob / organic shapes */
    .blob {
      border-radius: 60% 40% 30% 70% / 60% 30% 70% 40%;
      animation: blob-morph 8s ease-in-out infinite;
    }
    @keyframes blob-morph {
      0%,100% { border-radius: 60% 40% 30% 70% / 60% 30% 70% 40%; }
      25%      { border-radius: 30% 60% 70% 40% / 50% 60% 30% 60%; }
      50%      { border-radius: 50% 60% 30% 60% / 40% 40% 60% 50%; }
      75%      { border-radius: 40% 60% 70% 30% / 60% 40% 30% 60%; }
    }""")

    return "\n".join(css_parts)


# ─────────────────────────────────────────────────────────────────────────────
#  STEP 5 — PAGE GENERATION (THE BRAIN)
# ─────────────────────────────────────────────────────────────────────────────

def _build_page_system_prompt(brief: dict, dna: dict) -> str:
    """
    A creative brief for the AI — not a template manual.
    The AI gets context and creative direction, not rigid HTML patterns.
    """
    c   = dna.get("colors", {})
    t   = dna.get("typography", {})
    lay = dna.get("layout", {})
    effects = dna.get("special_effects", [])
    effects_str = ", ".join(effects)

    return f"""You are a world-class frontend developer and creative director building an award-winning website.
You build websites that win Awwwards and CSS Design Awards — not generic Bootstrap templates.

═══════════════════════════════════════════════════════
BUSINESS CONTEXT
═══════════════════════════════════════════════════════
Industry:          {brief.get('industry','')}
Emotional Goal:    {brief.get('emotional_goal','')}
Visual Personality: {brief.get('visual_personality','')}
Target Audience:   {brief.get('target_audience','')}
Differentiator:    {brief.get('differentiator','')}
Design Rationale:  {dna.get('design_rationale','')}

═══════════════════════════════════════════════════════
DESIGN DNA (FOLLOW EXACTLY)
═══════════════════════════════════════════════════════
Mode:         {dna.get('mode','light')} theme
Primary:      {c.get('primary','')} | Secondary: {c.get('secondary','')} | Accent: {c.get('accent','')}
Heading Font: {t.get('heading_font','')} weight {t.get('heading_weight','800')}
Body Font:    {t.get('body_font','')}
Layout Style: {lay.get('style','centered')}
Card Style:   {lay.get('card_style','elevated')}
Hero Style:   {dna.get('hero_style','fullscreen-image')}
Motion:       {dna.get('motion',{}).get('style','stagger-grid')}
Effects:      {effects_str}
Border Radius: {lay.get('border_radius','16px')}

═══════════════════════════════════════════════════════
CSS DESIGN SYSTEM (pre-loaded, USE THESE VARIABLES)
═══════════════════════════════════════════════════════
All CSS variables are pre-defined: --primary, --secondary, --accent, --bg, --surface,
--text, --text-muted, --border, --glow, --overlay, --gradient-start, --gradient-end,
--font-heading, --font-body, --heading-weight, --heading-track, --radius, --radius-sm,
--radius-lg, --radius-xl, --radius-pill, --shadow-sm, --shadow-md, --shadow-lg,
--shadow-glow, --duration, --ease, --transition, --max-width, --section-space

Pre-loaded JS libraries: GSAP + ScrollTrigger, AOS, Swiper, Alpine.js, Typed.js, Font Awesome 6
Pre-loaded CSS classes: .section, .container, .btn-primary, .btn-outline, .btn-ghost,
.section-label, .section-title, .section-subtitle, .gradient-text, .display-xl, .display-lg

═══════════════════════════════════════════════════════
OUTPUT RULES — NON-NEGOTIABLE
═══════════════════════════════════════════════════════
1. Output ONLY: <nav ...> through </main>
2. NEVER output: <!DOCTYPE>, <html>, <head>, <body>, <footer>, <script src=...>
3. ZERO Lorem ipsum — every word is real, specific, brand-appropriate copy
4. Use ONLY image URLs from the IMAGES section — never invent URLs
5. Start IMMEDIATELY with <nav

═══════════════════════════════════════════════════════
NAVBAR — BUILD IT WITH CHARACTER
═══════════════════════════════════════════════════════
The navbar must reflect the brand personality.
- Luxury brand → clean, minimal, spaced-out nav with thin logo
- Bold startup → gradient logo text, vibrant CTA button
- Restaurant → italic serif brand name, warm tones
- Always: sticky top, backdrop-filter blur, transitions on scroll

Structure:
<nav id="navbar" style="position:sticky;top:0;z-index:999;background:color-mix(in srgb,var(--bg) 88%,transparent);backdrop-filter:blur(20px);border-bottom:1px solid var(--border);transition:var(--transition-fast)">
  <div style="max-width:var(--max-width);margin:0 auto;padding:.9rem 1.5rem;display:flex;align-items:center;justify-content:space-between">
    Logo | Nav Links | CTA
  </div>
  Mobile menu (hidden by default)
</nav>

═══════════════════════════════════════════════════════
HERO STYLES — IMPLEMENT THE ASSIGNED HERO_STYLE
═══════════════════════════════════════════════════════
hero_style = "{dna.get('hero_style','fullscreen-image')}"

fullscreen-image:  Full viewport height, image bg with overlay, centered or left-aligned content
split-screen:      50/50 split — text left, image right (or reversed), min-height:100vh
gradient-mesh:     No image, dramatic CSS gradient mesh background with bold typography
typographic:       Typography-driven hero, minimal or no images, oversized text
geometric:         SVG geometric shapes as decorative elements, clean layout
minimal-centered:  Very clean, lots of whitespace, small image or icon, centered text
overlapping:       Image partially overlaps into the content section below

For fullscreen-image, split-screen, or overlapping:
- Use provided hero_bg image URL from IMAGES
- Always height:100vh for fullscreen, min-height:100vh for others
- Use --overlay CSS variable for image overlay
- Typed.js integration: <span id="typed-hero"></span> then inline script

═══════════════════════════════════════════════════════
SECTIONS — BUILD WHAT THIS BUSINESS ACTUALLY NEEDS
═══════════════════════════════════════════════════════
Required sections are listed in the page's key_sections.
DO NOT default to a generic template. Think:
- SaaS needs: hero, product-screenshot, features, social-proof, pricing, FAQ
- Restaurant needs: hero, menu-preview, atmosphere-gallery, chef, reservation-form
- Portfolio needs: hero, selected-works, case-study-preview, skills, contact
- E-commerce needs: hero, featured-products, categories, trust-signals, reviews
- Fitness needs: hero, class-schedule, trainers, transformation-gallery, membership

SECTION DESIGN PRINCIPLES:
- Use THE LAYOUT STYLE assigned: editorial=overlapping text/images, magazine=columns+pull-quotes
- Alternate visual rhythm: full-width → contained → full-width
- Use diagonal sections if "diagonal-sections" is in effects
- Cards use --radius and the assigned card_style
- Every section needs a wow element: oversized number, full-bleed image, unexpected layout

═══════════════════════════════════════════════════════
INTERACTIVITY — WIRE IT ALL UP
═══════════════════════════════════════════════════════
Stats sections: <span data-count="2500"></span> (counter auto-wired)
Testimonials:   Swiper carousel — init inline at end of section
FAQ:           .faq-item accordion — JS pre-wired
Forms:         HTML5 validation + btn spinner + showToast() feedback
Gallery:       .gallery-item → lightbox pre-wired
Typed.js:      init with typed_words from copy, inline <script> after hero
AOS:           data-aos="fade-up" on section entries
GSAP:          data-reveal / data-reveal-left / data-reveal-right for feature reveals
Pricing toggle: annual/monthly switch if pricing section present

═══════════════════════════════════════════════════════
IMAGE USAGE
═══════════════════════════════════════════════════════
- hero_bg → hero background
- about_img → about section image
- feature_1/2/3 → feature card images (use as card tops or inline)
- gallery_1-6 → gallery grid
- blog_1/2/3 → blog card thumbnails
- cta_bg → CTA section background
- team_1-4 → team member photos
- testimonial_1-3 → testimonial avatars (or use DiceBear SVGs from IMAGES)
- product_1-4 → product cards if ecommerce

Always: object-fit:cover, loading="lazy" (except hero: loading="eager")

═══════════════════════════════════════════════════════
RESPONSIVE DESIGN
═══════════════════════════════════════════════════════
Mobile-first. Every grid: grid-cols-1 on mobile, 2 on sm, 3 on lg (Tailwind classes).
Hero text: clamp() for fluid sizing.
Nav: hamburger menu on mobile, full nav on md+.
Images: aspect-ratio containers.

Build something EXTRAORDINARY. This is a showcase piece."""


def _generate_page_body(page: dict, brief: dict, dna: dict,
                         copy: dict, images: dict, fb_cfg: dict,
                         all_pages: list) -> str:
    """Generate the full page body using the AI creative brief."""

    images_ctx = json.dumps({k: v for k, v in images.items() if not k.startswith("team_") and not k.startswith("testimonial_")}, indent=2)
    copy_ctx   = json.dumps(copy, indent=2)
    pages_ctx  = json.dumps([{"filename": p["filename"], "title": p["title"]} for p in all_pages], indent=2)
    is_home    = page.get("is_home", False)
    sections   = page.get("key_sections", ["hero", "features", "cta"])
    has_auth   = brief.get("has_auth", False)

    prompt = f"""Build the complete page: <nav> through </main>.

PAGE: "{page['title']}" ({page['filename']})
Purpose: {page.get('purpose', 'Main page')}
Sections to build: {', '.join(str(s) for s in sections)}
Is home page: {is_home}

SITE: {brief['title']} — {brief['description']}
Has auth: {has_auth} | Has ecommerce: {brief.get('has_ecommerce',False)} | Has booking: {brief.get('has_booking',False)}

CONTACT INFO:
Email: {brief.get('contact_email','')} | Phone: {brief.get('contact_phone','')} | Address: {brief.get('contact_address','')}

ALL PAGES (for nav links):
{pages_ctx}

REAL COPY (use this — no Lorem ipsum):
{copy_ctx}

IMAGES — USE ONLY THESE URLS:
{images_ctx}
Team/Avatar images: {json.dumps({k:v for k,v in images.items() if 'team_' in k or 'testimonial_' in k})}

Firebase config (for forms if needed):
{json.dumps(fb_cfg, indent=2)}

CRITICAL FOR {'HOME' if is_home else 'INNER'} PAGE:
{'Build the full hero with height:100vh. Use hero_bg image. Add Typed.js inline script after hero.' if is_home else 'Build a compact page header (height:35vh) using page_header image, then jump straight into content sections.'}

Build something spectacular. Start with <nav."""

    system = _build_page_system_prompt(brief, dna)

    for attempt in range(3):
        raw  = _ai_call(prompt, system=system, temperature=0.72 - attempt * 0.1)
        body = _clean_page_body(raw)
        if len(body) >= MIN_HTML_LENGTH:
            return body
        print(f"[WebBuilder] {page['filename']} attempt {attempt+1}: {len(body)} chars, retrying...")
        time.sleep(1.0)

    # Last resort — emergency minimal fallback
    return _emergency_fallback(page, brief, dna, copy, images, all_pages)


def _clean_page_body(raw: str) -> str:
    """Strip everything outside nav→/main."""
    text = _strip_fences(raw)
    # Remove full HTML wrapper if AI added it
    if "<!doctype" in text.lower() or "<html" in text.lower():
        m = re.search(r"<(nav|main|header)\b", text, re.IGNORECASE)
        if m:
            text = text[m.start():]
    # Remove everything after </main>
    m = re.search(r"</main>", text, re.IGNORECASE)
    if m:
        text = text[:m.end()]
    # Remove stray </body></html>
    text = re.sub(r"\s*</body>\s*</html>\s*$", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"\s*</html>\s*$", "", text, flags=re.IGNORECASE)
    # Strip <footer> if AI included one (we add our own)
    text = re.sub(r"<footer[\s\S]*?</footer>", "", text, flags=re.IGNORECASE)
    return text.strip()


def _emergency_fallback(page, brief, dna, copy, images, all_pages) -> str:
    """Minimal but styled emergency fallback."""
    c  = dna.get("colors", {})
    title = brief["title"]
    nav_links = "".join(
        f'<a href="{p["filename"]}" style="color:var(--text-muted);font-weight:500;text-decoration:none;transition:color .2s" '
        f'onmouseover="this.style.color=\'var(--primary)\'" onmouseout="this.style.color=\'var(--text-muted)\'">{p["title"]}</a> '
        for p in all_pages
    )
    hero_img = images.get("hero_bg", "https://picsum.photos/1920/1080")
    headline = copy.get("hero_headline", title)
    sub      = copy.get("hero_subheadline", brief.get("description", ""))
    cta      = copy.get("hero_cta_primary", "Get Started")
    cta2     = copy.get("hero_cta_secondary", "Learn More")

    return f"""<nav style="position:sticky;top:0;z-index:999;background:color-mix(in srgb,var(--bg) 90%,transparent);backdrop-filter:blur(20px);border-bottom:1px solid var(--border);padding:.9rem 0">
  <div style="max-width:var(--max-width);margin:0 auto;padding:0 1.5rem;display:flex;align-items:center;justify-content:space-between">
    <a href="index.html" style="font-family:var(--font-heading);font-size:1.6rem;font-weight:var(--heading-weight);color:var(--primary);text-decoration:none">{title}</a>
    <div style="display:flex;gap:2rem;align-items:center">{nav_links}
      <a href="#contact" class="btn-primary">{copy.get('nav_cta','Get Started')}</a>
    </div>
  </div>
</nav>
<main>
  <section style="height:100vh;position:relative;display:flex;align-items:center;overflow:hidden">
    <img src="{hero_img}" alt="hero" loading="eager" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover;z-index:0"/>
    <div style="position:absolute;inset:0;background:var(--overlay);z-index:1"></div>
    <div style="position:relative;z-index:2;max-width:var(--max-width);margin:0 auto;padding:0 1.5rem;color:#fff">
      <h1 style="font-family:var(--font-heading);font-size:clamp(2.5rem,7vw,5.5rem);font-weight:var(--heading-weight);letter-spacing:var(--heading-track);line-height:1.05;margin-bottom:1.25rem">{headline}</h1>
      <p style="font-size:1.2rem;opacity:.88;max-width:520px;line-height:1.7;margin-bottom:2.5rem">{sub}</p>
      <div style="display:flex;gap:1rem;flex-wrap:wrap">
        <a href="#features" class="btn-primary">{cta} <i class="fa-solid fa-arrow-right"></i></a>
        <a href="#about" style="display:inline-flex;align-items:center;gap:.5rem;color:#fff;border:2px solid rgba(255,255,255,.5);padding:.875rem 2rem;border-radius:var(--radius-pill);font-weight:600;text-decoration:none;transition:var(--transition)" onmouseover="this.style.background='rgba(255,255,255,.15)'" onmouseout="this.style.background='transparent'">{cta2}</a>
      </div>
    </div>
  </section>
  <section style="padding:var(--section-space) 0;background:var(--bg)">
    <div style="max-width:var(--max-width);margin:0 auto;padding:0 1.5rem;text-align:center">
      <p style="font-size:1.1rem;color:var(--text-muted);max-width:600px;margin:0 auto">{sub}</p>
    </div>
  </section>
</main>"""


# ─────────────────────────────────────────────────────────────────────────────
#  STEP 6 — QUALITY CRITIC
# ─────────────────────────────────────────────────────────────────────────────

def _critique_and_improve(html: str, brief: dict, dna: dict, page: dict) -> str:
    """
    A second AI pass evaluates the page and rewrites weak sections.
    Only runs if the page is suspiciously generic.
    """
    # Quick heuristic — if it's decent length and has some variety, skip
    if len(html) > 6000:
        return html

    # Check for generic patterns that indicate a template-filled output
    generic_signals = [
        "lorem ipsum", "your company name", "placeholder", "sample text",
        "company description", "feature title", "click here",
    ]
    has_generic = any(sig in html.lower() for sig in generic_signals)
    if not has_generic:
        return html

    print(f"[WebBuilder] ⚠️  Critic flagged generic content in {page.get('filename','page')} — requesting improvement")

    critique_prompt = f"""This HTML page has some generic/placeholder content that needs to be improved.

Business: {brief['title']} — {brief['description']}
Industry: {brief['industry']}

Problems found: generic placeholder text detected.

Rewrite the full HTML body, replacing ALL placeholder text with real, specific,
brand-appropriate content. Keep all the CSS classes and structure but make every
word feel authentically written for this specific business.

Return only the improved HTML body (nav through /main):

{html[:4000]}"""

    try:
        improved = _ai_call(critique_prompt, temperature=0.5)
        improved = _clean_page_body(improved)
        if len(improved) >= MIN_HTML_LENGTH:
            return improved
    except Exception as e:
        print(f"[WebBuilder] Critic failed: {e}")

    return html


# ─────────────────────────────────────────────────────────────────────────────
#  HTML PAGE ASSEMBLER
# ─────────────────────────────────────────────────────────────────────────────

def _build_full_html(page_body: str, brief: dict, dna: dict,
                      images: dict, page: dict, fb_cfg: dict) -> str:
    """Assemble head + body + footer + scripts."""
    c  = dna.get("colors", {})
    t  = dna.get("typography", {})
    mode = dna.get("mode", "light")
    title = brief["title"]
    favicon = images.get("favicon", "https://fav.farm/✨")
    fonts_url = _get_google_fonts_url(dna)
    css_vars  = _build_css_variables(dna)
    fx_css    = _get_special_effects_css(dna)

    # Build Tailwind config — extend with DNA colors
    tw_cfg = (
        "tailwind.config={"
        "darkMode:'class',"
        "theme:{extend:{"
        f"colors:{{primary:'{c.get('primary','')}',secondary:'{c.get('secondary','')}',accent:'{c.get('accent','')}',surface:'{c.get('surface','')}'}},"
        f"fontFamily:{{heading:['{t.get('heading_font','Plus Jakarta Sans')}','serif'],body:['{t.get('body_font','DM Sans')}','sans-serif']}}"
        "}}};"
    )

    html_class = 'class="scroll-smooth dark"' if mode == "dark" else 'class="scroll-smooth"'
    is_dark = mode == "dark"

    head = f"""<!DOCTYPE html>
<html lang="en" {html_class}>
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1.0"/>
  <meta name="description" content="{brief.get('description','')}"/>
  <title>{page.get('title','')} — {title}</title>
  <link rel="icon" href="{favicon}"/>
  <link rel="preconnect" href="https://fonts.googleapis.com"/>
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin/>
  <link href="{fonts_url}" rel="stylesheet"/>
  <link rel="stylesheet" href="https://unpkg.com/aos@2.3.1/dist/aos.css"/>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/swiper@11/swiper-bundle.min.css"/>
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/css/all.min.css"/>
  <script src="https://cdn.tailwindcss.com"></script>
  <script>{tw_cfg}</script>
  <style>
    {css_vars}

    /* ── Reset & Base ─────────────────────────────────── */
    *,*::before,*::after {{ box-sizing:border-box; margin:0; padding:0; }}
    html {{ scroll-behavior:smooth; -webkit-font-smoothing:antialiased; }}
    body {{
      font-family: var(--font-body);
      background: var(--bg);
      color: var(--text);
      overflow-x: hidden;
      min-height: 100vh;
      font-size: var(--body-size);
      line-height: var(--line-height);
    }}
    h1,h2,h3,h4,h5,h6 {{
      font-family: var(--font-heading);
      font-weight: var(--heading-weight);
      letter-spacing: var(--heading-track);
      line-height: 1.1;
      color: var(--text);
    }}
    a {{ text-decoration:none; color:inherit; }}
    img {{ max-width:100%; height:auto; display:block; }}
    button {{ cursor:pointer; font-family:var(--font-body); }}

    /* ── Layout ───────────────────────────────────────── */
    .section {{ padding: var(--section-space) 0; }}
    .section-sm {{ padding: calc(var(--section-space) * 0.6) 0; }}
    .container {{
      max-width: var(--max-width);
      margin: 0 auto;
      padding: 0 1.5rem;
    }}
    .container-wide {{
      max-width: 1440px;
      margin: 0 auto;
      padding: 0 2rem;
    }}
    .divider {{
      height: 1px;
      background: linear-gradient(90deg, transparent, var(--border), transparent);
      margin: 0;
    }}

    /* ── Typography ───────────────────────────────────── */
    .display-xl {{
      font-size: clamp(2.8rem, 8vw, 6rem);
      line-height: 1.03;
    }}
    .display-lg {{
      font-size: clamp(2rem, 5vw, 4rem);
      line-height: 1.08;
    }}
    .display-md {{
      font-size: clamp(1.6rem, 3.5vw, 2.8rem);
    }}
    .section-label {{
      display: inline-flex;
      align-items: center;
      gap: .4rem;
      font-size: .78rem;
      font-weight: 700;
      letter-spacing: .13em;
      text-transform: uppercase;
      color: var(--primary);
      background: color-mix(in srgb, var(--primary) 10%, transparent);
      border: 1px solid color-mix(in srgb, var(--primary) 20%, transparent);
      padding: .3rem 1rem;
      border-radius: var(--radius-pill);
      margin-bottom: 1rem;
    }}
    .section-title {{
      font-size: clamp(1.8rem, 4vw, 3rem);
      margin-bottom: 1rem;
    }}
    .section-subtitle {{
      font-size: 1.08rem;
      color: var(--text-muted);
      max-width: 580px;
      margin: 0 auto 3rem;
      line-height: 1.75;
    }}
    .gradient-text {{
      background: linear-gradient(135deg, var(--gradient-start), var(--gradient-end));
      -webkit-background-clip: text;
      -webkit-text-fill-color: transparent;
      background-clip: text;
    }}

    /* ── Buttons ──────────────────────────────────────── */
    .btn-primary {{
      display: inline-flex;
      align-items: center;
      gap: .5rem;
      background: var(--primary);
      color: {('#fff' if is_dark else '#fff')};
      font-weight: 700;
      font-size: .95rem;
      padding: .875rem 2.25rem;
      border-radius: var(--radius-pill);
      border: none;
      cursor: pointer;
      position: relative;
      overflow: hidden;
      transition: transform .3s var(--ease), box-shadow .3s ease;
      box-shadow: 0 4px 20px var(--glow);
      letter-spacing: .01em;
      text-decoration: none;
    }}
    .btn-primary:hover {{
      transform: translateY(-3px) scale(1.02);
      box-shadow: 0 12px 40px var(--glow);
    }}
    .btn-primary:active {{ transform: translateY(-1px) scale(.99); }}
    .btn-outline {{
      display: inline-flex;
      align-items: center;
      gap: .5rem;
      background: transparent;
      color: var(--primary);
      border: 2px solid var(--primary);
      font-weight: 600;
      font-size: .95rem;
      padding: .875rem 2.25rem;
      border-radius: var(--radius-pill);
      cursor: pointer;
      transition: var(--transition);
      text-decoration: none;
    }}
    .btn-outline:hover {{
      background: var(--primary);
      color: #fff;
      transform: translateY(-3px);
      box-shadow: 0 12px 40px var(--glow);
    }}
    .btn-ghost {{
      display: inline-flex;
      align-items: center;
      gap: .4rem;
      background: transparent;
      color: var(--text-muted);
      font-size: .9rem;
      font-weight: 600;
      padding: .5rem 1rem;
      border-radius: var(--radius-pill);
      border: none;
      cursor: pointer;
      transition: color .2s ease;
      text-decoration: none;
    }}
    .btn-ghost:hover {{ color: var(--primary); }}
    .btn-white {{
      display: inline-flex;
      align-items: center;
      gap: .5rem;
      background: rgba(255,255,255,.95);
      color: var(--primary);
      font-weight: 700;
      padding: .875rem 2.25rem;
      border-radius: var(--radius-pill);
      border: none;
      cursor: pointer;
      transition: var(--transition);
      box-shadow: var(--shadow-md);
      text-decoration: none;
    }}
    .btn-white:hover {{ transform:translateY(-3px); box-shadow:var(--shadow-lg); }}

    /* ── Cards ────────────────────────────────────────── */
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      transition: transform .35s var(--ease), box-shadow .35s ease, border-color .25s ease;
    }}
    .card:hover {{
      transform: translateY(-8px);
      box-shadow: var(--shadow-lg);
      border-color: color-mix(in srgb, var(--primary) 30%, transparent);
    }}
    .card-glass {{
      background: rgba(255,255,255,.07);
      backdrop-filter: blur(20px);
      -webkit-backdrop-filter: blur(20px);
      border: 1px solid rgba(255,255,255,.12);
      border-radius: var(--radius);
    }}

    /* ── Icon boxes ───────────────────────────────────── */
    .icon-box {{
      width: 52px; height: 52px;
      border-radius: var(--radius-sm);
      background: color-mix(in srgb, var(--primary) 12%, transparent);
      display: flex;
      align-items: center;
      justify-content: center;
      color: var(--primary);
      font-size: 1.4rem;
      transition: background .25s, transform .25s;
      flex-shrink: 0;
    }}
    .card:hover .icon-box, .feature-card:hover .icon-box {{
      background: var(--primary);
      color: #fff;
      transform: scale(1.1) rotate(-5deg);
    }}

    /* ── Pricing ──────────────────────────────────────── */
    .pricing-card {{
      padding: 2.5rem;
      border-radius: var(--radius-lg);
      background: var(--surface);
      border: 1.5px solid var(--border);
      transition: transform .3s ease, box-shadow .3s ease;
      position: relative;
    }}
    .pricing-card.featured {{
      background: var(--primary);
      border-color: var(--primary);
      box-shadow: 0 24px 64px var(--glow);
      transform: scale(1.04);
      color: #fff;
    }}
    .pricing-card:not(.featured):hover {{
      transform: translateY(-8px);
      box-shadow: var(--shadow-lg);
    }}
    .pricing-badge {{
      position: absolute;
      top: -14px; left: 50%;
      transform: translateX(-50%);
      background: var(--secondary);
      color: #fff;
      font-size: .72rem;
      font-weight: 800;
      letter-spacing: .1em;
      text-transform: uppercase;
      padding: .28rem 1rem;
      border-radius: var(--radius-pill);
      white-space: nowrap;
    }}

    /* ── Testimonials ─────────────────────────────────── */
    .testimonial-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 2rem;
      height: 100%;
    }}
    .stars {{ color: #F59E0B; font-size: .9rem; }}
    .swiper-pagination-bullet {{
      background: var(--text-muted); opacity: .4;
    }}
    .swiper-pagination-bullet-active {{
      background: var(--primary); opacity: 1;
      width: 28px; border-radius: 4px;
    }}
    .swiper-button-next,.swiper-button-prev {{
      color: var(--primary);
      width: 44px; height: 44px;
      background: var(--surface);
      border-radius: 50%;
      border: 1px solid var(--border);
    }}
    .swiper-button-next::after,.swiper-button-prev::after {{
      font-size: 13px; font-weight: 900;
    }}

    /* ── Forms ────────────────────────────────────────── */
    input, textarea, select {{
      background: var(--bg);
      border: 1.5px solid var(--border);
      color: var(--text);
      border-radius: var(--radius-sm);
      padding: .875rem 1.1rem;
      width: 100%;
      font-family: var(--font-body);
      font-size: .95rem;
      transition: border-color .2s, box-shadow .2s;
      outline: none;
    }}
    input:focus, textarea:focus, select:focus {{
      border-color: var(--primary);
      box-shadow: 0 0 0 4px color-mix(in srgb, var(--primary) 12%, transparent);
    }}
    input::placeholder, textarea::placeholder {{ color: var(--text-muted); }}

    /* ── FAQ ──────────────────────────────────────────── */
    .faq-item {{
      border: 1px solid var(--border);
      border-radius: var(--radius-sm);
      overflow: hidden;
      margin-bottom: .75rem;
      transition: border-color .2s;
    }}
    .faq-item.open {{ border-color: var(--primary); }}
    .faq-question {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 1.25rem 1.5rem;
      cursor: pointer;
      background: var(--surface);
      font-weight: 600;
      font-size: .97rem;
      transition: background .2s;
      gap: 1rem;
    }}
    .faq-question:hover {{ background: color-mix(in srgb, var(--primary) 5%, var(--surface)); }}
    .faq-icon {{ color: var(--primary); transition: transform .3s; flex-shrink:0; }}
    .faq-item.open .faq-icon {{ transform: rotate(180deg); }}
    .faq-answer {{
      max-height: 0;
      overflow: hidden;
      transition: max-height .4s ease, padding .3s ease;
      color: var(--text-muted);
      font-size: .95rem;
      line-height: 1.75;
    }}
    .faq-answer.open {{ max-height: 400px; padding: 1.25rem 1.5rem; }}

    /* ── Gallery / Lightbox ───────────────────────────── */
    .gallery-item {{
      overflow: hidden;
      border-radius: var(--radius-sm);
      cursor: pointer;
      position: relative;
    }}
    .gallery-item img {{
      width:100%; height:100%; object-fit:cover;
      transition: transform .5s ease;
    }}
    .gallery-item:hover img {{ transform: scale(1.08); }}
    .gallery-overlay {{
      position: absolute; inset: 0;
      background: rgba(0,0,0,.45);
      display: flex; align-items: center; justify-content: center;
      opacity: 0; transition: opacity .3s;
      color: #fff; font-size: 1.8rem;
    }}
    .gallery-item:hover .gallery-overlay {{ opacity: 1; }}
    #lightbox {{
      position: fixed; inset: 0;
      background: rgba(0,0,0,.92);
      z-index: 10000;
      display: none;
      align-items: center;
      justify-content: center;
    }}
    #lightbox.open {{ display: flex; }}
    #lightbox img {{
      max-width: 90vw; max-height: 90vh;
      border-radius: var(--radius-sm);
      object-fit: contain;
    }}
    #lightbox-close {{
      position: absolute;
      top: 1.5rem; right: 1.5rem;
      color: #fff; font-size: 1.8rem;
      cursor: pointer;
      background: rgba(255,255,255,.1);
      width: 48px; height: 48px;
      border-radius: 50%;
      display: flex; align-items: center; justify-content: center;
      transition: background .2s;
    }}
    #lightbox-close:hover {{ background: rgba(255,255,255,.2); }}

    /* ── Toast ────────────────────────────────────────── */
    #toast-container {{
      position: fixed; bottom: 2rem; right: 2rem;
      z-index: 10000;
      display: flex; flex-direction: column; gap: .75rem;
    }}
    .toast {{
      padding: 1rem 1.5rem;
      border-radius: var(--radius-sm);
      font-size: .9rem; font-weight: 500;
      min-width: 280px; max-width: 380px;
      background: var(--surface);
      border: 1px solid var(--border);
      box-shadow: var(--shadow-lg);
      display: flex; align-items: center; gap: .6rem;
      animation: slideUp .3s ease;
    }}
    .toast-success {{ border-color: color-mix(in srgb, var(--primary) 40%, transparent); }}
    .toast-error   {{ border-color: #E63946; }}

    /* ── Back to top / Progress ───────────────────────── */
    #progress-bar {{
      position: fixed; top: 0; left: 0;
      height: 3px;
      background: linear-gradient(90deg, var(--gradient-start), var(--gradient-end));
      width: 0%; z-index: 9999;
      transition: width .1s linear;
    }}
    #back-to-top {{
      position: fixed; bottom: 2rem; left: 2rem;
      width: 48px; height: 48px;
      background: var(--primary); color: #fff;
      border-radius: 50%;
      display: none; align-items: center; justify-content: center;
      font-size: 1.1rem; cursor: pointer;
      z-index: 999; border: none;
      box-shadow: 0 4px 20px var(--glow);
      transition: transform .25s ease, opacity .25s ease;
    }}
    #back-to-top.visible {{ display: flex; }}
    #back-to-top:hover {{ transform: translateY(-3px) scale(1.05); }}

    /* ── Custom Cursor ────────────────────────────────── */
    .cursor {{
      width: 20px; height: 20px;
      border: 2px solid var(--primary);
      border-radius: 50%;
      position: fixed;
      pointer-events: none;
      z-index: 99999;
      transition: transform .15s ease, width .2s ease, height .2s ease, background .2s ease;
      transform: translate(-50%,-50%);
    }}
    .cursor.hover {{
      width: 40px; height: 40px;
      background: color-mix(in srgb, var(--primary) 25%, transparent);
    }}
    @media (pointer:coarse) {{ .cursor {{ display:none; }} }}

    /* ── Nav ──────────────────────────────────────────── */
    .nav-link {{
      color: var(--text-muted);
      font-weight: 500;
      font-size: .9rem;
      position: relative;
      padding: .3rem 0;
      transition: color .2s;
    }}
    .nav-link::after {{
      content: '';
      position: absolute; bottom: -2px; left: 0;
      width: 0; height: 2px;
      background: var(--primary);
      transition: width .3s ease;
      border-radius: 2px;
    }}
    .nav-link:hover, .nav-link.active {{ color: var(--primary); }}
    .nav-link:hover::after, .nav-link.active::after {{ width: 100%; }}

    /* ── Mobile Menu ──────────────────────────────────── */
    #mobile-menu {{
      background: var(--surface);
      border-bottom: 1px solid var(--border);
    }}
    #mobile-menu a {{
      display: block;
      padding: .85rem 1.5rem;
      color: var(--text);
      font-weight: 500;
      border-bottom: 1px solid var(--border);
      transition: color .2s, background .2s;
    }}
    #mobile-menu a:hover {{
      color: var(--primary);
      background: color-mix(in srgb, var(--primary) 5%, transparent);
    }}

    /* ── Stat numbers ─────────────────────────────────── */
    .stat-number {{
      font-size: clamp(2.5rem, 5vw, 4rem);
      font-weight: 900;
      font-family: var(--font-heading);
      color: var(--primary);
      line-height: 1;
    }}

    /* ── Footer ───────────────────────────────────────── */
    footer .footer-link {{
      color: var(--text-muted);
      font-size: .9rem;
      display: block;
      padding: .22rem 0;
      transition: color .2s, padding-left .2s;
      text-decoration: none;
    }}
    footer .footer-link:hover {{ color: var(--primary); padding-left: .35rem; }}
    footer .social-link {{
      width: 38px; height: 38px;
      border-radius: 50%;
      background: var(--surface);
      border: 1px solid var(--border);
      display: inline-flex; align-items: center; justify-content: center;
      color: var(--text-muted);
      transition: var(--transition);
      font-size: .9rem;
    }}
    footer .social-link:hover {{
      background: var(--primary);
      border-color: var(--primary);
      color: #fff;
      transform: translateY(-3px);
      box-shadow: 0 8px 20px var(--glow);
    }}

    /* ── Scrollbar ────────────────────────────────────── */
    ::-webkit-scrollbar {{ width: 5px; }}
    ::-webkit-scrollbar-track {{ background: var(--bg); }}
    ::-webkit-scrollbar-thumb {{ background: var(--border); border-radius: 3px; }}
    ::-webkit-scrollbar-thumb:hover {{ background: var(--primary); }}

    /* ── Keyframes ────────────────────────────────────── */
    @keyframes fadeIn  {{ from {{opacity:0}} to {{opacity:1}} }}
    @keyframes fadeUp  {{ from {{opacity:0;transform:translateY(28px)}} to {{opacity:1;transform:translateY(0)}} }}
    @keyframes slideUp {{ from {{opacity:0;transform:translateY(16px)}} to {{opacity:1;transform:translateY(0)}} }}
    @keyframes float   {{ 0%,100% {{transform:translateY(0)}} 50% {{transform:translateY(-14px)}} }}
    @keyframes spin    {{ to {{transform:rotate(360deg)}} }}
    @keyframes shimmer {{ 0% {{background-position:-1000px 0}} 100% {{background-position:1000px 0}} }}
    .float-anim {{ animation: float 5s ease-in-out infinite; }}
    .spin-anim  {{ animation: spin 1s linear infinite; }}
    .fade-in    {{ animation: fadeIn .8s ease both; }}
    .fade-up    {{ animation: fadeUp .7s ease both; }}

    /* ── Responsive ───────────────────────────────────── */
    @media (max-width:768px) {{
      .section {{ padding: 4rem 0; }}
      .pricing-card.featured {{ transform: none; }}
    }}
    @media (max-width:480px) {{
      .container {{ padding: 0 1rem; }}
      .btn-primary, .btn-outline {{ padding: .75rem 1.5rem; font-size: .88rem; }}
    }}

    {fx_css}
  </style>
</head>
<body>
<div id="progress-bar"></div>
<div class="cursor" id="cursor"></div>
<div id="toast-container"></div>
<div id="lightbox">
  <span id="lightbox-close"><i class="fa-solid fa-xmark"></i></span>
  <img id="lightbox-img" src="" alt=""/>
</div>
<button id="back-to-top" aria-label="Back to top">
  <i class="fa-solid fa-arrow-up"></i>
</button>
"""

    footer_html = _build_footer(brief, dna, copy={}, images=images)
    scripts     = _build_scripts(brief, dna)

    return head + "\n" + page_body + "\n" + footer_html + "\n" + scripts + "\n</body>\n</html>"


# ─────────────────────────────────────────────────────────────────────────────
#  FOOTER BUILDER
# ─────────────────────────────────────────────────────────────────────────────

def _build_footer(brief: dict, dna: dict, copy: dict, images: dict) -> str:
    title   = brief["title"]
    year    = datetime.now().year
    mode    = dna.get("mode", "light")
    c       = dna.get("colors", {})
    socials = brief.get("social_platforms", ["instagram", "twitter", "linkedin"])
    email   = brief.get("contact_email", "hello@example.com")
    phone   = brief.get("contact_phone", "")
    address = brief.get("contact_address", "")
    tagline = copy.get("footer_tagline", brief.get("tagline", ""))
    nl_h    = copy.get("newsletter_headline", "Stay in the Loop")
    nl_s    = copy.get("newsletter_sub", "Get updates delivered to your inbox.")

    footer_bg = c.get("surface", "#f0efe9")

    icons = {
        "instagram": "fa-brands fa-instagram",
        "twitter":   "fa-brands fa-x-twitter",
        "linkedin":  "fa-brands fa-linkedin-in",
        "facebook":  "fa-brands fa-facebook-f",
        "youtube":   "fa-brands fa-youtube",
        "github":    "fa-brands fa-github",
        "tiktok":    "fa-brands fa-tiktok",
        "pinterest": "fa-brands fa-pinterest",
    }
    social_html = " ".join(
        '<a href="#" class="social-link" aria-label="{}"><i class="{}"></i></a>'.format(
            s.title(), icons.get(s, "fa-solid fa-link"))
        for s in socials
    )

    contact_items = ""
    if email:
        contact_items += f'<div style="display:flex;align-items:center;gap:.6rem;margin-bottom:.5rem"><i class="fa-solid fa-envelope" style="color:var(--primary);width:16px"></i><a href="mailto:{email}" class="footer-link">{email}</a></div>\n'
    if phone:
        contact_items += f'<div style="display:flex;align-items:center;gap:.6rem;margin-bottom:.5rem"><i class="fa-solid fa-phone" style="color:var(--primary);width:16px"></i><a href="tel:{phone}" class="footer-link">{phone}</a></div>\n'
    if address:
        contact_items += f'<div style="display:flex;align-items:center;gap:.6rem"><i class="fa-solid fa-location-dot" style="color:var(--primary);width:16px"></i><span class="footer-link">{address}</span></div>\n'

    return f"""
<footer style="background:{footer_bg};border-top:1px solid var(--border)">
  <!-- Newsletter -->
  <div style="background:var(--primary);padding:3.5rem 0">
    <div class="container">
      <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:2rem">
        <div>
          <h3 style="font-size:1.6rem;font-weight:800;color:#fff;font-family:var(--font-heading);margin-bottom:.4rem">{nl_h}</h3>
          <p style="color:rgba(255,255,255,.8);font-size:1rem">{nl_s}</p>
        </div>
        <form onsubmit="event.preventDefault();showToast('You\\'re subscribed! 🎉','success')" style="display:flex;gap:.75rem;flex-wrap:wrap">
          <input type="email" placeholder="your@email.com" required
            style="background:rgba(255,255,255,.15);border:1.5px solid rgba(255,255,255,.35);color:#fff;border-radius:var(--radius-pill);padding:.8rem 1.4rem;width:280px;max-width:100%"/>
          <button type="submit" class="btn-white">Subscribe <i class="fa-solid fa-arrow-right"></i></button>
        </form>
      </div>
    </div>
  </div>
  <!-- Footer body -->
  <div class="container" style="padding-top:4rem;padding-bottom:2.5rem">
    <div style="display:grid;grid-template-columns:1.8fr 1fr 1fr 1fr;gap:3rem;flex-wrap:wrap">
      <div>
        <a href="index.html" style="font-family:var(--font-heading);font-size:1.7rem;font-weight:900;color:var(--primary);text-decoration:none">{title}</a>
        <p style="color:var(--text-muted);font-size:.92rem;margin:1rem 0 1.5rem;line-height:1.7;max-width:260px">{tagline}</p>
        <div style="display:flex;gap:.5rem;flex-wrap:wrap">{social_html}</div>
        <div style="margin-top:1.75rem">{contact_items}</div>
      </div>
      <div>
        <h4 style="font-size:.82rem;font-weight:700;letter-spacing:.12em;text-transform:uppercase;margin-bottom:1.1rem;color:var(--text)">Company</h4>
        <a href="#" class="footer-link">About Us</a>
        <a href="#" class="footer-link">Our Work</a>
        <a href="#" class="footer-link">Blog</a>
        <a href="#" class="footer-link">Careers</a>
      </div>
      <div>
        <h4 style="font-size:.82rem;font-weight:700;letter-spacing:.12em;text-transform:uppercase;margin-bottom:1.1rem;color:var(--text)">Services</h4>
        <a href="#" class="footer-link">What We Do</a>
        <a href="#" class="footer-link">Pricing</a>
        <a href="#" class="footer-link">FAQ</a>
        <a href="#" class="footer-link">Contact</a>
      </div>
      <div>
        <h4 style="font-size:.82rem;font-weight:700;letter-spacing:.12em;text-transform:uppercase;margin-bottom:1.1rem;color:var(--text)">Legal</h4>
        <a href="#" class="footer-link">Privacy Policy</a>
        <a href="#" class="footer-link">Terms of Use</a>
        <a href="#" class="footer-link">Cookie Policy</a>
        <a href="#" class="footer-link">Sitemap</a>
      </div>
    </div>
    <div class="divider" style="margin:2.5rem 0"></div>
    <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:1rem">
      <p style="color:var(--text-muted);font-size:.85rem">&copy; {year} {title}. All rights reserved. Built with JARVIS.</p>
      <button id="theme-toggle"
        style="background:var(--surface);border:1px solid var(--border);border-radius:var(--radius-pill);padding:.4rem 1.1rem;font-size:.82rem;cursor:pointer;color:var(--text-muted);transition:all .2s">
        <i class="fa-solid fa-circle-half-stroke"></i> Toggle Theme
      </button>
    </div>
  </div>
</footer>"""


# ─────────────────────────────────────────────────────────────────────────────
#  SHARED SCRIPTS
# ─────────────────────────────────────────────────────────────────────────────

def _build_scripts(brief: dict, dna: dict) -> str:
    title   = brief["title"]
    effects = dna.get("special_effects", [])
    show_cursor = "custom-cursor" in effects

    cursor_js = """
  // Custom cursor
  const _cur = document.getElementById('cursor');
  if (_cur && window.matchMedia('(pointer:fine)').matches) {
    let cx=0,cy=0,tx=0,ty=0;
    document.addEventListener('mousemove',e=>{tx=e.clientX;ty=e.clientY;});
    const animCur=()=>{cx+=(tx-cx)*.15;cy+=(ty-cy)*.15;_cur.style.left=cx+'px';_cur.style.top=cy+'px';requestAnimationFrame(animCur);};
    animCur();
    document.querySelectorAll('a,button,[data-cursor]').forEach(el=>{
      el.addEventListener('mouseenter',()=>_cur.classList.add('hover'));
      el.addEventListener('mouseleave',()=>_cur.classList.remove('hover'));
    });
  }
""" if show_cursor else ""

    marquee_js = """
  // Marquee auto-scroll
  document.querySelectorAll('.marquee-inner').forEach(el=>{
    const clone=el.cloneNode(true); el.parentElement.appendChild(clone);
  });
""" if "marquee-strip" in effects else ""

    return f"""
  <script src="https://cdnjs.cloudflare.com/ajax/libs/gsap/3.12.5/gsap.min.js"></script>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/gsap/3.12.5/ScrollTrigger.min.js"></script>
  <script src="https://unpkg.com/aos@2.3.1/dist/aos.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/swiper@11/swiper-bundle.min.js"></script>
  <script defer src="https://unpkg.com/alpinejs@3.x.x/dist/cdn.min.js"></script>
  <script src="https://unpkg.com/typed.js@2.1.0/dist/typed.umd.js"></script>
  <script>
  // ── Init ──────────────────────────────────────────────
  AOS.init({{duration:750,easing:'ease-out-cubic',once:true,offset:60}});
  gsap.registerPlugin(ScrollTrigger);

  // ── Progress bar ──────────────────────────────────────
  const _pb=document.getElementById('progress-bar');
  if(_pb) window.addEventListener('scroll',()=>{{
    const s=document.documentElement,st=s.scrollTop,sh=s.scrollHeight-s.clientHeight;
    _pb.style.width=Math.round((st/sh)*100)+'%';
  }});

  {cursor_js}

  // ── Navbar scroll ─────────────────────────────────────
  const _nav=document.querySelector('nav');
  if(_nav) window.addEventListener('scroll',()=>{{
    if(window.scrollY>60){{_nav.style.boxShadow='var(--shadow-md)';}}
    else{{_nav.style.boxShadow='none';}}
  }});

  // ── Mobile menu ───────────────────────────────────────
  const _mb=document.getElementById('menu-btn');
  const _mm=document.getElementById('mobile-menu');
  if(_mb&&_mm){{
    _mb.addEventListener('click',()=>{{
      const isOpen=!_mm.classList.contains('hidden');
      _mm.classList.toggle('hidden');
      const icon=_mb.querySelector('i');
      if(icon)icon.className=isOpen?'fa-solid fa-bars':'fa-solid fa-xmark';
    }});
    document.querySelectorAll('#mobile-menu a').forEach(a=>a.addEventListener('click',()=>_mm.classList.add('hidden')));
  }}

  // ── Active nav ────────────────────────────────────────
  const _cp=window.location.pathname.split('/').pop()||'index.html';
  document.querySelectorAll('nav a[href]').forEach(a=>{{
    if(a.getAttribute('href')===_cp||a.getAttribute('href')===('./'+_cp))a.classList.add('active');
  }});

  // ── Smooth scroll ─────────────────────────────────────
  document.querySelectorAll('a[href^="#"]').forEach(a=>a.addEventListener('click',e=>{{
    const t=document.querySelector(a.getAttribute('href'));
    if(t){{e.preventDefault();t.scrollIntoView({{behavior:'smooth',block:'start'}});}}
  }}));

  // ── Back to top ───────────────────────────────────────
  const _btt=document.getElementById('back-to-top');
  if(_btt){{
    window.addEventListener('scroll',()=>_btt.classList.toggle('visible',window.scrollY>500));
    _btt.addEventListener('click',()=>window.scrollTo({{top:0,behavior:'smooth'}}));
  }}

  // ── Toast system ──────────────────────────────────────
  window.showToast=(msg,type='info',dur=3800)=>{{
    const c=document.getElementById('toast-container');
    if(!c)return;
    const icons={{success:'fa-circle-check',error:'fa-circle-xmark',info:'fa-circle-info'}};
    const t=document.createElement('div');
    t.className='toast toast-'+type;
    t.innerHTML='<i class="fa-solid '+(icons[type]||'fa-circle-info')+'" style="color:var(--primary);flex-shrink:0"></i>'+msg;
    c.appendChild(t);
    setTimeout(()=>{{t.style.opacity='0';t.style.transform='translateY(8px)';t.style.transition='.3s';setTimeout(()=>t.remove(),300);}},dur);
  }};

  // ── GSAP hero parallax ────────────────────────────────
  const _hi=document.querySelector('.hero-bg-img,.hero-img');
  if(_hi){{
    gsap.to(_hi,{{yPercent:22,ease:'none',scrollTrigger:{{trigger:'.hero-section',start:'top top',end:'bottom top',scrub:true}}}});
  }}

  // ── GSAP reveals ─────────────────────────────────────
  gsap.utils.toArray('[data-reveal]').forEach(el=>{{
    gsap.fromTo(el,{{opacity:0,y:36}},{{opacity:1,y:0,duration:.9,ease:'power3.out',scrollTrigger:{{trigger:el,start:'top 88%'}}}});
  }});
  gsap.utils.toArray('[data-reveal-left]').forEach(el=>{{
    gsap.fromTo(el,{{opacity:0,x:-40}},{{opacity:1,x:0,duration:.9,ease:'power3.out',scrollTrigger:{{trigger:el,start:'top 88%'}}}});
  }});
  gsap.utils.toArray('[data-reveal-right]').forEach(el=>{{
    gsap.fromTo(el,{{opacity:0,x:40}},{{opacity:1,x:0,duration:.9,ease:'power3.out',scrollTrigger:{{trigger:el,start:'top 88%'}}}});
  }});
  gsap.utils.toArray('[data-stagger]').forEach(p=>{{
    gsap.fromTo(p.children,{{opacity:0,y:30}},{{opacity:1,y:0,duration:.7,ease:'power3.out',stagger:.12,scrollTrigger:{{trigger:p,start:'top 85%'}}}});
  }});

  // ── Animated counter ──────────────────────────────────
  document.querySelectorAll('[data-count]').forEach(el=>{{
    new IntersectionObserver(entries=>{{
      if(!entries[0].isIntersecting)return;
      const target=parseFloat(el.dataset.count);
      const isFloat=target%1!==0;
      const dur=1800,start=performance.now();
      const step=ts=>{{
        const p=Math.min((ts-start)/dur,1);
        const ease=1-Math.pow(1-p,4);
        const cur=target*ease;
        el.textContent=isFloat?cur.toFixed(1):Math.round(cur).toLocaleString();
        if(p<1)requestAnimationFrame(step);
      }};
      requestAnimationFrame(step);
    }},{{threshold:.6}}).observe(el);
  }});

  // ── FAQ accordion ─────────────────────────────────────
  document.querySelectorAll('.faq-question').forEach(btn=>{{
    btn.addEventListener('click',()=>{{
      const item=btn.closest('.faq-item');
      const ans=item.querySelector('.faq-answer');
      const isOpen=item.classList.contains('open');
      document.querySelectorAll('.faq-item').forEach(i=>{{i.classList.remove('open');i.querySelector('.faq-answer')?.classList.remove('open');}});
      if(!isOpen){{item.classList.add('open');ans?.classList.add('open');}}
    }});
  }});

  // ── Tab system ────────────────────────────────────────
  document.querySelectorAll('.tab-btn').forEach(btn=>{{
    btn.addEventListener('click',()=>{{
      const g=btn.dataset.group,t=btn.dataset.tab;
      document.querySelectorAll('.tab-btn[data-group="'+g+'"]').forEach(b=>b.classList.remove('active'));
      document.querySelectorAll('.tab-panel[data-group="'+g+'"]').forEach(p=>p.classList.remove('active'));
      btn.classList.add('active');
      document.querySelector('.tab-panel[data-group="'+g+'"][data-tab="'+t+'"]')?.classList.add('active');
    }});
  }});

  // ── Lightbox ──────────────────────────────────────────
  const _lb=document.getElementById('lightbox');
  const _lbI=document.getElementById('lightbox-img');
  const _lbC=document.getElementById('lightbox-close');
  document.querySelectorAll('.gallery-item img').forEach(img=>{{
    img.addEventListener('click',()=>{{if(_lb&&_lbI){{_lbI.src=img.src;_lb.classList.add('open');}}}});
  }});
  _lbC?.addEventListener('click',()=>_lb?.classList.remove('open'));
  _lb?.addEventListener('click',e=>{{if(e.target===_lb)_lb.classList.remove('open');}});

  // ── Lazy images ───────────────────────────────────────
  if('IntersectionObserver' in window){{
    const obs=new IntersectionObserver(entries=>{{
      entries.forEach(e=>{{
        if(e.isIntersecting){{const img=e.target;if(img.dataset.src){{img.src=img.dataset.src;img.removeAttribute('data-src');}}obs.unobserve(img);}};
      }});
    }},{{rootMargin:'200px'}});
    document.querySelectorAll('img[data-src]').forEach(img=>obs.observe(img));
  }}

  // ── Dark mode toggle ──────────────────────────────────
  const _tt=document.getElementById('theme-toggle');
  if(_tt){{
    if(localStorage.getItem('theme')==='dark')document.documentElement.classList.add('dark');
    _tt.addEventListener('click',()=>{{
      const dark=document.documentElement.classList.toggle('dark');
      localStorage.setItem('theme',dark?'dark':'light');
    }});
  }}

  {marquee_js}

  // ── Page load animation ───────────────────────────────
  gsap.fromTo('nav',{{opacity:0,y:-20}},{{opacity:1,y:0,duration:.6,ease:'power3.out'}});
  gsap.fromTo('.hero-content',{{opacity:0,y:40}},{{opacity:1,y:0,duration:1.0,delay:.3,ease:'power3.out'}});

  console.log('[{title}] Powered by JARVIS Designer Brain v5 🎨🤖');
  </script>"""


# ─────────────────────────────────────────────────────────────────────────────
#  FIREBASE (same as before)
# ─────────────────────────────────────────────────────────────────────────────

_FB_SDK = "https://www.gstatic.com/firebasejs/10.12.2"

def _get_firebase_config(brief: dict) -> dict:
    try:
        cfg = _cfg()
        if cfg.get("firebase_api_key"):
            sn = brief.get("site_name", "my-site")
            return {
                "apiKey":            cfg["firebase_api_key"],
                "authDomain":        cfg.get("firebase_auth_domain",        sn + ".firebaseapp.com"),
                "projectId":         cfg.get("firebase_project_id",         sn),
                "storageBucket":     cfg.get("firebase_storage_bucket",     sn + ".appspot.com"),
                "messagingSenderId": cfg.get("firebase_messaging_sender_id","000000000000"),
                "appId":             cfg.get("firebase_app_id",             "1:000000000000:web:000000000000000000"),
            }
    except Exception:
        pass
    sn = brief.get("site_name", "my-site")
    return {
        "apiKey": "REPLACE_WITH_YOUR_FIREBASE_API_KEY",
        "authDomain": sn + ".firebaseapp.com",
        "projectId": sn,
        "storageBucket": sn + ".appspot.com",
        "messagingSenderId": "REPLACE_SENDER_ID",
        "appId": "REPLACE_APP_ID",
    }


def _write_firebase_files(site_dir: Path, brief: dict, fb_cfg: dict):
    """Write Firebase config, auth helpers, rules, hosting config."""
    sn       = brief.get("site_name", "my-site")
    has_auth = brief.get("has_auth", False)

    # js/firebase-config.js
    js_dir = site_dir / "js"
    js_dir.mkdir(parents=True, exist_ok=True)
    (js_dir / "firebase-config.js").write_text(
        f"// Firebase config — generated by JARVIS\n"
        f"import {{initializeApp}} from '{_FB_SDK}/firebase-app.js';\n"
        f"import {{getFirestore}}  from '{_FB_SDK}/firebase-firestore.js';\n"
        f"import {{getAuth}}       from '{_FB_SDK}/firebase-auth.js';\n"
        f"import {{getStorage}}    from '{_FB_SDK}/firebase-storage.js';\n\n"
        f"const firebaseConfig = {json.dumps(fb_cfg, indent=2)};\n\n"
        "const app=initializeApp(firebaseConfig);\n"
        "const db=getFirestore(app);\n"
        "const auth=getAuth(app);\n"
        "const storage=getStorage(app);\n"
        "export {{app,db,auth,storage}};\n", encoding="utf-8"
    )

    # Firestore rules
    rules = (
        "rules_version='2';\nservice cloud.firestore{\n  match /databases/{database}/documents{\n"
        + ("    match /users/{uid}{allow read,write:if request.auth!=null&&request.auth.uid==uid;}\n" if has_auth else "")
        + "    match /{doc=**}{allow read:if true;allow write:if request.auth!=null;}\n  }\n}\n"
    )
    (site_dir / "firestore.rules").write_text(rules)
    (site_dir / "storage.rules").write_text(
        "rules_version='2';\nservice firebase.storage{\n  match /b/{bucket}/o{\n"
        "    match /public/{p=**}{allow read:if true;allow write:if request.auth!=null;}\n"
        "    match /{p=**}{allow read,write:if false;}\n  }\n}\n"
    )
    (site_dir / "firebase.json").write_text(json.dumps({
        "hosting": {"public": ".", "ignore": ["firebase.json","**/.*","**/node_modules/**","*.rules","*.md","site-brief.json"],
                    "rewrites": [{"source": "**", "destination": "/index.html"}]},
        "firestore": {"rules": "firestore.rules", "indexes": "firestore.indexes.json"},
        "storage":   {"rules": "storage.rules"},
    }, indent=2))
    (site_dir / "firestore.indexes.json").write_text(json.dumps({"indexes":[],"fieldOverrides":[]}, indent=2))


# ─────────────────────────────────────────────────────────────────────────────
#  UTILITIES
# ─────────────────────────────────────────────────────────────────────────────

def _open_chrome(url: str):
    import webbrowser
    webbrowser.open(url)
    time.sleep(0.8)

def _open_vscode(path: Path):
    try:
        subprocess.Popen(["code", str(path)], shell=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass

def _deploy(site_dir: Path, project_id: str) -> str:
    try:
        r = subprocess.run(
            ["firebase","deploy","--only","hosting","--project",project_id],
            capture_output=True, text=True, shell=True, cwd=str(site_dir), timeout=120,
        )
        if r.returncode == 0:
            m = re.search(r"Hosting URL:\s*(https://\S+)", r.stdout)
            return "Deployed! Live at: " + (m.group(1) if m else f"https://{project_id}.web.app")
        return f"Deploy failed:\n{r.stderr[:400]}\n\nManually: cd '{site_dir}' && firebase login && firebase deploy"
    except Exception as e:
        return f"Deploy error: {e}"

def _write_brief_readme(site_dir: Path, brief: dict, dna: dict):
    c = dna.get("colors", {})
    t = dna.get("typography", {})
    content = (
        f"# {brief['title']} — Site Brief\n"
        f"> {brief.get('description','')}\n\n"
        f"**Built by JARVIS Designer Brain v5** — {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n"
        f"## Design System\n"
        f"- **Mode**: {dna.get('mode','light')}\n"
        f"- **Primary**: `{c.get('primary','')}`\n"
        f"- **Secondary**: `{c.get('secondary','')}`\n"
        f"- **Accent**: `{c.get('accent','')}`\n"
        f"- **Heading Font**: {t.get('heading_font','')}\n"
        f"- **Body Font**: {t.get('body_font','')}\n"
        f"- **Layout Style**: {dna.get('layout',{}).get('style','')}\n"
        f"- **Hero Style**: {dna.get('hero_style','')}\n"
        f"- **Effects**: {', '.join(dna.get('special_effects',[]))}\n\n"
        f"## Design Rationale\n{dna.get('design_rationale','')}\n\n"
        f"## Pages\n" + "".join(f"- **{p['title']}** → `{p['filename']}`\n" for p in brief.get('pages',[])) + "\n"
        f"## Firebase\n"
        f"```bash\nnpm install -g firebase-tools\nfirebase login && firebase init && firebase deploy\n```\n\n"
        f"*Built by JARVIS Designer Brain v5*\n"
    )
    (site_dir / "README.md").write_text(content, encoding="utf-8")


# ─────────────────────────────────────────────────────────────────────────────
#  MAIN BUILD PIPELINE
# ─────────────────────────────────────────────────────────────────────────────

def _build_website(description: str, site_name: str, deploy: bool,
                   player=None, speak=None, user_images=None) -> str:
    def say(msg):
        _log(msg, player)
        if speak: speak(msg)

    WEBSITES_DIR.mkdir(parents=True, exist_ok=True)

    # ── Step 1: Analyse ───────────────────────────────────────────────────
    say("Analysing your business and planning the strategy...")
    brief = _analyse_business(description, site_name)
    actual_name = brief["site_name"]
    site_dir    = WEBSITES_DIR / actual_name
    site_dir.mkdir(parents=True, exist_ok=True)

    pages = brief.get("pages", [])
    say(f"Planning {len(pages)} pages for '{brief['title']}'...")

    # ── Step 2: Design DNA ────────────────────────────────────────────────
    say("Creating a unique design system tailored to your brand...")
    dna     = _generate_design_dna(brief)
    say(f"Design DNA: {dna.get('design_rationale','')}")

    # ── Step 3: Copy ──────────────────────────────────────────────────────
    say("Writing brand copy and content...")
    copy    = _generate_copy(brief, dna)

    # ── Step 4: Images ────────────────────────────────────────────────────
    images  = _build_images(brief, user_images)
    fb_cfg  = _get_firebase_config(brief)

    # ── Step 5: Firebase ──────────────────────────────────────────────────
    _log("Writing Firebase modules...", player)
    _write_firebase_files(site_dir, brief, fb_cfg)

    # ── Step 6: Build each page ───────────────────────────────────────────
    written = {}
    for page in pages:
        say(f"Building {page['filename']} — {page.get('title','Page')}...")
        try:
            body = _generate_page_body(page, brief, dna, copy, images, fb_cfg, pages)
            body = _critique_and_improve(body, brief, dna, page)
            html = _build_full_html(body, brief, dna, images, page, fb_cfg)
            path = site_dir / page["filename"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(html, encoding="utf-8")
            written[page["filename"]] = len(html)
            print(f"[WebBuilder] ✅ {page['filename']} — {len(html):,} chars")
            time.sleep(0.4)
        except Exception as e:
            _log(f"⚠️  {page['filename']}: {e}", player)
            import traceback; traceback.print_exc()

    if not written:
        return "❌ Failed to write any pages. Check console for errors."

    # ── Save metadata ─────────────────────────────────────────────────────
    _write_brief_readme(site_dir, brief, dna)
    (site_dir / "site-brief.json").write_text(json.dumps({"brief": brief, "dna": dna}, indent=2))

    # ── Open ──────────────────────────────────────────────────────────────
    _open_vscode(site_dir)
    _open_chrome("file:///" + str(site_dir / "index.html").replace("\\", "/"))

    # ── Deploy ────────────────────────────────────────────────────────────
    deploy_result = ""
    if deploy:
        say("Deploying to Firebase Hosting...")
        deploy_result = _deploy(site_dir, actual_name)
        say(deploy_result)
    else:
        deploy_result = (
            f"Saved to Desktop/JarvisWebsites/{actual_name}\n"
            f"Deploy: cd '{site_dir}' && firebase login && firebase deploy"
        )

    palette_info = f"{dna.get('mode','light')} mode · {dna['colors'].get('primary','')} primary"
    summary = (
        f"Website '{brief['title']}' is ready, sir.\n"
        f"Pages: {', '.join(written.keys())}\n"
        f"Design: {dna.get('layout',{}).get('style','centered')} layout · {palette_info}\n"
        f"Fonts: {dna.get('typography',{}).get('heading_font','')} / {dna.get('typography',{}).get('body_font','')}\n"
        f"Effects: {', '.join(dna.get('special_effects',[]))}\n"
        f"Hero: {dna.get('hero_style','fullscreen-image')}\n"
        f"{deploy_result}"
    )
    say(f"Website '{brief['title']}' is ready. {len(written)} pages built with a custom {dna.get('mode','light')} design.")
    return summary


# ─────────────────────────────────────────────────────────────────────────────
#  SCREEN REPLICA (preserved from v4)
# ─────────────────────────────────────────────────────────────────────────────

def _build_screen_replica(site_name: str, site_dir: Path, player=None, speak=None) -> str:
    def say(msg):
        _log(msg, player)
        if speak: speak(msg)

    WEBSITES_DIR.mkdir(parents=True, exist_ok=True)
    site_dir.mkdir(parents=True, exist_ok=True)

    say("Capturing your screen...")
    try:
        import pyautogui, io as _io
        screenshot = pyautogui.screenshot()
        buf = _io.BytesIO()
        screenshot.save(buf, format="PNG")
        raw = buf.getvalue()
        b64 = base64.b64encode(raw).decode()
    except Exception as e:
        return f"Screen capture failed: {e}"

    (site_dir / "original_screenshot.png").write_bytes(raw)

    say("Analysing the screen layout with vision AI...")
    try:
        import google.genai as gai
        cfg = _cfg()
        # Use Key 4 (realtime) for web deployment
        gai.configure(api_key=get_realtime_key())
        model = gai.GenerativeModel("gemini-2.0-flash")
        resp  = model.generate_content([
            {"inline_data": {"mime_type": "image/png", "data": b64}},
            "Analyse this screenshot and return JSON: {\"title\":\"page title\",\"description\":\"what this page does\",\"industry\":\"industry type\",\"color\":\"dominant hex color\",\"style\":\"dark or light\"}",
        ])
        info = json.loads(_strip_fences(resp.text.strip()))
    except Exception as e:
        info = {"title": site_name, "description": "Screen replica", "industry": "business", "color": "#1a1a2e", "style": "light"}

    brief = {
        "site_name": site_name, "title": info.get("title", site_name),
        "description": info.get("description", "Screen replica"),
        "industry": info.get("industry", "business"), "site_type": "landing",
        "emotional_goal": "replicate original",
        "visual_personality": "faithful replica",
        "target_audience": "general", "differentiator": "exact replica",
        "pages": [{"name":"index","filename":"index.html","title":info.get("title",site_name),
                   "purpose":"replica","key_sections":["hero","content"],"is_home":True}],
        "has_auth": False, "has_ecommerce": False, "has_booking": False,
        "contact_email":"","contact_phone":"","contact_address":"",
        "social_platforms":["instagram","twitter"],
        "image_themes":{"hero":"screenshot replica page","about":"content","feature_1":"feature",
                        "feature_2":"service","feature_3":"detail","gallery_1":"gallery",
                        "gallery_2":"work","gallery_3":"project","blog_1":"blog","blog_2":"post",
                        "blog_3":"article","cta_bg":"dramatic background","auth_bg":"professional"},
    }
    dna = _generate_design_dna(brief)
    copy = _generate_copy(brief, dna)
    images = _build_images(brief)
    fb_cfg = _get_firebase_config(brief)

    body = _generate_page_body(brief["pages"][0], brief, dna, copy, images, fb_cfg, brief["pages"])
    html = _build_full_html(body, brief, dna, images, brief["pages"][0], fb_cfg)
    (site_dir / "index.html").write_text(html, encoding="utf-8")

    _open_chrome("file:///" + str(site_dir / "index.html").replace("\\", "/"))
    say(f"Replica built for '{info.get('title', site_name)}'.")
    return f"Screen replica complete. Saved to Desktop/JarvisWebsites/{site_name}"


# ─────────────────────────────────────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def web_builder(parameters, player=None, speak=None):
    p           = parameters or {}
    action      = p.get("action", "build").lower().strip()
    description = p.get("description", "").strip()
    site_name   = p.get("site_name", "").strip()
    deploy      = bool(p.get("deploy", False))
    port        = int(p.get("port", 5500))
    user_images = p.get("images", None)

    if not site_name and description:
        words     = re.findall(r"\w+", description.lower())[:3]
        site_name = "-".join(words) or "my-site"
    site_name = re.sub(r"[^\w\-]", "-", site_name.lower()).strip("-") or "my-site"

    if player:
        player.write_log(f"[web] action={action} site={site_name}")
        player.set_state("THINKING")

    try:
        if action == "build":
            if not description:
                return "Please describe the website you want me to build, sir."
            return _build_website(description, site_name, deploy, player, speak, user_images)

        elif action == "replica":
            if not site_name:
                site_name = f"replica-{int(time.time())}"
            return _build_screen_replica(site_name, WEBSITES_DIR / site_name, player, speak)

        elif action == "plan":
            if not description:
                return "Please describe the website."
            brief = _analyse_business(description, site_name)
            dna   = _generate_design_dna(brief)
            return json.dumps({"brief": brief, "design_dna": dna}, indent=2)

        elif action == "deploy":
            site_dir  = WEBSITES_DIR / site_name
            if not site_dir.exists():
                return f"Site '{site_name}' not found. Build it first."
            brief_f = site_dir / "site-brief.json"
            brief   = json.loads(brief_f.read_text()).get("brief", {}) if brief_f.exists() else {}
            return _deploy(site_dir, brief.get("site_name", site_name))

        elif action == "preview":
            site_dir = WEBSITES_DIR / site_name
            if not site_dir.exists():
                return f"Site '{site_name}' not found."
            import http.server, threading as _thr
            class H(http.server.SimpleHTTPRequestHandler):
                def __init__(self, *a, **kw): super().__init__(*a, directory=str(site_dir), **kw)
                def log_message(self, *a): pass
            srv = http.server.HTTPServer(("", port), H)
            _thr.Thread(target=srv.serve_forever, daemon=True).start()
            time.sleep(1)
            _open_chrome(f"http://localhost:{port}/index.html")
            return f"Previewing {site_name} at http://localhost:{port}"

        else:
            return f"Unknown action '{action}'. Use: build, replica, plan, deploy, preview."

    except Exception as e:
        import traceback; traceback.print_exc()
        err = f"Web builder error: {e}"
        _log(f"❌ {err}", player)
        return err
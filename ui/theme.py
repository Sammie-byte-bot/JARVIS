"""
J.A.R.V.I.S — MARK XXXV  |  theme.py
All design tokens: colors, fonts, sizes, state mappings.
"""

# ── Palette ───────────────────────────────────────────────────────────────────
C_BG        = "#020d14"
C_PANEL     = "#061520"
C_PANEL2    = "#081c28"
C_PANEL3    = "#0c2232"
C_BORDER    = "#0d2b3d"
C_BORDER_B  = "#164560"

C_PRI       = "#00d4ff"
C_PRI2      = "#0099bb"
C_PRI3      = "#003d50"
C_DIM       = "#001e2d"
C_DIMMER    = "#010a10"

C_ACC       = "#ff7a00"
C_ACC2      = "#ffcc00"
C_ACC3      = "#ff4466"

C_TEXT      = "#8ffcff"
C_TEXT2     = "#4abccc"
C_TEXT3     = "#1e6070"
C_GREEN     = "#00ff88"
C_GREEN2    = "#00aa55"
C_RED       = "#ff3333"
C_MUTED     = "#ff3366"
C_WHITE     = "#e8f8ff"
C_PURPLE    = "#9b59ff"

# ── State color mapping ───────────────────────────────────────────────────────
STATE_COL = {
    "LISTENING":    C_GREEN,
    "SPEAKING":     C_PRI,
    "THINKING":     C_ACC2,
    "PROCESSING":   C_ACC,
    "MUTED":        C_MUTED,
    "INITIALISING": C_PRI3,
    "ONLINE":       C_PRI,
}

STATE_WAVE_COL = {
    "LISTENING":  C_GREEN,
    "SPEAKING":   C_PRI,
    "THINKING":   C_ACC2,
    "PROCESSING": C_ACC,
    "MUTED":      C_MUTED,
}

# ── Fonts ─────────────────────────────────────────────────────────────────────
FONT_TITLE   = ("Consolas", 9,  "bold")
FONT_BODY    = ("Consolas", 8)
FONT_SMALL   = ("Consolas", 7)
FONT_TINY    = ("Consolas", 6)
FONT_LARGE   = ("Consolas", 13, "bold")
FONT_XLARGE  = ("Consolas", 16, "bold")
FONT_DISPLAY = ("Consolas", 20, "bold")

# ── Layout ────────────────────────────────────────────────────────────────────
TOP_H    = 44
BOT_H    = 58
LEFT_W   = 228
RIGHT_W  = 278
MIN_W    = 980
MIN_H    = 700

SYSTEM_NAME  = "J.A.R.V.I.S"
MODEL_BADGE  = "MARK XXXV"
WEATHER_CITY = "Nairobi"

# ── Helpers ───────────────────────────────────────────────────────────────────
def ac(r: int, g: int, b: int, a: int) -> str:
    """Blend RGB with black using alpha 0-255."""
    f = max(0.0, min(1.0, a / 255.0))
    return f"#{int(r*f):02x}{int(g*f):02x}{int(b*f):02x}"


def rrect(canvas, x1, y1, x2, y2, r=6, **kw):
    """Rounded rectangle on a Tkinter canvas."""
    pts = [
        x1+r, y1,   x2-r, y1,
        x2,   y1,   x2,   y1+r,
        x2,   y2-r, x2,   y2,
        x2-r, y2,   x1+r, y2,
        x1,   y2,   x1,   y2-r,
        x1,   y1+r, x1,   y1,
        x1+r, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, **kw)

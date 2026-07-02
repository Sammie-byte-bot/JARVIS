"""
J.A.R.V.I.S — MARK XXXV  |  boot_sequence.py
Cinematic startup sequence displayed before the main dashboard.
Shows boot log lines, progress bar, then fades to black.
Calls on_complete() when done.
"""
import time
import tkinter as tk

from .theme import (
    C_BG, C_PANEL, C_PANEL2, C_PANEL3, C_BORDER, C_BORDER_B,
    C_PRI, C_PRI3, C_ACC2,
    C_TEXT, C_TEXT2, C_TEXT3, C_GREEN, C_WHITE,
    FONT_TITLE, FONT_BODY, FONT_SMALL, FONT_LARGE, FONT_DISPLAY,
    SYSTEM_NAME, MODEL_BADGE,
)

BOOT_LINES = [
    ("[SYS]",  "Reactor core initialising…",       C_PRI,   320),
    ("[OK] ",  "Neural core online.",               C_GREEN, 280),
    ("[OK] ",  "Voice interface loaded.",           C_GREEN, 250),
    ("[OK] ",  "Memory systems synced.",            C_GREEN, 260),
    ("[OK] ",  "Vision systems ready.",             C_GREEN, 240),
    ("[OK] ",  "Automation workers active.",        C_GREEN, 270),
    ("[OK] ",  "Realtime session established.",     C_GREEN, 280),
    ("[SYS]",  "Running diagnostics…",             C_PRI,   200),
    ("[OK] ",  "All systems nominal.",              C_GREEN, 180),
    ("[SYS]",  f"Welcome, sir.  {SYSTEM_NAME} ready.", C_ACC2, 120),
]


class BootSequence:
    """
    Fullscreen boot overlay.
    Attach to root window, call .start(on_complete_fn).
    Destroys itself when done.
    """

    def __init__(self, root: tk.Tk, w: int, h: int):
        self.root = root
        self.W    = w
        self.H    = h
        self._on_complete = None
        self._line_idx    = 0
        self._progress    = 0.0
        self._alpha_phase = 0  # 0=in, 1=hold, 2=out
        self._alpha_val   = 0.0

        # Full overlay frame
        self.overlay = tk.Frame(root, bg=C_BG, bd=0)
        self.overlay.place(x=0, y=0, width=w, height=h)
        self.overlay.lift()

        self._build()

    # ── Layout ────────────────────────────────────────────────────────────────

    def _build(self):
        ov = self.overlay

        # top logo
        tk.Label(ov, text=SYSTEM_NAME,
                 fg=C_PRI, bg=C_BG,
                 font=("Consolas", 36, "bold")).place(
                     relx=0.5, y=self.H * 0.18, anchor="center")
        tk.Label(ov, text=f"— {MODEL_BADGE} —",
                 fg=C_TEXT3, bg=C_BG,
                 font=("Consolas", 13, "bold")).place(
                     relx=0.5, y=self.H * 0.18 + 48, anchor="center")

        # log frame
        log_w = min(600, self.W - 80)
        log_h = 260
        log_x = (self.W - log_w) // 2
        log_y = int(self.H * 0.38)

        self._log_frame = tk.Frame(
            ov, bg=C_PANEL, width=log_w, height=log_h,
            highlightbackground=C_BORDER_B, highlightthickness=1,
        )
        self._log_frame.place(x=log_x, y=log_y)
        self._log_frame.pack_propagate(False)

        tk.Label(self._log_frame,
                 text=f"  ◈  BOOT LOG  — {SYSTEM_NAME}",
                 fg=C_TEXT2, bg=C_PANEL, font=FONT_TITLE).pack(
                     fill="x", side="top", ipady=4,
                     pady=(0, 0))
        tk.Frame(self._log_frame, bg=C_BORDER_B, height=1).pack(
            fill="x", side="top")

        self._log_inner = tk.Frame(self._log_frame, bg=C_PANEL)
        self._log_inner.pack(fill="both", expand=True, padx=8, pady=4)

        # progress bar
        pb_y = log_y + log_h + 20
        self._pb_bg = tk.Canvas(
            ov, width=log_w, height=12,
            bg=C_PANEL2, highlightthickness=1,
            highlightbackground=C_BORDER,
        )
        self._pb_bg.place(x=log_x, y=pb_y)
        self._pb_fill = self._pb_bg.create_rectangle(
            0, 0, 0, 12, fill=C_PRI, outline="")

        # percentage label
        self._pct_lbl = tk.Label(
            ov, text="0%", fg=C_TEXT2, bg=C_BG, font=FONT_SMALL)
        self._pct_lbl.place(x=log_x + log_w + 8, y=pb_y - 1)

        # status line
        self._status_lbl = tk.Label(
            ov, text="Initialising…",
            fg=C_TEXT3, bg=C_BG, font=FONT_SMALL)
        self._status_lbl.place(relx=0.5, y=pb_y + 28, anchor="center")

    # ── Public API ────────────────────────────────────────────────────────────

    def start(self, on_complete=None):
        self._on_complete = on_complete
        self._line_idx    = 0
        self._progress    = 0.0
        self._tick_line()

    # ── Boot line ticker ──────────────────────────────────────────────────────

    def _tick_line(self):
        if self._line_idx >= len(BOOT_LINES):
            self._finish()
            return

        tag, msg, col, delay = BOOT_LINES[self._line_idx]
        self._line_idx += 1

        # add log row
        row = tk.Frame(self._log_inner, bg=C_PANEL)
        row.pack(fill="x", pady=1)
        tk.Label(row, text=tag, fg=col, bg=C_PANEL,
                 font=("Consolas", 8, "bold"), width=6,
                 anchor="w").pack(side="left")
        tk.Label(row, text=msg, fg=C_TEXT2, bg=C_PANEL,
                 font=FONT_SMALL, anchor="w").pack(side="left")

        # update progress
        self._progress = self._line_idx / len(BOOT_LINES)
        self._update_progress(self._progress)
        self._status_lbl.config(text=msg)

        self.overlay.after(delay, self._tick_line)

    def _update_progress(self, frac: float):
        try:
            pw = int(self._pb_bg.winfo_width() * frac)
            self._pb_bg.coords(self._pb_fill, 0, 0, pw, 12)
            self._pct_lbl.config(text=f"{int(frac*100)}%")
        except Exception:
            pass

    # ── Fade out & hand off ───────────────────────────────────────────────────

    def _finish(self):
        self._status_lbl.config(text="Boot complete. Launching dashboard…",
                                fg=C_ACC2)
        self.overlay.after(700, self._fade_out)

    def _fade_out(self, step: int = 0):
        """Simulate fade by darkening overlay, then destroy."""
        steps = 12
        if step >= steps:
            self.overlay.destroy()
            if self._on_complete:
                self._on_complete()
            return

        # darken the entire overlay canvas-like approach
        shade = int(step * 255 / steps)
        hex_c = f"#{shade:02x}{shade:02x}{shade:02x}"
        try:
            # Place a semi-transparent-like overlay — Tkinter has no true alpha.
            # We cycle bg toward black rapidly which gives a convincing flash.
            darkness = C_BG  # just flash
            if step % 3 == 0:
                for w in self.overlay.winfo_children():
                    try:
                        w.config(fg=C_BG)
                    except Exception:
                        pass
        except Exception:
            pass
        self.overlay.after(40, self._fade_out, step + 1)

"""
startup_password_gate.py
─────────────────────────────────────────────────────────────────────────────
JARVIS Startup Password Gate  (replaces startup_face_gate.py)

Called ONCE at startup inside main.py's runner() thread,
BEFORE JarvisLive connects to Gemini.

Flow:
  1. Check if a password is set and the gate is enabled
     → If not: skip gate (first-run or gate disabled)
  2. Show a sleek Tkinter password dialog
  3. Allow up to MAX_ATTEMPTS attempts
  4. Verified  → close window → JARVIS boots normally
  5. Failed    → show denied screen → exit process after 5 s

To set a password for the first time, boot JARVIS once (gate is skipped
because no password is set), then say:
    "JARVIS, set my startup password to <your password>"

After that, the gate activates on every subsequent startup.
─────────────────────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont

# ── ensure project root on path ────────────────────────────────────────────
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from actions.password_manager import is_gate_enabled, verify_password

# ── config ──────────────────────────────────────────────────────────────────
MAX_ATTEMPTS = 3

# ── colours (Iron Man / JARVIS palette) ─────────────────────────────────────
BG_COLOR      = "#0a0e1a"
ACCENT_COLOR  = "#00d4ff"
SUCCESS_COLOR = "#00ff88"
FAIL_COLOR    = "#ff3355"
TEXT_COLOR    = "#e8f4fd"
DIM_COLOR     = "#3a4a5a"
ENTRY_BG      = "#111827"
ENTRY_FG      = "#e8f4fd"


# ══════════════════════════════════════════════════════════════════════════
#  GATE UI
# ══════════════════════════════════════════════════════════════════════════

class PasswordGateWindow:
    """
    Sleek always-on-top Tkinter password dialog.
    Closes itself when authentication succeeds or all attempts are exhausted.
    """

    def __init__(self):
        self.root          = tk.Tk()
        self.result        = None   # True = granted, False = denied
        self._attempt      = 0
        self._locked       = False  # True after success/fail — disables input

        self._build_ui()

    # ── UI construction ────────────────────────────────────────────────────

    def _build_ui(self):
        r = self.root
        r.title("JARVIS — Identity Verification")
        r.configure(bg=BG_COLOR)
        r.attributes("-topmost", True)
        r.resizable(False, False)

        W, H = 460, 400
        sw   = r.winfo_screenwidth()
        sh   = r.winfo_screenheight()
        r.geometry(f"{W}x{H}+{(sw - W) // 2}+{(sh - H) // 2}")

        # Prevent closing via X button during authentication
        r.protocol("WM_DELETE_WINDOW", self._on_close_attempt)

        # ── top accent bar ────────────────────────────────────────────────
        tk.Frame(r, bg=ACCENT_COLOR, height=3).pack(fill="x")

        # ── title ─────────────────────────────────────────────────────────
        title_frame = tk.Frame(r, bg=BG_COLOR, pady=18)
        title_frame.pack(fill="x")

        title_font = tkfont.Font(family="Courier New", size=22, weight="bold")
        tk.Label(
            title_frame, text="J.A.R.V.I.S",
            font=title_font, fg=ACCENT_COLOR, bg=BG_COLOR
        ).pack()

        sub_font = tkfont.Font(family="Courier New", size=9)
        tk.Label(
            title_frame,
            text="Just A Rather Very Intelligent System",
            font=sub_font, fg=DIM_COLOR, bg=BG_COLOR
        ).pack()

        # ── lock icon ─────────────────────────────────────────────────────
        icon_font = tkfont.Font(family="Courier New", size=32)
        self.icon_label = tk.Label(
            r, text="🔒", font=icon_font, bg=BG_COLOR
        )
        self.icon_label.pack(pady=6)

        # ── status ────────────────────────────────────────────────────────
        status_font = tkfont.Font(family="Courier New", size=11, weight="bold")
        self.status_label = tk.Label(
            r, text="ENTER ACCESS CODE",
            font=status_font, fg=ACCENT_COLOR, bg=BG_COLOR
        )
        self.status_label.pack(pady=4)

        sub_font2 = tkfont.Font(family="Courier New", size=9)
        self.sub_label = tk.Label(
            r, text=f"Attempt 1 of {MAX_ATTEMPTS}",
            font=sub_font2, fg=DIM_COLOR, bg=BG_COLOR
        )
        self.sub_label.pack()

        # ── password entry ────────────────────────────────────────────────
        entry_frame = tk.Frame(r, bg=BG_COLOR, pady=14)
        entry_frame.pack()

        entry_font = tkfont.Font(family="Courier New", size=13)
        self.entry = tk.Entry(
            entry_frame,
            font=entry_font,
            show="●",
            width=22,
            bg=ENTRY_BG,
            fg=ENTRY_FG,
            insertbackground=ACCENT_COLOR,
            relief="flat",
            highlightthickness=1,
            highlightcolor=ACCENT_COLOR,
            highlightbackground=DIM_COLOR,
        )
        self.entry.pack(ipady=8, ipadx=6)
        self.entry.focus_set()
        self.entry.bind("<Return>", lambda _: self._submit())

        # ── submit button ─────────────────────────────────────────────────
        btn_font = tkfont.Font(family="Courier New", size=10, weight="bold")
        self.btn = tk.Button(
            r,
            text="AUTHENTICATE",
            font=btn_font,
            bg=ACCENT_COLOR,
            fg=BG_COLOR,
            activebackground="#00aacc",
            activeforeground=BG_COLOR,
            relief="flat",
            padx=20, pady=8,
            cursor="hand2",
            command=self._submit,
        )
        self.btn.pack(pady=4)

        # ── attempt dots ──────────────────────────────────────────────────
        dots_frame = tk.Frame(r, bg=BG_COLOR, pady=14)
        dots_frame.pack()
        dot_font = tkfont.Font(family="Courier New", size=16)
        self.dots = []
        for _ in range(MAX_ATTEMPTS):
            lbl = tk.Label(
                dots_frame, text="●",
                font=dot_font, fg=DIM_COLOR, bg=BG_COLOR
            )
            lbl.pack(side="left", padx=6)
            self.dots.append(lbl)

        # ── bottom bar ────────────────────────────────────────────────────
        tk.Frame(r, bg=ACCENT_COLOR, height=1).pack(fill="x", side="bottom")
        bottom_font = tkfont.Font(family="Courier New", size=8)
        tk.Label(
            r,
            text="SECURE BOOT  •  ENCRYPTED AUTHENTICATION",
            font=bottom_font, fg=DIM_COLOR, bg=BG_COLOR, pady=6
        ).pack(side="bottom")

    # ── logic ──────────────────────────────────────────────────────────────

    def _on_close_attempt(self):
        """Block window close button — only allow after result is set."""
        if self.result is not None:
            self.root.destroy()
        # else: ignore — force user to authenticate

    def _mark_dot(self, index: int, color: str):
        if 0 <= index < len(self.dots):
            self.dots[index].configure(fg=color)

    def _submit(self):
        if self._locked:
            return

        password = self.entry.get()
        self.entry.delete(0, tk.END)

        self._attempt += 1
        dot_idx = self._attempt - 1

        if verify_password(password):
            self._locked = True
            self._mark_dot(dot_idx, SUCCESS_COLOR)
            self.result = True
            self._on_success()
        else:
            self._mark_dot(dot_idx, FAIL_COLOR)
            remaining = MAX_ATTEMPTS - self._attempt

            if remaining > 0:
                self.status_label.configure(
                    text="INCORRECT PASSWORD", fg=FAIL_COLOR
                )
                self.sub_label.configure(
                    text=f"Attempt {self._attempt + 1} of {MAX_ATTEMPTS}  —  "
                         f"{remaining} remaining"
                )
                # Brief shake animation on entry
                self._shake_entry()
            else:
                self._locked = True
                self.result  = False
                self._on_fail()

    def _shake_entry(self, shakes: int = 6, distance: int = 6):
        """Briefly move the entry left/right to indicate wrong password."""
        def _step(n, d):
            if n <= 0:
                return
            x = self.entry.winfo_x()
            self.entry.place(x=x + d)
            self.root.after(40, lambda: _step(n - 1, -d))

        # Only shake if using place geometry; safe no-op otherwise
        try:
            _step(shakes, distance)
        except Exception:
            pass

    def _on_success(self):
        self.icon_label.configure(text="🔓")
        self.status_label.configure(text="ACCESS GRANTED", fg=SUCCESS_COLOR)
        self.sub_label.configure(text="Welcome back. Booting JARVIS...")
        self.btn.configure(state="disabled")
        self.root.after(1600, self.root.destroy)

    def _on_fail(self):
        self.icon_label.configure(text="🚫")
        self.status_label.configure(text="ACCESS DENIED", fg=FAIL_COLOR)
        self.sub_label.configure(text="Unrecognised identity. Shutting down.")
        self.btn.configure(state="disabled")
        self.root.after(5000, lambda: sys.exit(1))

    def run(self) -> bool:
        """Block until authentication completes. Returns True if granted."""
        self.root.mainloop()
        return bool(self.result)


# ══════════════════════════════════════════════════════════════════════════
#  PUBLIC API
# ══════════════════════════════════════════════════════════════════════════

def run_password_gate() -> bool:
    """
    Run the password verification gate.
    Returns True  → JARVIS should boot normally.
    Returns False → access denied (process will have exited already).

    Usage in main.py (inside runner(), before JarvisLive):

        from startup_password_gate import run_password_gate
        if not run_password_gate():
            return   # never reached; sys.exit called inside
    """
    if not is_gate_enabled():
        print("[PasswordGate] ℹ️  Gate disabled or no password set — skipping.")
        return True

    gate = PasswordGateWindow()
    return gate.run()


# ── standalone test ────────────────────────────────────────────────────────
if __name__ == "__main__":
    result = run_password_gate()
    print(f"[PasswordGate] Result: {'GRANTED' if result else 'DENIED'}")
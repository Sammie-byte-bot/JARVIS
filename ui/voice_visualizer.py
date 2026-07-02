"""
J.A.R.V.I.S — MARK XXXV  |  voice_visualizer.py
Animated waveform bar visualizer placed directly under the orb.
Reacts to state: LISTENING=green, SPEAKING=cyan, THINKING=amber.
Accepts live amplitude feed or falls back to simulated idle animation.
"""
import math
import random
import tkinter as tk

from .theme import (
    C_BG, C_PANEL3, C_BORDER, C_DIM,
    C_PRI, C_ACC2, C_GREEN, C_MUTED,
    STATE_WAVE_COL,
)

_BAR_COUNT  = 28
_BAR_GAP    = 2
_IDLE_SPEED = 0.06


class VoiceVisualizer:
    """
    Drop-in waveform widget.
    Place with  .frame.place(...)  and call  .set_state() / .push_amplitude().
    Draws at 60 FPS when embedded in the main animation loop via .tick().
    """

    def __init__(self, parent, width: int = 320, height: int = 48):
        self.W = width
        self.H = height
        self._state    = "LISTENING"
        self._muted    = False
        self._amps     = [0.0] * _BAR_COUNT   # live amplitude buffer
        self._targets  = [0.0] * _BAR_COUNT   # smoothed targets
        self._phase    = 0.0                   # idle animation phase
        self._tick     = 0

        self.canvas = tk.Canvas(
            parent, width=width, height=height,
            bg=C_BG, highlightthickness=0,
        )

    # ── Public API ────────────────────────────────────────────────────────────

    def set_state(self, state: str, muted: bool = False):
        self._state = state
        self._muted = muted

    def push_amplitude(self, amp: float):
        """Feed a normalized 0..1 amplitude value from the mic thread."""
        amp = max(0.0, min(1.0, amp))
        for i in range(_BAR_COUNT):
            jitter = random.uniform(0.65, 1.0)
            self._targets[i] = amp * jitter

    def tick(self):
        """Call once per frame from the animation loop."""
        self._tick += 1
        self._phase += _IDLE_SPEED
        self._update_bars()
        self._draw()

    # ── Internal ─────────────────────────────────────────────────────────────

    def _update_bars(self):
        state   = self._state
        is_live = any(t > 0.01 for t in self._targets)

        for i in range(_BAR_COUNT):
            if is_live:
                # smooth toward pushed amplitude
                self._amps[i] += (self._targets[i] - self._amps[i]) * 0.25
                self._targets[i] *= 0.92   # decay
            else:
                # simulate idle waveform
                target = self._idle_target(i, state)
                self._amps[i] += (target - self._amps[i]) * 0.18

    def _idle_target(self, i: int, state: str) -> float:
        phase = self._phase
        base  = math.sin(phase + i * 0.40) * 0.5 + 0.5

        if state == "SPEAKING":
            amp = 0.55 + 0.35 * math.sin(phase * 1.7 + i * 0.55)
            return amp * base
        elif state == "THINKING":
            # slow amber pulse, pairs of bars breathe together
            amp = 0.3 + 0.55 * abs(math.sin(phase * 0.6 + i * 0.28))
            return amp
        elif state == "PROCESSING":
            amp = 0.4 + 0.45 * math.sin(phase * 2.1 + i * 0.7)
            return max(0.0, amp)
        elif state == "MUTED":
            return 0.04 + 0.02 * math.sin(phase * 0.3 + i * 0.1)
        else:  # LISTENING / ONLINE / idle
            amp = 0.12 + 0.18 * math.sin(phase + i * 0.5)
            return max(0.0, amp)

    def _draw(self):
        c  = self.canvas
        c.delete("all")

        col = self._bar_color()

        bar_w = (self.W - (_BAR_COUNT + 1) * _BAR_GAP) / _BAR_COUNT
        bar_w = max(2, bar_w)

        for i, amp in enumerate(self._amps):
            bx   = _BAR_GAP + i * (bar_w + _BAR_GAP)
            bh   = max(3, int(amp * (self.H - 6)))
            by_b = self.H - 2
            by_t = by_b - bh

            # bar glow (slightly wider, dimmer)
            glow_col = self._dim_color(col, 0.25)
            c.create_rectangle(bx - 1, by_t - 2, bx + bar_w + 1, by_b + 1,
                               fill=glow_col, outline="")
            # bar body
            c.create_rectangle(bx, by_t, bx + bar_w, by_b,
                               fill=col, outline="")

    def _bar_color(self) -> str:
        if self._muted:
            return C_MUTED
        return STATE_WAVE_COL.get(self._state, C_PRI)

    @staticmethod
    def _dim_color(hex_col: str, factor: float) -> str:
        hex_col = hex_col.lstrip("#")
        r = int(hex_col[0:2], 16)
        g = int(hex_col[2:4], 16)
        b = int(hex_col[4:6], 16)
        f = max(0.0, min(1.0, factor))
        return f"#{int(r*f):02x}{int(g*f):02x}{int(b*f):02x}"

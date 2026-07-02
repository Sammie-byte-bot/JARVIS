"""
J.A.R.V.I.S — MARK XXXV  |  diagnostics.py
AI-native telemetry panel with live metric cards.
Shows: latency, voice confidence, queue load, automations,
       memory health, API status, uptime, model badge, mic, timezone.
"""
import time
import threading
import tkinter as tk

from .theme import (
    C_PANEL2, C_PANEL3, C_BORDER, C_BORDER_B, C_DIM, C_DIMMER,
    C_PRI, C_PRI3, C_ACC, C_ACC2,
    C_TEXT, C_TEXT2, C_TEXT3, C_GREEN, C_GREEN2, C_RED, C_PURPLE,
    FONT_TITLE, FONT_SMALL, FONT_TINY,
    MODEL_BADGE, SYSTEM_NAME,
)

try:
    import psutil
    _HAS_PSUTIL = True
except ImportError:
    _HAS_PSUTIL = False


class DiagnosticsPanel:
    """
    Canvas-based diagnostics widget.
    Update live values via set_metric() then call redraw() once per second.
    """

    # ── Defaults / live state ─────────────────────────────────────────────────
    _defaults = {
        "latency":      "--",
        "confidence":   "--",
        "queue_load":   0,
        "automations":  0,
        "mem_health":   100,
        "api_status":   "ONLINE",
        "uptime_start": None,
        "model":        MODEL_BADGE,
        "mic_src":      "default",
        "timezone":     "EAT (UTC+3)",
        "cpu":          0.0,
        "ram":          0.0,
        "ram_gb":       0.0,
    }

    def __init__(self, parent):
        self._lock   = threading.Lock()
        self._state  = dict(self._defaults)
        self._state["uptime_start"] = time.time()

        self.canvas = tk.Canvas(parent, bg=C_PANEL2, highlightthickness=0)
        self._session_start = time.time()

        # kick off psutil background poll
        if _HAS_PSUTIL:
            self._poll_system()

    # ── Public API ────────────────────────────────────────────────────────────

    def place(self, **kw):
        self.canvas.place(**kw)

    def pack(self, **kw):
        self.canvas.pack(**kw)

    def set_metric(self, key: str, value):
        with self._lock:
            self._state[key] = value

    def redraw(self):
        c  = self.canvas
        c.delete("all")
        cw = c.winfo_width()
        ch = c.winfo_height()
        if cw < 4 or ch < 4:
            return

        with self._lock:
            s = dict(self._state)

        # ── uptime ────────────────────────────────────────────────────────────
        up  = int(time.time() - s["uptime_start"])
        uph = f"{up//3600:02d}:{(up%3600)//60:02d}:{up%60:02d}"

        # ── api status pill ───────────────────────────────────────────────────
        api_col = C_GREEN if s["api_status"] == "ONLINE" else C_RED
        c.create_text(4, 8, text="◉ API", fill=api_col,
                      font=FONT_SMALL, anchor="w")
        c.create_text(cw - 4, 8, text=s["api_status"],
                      fill=api_col, font=FONT_SMALL, anchor="e")

        # ── model + uptime row ────────────────────────────────────────────────
        c.create_text(4, 22, text=f"MODEL  {s['model']}",
                      fill=C_PRI, font=FONT_TINY, anchor="w")
        c.create_text(cw - 4, 22, text=f"UP {uph}",
                      fill=C_TEXT2, font=FONT_TINY, anchor="e")

        # ── separator ─────────────────────────────────────────────────────────
        c.create_line(4, 30, cw - 4, 30, fill=C_BORDER, width=1)

        # ── metric grid: 3 cols × 2 rows ─────────────────────────────────────
        bw    = cw - 8
        col_w = max(1, bw // 3)
        pad   = 2
        items = [
            ("Latency",   s["latency"] if isinstance(s["latency"], str)
                          else f"{s['latency']}ms",    C_ACC2),
            ("Voice Conf",f"{s['confidence']}%" if s['confidence'] != "--"
                          else "--",                    C_PRI),
            ("Queue",     f"{s['queue_load']} tasks",  C_TEXT2),
            ("Automations",f"{s['automations']}",      C_GREEN),
            ("Mem Health", f"{s['mem_health']}%",
             C_GREEN if int(s['mem_health']) > 60 else C_ACC),
            ("TZ",        s["timezone"],               C_TEXT3),
        ]
        row_h = 44
        for idx, (lbl, val, col) in enumerate(items):
            col_i = idx % 3
            row_i = idx // 3
            px = 4 + col_i * (col_w + pad)
            py = 36 + row_i * (row_h + pad)
            pw = col_w - pad
            c.create_rectangle(px, py, px + pw, py + row_h - 2,
                               fill=C_PANEL3, outline=C_DIM)
            c.create_text(px + pw // 2, py + 12, text=lbl,
                          fill=C_TEXT3, font=FONT_TINY, anchor="center")
            c.create_text(px + pw // 2, py + 28, text=str(val)[:12],
                          fill=col, font=("Consolas", 7, "bold"),
                          anchor="center")

        # ── CPU/RAM mini bars ─────────────────────────────────────────────────
        y3 = 36 + 2 * (row_h + pad) + 4
        if y3 + 32 <= ch:
            cpu = min(100.0, float(s.get("cpu", 0)))
            ram = min(100.0, float(s.get("ram", 0)))
            half = (cw - 12) // 2

            # CPU
            c.create_text(4, y3 + 5, text=f"CPU {cpu:.0f}%",
                          fill=C_TEXT3, font=FONT_TINY, anchor="w")
            c.create_rectangle(4, y3 + 14, 4 + half, y3 + 20,
                               fill=C_DIMMER, outline=C_DIM)
            fw = int(half * cpu / 100)
            if fw:
                c.create_rectangle(4, y3 + 14, 4 + fw, y3 + 20,
                                   fill=C_PRI, outline="")
            # RAM
            ram_lbl = f"RAM {s.get('ram_gb', 0):.1f}G"
            x2 = 4 + half + 6
            c.create_text(x2, y3 + 5, text=ram_lbl,
                          fill=C_TEXT3, font=FONT_TINY, anchor="w")
            c.create_rectangle(x2, y3 + 14, x2 + half, y3 + 20,
                               fill=C_DIMMER, outline=C_DIM)
            fw2 = int(half * ram / 100)
            if fw2:
                c.create_rectangle(x2, y3 + 14, x2 + fw2, y3 + 20,
                                   fill=C_PURPLE, outline="")

        # ── mic source strip ──────────────────────────────────────────────────
        if ch > y3 + 40:
            c.create_text(4, ch - 8, text=f"🎙 {s['mic_src']}",
                          fill=C_TEXT3, font=FONT_TINY, anchor="w")

    # ── Background system polling ─────────────────────────────────────────────

    def _poll_system(self):
        def _run():
            while True:
                try:
                    cpu = psutil.cpu_percent(interval=1)
                    vm  = psutil.virtual_memory()
                    with self._lock:
                        self._state["cpu"]    = cpu
                        self._state["ram"]    = vm.percent
                        self._state["ram_gb"] = vm.used / (1024 ** 3)
                except Exception:
                    pass
                time.sleep(2)

        threading.Thread(target=_run, daemon=True).start()

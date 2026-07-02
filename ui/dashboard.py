"""
J.A.R.V.I.S — MARK XXXV  |  dashboard.py
Main window orchestration.
  • Top bar    : logo | status | clock | weather
  • Left col   : Diagnostics + Vision panel
  • Centre     : Background canvas + OrbRenderer + VoiceVisualizer (60 fps)
  • Right col  : ChatPanel
  • Bottom bar : controls
Panels refresh at ~1 s intervals; orb + wave animate at 60 fps.
"""
import os
import math
import time
import json
import threading
import sys
from queue import Queue
from pathlib import Path
import tkinter as tk
from PIL import Image, ImageTk

from .theme import (
    ac, rrect,
    C_BG, C_PANEL, C_PANEL2, C_PANEL3,
    C_BORDER, C_BORDER_B,
    C_PRI, C_PRI3, C_ACC, C_ACC2,
    C_TEXT, C_TEXT2, C_TEXT3, C_GREEN, C_GREEN2, C_WHITE, C_MUTED,
    STATE_COL,
    FONT_TITLE, FONT_BODY, FONT_SMALL, FONT_LARGE, FONT_XLARGE,
    TOP_H, BOT_H, LEFT_W, RIGHT_W, MIN_W, MIN_H,
    SYSTEM_NAME, MODEL_BADGE, WEATHER_CITY,
)
from .orb_renderer    import OrbRenderer
from .voice_visualizer import VoiceVisualizer
from .chat_panel      import ChatPanel
from .diagnostics     import DiagnosticsPanel
from .vision_panel    import VisionPanel
from .weather_panel   import WeatherPanel, get_weather
from .boot_sequence   import BootSequence


def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR    = _get_base_dir()
CONFIG_DIR  = BASE_DIR / "config"
API_FILE    = CONFIG_DIR / "api_keys.json"


class JarvisUI:
    """
    Drop-in replacement for the original monolithic JarvisUI.
    Public API is fully backwards-compatible:
      .set_state(state), .write_log(text), .muted,
      .on_text_command, .wait_for_api_key(),
      .update_screen_thumbnail(pil_img)
    """

    # ── Init ──────────────────────────────────────────────────────────────────

    def __init__(self, face_path: str, size=None, boot_sequence: bool = True):
        self.root = tk.Tk()
        self.root.title(f"{SYSTEM_NAME} — {MODEL_BADGE}")
        self.root.resizable(True, True)

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        W  = min(sw, 1380)
        H  = min(sh, 880)
        self.root.geometry(f"{W}x{H}+{(sw-W)//2}+{(sh-H)//2}")
        self.root.configure(bg=C_BG)
        self.root.minsize(MIN_W, MIN_H)

        self.W = W
        self.H = H

        # Layout math
        mid_w    = W - LEFT_W - RIGHT_W
        self.FCX = LEFT_W + mid_w // 2
        self.FCY = TOP_H + (H - TOP_H - BOT_H) // 2 - 40
        FACE_SZ  = min(int((H - TOP_H - BOT_H) * 0.44), 390)
        self.FACE_SZ = FACE_SZ

        # Public state
        self.muted           = False
        self.on_text_command = None
        self._state          = "INITIALISING"
        self._speaking       = False
        self._screen_mode    = False
        self._session_start  = time.time()
        self._tick           = 0
        self._last_panel_refresh = 0.0
        self._api_key_ready  = False
        
        # Thread-safe UI update queue
        self._ui_queue = Queue(maxsize=100)

        # Sub-systems
        self._orb  = OrbRenderer(FACE_SZ)
        self._orb.load_face(face_path)

        # Background canvas (orb lives here — 60 fps)
        self.bg = tk.Canvas(self.root, width=W, height=H,
                            bg=C_BG, highlightthickness=0)
        self.bg.place(x=0, y=0)

        # Waveform
        wave_w  = min(mid_w - 40, 360)
        wave_y  = self.FCY + FACE_SZ // 2 + 52
        self._wave = VoiceVisualizer(self.root, width=wave_w, height=44)
        self._wave.canvas.place(
            x=LEFT_W + (mid_w - wave_w) // 2,
            y=wave_y,
        )

        # Left column
        self._diag   = DiagnosticsPanel(self.root)
        self._vision = VisionPanel(self.root)
        self._build_left_column()

        # Right column — chat
        self._chat = ChatPanel(self.root)
        self._build_right_column()

        # Bottom bar
        self._build_bottom_bar()

        # Hotkeys
        self.root.bind("<F4>",     lambda e: self._toggle_mute())
        self.root.bind("<Escape>", lambda e: self._toggle_mute())

        # Boot sequence overlay
        self._boot = None
        if boot_sequence:
            self._boot = BootSequence(self.root, W, H)
            self._boot.start(on_complete=self._on_boot_complete)
        else:
            self._on_boot_complete()

        self.root.protocol("WM_DELETE_WINDOW", lambda: os._exit(0))
        self._animate()

    # ── Boot callback ─────────────────────────────────────────────────────────

    def _on_boot_complete(self):
        if self._state == "INITIALISING":
            self.set_state("LISTENING")
        self.write_log(f"SYS: {SYSTEM_NAME} online.")

    # ── Left column ───────────────────────────────────────────────────────────

    def _build_left_column(self):
        pad  = 6
        y    = TOP_H + pad
        W    = LEFT_W - pad * 2

        # Diagnostics
        diag_h = 220
        self._diag.canvas.place(x=pad, y=y, width=W, height=diag_h)
        y += diag_h + pad

        # Vision panel (fills remaining left space above bottom bar)
        vis_h = self.H - BOT_H - y - pad
        self._vision.place(x=pad, y=y, width=W, height=max(vis_h, 100))

    # ── Right column ──────────────────────────────────────────────────────────

    def _build_right_column(self):
        pad    = 6
        rx     = self.W - RIGHT_W + pad
        body_h = self.H - TOP_H - BOT_H - pad * 2

        self._chat.on_text_command = self._on_text_cmd
        self._chat.place(x=rx, y=TOP_H + pad,
                         width=RIGHT_W - pad * 2, height=body_h)

    # ── Bottom bar ────────────────────────────────────────────────────────────

    def _build_bottom_bar(self):
        W, H = self.W, self.H
        bar  = tk.Frame(self.root, bg=C_PANEL2, height=BOT_H)
        bar.place(x=0, y=H - BOT_H, width=W, height=BOT_H)
        tk.Frame(bar, bg=C_BORDER_B, height=1).pack(fill="x", side="top")

        btn_f = tk.Frame(bar, bg=C_PANEL2)
        btn_f.pack(expand=True)

        def _btn(parent, icon, label, cmd, hover=C_PRI):
            f  = tk.Frame(parent, bg=C_PANEL2, cursor="hand2")
            f.pack(side="left", padx=26, pady=4)
            cv = tk.Canvas(f, width=34, height=34, bg=C_PANEL2,
                           highlightthickness=0, cursor="hand2")
            cv.pack()
            cv.create_oval(2, 2, 32, 32, fill=C_PANEL3, outline=C_BORDER_B,
                           tags="circle")
            cv.create_text(17, 17, text=icon, fill=C_TEXT2,
                           font=("Consolas", 15), tags="icon")
            tk.Label(f, text=label, fg=C_TEXT3, bg=C_PANEL2,
                     font=("Consolas", 6)).pack()

            def _ripple(e):
                cmd()
                rip = cv.create_oval(8, 8, 26, 26, outline=hover, width=2)
                _fade_ripple(cv, rip, 1)

            def _fade_ripple(c, item, step):
                if step > 6:
                    try:
                        c.delete(item)
                    except Exception:
                        pass
                    return
                a = max(0, int(180 - step * 30))
                try:
                    c.itemconfig(item, outline=ac(
                        int(hover[1:3], 16) if len(hover) == 7 else 0,
                        int(hover[3:5], 16) if len(hover) == 7 else 212,
                        int(hover[5:7], 16) if len(hover) == 7 else 255, a))
                except Exception:
                    pass
                c.after(40, _fade_ripple, c, item, step + 1)

            for w in (f, cv):
                w.bind("<Button-1>", _ripple)
                w.bind("<Enter>",    lambda e, v=cv: v.itemconfig("icon", fill=hover))
                w.bind("<Leave>",    lambda e, v=cv: v.itemconfig("icon", fill=C_TEXT2))
            return cv

        _btn(btn_f, "🖥", "Screen", self._toggle_screen_mode, C_PRI)
        _btn(btn_f, "🎙", "Mic",    self._toggle_mute,        C_GREEN)
        _btn(btn_f, "⊘",  "Mute",   self._toggle_mute,        C_MUTED)

        tk.Label(bar, text="F4 = Toggle Mute", fg=C_TEXT3,
                 bg=C_PANEL2, font=("Consolas", 6)).pack(side="right", padx=14)

    # ── Animation loop ────────────────────────────────────────────────────────

    def _animate(self):
        # ── Process UI queue (thread-safe updates from other threads) ────────
        try:
            while True:
                operation = self._ui_queue.get_nowait()
                op_type = operation[0]
                if op_type == "set_state":
                    self._do_set_state(operation[1])
                elif op_type == "write_log":
                    self._do_write_log(operation[1])
                elif op_type == "update_thumbnail":
                    self._do_update_thumbnail(operation[1])
        except:
            pass  # Queue is empty
        
        self._tick += 1
        t   = self._tick
        now = time.time()

        # ── 60 fps: orb + waveform ────────────────────────────────────────────
        self._orb.update(self._state, self.muted, self._speaking)
        self._wave.set_state(self._state, self.muted)
        self._wave.tick()

        self._draw_background()

        # ── 1 s: panels ───────────────────────────────────────────────────────
        if now - self._last_panel_refresh >= 1.0:
            self._last_panel_refresh = now
            self._diag.redraw()
            self._vision.tick()

        # Schedule next frame
        self.root.after(16, self._animate)

    # ── Background canvas draw ────────────────────────────────────────────────

    def _draw_background(self):
        c    = self.bg
        W, H = self.W, self.H
        FCX  = self.FCX
        FCY  = self.FCY
        FW   = self.FACE_SZ
        t    = self._tick
        c.delete("all")

        c.create_rectangle(0, 0, W, H, fill=C_BG, outline="")

        # dot grid — converges toward orb in THINKING mode
        think_conv = self._orb.thinking_conv
        for gx in range(LEFT_W, W - RIGHT_W, 36):
            for gy in range(TOP_H, H - BOT_H, 36):
                dist = math.sqrt((gx - FCX)**2 + (gy - FCY)**2)
                # convergence shifts dots slightly inward
                if think_conv > 0.01:
                    dx   = (FCX - gx) * think_conv * 0.08
                    dy   = (FCY - gy) * think_conv * 0.08
                    gx2  = gx + int(dx)
                    gy2  = gy + int(dy)
                else:
                    gx2, gy2 = gx, gy

                fade = max(0.0, 1.0 - dist / (W * 0.42))
                if self._speaking:
                    import random, math as _m
                    fade += 0.04 * _m.sin(t * 0.07 + dist * 0.012)
                ga  = int(max(0, min(1, fade)) * 24)
                col = f"#{ga:02x}{ga*2:02x}{ga*3:02x}"
                c.create_rectangle(gx2, gy2, gx2+1, gy2+1, fill=col, outline="")

        # column dividers
        c.create_line(LEFT_W,     TOP_H, LEFT_W,     H - BOT_H, fill=C_BORDER, width=1)
        c.create_line(W-RIGHT_W,  TOP_H, W-RIGHT_W,  H - BOT_H, fill=C_BORDER, width=1)

        # orb
        self._orb.draw(c, FCX, FCY, self._state,
                       self.muted, self._speaking, self._screen_mode)

        # top bar
        self._draw_topbar(c, W)

    def _draw_topbar(self, c, W):
        TH = TOP_H
        c.create_rectangle(0, 0, W, TH, fill=C_PANEL, outline="")
        c.create_line(0, TH, W, TH, fill=C_BORDER_B, width=1)

        # logo
        c.create_text(14, TH//2, text=SYSTEM_NAME,
                      fill=C_PRI, font=("Consolas", 14, "bold"), anchor="w")
        c.create_text(14 + len(SYSTEM_NAME)*9 + 4, TH//2,
                      text=MODEL_BADGE, fill=C_PRI3,
                      font=("Consolas", 8), anchor="w")

        # online pill
        st_col = STATE_COL.get(self._state, C_PRI)
        rrect(c, 150, TH//2 - 10, 218, TH//2 + 10, r=8,
              fill="#001a08" if not self.muted else "#1a0008",
              outline=st_col)
        dot   = "◉" if not self.muted else "⊘"
        label = self._state if not self.muted else "MUTED"
        c.create_text(184, TH//2, text=f"{dot} {label}",
                      fill=st_col, font=("Consolas", 7, "bold"))

        # clock centre
        c.create_text(W//2, TH//2,
                      text=f"⏱  {time.strftime('%I:%M:%S %p')}   |   {time.strftime('%B %d, %Y')}",
                      fill=C_WHITE, font=("Consolas", 11, "bold"))

        # weather top-right
        temp, _, _, _, _, icon = get_weather()
        wstr = f"🌡 {temp}°C   {WEATHER_CITY}"
        c.create_text(W - 140, TH//2, text=wstr,
                      fill=C_TEXT2, font=("Consolas", 9), anchor="w")

    # ── State management ──────────────────────────────────────────────────────

    def set_state(self, state: str):
        """Thread-safe state setter — queues the update."""
        try:
            self._ui_queue.put_nowait(("set_state", state))
        except Exception:
            pass  # Queue full, skip

    def _do_set_state(self, state: str):
        """Actually update state on main thread."""
        self._state = state
        if state == "MUTED":
            self._speaking = False
            self.muted     = True
        elif state == "SPEAKING":
            self._speaking = True
        elif state == "LISTENING":
            self._speaking = False
        else:
            self._speaking = False
        # propagate to diagnostics
        try:
            self._diag.set_metric("api_status",
                                  "OFFLINE" if state == "MUTED" else "ONLINE")
        except Exception:
            pass

    def start_speaking(self): self.set_state("SPEAKING")
    def stop_speaking(self):
        if not self.muted:
            self.set_state("LISTENING")

    # ── Log forwarding ────────────────────────────────────────────────────────

    def write_log(self, text: str):
        """Thread-safe log writer — queues the update."""
        try:
            self._ui_queue.put_nowait(("write_log", text))
        except Exception:
            pass  # Queue full, skip

    def _do_write_log(self, text: str):
        """Actually write log on main thread."""
        tl = text.lower()
        if tl.startswith("you:"):
            self._do_set_state("PROCESSING")
        elif tl.startswith("jarvis:") or tl.startswith("ai:"):
            self._do_set_state("SPEAKING")
        try:
            self._chat.write_log(text)
        except Exception:
            pass

        # also show system messages as toast
        if not (tl.startswith("you:") or tl.startswith("jarvis:")
                or tl.startswith("ai:")):
            try:
                self._chat.show_toast(text[:80])
            except Exception:
                pass

    # ── Screen thumbnail ──────────────────────────────────────────────────────

    def update_screen_thumbnail(self, pil_img):
        """Thread-safe thumbnail updater — queues the update."""
        try:
            self._ui_queue.put_nowait(("update_thumbnail", pil_img))
        except Exception:
            pass  # Queue full, skip

    def _do_update_thumbnail(self, pil_img):
        """Actually update thumbnail on main thread."""
        try:
            self._vision.set_image(pil_img)
        except Exception:
            pass

    # ── Control actions ───────────────────────────────────────────────────────

    def _toggle_mute(self):
        self.muted = not self.muted
        if self.muted:
            self.set_state("MUTED")
            self.write_log("SYS: Microphone muted.")
        else:
            self.muted = False
            self.set_state("LISTENING")
            self.write_log("SYS: Microphone active.")

    def _toggle_screen_mode(self):
        self._screen_mode = not self._screen_mode
        msg = "Screen mode active." if self._screen_mode else "Screen mode off."
        self.write_log(f"SYS: {msg}")
        if self._screen_mode:
            self._vision._set_mode("SCREEN")
        else:
            self._vision.clear_image()

    def _on_text_cmd(self, text: str):
        if self.on_text_command:
            threading.Thread(
                target=self.on_text_command, args=(text,), daemon=True
            ).start()

    # ── API key gate ──────────────────────────────────────────────────────────

    def wait_for_api_key(self):
        # Skip API key setup UI - just mark as ready
        # User can update API key manually in config/api_keys.json
        self._api_key_ready = True

    def _show_setup_ui(self):
        ov = tk.Frame(self.root, bg=C_PANEL2,
                      highlightbackground=C_PRI, highlightthickness=1)
        ov.place(relx=0.5, rely=0.5, anchor="center")

        tk.Label(ov, text="◈  INITIALISATION REQUIRED",
                 fg=C_PRI, bg=C_PANEL2,
                 font=("Consolas", 13, "bold")).pack(pady=(18, 4))
        tk.Label(ov,
                 text="Enter your Gemini API key to boot J.A.R.V.I.S.",
                 fg=C_PRI3, bg=C_PANEL2, font=FONT_BODY).pack(pady=(0, 10))
        tk.Label(ov, text="GEMINI API KEY", fg=C_TEXT3, bg=C_PANEL2,
                 font=FONT_SMALL).pack(pady=(8, 2))

        self._gemini_entry = tk.Entry(
            ov, width=52, fg=C_TEXT, bg=C_BG,
            insertbackground=C_TEXT, bd=0, font=FONT_BODY, show="*",
            highlightthickness=1, highlightbackground=C_BORDER,
            highlightcolor=C_PRI,
        )
        self._gemini_entry.pack(pady=(0, 4), padx=16)

        tk.Button(
            ov, text="▸  INITIALISE SYSTEMS",
            command=lambda: self._save_api_keys(ov),
            bg=C_BORDER, fg=C_PRI,
            activebackground=C_BORDER_B, activeforeground=C_WHITE,
            font=FONT_TITLE, bd=0, pady=8, cursor="hand2",
        ).pack(pady=14)

    def _save_api_keys(self, frame):
        gemini = self._gemini_entry.get().strip()
        if not gemini:
            return
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(API_FILE, "w", encoding="utf-8") as f:
            json.dump({"gemini_api_key": gemini}, f, indent=4)
        frame.destroy()
        self._api_key_ready = True
        self.set_state("LISTENING")
        self.write_log("SYS: Systems initialised. JARVIS online.")

"""
J.A.R.V.I.S — MARK XXXV  |  orb_renderer.py
Center orb: glow halo, rings, pulse waves, scan arcs, face/core.
Renders at 60 FPS on the shared background canvas.
"""
import math
import random
import time
from PIL import Image, ImageTk, ImageDraw

from .theme import (
    ac, rrect,
    C_BG, C_PANEL3, C_BORDER, C_DIM, C_DIMMER,
    C_PRI, C_PRI3, C_ACC, C_ACC2, C_TEXT2, C_GREEN2, C_MUTED,
    STATE_COL, SYSTEM_NAME, FONT_TITLE, FONT_SMALL, FONT_XLARGE,
)


class OrbRenderer:
    """
    Manages all animated orb state and draws onto a passed-in canvas.
    Call .tick(canvas, FCX, FCY, FW, state, muted) once per frame.
    """

    # Max lines ~ 270 (within 300 cap)

    def __init__(self, face_sz: int):
        self.face_sz   = face_sz
        FW             = face_sz

        # animation state
        self.scale         = 1.0
        self.target_scale  = 1.0
        self.halo_a        = 60.0
        self.target_halo   = 60.0
        self.last_t        = time.time()
        self.scan_angle    = 0.0
        self.scan2_angle   = 180.0
        self.rings_spin    = [0.0, 120.0, 240.0]
        self.pulse_r       = [0.0, FW * 0.26, FW * 0.52]
        self.status_blink  = True
        self._blink_tick   = 0
        self.thinking_conv = 0.0   # 0..1 convergence factor for thinking mode

        # face image
        self._face_pil         = None
        self._has_face         = False
        self._face_scale_cache = None  # (scale_val, PhotoImage)

    # ── Public API ────────────────────────────────────────────────────────────

    def load_face(self, path: str) -> bool:
        FW = self.face_sz
        try:
            img  = Image.open(path).convert("RGBA").resize((FW, FW), Image.LANCZOS)
            mask = Image.new("L", (FW, FW), 0)
            ImageDraw.Draw(mask).ellipse((2, 2, FW-2, FW-2), fill=255)
            img.putalpha(mask)
            self._face_pil = img
            self._has_face = True
            return True
        except Exception:
            self._has_face = False
            return False

    def update(self, state: str, muted: bool, speaking: bool):
        """Advance physics each frame."""
        now = time.time()
        dt  = now - self.last_t

        threshold = 0.12 if speaking else 0.50
        if dt > threshold:
            if speaking:
                self.target_scale = random.uniform(1.05, 1.12)
                self.target_halo  = random.uniform(155, 200)
            elif muted:
                self.target_scale = random.uniform(0.997, 1.003)
                self.target_halo  = random.uniform(18, 32)
            elif state == "THINKING":
                self.target_scale = random.uniform(1.003, 1.009)
                self.target_halo  = random.uniform(90, 120)
            elif state == "PROCESSING":
                self.target_scale = random.uniform(1.007, 1.014)
                self.target_halo  = random.uniform(110, 145)
            else:
                self.target_scale = random.uniform(1.001, 1.007)
                self.target_halo  = random.uniform(50, 70)
            self.last_t = now

        sp = 0.34 if speaking else 0.16
        self.scale  += (self.target_scale - self.scale)  * sp
        self.halo_a += (self.target_halo  - self.halo_a) * sp

        # thinking mode: ring speeds reverse, convergence rises
        if state == "THINKING":
            spds = [-0.4, 0.28, -0.68]
            self.thinking_conv = min(1.0, self.thinking_conv + 0.02)
        elif speaking:
            spds = [1.6, -1.1, 2.4]
            self.thinking_conv = max(0.0, self.thinking_conv - 0.05)
        else:
            spds = [0.55, -0.35, 0.92]
            self.thinking_conv = max(0.0, self.thinking_conv - 0.03)

        for i, spd in enumerate(spds):
            self.rings_spin[i] = (self.rings_spin[i] + spd) % 360

        scan_spd = (3.2 if speaking else 1.5) * (-1 if state == "THINKING" else 1)
        self.scan_angle  = (self.scan_angle  + scan_spd)           % 360
        self.scan2_angle = (self.scan2_angle + (-scan_spd * 0.65)) % 360

        pspd  = 3.8 if speaking else 1.8
        limit = self.face_sz * 0.82
        new_p = [r + pspd for r in self.pulse_r if r + pspd < limit]
        spawn_prob = 0.09 if speaking else (0.05 if state == "THINKING" else 0.024)
        if len(new_p) < 4 and random.random() < spawn_prob:
            new_p.append(0.0)
        self.pulse_r = new_p

        self._blink_tick += 1
        if self._blink_tick % 36 == 0:
            self.status_blink = not self.status_blink

    def draw(self, canvas, FCX: int, FCY: int, state: str,
             muted: bool, speaking: bool, screen_mode: bool):
        """Draw all orb elements onto canvas."""
        FW = self.face_sz
        ha = self.halo_a

        # ── glow halo (layered concentric ovals) ──────────────────────────────
        halo_steps = range(int(FW * 0.72), int(FW * 0.32), -16)
        for r in halo_steps:
            frac = 1.0 - (r - FW*0.32) / (FW * 0.40)
            ga   = max(0, min(255, int(ha * 0.09 * frac)))
            if muted:
                col = ac(220, 20, 50, ga)
            elif state == "THINKING":
                col = ac(255, 185, 0, ga)
            else:
                col = ac(0, 212, 255, ga)
            canvas.create_oval(FCX-r, FCY-r, FCX+r, FCY+r,
                               outline=col, width=2)

        # ── shadow bloom under orb ────────────────────────────────────────────
        bloom_r = int(FW * 0.36 * self.scale)
        bloom_a = int(ha * 0.55)
        if muted:
            bloom_col = ac(200, 10, 40, bloom_a)
        elif state == "THINKING":
            bloom_col = ac(220, 140, 0, bloom_a)
        else:
            bloom_col = ac(0, 180, 255, bloom_a)
        canvas.create_oval(FCX - bloom_r, FCY - bloom_r + 12,
                           FCX + bloom_r, FCY + bloom_r + 12,
                           fill=bloom_col, outline="")

        # ── pulse rings ───────────────────────────────────────────────────────
        for pr in self.pulse_r:
            pa  = max(0, int(240 * (1.0 - pr / (FW * 0.82))))
            r   = int(pr)
            if muted:
                col = ac(255, 30, 80,  pa // 3)
            elif state == "THINKING":
                col = ac(255, 180, 0,  pa)
            else:
                col = ac(0,   212, 255, pa)
            canvas.create_oval(FCX-r, FCY-r, FCX+r, FCY+r,
                               outline=col, width=2)

        # ── spinning ring arcs ────────────────────────────────────────────────
        ring_defs = [(0.56, 3, 120, 68), (0.46, 2, 84, 52), (0.37, 1, 62, 42)]
        for idx, (r_frac, w_r, arc_l, gap) in enumerate(ring_defs):
            ring_r = int(FW * r_frac)
            base   = self.rings_spin[idx]
            a_val  = max(0, min(255, int(ha * (1.0 - idx * 0.16))))
            if muted:
                col = ac(255, 30, 80,  a_val)
            elif state == "THINKING":
                col = ac(255, 190, 0,  a_val)
            else:
                col = ac(0,   212, 255, a_val)
            step = arc_l + gap
            for s in range(360 // step + 1):
                start = (base + s * step) % 360
                canvas.create_arc(FCX-ring_r, FCY-ring_r,
                                  FCX+ring_r, FCY+ring_r,
                                  start=start, extent=arc_l,
                                  outline=col, width=w_r, style="arc")

        # ── scan arcs ─────────────────────────────────────────────────────────
        sr      = int(FW * 0.58)
        scan_a  = min(255, int(ha * 1.5))
        arc_ext = 80 if speaking else 50
        if muted:
            sc_col  = ac(255, 30, 80, scan_a)
            sc_col2 = ac(255, 80, 0,  scan_a // 2)
        elif state == "THINKING":
            sc_col  = ac(255, 200, 0, scan_a)
            sc_col2 = ac(255, 100, 0, scan_a // 2)
        else:
            sc_col  = ac(0, 212, 255, scan_a)
            sc_col2 = ac(255, 110, 0,  scan_a // 2)

        canvas.create_arc(FCX-sr, FCY-sr, FCX+sr, FCY+sr,
                          start=self.scan_angle, extent=arc_ext,
                          outline=sc_col, width=3, style="arc")
        canvas.create_arc(FCX-sr, FCY-sr, FCX+sr, FCY+sr,
                          start=self.scan2_angle, extent=arc_ext,
                          outline=sc_col2, width=2, style="arc")

        # ── tick marks ────────────────────────────────────────────────────────
        import math
        t_out = int(FW * 0.58); t_in = int(FW * 0.565)
        a_mk  = ac(0, 212, 255, 100)
        for deg in range(0, 360, 10):
            rad = math.radians(deg)
            inn = t_in if deg % 30 == 0 else t_in + 6
            canvas.create_line(
                FCX + t_out * math.cos(rad), FCY - t_out * math.sin(rad),
                FCX + inn   * math.cos(rad), FCY - inn   * math.sin(rad),
                fill=a_mk, width=1)

        # ── corner brackets ───────────────────────────────────────────────────
        blen = 20
        bc   = ac(0, 212, 255, 190)
        hl = FCX - FW // 2; hr = FCX + FW // 2
        ht = FCY - FW // 2; hb = FCY + FW // 2
        for bx, by, sdx, sdy in [(hl,ht,1,1),(hr,ht,-1,1),
                                   (hl,hb,1,-1),(hr,hb,-1,-1)]:
            canvas.create_line(bx, by, bx+sdx*blen, by,          fill=bc, width=2)
            canvas.create_line(bx, by, bx,           by+sdy*blen, fill=bc, width=2)

        # ── face / orb core ───────────────────────────────────────────────────
        if self._has_face:
            fw = int(FW * self.scale)
            if (self._face_scale_cache is None or
                    abs(self._face_scale_cache[0] - self.scale) > 0.004):
                scaled = self._face_pil.resize((fw, fw), Image.BILINEAR)
                tk_img = ImageTk.PhotoImage(scaled)
                self._face_scale_cache = (self.scale, tk_img)
            canvas.create_image(FCX, FCY, image=self._face_scale_cache[1])
        else:
            self._draw_core(canvas, FCX, FCY, FW, state, muted)

        # ── name + status pill ────────────────────────────────────────────────
        ny = FCY + FW // 2 + 22
        canvas.create_text(FCX, ny, text=SYSTEM_NAME,
                           fill=C_TEXT2, font=FONT_XLARGE)

        col  = STATE_COL.get(state, C_PRI)
        stat = self._status_label(state, muted, speaking)
        sy   = ny + 24
        tw   = len(stat) * 7 + 28
        rrect(canvas, FCX-tw//2, sy-11, FCX+tw//2, sy+11, r=7,
              fill=C_PANEL3, outline=col)
        canvas.create_text(FCX, sy, text=stat, fill=col, font=FONT_TITLE)

        if screen_mode:
            bady = sy + 26
            rrect(canvas, FCX-76, bady-10, FCX+76, bady+10, r=5,
                  fill="#001a08", outline=C_GREEN2)
            canvas.create_text(FCX, bady, text="● Screen mode active",
                                fill="#00ff88", font=FONT_SMALL)

    # ── Private helpers ───────────────────────────────────────────────────────

    def _draw_core(self, canvas, FCX, FCY, FW, state, muted):
        import math
        orb_r = int(FW * 0.30 * self.scale)
        if muted:
            oc = (255, 30, 80)
        elif state == "THINKING":
            oc = (180, 100, 0)
        else:
            oc = (0, 65, 125)

        for i in range(8, 0, -1):
            r2   = int(orb_r * i / 8)
            frac = i / 8
            ga   = max(0, min(255, int(self.halo_a * 1.2 * frac)))
            canvas.create_oval(FCX-r2, FCY-r2, FCX+r2, FCY+r2,
                               fill=ac(int(oc[0]*frac), int(oc[1]*frac),
                                       int(oc[2]*frac), ga),
                               outline="")
        canvas.create_text(FCX, FCY, text=SYSTEM_NAME,
                           fill=ac(0, 212, 255,
                                   min(255, int(self.halo_a * 2))),
                           font=FONT_TITLE)

    def _status_label(self, state, muted, speaking) -> str:
        if muted:
            return "⊘  MUTED"
        if speaking:
            return "◉  SPEAKING"
        sym_map = {
            "THINKING":   ("◈", "◇"),
            "PROCESSING": ("▷", "▶"),
            "LISTENING":  ("●", "○"),
        }
        if state in sym_map:
            s = sym_map[state][0 if self.status_blink else 1]
            return f"{s}  {state}"
        return f"●  {state}"

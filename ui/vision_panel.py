"""
J.A.R.V.I.S — MARK XXXV  |  vision_panel.py
Jarvis Vision panel: screen share / webcam / OCR / detection overlays.
Supports mode switching and bounding box overlays for future ML results.
"""
import time
import tkinter as tk
from PIL import Image, ImageTk

from .theme import (
    C_PANEL2, C_PANEL3, C_BORDER, C_BORDER_B, C_DIM,
    C_PRI, C_PRI3, C_ACC, C_ACC2, C_GREEN, C_GREEN2, C_RED,
    C_TEXT2, C_TEXT3, C_WHITE,
    FONT_TITLE, FONT_SMALL, FONT_TINY,
)

MODES = ["SCREEN", "CAMERA", "OCR", "DETECT", "CODE", "PDF"]


class VisionPanel:
    """
    Vision preview panel with mode switcher + overlay support.
    Update feed:  set_image(pil_img)
    Add overlays: add_box(x, y, w, h, label)  / clear_boxes()
    """

    def __init__(self, parent):
        self._parent   = parent
        self._mode     = "SCREEN"
        self._img_tk   = None
        self._img_pil  = None
        self._boxes    = []        # list of (x,y,w,h,label) in image coords
        self._tick     = 0
        self._scan_y   = 0.0      # OCR scan line animation

        self.frame = tk.Frame(parent, bg=C_BORDER_B, bd=0)
        self._build()

    # ── Layout ────────────────────────────────────────────────────────────────

    def place(self, **kw):
        self.frame.place(**kw)

    def pack(self, **kw):
        self.frame.pack(**kw)

    def _build(self):
        f = self.frame

        # header with mode switcher
        hdr = tk.Frame(f, bg=C_PANEL3, height=26)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)

        tk.Label(hdr, text="  ◈ JARVIS VISION",
                 fg=C_PRI, bg=C_PANEL3, font=FONT_TINY).pack(side="left")

        self._mode_var = tk.StringVar(value=self._mode)
        for m in MODES:
            btn = tk.Button(
                hdr, text=m, fg=C_TEXT3, bg=C_PANEL3,
                activeforeground=C_PRI, activebackground=C_PANEL3,
                font=FONT_TINY, bd=0, cursor="hand2",
                command=lambda x=m: self._set_mode(x),
                padx=3,
            )
            btn.pack(side="right", padx=1, pady=3)

        # main canvas
        self.canvas = tk.Canvas(f, bg="#020c12", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self._refresh())

        # status bar
        self._status_bar = tk.Frame(f, bg=C_PANEL3, height=18)
        self._status_bar.pack(fill="x", side="bottom")
        self._status_bar.pack_propagate(False)
        self._status_lbl = tk.Label(
            self._status_bar, text="  ● No feed",
            fg=C_TEXT3, bg=C_PANEL3, font=FONT_TINY,
        )
        self._status_lbl.pack(side="left")
        self._mode_lbl = tk.Label(
            self._status_bar, text=f"{self._mode}  ",
            fg=C_PRI, bg=C_PANEL3, font=FONT_TINY,
        )
        self._mode_lbl.pack(side="right")

    # ── Public API ────────────────────────────────────────────────────────────

    def set_image(self, pil_img: Image.Image):
        """Update the display with a new PIL image."""
        self._img_pil = pil_img
        self._refresh()
        active = "screen" if self._mode == "SCREEN" else "camera"
        self._status_lbl.config(
            text=f"  ● {active} active — {pil_img.width}×{pil_img.height}",
            fg=C_GREEN,
        )

    def clear_image(self):
        self._img_pil = None
        self._img_tk  = None
        self._refresh()
        self._status_lbl.config(text="  ● No feed", fg=C_TEXT3)

    def add_box(self, x: int, y: int, w: int, h: int,
                label: str = "", color: str = C_ACC):
        """Add a detection overlay box (image coordinates)."""
        self._boxes.append((x, y, w, h, label, color))
        self._refresh()

    def clear_boxes(self):
        self._boxes.clear()
        self._refresh()

    def tick(self):
        """Call from animation loop for scan-line animation."""
        self._tick += 1
        if self._mode in ("OCR", "CODE", "PDF") and self._img_pil:
            self._scan_y = (self._scan_y + 1.2) % (self.canvas.winfo_height() or 100)
            self._draw_overlays()

    def _set_mode(self, mode: str):
        self._mode = mode
        self._mode_lbl.config(text=f"{mode}  ")
        self._scan_y = 0.0
        self.clear_boxes()
        self._refresh()

    # ── Drawing ───────────────────────────────────────────────────────────────

    def _refresh(self):
        c  = self.canvas
        cw = c.winfo_width()
        ch = c.winfo_height()
        if cw < 4 or ch < 4:
            return
        c.delete("all")

        if self._img_pil:
            thumb = self._img_pil.copy()
            thumb.thumbnail((cw, ch), Image.BILINEAR)
            self._img_tk = ImageTk.PhotoImage(thumb)
            ox = (cw - thumb.width)  // 2
            oy = (ch - thumb.height) // 2
            c.create_image(ox, oy, image=self._img_tk, anchor="nw")
            self._draw_overlays()
        else:
            self._draw_placeholder(c, cw, ch)

    def _draw_placeholder(self, c, cw, ch):
        # grid lines
        for x in range(0, cw, 24):
            c.create_line(x, 0, x, ch, fill="#030e18", width=1)
        for y in range(0, ch, 24):
            c.create_line(0, y, cw, y, fill="#030e18", width=1)

        # center icon + mode
        icon_map = {
            "SCREEN": "🖥", "CAMERA": "📷", "OCR": "🔍",
            "DETECT": "🎯", "CODE": "⌨", "PDF": "📄",
        }
        icon = icon_map.get(self._mode, "👁")
        c.create_text(cw//2, ch//2 - 14, text=icon,
                      fill=C_TEXT3, font=("Consolas", 20))
        c.create_text(cw//2, ch//2 + 8, text=f"JARVIS VISION — {self._mode}",
                      fill=C_TEXT3, font=FONT_TINY)

        # corner brackets
        bl = 12; bc = C_PRI3
        for px, py, sx, sy in [(0,0,1,1),(cw,0,-1,1),(0,ch,1,-1),(cw,ch,-1,-1)]:
            c.create_line(px, py, px+sx*bl, py, fill=bc, width=1)
            c.create_line(px, py, px, py+sy*bl, fill=bc, width=1)

    def _draw_overlays(self):
        """Draw bounding boxes and scan lines over the image."""
        c  = self.canvas
        cw = c.winfo_width()
        ch = c.winfo_height()

        # scan line for OCR / Code / PDF modes
        if self._mode in ("OCR", "CODE", "PDF"):
            sy = int(self._scan_y)
            c.create_line(0, sy, cw, sy, fill=C_PRI, width=1)
            # glow
            for off in (1, 2):
                alpha = 60 - off * 25
                from .theme import ac
                c.create_line(0, sy + off, cw, sy + off,
                              fill=ac(0, 212, 255, alpha), width=1)

        # bounding boxes
        if not self._img_pil or not self._boxes:
            return
        # scale box coords to canvas coords
        iw, ih   = self._img_pil.size
        thumb_w  = min(cw, int(iw * min(cw/iw, ch/ih)))
        thumb_h  = min(ch, int(ih * min(cw/iw, ch/ih)))
        ox = (cw - thumb_w) // 2
        oy = (ch - thumb_h) // 2
        sx = thumb_w / iw if iw else 1
        sy_scale = thumb_h / ih if ih else 1

        for (bx, by, bw, bh, lbl, col) in self._boxes:
            x1 = ox + int(bx * sx)
            y1 = oy + int(by * sy_scale)
            x2 = ox + int((bx + bw) * sx)
            y2 = oy + int((by + bh) * sy_scale)
            c.create_rectangle(x1, y1, x2, y2,
                               outline=col, width=2)
            if lbl:
                c.create_rectangle(x1, y1 - 14, x1 + len(lbl)*6 + 6, y1,
                                   fill=col, outline="")
                c.create_text(x1 + 3, y1 - 7, text=lbl,
                              fill="#000000", font=FONT_TINY, anchor="w")

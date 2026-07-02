"""
J.A.R.V.I.S — MARK XXXV  |  chat_panel.py
Bubble-based scrollable chat interface.
  • User messages: right-aligned, neon cyan border
  • Jarvis messages: left-aligned, amber-tinted
  • Typing effect for Jarvis responses
  • Bounded to MAX_MESSAGES to prevent memory growth
  • Toast notifications for system events
"""
import os
import time
import threading
from collections import deque
from pathlib import Path
import tkinter as tk

from .theme import (
    C_BG, C_PANEL, C_PANEL2, C_PANEL3, C_BORDER, C_BORDER_B,
    C_PRI, C_PRI3, C_ACC2, C_DIM, C_DIMMER,
    C_TEXT, C_TEXT2, C_TEXT3, C_WHITE, C_RED, C_MUTED,
    FONT_TITLE, FONT_BODY, FONT_SMALL, FONT_TINY,
    SYSTEM_NAME,
)

MAX_MESSAGES   = 300
TYPING_DELAY   = 7    # ms per character


class ChatPanel:
    """
    Full chat panel widget.
    Call  .place(x, y, width, height)  to position.
    Public API:  write_log(text),  clear(),  save(path)
    Callbacks:   on_text_command(text)
    """

    def __init__(self, parent):
        self.parent          = parent
        self.on_text_command = None
        self._msg_count      = 0
        self._typing_queue   = deque()
        self._is_typing      = False
        self._on_state_change = None   # set by dashboard

        self.frame = tk.Frame(parent, bg=C_BORDER_B, bd=0)
        self._build()

    # ── Layout ────────────────────────────────────────────────────────────────

    def place(self, **kw):
        self.frame.place(**kw)

    def _build(self):
        f = self.frame

        # ── header ────────────────────────────────────────────────────────────
        hdr = tk.Frame(f, bg=C_PANEL3, height=30)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)
        tk.Label(hdr, text=f"  ◈  {SYSTEM_NAME} INTERFACE",
                 fg=C_WHITE, bg=C_PANEL3, font=FONT_TITLE).pack(side="left")
        tk.Button(hdr, text="⊡ Save", fg=C_TEXT2, bg=C_PANEL2,
                  activeforeground=C_PRI, activebackground=C_PANEL3,
                  font=FONT_TINY, bd=0, cursor="hand2",
                  command=self._save_log, padx=4).pack(side="right", padx=2, pady=4)
        tk.Button(hdr, text="✕ Clear", fg=C_TEXT2, bg=C_PANEL2,
                  activeforeground=C_MUTED, activebackground=C_PANEL3,
                  font=FONT_TINY, bd=0, cursor="hand2",
                  command=self.clear, padx=4).pack(side="right", padx=2, pady=4)

        # ── scrollable bubble area ────────────────────────────────────────────
        scroll_frame = tk.Frame(f, bg=C_PANEL2)
        scroll_frame.pack(fill="both", expand=True)

        self._sb = tk.Scrollbar(scroll_frame, orient="vertical", width=4,
                                bg=C_PRI3, troughcolor=C_PANEL2)
        self._canvas = tk.Canvas(
            scroll_frame, bg=C_PANEL2, highlightthickness=0,
            yscrollcommand=self._sb.set,
        )
        self._sb.config(command=self._canvas.yview)
        self._sb.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)

        # inner frame that holds message rows
        self._inner = tk.Frame(self._canvas, bg=C_PANEL2)
        self._win_id = self._canvas.create_window(
            0, 0, anchor="nw", window=self._inner)

        self._inner.bind("<Configure>", self._on_inner_resize)
        self._canvas.bind("<Configure>", self._on_canvas_resize)
        self._canvas.bind("<MouseWheel>", self._on_scroll)
        self._canvas.bind("<Button-4>",   self._on_scroll)
        self._canvas.bind("<Button-5>",   self._on_scroll)

        # toast overlay
        self._toast_lbl = tk.Label(
            f, text="", fg=C_ACC2, bg=C_PANEL3,
            font=FONT_SMALL, padx=8, pady=3,
            highlightthickness=1, highlightbackground=C_BORDER_B,
        )

        # ── input row ─────────────────────────────────────────────────────────
        inp_row = tk.Frame(f, bg=C_PANEL3, height=42)
        inp_row.pack(fill="x", side="bottom")
        inp_row.pack_propagate(False)

        self._input_var = tk.StringVar()
        self._entry = tk.Entry(
            inp_row, textvariable=self._input_var,
            fg=C_TEXT3, bg=C_PANEL2, insertbackground=C_PRI,
            bd=0, font=FONT_BODY, relief="flat",
            highlightthickness=1,
            highlightbackground=C_BORDER,
            highlightcolor=C_PRI,
        )
        self._entry.pack(side="left", fill="both", expand=True,
                         padx=(8, 4), pady=8)
        self._placeholder = "Type a message…"
        self._entry.insert(0, self._placeholder)
        self._entry.bind("<Return>",   self._on_submit)
        self._entry.bind("<KP_Enter>", self._on_submit)
        self._entry.bind("<FocusIn>",  self._focus_in)
        self._entry.bind("<FocusOut>", self._focus_out)

        send_btn = tk.Button(
            inp_row, text="▶", fg=C_PRI, bg=C_PRI3,
            activeforeground=C_BG, activebackground=C_PRI,
            font=("Consolas", 12, "bold"), bd=0, cursor="hand2",
            highlightthickness=0, command=self._on_submit,
        )
        send_btn.pack(side="right", padx=(0, 8), pady=8, ipadx=7)
        self._bind_hover(send_btn, C_PRI, C_PRI3)

    # ── Scroll helpers ────────────────────────────────────────────────────────

    def _on_inner_resize(self, e=None):
        self._canvas.configure(scrollregion=self._canvas.bbox("all"))

    def _on_canvas_resize(self, e=None):
        self._canvas.itemconfig(self._win_id, width=e.width)

    def _on_scroll(self, e):
        if e.num == 4 or e.delta > 0:
            self._canvas.yview_scroll(-1, "units")
        else:
            self._canvas.yview_scroll(1, "units")

    def _scroll_bottom(self):
        self._canvas.update_idletasks()
        self._canvas.yview_moveto(1.0)

    # ── Message rendering ─────────────────────────────────────────────────────

    def write_log(self, text: str):
        """Public entry point. Enqueues message for display."""
        self._typing_queue.append(text)
        if not self._is_typing:
            self._process_queue()

    def _process_queue(self):
        if not self._typing_queue:
            self._is_typing = False
            return
        self._is_typing = True
        text = self._typing_queue.popleft()
        tl   = text.lower()

        ts = time.strftime("%I:%M %p")

        if tl.startswith("you:"):
            body = text[4:].strip()
            self._add_bubble(body, "user", ts)
            self.frame.after(30, self._process_queue)
        elif tl.startswith("jarvis:") or tl.startswith("ai:"):
            body = text[text.index(":")+1:].strip()
            self._add_bubble_typing(body, "jarvis", ts)
        elif tl.startswith("err:") or "error" in tl or "failed" in tl:
            self._add_system(text, error=True)
            self.frame.after(20, self._process_queue)
        else:
            self._add_system(text, error=False)
            self.frame.after(20, self._process_queue)

    def _prune(self):
        """Remove oldest rows if over limit."""
        children = self._inner.winfo_children()
        while len(children) > MAX_MESSAGES:
            children[0].destroy()
            children = children[1:]
        self._msg_count = len(self._inner.winfo_children())

    def _add_bubble(self, text: str, who: str, ts: str):
        """Add a complete bubble immediately."""
        self._prune()
        row = tk.Frame(self._inner, bg=C_PANEL2)
        row.pack(fill="x", padx=6, pady=3)

        if who == "user":
            bg_col = "#0e2535"; fg_col = C_WHITE; border = C_PRI
            side   = "right"; anchor = "e"
            prefix = ""
        else:
            bg_col = C_PANEL3; fg_col = C_TEXT; border = "#1a5060"
            side   = "left";  anchor = "w"
            prefix = "J  "

        bubble = tk.Frame(row, bg=bg_col,
                          highlightthickness=1,
                          highlightbackground=border)
        bubble.pack(side=side, padx=4, pady=1)

        if prefix:
            tk.Label(bubble, text=prefix, fg=C_TEXT2, bg=bg_col,
                     font=FONT_TINY).pack(side="left", padx=(4, 0), pady=(4, 0),
                                           anchor="nw")
        lbl = tk.Label(bubble, text=text, fg=fg_col, bg=bg_col,
                       font=FONT_BODY, wraplength=190, justify="left",
                       padx=8, pady=4)
        lbl.pack(side="left")

        tk.Label(bubble, text=ts, fg=C_TEXT3, bg=bg_col,
                 font=FONT_TINY).pack(side="right", anchor="se",
                                       padx=(4, 6), pady=(0, 2))
        self._scroll_bottom()

    def _add_bubble_typing(self, text: str, who: str, ts: str):
        """Add bubble and type characters one-by-one for Jarvis responses."""
        self._prune()
        row = tk.Frame(self._inner, bg=C_PANEL2)
        row.pack(fill="x", padx=6, pady=3)

        bubble = tk.Frame(row, bg=C_PANEL3,
                          highlightthickness=1,
                          highlightbackground="#1a5060")
        bubble.pack(side="left", padx=4, pady=1)
        tk.Label(bubble, text="J  ", fg=C_TEXT2, bg=C_PANEL3,
                 font=FONT_TINY).pack(side="left", padx=(4, 0), pady=(4, 0),
                                       anchor="nw")
        lbl = tk.Label(bubble, text="", fg=C_TEXT, bg=C_PANEL3,
                       font=FONT_BODY, wraplength=190, justify="left",
                       padx=8, pady=4)
        lbl.pack(side="left")
        tk.Label(bubble, text=ts, fg=C_TEXT3, bg=C_PANEL3,
                 font=FONT_TINY).pack(side="right", anchor="se",
                                       padx=(4, 6), pady=(0, 2))

        self._type_chars(lbl, text, 0)

    def _type_chars(self, lbl: tk.Label, text: str, i: int):
        if i < len(text):
            lbl.config(text=text[:i+1])
            self._scroll_bottom()
            lbl.after(TYPING_DELAY, self._type_chars, lbl, text, i + 1)
        else:
            self._is_typing = False
            self.frame.after(20, self._process_queue)

    def _add_system(self, text: str, error: bool):
        row = tk.Frame(self._inner, bg=C_PANEL2)
        row.pack(fill="x", padx=10, pady=1)
        col = C_RED if error else C_ACC2
        tk.Label(row, text=f"  {text}", fg=col, bg=C_PANEL2,
                 font=FONT_TINY, anchor="w").pack(fill="x")

    # ── Toast ─────────────────────────────────────────────────────────────────

    def show_toast(self, msg: str, duration_ms: int = 2800):
        self._toast_lbl.config(text=f"  {msg}  ")
        self._toast_lbl.place(relx=0.5, rely=0.94, anchor="center")
        self.frame.after(duration_ms, self._toast_lbl.place_forget)

    # ── Input ─────────────────────────────────────────────────────────────────

    def _focus_in(self, e=None):
        if self._input_var.get() == self._placeholder:
            self._entry.delete(0, tk.END)
            self._entry.config(fg=C_WHITE)

    def _focus_out(self, e=None):
        if not self._input_var.get().strip():
            self._entry.delete(0, tk.END)
            self._entry.insert(0, self._placeholder)
            self._entry.config(fg=C_TEXT3)

    def _on_submit(self, e=None):
        text = self._input_var.get().strip()
        if not text or text == self._placeholder:
            return
        self._input_var.set("")
        self._entry.config(fg=C_WHITE)
        self.write_log(f"You: {text}")
        if self.on_text_command:
            threading.Thread(
                target=self.on_text_command, args=(text,), daemon=True
            ).start()

    # ── Utilities ─────────────────────────────────────────────────────────────

    def clear(self):
        for w in self._inner.winfo_children():
            w.destroy()
        self._msg_count = 0

    def _save_log(self):
        lines = []
        for row in self._inner.winfo_children():
            for w in row.winfo_children():
                if isinstance(w, tk.Label) and w.cget("font") != str(FONT_TINY):
                    t = w.cget("text").strip()
                    if t:
                        lines.append(t)
        try:
            base = Path(__file__).resolve().parent.parent
            p    = base / "jarvis_conversation.txt"
            p.write_text("\n".join(lines), encoding="utf-8")
            self.show_toast(f"Saved → {p.name}")
        except Exception as ex:
            self.show_toast(f"Save failed: {ex}")

    @staticmethod
    def _bind_hover(widget, fg_on, bg_on):
        orig_fg = widget.cget("fg")
        orig_bg = widget.cget("bg")
        widget.bind("<Enter>", lambda e: widget.config(fg=fg_on, bg=bg_on))
        widget.bind("<Leave>", lambda e: widget.config(fg=orig_fg, bg=orig_bg))

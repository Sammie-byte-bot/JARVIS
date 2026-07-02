"""
J.A.R.V.I.S — MARK XXXV  |  weather_panel.py
Live weather widget that fetches from wttr.in every 10 minutes.
"""
import json
import threading
import tkinter as tk

from .theme import (
    C_PANEL2, C_PANEL3, C_BORDER_B, C_DIM,
    C_TEXT, C_TEXT2, C_TEXT3, C_WHITE,
    FONT_TITLE, FONT_SMALL, FONT_DISPLAY,
    WEATHER_CITY,
)

try:
    import urllib.request as _ur
    _HAS_URLLIB = True
except ImportError:
    _HAS_URLLIB = False


class WeatherFetcher:
    """Singleton that fetches weather data in the background."""
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init()
        return cls._instance

    def _init(self):
        self.temp  = "--"
        self.desc  = "fetching…"
        self.humid = "--"
        self.wind  = "--"
        self.feels = "--"
        self.icon  = "☁"
        self._lock = threading.Lock()
        self._schedule_fetch()

    def _schedule_fetch(self):
        threading.Thread(target=self._fetch, daemon=True).start()

    def _fetch(self):
        try:
            if not _HAS_URLLIB:
                return
            url = f"https://wttr.in/{WEATHER_CITY}?format=j1"
            req = _ur.Request(url, headers={"User-Agent": "curl/7.0"})
            raw = _ur.urlopen(req, timeout=8).read().decode()
            data = json.loads(raw)
            cur  = data["current_condition"][0]
            with self._lock:
                self.temp  = cur["temp_C"]
                self.desc  = cur["weatherDesc"][0]["value"]
                self.humid = cur["humidity"]
                self.wind  = cur["windspeedKmph"]
                self.feels = cur["FeelsLikeC"]
                self.icon  = self._icon(self.desc)
        except Exception:
            pass
        threading.Timer(600, self._schedule_fetch).start()

    @staticmethod
    def _icon(desc: str) -> str:
        d = desc.lower()
        if "sun" in d or "clear" in d:    return "☀"
        if "partly" in d:                 return "⛅"
        if "rain" in d or "drizzle" in d: return "🌧"
        if "thunder" in d or "storm" in d: return "⛈"
        if "fog" in d or "mist" in d:     return "🌫"
        return "☁"

    def snapshot(self):
        with self._lock:
            return (self.temp, self.desc, self.humid,
                    self.wind, self.feels, self.icon)


# Module-level singleton
_WEATHER = WeatherFetcher()


def get_weather():
    return _WEATHER.snapshot()


class WeatherPanel:
    """
    Weather widget with canvas-based drawing.
    Call .redraw() on a 1-second timer.
    """

    def __init__(self, parent):
        self._parent = parent
        self.canvas  = tk.Canvas(parent, bg=C_PANEL2, highlightthickness=0)

    def place(self, **kw):
        self.canvas.place(**kw)

    def pack(self, **kw):
        self.canvas.pack(**kw)

    def redraw(self):
        c  = self.canvas
        c.delete("all")
        cw = c.winfo_width()
        ch = c.winfo_height()
        if cw < 4 or ch < 4:
            return

        temp, desc, humid, wind, feels, icon = _WEATHER.snapshot()

        # big icon + temp
        c.create_text(10, 20, text=f"{icon}  {temp}°C",
                      fill=C_WHITE, font=FONT_DISPLAY, anchor="w")
        c.create_text(10, 46, text=WEATHER_CITY.upper(),
                      fill=C_TEXT2, font=FONT_TITLE, anchor="w")
        c.create_text(10, 60, text=desc[:30],
                      fill=C_TEXT3, font=FONT_SMALL, anchor="w")

        # detail pills
        bw    = cw - 8
        col_w = max(1, bw // 3)
        y2    = 74
        details = [("Humidity", f"{humid}%"),
                   ("Wind",     f"{wind} km/h"),
                   ("Feels",    f"{feels}°C")]
        for i, (lbl, val) in enumerate(details):
            px  = 4 + i * (col_w + 2)
            pw  = col_w - 2
            c.create_rectangle(px, y2, px + pw, y2 + 38,
                               fill=C_PANEL3, outline=C_DIM)
            c.create_text(px + pw // 2, y2 + 11, text=lbl,
                          fill=C_TEXT3, font=FONT_SMALL, anchor="center")
            c.create_text(px + pw // 2, y2 + 25, text=val,
                          fill=C_TEXT2, font=("Consolas", 7, "bold"),
                          anchor="center")

"""
music_control.py  —  JARVIS Music Control
Primary:  Spotify (via spotipy + OAuth)
Fallback: Windows Media Player / VLC via keyboard shortcuts
Actions:  play, pause, resume, next, previous, volume, search,
          queue, current, playlist, like, shuffle, repeat
"""

from __future__ import annotations
import json
import subprocess
import time
from pathlib import Path

BASE_DIR      = Path(__file__).resolve().parent.parent
API_CONFIG    = BASE_DIR / "config" / "api_keys.json"
SPOTIFY_TOKEN = BASE_DIR / "config" / "spotify_token.json"


# ── Spotify credentials ────────────────────────────────────────────────────────
def _get_spotify_cfg() -> dict:
    """
    api_keys.json should contain:
    {
        "spotify_client_id":     "...",
        "spotify_client_secret": "...",
        "spotify_redirect_uri":  "http://localhost:8888/callback"
    }
    """
    try:
        data = json.loads(API_CONFIG.read_text())
        return {
            "client_id":     data.get("spotify_client_id", ""),
            "client_secret": data.get("spotify_client_secret", ""),
            "redirect_uri":  data.get("spotify_redirect_uri", "http://localhost:8888/callback"),
        }
    except Exception:
        return {}


def _get_spotify():
    """Return an authenticated spotipy.Spotify client, or None."""
    try:
        import spotipy
        from spotipy.oauth2 import SpotifyOAuth

        cfg = _get_spotify_cfg()
        if not cfg.get("client_id"):
            return None

        scope = (
            "user-read-playback-state user-modify-playback-state "
            "user-read-currently-playing playlist-read-private "
            "user-library-modify user-library-read"
        )
        auth = SpotifyOAuth(
            client_id=cfg["client_id"],
            client_secret=cfg["client_secret"],
            redirect_uri=cfg["redirect_uri"],
            scope=scope,
            cache_path=str(SPOTIFY_TOKEN),
            open_browser=True,
        )
        return spotipy.Spotify(auth_manager=auth)
    except Exception as e:
        print(f"[Music] Spotify auth error: {e}")
        return None


# ── Spotify actions ────────────────────────────────────────────────────────────
def _get_active_device(sp) -> str | None:
    devices = sp.devices().get("devices", [])
    if not devices:
        return None
    active = [d for d in devices if d["is_active"]]
    return active[0]["id"] if active else devices[0]["id"]

def _spotify_play(sp, query: str = "", uri: str = "") -> str:
    device_id = _get_active_device(sp)
    if uri:
        sp.start_playback(device_id=device_id, uris=[uri])
        return f"Playing {uri}."

    if query:
        results = sp.search(q=query, limit=1, type="track")
        tracks  = results.get("tracks", {}).get("items", [])
        if not tracks:
            # Try playlist
            results2 = sp.search(q=query, limit=1, type="playlist")
            playlists = results2.get("playlists", {}).get("items", [])
            if playlists:
                pl  = playlists[0]
                sp.start_playback(device_id=device_id, context_uri=pl["uri"])
                return f"Playing playlist: {pl['name']}."
            return f"No tracks or playlists found for '{query}'."
        track = tracks[0]
        sp.start_playback(device_id=device_id, uris=[track["uri"]])
        artist = track["artists"][0]["name"]
        return f"Playing '{track['name']}' by {artist}."

    sp.start_playback(device_id=device_id)
    return "Playback resumed."

def _spotify_current(sp) -> str:
    pb = sp.current_playback()
    if not pb or not pb.get("item"):
        return "Nothing is currently playing."
    item    = pb["item"]
    name    = item["name"]
    artist  = item["artists"][0]["name"]
    album   = item["album"]["name"]
    playing = "▶ Playing" if pb["is_playing"] else "⏸ Paused"
    prog    = pb.get("progress_ms", 0) // 1000
    dur     = item.get("duration_ms", 0) // 1000
    return f"{playing}: '{name}' by {artist} — {album} [{prog//60}:{prog%60:02d} / {dur//60}:{dur%60:02d}]"

def _spotify_search(sp, query: str, search_type="track", limit=5) -> str:
    results = sp.search(q=query, limit=limit, type=search_type)
    items   = results.get(search_type + "s", {}).get("items", [])
    if not items:
        return f"No {search_type}s found for '{query}'."
    lines = [f"Search results for '{query}':"]
    for item in items:
        if search_type == "track":
            artist = item["artists"][0]["name"]
            lines.append(f"• {item['name']} — {artist}")
        elif search_type == "playlist":
            lines.append(f"• {item['name']} ({item.get('tracks',{}).get('total','?')} tracks)")
        else:
            lines.append(f"• {item['name']}")
    return "\n".join(lines)

def _spotify_volume(sp, level: int) -> str:
    level = max(0, min(100, level))
    sp.volume(level, device_id=_get_active_device(sp))
    return f"Volume set to {level}%."

def _spotify_like(sp) -> str:
    pb = sp.current_playback()
    if not pb or not pb.get("item"):
        return "Nothing is playing to like."
    track_id = pb["item"]["id"]
    sp.current_user_saved_tracks_add([track_id])
    return f"Added '{pb['item']['name']}' to your liked songs."

def _spotify_queue(sp, query: str) -> str:
    results = sp.search(q=query, limit=1, type="track")
    tracks  = results.get("tracks", {}).get("items", [])
    if not tracks:
        return f"No track found for '{query}'."
    sp.add_to_queue(tracks[0]["uri"])
    return f"Added '{tracks[0]['name']}' to queue."

def _spotify_playlist(sp, name: str = "", limit=8) -> str:
    results   = sp.current_user_playlists(limit=limit)
    playlists = results.get("items", [])
    if name:
        match = [p for p in playlists if name.lower() in p["name"].lower()]
        if match:
            sp.start_playback(context_uri=match[0]["uri"], device_id=_get_active_device(sp))
            return f"Playing playlist: {match[0]['name']}."
        return f"No playlist found matching '{name}'."
    if not playlists:
        return "No playlists found."
    lines = ["Your playlists:"]
    for p in playlists:
        lines.append(f"• {p['name']} ({p['tracks']['total']} tracks)")
    return "\n".join(lines)


# ── Keyboard fallback (Windows Media Player / VLC / Spotify app) ───────────────
def _key_control(action: str) -> str:
    import pyautogui
    KEY_MAP = {
        "pause":    "playpause",
        "resume":   "playpause",
        "next":     "nexttrack",
        "previous": "prevtrack",
        "stop":     "stop",
    }
    key = KEY_MAP.get(action)
    if key:
        pyautogui.press(key)
        return f"Media key pressed: {key}."
    return f"No media key for action: {action}"


# ── Entry point ────────────────────────────────────────────────────────────────
def music_control(parameters: dict, player=None) -> str:
    action = parameters.get("action", "current").lower()
    query  = parameters.get("query", "")
    volume = parameters.get("volume")
    name   = parameters.get("name", "")
    uri    = parameters.get("uri", "")
    search_type = parameters.get("type", "track").lower()

    sp = _get_spotify()

    try:
        if action == "play":
            if sp:
                return _spotify_play(sp, query, uri)
            # Fallback: open Spotify app and play via keyboard
            subprocess.Popen(["start", "spotify:"], shell=True)
            time.sleep(2)
            return _key_control("resume")

        elif action in ("pause", "stop"):
            if sp:
                sp.pause_playback()
                return "Playback paused."
            return _key_control("pause")

        elif action == "resume":
            if sp:
                return _spotify_play(sp)
            return _key_control("resume")

        elif action == "next":
            if sp:
                sp.next_track()
                return "Skipped to next track."
            return _key_control("next")

        elif action == "previous":
            if sp:
                sp.previous_track()
                return "Going back to previous track."
            return _key_control("previous")

        elif action == "current":
            if sp:
                return _spotify_current(sp)
            return "Spotify not connected. Cannot retrieve current track."

        elif action == "volume":
            if volume is None:
                return "Please specify a volume level (0–100)."
            if sp:
                return _spotify_volume(sp, int(volume))
            import pyautogui
            return "Volume control requires Spotify connected."

        elif action == "search":
            if not query:
                return "Please provide a search query."
            if sp:
                return _spotify_search(sp, query, search_type)
            return "Search requires Spotify connected."

        elif action == "queue":
            if not query:
                return "Please provide a track to queue."
            if sp:
                return _spotify_queue(sp, query)
            return "Queue requires Spotify connected."

        elif action == "like":
            if sp:
                return _spotify_like(sp)
            return "Like requires Spotify connected."

        elif action == "shuffle":
            if sp:
                pb = sp.current_playback()
                current = pb.get("shuffle_state", False) if pb else False
                sp.shuffle(not current)
                return f"Shuffle {'enabled' if not current else 'disabled'}."
            return "Shuffle requires Spotify connected."

        elif action == "repeat":
            if sp:
                pb    = sp.current_playback()
                state = pb.get("repeat_state", "off") if pb else "off"
                next_state = {"off": "track", "track": "context", "context": "off"}.get(state, "off")
                sp.repeat(next_state)
                return f"Repeat set to: {next_state}."
            return "Repeat requires Spotify connected."

        elif action == "playlist":
            if sp:
                return _spotify_playlist(sp, name)
            return "Playlists require Spotify connected."

        else:
            return f"Unknown music action: {action}"

    except Exception as e:
        return f"Music error: {e}"
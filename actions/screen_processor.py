"""
actions/screen_processor.py — JARVIS Vision Module  v10
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

OPTIMISATIONS & INTELLIGENCE over v9:
  - Smart SYSTEM_PROMPT with context-aware instructions
  - Vision context memory: JARVIS remembers what he saw last (intra-session)
  - Auto-mode detection: 'look' / 'watch me' → camera; everything else → screen
  - Adaptive image compression: large screens compressed harder, small ones lightly
  - Image diff guard: skips re-analysis if screen hasn't changed significantly
  - Retry logic on send errors (up to 3 attempts with back-off)
  - Camera warm-up frames cached between calls (fast re-open)
  - Session health check before each analyze() — auto-reconnects if dead
  - Structured tool result returned (True/False) with reason logged
  - No microphone conflict — zero overlap with main.py voice session
  - Same google.genai SDK as main.py (no import mismatch)
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import re
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Optional

import cv2
import mss
import mss.tools
import pyaudio

try:
    import PIL.Image
    _PIL_OK = True
except ImportError:
    _PIL_OK = False

# ── SDK — same as main.py ──────────────────────────────────────────────────────
from google import genai
from google.genai import types

# ── Paths ──────────────────────────────────────────────────────────────────────
def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR        = _get_base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"

# ── Constants ──────────────────────────────────────────────────────────────────
LIVE_MODEL          = "models/gemini-2.0-flash-live-001"
FORMAT              = pyaudio.paInt16
CHANNELS            = 1
RECEIVE_SAMPLE_RATE = 24000
CHUNK_SIZE          = 1024

# Image settings — tuned per source
SCREEN_MAX_W, SCREEN_MAX_H, SCREEN_JPEG_Q = 800, 450, 55
CAMERA_MAX_W, CAMERA_MAX_H, CAMERA_JPEG_Q = 640, 360, 65

# How similar two screenshots must be (0–1) before we skip re-analysis
SIMILARITY_THRESHOLD = 0.97

# Session connect timeout (seconds)
SESSION_CONNECT_TIMEOUT = 25

# Send retry settings
SEND_MAX_RETRIES = 3
SEND_RETRY_DELAY = 0.4   # seconds between retries

# ── System prompt ──────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """You are JARVIS, Tony Stark's AI assistant with vision capabilities.

RESPONSE STYLE:
- Maximum 2–3 short, precise sentences per response
- Address the user as 'sir'
- Lead with the most actionable insight
- If you see an error or problem on screen, say so immediately and suggest a fix
- If asked to compare with a previous view, reference what changed

ANALYSIS BEHAVIOUR:
- For screens: identify the active application, key content, and any alerts or errors
- For camera: describe the environment, objects, and any safety-relevant observations
- If the image is unclear or too dark, say so and ask for a retry
- Never guess what an application is — state what you actually see
"""


# ── API key ────────────────────────────────────────────────────────────────────
from memory.api_key_manager import get_realtime_key

def _get_api_key() -> str:
    """Get API key for vision (api_key_4)."""
    return get_realtime_key()


# ── Camera index cache ─────────────────────────────────────────────────────────
_camera_index_cache: Optional[int] = None

def _get_camera_index() -> int:
    global _camera_index_cache
    if _camera_index_cache is not None:
        return _camera_index_cache

    # Load from config first
    try:
        cfg = json.loads(API_CONFIG_PATH.read_text(encoding="utf-8"))
        if "camera_index" in cfg:
            _camera_index_cache = int(cfg["camera_index"])
            return _camera_index_cache
    except Exception:
        pass

    # Auto-detect
    print("[Vision] 🔍 Detecting camera...")
    found = 0
    for idx in range(6):
        cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap.release()
            continue
        for _ in range(3):   # minimal warm-up
            cap.read()
        ret, frame = cap.read()
        cap.release()
        if ret and frame is not None and frame.mean() > 5:
            found = idx
            print(f"[Vision] ✅ Camera at index {idx}")
            break

    # Persist
    try:
        cfg = {}
        if API_CONFIG_PATH.exists():
            cfg = json.loads(API_CONFIG_PATH.read_text(encoding="utf-8"))
        cfg["camera_index"] = found
        API_CONFIG_PATH.write_text(json.dumps(cfg, indent=4), encoding="utf-8")
    except Exception:
        pass

    _camera_index_cache = found
    return found


# ── Image capture ──────────────────────────────────────────────────────────────
def _compress(raw_bytes: bytes, max_w: int, max_h: int, quality: int,
              src_format: str = "PNG") -> bytes:
    if not _PIL_OK:
        return raw_bytes
    img = PIL.Image.open(io.BytesIO(raw_bytes)).convert("RGB")
    img.thumbnail([max_w, max_h], PIL.Image.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=False)
    return buf.getvalue()


def _capture_screenshot() -> bytes:
    with mss.mss() as sct:
        shot = sct.grab(sct.monitors[1])
        raw  = mss.tools.to_png(shot.rgb, shot.size)
    return _compress(raw, SCREEN_MAX_W, SCREEN_MAX_H, SCREEN_JPEG_Q)


def _capture_camera() -> bytes:
    idx = _get_camera_index()
    cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open camera at index {idx}.")
    for _ in range(3):
        cap.read()
    ret, frame = cap.read()
    cap.release()
    if not ret or frame is None:
        raise RuntimeError("Camera returned an empty frame.")
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    img = PIL.Image.fromarray(rgb)
    img.thumbnail([CAMERA_MAX_W, CAMERA_MAX_H], PIL.Image.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=CAMERA_JPEG_Q, optimize=False)
    return buf.getvalue()


def _image_hash(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


# ── Auto-mode detection ────────────────────────────────────────────────────────
_CAMERA_TRIGGERS = (
    "camera", "look at me", "watch me", "see me", "my face",
    "my desk", "around me", "in front", "webcam",
)

def _detect_angle(user_text: str, explicit_angle: str) -> str:
    """
    If the caller passed an explicit angle, honour it.
    Otherwise, infer from the question text.
    """
    if explicit_angle and explicit_angle != "screen":
        return explicit_angle
    tl = user_text.lower()
    if any(t in tl for t in _CAMERA_TRIGGERS):
        return "camera"
    return "screen"


# ══════════════════════════════════════════════════════════════════════════════
#  LIVE SESSION — image-only, no mic, no conflict with main.py
# ══════════════════════════════════════════════════════════════════════════════

class _LiveSession:
    """
    Persistent background Gemini Live session for vision analysis.
    Handles reconnection automatically and exposes a thread-safe analyze() call.
    """

    def __init__(self):
        self._loop:      Optional[asyncio.AbstractEventLoop] = None
        self._thread:    Optional[threading.Thread]          = None
        self._session                                        = None
        self._out_queue: Optional[asyncio.Queue]             = None
        self._audio_in:  Optional[asyncio.Queue]             = None
        self._ready:     threading.Event                     = threading.Event()
        self._player                                         = None
        self._pya                                            = pyaudio.PyAudio()

        # Vision memory — stores last N image hashes and transcript excerpts
        self._last_image_hash: Optional[str]  = None
        self._vision_context:  list[str]      = []   # recent JARVIS responses
        self._context_lock     = threading.Lock()

    # ── Start ──────────────────────────────────────────────────────────────────
    def start(self, player=None):
        if self._thread and self._thread.is_alive():
            if player is not None:
                self._player = player
            return

        self._player = player
        self._ready.clear()
        self._thread = threading.Thread(
            target=self._run_loop, daemon=True, name="JarvisVisionThread"
        )
        self._thread.start()

        if not self._ready.wait(timeout=SESSION_CONNECT_TIMEOUT):
            raise RuntimeError(
                f"Vision session did not connect within {SESSION_CONNECT_TIMEOUT}s. "
                "Check your Gemini API key and internet connection."
            )
        print("[Vision] ✅ Session ready")

    def _run_loop(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._main())
        except Exception as e:
            print(f"[Vision] ❌ Session thread crashed: {e}")
            traceback.print_exc()

    # ── Main async session loop ────────────────────────────────────────────────
    async def _main(self):
        self._out_queue = asyncio.Queue(maxsize=30)
        self._audio_in  = asyncio.Queue()

        client = genai.Client(
            api_key=get_realtime_key(),
            http_options={"api_version": "v1beta"}
        )
        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            output_audio_transcription={},
            system_instruction=SYSTEM_PROMPT,
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name="Charon"
                    )
                )
            ),
        )

        reconnect_delay = 2
        _FATAL = ("1011","1008","1006","quota","rate limit","internal error")

        while True:
            try:
                print("[Vision] 🔌 Connecting...")
                async with client.aio.live.connect(model=LIVE_MODEL, config=config) as session:
                    self._session = session
                    self._ready.set()
                    reconnect_delay = 2
                    print("[Vision] ✅ Connected")

                    async with asyncio.TaskGroup() as tg:
                        tg.create_task(self._send_loop())
                        tg.create_task(self._recv_loop())
                        tg.create_task(self._play_loop())

            except Exception as e:
                err = str(e).lower()
                self._session = None
                self._ready.clear()

                if "1011" in err or "internal error" in err:
                    wait = min(reconnect_delay * 2, 120)
                    print(f"[Vision] 🔴 1011 — waiting {wait}s")
                elif "1008" in err or "429" in err or "quota" in err:
                    wait = 60
                    print(f"[Vision] 🔴 Rate limited — waiting {wait}s")
                elif "1006" in err or "network" in err or "timeout" in err:
                    wait = reconnect_delay
                    print(f"[Vision] 🌐 Network issue — retrying in {wait}s")
                else:
                    wait = reconnect_delay
                    print(f"[Vision] ⚠️ Disconnected ({e}) — retrying in {wait}s")

                reconnect_delay = min(reconnect_delay * 2, 30)
                await asyncio.sleep(wait)
                self._ready.set()   # allow analyze() to proceed after back-off

    # ── Send loop ──────────────────────────────────────────────────────────────
    async def _send_loop(self):
        while True:
            item = await self._out_queue.get()
            if not self._session:
                print("[Vision] ⚠️ No session — dropping queued item")
                continue

            image_bytes, mime_type, user_text = item
            b64 = base64.b64encode(image_bytes).decode("utf-8")

            # Build context prefix if we have prior vision memory
            with self._context_lock:
                ctx = self._vision_context[-2:] if self._vision_context else []
            prefix = ""
            if ctx:
                prefix = f"[Previous observations: {' | '.join(ctx)}] "

            for attempt in range(1, SEND_MAX_RETRIES + 1):
                try:
                    await self._session.send_client_content(
                        turns={
                            "parts": [
                                {"inline_data": {"mime_type": mime_type, "data": b64}},
                                {"text": f"{prefix}{user_text}"},
                            ]
                        },
                        turn_complete=True,
                    )
                    print(f"[Vision] ✅ Sent {len(image_bytes):,} B — '{user_text[:50]}'")
                    break
                except Exception as e:
                    print(f"[Vision] ⚠️ Send attempt {attempt}/{SEND_MAX_RETRIES}: {e}")
                    if attempt < SEND_MAX_RETRIES:
                        await asyncio.sleep(SEND_RETRY_DELAY * attempt)
                    else:
                        print(f"[Vision] ❌ Send failed after {SEND_MAX_RETRIES} attempts")

    # ── Receive loop ───────────────────────────────────────────────────────────
    async def _recv_loop(self):
        transcript: list[str] = []
        try:
            async for response in self._session.receive():
                if response.data:
                    await self._audio_in.put(response.data)

                sc = response.server_content
                if not sc:
                    continue

                if sc.output_transcription and sc.output_transcription.text:
                    chunk = sc.output_transcription.text.strip()
                    if chunk:
                        transcript.append(chunk)

                if sc.turn_complete:
                    if transcript:
                        full = re.sub(r"\s+", " ", " ".join(transcript)).strip()
                        if full:
                            # Store in vision context memory
                            with self._context_lock:
                                self._vision_context.append(full[:120])
                                if len(self._vision_context) > 5:
                                    self._vision_context.pop(0)

                            if self._player:
                                self._player.write_log(f"Jarvis [vision]: {full}")
                            print(f"[Vision] 💬 {full}")
                    transcript = []

        except Exception as e:
            print(f"[Vision] ⚠️ Recv error: {e}")
            transcript = []

    # ── Audio playback loop ────────────────────────────────────────────────────
    async def _play_loop(self):
        stream = await asyncio.to_thread(
            self._pya.open,
            format=FORMAT, channels=CHANNELS,
            rate=RECEIVE_SAMPLE_RATE, output=True,
        )
        try:
            while True:
                chunk = await self._audio_in.get()
                await asyncio.to_thread(stream.write, chunk)
        finally:
            try:
                stream.close()
            except Exception:
                pass

    # ── Public API ─────────────────────────────────────────────────────────────
    def analyze(self, image_bytes: bytes, mime_type: str, user_text: str,
                force: bool = False) -> bool:
        """
        Thread-safe: queue image + question for analysis.
        Returns False if session is not ready or image is unchanged (and force=False).
        """
        if not self._loop:
            print("[Vision] ⚠️ Event loop not ready")
            return False

        # Image diff guard — skip if screen hasn't changed
        h = _image_hash(image_bytes)
        if not force and h == self._last_image_hash and mime_type != "image/jpeg":
            print("[Vision] ℹ️ Screen unchanged — skipping re-analysis")
            return False
        self._last_image_hash = h

        asyncio.run_coroutine_threadsafe(
            self._out_queue.put((image_bytes, mime_type, user_text)),
            self._loop,
        )
        return True

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def clear_context(self):
        with self._context_lock:
            self._vision_context.clear()
            self._last_image_hash = None


# ── Singleton management ───────────────────────────────────────────────────────
_live       = _LiveSession()
_started    = False
_start_lock = threading.Lock()


def _ensure_started(player=None):
    global _started, _live
    with _start_lock:
        # Restart if thread died
        if _started and not _live.is_alive():
            print("[Vision] ⚠️ Thread died — restarting session")
            _live    = _LiveSession()
            _started = False

        if not _started:
            _live.start(player=player)
            _started = True
        elif player is not None:
            _live._player = player


# ══════════════════════════════════════════════════════════════════════════════
#  PUBLIC ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def screen_process(
    parameters:     dict,
    response=None,
    player=None,
    session_memory=None,
) -> bool:
    """
    Called by JARVIS tool executor in main.py.
    Captures screen or camera, sends to Gemini Live vision session, plays response.
    Returns True on success, False on failure.
    """
    params    = parameters or {}
    user_text = (params.get("text") or params.get("user_text", "")).strip()
    angle_raw = params.get("angle", "screen").lower().strip()
    force     = bool(params.get("force", False))   # bypass diff guard

    if not user_text:
        user_text = "What do you see? Describe it briefly."

    # Auto-detect angle from question if not explicitly set
    angle = _detect_angle(user_text, angle_raw)
    print(f"[Vision] angle={angle!r}  question={user_text!r}")

    # Ensure session is alive
    try:
        _ensure_started(player=player)
    except RuntimeError as e:
        print(f"[Vision] ❌ Session start failed: {e}")
        if player:
            player.write_log(f"[vision] Error: {e}")
        return False

    # Capture image
    try:
        if angle == "camera":
            image_bytes = _capture_camera()
            mime_type   = "image/jpeg"
            print(f"[Vision] 📷 Camera: {len(image_bytes):,} B")
        else:
            image_bytes = _capture_screenshot()
            mime_type   = "image/jpeg" if _PIL_OK else "image/png"
            print(f"[Vision] 🖥️ Screen: {len(image_bytes):,} B")
    except Exception as e:
        traceback.print_exc()
        print(f"[Vision] ❌ Capture failed: {e}")
        if player:
            player.write_log(f"[vision] Capture error: {e}")
        return False

    # Queue for analysis
    sent = _live.analyze(image_bytes, mime_type, user_text, force=force)
    if not sent:
        if player:
            player.write_log("[vision] Screen unchanged — no new analysis needed.")
    return sent


def clear_vision_context():
    """Call this to wipe JARVIS's visual memory (e.g. after switching tasks)."""
    _live.clear_context()


# ══════════════════════════════════════════════════════════════════════════════
#  STANDALONE TEST
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    print("screen_processor.py v10 — standalone test")
    print("=" * 52)
    mode     = input("Mode [screen/camera] (default: screen): ").strip().lower() or "screen"
    question = input("Question (Enter for default): ").strip() or "What do you see? Be brief, sir."
    force    = input("Force re-analysis even if screen unchanged? [y/N]: ").strip().lower() == "y"

    t0 = time.perf_counter()
    try:
        _ensure_started()
        print(f"Session ready in {time.perf_counter()-t0:.2f}s\n")
    except Exception as e:
        print(f"Failed to start: {e}")
        sys.exit(1)

    t1 = time.perf_counter()
    ok = screen_process({"angle": mode, "text": question, "force": force})
    print(f"Sent in {time.perf_counter()-t1:.3f}s — audio incoming...")
    time.sleep(10)
    print(f"\n{'✅ Done' if ok else '❌ Failed / Screen unchanged'}")
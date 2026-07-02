# actions/whatsapp_status.py
# JARVIS WhatsApp Status Automation
# Posts image/video status updates via WhatsApp Web (Playwright).
# ─────────────────────────────────────────────────────────────────────────────
# Setup:
#   pip install playwright
#   playwright install chromium
#
# First run: a browser window opens — scan the QR code once.
# Session is saved to config/whatsapp_session/ for all future runs.
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import asyncio
import json
import sys
import time
import shutil
from pathlib import Path
from datetime import datetime

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR      = _base_dir()
SESSION_DIR   = BASE_DIR / "config" / "whatsapp_session"
DOWNLOAD_DIR  = BASE_DIR / "config" / "whatsapp_downloads"
LOG_PATH      = BASE_DIR / "logs"   / "whatsapp_status_log.json"

SESSION_DIR.mkdir(parents=True, exist_ok=True)
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

WA_WEB = "https://web.whatsapp.com"


# ── log helpers ────────────────────────────────────────────────────────────────
def _load_log() -> list:
    if LOG_PATH.exists():
        try:
            return json.loads(LOG_PATH.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []

def _append_log(entry: dict) -> None:
    log = _load_log()
    log.append({**entry, "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
    if len(log) > 200:
        log = log[-200:]
    LOG_PATH.write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")


# ── Playwright helpers ─────────────────────────────────────────────────────────
async def _get_browser(playwright):
    """Launch persistent Chromium context with saved WhatsApp session."""
    browser = await playwright.chromium.launch_persistent_context(
        user_data_dir   = str(SESSION_DIR),
        headless        = False,          # must be visible for QR scan
        args            = ["--start-maximized"],
        viewport        = {"width": 1280, "height": 900},
        accept_downloads= True,
    )
    return browser


async def _wait_for_wa_load(page, timeout: int = 60) -> bool:
    """Wait until WhatsApp Web main UI is loaded (not QR screen)."""
    print("[WA] Waiting for WhatsApp Web to load...")
    try:
        # Wait for the search box or side panel — indicates logged-in state
        await page.wait_for_selector(
            '[data-testid="chat-list-search"], [data-testid="side"]',
            timeout=timeout * 1000
        )
        print("[WA] ✅ WhatsApp Web loaded")
        return True
    except Exception:
        print("[WA] ⚠️  WhatsApp Web did not load in time. Please scan QR code.")
        return False


async def _post_image_status(page, image_path: str, caption: str = "") -> str:
    """Post an image to WhatsApp Status."""
    img = Path(image_path)
    if not img.exists():
        return f"Image not found: {image_path}"

    try:
        # Navigate to Status tab
        status_btn = page.locator('[data-testid="status-tab"], [aria-label="Status"]')
        await status_btn.click(timeout=10000)
        await page.wait_for_timeout(1500)

        # Click the + / pencil / add status button
        add_btn = page.locator(
            '[data-testid="status-compose-btn"], '
            '[aria-label="Add status"], '
            'button[title="Add status"]'
        )
        await add_btn.click(timeout=8000)
        await page.wait_for_timeout(1000)

        # Look for the photo/video icon or file input
        file_input = page.locator('input[type="file"]').first
        await file_input.set_input_files(str(img))
        await page.wait_for_timeout(2000)

        # Add caption if provided
        if caption:
            caption_box = page.locator(
                '[data-testid="status-caption-input"], '
                '[aria-label="Add a caption"], '
                'div[contenteditable="true"]'
            ).last
            await caption_box.click(timeout=5000)
            await caption_box.type(caption, delay=30)
            await page.wait_for_timeout(500)

        # Send
        send_btn = page.locator(
            '[data-testid="send-btn"], '
            '[aria-label="Send"], '
            'button[title="Send"]'
        ).first
        await send_btn.click(timeout=8000)
        await page.wait_for_timeout(2500)

        _append_log({"action": "image_status", "file": str(img.name), "caption": caption[:80]})
        return f"✅ Image status posted: {img.name}"

    except Exception as e:
        return f"❌ Image status failed: {e}"


async def _post_video_status(page, video_path: str, caption: str = "") -> str:
    """Post a video to WhatsApp Status."""
    vid = Path(video_path)
    if not vid.exists():
        return f"Video not found: {video_path}"
    if vid.stat().st_size > 16 * 1024 * 1024:
        return "Video too large — WhatsApp status limit is 16 MB."

    try:
        status_btn = page.locator('[data-testid="status-tab"], [aria-label="Status"]')
        await status_btn.click(timeout=10000)
        await page.wait_for_timeout(1500)

        add_btn = page.locator(
            '[data-testid="status-compose-btn"], '
            '[aria-label="Add status"], '
            'button[title="Add status"]'
        )
        await add_btn.click(timeout=8000)
        await page.wait_for_timeout(1000)

        file_input = page.locator('input[type="file"]').first
        await file_input.set_input_files(str(vid))
        await page.wait_for_timeout(4000)  # videos take longer to process

        if caption:
            caption_box = page.locator(
                '[data-testid="status-caption-input"], '
                '[aria-label="Add a caption"], '
                'div[contenteditable="true"]'
            ).last
            await caption_box.click(timeout=5000)
            await caption_box.type(caption, delay=30)
            await page.wait_for_timeout(500)

        send_btn = page.locator(
            '[data-testid="send-btn"], '
            '[aria-label="Send"], '
            'button[title="Send"]'
        ).first
        await send_btn.click(timeout=8000)
        await page.wait_for_timeout(3000)

        _append_log({"action": "video_status", "file": str(vid.name), "caption": caption[:80]})
        return f"✅ Video status posted: {vid.name}"

    except Exception as e:
        return f"❌ Video status failed: {e}"


async def _run_whatsapp_action(action: str, **kwargs) -> str:
    """Async runner — opens WhatsApp Web, performs action, closes."""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return "Playwright not installed. Run: pip install playwright && playwright install chromium"

    async with async_playwright() as pw:
        ctx  = await _get_browser(pw)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        await page.goto(WA_WEB)
        loaded = await _wait_for_wa_load(page, timeout=90)

        if not loaded:
            await ctx.close()
            return (
                "WhatsApp Web did not load. "
                "Please scan the QR code in the browser window that opened, then try again."
            )

        if action == "image_status":
            result = await _post_image_status(
                page,
                image_path = kwargs.get("file_path", ""),
                caption    = kwargs.get("caption", ""),
            )
        elif action == "video_status":
            result = await _post_video_status(
                page,
                video_path = kwargs.get("file_path", ""),
                caption    = kwargs.get("caption", ""),
            )
        else:
            result = f"Unknown WhatsApp action: {action}"

        await page.wait_for_timeout(1500)
        await ctx.close()
        return result


# ── public entry point (sync wrapper) ─────────────────────────────────────────
def post_whatsapp_status(
    file_path: str,
    caption:   str  = "",
    is_video:  bool = False,
) -> str:
    """
    Sync wrapper — callable from JARVIS main thread.
    Posts image or video to WhatsApp Status via WhatsApp Web.
    """
    action = "video_status" if is_video else "image_status"
    try:
        return asyncio.run(_run_whatsapp_action(
            action,
            file_path = file_path,
            caption   = caption,
        ))
    except RuntimeError:
        # Already inside an event loop (e.g. called from async context)
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor() as pool:
            future = pool.submit(
                asyncio.run,
                _run_whatsapp_action(action, file_path=file_path, caption=caption)
            )
            return future.result(timeout=120)


def get_status_log(limit: int = 20) -> str:
    log = _load_log()
    if not log:
        return "No WhatsApp status posts logged yet."
    recent = log[-limit:][::-1]
    lines  = [
        f"[{e['timestamp']}] {e['action']} — {e.get('file','')} | {e.get('caption','')[:50]}"
        for e in recent
    ]
    return "\n".join(lines)

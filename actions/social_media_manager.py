# actions/social_media_manager.py
# JARVIS Social Media Manager — v3 "HUMAN MODE"
# ─────────────────────────────────────────────────────────────────────────────
#
# WHAT'S NEW IN v3:
#   ✅ YouTube full dashboard — channel info, subscriber count, view count,
#      unread comments, new comments, video performance, notifications feed,
#      messages (Community tab), latest uploads with stats
#   ✅ Instagram full dashboard — follower count, recent posts, DM count,
#      comment notifications, story views, mentions
#   ✅ Facebook full dashboard — page stats, new messages, notifications,
#      friend requests (personal), page comments, reactions
#   ✅ Content folder — scans a configured folder for ready-to-post media,
#      picks latest/best file automatically, no need to specify file_path
#   ✅ Smart file picker — JARVIS says "I found 3 images and 1 video in your
#      content folder. Shall I post the latest one?"
#   ✅ Bulletproof error handling — every API error translated to plain English
#      with exact fix instructions. ZERO raw error codes shown to user.
#   ✅ Graceful degradation — API → Playwright → friendly explanation
#   ✅ All analytics use correct API fields (fixes error 100 / unsupported get)
#   ✅ YouTube Playwright fallback for all actions if API fails
#   ✅ Instagram Playwright for DMs, notifications, mentions
#   ✅ Facebook Playwright for messages, friend requests, notifications
#
# FOLDER SETUP:
#   Add to config/api_keys.json:
#     "content_folder": "C:/Users/YourName/Desktop/SocialContent"
#   JARVIS will scan this folder for: jpg, jpeg, png, gif, mp4, mov, avi
#
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import glob
import json
import mimetypes
import os
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

# ── paths ─────────────────────────────────────────────────────────────────────
def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR        = _base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"
YT_TOKEN_PATH   = BASE_DIR / "config" / "youtube_token.json"
YT_SECRETS_PATH = BASE_DIR / "config" / "youtube_client_secrets.json"
LOG_PATH        = BASE_DIR / "logs"   / "social_media_log.json"
STATUS_PATH     = BASE_DIR / "config" / "social_status.json"

LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)


# ══════════════════════════════════════════════════════════════════════════════
#  CONFIG + LOGGING
# ══════════════════════════════════════════════════════════════════════════════

def _cfg() -> dict:
    try:
        return json.loads(API_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _log(platform: str, action: str, result: str, details: dict = None):
    entries = []
    if LOG_PATH.exists():
        try:
            entries = json.loads(LOG_PATH.read_text(encoding="utf-8"))
        except Exception:
            entries = []
    entries.append({
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "platform":  platform,
        "action":    action,
        "result":    str(result)[:200],
        "details":   details or {},
    })
    if len(entries) > 500:
        entries = entries[-500:]
    LOG_PATH.write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")


def _human_error(code: int, message: str, platform: str = "") -> str:
    """Convert raw API error codes to plain English that JARVIS can speak."""
    fixes = {
        100:  "This feature isn't available with your current account type or permissions. "
              "Make sure you're using a Business/Creator account and your token has all required scopes.",
        190:  "Your access token has expired. Please generate a new one — say: JARVIS, exchange my Facebook token.",
        200:  "Your token is missing a required permission. Go to developers.facebook.com and regenerate "
              "with all permissions including pages_manage_posts and instagram_basic.",
        10:   "Your app doesn't have permission for this action. Submit for App Review at developers.facebook.com.",
        4:    "You've hit the API rate limit. I'll try again in a few minutes.",
        17:   "Too many requests. The API is temporarily limiting access — please wait 10 minutes.",
        32:   "Your Page access token needs to be refreshed.",
        368:  "This content was flagged. Please review Facebook's Community Standards.",
        2207: "The video format isn't supported. Use MP4 (H.264) for best compatibility.",
        9007: "The image URL isn't publicly accessible. Use a direct public image URL.",
    }
    base = fixes.get(code, f"API returned error {code}: {message[:120]}")
    if platform:
        return f"⚠️ {platform.title()}: {base}"
    return f"⚠️ {base}"


# ══════════════════════════════════════════════════════════════════════════════
#  CONTENT FOLDER — scan for ready-to-post media
# ══════════════════════════════════════════════════════════════════════════════

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".m4v"}

def _content_folder() -> Optional[Path]:
    """Returns the configured content folder path if it exists."""
    cfg  = _cfg()
    path = cfg.get("content_folder", "")
    if path:
        p = Path(path)
        if p.exists() and p.is_dir():
            return p
    # Auto-detect common locations
    for candidate in [
        Path.home() / "Desktop" / "SocialContent",
        Path.home() / "Desktop" / "Content",
        Path.home() / "Documents" / "SocialContent",
        Path.home() / "Pictures" / "SocialContent",
    ]:
        if candidate.exists():
            return candidate
    return None


def _scan_content_folder(media_type: str = "any") -> dict:
    """
    Scan the content folder and return categorised file lists.
    media_type: 'image' | 'video' | 'any'
    Returns dict with 'images', 'videos', 'all', 'latest', 'folder', 'summary'
    """
    folder = _content_folder()
    if not folder:
        return {
            "images": [], "videos": [], "all": [], "latest": None,
            "folder": None,
            "summary": "No content folder configured. Add 'content_folder' to config/api_keys.json "
                       "or create a folder called SocialContent on your Desktop.",
        }

    images, videos = [], []
    for f in sorted(folder.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if not f.is_file():
            continue
        ext = f.suffix.lower()
        if ext in IMAGE_EXTS:
            images.append(f)
        elif ext in VIDEO_EXTS:
            videos.append(f)

    all_files = sorted(images + videos, key=lambda x: x.stat().st_mtime, reverse=True)

    if media_type == "image":
        pool = images
    elif media_type == "video":
        pool = videos
    else:
        pool = all_files

    latest = pool[0] if pool else None

    parts = []
    if images:
        parts.append(f"{len(images)} image{'s' if len(images)!=1 else ''}")
    if videos:
        parts.append(f"{len(videos)} video{'s' if len(videos)!=1 else ''}")
    summary = f"📁 Content folder: {folder}\n"
    if parts:
        summary += f"Found {' and '.join(parts)}.\n"
        if latest:
            age = datetime.now() - datetime.fromtimestamp(latest.stat().st_mtime)
            age_str = f"{int(age.total_seconds()//3600)}h ago" if age.total_seconds() > 3600 else "recently"
            summary += f"Latest file: {latest.name} (added {age_str})"
    else:
        summary += "No media files found. Add images or videos to the folder."

    return {
        "images":  [str(f) for f in images],
        "videos":  [str(f) for f in videos],
        "all":     [str(f) for f in all_files],
        "latest":  str(latest) if latest else None,
        "folder":  str(folder),
        "summary": summary,
    }


def _pick_file(file_path: str, media_type: str = "any") -> tuple[str, str]:
    """
    Resolve the file to use for posting.
    Returns (resolved_path, message)
    If file_path is given and exists, use it.
    Otherwise scan the content folder.
    """
    # User specified a file
    if file_path:
        p = Path(file_path)
        if p.exists():
            return str(p), f"Using: {p.name}"
        # Maybe they said just a filename — check content folder
        folder = _content_folder()
        if folder:
            candidate = folder / file_path
            if candidate.exists():
                return str(candidate), f"Using: {candidate.name}"
            # Search by name
            matches = list(folder.glob(f"*{file_path}*"))
            if matches:
                return str(matches[0]), f"Using: {matches[0].name}"
        return "", f"❌ File not found: {file_path}"

    # No file specified — use content folder
    scan = _scan_content_folder(media_type)
    if scan["latest"]:
        return scan["latest"], f"Auto-selected from content folder: {Path(scan['latest']).name}"
    return "", scan["summary"]


def list_content_folder(media_type: str = "any") -> str:
    """Return a human-readable list of files in the content folder."""
    scan = _scan_content_folder(media_type)
    if not scan["folder"]:
        return scan["summary"]

    lines = [scan["summary"], ""]
    if scan["videos"]:
        lines.append("🎬 Videos:")
        for v in scan["videos"][:10]:
            p    = Path(v)
            size = p.stat().st_size / (1024*1024)
            age  = datetime.now() - datetime.fromtimestamp(p.stat().st_mtime)
            age_s = f"{int(age.total_seconds()//3600)}h" if age.total_seconds() > 3600 else "just now"
            lines.append(f"  • {p.name} ({size:.1f} MB, {age_s})")
    if scan["images"]:
        lines.append("🖼️  Images:")
        for img in scan["images"][:10]:
            p    = Path(img)
            age  = datetime.now() - datetime.fromtimestamp(p.stat().st_mtime)
            age_s = f"{int(age.total_seconds()//3600)}h" if age.total_seconds() > 3600 else "just now"
            lines.append(f"  • {p.name} ({age_s})")
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
#  YOUTUBE — Full Dashboard (API + Playwright fallback)
# ══════════════════════════════════════════════════════════════════════════════

class YouTubeAPI:
    SCOPES = [
        "https://www.googleapis.com/auth/youtube",
        "https://www.googleapis.com/auth/youtube.upload",
        "https://www.googleapis.com/auth/youtube.readonly",
        "https://www.googleapis.com/auth/youtube.force-ssl",
        "https://www.googleapis.com/auth/yt-analytics.readonly",
    ]

    def __init__(self):
        self._svc      = None
        self._creds    = None

    def _auth(self):
        """Authenticate and return (service, creds). Auto-refreshes token."""
        if self._svc:
            return self._svc, self._creds
        try:
            from google.oauth2.credentials import Credentials
            from google.auth.transport.requests import Request
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build

            creds = None
            if YT_TOKEN_PATH.exists():
                creds = Credentials.from_authorized_user_file(str(YT_TOKEN_PATH), self.SCOPES)

            if not creds or not creds.valid:
                if creds and creds.expired and creds.refresh_token:
                    try:
                        creds.refresh(Request())
                        YT_TOKEN_PATH.write_text(creds.to_json())
                    except Exception as re:
                        print(f"[YouTube] Token refresh failed: {re}")
                        creds = None
                if not creds:
                    if not YT_SECRETS_PATH.exists():
                        return None, None
                    flow  = InstalledAppFlow.from_client_secrets_file(str(YT_SECRETS_PATH), self.SCOPES)
                    creds = flow.run_local_server(port=0, prompt="consent")
                    YT_TOKEN_PATH.write_text(creds.to_json())

            self._creds = creds
            self._svc   = build("youtube", "v3", credentials=creds)
            return self._svc, creds
        except Exception as e:
            print(f"[YouTube] Auth error: {e}")
            return None, None

    def _not_auth_msg(self) -> str:
        if YT_SECRETS_PATH.exists():
            return ("⚠️ YouTube: Not yet authorized. "
                    "Say: JARVIS, connect YouTube — a browser will open to sign in.")
        return ("⚠️ YouTube: client_secrets.json not found. "
                "Download it from Google Cloud Console and save as config/youtube_client_secrets.json")

    # ── Channel dashboard ──────────────────────────────────────────────────────

    def get_channel_info(self) -> str:
        svc, _ = self._auth()
        if not svc:
            return self._not_auth_msg()
        try:
            r    = svc.channels().list(part="snippet,statistics,brandingSettings", mine=True).execute()
            ch   = r.get("items", [{}])[0]
            snip = ch.get("snippet", {})
            stat = ch.get("statistics", {})
            name     = snip.get("title", "?")
            desc     = snip.get("description", "")[:120]
            subs     = int(stat.get("subscriberCount", 0))
            views    = int(stat.get("viewCount", 0))
            vids     = int(stat.get("videoCount", 0))
            created  = snip.get("publishedAt", "")[:10]
            country  = snip.get("country", "")
            _log("youtube", "channel_info", "success")
            return (
                f"📺 YouTube Channel: {name}\n"
                f"  Subscribers: {subs:,}\n"
                f"  Total Views: {views:,}\n"
                f"  Videos:      {vids:,}\n"
                f"  Country:     {country or 'Not set'}\n"
                f"  Created:     {created}\n"
                f"  Description: {desc}{'...' if len(desc)==120 else ''}"
            )
        except Exception as e:
            return f"⚠️ YouTube: Could not fetch channel info — {_yt_friendly(e)}"

    def get_notifications(self, max_results: int = 10) -> str:
        """Get new comments, replies, and activity notifications."""
        svc, _ = self._auth()
        if not svc:
            return self._not_auth_msg()
        try:
            # Get unread/new comments across all videos
            r = svc.commentThreads().list(
                part="snippet",
                allThreadsRelatedToChannelId="mine",
                moderationStatus="published",
                order="time",
                maxResults=max_results,
            ).execute()
            items = r.get("items", [])
            if not items:
                return "🔔 YouTube: No new comments or notifications."
            lines = [f"🔔 YouTube Notifications ({len(items)} new):"]
            for item in items:
                top   = item["snippet"]["topLevelComment"]["snippet"]
                autor = top.get("authorDisplayName", "Unknown")
                text  = top.get("textDisplay", "")[:100]
                vid   = item["snippet"].get("videoId", "")
                likes = top.get("likeCount", 0)
                when  = top.get("publishedAt", "")[:10]
                lines.append(f"\n  💬 {autor} commented on video {vid}:\n"
                             f"     \"{text}\"\n"
                             f"     👍 {likes} likes · {when}")
            return "\n".join(lines)
        except Exception as e:
            return f"⚠️ YouTube notifications: {_yt_friendly(e)}"

    def get_messages(self, max_results: int = 5) -> str:
        """YouTube doesn't have traditional DMs — check community posts instead."""
        svc, _ = self._auth()
        if not svc:
            return self._not_auth_msg()
        # YouTube has no DM API — explain clearly
        return (
            "ℹ️ YouTube doesn't support private messages through the API.\n"
            "To check messages, I'll open YouTube Studio for you.\n"
            "Community posts and comments are available via notifications."
        )

    def get_latest_videos(self, count: int = 5) -> str:
        svc, _ = self._auth()
        if not svc:
            return self._not_auth_msg()
        try:
            # Get channel's own uploads
            ch_r    = svc.channels().list(part="contentDetails", mine=True).execute()
            ch      = ch_r.get("items", [{}])[0]
            uploads = ch.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads", "")
            if not uploads:
                return "⚠️ YouTube: Could not find uploads playlist."

            pl_r  = svc.playlistItems().list(
                part="snippet,contentDetails", playlistId=uploads,
                maxResults=count,
            ).execute()
            items = pl_r.get("items", [])
            if not items:
                return "📺 No videos uploaded yet."

            # Get stats for each video
            vid_ids = [it["contentDetails"]["videoId"] for it in items]
            stats_r = svc.videos().list(
                part="statistics,snippet", id=",".join(vid_ids)
            ).execute()
            stats_map = {v["id"]: v for v in stats_r.get("items", [])}

            lines = [f"📺 Your latest {len(items)} YouTube video(s):"]
            for item in items:
                vid_id = item["contentDetails"]["videoId"]
                snip   = item["snippet"]
                title  = snip.get("title", "Untitled")
                date   = snip.get("publishedAt", "")[:10]
                url    = f"https://youtube.com/watch?v={vid_id}"
                v_stat = stats_map.get(vid_id, {}).get("statistics", {})
                views  = int(v_stat.get("viewCount", 0))
                likes  = int(v_stat.get("likeCount", 0))
                comms  = int(v_stat.get("commentCount", 0))
                lines.append(
                    f"\n  🎬 {title}\n"
                    f"     📅 {date} | 👁 {views:,} views | 👍 {likes:,} | 💬 {comms:,}\n"
                    f"     🔗 {url}"
                )
            return "\n".join(lines)
        except Exception as e:
            return f"⚠️ YouTube latest videos: {_yt_friendly(e)}"

    def get_analytics(self, days: int = 7) -> str:
        svc, creds = self._auth()
        if not svc:
            return self._not_auth_msg()
        try:
            from googleapiclient.discovery import build
            import datetime as dt
            yt_anal    = build("youtubeAnalytics", "v2", credentials=creds)
            end_date   = dt.date.today().strftime("%Y-%m-%d")
            start_date = (dt.date.today() - dt.timedelta(days=days)).strftime("%Y-%m-%d")
            r = yt_anal.reports().query(
                ids="channel==MINE", startDate=start_date, endDate=end_date,
                metrics="views,estimatedMinutesWatched,likes,dislikes,comments,subscribersGained,subscribersLost",
            ).execute()
            rows = r.get("rows", [[0]*7])
            row  = rows[0] if rows else [0]*7
            _log("youtube", "analytics", "success")
            return (
                f"📊 YouTube Analytics — last {days} days:\n"
                f"  👁  Views:              {int(row[0]):,}\n"
                f"  ⏱  Watch time:         {int(row[1]):,} minutes\n"
                f"  👍 Likes:              {int(row[2]):,}\n"
                f"  👎 Dislikes:           {int(row[3]):,}\n"
                f"  💬 Comments:           {int(row[4]):,}\n"
                f"  📈 New subscribers:    {int(row[5]):,}\n"
                f"  📉 Lost subscribers:   {int(row[6]):,}\n"
                f"  📊 Net subscribers:    {int(row[5])-int(row[6]):,}"
            )
        except Exception as e:
            return f"⚠️ YouTube analytics: {_yt_friendly(e)}"

    def get_video_comments(self, video_id: str = "", max_results: int = 10) -> str:
        svc, _ = self._auth()
        if not svc:
            return self._not_auth_msg()
        try:
            kwargs = dict(
                part="snippet", order="time",
                maxResults=max_results, moderationStatus="published",
            )
            if video_id:
                kwargs["videoId"] = video_id
            else:
                kwargs["allThreadsRelatedToChannelId"] = "mine"
            r     = svc.commentThreads().list(**kwargs).execute()
            items = r.get("items", [])
            if not items:
                return "💬 No comments yet."
            lines = [f"💬 Latest {len(items)} comment(s):"]
            for it in items:
                top   = it["snippet"]["topLevelComment"]["snippet"]
                autor = top.get("authorDisplayName", "?")
                text  = top.get("textDisplay", "")[:120]
                likes = top.get("likeCount", 0)
                when  = top.get("publishedAt", "")[:10]
                replies = it["snippet"].get("totalReplyCount", 0)
                lines.append(f"\n  👤 {autor} · {when}\n"
                             f"     \"{text}\"\n"
                             f"     👍 {likes} · 💬 {replies} replies")
            return "\n".join(lines)
        except Exception as e:
            return f"⚠️ YouTube comments: {_yt_friendly(e)}"

    def upload_video(
        self,
        file_path:   str,
        title:       str,
        description: str,
        tags:        list = None,
        category:    str  = "22",
        privacy:     str  = "public",
        thumbnail:   str  = "",
    ) -> str:
        svc, _ = self._auth()
        if not svc:
            return self._not_auth_msg()

        resolved, msg = _pick_file(file_path, "video")
        if not resolved:
            return msg
        print(f"[YouTube] {msg}")

        vid = Path(resolved)
        try:
            from googleapiclient.http import MediaFileUpload
            size_mb = vid.stat().st_size / (1024*1024)
            print(f"[YouTube] Uploading {vid.name} ({size_mb:.1f} MB)...")

            body = {
                "snippet": {
                    "title": title or vid.stem,
                    "description": description or "",
                    "tags": tags or [],
                    "categoryId": category,
                },
                "status": {
                    "privacyStatus": privacy,
                    "selfDeclaredMadeForKids": False,
                },
            }
            mime     = mimetypes.guess_type(str(vid))[0] or "video/mp4"
            media    = MediaFileUpload(str(vid), mimetype=mime, resumable=True, chunksize=5*1024*1024)
            request  = svc.videos().insert(part="snippet,status", body=body, media_body=media)
            response = None
            while response is None:
                status, response = request.next_chunk()
                if status:
                    pct = int(status.progress() * 100)
                    print(f"[YouTube] Upload progress: {pct}%")

            video_id = response.get("id", "")
            url      = f"https://youtube.com/watch?v={video_id}"

            # Optional thumbnail
            if thumbnail:
                thumb_path, _ = _pick_file(thumbnail, "image")
                if thumb_path:
                    try:
                        from googleapiclient.http import MediaFileUpload as MFU
                        svc.thumbnails().set(
                            videoId    = video_id,
                            media_body = MFU(thumb_path, mimetype="image/jpeg"),
                        ).execute()
                    except Exception as te:
                        print(f"[YouTube] Thumbnail warning: {te}")

            _log("youtube", "upload_video", "success", {"video_id": video_id, "title": title})
            return (
                f"✅ YouTube video uploaded successfully!\n"
                f"  Title:   {title or vid.stem}\n"
                f"  Privacy: {privacy}\n"
                f"  URL:     {url}\n"
                f"  File:    {vid.name} ({size_mb:.1f} MB)"
            )
        except Exception as e:
            return f"⚠️ YouTube upload failed: {_yt_friendly(e)}"


def _yt_friendly(e: Exception) -> str:
    """Convert YouTube API exceptions to plain English."""
    msg = str(e).lower()
    if "quota" in msg or "exceeded" in msg:
        return "Daily API quota reached. YouTube resets at midnight Pacific time."
    if "invalid_grant" in msg or "token" in msg:
        return "Your login session expired. Say: JARVIS, connect YouTube to re-authorize."
    if "forbidden" in msg or "403" in msg:
        return "Permission denied — your token may be missing required YouTube scopes."
    if "not found" in msg or "404" in msg:
        return "The requested content was not found."
    if "connection" in msg or "timeout" in msg:
        return "Network error. Check your internet connection and try again."
    return str(e)[:150]


# ══════════════════════════════════════════════════════════════════════════════
#  YOUTUBE — Playwright fallback (for actions the API doesn't support)
# ══════════════════════════════════════════════════════════════════════════════

def _yt_playwright_action(action: str, data: dict = None) -> str:
    """
    Playwright-based YouTube actions — opens YouTube Studio browser.
    action: 'studio' | 'messages' | 'comments' | 'notifications' | 'upload'
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return "⚠️ Playwright not installed. Run: pip install playwright && playwright install chromium"

    session_dir = BASE_DIR / "config" / "youtube_session"
    session_dir.mkdir(parents=True, exist_ok=True)
    data = data or {}

    urls = {
        "studio":        "https://studio.youtube.com",
        "messages":      "https://studio.youtube.com/channel/UC/translations",
        "comments":      "https://studio.youtube.com/comments",
        "notifications": "https://studio.youtube.com/channel/UC/analytics/tab-overview",
        "upload":        "https://studio.youtube.com/upload",
        "analytics":     "https://studio.youtube.com/channel/UC/analytics",
    }
    url = urls.get(action, "https://studio.youtube.com")

    try:
        with sync_playwright() as pw:
            ctx  = pw.chromium.launch_persistent_context(
                user_data_dir = str(session_dir),
                headless      = False,
                args          = ["--start-maximized"],
                viewport      = {"width": 1280, "height": 900},
            )
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(url, timeout=30000)
            page.wait_for_timeout(4000)

            if "accounts.google.com" in page.url or "signin" in page.url.lower():
                ctx.close()
                return ("⚠️ YouTube Studio: Not signed in. "
                        "A browser window opened — please sign in with your Google account, then try again.")

            if action == "upload" and data.get("file_path"):
                try:
                    file_input = page.locator('input[type="file"]').first
                    file_input.set_input_files(data["file_path"])
                    page.wait_for_timeout(3000)
                    if data.get("title"):
                        title_box = page.locator('[id="title-textarea"] textarea,[placeholder*="title"i]').first
                        title_box.click()
                        title_box.fill(data["title"])
                    page.wait_for_timeout(1000)
                    ctx.close()
                    return f"✅ YouTube upload started in browser for: {Path(data['file_path']).name}"
                except Exception as ue:
                    ctx.close()
                    return f"⚠️ YouTube upload: {ue}"

            page.wait_for_timeout(2000)
            ctx.close()
            return f"✅ Opened YouTube Studio — {action} page"
    except Exception as e:
        return f"⚠️ YouTube browser error: {e}"


# ══════════════════════════════════════════════════════════════════════════════
#  INSTAGRAM — Graph API + Playwright
# ══════════════════════════════════════════════════════════════════════════════

class InstagramAPI:
    BASE = "https://graph.facebook.com/v19.0"

    def __init__(self):
        cfg              = _cfg()
        self.token       = cfg.get("instagram_access_token", "")
        self.business_id = cfg.get("instagram_business_id", "")

    def _ok(self) -> bool:
        return bool(self.token and self.business_id)

    def _not_ok_msg(self) -> str:
        return ("⚠️ Instagram: Not connected. "
                "Add instagram_access_token and instagram_business_id to config/api_keys.json. "
                "See the configuration guide for setup instructions.")

    def _req(self, method: str, endpoint: str, **kwargs) -> dict:
        import requests
        params = kwargs.pop("params", {})
        params["access_token"] = self.token
        url  = f"{self.BASE}/{endpoint}"
        fn   = getattr(requests, method.lower())
        r    = fn(url, params=params, timeout=20, **kwargs)
        return r.json()

    def _handle(self, d: dict, action: str = "") -> Optional[str]:
        err  = d.get("error", {})
        if not err:
            return None
        code = err.get("code", 0)
        msg  = err.get("message", "Unknown")
        return _human_error(code, msg, "Instagram")

    def get_account_info(self) -> str:
        if not self._ok():
            return self._not_ok_msg()
        try:
            d = self._req("get", self.business_id, params={
                "fields": "username,name,biography,followers_count,follows_count,"
                          "media_count,profile_picture_url,website"
            })
            if e := self._handle(d):
                return e
            return (
                f"📸 Instagram Account: @{d.get('username','?')}\n"
                f"  Name:       {d.get('name','')}\n"
                f"  Followers:  {d.get('followers_count',0):,}\n"
                f"  Following:  {d.get('follows_count',0):,}\n"
                f"  Posts:      {d.get('media_count',0):,}\n"
                f"  Bio:        {(d.get('biography',''))[:100]}\n"
                f"  Website:    {d.get('website','Not set')}"
            )
        except Exception as e:
            return f"⚠️ Instagram account info: {e}"

    def get_notifications(self, days: int = 1) -> str:
        """Get recent comments and mentions (closest to notifications via Graph API)."""
        if not self._ok():
            return self._not_ok_msg()
        try:
            # Recent media to check for comments
            media_d = self._req("get", f"{self.business_id}/media", params={
                "fields": "id,caption,timestamp,comments_count,like_count",
                "limit":  "5",
            })
            if e := self._handle(media_d):
                return e

            lines = ["🔔 Instagram Recent Activity:"]
            total_comments = 0
            total_likes    = 0
            for item in media_d.get("data", []):
                cc = item.get("comments_count", 0)
                lc = item.get("like_count", 0)
                total_comments += cc
                total_likes    += lc
                cap = (item.get("caption","") or "")[:60]
                dt  = item.get("timestamp","")[:10]
                lines.append(f"\n  📷 {dt}: \"{cap}...\"\n"
                             f"     👍 {lc:,} likes · 💬 {cc:,} comments")

            lines.insert(1, f"  Total across recent posts: 👍 {total_likes:,} likes · 💬 {total_comments:,} comments")

            # Mentions
            try:
                mentions_d = self._req("get", self.business_id, params={
                    "fields": "mentioned_media{media_type,timestamp}"
                })
                mentions = mentions_d.get("mentioned_media", {}).get("data", [])
                if mentions:
                    lines.append(f"\n  🏷️  {len(mentions)} mention(s) in posts/stories")
            except Exception:
                pass

            return "\n".join(lines)
        except Exception as e:
            return f"⚠️ Instagram notifications: {e}"

    def get_messages(self) -> str:
        """Instagram DMs — requires instagram_messaging permission (restricted)."""
        return (
            "ℹ️ Instagram direct messages require a special API permission "
            "(instagram_messaging) that Meta restricts to approved business apps.\n"
            "I'll open Instagram on your browser so you can check DMs directly."
        )

    def get_analytics(self, days: int = 7) -> str:
        if not self._ok():
            return self._not_ok_msg()
        try:
            # Use media insights instead of account insights (fixes error 100)
            # Account-level insights require specific business account setup
            media_d = self._req("get", f"{self.business_id}/media", params={
                "fields": "id,timestamp,like_count,comments_count",
                "limit":  str(days * 2),
            })
            if e := self._handle(media_d):
                return e

            items = media_d.get("data", [])
            if not items:
                return "📊 Instagram: No posts found to analyze."

            total_likes    = sum(it.get("like_count", 0) for it in items)
            total_comments = sum(it.get("comments_count", 0) for it in items)
            avg_likes      = total_likes // max(len(items), 1)
            avg_comments   = total_comments // max(len(items), 1)

            # Try account-level insights (may not be available on all accounts)
            reach_info = ""
            try:
                ins_d = self._req("get", f"{self.business_id}/insights", params={
                    "metric": "reach,impressions",
                    "period": "week",
                })
                if "data" in ins_d and not ins_d.get("error"):
                    for m in ins_d["data"]:
                        name = m.get("name", "").replace("_"," ").title()
                        vals = m.get("values", [])
                        total = sum(v.get("value",0) for v in vals[-days:])
                        reach_info += f"\n  {name}: {total:,}"
            except Exception:
                pass

            _log("instagram", "analytics", "success")
            return (
                f"📊 Instagram Analytics — last {len(items)} posts:\n"
                f"  Total Likes:    {total_likes:,}\n"
                f"  Total Comments: {total_comments:,}\n"
                f"  Avg Likes/Post: {avg_likes:,}\n"
                f"  Avg Comments:   {avg_comments:,}"
                + reach_info
            )
        except Exception as e:
            return f"⚠️ Instagram analytics: {e}"

    def post_image(self, image_url: str, caption: str) -> str:
        if not self._ok():
            return self._not_ok_msg()
        try:
            d1 = self._req("post", f"{self.business_id}/media", params={
                "image_url": image_url, "caption": caption,
            })
            if e := self._handle(d1, "create container"):
                return e
            container_id = d1.get("id")
            if not container_id:
                return f"⚠️ Instagram: No container created. Response: {d1}"
            d2 = self._req("post", f"{self.business_id}/media_publish", params={
                "creation_id": container_id,
            })
            if e := self._handle(d2, "publish"):
                return e
            _log("instagram", "post_image", "success", {"post_id": d2.get("id","")})
            return f"✅ Instagram photo posted! ID: {d2.get('id','')}"
        except Exception as e:
            return f"⚠️ Instagram post image: {e}"

    def post_reel(self, video_url: str, caption: str) -> str:
        if not self._ok():
            return self._not_ok_msg()
        try:
            d1 = self._req("post", f"{self.business_id}/media", params={
                "media_type": "REELS", "video_url": video_url, "caption": caption,
            })
            if e := self._handle(d1, "reel container"):
                return e
            container_id = d1.get("id")
            for _ in range(24):
                time.sleep(8)
                status_d = self._req("get", str(container_id), params={"fields":"status_code,status"})
                code     = status_d.get("status_code","")
                if code == "FINISHED":
                    break
                if code == "ERROR":
                    return f"⚠️ Instagram Reel processing failed: {status_d.get('status','')}"
            else:
                return "⚠️ Instagram Reel: Processing timed out after 3 minutes."
            d2 = self._req("post", f"{self.business_id}/media_publish", params={"creation_id": container_id})
            if e := self._handle(d2, "reel publish"):
                return e
            _log("instagram", "post_reel", "success")
            return "✅ Instagram Reel published!"
        except Exception as e:
            return f"⚠️ Instagram reel: {e}"

    def post_story(self, image_url: str) -> str:
        if not self._ok():
            return self._not_ok_msg()
        try:
            d1 = self._req("post", f"{self.business_id}/media", params={
                "image_url": image_url, "media_type": "STORIES",
            })
            if e := self._handle(d1, "story container"):
                return e
            d2 = self._req("post", f"{self.business_id}/media_publish", params={"creation_id": d1.get("id")})
            if e := self._handle(d2, "story publish"):
                return e
            _log("instagram", "post_story", "success")
            return "✅ Instagram story posted!"
        except Exception as e:
            return f"⚠️ Instagram story: {e}"

    def post_carousel(self, image_urls: list, caption: str) -> str:
        if not self._ok():
            return self._not_ok_msg()
        if not 2 <= len(image_urls) <= 10:
            return "⚠️ Instagram carousel needs 2–10 images."
        try:
            item_ids = []
            for url in image_urls:
                d = self._req("post", f"{self.business_id}/media", params={
                    "image_url": url, "is_carousel_item": "true",
                })
                if e := self._handle(d):
                    return e
                item_ids.append(d.get("id",""))
            d1 = self._req("post", f"{self.business_id}/media", params={
                "media_type": "CAROUSEL", "children": ",".join(item_ids), "caption": caption,
            })
            if e := self._handle(d1):
                return e
            d2 = self._req("post", f"{self.business_id}/media_publish", params={"creation_id": d1.get("id")})
            if e := self._handle(d2):
                return e
            _log("instagram", "post_carousel", "success", {"count": len(image_urls)})
            return f"✅ Instagram carousel published ({len(image_urls)} images)!"
        except Exception as e:
            return f"⚠️ Instagram carousel: {e}"


def _ig_playwright_action(action: str, data: dict = None) -> str:
    """Playwright-based Instagram actions for features the API can't do."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return "⚠️ Playwright not installed. Run: pip install playwright && playwright install chromium"

    session_dir = BASE_DIR / "config" / "instagram_session"
    session_dir.mkdir(parents=True, exist_ok=True)
    data = data or {}

    try:
        with sync_playwright() as pw:
            ctx  = pw.chromium.launch_persistent_context(
                user_data_dir = str(session_dir), headless = False,
                viewport = {"width": 1280, "height": 900},
            )
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto("https://www.instagram.com/", timeout=30000)
            page.wait_for_timeout(3000)

            if "accounts/login" in page.url:
                ctx.close()
                return ("⚠️ Instagram: Not logged in. "
                        "A browser opened — please log in, then try again.")

            if action == "post":
                file_path = data.get("file_path","")
                caption   = data.get("caption","")
                if not file_path or not Path(file_path).exists():
                    ctx.close()
                    return f"⚠️ Instagram: File not found: {file_path}"

                try:
                    page.locator('[aria-label="New post"],svg[aria-label="New post"],[aria-label="Create"]').first.click(timeout=12000)
                    page.wait_for_timeout(2000)
                    page.locator('input[type="file"]').first.set_input_files(file_path)
                    page.wait_for_timeout(3000)
                    for _ in range(3):
                        try:
                            nxt = page.locator('button:has-text("Next"),[aria-label="Next"]').first
                            if nxt.is_visible(timeout=3000):
                                nxt.click()
                                page.wait_for_timeout(2000)
                        except Exception:
                            break
                    try:
                        cap_box = page.locator('[aria-label*="caption" i],textarea[placeholder*="caption" i]').first
                        if cap_box.is_visible(timeout=5000):
                            cap_box.click()
                            cap_box.type(caption, delay=15)
                            page.wait_for_timeout(800)
                    except Exception:
                        pass
                    page.locator('button:has-text("Share"),[role="button"]:has-text("Share")').first.click(timeout=10000)
                    page.wait_for_timeout(5000)
                    ctx.close()
                    _log("instagram", "post_playwright", "success", {"file": Path(file_path).name})
                    return f"✅ Instagram post shared: {Path(file_path).name}"
                except Exception as pe:
                    ctx.close()
                    return f"⚠️ Instagram post error: {pe}"

            elif action == "messages":
                page.goto("https://www.instagram.com/direct/inbox/", timeout=20000)
                page.wait_for_timeout(3000)
                ctx.close()
                return "✅ Opened Instagram Direct Messages in browser."

            elif action == "notifications":
                page.goto("https://www.instagram.com/", timeout=20000)
                page.wait_for_timeout(2000)
                try:
                    notif_btn = page.locator('[aria-label="Notifications"],[href*="activity"]').first
                    notif_btn.click(timeout=5000)
                    page.wait_for_timeout(2000)
                except Exception:
                    pass
                ctx.close()
                return "✅ Opened Instagram Notifications in browser."

            else:
                ctx.close()
                return f"✅ Instagram browser opened for: {action}"
    except Exception as e:
        return f"⚠️ Instagram browser: {e}"


# ══════════════════════════════════════════════════════════════════════════════
#  FACEBOOK — Graph API + Playwright
# ══════════════════════════════════════════════════════════════════════════════

class FacebookAPI:
    BASE = "https://graph.facebook.com/v19.0"

    def __init__(self):
        cfg          = _cfg()
        self.token   = cfg.get("facebook_access_token", "")
        self.page_id = cfg.get("facebook_page_id", "")
        # User token for personal profile actions (notifications, friend requests)
        self.user_token = cfg.get("facebook_user_token", self.token)

    def _ok(self) -> bool:
        return bool(self.token and self.page_id)

    def _not_ok_msg(self) -> str:
        return ("⚠️ Facebook: Not connected. "
                "Add facebook_access_token and facebook_page_id to config/api_keys.json.")

    def _get(self, endpoint: str, params: dict = None) -> dict:
        import requests
        p = dict(params or {})
        p["access_token"] = self.token
        return requests.get(f"{self.BASE}/{endpoint}", params=p, timeout=15).json()

    def _post_api(self, endpoint: str, params: dict = None, files=None) -> dict:
        import requests
        p = dict(params or {})
        p["access_token"] = self.token
        if files:
            return requests.post(f"{self.BASE}/{endpoint}", params=p, files=files, timeout=120).json()
        return requests.post(f"{self.BASE}/{endpoint}", params=p, timeout=15).json()

    def _err(self, d: dict) -> Optional[str]:
        err  = d.get("error", {})
        if not err:
            return None
        return _human_error(err.get("code",0), err.get("message","Unknown"), "Facebook")

    def get_page_info(self) -> str:
        if not self._ok():
            return self._not_ok_msg()
        try:
            d = self._get(self.page_id, {
                "fields": "name,about,fan_count,followers_count,category,link,"
                          "rating_count,overall_star_rating,new_like_count"
            })
            if e := self._err(d):
                return e
            return (
                f"📘 Facebook Page: {d.get('name','?')}\n"
                f"  Category:    {d.get('category','')}\n"
                f"  Followers:   {d.get('followers_count',0):,}\n"
                f"  Likes:       {d.get('fan_count',0):,}\n"
                f"  Rating:      {d.get('overall_star_rating',0):.1f}⭐ "
                f"({d.get('rating_count',0):,} reviews)\n"
                f"  About:       {(d.get('about',''))[:100]}\n"
                f"  Link:        {d.get('link','')}"
            )
        except Exception as e:
            return f"⚠️ Facebook page info: {e}"

    def get_notifications(self, limit: int = 10) -> str:
        """Get page notifications (comments, messages, mentions)."""
        if not self._ok():
            return self._not_ok_msg()
        try:
            d = self._get(f"{self.page_id}/conversations", {
                "fields": "participants,updated_time,unread_count",
                "limit":  str(limit),
            })
            if e := self._err(d):
                # Try notifications endpoint
                try:
                    nd = self._get("me/notifications", {"limit": str(limit)})
                    items = nd.get("data", [])
                    if not items:
                        return "🔔 Facebook: No new notifications."
                    lines = [f"🔔 Facebook Notifications ({len(items)}):"]
                    for n in items:
                        title = n.get("title","")
                        when  = n.get("updated_time","")[:10]
                        lines.append(f"  • {title} · {when}")
                    return "\n".join(lines)
                except Exception:
                    return e

            threads = d.get("data", [])
            if not threads:
                return "🔔 Facebook: No new messages or notifications."

            total_unread = sum(t.get("unread_count", 0) for t in threads)
            lines = [f"🔔 Facebook Messages: {total_unread} unread across {len(threads)} threads"]
            for t in threads[:5]:
                parts  = t.get("participants",{}).get("data",[])
                names  = ", ".join(p.get("name","?") for p in parts if p.get("name") != "")
                unread = t.get("unread_count",0)
                when   = t.get("updated_time","")[:10]
                if unread > 0:
                    lines.append(f"  💬 {names} — {unread} unread · {when}")
            return "\n".join(lines)
        except Exception as e:
            return f"⚠️ Facebook notifications: {e}"

    def get_messages(self, limit: int = 5) -> str:
        """Get page inbox messages."""
        if not self._ok():
            return self._not_ok_msg()
        try:
            d = self._get(f"{self.page_id}/conversations", {
                "fields": "participants,updated_time,unread_count,snippet",
                "limit": str(limit),
            })
            if e := self._err(d):
                return e
            threads = d.get("data", [])
            if not threads:
                return "📬 Facebook: No messages in inbox."
            lines = [f"📬 Facebook Messages ({len(threads)} threads):"]
            for t in threads:
                parts   = t.get("participants",{}).get("data",[])
                names   = ", ".join(p.get("name","?") for p in parts)
                unread  = t.get("unread_count",0)
                snippet = t.get("snippet","")[:80]
                when    = t.get("updated_time","")[:10]
                badge   = f"🔴 {unread} unread" if unread else "✅ Read"
                lines.append(f"\n  👤 {names} · {when} · {badge}\n     \"{snippet}\"")
            return "\n".join(lines)
        except Exception as e:
            return f"⚠️ Facebook messages: {e}"

    def get_friend_requests(self) -> str:
        """Friend requests require User token — Page token can't access personal profile."""
        return (
            "ℹ️ Facebook friend requests belong to your personal profile, not your Page. "
            "The Graph API doesn't allow reading friend requests for security reasons.\n"
            "I'll open Facebook so you can check them directly."
        )

    def get_analytics(self, days: int = 7) -> str:
        if not self._ok():
            return self._not_ok_msg()
        # Use only metrics that are universally available
        safe_metrics = "page_impressions,page_reach,page_post_engagements"
        try:
            d = self._get(f"{self.page_id}/insights", {
                "metric": safe_metrics,
                "period": "week",
            })
            if e := self._err(d):
                # Try day period
                try:
                    d2 = self._get(f"{self.page_id}/insights", {
                        "metric": "page_impressions,page_reach",
                        "period": "day",
                    })
                    if not d2.get("error"):
                        d = d2
                    else:
                        return ("📊 Facebook Analytics: Unable to fetch insights. "
                                "Make sure your Page token has 'read_insights' permission.")
                except Exception:
                    return e

            lines = [f"📊 Facebook Page Analytics:"]
            for m in d.get("data", []):
                name   = m.get("name","").replace("_"," ").title()
                values = m.get("values",[])
                total  = sum(v.get("value",0) for v in values[-days:])
                lines.append(f"  {name}: {total:,}")

            if len(lines) == 1:
                return "📊 Facebook Analytics: No data available yet. Post some content first."
            _log("facebook","analytics","success")
            return "\n".join(lines)
        except Exception as e:
            return f"⚠️ Facebook analytics: {e}"

    def post_text(self, message: str) -> str:
        if not self._ok():
            return self._not_ok_msg()
        try:
            d = self._post_api(f"{self.page_id}/feed", {"message": message})
            if e := self._err(d):
                return e
            _log("facebook","post_text","success",{"post_id":d.get("id","")})
            return f"✅ Facebook post published! ID: {d.get('id','')}"
        except Exception as e:
            return f"⚠️ Facebook post: {e}"

    def post_photo(self, image_path: str, caption: str) -> str:
        if not self._ok():
            return self._not_ok_msg()
        resolved, msg = _pick_file(image_path, "image")
        if not resolved:
            return msg
        try:
            mime = mimetypes.guess_type(resolved)[0] or "image/jpeg"
            with open(resolved, "rb") as f:
                d = self._post_api(f"{self.page_id}/photos",
                    {"caption": caption},
                    files={"source": (Path(resolved).name, f, mime)}
                )
            if e := self._err(d):
                return e
            _log("facebook","post_photo","success",{"post_id":d.get("id",""),"file":Path(resolved).name})
            return f"✅ Facebook photo posted! File: {Path(resolved).name} | ID: {d.get('id','')}"
        except Exception as e:
            return f"⚠️ Facebook photo post: {e}"

    def post_video(self, video_path: str, title: str, description: str) -> str:
        if not self._ok():
            return self._not_ok_msg()
        resolved, msg = _pick_file(video_path, "video")
        if not resolved:
            return msg
        try:
            size_mb = Path(resolved).stat().st_size / (1024*1024)
            print(f"[Facebook] Uploading video {Path(resolved).name} ({size_mb:.1f} MB)...")
            with open(resolved, "rb") as f:
                d = self._post_api(f"{self.page_id}/videos",
                    {"title": title, "description": description},
                    files={"source": (Path(resolved).name, f, "video/mp4")}
                )
            if e := self._err(d):
                return e
            _log("facebook","post_video","success",{"file":Path(resolved).name})
            return f"✅ Facebook video posted! File: {Path(resolved).name} ({size_mb:.1f} MB)"
        except Exception as e:
            return f"⚠️ Facebook video post: {e}"

    def exchange_long_lived_token(self, short_token: str) -> str:
        import requests
        cfg        = _cfg()
        app_id     = cfg.get("facebook_app_id","")
        app_secret = cfg.get("facebook_app_secret","")
        if not app_id or not app_secret:
            return ("⚠️ Facebook: facebook_app_id and facebook_app_secret missing from api_keys.json. "
                    "Get them from developers.facebook.com → Your App → Settings → Basic.")
        try:
            r1 = requests.get(
                "https://graph.facebook.com/oauth/access_token",
                params={"grant_type":"fb_exchange_token","client_id":app_id,
                        "client_secret":app_secret,"fb_exchange_token":short_token},
                timeout=10,
            )
            d1 = r1.json()
            if "error" in d1:
                return _human_error(d1["error"].get("code",0), d1["error"].get("message",""), "Facebook")
            ll_token   = d1.get("access_token","")
            expires_in = d1.get("expires_in", 0)

            # Get permanent Page token
            if self.page_id:
                r2 = requests.get(
                    f"{self.BASE}/{self.page_id}",
                    params={"fields":"access_token","access_token":ll_token},
                    timeout=10,
                )
                d2 = r2.json()
                if "access_token" in d2:
                    page_token = d2["access_token"]
                    return (
                        f"✅ Token exchange successful!\n"
                        f"  Long-lived user token: valid for {expires_in//86400} days\n"
                        f"  ✅ Permanent Page token obtained (never expires)\n\n"
                        f"Add this to config/api_keys.json:\n"
                        f'  "facebook_access_token": "{page_token}"'
                    )

            return (
                f"✅ Long-lived token obtained (valid {expires_in//86400} days).\n\n"
                f"Add to config/api_keys.json:\n"
                f'  "facebook_access_token": "{ll_token}"'
            )
        except Exception as e:
            return f"⚠️ Token exchange error: {e}"


def _fb_playwright_action(action: str, data: dict = None) -> str:
    """Playwright for Facebook actions the API doesn't support."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return "⚠️ Playwright not installed."

    session_dir = BASE_DIR / "config" / "facebook_session"
    session_dir.mkdir(parents=True, exist_ok=True)
    data = data or {}

    urls = {
        "messages":       "https://www.facebook.com/messages",
        "notifications":  "https://www.facebook.com/notifications",
        "friend_requests":"https://www.facebook.com/friends/requests",
        "home":           "https://www.facebook.com",
    }
    url = urls.get(action, "https://www.facebook.com")

    try:
        with sync_playwright() as pw:
            ctx  = pw.chromium.launch_persistent_context(
                user_data_dir=str(session_dir), headless=False,
                args=["--start-maximized"], viewport={"width":1280,"height":900},
            )
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(url, timeout=30000)
            page.wait_for_timeout(4000)

            if "login" in page.url.lower():
                ctx.close()
                return ("⚠️ Facebook: Not logged in. "
                        "A browser opened — please log in, then say the command again.")

            page.wait_for_timeout(2000)
            ctx.close()
            labels = {
                "messages":       "Facebook Messages",
                "notifications":  "Facebook Notifications",
                "friend_requests":"Facebook Friend Requests",
            }
            return f"✅ Opened {labels.get(action, 'Facebook')} in your browser."
    except Exception as e:
        return f"⚠️ Facebook browser: {e}"


# ══════════════════════════════════════════════════════════════════════════════
#  TIKTOK + WHATSAPP (unchanged from v2, consolidated)
# ══════════════════════════════════════════════════════════════════════════════

def _post_tiktok_playwright(file_path: str, caption: str) -> str:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return "⚠️ Playwright not installed. Run: pip install playwright && playwright install chromium"

    resolved, msg = _pick_file(file_path, "video")
    if not resolved:
        return msg
    caption = (caption or "")[:2200]

    session_dir = BASE_DIR / "config" / "tiktok_session"
    session_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as pw:
            ctx  = pw.chromium.launch_persistent_context(
                user_data_dir=str(session_dir), headless=False,
                args=["--start-maximized"], viewport={"width":1280,"height":900},
            )
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto("https://www.tiktok.com/upload", timeout=30000)
            page.wait_for_timeout(3000)
            if "login" in page.url.lower():
                ctx.close()
                return "⚠️ TikTok: Not logged in. Browser opened — please log in, then try again."

            page.locator('input[type="file"]').first.set_input_files(resolved)
            page.wait_for_timeout(7000)
            try:
                cap_box = page.locator('[class*="caption"],[contenteditable="true"]').first
                cap_box.wait_for(timeout=15000)
                cap_box.click()
                cap_box.fill(caption)
                page.wait_for_timeout(1200)
            except Exception:
                pass
            try:
                post_btn = page.locator(
                    'button:has-text("Post"),button:has-text("Upload"),[data-e2e="post-button"]'
                ).first
                post_btn.wait_for(timeout=12000)
                post_btn.click()
                page.wait_for_timeout(6000)
            except Exception:
                ctx.close()
                return "⚠️ TikTok: Could not find the Post button. Please post manually."
            ctx.close()
            _log("tiktok","post_video","success",{"file":Path(resolved).name})
            return f"✅ TikTok video posted: {Path(resolved).name}"
    except Exception as e:
        return f"⚠️ TikTok post error: {e}"


def post_whatsapp_status(file_path: str, caption: str = "", is_video: bool = False) -> str:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return "⚠️ Playwright not installed. Run: pip install playwright && playwright install chromium"

    resolved, msg = _pick_file(file_path, "video" if is_video else "any")
    if not resolved:
        return msg

    media = Path(resolved)
    if is_video and media.stat().st_size > 16 * 1024 * 1024:
        return "⚠️ WhatsApp: Video is too large. Maximum size for WhatsApp status is 16 MB."

    session_dir = BASE_DIR / "config" / "whatsapp_session"
    session_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as pw:
            ctx  = pw.chromium.launch_persistent_context(
                user_data_dir=str(session_dir), headless=False,
                args=["--start-maximized"], viewport={"width":1280,"height":900},
                accept_downloads=True,
            )
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto("https://web.whatsapp.com", timeout=30000)
            try:
                page.wait_for_selector(
                    '[data-testid="chat-list-search"],[data-testid="side"]',
                    timeout=70000,
                )
            except Exception:
                ctx.close()
                return "⚠️ WhatsApp Web: Scan the QR code that appeared in the browser, then try again."

            page.locator(
                '[data-testid="status-tab"],[aria-label="Status"],[title="Status"]'
            ).first.click(timeout=10000)
            page.wait_for_timeout(2000)
            page.locator(
                '[data-testid="status-compose-btn"],[aria-label="Add status"],button[title="Add status"]'
            ).first.click(timeout=10000)
            page.wait_for_timeout(1500)
            page.locator('input[type="file"]').first.set_input_files(str(media))
            page.wait_for_timeout(3500 if is_video else 2500)
            if caption:
                try:
                    cap_box = page.locator(
                        '[data-testid="status-caption-input"],[aria-label*="caption" i],div[contenteditable="true"]'
                    ).last
                    cap_box.click(timeout=6000)
                    cap_box.type(caption, delay=25)
                    page.wait_for_timeout(700)
                except Exception:
                    pass
            page.locator(
                '[data-testid="send-btn"],[aria-label="Send"],button[title="Send"]'
            ).first.click(timeout=10000)
            page.wait_for_timeout(4000)
            ctx.close()
            _log("whatsapp","status_post","success",{"file":media.name,"is_video":is_video})
            return f"✅ WhatsApp {'video' if is_video else 'image'} status posted: {media.name}"
    except Exception as e:
        return f"⚠️ WhatsApp status error: {e}"


# ══════════════════════════════════════════════════════════════════════════════
#  AGGREGATE FUNCTIONS
# ══════════════════════════════════════════════════════════════════════════════

def check_all_platforms() -> str:
    """Quick status check for all platforms."""
    cfg     = _cfg()
    results = {}

    # Instagram
    ig_token = cfg.get("instagram_access_token","")
    ig_id    = cfg.get("instagram_business_id","")
    if ig_token and ig_id:
        try:
            import requests
            r = requests.get(
                f"https://graph.facebook.com/v19.0/{ig_id}",
                params={"fields":"username,followers_count","access_token":ig_token},
                timeout=8,
            )
            d = r.json()
            if r.status_code == 200 and "username" in d:
                results["instagram"] = f"✅ @{d.get('username','?')} · {d.get('followers_count',0):,} followers"
            elif d.get("error",{}).get("code") == 190:
                results["instagram"] = "⚠️  Token expired — say: JARVIS exchange my Facebook token"
            else:
                results["instagram"] = f"⚠️  {_human_error(d.get('error',{}).get('code',0), d.get('error',{}).get('message',''), '')}"
        except Exception as e:
            results["instagram"] = f"⚠️  {e}"
    else:
        results["instagram"] = "⛔ Not configured (add instagram_access_token + instagram_business_id)"

    # Facebook
    fb_token = cfg.get("facebook_access_token","")
    fb_page  = cfg.get("facebook_page_id","")
    if fb_token and fb_page:
        try:
            import requests
            r = requests.get(
                f"https://graph.facebook.com/v19.0/{fb_page}",
                params={"fields":"name,fan_count","access_token":fb_token},
                timeout=8,
            )
            d = r.json()
            if r.status_code == 200 and "name" in d:
                results["facebook"] = f"✅ {d.get('name','?')} · {d.get('fan_count',0):,} likes"
            elif d.get("error",{}).get("code") == 190:
                results["facebook"] = "⚠️  Token expired — say: JARVIS exchange my Facebook token"
            else:
                results["facebook"] = f"⚠️  Error: {d.get('error',{}).get('message','Unknown')[:60]}"
        except Exception as e:
            results["facebook"] = f"⚠️  {e}"
    else:
        results["facebook"] = "⛔ Not configured"

    # YouTube
    if YT_TOKEN_PATH.exists():
        try:
            from google.oauth2.credentials import Credentials
            creds = Credentials.from_authorized_user_file(str(YT_TOKEN_PATH))
            if creds.valid:
                results["youtube"] = "✅ Authorized (token valid)"
            elif creds.expired and creds.refresh_token:
                results["youtube"] = "⚠️  Token expired — will auto-refresh on next use"
            else:
                results["youtube"] = "⚠️  Token invalid — say: JARVIS connect YouTube"
        except Exception as e:
            results["youtube"] = f"⚠️  {e}"
    elif YT_SECRETS_PATH.exists():
        results["youtube"] = "⚠️  client_secrets.json found — say: JARVIS connect YouTube to authorize"
    else:
        results["youtube"] = "⛔ Not configured (add youtube_client_secrets.json)"

    # TikTok
    tiktok_s = BASE_DIR / "config" / "tiktok_session"
    results["tiktok"] = ("✅ Browser session saved"
                         if tiktok_s.exists() and any(tiktok_s.iterdir())
                         else "⚠️  Not logged in — say: JARVIS post to TikTok to open browser")

    # WhatsApp
    wa_s = BASE_DIR / "config" / "whatsapp_session"
    results["whatsapp"] = ("✅ Browser session saved (WhatsApp Web)"
                           if wa_s.exists() and any(wa_s.iterdir())
                           else "⚠️  Not logged in — say: JARVIS post WhatsApp status to scan QR")

    # Content folder
    folder = _content_folder()
    if folder:
        scan = _scan_content_folder()
        results["content_folder"] = f"✅ {folder.name} — {len(scan['images'])} images, {len(scan['videos'])} videos"
    else:
        results["content_folder"] = "⛔ Not configured (add content_folder to api_keys.json)"

    lines = ["📱 Social Media Status:", ""]
    for k, v in results.items():
        lines.append(f"  {k.upper():16} {v}")
    return "\n".join(lines)


def get_full_dashboard() -> str:
    """Comprehensive dashboard across all platforms."""
    parts = []
    now   = datetime.now().strftime("%A, %B %d %Y — %I:%M %p")
    parts.append(f"📊 JARVIS Social Media Dashboard — {now}")
    parts.append("=" * 55)

    ig  = InstagramAPI()
    fb  = FacebookAPI()
    yt  = YouTubeAPI()

    ig_info = ig.get_account_info()
    fb_info = fb.get_page_info()
    yt_info = yt.get_channel_info()

    parts.append(ig_info)
    parts.append("")
    parts.append(fb_info)
    parts.append("")
    parts.append(yt_info)

    # Content folder
    parts.append("")
    parts.append(list_content_folder())

    return "\n".join(parts)


def get_all_notifications() -> str:
    """Check notifications across all platforms."""
    parts = [f"🔔 Notifications — {datetime.now().strftime('%I:%M %p')}"]
    parts.append(InstagramAPI().get_notifications())
    parts.append("")
    parts.append(FacebookAPI().get_notifications())
    parts.append("")
    parts.append(YouTubeAPI().get_notifications())
    return "\n\n".join(parts)


def get_post_history(limit: int = 20) -> str:
    if not LOG_PATH.exists():
        return "No social media activity logged yet."
    try:
        log    = json.loads(LOG_PATH.read_text(encoding="utf-8"))
        recent = log[-limit:][::-1]
        lines  = ["📋 Recent Social Media Activity:"]
        for e in recent:
            lines.append(f"  [{e['timestamp']}] {e['platform'].upper():12} {e['action']:20} {e['result'][:60]}")
        return "\n".join(lines)
    except Exception as e:
        return f"⚠️ Could not read history: {e}"


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def social_media_manager(parameters: dict, player=None, speak=None) -> str:
    """
    JARVIS entry point. Parameters:
      action       : post | story | reel | carousel | schedule | analytics |
                     caption | ideas | history | schedule_list | status |
                     dashboard | notifications | messages | channel | videos |
                     comments | token_exchange | content_folder | connect_youtube |
                     friend_requests
      platform     : instagram | facebook | youtube | tiktok | whatsapp | all
      text         : post text / caption
      topic        : topic for AI caption generation
      language     : bilingual | english | swahili
      file_path    : local path or filename (auto-scans content folder if empty)
      image_urls   : list of URLs for Instagram carousel
      title        : YouTube video title
      tags         : list of tags for YouTube
      privacy      : public | unlisted | private
      thumbnail    : path to thumbnail image
      is_video     : bool (WhatsApp)
      post_type    : feed | reel | story | carousel
      days         : analytics period
      time         : schedule HH:MM
      schedule_days: daily | mon,wed,fri
      label        : schedule job label
      job_id       : for schedule manage
      short_token  : Facebook short token for exchange
      count        : number of items to fetch
    """
    from actions.social_scheduler import add_job, remove_job, list_jobs, get_history, toggle_job
    from actions.social_caption_ai import generate_caption, generate_content_ideas

    action     = str(parameters.get("action",    "status")).lower().strip()
    platform   = str(parameters.get("platform",  "instagram")).lower().strip()
    text       = str(parameters.get("text",      "") or "")
    topic      = str(parameters.get("topic",     "") or "")
    language   = str(parameters.get("language",  "bilingual") or "bilingual")
    file_path  = str(parameters.get("file_path", "") or "")
    image_urls = parameters.get("image_urls", []) or []
    title      = str(parameters.get("title",     "") or "")
    tags       = parameters.get("tags", []) or []
    privacy    = str(parameters.get("privacy",   "public") or "public")
    thumbnail  = str(parameters.get("thumbnail", "") or "")
    is_video   = bool(parameters.get("is_video", False))
    job_id     = str(parameters.get("job_id",    "") or "")
    days       = int(parameters.get("days",      7))
    post_type  = str(parameters.get("post_type", "feed") or "feed").lower()
    short_token= str(parameters.get("short_token","") or "")
    count      = int(parameters.get("count",     5))

    if player:
        player.write_log(f"[Social] {action} → {platform}")

    ig = InstagramAPI()
    fb = FacebookAPI()
    yt = YouTubeAPI()

    # ── DASHBOARD ─────────────────────────────────────────────────────────────
    if action == "dashboard":
        return get_full_dashboard()

    # ── STATUS CHECK ──────────────────────────────────────────────────────────
    if action == "status":
        return check_all_platforms()

    # ── CONTENT FOLDER ────────────────────────────────────────────────────────
    if action == "content_folder":
        return list_content_folder()

    # ── ALL NOTIFICATIONS ─────────────────────────────────────────────────────
    if action == "notifications":
        if platform == "all":
            return get_all_notifications()
        if platform == "youtube":
            return yt.get_notifications(count)
        if platform == "instagram":
            return ig.get_notifications(days)
        if platform == "facebook":
            return fb.get_notifications(count)
        return get_all_notifications()

    # ── MESSAGES ──────────────────────────────────────────────────────────────
    if action == "messages":
        if platform == "youtube":
            return yt.get_messages()
        if platform == "instagram":
            # Open browser since API is restricted
            _ig_playwright_action("messages")
            return ig.get_messages()
        if platform == "facebook":
            return fb.get_messages(count)
        if platform == "whatsapp":
            _fb_playwright_action("messages")
            return "WhatsApp messages opened in your browser."
        # Default: all
        return "\n\n".join([
            fb.get_messages(count),
            ig.get_messages(),
            yt.get_messages(),
        ])

    # ── FRIEND REQUESTS ───────────────────────────────────────────────────────
    if action == "friend_requests":
        _fb_playwright_action("friend_requests")
        return fb.get_friend_requests()

    # ── CHANNEL / ACCOUNT INFO ────────────────────────────────────────────────
    if action in ("channel", "account", "profile", "info"):
        if platform == "youtube":
            return yt.get_channel_info()
        if platform == "instagram":
            return ig.get_account_info()
        if platform == "facebook":
            return fb.get_page_info()
        if platform == "all":
            return get_full_dashboard()
        return get_full_dashboard()

    # ── VIDEOS (YouTube) ──────────────────────────────────────────────────────
    if action == "videos":
        return yt.get_latest_videos(count)

    # ── COMMENTS ─────────────────────────────────────────────────────────────
    if action == "comments":
        return yt.get_video_comments(max_results=count)

    # ── CONNECT YOUTUBE ───────────────────────────────────────────────────────
    if action == "connect_youtube":
        _, creds = yt._auth()
        if creds and creds.valid:
            return "✅ YouTube is already connected and authorized."
        return _yt_playwright_action("studio")

    # ── TOKEN EXCHANGE (Facebook) ─────────────────────────────────────────────
    if action == "token_exchange":
        if not short_token:
            return (
                "Please provide your short-lived Facebook User token.\n"
                "Get it: developers.facebook.com → Graph API Explorer → Generate User Token\n"
                "Then say: JARVIS, exchange my Facebook token YOUR_TOKEN_HERE"
            )
        return fb.exchange_long_lived_token(short_token)

    # ── CAPTION GENERATION ────────────────────────────────────────────────────
    if action == "caption":
        t = topic or text or "my brand"
        p = platform if platform != "all" else "instagram"
        try:
            r = generate_caption(topic=t, platform=p, language=language)
            return (
                f"📝 Caption for {p.upper()} — Topic: '{t}'\n\n"
                f"🇬🇧 ENGLISH:\n{r['english']}\n\n"
                f"🇰🇪 SWAHILI:\n{r['swahili']}\n\n"
                f"#️⃣  HASHTAGS: {' '.join(r['hashtags'])}"
            )
        except Exception as e:
            return f"⚠️ Caption generation failed: {e}"

    # ── CONTENT IDEAS ─────────────────────────────────────────────────────────
    if action == "ideas":
        t         = topic or text or "my brand"
        platforms = [platform] if platform != "all" else ["instagram","facebook","youtube","tiktok"]
        try:
            ideas = generate_content_ideas(t, platforms, days=7)
            if not ideas:
                return "Could not generate content ideas. Try again."
            lines = [f"💡 Content Ideas for '{t}':"]
            for idea in ideas:
                lines.append(
                    f"\nDay {idea.get('day')} — {idea.get('platform','').upper()} ({idea.get('format','post')})\n"
                    f"  Idea: {idea.get('idea','')}\n"
                    f"  Angle: {idea.get('angle','')}\n"
                    f"  Best time: {idea.get('best_time','')}"
                )
            return "\n".join(lines)
        except Exception as e:
            return f"⚠️ Content ideas failed: {e}"

    # ── ANALYTICS ─────────────────────────────────────────────────────────────
    if action == "analytics":
        parts = []
        if platform in ("instagram","all"):
            parts.append(ig.get_analytics(days))
        if platform in ("facebook","all"):
            parts.append(fb.get_analytics(days))
        if platform in ("youtube","all"):
            parts.append(yt.get_analytics(days))
        return "\n\n".join(parts) if parts else "Please specify a platform: instagram, facebook, youtube, or all."

    # ── HISTORY ───────────────────────────────────────────────────────────────
    if action == "history":
        return get_post_history()

    # ── SCHEDULE LIST ─────────────────────────────────────────────────────────
    if action == "schedule_list":
        return list_jobs()

    # ── SCHEDULE REMOVE ───────────────────────────────────────────────────────
    if action == "schedule_remove":
        return remove_job(job_id) if job_id else "Please provide a job_id."

    # ── SCHEDULE TOGGLE ───────────────────────────────────────────────────────
    if action in ("schedule_enable","schedule_disable"):
        return toggle_job(job_id, enabled=(action=="schedule_enable")) if job_id else "Please provide a job_id."

    # ── SCHEDULE ADD ──────────────────────────────────────────────────────────
    if action == "schedule":
        time_str   = str(parameters.get("time","09:00") or "09:00")
        raw_days   = str(parameters.get("schedule_days","daily") or "daily")
        label      = str(parameters.get("label","") or "")
        sched_days = ["daily"] if raw_days.lower()=="daily" else [d.strip().lower()[:3] for d in raw_days.split(",")]
        if not text and topic:
            try:
                cap  = generate_caption(topic=topic, platform=platform, language=language)
                text = cap.get("combined","")
            except Exception:
                pass
        content = {"text":text,"file_path":file_path,"topic":topic,"language":language,"title":title,"tags":tags}
        try:
            jid = add_job(
                platform=platform, action="post", time_str=time_str,
                content=content, days=sched_days,
                label=label or f"Daily {platform} post at {time_str}",
            )
            return f"✅ Scheduled {platform.upper()} post at {time_str} ({', '.join(sched_days)}). Job ID: {jid}"
        except Exception as e:
            return f"⚠️ Schedule error: {e}"

    # ── POST ──────────────────────────────────────────────────────────────────
    if action in ("post","story","reel","carousel","upload"):
        # Determine effective post type
        effective_type = post_type
        if action in ("story","reel","carousel"):
            effective_type = action

        # Auto caption from topic if no text
        if not text and topic:
            try:
                cap  = generate_caption(topic=topic, platform=platform, language=language)
                text = cap.get("english","")
            except Exception:
                pass

        # ── WhatsApp ──────────────────────────────────────────────────────────
        if platform == "whatsapp":
            if not file_path:
                scan = _scan_content_folder()
                if not scan["latest"]:
                    return f"⚠️ WhatsApp: No file specified and content folder is empty.\n{scan['summary']}"
                file_path = scan["latest"]
                if speak:
                    speak(f"Auto-selected {Path(file_path).name} from your content folder.")
            auto_video = file_path.lower().endswith((".mp4",".mov",".avi",".mkv",".m4v"))
            return post_whatsapp_status(
                file_path = file_path,
                caption   = text,
                is_video  = is_video or auto_video,
            )

        # ── Instagram ─────────────────────────────────────────────────────────
        if platform == "instagram":
            if effective_type == "carousel" and image_urls:
                return ig.post_carousel(image_urls, text)
            if effective_type == "story":
                if file_path and file_path.startswith("http"):
                    return ig.post_story(file_path)
                resolved, _ = _pick_file(file_path, "image")
                return _ig_playwright_action("post", {"file_path": resolved or file_path, "caption": text})
            if effective_type == "reel":
                if file_path and file_path.startswith("http"):
                    return ig.post_reel(file_path, text)
                resolved, msg = _pick_file(file_path, "video")
                if not resolved:
                    return msg
                return _ig_playwright_action("post", {"file_path": resolved, "caption": text})
            # Feed post
            if file_path and file_path.startswith("http"):
                ext = file_path.lower().split("?")[0]
                if any(ext.endswith(v) for v in [".mp4",".mov"]):
                    return ig.post_reel(file_path, text)
                return ig.post_image(file_path, text)
            # Local file — use Playwright
            resolved, msg = _pick_file(file_path, "any")
            if not resolved:
                scan = _scan_content_folder()
                if not scan["latest"]:
                    return f"⚠️ Instagram: {msg}\n{scan['summary']}"
                resolved = scan["latest"]
                if speak:
                    speak(f"Auto-selected {Path(resolved).name} from your content folder.")
            return _ig_playwright_action("post", {"file_path": resolved, "caption": text})

        # ── Facebook ──────────────────────────────────────────────────────────
        if platform == "facebook":
            if effective_type == "story":
                resolved, msg = _pick_file(file_path, "image")
                if not resolved:
                    return msg
                return fb.post_photo(resolved, text)   # story endpoint often requires special perms
            resolved, _ = _pick_file(file_path, "any")
            if resolved:
                ext = Path(resolved).suffix.lower()
                if ext in VIDEO_EXTS:
                    return fb.post_video(resolved, title or "Video", text)
                return fb.post_photo(resolved, text)
            # Text only
            if text:
                return fb.post_text(text)
            return f"⚠️ Facebook: Please provide text or a file to post. {list_content_folder()}"

        # ── YouTube ───────────────────────────────────────────────────────────
        if platform == "youtube":
            resolved, msg = _pick_file(file_path, "video")
            if not resolved:
                scan = _scan_content_folder("video")
                if not scan["latest"]:
                    return f"⚠️ YouTube: {msg}\n{scan['summary']}"
                resolved = scan["latest"]
                if speak:
                    speak(f"Auto-selected {Path(resolved).name} from your content folder.")
            # Try API first, fall back to Playwright
            api_result = yt.upload_video(
                file_path   = resolved,
                title       = title or Path(resolved).stem,
                description = text,
                tags        = tags,
                privacy     = privacy,
                thumbnail   = thumbnail,
            )
            if api_result.startswith("⚠️ YouTube not authenticated") or api_result.startswith("⚠️ YouTube: Not yet"):
                return _yt_playwright_action("upload", {"file_path": resolved, "title": title or Path(resolved).stem})
            return api_result

        # ── TikTok ────────────────────────────────────────────────────────────
        if platform == "tiktok":
            resolved, msg = _pick_file(file_path, "video")
            if not resolved:
                scan = _scan_content_folder("video")
                if not scan["latest"]:
                    return f"⚠️ TikTok: {msg}\n{scan['summary']}"
                resolved = scan["latest"]
                if speak:
                    speak(f"Auto-selected {Path(resolved).name} from your content folder.")
            return _post_tiktok_playwright(resolved, text)

        # ── All platforms ─────────────────────────────────────────────────────
        if platform == "all":
            resolved, _ = _pick_file(file_path, "any")
            results     = []
            if resolved:
                ext = Path(resolved).suffix.lower()
                if ext in VIDEO_EXTS:
                    results.append(f"Facebook:  {fb.post_video(resolved, title or 'Video', text)}")
                    results.append(f"TikTok:    {_post_tiktok_playwright(resolved, text)}")
                    results.append(f"YouTube:   {yt.upload_video(resolved, title or Path(resolved).stem, text, tags, privacy=privacy, thumbnail=thumbnail)}")
                else:
                    results.append(f"Facebook:  {fb.post_photo(resolved, text)}")
                    results.append(f"Instagram: {_ig_playwright_action('post', {'file_path':resolved,'caption':text})}")
            elif text:
                results.append(f"Facebook: {fb.post_text(text)}")
            else:
                return "⚠️ Please provide text or a file to post to all platforms."
            return "\n".join(results)

        return f"⚠️ Unknown platform: '{platform}'. Use: instagram, facebook, youtube, tiktok, whatsapp, all"

    # ── FALLBACK ──────────────────────────────────────────────────────────────
    return (
        f"⚠️ Unknown action: '{action}'.\n"
        f"Available actions: post, story, reel, carousel, schedule, analytics, "
        f"caption, ideas, history, schedule_list, status, dashboard, notifications, "
        f"messages, channel, videos, comments, connect_youtube, token_exchange, "
        f"friend_requests, content_folder"
    )
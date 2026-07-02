"""
email_control.py  —  JARVIS Email Integration
Supports Gmail (OAuth), Outlook/Hotmail (SMTP), or any SMTP server.
Actions: read, send, reply, search, delete, mark_read, summarize
"""

from __future__ import annotations
import json
import smtplib
import email as email_lib
from email.mime.text    import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
from pathlib  import Path

BASE_DIR        = Path(__file__).resolve().parent.parent
GMAIL_CREDS     = BASE_DIR / "config" / "google_creds.json"
GMAIL_TOKEN     = BASE_DIR / "config" / "gmail_token.json"
EMAIL_CFG_PATH  = BASE_DIR / "config" / "email_config.json"

# ── config loader ──────────────────────────────────────────────────────────────
def _load_email_cfg() -> dict:
    """
    email_config.json example:
    {
        "provider": "gmail",          // gmail | outlook | smtp
        "address":  "you@gmail.com",
        "password": "app-password",   // for outlook/smtp
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "imap_host": "imap.gmail.com"
    }
    """
    if EMAIL_CFG_PATH.exists():
        try:
            return json.loads(EMAIL_CFG_PATH.read_text())
        except Exception:
            pass
    return {}


# ── Gmail OAuth service ────────────────────────────────────────────────────────
def _get_gmail_service():
    try:
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build

        SCOPES = [
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/gmail.send",
            "https://www.googleapis.com/auth/gmail.modify",
        ]
        creds = None
        if GMAIL_TOKEN.exists():
            creds = Credentials.from_authorized_user_file(str(GMAIL_TOKEN), SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            elif GMAIL_CREDS.exists():
                flow  = InstalledAppFlow.from_client_secrets_file(str(GMAIL_CREDS), SCOPES)
                creds = flow.run_local_server(port=0)
                GMAIL_TOKEN.write_text(creds.to_json())
            else:
                return None
        return build("gmail", "v1", credentials=creds)
    except Exception as e:
        print(f"[Email] Gmail auth error: {e}")
        return None


# ── Gmail helpers ──────────────────────────────────────────────────────────────
def _gmail_decode_body(msg_payload) -> str:
    import base64
    body = ""
    if "parts" in msg_payload:
        for part in msg_payload["parts"]:
            if part.get("mimeType") == "text/plain":
                data = part["body"].get("data", "")
                body = base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="ignore")
                break
    else:
        data = msg_payload.get("body", {}).get("data", "")
        if data:
            body = base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="ignore")
    return body.strip()

def _gmail_read(service, max_results=5, query="", unread_only=False) -> str:
    q = query or ""
    if unread_only:
        q = ("is:unread " + q).strip()
    results  = service.users().messages().list(userId="me", q=q, maxResults=max_results).execute()
    messages = results.get("messages", [])
    if not messages:
        return "No emails found."

    lines = []
    for m in messages:
        msg     = service.users().messages().get(userId="me", id=m["id"], format="full").execute()
        headers = {h["name"]: h["value"] for h in msg["payload"]["headers"]}
        subject = headers.get("Subject", "(no subject)")
        sender  = headers.get("From",    "(unknown)")
        date    = headers.get("Date",    "")
        snippet = msg.get("snippet", "")
        lines.append(f"From: {sender}\nSubject: {subject}\nDate: {date}\nPreview: {snippet}\n")

    return "\n".join(lines)

def _gmail_send(service, to: str, subject: str, body: str, cfg: dict) -> str:
    import base64
    msg = MIMEMultipart()
    msg["to"]      = to
    msg["from"]    = cfg.get("address", "me")
    msg["subject"] = subject
    msg.attach(MIMEText(body, "plain"))
    raw     = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    service.users().messages().send(userId="me", body={"raw": raw}).execute()
    return f"Email sent to {to}."

def _gmail_search(service, query: str, max_results=10) -> str:
    return _gmail_read(service, max_results=max_results, query=query)

def _gmail_mark_read(service, query: str) -> str:
    results  = service.users().messages().list(userId="me", q=query, maxResults=10).execute()
    messages = results.get("messages", [])
    if not messages:
        return "No matching emails found."
    for m in messages:
        service.users().messages().modify(userId="me", id=m["id"],
                                          body={"removeLabelIds": ["UNREAD"]}).execute()
    return f"Marked {len(messages)} email(s) as read."

def _gmail_delete(service, query: str) -> str:
    results  = service.users().messages().list(userId="me", q=query, maxResults=5).execute()
    messages = results.get("messages", [])
    if not messages:
        return "No matching emails found to delete."
    for m in messages:
        service.users().messages().trash(userId="me", id=m["id"]).execute()
    return f"Moved {len(messages)} email(s) to trash."

def _gmail_summarize(service, query="", max_results=5) -> str:
    """Return a short summary of recent emails."""
    q       = ("is:unread " + query).strip() if not query else query
    results = service.users().messages().list(userId="me", q=q, maxResults=max_results).execute()
    msgs    = results.get("messages", [])
    if not msgs:
        return "No emails to summarize."
    lines = [f"Summary of {len(msgs)} email(s):"]
    for m in msgs:
        msg     = service.users().messages().get(userId="me", id=m["id"], format="metadata").execute()
        headers = {h["name"]: h["value"] for h in msg["payload"]["headers"]}
        lines.append(f"• From {headers.get('From','?')}: {headers.get('Subject','(no subject)')}")
    return "\n".join(lines)


# ── SMTP fallback (Outlook / any SMTP) ────────────────────────────────────────
def _smtp_send(cfg: dict, to: str, subject: str, body: str) -> str:
    host     = cfg.get("smtp_host", "smtp-mail.outlook.com")
    port     = int(cfg.get("smtp_port", 587))
    address  = cfg.get("address", "")
    password = cfg.get("password", "")

    if not address or not password:
        return "Email not configured. Please add address and password to config/email_config.json."

    msg            = MIMEMultipart()
    msg["From"]    = address
    msg["To"]      = to
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain"))

    with smtplib.SMTP(host, port) as s:
        s.starttls()
        s.login(address, password)
        s.sendmail(address, to, msg.as_string())
    return f"Email sent to {to} via {host}."

def _imap_read(cfg: dict, max_results=5, unread_only=False) -> str:
    import imaplib
    host     = cfg.get("imap_host", "imap-mail.outlook.com")
    address  = cfg.get("address", "")
    password = cfg.get("password", "")

    if not address or not password:
        return "IMAP not configured. Check config/email_config.json."

    with imaplib.IMAP4_SSL(host) as mail:
        mail.login(address, password)
        mail.select("inbox")
        status, data = mail.search(None, "UNSEEN" if unread_only else "ALL")
        ids  = data[0].split()[-max_results:]
        if not ids:
            return "Inbox is empty."
        lines = []
        for uid in reversed(ids):
            _, msg_data = mail.fetch(uid, "(RFC822)")
            msg = email_lib.message_from_bytes(msg_data[0][1])
            subject = msg.get("Subject", "(no subject)")
            sender  = msg.get("From",    "(unknown)")
            lines.append(f"From: {sender}\nSubject: {subject}\n")
        return "\n".join(lines)


# ── Entry point ────────────────────────────────────────────────────────────────
def email_control(parameters: dict, player=None) -> str:
    action      = parameters.get("action", "read").lower()
    to          = parameters.get("to", "")
    subject     = parameters.get("subject", "")
    body        = parameters.get("body", "")
    query       = parameters.get("query", "")
    max_results = int(parameters.get("max_results", 5))
    unread_only = parameters.get("unread_only", False)

    cfg     = _load_email_cfg()
    provider = cfg.get("provider", "gmail").lower()

    # Try Gmail OAuth first
    gmail = _get_gmail_service() if provider == "gmail" else None

    try:
        if action == "read":
            if gmail:
                return _gmail_read(gmail, max_results, query, unread_only)
            return _imap_read(cfg, max_results, unread_only)

        elif action == "send":
            if not to or not subject or not body:
                return "Please provide recipient (to), subject, and body."
            if gmail:
                return _gmail_send(gmail, to, subject, body, cfg)
            return _smtp_send(cfg, to, subject, body)

        elif action == "search":
            if not query:
                return "Please provide a search query."
            if gmail:
                return _gmail_search(gmail, query, max_results)
            return _imap_read(cfg, max_results)

        elif action == "summarize":
            if gmail:
                return _gmail_summarize(gmail, query, max_results)
            return _imap_read(cfg, max_results, unread_only=True)

        elif action == "mark_read":
            if gmail:
                return _gmail_mark_read(gmail, query or "is:unread")
            return "Mark as read is only supported with Gmail OAuth."

        elif action == "delete":
            if not query:
                return "Please specify which emails to delete (use query)."
            if gmail:
                return _gmail_delete(gmail, query)
            return "Delete is only supported with Gmail OAuth."

        elif action == "unread_count":
            if gmail:
                results = gmail.users().messages().list(userId="me", q="is:unread", maxResults=1).execute()
                count   = results.get("resultSizeEstimate", 0)
                return f"You have approximately {count} unread email(s)."
            return "Unread count requires Gmail OAuth."

        else:
            return f"Unknown email action: {action}"

    except Exception as e:
        return f"Email error: {e}"
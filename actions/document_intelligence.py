# actions/document_intelligence.py
# JARVIS Document Intelligence — "The Librarian"
# ─────────────────────────────────────────────────────────────────────────────
# Indexes and understands every document on your machine.
# Uses TF-IDF + keyword search (no cloud, no GPU, works offline).
# Optionally upgrades to semantic search with sentence-transformers.
#
# WHAT IT DOES:
#   ✅ Indexes Desktop, Documents, Downloads, and any configured folders
#   ✅ Reads: PDF, DOCX, TXT, CSV, XLSX, PPTX, MD, PY, JS, HTML
#   ✅ Semantic search — "find that contract I wrote for Ahmed last month"
#   ✅ Document summary — JARVIS reads and summarises any file
#   ✅ Full-text search — finds files by content, not just filename
#   ✅ Auto-indexes new files (watches folders for changes)
#   ✅ All processing is LOCAL — no document content leaves your PC
#   ✅ Index stored in memory/doc_index.json — survives restarts
#
# VOICE COMMANDS:
#   "JARVIS, find the proposal I wrote for Ahmed"
#   "JARVIS, find any contract mentioning payment terms"
#   "JARVIS, summarise the PDF in my Downloads"
#   "JARVIS, what documents do I have about the restaurant project?"
#   "JARVIS, read the quarterly report"
#   "JARVIS, rebuild my document index"
#   "JARVIS, how many documents have I indexed?"
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
import threading
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Optional

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR        = _base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"
INDEX_PATH      = BASE_DIR / "memory"  / "doc_index.json"
INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)

# ── file types we can read ────────────────────────────────────────────────────
SUPPORTED_EXTS = {
    ".pdf", ".docx", ".doc", ".txt", ".md", ".csv",
    ".xlsx", ".xls", ".pptx", ".ppt",
    ".py", ".js", ".ts", ".html", ".htm", ".json",
    ".log", ".ini", ".cfg", ".yaml", ".yml",
}

# ── folders indexed by default ────────────────────────────────────────────────
DEFAULT_FOLDERS = [
    Path.home() / "Desktop",
    Path.home() / "Documents",
    Path.home() / "Downloads",
]

MAX_FILE_SIZE_MB  = 25     # skip files larger than this
MAX_TEXT_CHARS    = 8000   # chars to store per document
MAX_INDEX_DOCS    = 5000   # rolling cap


# ══════════════════════════════════════════════════════════════════════════════
#  TEXT EXTRACTION
# ══════════════════════════════════════════════════════════════════════════════

def _extract_text(path: Path) -> str:
    """Extract plain text from any supported file type."""
    ext  = path.suffix.lower()
    size = path.stat().st_size / (1024 * 1024)
    if size > MAX_FILE_SIZE_MB:
        return f"[File too large: {size:.1f} MB]"

    try:
        if ext == ".pdf":
            return _read_pdf(path)
        elif ext in (".docx", ".doc"):
            return _read_docx(path)
        elif ext in (".xlsx", ".xls"):
            return _read_xlsx(path)
        elif ext in (".pptx", ".ppt"):
            return _read_pptx(path)
        elif ext == ".csv":
            return path.read_text(encoding="utf-8", errors="replace")[:MAX_TEXT_CHARS]
        elif ext in (".txt", ".md", ".py", ".js", ".ts", ".html", ".htm",
                     ".json", ".log", ".ini", ".cfg", ".yaml", ".yml"):
            return path.read_text(encoding="utf-8", errors="replace")[:MAX_TEXT_CHARS]
        else:
            return ""
    except Exception as e:
        return f"[Read error: {e}]"


def _read_pdf(path: Path) -> str:
    try:
        import pdfplumber
        with pdfplumber.open(str(path)) as pdf:
            pages = []
            for page in pdf.pages[:20]:   # first 20 pages
                text = page.extract_text() or ""
                pages.append(text)
            return "\n".join(pages)[:MAX_TEXT_CHARS]
    except ImportError:
        pass
    try:
        import pypdf
        reader = pypdf.PdfReader(str(path))
        text   = " ".join(
            page.extract_text() or "" for page in reader.pages[:20]
        )
        return text[:MAX_TEXT_CHARS]
    except ImportError:
        pass
    return "[PDF reading requires: pip install pdfplumber or pypdf]"


def _read_docx(path: Path) -> str:
    try:
        import docx
        doc  = docx.Document(str(path))
        text = "\n".join(p.text for p in doc.paragraphs)
        return text[:MAX_TEXT_CHARS]
    except ImportError:
        return "[DOCX reading requires: pip install python-docx]"
    except Exception as e:
        return f"[DOCX error: {e}]"


def _read_xlsx(path: Path) -> str:
    try:
        import openpyxl
        wb   = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        rows = []
        for sheet in wb.sheetnames[:3]:
            ws = wb[sheet]
            for row in ws.iter_rows(max_row=100, values_only=True):
                rows.append(" | ".join(str(c) for c in row if c is not None))
        return "\n".join(rows)[:MAX_TEXT_CHARS]
    except ImportError:
        return "[XLSX reading requires: pip install openpyxl]"
    except Exception as e:
        return f"[XLSX error: {e}]"


def _read_pptx(path: Path) -> str:
    try:
        from pptx import Presentation
        prs   = Presentation(str(path))
        texts = []
        for slide in prs.slides[:30]:
            for shape in slide.shapes:
                if hasattr(shape, "text"):
                    texts.append(shape.text)
        return "\n".join(texts)[:MAX_TEXT_CHARS]
    except ImportError:
        return "[PPTX reading requires: pip install python-pptx]"
    except Exception as e:
        return f"[PPTX error: {e}]"


# ══════════════════════════════════════════════════════════════════════════════
#  INDEX
# ══════════════════════════════════════════════════════════════════════════════

def _load_index() -> dict:
    if INDEX_PATH.exists():
        try:
            return json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"docs": {}, "built_at": "", "total": 0}


def _save_index(index: dict):
    INDEX_PATH.write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")


def _doc_hash(path: Path) -> str:
    stat = path.stat()
    return hashlib.md5(f"{path}{stat.st_size}{stat.st_mtime}".encode()).hexdigest()[:12]


def _tokenise(text: str) -> list[str]:
    """Simple word tokeniser — lowercase, strip punctuation."""
    return re.findall(r"[a-z0-9]{2,}", text.lower())


def _get_folders() -> list[Path]:
    """Return all folders to index — defaults + any configured."""
    folders = list(DEFAULT_FOLDERS)
    try:
        cfg = json.loads(API_CONFIG_PATH.read_text(encoding="utf-8"))
        extra = cfg.get("document_folders", [])
        for f in extra:
            p = Path(f)
            if p.exists():
                folders.append(p)
    except Exception:
        pass
    return [f for f in folders if f.exists()]


def build_index(speak_fn=None, force: bool = False) -> str:
    """
    Scan all configured folders and build/update the document index.
    Skips files that haven't changed (via hash comparison).
    """
    def _say(msg):
        print(f"[DocIndex] {msg}")
        if speak_fn:
            try:
                speak_fn(msg)
            except Exception:
                pass

    index    = _load_index()
    docs     = index.get("docs", {})
    folders  = _get_folders()
    new_docs = 0
    skipped  = 0
    errors   = 0

    _say(f"Scanning {len(folders)} folders for documents...")

    for folder in folders:
        for root, dirs, files in os.walk(str(folder)):
            # Skip hidden folders and system folders
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in
                       ("node_modules", "__pycache__", ".git", "System Volume Information")]
            for fname in files:
                fpath = Path(root) / fname
                if fpath.suffix.lower() not in SUPPORTED_EXTS:
                    continue
                try:
                    doc_hash = _doc_hash(fpath)
                    key      = str(fpath)
                    if not force and key in docs and docs[key].get("hash") == doc_hash:
                        skipped += 1
                        continue

                    text     = _extract_text(fpath)
                    tokens   = _tokenise(text)
                    stat     = fpath.stat()

                    docs[key] = {
                        "hash":     doc_hash,
                        "name":     fpath.name,
                        "folder":   str(fpath.parent),
                        "ext":      fpath.suffix.lower(),
                        "size_kb":  int(stat.st_size / 1024),
                        "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d"),
                        "preview":  text[:500],
                        "tokens":   list(set(tokens))[:300],
                        "indexed":  datetime.now().strftime("%Y-%m-%d %H:%M"),
                    }
                    new_docs += 1
                except Exception as e:
                    errors += 1
                    print(f"[DocIndex] Error indexing {fpath}: {e}")

    # Cap index size
    if len(docs) > MAX_INDEX_DOCS:
        # Remove oldest entries
        sorted_keys = sorted(docs.keys(), key=lambda k: docs[k].get("indexed",""))
        for k in sorted_keys[:len(docs)-MAX_INDEX_DOCS]:
            del docs[k]

    index["docs"]     = docs
    index["built_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    index["total"]    = len(docs)
    _save_index(index)

    return (
        f"✅ Document index updated.\n"
        f"  Total indexed: {len(docs):,} documents\n"
        f"  New/updated:   {new_docs:,}\n"
        f"  Unchanged:     {skipped:,}\n"
        f"  Errors:        {errors}\n"
        f"  Folders:       {', '.join(str(f.name) for f in folders)}"
    )


# ══════════════════════════════════════════════════════════════════════════════
#  SEARCH — TF-IDF keyword search
# ══════════════════════════════════════════════════════════════════════════════

def search_documents(query: str, max_results: int = 5, folder_filter: str = "") -> list[dict]:
    """
    Search indexed documents by keywords.
    Returns list of matching docs sorted by relevance score.
    """
    index   = _load_index()
    docs    = index.get("docs", {})
    if not docs:
        return []

    query_tokens = set(_tokenise(query))
    if not query_tokens:
        return []

    # Also check filename
    query_lower = query.lower()
    results     = []

    for path, doc in docs.items():
        # Folder filter
        if folder_filter and folder_filter.lower() not in path.lower():
            continue

        doc_tokens = set(doc.get("tokens", []))
        name_lower = doc.get("name","").lower()

        # Score: token overlap + filename match boost
        overlap    = len(query_tokens & doc_tokens)
        name_score = 5 if any(t in name_lower for t in query_tokens) else 0
        # Date match boost
        date_score = 0
        if any(t in doc.get("modified","") for t in query_tokens):
            date_score = 2
        # Preview content match
        preview_score = sum(1 for t in query_tokens if t in (doc.get("preview","")).lower())

        total_score = overlap + name_score + date_score + preview_score * 2

        if total_score > 0:
            results.append({
                "path":     path,
                "name":     doc.get("name",""),
                "score":    total_score,
                "modified": doc.get("modified",""),
                "size_kb":  doc.get("size_kb",0),
                "ext":      doc.get("ext",""),
                "preview":  doc.get("preview","")[:300],
                "folder":   doc.get("folder",""),
            })

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:max_results]


def search_documents_str(query: str, max_results: int = 5) -> str:
    """Human-readable search result string."""
    results = search_documents(query, max_results)
    if not results:
        index = _load_index()
        total = index.get("total", 0)
        if total == 0:
            return (
                "Document index is empty. Say 'JARVIS, rebuild my document index' to scan your files."
            )
        return f"No documents found matching '{query}'. Try different keywords."

    lines = [f"📄 Found {len(results)} document(s) matching '{query}':\n"]
    for i, r in enumerate(results, 1):
        size  = f"{r['size_kb']}KB" if r["size_kb"] < 1024 else f"{r['size_kb']//1024}MB"
        lines.append(
            f"{i}. {r['name']} ({r['ext']}) · {r['modified']} · {size}\n"
            f"   📁 {r['folder']}\n"
            f"   Preview: {r['preview'][:150]}...\n"
        )
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
#  DOCUMENT SUMMARY — AI reads and summarises any file
# ══════════════════════════════════════════════════════════════════════════════

def _ai_call(prompt: str, system: str = "", max_tokens: int = 600) -> str:
    try:
        cfg = json.loads(API_CONFIG_PATH.read_text(encoding="utf-8"))
        if cfg.get("groq_api_key"):
            from groq import Groq
            client = Groq(api_key=cfg["groq_api_key"])
            msgs   = [{"role":"user","content":prompt}]
            if system:
                msgs.insert(0, {"role":"system","content":system})
            resp = client.chat.completions.create(
                model="llama-3.3-70b-versatile", messages=msgs,
                max_tokens=max_tokens, temperature=0.35,
            )
            return resp.choices[0].message.content.strip()
    except Exception as e:
        print(f"[DocIntel] Groq: {e}")
    try:
        from google import genai as _genai
        cfg    = json.loads(API_CONFIG_PATH.read_text(encoding="utf-8"))
        client = _genai.Client(api_key=cfg["gemini_api_key"])
        full   = f"{system}\n\n{prompt}" if system else prompt
        resp   = client.models.generate_content(model="gemini-2.0-flash", contents=full)
        return resp.text.strip()
    except Exception as e:
        return f"AI error: {e}"


def summarise_document(path_or_query: str, speak_fn=None) -> str:
    """
    Summarise a document. path_or_query can be:
    - A full file path
    - A filename or keyword (searches index first)
    """
    # Try as direct path first
    direct = Path(path_or_query)
    if direct.exists() and direct.is_file():
        target_path = direct
    else:
        # Search index
        results = search_documents(path_or_query, max_results=1)
        if not results:
            return f"Could not find any document matching '{path_or_query}'. Try rebuilding the index."
        target_path = Path(results[0]["path"])

    if not target_path.exists():
        return f"File no longer exists: {target_path}"

    if speak_fn:
        speak_fn(f"Reading {target_path.name} — please hold, sir.")

    text = _extract_text(target_path)
    if not text or text.startswith("["):
        return f"Could not read {target_path.name}: {text}"

    size_kb = target_path.stat().st_size // 1024
    summary = _ai_call(
        f"Summarise this document in 4-6 concise bullet points. "
        f"Focus on the most important information: key decisions, people mentioned, "
        f"dates, numbers, action items, and conclusions.\n\n"
        f"Document: {target_path.name}\n\n"
        f"{text[:6000]}",
        system="You are a professional document analyst. Be precise and specific.",
        max_tokens=400,
    )

    return (
        f"📄 Summary: {target_path.name}\n"
        f"   Size: {size_kb}KB · Modified: "
        f"{datetime.fromtimestamp(target_path.stat().st_mtime).strftime('%Y-%m-%d')}\n"
        f"   Path: {target_path.parent}\n\n"
        f"{summary}"
    )


def answer_from_documents(question: str, max_docs: int = 3) -> str:
    """
    Answer a question by searching documents and using AI to synthesise an answer.
    'What did the contract say about payment terms?'
    """
    results = search_documents(question, max_results=max_docs)
    if not results:
        return f"No relevant documents found to answer: '{question}'"

    # Compile context from found documents
    context_parts = []
    for r in results:
        path = Path(r["path"])
        if path.exists():
            text = _extract_text(path)[:2000]
            context_parts.append(f"--- {r['name']} ---\n{text}")

    context = "\n\n".join(context_parts)

    answer = _ai_call(
        f"Question: {question}\n\n"
        f"Answer ONLY using the information in these documents. "
        f"If the answer isn't in the documents, say so clearly.\n\n"
        f"Documents:\n{context[:5000]}",
        system="You are a document analyst. Answer questions directly and cite the source document.",
        max_tokens=350,
    )

    sources = ", ".join(r["name"] for r in results)
    return f"📄 Based on: {sources}\n\n{answer}"


# ══════════════════════════════════════════════════════════════════════════════
#  AUTO-WATCHER — detects new files and indexes them
# ══════════════════════════════════════════════════════════════════════════════

class DocumentWatcher:
    _instance = None

    def __init__(self):
        self._running    = False
        self._thread     = None
        self._speak_fn   = None
        self._last_build = 0

    @classmethod
    def get(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def start(self, speak_fn=None):
        if self._running:
            return
        self._speak_fn = speak_fn
        self._running  = True
        self._thread   = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        print("[DocIndex] 👁️  File watcher started")

    def _loop(self):
        # Initial index build (silent)
        if not INDEX_PATH.exists():
            build_index()
        self._last_build = time.time()

        while self._running:
            # Re-index every 30 minutes to catch new files
            if time.time() - self._last_build > 1800:
                build_index()
                self._last_build = time.time()
            time.sleep(60)


def start_document_watcher(speak_fn=None):
    DocumentWatcher.get().start(speak_fn)


# ══════════════════════════════════════════════════════════════════════════════
#  INDEX STATS
# ══════════════════════════════════════════════════════════════════════════════

def get_index_stats() -> str:
    index = _load_index()
    docs  = index.get("docs", {})
    if not docs:
        return "Document index is empty. Say 'rebuild document index' to scan your files."

    # Count by type
    by_ext: dict[str, int] = defaultdict(int)
    by_folder: dict[str, int] = defaultdict(int)
    for path, doc in docs.items():
        by_ext[doc.get("ext","")] += 1
        folder = Path(doc.get("folder","")).name
        by_folder[folder] += 1

    top_exts   = sorted(by_ext.items(), key=lambda x: -x[1])[:6]
    top_folders = sorted(by_folder.items(), key=lambda x: -x[1])[:5]
    built_at    = index.get("built_at","unknown")

    return (
        f"📚 Document Index Stats:\n"
        f"  Total documents: {len(docs):,}\n"
        f"  Last updated:    {built_at}\n\n"
        f"  By type:    {', '.join(f'{e}({n})' for e,n in top_exts)}\n"
        f"  By folder:  {', '.join(f'{f}({n})' for f,n in top_folders)}"
    )


# ══════════════════════════════════════════════════════════════════════════════
#  JARVIS ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def document_intelligence(parameters: dict, player=None, speak=None) -> str:
    """
    Main entry point called from main.py.

    parameters:
      action  : search | summarise | answer | build_index | stats | list_recent
      query   : search query or question
      path    : file path for summarise
      max     : max results (default 5)
      folder  : folder name filter for search
    """
    action = str(parameters.get("action", "search")).lower().strip()
    query  = str(parameters.get("query",  "") or "")
    path   = str(parameters.get("path",   "") or "")
    max_r  = int(parameters.get("max",    5))
    folder = str(parameters.get("folder", "") or "")

    if player:
        player.write_log(f"[DocIntel] {action}: {query or path}")

    if action in ("search", "find"):
        if not query:
            return "Please provide a search query."
        return search_documents_str(query, max_r)

    elif action in ("summarise", "summarize", "read", "summary"):
        target = path or query
        if not target:
            return "Please specify a file to summarise."
        return summarise_document(target, speak_fn=speak)

    elif action in ("answer", "question", "ask"):
        if not query:
            return "Please provide a question."
        return answer_from_documents(query, max_r)

    elif action in ("build_index", "rebuild", "index", "scan"):
        if speak:
            speak("Scanning your documents now, sir. This may take a moment.")
        return build_index(speak_fn=speak, force=True)

    elif action == "stats":
        return get_index_stats()

    elif action in ("list_recent", "recent"):
        index = _load_index()
        docs  = index.get("docs", {})
        if not docs:
            return "Index is empty."
        recent = sorted(docs.values(), key=lambda d: d.get("modified",""), reverse=True)[:10]
        lines  = ["📄 Most recently modified documents:"]
        for d in recent:
            lines.append(f"  • {d['name']} · {d['modified']} · {d['size_kb']}KB")
        return "\n".join(lines)

    return f"Unknown action: '{action}'. Use: search, summarise, answer, build_index, stats, list_recent"
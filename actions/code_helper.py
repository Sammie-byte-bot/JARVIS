# actions/code_helper.py
# AI-powered code assistant — write, edit, explain, run, build, debug, optimize.
# Now uses Groq (primary) + Gemini (fallback).
# FIXED: screen_debug no longer uses genai.Client (wrong SDK).

import subprocess
import sys
import json
import re
import time
from pathlib import Path
from memory.api_key_manager import get_realtime_key


def get_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR           = get_base_dir()
API_CONFIG_PATH    = BASE_DIR / "config" / "api_keys.json"
DESKTOP            = Path.home() / "Desktop"
MAX_BUILD_ATTEMPTS = 3


# ── AI helpers (Groq primary, Gemini fallback) ─────────────────────────────────
def _get_cfg() -> dict:
    with open(API_CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

def _ai_call(prompt: str, system: str = "", big: bool = False) -> str:
    cfg      = _get_cfg()
    groq_key = cfg.get("groq_api_key", "")

    if groq_key:
        try:
            from groq import Groq
            client = Groq(api_key=groq_key)
            model  = "llama-3.3-70b-versatile" if big else "llama-3.1-8b-instant"
            msgs   = []
            if system:
                msgs.append({"role": "system", "content": system})
            msgs.append({"role": "user", "content": prompt})
            resp = client.chat.completions.create(
                model=model, messages=msgs, max_tokens=4096, temperature=0.3
            )
            return resp.choices[0].message.content.strip()
        except Exception as e:
            err = str(e).lower()
            if any(x in err for x in ("rate", "429", "quota")):
                print(f"[Code] Groq rate limited — falling back to Gemini")
            else:
                print(f"[Code] Groq error: {e} — falling back to Gemini")

    import google.genai as gai
    # Use Key 4 (realtime) for code generation
    gai.configure(api_key=get_realtime_key())
    full  = f"{system}\n\n{prompt}" if system else prompt
    model = gai.GenerativeModel("gemini-2.5-flash")
    return model.generate_content(full).text.strip()


def _clean_code(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
    text = re.sub(r"\n?```$", "", text)
    return text.strip()


def _resolve_save_path(output_path: str, language: str) -> Path:
    ext_map = {
        "python": ".py", "py": ".py",
        "javascript": ".js", "js": ".js",
        "typescript": ".ts", "ts": ".ts",
        "html": ".html", "css": ".css",
        "java": ".java", "cpp": ".cpp", "c": ".c",
        "bash": ".sh", "shell": ".sh", "powershell": ".ps1",
        "sql": ".sql", "json": ".json", "rust": ".rs", "go": ".go",
    }
    if output_path:
        p = Path(output_path)
        return p if p.is_absolute() else DESKTOP / p
    ext = ext_map.get((language or "python").lower(), ".py")
    return DESKTOP / f"jarvis_code{ext}"


def _read_file(file_path: str) -> tuple[str, str]:
    if not file_path:
        return "", "No file path provided."
    p = Path(file_path)
    if not p.exists():
        return "", f"File not found: {file_path}"
    try:
        return p.read_text(encoding="utf-8"), ""
    except Exception as e:
        return "", f"Could not read file: {e}"


def _save_file(path: Path, content: str) -> str:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"Saved to: {path}"
    except Exception as e:
        return f"Could not save: {e}"


def _preview(code: str, lines: int = 10) -> str:
    all_lines = code.splitlines()
    preview   = "\n".join(all_lines[:lines])
    suffix    = f"\n... ({len(all_lines) - lines} more lines)" if len(all_lines) > lines else ""
    return preview + suffix


def _has_error(output: str) -> bool:
    signals = ["error", "exception", "traceback", "syntaxerror",
               "nameerror", "typeerror", "stderr", "failed", "crash"]
    return any(s in output.lower() for s in signals)


def _take_screenshot() -> Path | None:
    try:
        import pyautogui
        p = DESKTOP / f"jarvis_debug_{int(time.time())}.png"
        pyautogui.screenshot().save(str(p))
        return p
    except Exception as e:
        print(f"[Code] Screenshot failed: {e}")
        return None


def _detect_intent(description: str, file_path: str, code: str) -> str:
    desc = (description or "").lower()

    screen_kw = ["screen", "ekrandaki", "what's wrong", "why am i getting",
                 "screenshot", "this error", "bu hata"]
    if any(k in desc for k in screen_kw):
        return "screen_debug"

    optimize_kw = ["optimize", "refactor", "clean up", "improve", "temizle", "iyileştir"]
    if any(k in desc for k in optimize_kw) and (code or file_path):
        return "optimize"

    if file_path:
        p       = Path(file_path)
        edit_kw = ["edit", "update", "modify", "change", "add", "remove", "fix", "refactor"]
        run_kw  = ["run", "execute", "launch", "start", "çalıştır"]
        if p.exists() and any(k in desc for k in edit_kw):
            return "edit"
        if p.exists() and any(k in desc for k in run_kw):
            return "run"
        if p.exists():
            return "explain"

    explain_kw = ["explain", "what does", "describe", "analyze", "açıkla"]
    if any(k in desc for k in explain_kw) and (code or file_path):
        return "explain"

    build_kw = ["build", "make it work", "try and", "attempt"]
    if any(k in desc for k in build_kw):
        return "build"

    return "write"


# ── Actions ────────────────────────────────────────────────────────────────────

def _write(description: str, language: str, output_path: str, player=None) -> tuple[str, Path]:
    lang   = language or "python"
    prompt = f"""Write clean, working, well-commented {lang} code for:
{description}

Rules:
- Output ONLY the code. No explanation, no markdown, no backticks.
- Add helpful inline comments.
- Handle errors and edge cases.
- Use modern best practices.

Code:"""
    code = _clean_code(_ai_call(prompt, big=True))
    path = _resolve_save_path(output_path, lang)
    _save_file(path, code)
    return code, path


def _fix_code(code: str, error_output: str, description: str) -> str:
    prompt = f"""Fix the code below. It failed with this error.
Return ONLY the corrected code — no explanation, no markdown, no backticks.

Goal: {description}
Error:
{error_output[:2000]}

Broken code:
{code}

Fixed code:"""
    return _clean_code(_ai_call(prompt, big=True))


def _run_file(path: Path, args: list, timeout: int) -> str:
    interpreters = {
        ".py":  [sys.executable],
        ".js":  ["node"],
        ".ts":  ["ts-node"],
        ".sh":  ["bash"],
        ".ps1": ["powershell", "-File"],
    }
    interp = interpreters.get(path.suffix.lower())
    if not interp:
        return f"No interpreter for {path.suffix}."
    try:
        result = subprocess.run(
            interp + [str(path)] + (args or []),
            capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            timeout=timeout, cwd=str(path.parent)
        )
        out   = result.stdout.strip()
        err   = result.stderr.strip()
        parts = []
        if out: parts.append(f"Output:\n{out}")
        if err: parts.append(f"Stderr:\n{err}")
        return "\n\n".join(parts) if parts else "Executed with no output."
    except subprocess.TimeoutExpired:
        return f"Timed out after {timeout}s."
    except FileNotFoundError:
        return f"Interpreter not found: {interp[0]}."
    except Exception as e:
        return f"Execution error: {e}"


def _build(description, language, output_path, args, timeout, speak=None, player=None) -> str:
    if not description:
        return "Please describe what you want me to build, sir."
    if player:
        player.write_log("[Code] Build started...")

    lang = language or "python"
    try:
        code, path = _write(description, lang, output_path, player)
        print(f"[Code] ✅ Written: {path}")
    except Exception as e:
        msg = f"Could not write initial code: {e}"
        if speak: speak(msg)
        return msg

    for attempt in range(1, MAX_BUILD_ATTEMPTS + 1):
        print(f"[Code] 🔄 Attempt {attempt}/{MAX_BUILD_ATTEMPTS}")
        if player:
            player.write_log(f"[Code] Attempt {attempt}...")

        output = _run_file(path, args, timeout)

        if not _has_error(output):
            msg = (
                f"Build complete, sir. "
                f"Working after {attempt} attempt{'s' if attempt > 1 else ''}. "
                f"Saved to {path}."
            )
            if speak: speak(msg)
            return f"{msg}\n\nOutput:\n{output}"

        print(f"[Code] ⚠️ Error on attempt {attempt}, fixing...")
        if player:
            player.write_log(f"[Code] Fixing (attempt {attempt})...")

        try:
            code = _fix_code(code, output, description)
            _save_file(path, code)
        except Exception as e:
            msg = f"Could not fix on attempt {attempt}: {e}"
            if speak: speak(msg)
            return msg

    msg = (
        f"Unable to build a working version after {MAX_BUILD_ATTEMPTS} attempts, sir. "
        f"Last error: {output[:200]}"
    )
    if speak: speak(msg)
    return f"{msg}\n\nLast code saved to: {path}"


def _write_action(description, language, output_path, player) -> str:
    if not description:
        return "Please describe what you want me to write, sir."
    if player:
        player.write_log("[Code] Writing code...")
    try:
        code, path = _write(description, language, output_path, player)
        return f"Code written. Saved to: {path}\n\nPreview:\n{_preview(code)}"
    except Exception as e:
        return f"Could not generate code: {e}"


def _edit_action(file_path, instruction, player) -> str:
    if not file_path:
        return "Please provide a file path to edit, sir."
    if not instruction:
        return "Please describe what change to make, sir."
    content, err = _read_file(file_path)
    if err:
        return err
    if player:
        player.write_log("[Code] Editing file...")
    prompt = f"""Apply the following change to the code below.
Return ONLY the complete updated code — no explanation, no markdown.

Change: {instruction}

Original code:
{content}

Updated code:"""
    try:
        edited = _clean_code(_ai_call(prompt, big=True))
        status = _save_file(Path(file_path), edited)
        return f"File edited. {status}\n\nPreview:\n{_preview(edited)}"
    except Exception as e:
        return f"Could not edit: {e}"


def _explain_action(file_path, code, player) -> str:
    if file_path and not code:
        code, err = _read_file(file_path)
        if err:
            return err
    if not code:
        return "Please provide code or a file path, sir."
    if player:
        player.write_log("[Code] Analyzing code...")
    prompt = f"""Explain what this code does in simple, clear language.
Be concise — 3 to 6 sentences maximum.

Code:
{code[:4000]}

Explanation:"""
    try:
        return _ai_call(prompt)
    except Exception as e:
        return f"Could not explain: {e}"


def _run_action(file_path, args, timeout, player) -> str:
    if not file_path:
        return "Please provide a file path, sir."
    p = Path(file_path)
    if not p.exists():
        return f"File not found: {file_path}"
    if player:
        player.write_log(f"[Code] Running {p.name}...")
    return _run_file(p, args, timeout)


def _optimize_action(file_path, code, language, output_path, player) -> str:
    if file_path and not code:
        code, err = _read_file(file_path)
        if err:
            return err
    if not code:
        return "Please provide code or a file path, sir."
    if player:
        player.write_log("[Code] Optimizing code...")
    lang   = language or "python"
    prompt = f"""Optimize the following {lang} code for:
1. Performance
2. Readability
3. Best practices
4. Remove dead code and unnecessary complexity

Return ONLY the optimized code — no explanation, no markdown.

Original:
{code[:6000]}

Optimized:"""
    try:
        optimized = _clean_code(_ai_call(prompt, big=True))
    except Exception as e:
        return f"Could not optimize: {e}"

    save_path = Path(file_path) if file_path else _resolve_save_path(output_path, lang)
    status    = _save_file(save_path, optimized)
    orig_lines = len(code.splitlines())
    new_lines  = len(optimized.splitlines())
    diff = orig_lines - new_lines
    return (
        f"Code optimized. {status}\n"
        f"Lines: {orig_lines} → {new_lines} "
        f"({'−' if diff > 0 else '+'}{abs(diff)} lines)\n\n"
        f"Preview:\n{_preview(optimized)}"
    )


def _screen_debug_action(description, file_path, player, speak=None) -> str:
    """
    FIXED: Uses google.genai (new SDK) with .GenerativeModel — NOT genai.Client.
    genai.Client is from the new 'google-genai' package (used by main.py for Live API).
    For text+image analysis we use the old SDK which has .GenerativeModel with vision support.
    """
    if player:
        player.write_log("[Code] Taking screenshot for analysis...")

    screenshot_path = _take_screenshot()
    if not screenshot_path:
        return "Could not take screenshot. Make sure PyAutoGUI is installed."

    file_content = ""
    if file_path:
        file_content, err = _read_file(file_path)
        if err:
            print(f"[Code] Could not read file: {err}")

    try:
        import google.genai as gai
        import base64

        cfg = _get_cfg()
        gai.configure(api_key=cfg["gemini_api_key"])

        # Use GenerativeModel with inline image — this is the correct old SDK approach
        model        = gai.GenerativeModel("gemini-2.0-flash")
        image_bytes  = screenshot_path.read_bytes()
        image_b64    = base64.b64encode(image_bytes).decode("utf-8")

        user_q  = description or "What error or problem do you see? How can it be fixed?"
        context = f"\n\nRelated file:\n```\n{file_content[:4000]}\n```" if file_content else ""

        prompt = f"""You are an expert programmer analyzing a screenshot.
User question: {user_q}{context}

1. Identify any errors, exceptions, or problems
2. Explain what is causing the problem
3. Provide a concrete fix or solution
4. If code is visible, show the corrected version

Be specific and actionable."""

        # Pass image as inline_data
        response = model.generate_content([
            {"inline_data": {"mime_type": "image/png", "data": image_b64}},
            prompt,
        ])
        analysis = response.text.strip()

        try:
            screenshot_path.unlink()
        except Exception:
            pass

        # Auto-save fix if code block found and file_path given
        if file_path and file_content:
            code_match = re.search(r"```[a-zA-Z]*\n(.*?)```", analysis, re.DOTALL)
            if code_match:
                fixed_code = code_match.group(1).strip()
                _save_file(Path(file_path), fixed_code)
                analysis += f"\n\n✅ Fixed code saved to: {file_path}"

        return analysis

    except Exception as e:
        try:
            screenshot_path.unlink()
        except Exception:
            pass
        return f"Screen analysis failed: {e}"


# ── Entry point ────────────────────────────────────────────────────────────────

def code_helper(parameters: dict, response=None, player=None,
                session_memory=None, speak=None) -> str:
    p           = parameters or {}
    action      = p.get("action", "auto").lower().strip()
    description = p.get("description", "").strip()
    language    = p.get("language", "python").strip()
    output_path = p.get("output_path", "").strip()
    file_path   = p.get("file_path", "").strip()
    code        = p.get("code", "").strip()
    args        = p.get("args", [])
    timeout     = int(p.get("timeout", 30))

    if action == "auto":
        action = _detect_intent(description, file_path, code)
        print(f"[Code] 🤖 Auto-detected: {action}")

    if action == "write":
        return _write_action(description, language, output_path, player)
    elif action == "edit":
        return _edit_action(file_path, description or p.get("instruction", ""), player)
    elif action == "explain":
        return _explain_action(file_path, code, player)
    elif action == "run":
        return _run_action(file_path, args, timeout, player)
    elif action == "build":
        return _build(description, language, output_path, args, timeout, speak, player)
    elif action == "optimize":
        return _optimize_action(file_path, code, language, output_path, player)
    elif action == "screen_debug":
        return _screen_debug_action(description, file_path, player, speak)
    else:
        return f"Unknown action: '{action}'. Use: write, edit, explain, run, build, optimize, screen_debug."
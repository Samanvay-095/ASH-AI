"""Multi-AI Council: local Ollama (private) + Gemini free tier (public) + manual GPT/Claude clipboard."""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.request
from typing import Any, Callable

import ash_policy as pol

OLLAMA_CHAT_URL = "http://127.0.0.1:11434/api/chat"
DEFAULT_LOCAL_MODEL = "qwen3.5:9b"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"

_PRIVATE_PATTERNS = (
    re.compile(r"[a-zA-Z]:\\", re.I),
    re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    re.compile(r"\b(?:my\s+(?:files?|emails?|notes?|passwords?|inbox|bank|vault)|\.env|api[_\s-]?key|secret\s+key)\b", re.I),
)


def is_private_prompt(prompt: str) -> bool:
    text = str(prompt or "")
    return any(pat.search(text) for pat in _PRIVATE_PATTERNS)


def get_gemini_key() -> str | None:
    key = pol.get_secret("gemini_api_key")
    if key:
        return key.strip()
    env_key = os.environ.get("GEMINI_API_KEY", "").strip()
    return env_key or None


def _default_post_json(url: str, payload: dict[str, Any], timeout: int = 30) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "ASH-AI/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def ask_ollama(
    prompt: str,
    model: str = DEFAULT_LOCAL_MODEL,
    post_fn: Callable[[str, dict[str, Any], int], dict[str, Any]] = _default_post_json,
) -> tuple[bool, str]:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "think": False,
        "options": {"temperature": 0.2},
    }
    try:
        resp = post_fn(OLLAMA_CHAT_URL, payload, 60)
        msg = (resp.get("message") or {}).get("content", "")
        text = str(msg).strip()
        return (bool(text), text or "Empty response from Ollama.")
    except Exception as exc:
        return False, f"Ollama unavailable: {exc}"


def ask_gemini(
    prompt: str,
    model: str = DEFAULT_GEMINI_MODEL,
    ctx: pol.PolicyContext | None = None,
    post_fn: Callable[[str, dict[str, Any], int], dict[str, Any]] = _default_post_json,
) -> tuple[bool, str]:
    if is_private_prompt(prompt):
        return False, "Blocked: private data stays on local Ollama and is never sent to Gemini."

    key = get_gemini_key()
    if not key:
        return False, (
            "Gemini API key not set. Save your free key via: "
            "ash_policy.set_secret('gemini_api_key', '<YOUR_KEY>') or GEMINI_API_KEY env var."
        )

    policy_ctx = ctx or pol.PolicyContext(turn_id="council-gemini")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    dec = pol.authorize("ash-local.fetch_url", {"url": f"gemini:{model}"}, policy_ctx)
    if dec.action == "DENY":
        return False, dec.reason

    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    try:
        resp = post_fn(url, payload, 60)
        cands = resp.get("candidates") or []
        parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
        text = "\n".join(str(p.get("text") or "") for p in parts).strip()
        return (bool(text), text or "Empty response from Gemini.")
    except Exception as exc:
        return False, f"Gemini request failed: {exc}"


def copy_prompt_for_manual_ai(
    prompt: str,
    target: str = "GPT/Claude",
    run_fn=subprocess.run,
) -> tuple[bool, str]:
    clean = str(prompt or "").strip()
    if not clean:
        return False, "Prompt cannot be empty."
    if is_private_prompt(clean):
        return False, f"Blocked: private data cannot be copied for external {target}."
    run_fn(
        ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $args[0]", clean],
        capture_output=True,
        timeout=4,
        creationflags=0x08000000 if os.name == "nt" else 0,
    )
    return True, f"Copied prompt to clipboard for {target}. Paste it there and bring the reply back, Master."


def merge_council_answers(answers: dict[str, str]) -> str:
    valid = {k: v.strip() for k, v in answers.items() if v and v.strip()}
    if not valid:
        return "No model responses available."
    if len(valid) == 1:
        name, text = next(iter(valid.items()))
        return f"[{name}] {text}"
    lines = [f"Council compared {len(valid)} models ({', '.join(valid.keys())}):"]
    for name, text in valid.items():
        clean_text = text.replace("\n", " ")
        preview = (clean_text[:600].rstrip() + "...") if len(clean_text) > 600 else clean_text
        lines.append(f"- {name}: {preview}")
    return "\n".join(lines)


def run_council(
    prompt: str,
    mode: str = "council",
    external_replies: dict[str, str] | None = None,
    ctx: pol.PolicyContext | None = None,
    post_fn: Callable[[str, dict[str, Any], int], dict[str, Any]] = _default_post_json,
) -> dict[str, Any]:
    q = str(prompt or "").strip()
    if not q:
        return {"ok": False, "error": "Council prompt cannot be empty.", "answers": {}}

    policy_ctx = ctx or pol.PolicyContext(turn_id="council")
    privacy_locked = is_private_prompt(q)
    use_external = (str(mode).lower() != "local") and not privacy_locked

    answers: dict[str, str] = {}
    notes: list[str] = []

    ok_loc, txt_loc = ask_ollama(q, post_fn=post_fn)
    if ok_loc:
        answers["Ollama"] = txt_loc
    else:
        notes.append(txt_loc)

    if privacy_locked:
        notes.append("Privacy lock active: kept strictly on local Ollama.")
    elif use_external:
        ok_gem, txt_gem = ask_gemini(q, ctx=policy_ctx, post_fn=post_fn)
        if ok_gem:
            answers["Gemini"] = txt_gem
        else:
            notes.append(txt_gem)

    if external_replies and not privacy_locked:
        for name, reply in external_replies.items():
            if reply and str(reply).strip():
                answers[str(name)] = str(reply).strip()
                policy_ctx.tainted = True

    return {
        "ok": bool(answers),
        "prompt": q,
        "privacy_locked": privacy_locked,
        "tainted": policy_ctx.tainted,
        "answers": answers,
        "notes": notes,
        "merged": merge_council_answers(answers),
    }


def format_council_report(res: dict[str, Any]) -> str:
    if not res.get("ok"):
        err = res.get("error") or "; ".join(res.get("notes") or ["unknown error"])
        return f"Council unavailable: {err}, Master."
    lines = [f"=== AI COUNCIL ({', '.join(res['answers'].keys())}) ===", res["merged"]]
    for n in res.get("notes") or []:
        lines.append(f"Note: {n}")
    return "\n".join(lines)

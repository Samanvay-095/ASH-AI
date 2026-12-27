"""Adaptive Multi-AI Council: fast single-model default + parallel 3-model council with Judge synthesis."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import subprocess
import threading
import urllib.request
from typing import Any, Callable

import ash_confidence as conf
import ash_policy as pol

OLLAMA_CHAT_URL = "http://127.0.0.1:11434/api/chat"
OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"

# Matches the prewarmed model in VRAM (qwen3.5:4b) to prevent VRAM swapping
def _load_configured_model(config_path: Path | None = None) -> str:
    try:
        import ash_understand as _au_cfg
        return _au_cfg.get_configured_model(config_path or _au_cfg.CONFIG_PATH)
    except Exception:
        return "qwen3.5:4b"

DEFAULT_LOCAL_MODEL = _load_configured_model()
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
GEMINI_FALLBACK_MODELS = ("gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-4-hydrogen")
GEMINI_FAST_MODEL = "gemini-3.5-flash-lite"
DEFAULT_OPENROUTER_MODEL = "openrouter/free"

OLLAMA_TIMEOUT = 25
CLOUD_TIMEOUT = 15

_POLICY_LOCK = threading.Lock()
_JUDGE_STATE = threading.local()

_PRIVATE_PATTERNS = (
    re.compile(r"[a-zA-Z]:\\", re.I),
    re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    re.compile(r"\b(?:my\s+(?:files?|emails?|notes?|passwords?|inbox|bank|vault)|\.env|api[_\s-]?key|secret\s+key)\b", re.I),
)

_DEEP_PATTERNS = (
    re.compile(r"\b(?:think\s+carefully|think\s+deeply|deep\s+(?:think|analysis|dive|research)|important|critical|evaluate|pros\s+and\s+cons|compare\s+.+\s+vs\.?\s+)\b", re.I),
)


def is_private_prompt(prompt: str) -> bool:
    text = str(prompt or "")
    return any(pat.search(text) for pat in _PRIVATE_PATTERNS)


def should_think_deeply(prompt: str) -> bool:
    text = str(prompt or "")
    return any(pat.search(text) for pat in _DEEP_PATTERNS)


def get_gemini_key() -> str | None:
    key = pol.get_secret("gemini_api_key")
    if key:
        return key.strip()
    env_key = os.environ.get("GEMINI_API_KEY", "").strip()
    return env_key or None


def get_openrouter_key() -> str | None:
    key = pol.get_secret("openrouter_api_key")
    if key:
        return key.strip()
    env_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    return env_key or None


def _default_post_json(
    url: str,
    payload: dict[str, Any],
    timeout: int = CLOUD_TIMEOUT,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    req_headers = {"Content-Type": "application/json", "User-Agent": "ASH-AI/1.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=req_headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def ask_ollama(
    prompt: str,
    model: str | None = None,
    post_fn: Callable[..., dict[str, Any]] = _default_post_json,
) -> tuple[bool, str]:
    resolved_model = model or _load_configured_model()
    payload = {
        "model": resolved_model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "think": False,
        "options": {"temperature": 0.2},
    }
    try:
        resp = post_fn(OLLAMA_CHAT_URL, payload, OLLAMA_TIMEOUT)
        msg = (resp.get("message") or {}).get("content", "")
        text = str(msg).strip()
        return (bool(text), text or "Empty response from Ollama.")
    except Exception as exc:
        return False, f"Ollama unavailable: {exc}"


def ask_gemini(
    prompt: str,
    model: str | None = None,
    ctx: pol.PolicyContext | None = None,
    post_fn: Callable[..., dict[str, Any]] = _default_post_json,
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
    models_to_try = (model,) if model else GEMINI_FALLBACK_MODELS
    last_err = "Empty response from Gemini."

    for m in models_to_try:
        with _POLICY_LOCK:
            dec = pol.authorize("ash-local.fetch_url", {"url": f"gemini:{m}"}, policy_ctx)
        if dec.action == "DENY":
            return False, dec.reason

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={key}"
        payload = {"contents": [{"parts": [{"text": prompt}]}]}
        try:
            resp = post_fn(url, payload, CLOUD_TIMEOUT)
            cands = resp.get("candidates") or []
            parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
            text = "\n".join(str(p.get("text") or "") for p in parts).strip()
            if text:
                return True, text
            last_err = f"Empty response from Gemini ({m})."
        except Exception as exc:
            last_err = f"Gemini ({m}) failed: {exc}"
            err_low = str(exc).lower()
            if any(tok in err_low for tok in ("503", "429", "timed out", "timeout", "unavailable")):
                continue
            return False, last_err

    return False, last_err


def ask_openrouter(
    prompt: str,
    model: str = DEFAULT_OPENROUTER_MODEL,
    ctx: pol.PolicyContext | None = None,
    post_fn: Callable[..., dict[str, Any]] = _default_post_json,
) -> tuple[bool, str]:
    if is_private_prompt(prompt):
        return False, "Blocked: private data stays on local Ollama and is never sent to OpenRouter."

    key = get_openrouter_key()
    if not key:
        return False, (
            "OpenRouter API key not set. Save your free key via: "
            "ash_policy.set_secret('openrouter_api_key', '<YOUR_KEY>') or OPENROUTER_API_KEY env var."
        )

    policy_ctx = ctx or pol.PolicyContext(turn_id="council-openrouter")
    with _POLICY_LOCK:
        dec = pol.authorize("ash-local.fetch_url", {"url": f"openrouter:{model}"}, policy_ctx)
    if dec.action == "DENY":
        return False, dec.reason

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "HTTP-Referer": "https://github.com/Samanvay-095/ASH-AI",
        "X-Title": "ASH-AI",
    }
    try:
        if post_fn is _default_post_json:
            resp = post_fn(OPENROUTER_CHAT_URL, payload, CLOUD_TIMEOUT, headers=headers)
        else:
            resp = post_fn(OPENROUTER_CHAT_URL, payload, CLOUD_TIMEOUT)
        choices = resp.get("choices") or []
        msg = (choices[0].get("message") or {}).get("content", "") if choices else ""
        text = str(msg).strip()
        return (bool(text), text or "Empty response from OpenRouter.")
    except Exception as exc:
        return False, f"OpenRouter request failed: {exc}"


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
    try:
        import ash_memory as _am_c
        _prev = _am_c.scrub_secrets(clean)
    except Exception:
        _prev = clean
    _prev = " ".join(_prev.split())
    _prev = (_prev[:60] + "...") if len(_prev) > 60 else _prev
    return True, f"Copied prompt '{_prev}' to clipboard for {target}. Paste it there and bring the reply back, Master."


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


def parse_judge_output(raw_text: str) -> tuple[bool, str]:
    """Extract leading CONFLICT: YES|NO flag from Judge output and return clean text."""
    text = str(raw_text or "").strip()
    m = re.match(r"^(?:CONFLICT\s*:\s*(YES|NO))\s*(?:\r?\n+|$)", text, re.I)
    if not m:
        return False, text
    conflict = m.group(1).upper() == "YES"
    cleaned = text[m.end() :].strip()
    return conflict, cleaned or text


def synthesize_council_answers(
    prompt: str,
    answers: dict[str, str],
    privacy_locked: bool = False,
    ctx: pol.PolicyContext | None = None,
    post_fn: Callable[..., dict[str, Any]] = _default_post_json,
) -> tuple[bool, str]:
    """Evaluate all council replies and produce ONE best, unified answer."""
    _JUDGE_STATE.conflict = False
    valid = {k: v.strip() for k, v in answers.items() if v and v.strip()}
    if not valid:
        return False, "No model responses available."
    if len(valid) == 1:
        return True, next(iter(valid.values()))

    candidates_block = "\n\n".join(f"### {name}\n{text[:1800]}" for name, text in valid.items())
    judge_prompt = (
        "You are ASH, an expert AI synthesizer. Evaluate the candidate answers below for the user's question. "
        "On the VERY FIRST LINE output exactly 'CONFLICT: YES' if the candidates contradict each other on key facts, "
        "or 'CONFLICT: NO' if they broadly agree. On the next line write ONE clear, direct, best-possible unified answer. "
        "Do NOT list 'Model A said / Model B said' - just give the final unified answer.\n\n"
        f"User question:\n{prompt}\n\n"
        f"Candidate answers:\n{candidates_block}"
    )

    if not privacy_locked and get_gemini_key():
        ok, text = ask_gemini(judge_prompt, ctx=ctx, post_fn=post_fn)
        if ok:
            conflict, cleaned = parse_judge_output(text)
            _JUDGE_STATE.conflict = conflict
            return True, cleaned

    ok_loc, text_loc = ask_ollama(judge_prompt, post_fn=post_fn)
    if ok_loc:
        conflict, cleaned = parse_judge_output(text_loc)
        _JUDGE_STATE.conflict = conflict
        return True, cleaned
    return False, merge_council_answers(valid)


def run_council(
    prompt: str,
    mode: str = "council",
    external_replies: dict[str, str] | None = None,
    ctx: pol.PolicyContext | None = None,
    post_fn: Callable[..., dict[str, Any]] = _default_post_json,
    synthesize: bool = True,
) -> dict[str, Any]:
    q = str(prompt or "").strip()
    if not q:
        return {"ok": False, "error": "Council prompt cannot be empty.", "answers": {}}

    policy_ctx = ctx or pol.PolicyContext(turn_id="council")
    privacy_locked = is_private_prompt(q)
    req_mode = str(mode or "council").lower()

    # Adaptive routing when mode="auto": fast single model unless deep thinking is requested
    if req_mode == "auto":
        req_mode = "council" if should_think_deeply(q) else "fast"

    use_external = (req_mode != "local") and not privacy_locked
    answers: dict[str, str] = {}
    notes: list[str] = []

    if not use_external:
        ok_loc, txt_loc = ask_ollama(q, post_fn=post_fn)
        if ok_loc:
            answers["Ollama"] = txt_loc
        else:
            notes.append(txt_loc)
        if privacy_locked:
            notes.append("Privacy lock active: kept strictly on local Ollama.")
    elif req_mode == "fast":
        # Fast path: Gemini Flash first (~2-3s), fallback to local Ollama
        if get_gemini_key():
            ok_gem, txt_gem = ask_gemini(q, model=GEMINI_FAST_MODEL, ctx=policy_ctx, post_fn=post_fn)
            if ok_gem:
                answers["Gemini"] = txt_gem
            else:
                notes.append(txt_gem)
        if not answers:
            ok_loc, txt_loc = ask_ollama(q, post_fn=post_fn)
            if ok_loc:
                answers["Ollama"] = txt_loc
            else:
                notes.append(txt_loc)
    else:
        # Deep council path: parallel Ollama + Gemini + OpenRouter
        tasks: list[tuple[str, Callable[[], tuple[bool, str]]]] = [
            ("Ollama", lambda: ask_ollama(q, post_fn=post_fn)),
            ("Gemini", lambda: ask_gemini(q, ctx=policy_ctx, post_fn=post_fn)),
        ]
        if get_openrouter_key():
            tasks.append(("OpenRouter", lambda: ask_openrouter(q, ctx=policy_ctx, post_fn=post_fn)))

        with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
            futures = [(name, pool.submit(fn)) for name, fn in tasks]
            for name, fut in futures:
                ok_m, txt_m = fut.result()
                if ok_m:
                    answers[name] = txt_m
                else:
                    notes.append(txt_m)

    if external_replies and not privacy_locked:
        for name, reply in external_replies.items():
            if reply and str(reply).strip():
                answers[str(name)] = str(reply).strip()
                policy_ctx.tainted = True

    merged = merge_council_answers(answers)
    best_answer = merged
    synthesized = False
    judge_conflict = False
    _JUDGE_STATE.conflict = False
    if synthesize and len(answers) > 1:
        ok_syn, syn_text = synthesize_council_answers(
            q,
            answers,
            privacy_locked=privacy_locked,
            ctx=policy_ctx,
            post_fn=post_fn,
        )
        judge_conflict = bool(getattr(_JUDGE_STATE, "conflict", False))
        if ok_syn and syn_text:
            best_answer = syn_text
            synthesized = True
    elif len(answers) == 1:
        best_answer = next(iter(answers.values()))

    conf_res = conf.assess_confidence(
        prompt=q,
        model_count=len(answers),
        judge_conflict=judge_conflict,
        tool_failed=not bool(answers),
    )

    return {
        "ok": bool(answers),
        "prompt": q,
        "mode": req_mode,
        "privacy_locked": privacy_locked,
        "tainted": policy_ctx.tainted,
        "answers": answers,
        "notes": notes,
        "merged": merged,
        "best_answer": best_answer,
        "synthesized": synthesized,
        "judge_conflict": judge_conflict,
        "confidence": conf_res.to_dict(),
    }


def format_council_report(res: dict[str, Any]) -> str:
    if not res.get("ok"):
        err = res.get("error") or "; ".join(res.get("notes") or ["unknown error"])
        return f"Council unavailable: {err}, Master."
    models = ", ".join(res["answers"].keys())
    tag = "SYNTHESIZED" if res.get("synthesized") else res.get("mode", "council").upper()
    body = res.get("best_answer") or res.get("merged") or ""
    lines = [f"=== ASH ({tag} | {models}) ===", body]
    for n in res.get("notes") or []:
        lines.append(f"Note: {n}")
    conf_line = (res.get("confidence") or {}).get("line", "")
    if conf_line:
        lines.append(conf_line)
    return "\n".join(lines)


def format_full_council_markdown(res: dict[str, Any], title: str | None = None) -> str:
    heading = title or f"AI Council: {res.get('prompt', '').strip()[:80]}"
    models = ", ".join((res.get("answers") or {}).keys()) or "None"
    lines = [
        f"# {heading}",
        "",
        f"- **Models:** {models}",
        f"- **Synthesized:** {bool(res.get('synthesized'))}",
        f"- **Privacy Locked:** {bool(res.get('privacy_locked'))}",
        "",
        "## Prompt",
        "",
        str(res.get("prompt") or "").strip(),
        "",
    ]
    if res.get("best_answer"):
        lines.extend(["## ASH Best Answer", "", str(res["best_answer"]).strip(), ""])
    for name, text in (res.get("answers") or {}).items():
        lines.extend([f"## {name}", "", str(text).strip(), ""])
    notes = res.get("notes") or []
    if notes:
        lines.append("## Notes")
        lines.append("")
        for n in notes:
            lines.append(f"- {n}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"

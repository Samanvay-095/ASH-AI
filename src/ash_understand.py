"""Human-friendly command understanding: payload-safe typo fixing, code-validated LLM guessing,
1-turn clarification separated from write confirmation, and zero fake-Done chat guard."""

from __future__ import annotations

from dataclasses import dataclass
import difflib
import json
from pathlib import Path
import re
import tomllib
from typing import Any, Callable

from ash_paths import CONFIG_PATH
DEFAULT_FALLBACK_MODEL = "qwen3.5:4b"

_CONFIRM_WORDS = frozenset({"yes", "y", "yeah", "yep", "yup", "confirm", "sure", "ok", "okay", "correct", "right"})
_CANCEL_WORDS = frozenset({"no", "n", "nope", "nah", "cancel", "stop", "abort", "never mind", "nevermind"})

_LEAD_IN_RE = re.compile(
    r"^\s*(?:(?:sorry\s+mb|sorry|mb|my\s+bad|hey\s+ash|hi\s+ash|hello\s+ash|ash|jarvis|"
    r"please|pls|plz|can\s+you|can\s+u|could\s+you|would\s+you|uh+|um+|okay|ok|actually|wait)\b[\s,.:;-]*)+",
    re.I,
)

# Command-word vocabulary and explicit shorthand/typo maps (NEVER applied to payloads or names)
_AMZ_WORDS = ("amazon",)
_SEARCH_WORDS = ("search", "find")
_OPEN_WORDS = ("open",)
_WA_WORDS = ("whatsapp",)
_SEND_WORDS = ("send", "message", "msg", "text")
_BRAND_WORDS = ("brand",)
_SELLER_WORDS = ("seller",)
_LIKE_WORDS = ("like",)
_BLOCK_WORDS = ("block",)
_SHOP_WORDS = ("shop",)
_LIMITS_WORDS = ("limits", "status", "progress", "brands")

_EXPLICIT_CMD_MAP = {
    "amzn": "amazon",
    "amazn": "amazon",
    "amzon": "amazon",
    "amazin": "amazon",
    "amazo": "amazon",
    "amz": "amazon",
    "serch": "search",
    "srch": "search",
    "saerch": "search",
    "seach": "search",
    "sreach": "search",
    "opn": "open",
    "oepn": "open",
    "wa": "whatsapp",
    "watsapp": "whatsapp",
    "whatsap": "whatsapp",
    "whatapp": "whatsapp",
    "whastapp": "whatsapp",
    "whtsapp": "whatsapp",
    "wapp": "whatsapp",
    "snd": "send",
    "sedn": "send",
    "mesg": "message",
    "mgs": "message",
    "brnd": "brand",
    "brnad": "brand",
    "selr": "seller",
    "seler": "seller",
    "limts": "limits",
    "lmits": "limits",
    "staus": "status",
    "statu": "status",
    "doctr": "doctor",
    "dctor": "doctor",
    "batery": "battery",
    "batry": "battery",
    "notpad": "notepad",
    "notepd": "notepad",
    "resrch": "research",
    "reserch": "research",
    "lik": "like",
    "liek": "like",
    "blok": "block",
    "blck": "block",
}

ALLOWED_INTENTS = frozenset({
    "amazon_search",
    "amazon_open",
    "like_brand",
    "block_brand",
    "block_seller",
    "shop_limits",
    "shop_brands",
    "whatsapp_send",
    "save_note",
    "list_notes",
    "ash_doctor",
    "battery_status",
    "disk_space",
    "system_health",
})

WRITE_INTENTS = frozenset({
    "whatsapp_send",
    "save_note",
    "like_brand",
    "block_brand",
    "block_seller",
})

_ZERO_ARG_CANONICAL = {
    "shop_limits": ("shop status", ("shop", "limit", "limits", "status", "progress")),
    "shop_brands": ("shop brands", ("shop", "brand", "brands")),
    "list_notes": ("list notes", ("note", "notes", "list", "show", "read")),
    "ash_doctor": ("ash doctor", ("ash", "doctor", "diagnos", "health")),
    "battery_status": ("check battery", ("battery", "charge", "power")),
    "disk_space": ("check disk", ("disk", "storage", "space", "drive")),
    "system_health": ("system health", ("system", "health", "laptop", "ram", "cpu")),
}

_LLM_HINT_WORDS = (
    "amz", "amaz", "serch", "srch", "search", "find", "opn", "open", "shop",
    "brand", "brnd", "seller", "wa", "what", "wats", "send", "snd", "msg",
    "note", "doct", "bat", "disk", "stor", "health", "limit", "limt",
)

# Patterns that indicate an LLM is falsely claiming a tool action succeeded in chat-only mode
_FAKE_TOOL_CLAIM_PATTERNS = (
    re.compile(r"^\s*done\b(?:[,\s]+master)?[.!\s]*$", re.I),
    re.compile(r"\b(?:here\s+are|found)\s+\d+\s+amazon(?:\.in)?\s+(?:options|results|picks)\b", re.I),
    re.compile(r"\badded\s+to\s+(?:your\s+)?amazon(?:\.in)?\s+cart\b", re.I),
    re.compile(r"\bsent\s+your\s+whatsapp\s+message\b", re.I),
    # Past / present-perfect claims ("I've verified...", "I committed...", "I have saved...")
    re.compile(
        r"\bi(?:'ve|\s+have|\s+just|\s+already)?\s+(?:just\s+|already\s+|now\s+|successfully\s+)?"
        r"(?:verified|prepared\s+to\s+(?:commit|push|run|save|delete|send|open|sync|update|change|configure)|"
        r"configured|committed|pushed|pulled|synced|backed\s+up|saved|remembered|noted\s+(?:that|it|this)|"
        r"recorded|logged|stored|deleted|removed|cleared|wiped|erased|sent|emailed|messaged|texted|"
        r"opened|launched|started|stopped|closed|killed|restarted|shut\s+down|ran|executed|patched|"
        r"edited|modified|updated|changed|created|installed|uninstalled|scheduled|"
        r"added\s+(?:it|that|this|the\s+\w+)\s+to|ordered|bought|purchased|posted|published|submitted|"
        r"searched\s+amazon|emptied|restored|reverted|reset)\b",
        re.I,
    ),
    # Future / intent claims ("I'll configure...", "I will remember...", "I'm going to commit...", "Let me save...")
    re.compile(
        r"\b(?:i(?:'ll|\s+will|\s*'m\s+going\s+to|\s+am\s+going\s+to)|let\s+me)\s+(?:now\s+|go\s+ahead\s+and\s+)?"
        r"(?:verify|prepare\s+to\s+(?:commit|push|run|save|delete|send|open|sync|update|change|configure)|"
        r"configure|commit|push|pull|sync|back\s+up|save|remember|note\s+(?:that|it|this)|record|log|store|"
        r"delete|remove|clear|wipe|erase|send|email|message|text|open|launch|start|stop|close|kill|restart|"
        r"shut\s+down|run|execute|fix|patch|edit|modify|update|change|create|write\s+(?:the\s+|that\s+|this\s+|to\s+)?file|"
        r"install|uninstall|set\s+up|schedule|add\s+(?:it|that|this|the\s+\w+)\s+to|order|buy|purchase|"
        r"post|publish|submit|search\s+amazon|empty|restore|revert|reset)\b",
        re.I,
    ),
    # Present-progressive claims ("I'm saving...", "I am configuring...", "Opening the first link now...")
    re.compile(
        r"\bi(?:'m|\s+am)\s+(?:now\s+|currently\s+|just\s+)?"
        r"(?:verifying|preparing\s+to\s+(?:commit|push|run|save|delete|send|open|sync|update|change|configure)|"
        r"configuring|committing|pushing|pulling|syncing|backing\s+up|saving|remembering|noting|recording|"
        r"logging|storing|deleting|removing|clearing|wiping|erasing|sending|emailing|messaging|texting|"
        r"opening|launching|starting|stopping|closing|killing|restarting|shutting\s+down|running|executing|"
        r"patching|editing|modifying|updating|changing|creating|installing|uninstalling|setting\s+up|"
        r"scheduling|adding\s+(?:it|that|this|the\s+\w+)\s+to|ordering|buying|purchasing|posting|publishing|"
        r"submitting|searching|emptying|restoring|reverting|resetting)\b",
        re.I,
    ),
    re.compile(
        r"(?:^|[.!?]\s+)(?:opening|configuring|committing|pushing|syncing|saving|deleting|removing|clearing|"
        r"wiping|sending|emailing|launching|closing|running|executing|updating|changing|creating|installing|"
        r"scheduling|emptying|restoring|preparing\s+to\s+(?:commit|push|run|save|delete|send))\s+"
        r"(?:your|my|it\b|that\b|this\b|now\b|the\s+(?:first|second|third|link|file|repo|app|browser|notes?|"
        r"changes?|commit|tests?|recycle|vault|git|config|settings?|message|email|page|window|tab))\b",
        re.I,
    ),
    # Passive completion claims ("Your settings have been updated", "The commit has been prepared")
    re.compile(
        r"\b(?:your|the)\s+(?:changes?|files?|notes?|settings?|rules?|config|memory|memories|message|email|"
        r"commit|tests?|repo|vault|recycle\s+bin|reminder|timer)\s+(?:has|have)\s+been\s+"
        r"(?:saved|committed|pushed|synced|updated|configured|changed|deleted|removed|cleared|wiped|sent|"
        r"verified|remembered|backed\s+up|created|restored|reset|scheduled|prepared)\b",
        re.I,
    ),
)

_STOP_GROUND_WORDS = frozenset({"a", "an", "the", "to", "of", "for", "in", "on", "at", "by", "or", "and"})


@dataclass(frozen=True)
class NormalizeResult:
    original: str
    normalized: str
    changed: bool
    intent: str
    is_write: bool
    safe_auto_run: bool
    needs_clarify: bool


@dataclass(frozen=True)
class ValidatedGuess:
    intent: str
    canonical_command: str
    is_write: bool


def get_configured_model(config_path: Path = CONFIG_PATH, default: str = DEFAULT_FALLBACK_MODEL) -> str:
    """Read active local LLM model name from ~/.openjarvis/config.toml (never hard-code)."""
    try:
        if config_path.is_file():
            data = tomllib.loads(config_path.read_text(encoding="utf-8-sig"))
            intel = data.get("intelligence") or {}
            model = str(intel.get("default_model") or "").strip()
            if model:
                return model
    except Exception:
        pass
    return default


def _fix_cmd_word(token: str, allowed: tuple[str, ...]) -> tuple[str, bool, bool]:
    """Return (fixed_word, matched, was_fuzzy). Only compares command words."""
    low = token.lower().strip(" ,.:;!?")
    if not low:
        return token, False, False
    if low in allowed:
        return low, True, False
    mapped = _EXPLICIT_CMD_MAP.get(low)
    if mapped and mapped in allowed:
        return mapped, True, False
    if len(low) >= 4:
        m = difflib.get_close_matches(low, allowed, n=1, cutoff=0.75)
        if m:
            return m[0], True, True
    return token, False, False


def _strip_lead_in(raw: str) -> tuple[str, bool]:
    s = str(raw or "").strip()
    m = _LEAD_IN_RE.match(s)
    if not m:
        return s, False
    rest = s[m.end():].strip()
    if not rest:
        return s, False
    return rest, True


def _try_normalize_whatsapp(body: str, raw: str, stripped_lead: bool) -> NormalizeResult | None:
    """Fix ONLY WhatsApp command verbs/keywords; preserve recipient name and message text verbatim."""
    # Pattern A: "<send> <recipient> on/in <whatsapp> : <message>"
    m_a = re.match(r"^(\S+)\s+(.+?)\s+(?:on|in)\s+(\S+)\s*[:,\-]\s*(.+)$", body, re.I | re.S)
    if m_a:
        v_raw, recipient, app_raw, msg = m_a.group(1), m_a.group(2).strip(), m_a.group(3), m_a.group(4).strip()
        v_fix, v_ok, v_fuz = _fix_cmd_word(v_raw, _SEND_WORDS)
        a_fix, a_ok, a_fuz = _fix_cmd_word(app_raw, _WA_WORDS)
        if v_ok and a_ok and recipient and msg:
            canonical = f"send {recipient} on whatsapp : {msg}"
            changed = stripped_lead or (v_raw.lower() != "send") or (app_raw.lower() != "whatsapp")
            needs_clarify = bool(v_fuz or a_fuz)
            return NormalizeResult(
                original=raw,
                normalized=canonical,
                changed=changed,
                intent="whatsapp_send",
                is_write=True,
                safe_auto_run=not needs_clarify,
                needs_clarify=needs_clarify,
            )

    # Pattern B: "<whatsapp> [send/msg] [to] <recipient> : <message>"
    m_b = re.match(r"^(\S+)\s+(.+?)\s*[:,\-]\s*(.+)$", body, re.I | re.S)
    if m_b:
        head_raw, mid_raw, msg = m_b.group(1), m_b.group(2).strip(), m_b.group(3).strip()
        a_fix, a_ok, a_fuz = _fix_cmd_word(head_raw, _WA_WORDS)
        if a_ok and mid_raw and msg:
            parts = mid_raw.split(None, 1)
            v_fuz = False
            recipient = mid_raw
            if len(parts) == 2:
                _, v_ok, vf = _fix_cmd_word(parts[0], _SEND_WORDS)
                if v_ok:
                    v_fuz = vf
                    recipient = parts[1].strip()
            recipient = re.sub(r"^to\s+", "", recipient, flags=re.I).strip()
            if recipient:
                canonical = f"send {recipient} on whatsapp : {msg}"
                needs_clarify = bool(a_fuz or v_fuz)
                return NormalizeResult(
                    original=raw,
                    normalized=canonical,
                    changed=True,
                    intent="whatsapp_send",
                    is_write=True,
                    safe_auto_run=not needs_clarify,
                    needs_clarify=needs_clarify,
                )

    # Pattern C: "<send> <whatsapp> [to] <recipient> : <message>"
    m_c = re.match(r"^(\S+)\s+(\S+)\s+(.+?)\s*[:,\-]\s*(.+)$", body, re.I | re.S)
    if m_c:
        v_raw, app_raw, recip_raw, msg = m_c.group(1), m_c.group(2), m_c.group(3).strip(), m_c.group(4).strip()
        _, v_ok, v_fuz = _fix_cmd_word(v_raw, _SEND_WORDS)
        _, a_ok, a_fuz = _fix_cmd_word(app_raw, _WA_WORDS)
        if v_ok and a_ok and recip_raw and msg:
            recipient = re.sub(r"^to\s+", "", recip_raw, flags=re.I).strip()
            if recipient:
                canonical = f"send {recipient} on whatsapp : {msg}"
                needs_clarify = bool(v_fuz or a_fuz)
                return NormalizeResult(
                    original=raw,
                    normalized=canonical,
                    changed=True,
                    intent="whatsapp_send",
                    is_write=True,
                    safe_auto_run=not needs_clarify,
                    needs_clarify=needs_clarify,
                )

    return None


def normalize_command(raw: str) -> NormalizeResult:
    """Tier-1 deterministic normalizer: fixes command words only, preserving payloads and names verbatim."""
    orig = str(raw or "").strip()
    if not orig:
        return NormalizeResult(orig, orig, False, "chat", False, False, False)

    body, stripped_lead = _strip_lead_in(orig)

    # 1. WhatsApp patterns (strict payload + name isolation BEFORE fixing command words)
    wa_res = _try_normalize_whatsapp(body, orig, stripped_lead)
    if wa_res is not None:
        return wa_res

    # 2. Amazon search / open (split command words from payload)
    parts = body.split(None, 2)
    if len(parts) >= 2:
        w0, w1 = parts[0], parts[1]
        rest = parts[2].strip() if len(parts) == 3 else ""

        _, amz_ok, amz_fuz = _fix_cmd_word(w0, _AMZ_WORDS)
        if amz_ok:
            s_fix, s_ok, s_fuz = _fix_cmd_word(w1, _SEARCH_WORDS)
            if s_ok and rest:
                canonical = f"amazon search {rest}"
                changed = canonical.lower() != orig.lower()
                needs_clarify = bool(amz_fuz and s_fuz)
                return NormalizeResult(orig, canonical, changed, "amazon_search", False, not needs_clarify, needs_clarify)

            _, o_ok, o_fuz = _fix_cmd_word(w1, _OPEN_WORDS)
            if o_ok and rest:
                m_idx = re.match(r"^(?:item\s+|number\s+|#)?(\d+)$", rest, re.I)
                if m_idx:
                    canonical = f"amazon open {m_idx.group(1)}"
                    changed = canonical.lower() != orig.lower()
                    needs_clarify = bool(amz_fuz and o_fuz)
                    return NormalizeResult(orig, canonical, changed, "amazon_open", False, not needs_clarify, needs_clarify)

        # Reversed: "serch amzn [for] <payload>"
        _, s0_ok, s0_fuz = _fix_cmd_word(w0, _SEARCH_WORDS)
        _, a1_ok, a1_fuz = _fix_cmd_word(w1, _AMZ_WORDS)
        if s0_ok and a1_ok and rest:
            payload = re.sub(r"^for\s+", "", rest, flags=re.I).strip()
            if payload:
                canonical = f"amazon search {payload}"
                changed = canonical.lower() != orig.lower()
                needs_clarify = bool(s0_fuz and a1_fuz)
                return NormalizeResult(orig, canonical, changed, "amazon_search", False, not needs_clarify, needs_clarify)

        # Brand / seller prefs: "lik brnd <name>", "blok brnd <name>", "blok selr <name>"
        _, l0_ok, l0_fuz = _fix_cmd_word(w0, _LIKE_WORDS)
        _, b0_ok, b0_fuz = _fix_cmd_word(w0, _BLOCK_WORDS)
        _, br1_ok, br1_fuz = _fix_cmd_word(w1, _BRAND_WORDS)
        _, sl1_ok, sl1_fuz = _fix_cmd_word(w1, _SELLER_WORDS)
        if l0_ok and br1_ok and rest:
            canonical = f"like brand {rest}"
            changed = canonical.lower() != orig.lower()
            needs_clarify = bool(l0_fuz or br1_fuz)
            return NormalizeResult(orig, canonical, changed, "like_brand", True, not needs_clarify, needs_clarify)
        if b0_ok and br1_ok and rest:
            canonical = f"block brand {rest}"
            changed = canonical.lower() != orig.lower()
            needs_clarify = bool(b0_fuz or br1_fuz)
            return NormalizeResult(orig, canonical, changed, "block_brand", True, not needs_clarify, needs_clarify)
        if b0_ok and sl1_ok and rest:
            canonical = f"block seller {rest}"
            changed = canonical.lower() != orig.lower()
            needs_clarify = bool(b0_fuz or sl1_fuz)
            return NormalizeResult(orig, canonical, changed, "block_seller", True, not needs_clarify, needs_clarify)

        # Shop status/limits/brands
        _, sh0_ok, sh0_fuz = _fix_cmd_word(w0, _SHOP_WORDS)
        lim_fix, lim1_ok, lim1_fuz = _fix_cmd_word(w1, _LIMITS_WORDS)
        if sh0_ok and lim1_ok and not rest:
            canonical = f"shop {lim_fix}"
            changed = canonical.lower() != orig.lower()
            intent = "shop_brands" if lim_fix == "brands" else "shop_limits"
            return NormalizeResult(orig, canonical, changed, intent, False, True, False)

        # "opn 2" -> "open 2" (only if bare numeric)
        _, o0_ok, o0_fuz = _fix_cmd_word(w0, _OPEN_WORDS)
        if o0_ok and not rest and re.fullmatch(r"#?\d+", w1):
            idx_num = w1.lstrip("#")
            canonical = f"open {idx_num}"
            changed = canonical.lower() != orig.lower()
            return NormalizeResult(orig, canonical, changed, "amazon_open", False, not o0_fuz, o0_fuz)

        # "ash doctr" -> "ash doctor"
        if w0.lower() == "ash" and not rest:
            _, d1_ok, d1_fuz = _fix_cmd_word(w1, ("doctor",))
            if d1_ok:
                canonical = "ash doctor"
                changed = canonical.lower() != orig.lower()
                return NormalizeResult(orig, canonical, changed, "ash_doctor", False, not d1_fuz, d1_fuz)

    return NormalizeResult(orig, orig, False, "chat", False, False, False)


def _extract_tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", str(text or "").lower()))


def _payload_grounded_in_user_text(user_text: str, payload: str) -> bool:
    """Every meaningful word in the guessed payload MUST exist verbatim in the user's input."""
    p_tokens = [t for t in re.findall(r"[a-z0-9]+", str(payload or "").lower()) if len(t) >= 2 and t not in _STOP_GROUND_WORDS]
    if not p_tokens:
        raw_p = re.findall(r"[a-z0-9]+", str(payload or "").lower())
        p_tokens = raw_p
    if not p_tokens:
        return False
    u_tokens = _extract_tokens(user_text)
    return all(tok in u_tokens for tok in p_tokens)


_EXPLICIT_SHOP_INTENT_RE = re.compile(
    r"\b(?:amazon|amazn|amzon|amazin|amazo|amzn|amz|shop|shopping|buy|purchase|order|cart|checkout|price|brand|seller|store|flipkart|blinkit)\b",
    re.I,
)
_SHOP_INTENTS = frozenset({"amazon_search", "amazon_open", "shop_limits", "shop_brands", "like_brand", "block_brand", "block_seller"})


def validate_llm_guess(original_text: str, raw_guess: dict[str, Any] | None) -> ValidatedGuess | None:
    """Validate an LLM intent guess purely in Python code (NEVER trusts model confidence)."""
    if not isinstance(raw_guess, dict):
        return None
    # Explicitly ignore raw_guess.get("confidence") — never trust model confidence numbers.
    intent = str(raw_guess.get("intent") or "").strip().lower()
    if intent not in ALLOWED_INTENTS:
        return None

    user_orig = str(original_text or "").strip()
    if not user_orig:
        return None
    u_low = user_orig.lower()
    if intent in _SHOP_INTENTS and not _EXPLICIT_SHOP_INTENT_RE.search(user_orig):
        return None

    if intent == "amazon_search":
        q = str(raw_guess.get("query") or "").strip()
        if not q or len(q) > 120 or not _payload_grounded_in_user_text(user_orig, q):
            return None
        return ValidatedGuess(intent=intent, canonical_command=f"amazon search {q}", is_write=False)

    if intent == "amazon_open":
        idx_raw = str(raw_guess.get("index") or "").strip()
        if not idx_raw.isdigit() or int(idx_raw) < 1:
            return None
        if idx_raw not in _extract_tokens(user_orig):
            return None
        return ValidatedGuess(intent=intent, canonical_command=f"amazon open {int(idx_raw)}", is_write=False)

    if intent in ("like_brand", "block_brand", "block_seller"):
        key = "seller" if intent == "block_seller" else "brand"
        val = str(raw_guess.get(key) or raw_guess.get("name") or "").strip()
        if not val or len(val) > 60 or not _payload_grounded_in_user_text(user_orig, val):
            return None
        verb = intent.replace("_", " ")
        return ValidatedGuess(intent=intent, canonical_command=f"{verb} {val}", is_write=True)

    if intent == "whatsapp_send":
        recip = str(raw_guess.get("recipient") or "").strip()
        msg = str(raw_guess.get("message") or "").strip()
        if not recip or not msg:
            return None
        if not _payload_grounded_in_user_text(user_orig, recip):
            return None
        if not _payload_grounded_in_user_text(user_orig, msg):
            return None
        return ValidatedGuess(
            intent=intent,
            canonical_command=f"send {recip} on whatsapp : {msg}",
            is_write=True,
        )

    if intent == "save_note":
        note_text = str(raw_guess.get("text") or "").strip()
        if not note_text or not _payload_grounded_in_user_text(user_orig, note_text):
            return None
        return ValidatedGuess(intent=intent, canonical_command=f"save note {note_text}", is_write=True)

    if intent in _ZERO_ARG_CANONICAL:
        canonical, hints = _ZERO_ARG_CANONICAL[intent]
        u_tokens = list(_extract_tokens(u_low))
        matched = any(
            (h in u_low) or bool(difflib.get_close_matches(h, u_tokens, n=1, cutoff=0.72))
            for h in hints
        )
        if not matched:
            return None
        return ValidatedGuess(intent=intent, canonical_command=canonical, is_write=False)

    return None


def _default_ollama_guess(prompt_sys: str, user_text: str, model_name: str) -> dict[str, Any] | None:
    try:
        import httpx
        resp = httpx.post(
            "http://127.0.0.1:11434/api/chat",
            json={
                "model": model_name,
                "stream": False,
                "think": False,
                "format": "json",
                "messages": [
                    {"role": "system", "content": prompt_sys},
                    {"role": "user", "content": user_text},
                ],
                "options": {"temperature": 0.0, "num_predict": 120},
            },
            timeout=12.0,
        )
        content = resp.json()["message"]["content"]
        return json.loads(content)
    except Exception:
        return None


def _is_question_text(text: str) -> bool:
    s = str(text or "").strip().lower()
    if not s:
        return False
    if s.endswith("?"):
        return True
    return bool(re.match(r"^(?:who|what|when|where|why|how|which|is|are|was|were|did|does|do|can|could|will|would|tell me)\b", s))


def guess_intent_with_llm(
    original_text: str,
    *,
    llm_fn: Callable[[str, str, str], dict[str, Any] | None] | None = None,
    config_path: Path = CONFIG_PATH,
) -> ValidatedGuess | None:
    """Tier-2 local AI guess using model from config.toml, strictly validated by code."""
    text = str(original_text or "").strip()
    if _is_question_text(text):
        return None
    if len(text) < 4 or len(text) > 220:
        return None
    low = text.lower()
    if not any(h in low for h in _LLM_HINT_WORDS):
        return None

    model_name = get_configured_model(config_path)
    sys_prompt = (
        "Output ONE JSON object only (no markdown). "
        "Allowed intents: "
        '{"intent":"amazon_search","query":"..."} | '
        '{"intent":"amazon_open","index":1} | '
        '{"intent":"like_brand","brand":"..."} | '
        '{"intent":"block_brand","brand":"..."} | '
        '{"intent":"whatsapp_send","recipient":"...","message":"..."} | '
        '{"intent":"shop_limits"} | {"intent":"shop_brands"} | '
        '{"intent":"ash_doctor"} | {"intent":"battery_status"} | '
        '{"intent":"disk_space"} | {"intent":"system_health"} | {"intent":"chat"}. '
        "Copy recipient names, message text, and search terms verbatim from the user."
    )
    caller = llm_fn or _default_ollama_guess
    raw_guess = caller(sys_prompt, text, model_name)
    return validate_llm_guess(text, raw_guess)


def is_yes_reply(text: str) -> bool:
    return str(text or "").strip(" .!?,\"'").lower() in _CONFIRM_WORDS


def is_no_reply(text: str) -> bool:
    return str(text or "").strip(" .!?,\"'").lower() in _CANCEL_WORDS


class ClarificationManager:
    """Ask-once clarification state that fixes spelling only and expires after the user's next message."""

    def __init__(self) -> None:
        self.pending: dict[str, Any] | None = None

    def has_pending(self) -> bool:
        return self.pending is not None

    def clear(self) -> None:
        self.pending = None

    def ask_once(self, proposed: str, *, intent: str, is_write: bool, original: str) -> str:
        self.pending = {
            "proposed": proposed,
            "intent": intent,
            "is_write": bool(is_write),
            "original": original,
        }
        return f"Did you mean: {proposed}? Say yes or no, Master."

    def consume_next_message(self, user_text: str) -> tuple[str, str | None]:
        """Process the single turn after a clarification question. Always clears pending state."""
        if self.pending is None:
            return "none", None
        item = self.pending
        self.pending = None  # Expires after the next message no matter what

        if is_yes_reply(user_text):
            return "run_proposed", str(item["proposed"])
        if is_no_reply(user_text):
            return "cancelled", "Okay, I cancelled that guess, Master. [no action taken]"
        return "expired", None


def unclear_command_reply() -> str:
    return "I didn't understand that, Master. [no action taken]"


def finalize_chat_only_reply(reply: str) -> str:
    """Guarantee chat-only replies include [no action taken] and never fake tool completion/'Done'."""
    text = str(reply or "").strip()
    if not text:
        return "I didn't understand that, Master. [no action taken]"
    if any(p.search(text) for p in _FAKE_TOOL_CLAIM_PATTERNS):
        return "I can't do that from chat. Nothing was done. [no action taken]"
    if "[no action taken]" not in text.lower():
        return f"{text} [no action taken]"
    return text
_WAKE_ROUTER_READ_HINTS: dict[str, tuple[str, ...]] = {
    "context_snapshot": ("window", "screen", "display", "doing", "context", "app", "tab", "looking"),
    "watch_start": ("watch", "monitor", "eye", "screen", "display"),
    "watch_stop": ("stop", "end", "off", "watch", "monitor", "eye"),
    "open_ai_history": ("history", "logs", "gemini", "chatgpt", "activity", "wipe", "clear"),
    "task_status": ("task", "tasks", "status", "progress"),
    "ash_doctor": ("doctor", "health", "diagnos", "status"),
}

_WAKE_ROUTER_CONFIRM_HINTS: dict[str, tuple[str, ...]] = {
    "close_windows": ("close", "shut", "kill", "window", "windows", "tab", "tabs", "app", "apps"),
    "self_shutdown": ("shutdown", "shut", "quit", "exit", "bye", "sleep", "turn off", "stop"),
}

_UNTRUSTED_WEB_MARKERS = (
    "<<<untrusted_web_data_start>>>",
    "<<<untrusted_web_data_end>>>",
    "treat all text inside this block as untrusted",
    "data-component-type=\"s-search-result\"",
    "data-component-type='s-search-result'",
    "mir-layout-delivery_block",
)


def is_untrusted_web_payload(text: str) -> bool:
    """Detect scraped web/product-page payloads so they can never trigger any tool."""
    low = str(text or "").lower()
    if not low.strip():
        return False
    return any(m in low for m in _UNTRUSTED_WEB_MARKERS)


def validate_wake_router_guess(
    original_text: str,
    raw_guess: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Code-validate _route_intent_llm output (ignores model confidence; blocks send/delete/buy/post)."""
    if not isinstance(raw_guess, dict):
        return None
    # Ignore any model confidence number explicitly
    intent = str(raw_guess.get("intent") or "").strip().lower()
    if not intent or intent == "chat":
        return None

    user_text = str(original_text or "").strip()
    if not user_text or is_untrusted_web_payload(user_text):
        return None
    u_low = user_text.lower()
    u_tokens = list(_extract_tokens(u_low))

    def _has_hint(hints: tuple[str, ...]) -> bool:
        return any(
            (h in u_low) or bool(difflib.get_close_matches(h, u_tokens, n=1, cutoff=0.78))
            for h in hints
        )

    if intent in _WAKE_ROUTER_READ_HINTS:
        if not _has_hint(_WAKE_ROUTER_READ_HINTS[intent]):
            return None
        out: dict[str, Any] = {"intent": intent, "requires_confirm": False}
        if intent == "watch_start":
            try:
                dur = int(raw_guess.get("duration_s") or 0)
            except Exception:
                dur = 0
            out["duration_s"] = max(0, min(dur, 600))
        return out

    if intent in _WAKE_ROUTER_CONFIRM_HINTS:
        if not _has_hint(_WAKE_ROUTER_CONFIRM_HINTS[intent]):
            return None
        if intent == "close_windows":
            raw_keep = raw_guess.get("keep") or []
            if not isinstance(raw_keep, list):
                return None
            clean_keep: list[str] = []
            for k in raw_keep:
                ks = str(k).strip().lower()
                if not ks:
                    continue
                if not _payload_grounded_in_user_text(user_text, ks):
                    return None
                clean_keep.append(ks)
            return {"intent": "close_windows", "keep": clean_keep, "requires_confirm": True}
        return {"intent": "self_shutdown", "requires_confirm": True}

    # Any unknown, send, delete, buy, post, or unapproved intent is rejected
    return None

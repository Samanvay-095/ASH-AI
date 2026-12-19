"""Safe WhatsApp Desktop messaging: raw phone numbers, .txt/.json contacts, policy gate, and focus-verified send."""

from __future__ import annotations

import ctypes
from pathlib import Path
import json
import os
import re
import time
from typing import Any, Callable
from urllib.parse import quote

import ash_policy as pol
import ash_screen_agent as scr

WA_JSON_PATH = pol.RUNTIME_DIR / "whatsapp_contacts.json"
WA_TXT_PATH = pol.RUNTIME_DIR / "whatsapp_contacts.txt"

EXACT_CONFIRM_PHRASES = frozenset({
    "yes", "yeah", "yep", "confirm", "send", "send it", "send this", "do it", "go ahead", "yes send", "yes send it",
})
EXACT_CANCEL_PHRASES = frozenset({
    "no", "nope", "cancel", "stop", "never mind", "nevermind", "abort", "dont send", "don't send",
})

_PHONE_CHARS_RE = re.compile(r"^[\d\s+\-()]+$")
_TXT_SPLIT_RE = re.compile(r"\s*[:=,|-]\s*", re.U)


def normalize_phone(raw: str, default_cc: str = "91") -> str | None:
    """Normalize a phone string to E.164 digits without '+'; auto-prefix 10-digit Indian numbers with 91."""
    text = str(raw or "").strip()
    if not text:
        return None
    digits = re.sub(r"\D", "", text)
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        digits = f"{default_cc}{digits}"
    if 11 <= len(digits) <= 15:
        return digits
    return None


def parse_contacts_txt(path: Path = WA_TXT_PATH) -> dict[str, str]:
    """Parse plain-text contacts file ('Name: 9876543210', 'Name = 91...', 'Name, 9876543210')."""
    contacts: dict[str, str] = {}
    if not path.is_file():
        return contacts
    for raw_line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        m = re.match(r"^([^:=,|\t]+?)\s*[:=,|\t]\s*(.+)$", line)
        if not m:
            # Also support whitespace-separated "Name 9876543210"
            m = re.match(r"^(.+?)\s+([+\d][\d\s\-()]{8,})$", line)
        if not m:
            continue
        name = m.group(1).strip()
        phone = normalize_phone(m.group(2).strip())
        if name and phone:
            contacts[name] = phone
    return contacts


def load_all_contacts(
    json_path: Path = WA_JSON_PATH,
    txt_path: Path = WA_TXT_PATH,
) -> dict[str, str]:
    """Load contacts from both JSON and TXT (TXT entries override JSON on exact name match)."""
    merged: dict[str, str] = {}
    if json_path.is_file():
        try:
            data = json.loads(json_path.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                for k, v in data.items():
                    phone = normalize_phone(str(v))
                    if str(k).strip() and phone:
                        merged[str(k).strip()] = phone
        except Exception:
            pass

    for k, v in parse_contacts_txt(txt_path).items():
        merged[k] = v
    return merged


def resolve_recipient(
    who: str,
    *,
    json_path: Path = WA_JSON_PATH,
    txt_path: Path = WA_TXT_PATH,
) -> tuple[str, str] | None:
    """Resolve either a direct phone number or a saved contact name (.txt or .json)."""
    raw = str(who or "").strip()
    if not raw:
        return None

    # 1. Direct raw phone number (e.g. "9876543210", "+91 98765-43210")
    if _PHONE_CHARS_RE.match(raw):
        digits = normalize_phone(raw)
        if digits:
            return f"+{digits}", digits

    # 2. Saved contacts (.txt + .json), exact case-insensitive match
    contacts = load_all_contacts(json_path=json_path, txt_path=txt_path)
    target = raw.lower()
    for name, digits in contacts.items():
        if name.strip().lower() == target:
            return name, digits
    return None


def _norm_reply(text: str) -> str:
    cleaned = re.sub(r"[.,!?]+", " ", str(text or "").lower())
    return " ".join(cleaned.split())


def is_confirm_reply(text: str) -> bool:
    return _norm_reply(text) in EXACT_CONFIRM_PHRASES


def is_cancel_reply(text: str) -> bool:
    return _norm_reply(text) in EXACT_CANCEL_PHRASES


def is_whatsapp_window(win: scr.ForegroundWindow | None) -> bool:
    """Return True only for WhatsApp Desktop (never a random browser tab)."""
    if win is None:
        return False
    proc = (win.process or "").lower()
    title = (win.title or "").lower()
    if "whatsapp" in proc:
        return True
    if proc == "applicationframehost.exe" and "whatsapp" in title:
        return True
    return False


def build_whatsapp_uri(phone: str, text: str) -> str:
    digits = normalize_phone(phone)
    if not digits:
        raise ValueError(f"Invalid WhatsApp phone number: {phone}")
    clean_text = str(text or "").strip()
    if not clean_text:
        raise ValueError("WhatsApp message text cannot be empty.")
    return f"whatsapp://send?phone={digits}&text={quote(clean_text)}"


def _default_open_uri(uri: str) -> None:
    os.startfile(uri)  # type: ignore[attr-defined]


def _default_press_enter() -> None:
    ctypes.windll.user32.keybd_event(0x0D, 0, 0, 0)
    ctypes.windll.user32.keybd_event(0x0D, 0, 2, 0)


def send_whatsapp_message(
    recipient: str,
    phone: str,
    text: str,
    *,
    auto_send: bool = True,
    focus_timeout_s: float = 6.0,
    settle_s: float = 0.6,
    ctx: pol.PolicyContext | None = None,
    open_uri_fn: Callable[[str], None] = _default_open_uri,
    foreground_fn: Callable[[], scr.ForegroundWindow | None] = scr.get_foreground_window,
    press_enter_fn: Callable[[], None] = _default_press_enter,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Open WhatsApp Desktop deep link and only press Enter after verifying WhatsApp holds foreground focus."""
    policy_ctx = ctx or pol.PolicyContext(turn_id="whatsapp-send", task_id="task-whatsapp")
    try:
        uri = build_whatsapp_uri(phone, text)
    except ValueError as exc:
        return {"ok": False, "sent": False, "draft_opened": False, "reason": str(exc)}

    dec = pol.authorize(
        "ash-whatsapp.send",
        {"recipient": recipient, "phone": phone, "text": text},
        policy_ctx,
    )
    if dec.action == "DENY":
        return {"ok": False, "sent": False, "draft_opened": False, "reason": dec.reason, "preview": dec.preview}

    open_uri_fn(uri)
    if not auto_send:
        return {
            "ok": True,
            "sent": False,
            "draft_opened": True,
            "preview": dec.preview,
            "reason": f"Opened pre-filled WhatsApp draft for {recipient}; press Enter to send.",
        }

    # Poll until WhatsApp Desktop actually holds foreground focus
    deadline = time.monotonic() + max(0.1, focus_timeout_s)
    focused_win = None
    while time.monotonic() < deadline:
        cand = foreground_fn()
        if is_whatsapp_window(cand):
            focused_win = cand
            break
        sleep_fn(0.2)

    if focused_win is None:
        return {
            "ok": False,
            "sent": False,
            "draft_opened": True,
            "preview": dec.preview,
            "reason": (
                f"Opened WhatsApp draft for {recipient}, but WhatsApp did not take foreground focus "
                "within timeout?did NOT press Enter. Press Enter manually in WhatsApp."
            ),
        }

    # Brief settle pause, then re-verify focus right before pressing Enter
    if settle_s > 0:
        sleep_fn(settle_s)
    live_win = foreground_fn()
    if not is_whatsapp_window(live_win) or pol.is_panic_stopped():
        return {
            "ok": False,
            "sent": False,
            "draft_opened": True,
            "preview": dec.preview,
            "reason": "Focus left WhatsApp or PANIC_STOP triggered right before Enter?did NOT send.",
        }

    press_enter_fn()
    return {
        "ok": True,
        "sent": True,
        "draft_opened": True,
        "preview": dec.preview,
        "reason": f"Sent your WhatsApp message to {recipient}, Master.",
    }

"""Safe WhatsApp Desktop messaging: raw phone numbers, .txt/.json/.csv/.vcf contacts, +91 cleaner, and focus-verified send."""

from __future__ import annotations

import csv
import ctypes
import datetime
import json
import os
from pathlib import Path
import re
import shutil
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


def strip_india_prefix(raw: str) -> str | None:
    """Remove +91 / 0091 / 91 / leading 0 from Indian numbers for clean 10-digit storage.

    Non-Indian international numbers are kept as clean digits without '+'.
    """
    text = str(raw or "").strip()
    if not text:
        return None
    if ":::" in text:
        for part in text.split(":::"):
            cleaned = strip_india_prefix(part)
            if cleaned:
                return cleaned
        return None

    digits = re.sub(r"\D", "", text)
    if digits.startswith("00"):
        digits = digits[2:]
    # Handle +91 0XXXXXXXXXX (13 digits)
    if len(digits) == 13 and digits.startswith("910"):
        digits = digits[3:]
    # Handle +91 XXXXXXXXXX / 91XXXXXXXXXX (12 digits)
    elif len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    # Handle 0XXXXXXXXXX (11 digits)
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]

    if len(digits) == 10:
        return digits
    if 11 <= len(digits) <= 15:
        return digits
    return None


def normalize_phone(raw: str, default_cc: str = "91") -> str | None:
    """Normalize any phone string to WhatsApp dial digits (no '+', adds 91 to 10-digit numbers)."""
    cleaned = strip_india_prefix(raw)
    if not cleaned:
        return None
    if len(cleaned) == 10:
        return f"{default_cc}{cleaned}"
    if 11 <= len(cleaned) <= 15:
        return cleaned
    return None


def _parse_txt_lines(raw_text: str, *, strip_91: bool = False) -> dict[str, str]:
    contacts: dict[str, str] = {}
    conv = strip_india_prefix if strip_91 else normalize_phone
    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        m = re.match(r"^([^:=,|\t]+?)\s*[:=,|\t]\s*(.+)$", line)
        if not m:
            m = re.match(r"^(.+?)\s+([+\d][\d\s\-()]{8,})$", line)
        if not m:
            continue
        name = " ".join(m.group(1).strip().split())
        phone = conv(m.group(2).strip())
        if name and phone:
            contacts[name] = phone
    return contacts


def parse_contacts_txt(path: Path = WA_TXT_PATH) -> dict[str, str]:
    """Parse plain-text contacts file into WhatsApp dial digits."""
    if not path.is_file():
        return {}
    return _parse_txt_lines(path.read_text(encoding="utf-8-sig", errors="replace"), strip_91=False)


def _parse_google_csv(path: Path) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    with path.open("r", encoding="utf-8-sig", newline="", errors="replace") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            return rows
        phone_cols = [c for c in reader.fieldnames if "phone" in c.lower() and "type" not in c.lower()]
        for row in reader:
            name = (row.get("Name") or row.get("Display Name") or "").strip()
            if not name:
                parts = [
                    (row.get(k) or "").strip()
                    for k in ("First Name", "Middle Name", "Last Name", "Given Name", "Family Name")
                ]
                name = " ".join(p for p in parts if p)
            if not name:
                name = (row.get("Nickname") or row.get("Organization Name") or "").strip()
            if not name:
                continue
            raw_phone = ""
            for col in phone_cols:
                val = (row.get(col) or "").strip()
                if val:
                    raw_phone = val
                    break
            cleaned = strip_india_prefix(raw_phone)
            if cleaned:
                rows.append((name, cleaned))
    return rows


def _parse_vcard(path: Path) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    cur_name = ""
    cur_phone = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        upper = line.upper()
        if upper == "BEGIN:VCARD":
            cur_name, cur_phone = "", ""
        elif upper.startswith("FN:") or upper.startswith("FN;"):
            cur_name = line.split(":", 1)[1].strip()
        elif upper.startswith("TEL:") or upper.startswith("TEL;"):
            if not cur_phone:
                cur_phone = line.split(":", 1)[1].strip()
        elif upper == "END:VCARD":
            cleaned = strip_india_prefix(cur_phone)
            if cur_name and cleaned:
                rows.append((cur_name, cleaned))
            cur_name, cur_phone = "", ""
    return rows


def _backup_if_exists(path: Path) -> Path | None:
    if not path.is_file():
        return None
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    bak = path.with_name(f"{path.name}.{stamp}.bak")
    shutil.copy2(path, bak)
    return bak


def _dedupe_named_entries(entries: list[tuple[str, str]]) -> tuple[dict[str, str], int]:
    """Deduplicate identical (name, phone) pairs and disambiguate duplicate names safely."""
    out: dict[str, str] = {}
    seen_pairs: set[tuple[str, str]] = set()
    dupes_skipped = 0

    for raw_name, phone in entries:
        base = " ".join(str(raw_name or "").strip().split())
        if not base or not phone:
            continue
        pair_key = (base.lower(), phone)
        if pair_key in seen_pairs:
            dupes_skipped += 1
            continue
        seen_pairs.add(pair_key)

        key = base
        if key in out:
            n = 2
            while f"{base} ({n})" in out:
                n += 1
            key = f"{base} ({n})"
        out[key] = phone
    return out, dupes_skipped


def import_and_clean_contacts(
    source_path: str | Path,
    *,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Import/clean .json, .txt, Google .csv, or .vcf contacts, removing +91 from Indian numbers."""
    src = Path(source_path).expanduser()
    if not src.is_file():
        return {"ok": False, "error": f"File not found: {src}"}

    ext = src.suffix.lower()
    raw_entries: list[tuple[str, str]] = []
    had_plus91 = 0

    repaired_json = False
    if ext == ".json":
        raw_text = src.read_text(encoding="utf-8-sig", errors="replace")
        data: dict[str, Any] | None = None
        try:
            parsed_obj = json.loads(raw_text)
            if isinstance(parsed_obj, dict):
                data = parsed_obj
        except json.JSONDecodeError:
            # Repair trailing commas before } or ]
            fixed = re.sub(r",\s*([}\]])", r"\1", raw_text)
            try:
                parsed_obj = json.loads(fixed)
                if isinstance(parsed_obj, dict):
                    data = parsed_obj
                    repaired_json = True
            except json.JSONDecodeError:
                data = None

        if data is not None:
            for k, v in data.items():
                raw_v = str(v or "")
                if re.search(r"(?:^|\D)(?:\+?91|0091)\D*\d{10}$", raw_v.strip()):
                    had_plus91 += 1
                cleaned = strip_india_prefix(raw_v)
                if str(k).strip() and cleaned:
                    raw_entries.append((str(k).strip(), cleaned))
        else:
            # Tolerant line-by-line recovery for malformed JSON contact dumps
            repaired_json = True
            for ln in raw_text.splitlines():
                s = ln.strip().rstrip(",").strip()
                if not s or s in ("{", "}"):
                    continue
                m = re.match(r'^"((?:[^"\\]|\\.)+)"\s*:\s*"?([^",}]+)"?$', s)
                if m:
                    raw_k, raw_v = m.group(1), m.group(2).strip()
                    try:
                        k_clean = json.loads(f'"{raw_k}"')
                    except json.JSONDecodeError:
                        k_clean = raw_k
                else:
                    fb = _parse_txt_lines(s, strip_91=False)
                    if not fb:
                        continue
                    k_clean, raw_v = next(iter(fb.items()))
                if re.search(r"(?:^|\D)(?:\+?91|0091)\D*\d{10}$", raw_v):
                    had_plus91 += 1
                cleaned = strip_india_prefix(raw_v)
                if str(k_clean).strip() and cleaned:
                    raw_entries.append((str(k_clean).strip(), cleaned))
        dest = output_path or src
    elif ext == ".txt":
        raw_text = src.read_text(encoding="utf-8-sig", errors="replace")
        for ln in raw_text.splitlines():
            if "+91" in ln or re.search(r"[:=,|\t\s]91\d{10}\b", ln):
                had_plus91 += 1
        parsed = _parse_txt_lines(raw_text, strip_91=True)
        raw_entries = list(parsed.items())
        dest = output_path or src
    elif ext == ".csv":
        raw_text = src.read_text(encoding="utf-8-sig", errors="replace")
        had_plus91 = raw_text.count("+91")
        raw_entries = _parse_google_csv(src)
        dest = output_path or WA_JSON_PATH
    elif ext == ".vcf":
        raw_text = src.read_text(encoding="utf-8-sig", errors="replace")
        had_plus91 = raw_text.count("+91")
        raw_entries = _parse_vcard(src)
        dest = output_path or WA_JSON_PATH
    else:
        return {"ok": False, "error": f"Unsupported contacts format '{ext}' (use .json, .txt, .csv, or .vcf)."}

    cleaned_map, dupes_skipped = _dedupe_named_entries(raw_entries)
    dest.parent.mkdir(parents=True, exist_ok=True)
    backup = _backup_if_exists(dest)

    if dest.suffix.lower() == ".txt":
        lines = ["# Local WhatsApp contacts (clean 10-digit Indian numbers)"]
        lines.extend(f"{k}: {v}" for k, v in cleaned_map.items())
        dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    else:
        dest.write_text(json.dumps(cleaned_map, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "source": str(src),
        "output": str(dest),
        "backup": str(backup) if backup else "",
        "total_saved": len(cleaned_map),
        "stripped_plus91_hits": had_plus91,
        "duplicates_skipped": dupes_skipped,
        "repaired_json": repaired_json,
    }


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
        except (OSError, json.JSONDecodeError):
            merged = {}

    for k, v in parse_contacts_txt(txt_path).items():
        merged[k] = v
    return merged


def find_matching_contacts(
    who: str,
    *,
    json_path: Path = WA_JSON_PATH,
    txt_path: Path = WA_TXT_PATH,
) -> list[tuple[str, str]]:
    """Return exact match if present, else matching first-name/prefix candidates (never guesses on ties)."""
    raw = " ".join(str(who or "").strip().split())
    if not raw:
        return []
    contacts = load_all_contacts(json_path=json_path, txt_path=txt_path)
    target = raw.lower()

    # 1. Exact case-insensitive match always wins
    for name, digits in contacts.items():
        if name.strip().lower() == target:
            return [(name, digits)]

    # 2. First-name / whole-word prefix match
    matches: list[tuple[str, str]] = []
    for name, digits in contacts.items():
        low_name = name.strip().lower()
        words = low_name.split()
        if low_name.startswith(target + " ") or (words and words[0] == target):
            matches.append((name, digits))
    return matches


def resolve_recipient(
    who: str,
    *,
    json_path: Path = WA_JSON_PATH,
    txt_path: Path = WA_TXT_PATH,
) -> tuple[str, str] | None:
    """Resolve a direct phone number, exact contact name, or unique first-name match."""
    raw = str(who or "").strip()
    if not raw:
        return None

    # 1. Direct raw phone number (e.g. "9876543210", "+91 98765-43210")
    if _PHONE_CHARS_RE.match(raw):
        digits = normalize_phone(raw)
        if digits:
            return f"+{digits}", digits

    # 2. Saved contacts (.txt + .json): resolve only if unique (never guess on duplicates)
    matches = find_matching_contacts(raw, json_path=json_path, txt_path=txt_path)
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        names = ", ".join(m[0] for m in matches[:5])
        print(f"[ASH WHATSAPP] Multiple contacts match '{raw}': {names}. Please specify full name.")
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
_GENERIC_MSG_PLACEHOLDERS = frozenset({
    "message", "a message", "msg", "a msg", "text", "a text",
    "whatsapp", "a whatsapp", "whatsapp message", "a whatsapp message",
})


def parse_wa_send_command(command: str) -> tuple[str, str] | None:
    """Parse natural WhatsApp send commands into (recipient, message_text) or None."""
    text = str(command or "").strip()
    if not text or "whatsapp" not in text.lower():
        return None
    if re.match(r"^\s*(?:check|read|show|get|any|do i have|are there|draft|write|compose)\b", text, re.I):
        return None
    if re.search(r"\bnotifications?\b", text, re.I):
        return None

    def _clean_who(s: str) -> str:
        w = re.sub(r"^(?:a\s+)?(?:whatsapp\s+)?(?:message|msg|text)?\s*(?:to|for)\s+", "", s.strip(), flags=re.I)
        w = re.sub(r"^(?:to|for)\s+", "", w, flags=re.I)
        w = re.sub(r"^(?:contact)\s+", "", w, flags=re.I)
        w = re.sub(r"\s+(?:on|in|via)\s+whatsapp$", "", w, flags=re.I)
        return w.strip(" ,:-")

    def _clean_msg(s: str) -> str:
        m = s.strip()
        m = re.sub(r"^(?:message|msg|text|saying|that)\s*[:=\-]?\s*", "", m, flags=re.I)
        m = m.strip()
        if len(m) >= 2 and ((m[0] == '"' and m[-1] == '"') or (m[0] == "'" and m[-1] == "'")):
            m = m[1:-1].strip()
        return m

    patterns = (
        # "send [a message to] <who> on whatsapp [,|:] [message:] <msg>"
        re.compile(
            r"^(?:please\s+)?(?:send|text|message|msg)\s+"
            r"(?:(?:a\s+)?(?:whatsapp\s+)?(?:message|msg|text)\s+(?:to\s+)?)?"
            r"(?:to\s+)?(?P<who>.+?)\s+(?:on|in|via)\s+whatsapp"
            r"(?:\s*[,;:\-]+\s*|\s+(?:saying|that|message|msg|text)\s*[:=\-]?\s*)"
            r"(?P<msg>.+)$",
            re.I,
        ),
        # "send a whatsapp [message] to <who> [:|-|saying] <msg>"
        re.compile(
            r"^(?:please\s+)?(?:send|text)\s+(?:a\s+)?whatsapp(?:\s+(?:message|msg|text))?\s+to\s+(?P<who>[^:,\-]+?)"
            r"(?:\s*[:,\-]+\s*|\s+(?:saying|that|message|msg|text)\s*[:=\-]?\s*)"
            r"(?P<msg>.+)$",
            re.I,
        ),
        # "whatsapp <who> [:|-|saying] <msg>"
        re.compile(
            r"^(?:please\s+)?whatsapp\s+(?:to\s+)?(?P<who>[^:,\-]+?)"
            r"(?:\s*[:,\-]+\s*|\s+(?:saying|that|message|msg)\s*[:=\-]?\s*)"
            r"(?P<msg>.+)$",
            re.I,
        ),
        # "send <msg> to <who> on whatsapp"
        re.compile(
            r"^(?:please\s+)?(?:send|text)\s+(?P<msg>.+?)\s+to\s+(?P<who>.+?)\s+(?:on|in|via)\s+whatsapp\s*[.!?]*$",
            re.I,
        ),
    )

    for idx, pat in enumerate(patterns):
        m = pat.match(text)
        if not m:
            continue
        who = _clean_who(m.group("who"))
        msg = _clean_msg(m.group("msg"))
        if idx == 3 and msg.lower() in _GENERIC_MSG_PLACEHOLDERS:
            continue
        if who and msg:
            return who, msg
    return None

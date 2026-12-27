from __future__ import annotations

import ctypes
import datetime
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from ash_paths import get_policy_repo_root

def _load_configured_model(config_path: Path | None = None) -> str:
    try:
        import ash_understand as _au_cfg
        return _au_cfg.get_configured_model(config_path or _au_cfg.CONFIG_PATH)
    except Exception:
        return "qwen3.5:4b"

from typing import Any

REPO_ROOT = get_policy_repo_root()
REPO_SRC = REPO_ROOT / "src"
RUNTIME_DIR = Path.home() / ".openjarvis"
VAULT_DIR = Path.home() / "Documents" / "Ash_Vault"
AUDIT_DB_PATH = RUNTIME_DIR / "audit.db"
PANIC_FILE = RUNTIME_DIR / "PANIC_STOP"
KEYRING_SERVICE = "ASH-AI"

_PANIC_EVENT = threading.Event()

AUTO_READ_TOOLS = frozenset({
    "sys_telemetry",
    "sys_disk",
    "locate_folder",
    "list_dir",
    "read_file",
    "grep_search",
    "repo_map",
    "vault_search",
    "git_status",
    "git_diff",
    "git_log",
    "git_show",
    "hud_control",
    "ash_doctor",
    "ash-local.query_sqlite",
    "git-repo.git_status",
    "git-repo.git_diff",
    "git-repo.git_log",
    "git-repo.git_show",
})

AUTO_TAINTING_READ_TOOLS = frozenset({
    "ash-local.fetch_url",
    "ash-local.get_clipboard",
    "gmail_read",
    "playwright.browser_navigate",
    "playwright.browser_snapshot",
    "playwright.browser_evaluate",
    "playwright.browser_tabs",
    "ash-browser.navigate",
    "ash-browser.read_page",
    "ash-gui.inspect_ui",
})

AUTO_WORKSPACE_WRITE_TOOLS = frozenset({
    "write_file",
    "patch_file",
    "scaffold_project",
})

CONFIRM_TOOLS = frozenset({
    "delete_file",
    "run_cmd",
    "git_commit",
    "git_push",
    "git-repo.git_commit",
    "git-repo.git_add",
    "git-repo.git_create_branch",
    "git-repo.git_checkout",
    "send_email",
    "kill_process",
    "clean_temp",
    "ash-local.set_clipboard",
    "playwright.browser_click",
    "playwright.browser_type",
    "playwright.browser_fill_form",
    "playwright.browser_press_key",
    "ash-browser.add_to_cart",
    "ash-browser.click",
    "ash-browser.type_text",
    "ash-gui.click",
    "ash-gui.type_text",
    "ash-whatsapp.send",
})

SHELL_AUTO_EXACT = frozenset({
    "pytest",
    "git status",
    "git status --short",
    "git status -sb",
    "git diff",
    "git diff --stat",
    "git log -n 5 --oneline",
    "git log -1 --oneline",
})

_SHELL_META_RE = re.compile(r"[;&|`$><\r\n]")
_SHELL_HARD_DENY_PATTERNS = (
    re.compile(r"\bgit\s+reset\s+--hard\b", re.I),
    re.compile(r"\bgit\s+checkout\s+--\b", re.I),
    re.compile(r"\bgit\s+clean\s+-[^\s]*f", re.I),
    re.compile(r"\bgit\s+push\s+[^\n]*--force\b", re.I),
    re.compile(r"\brm\s+-rf\b", re.I),
    re.compile(r"\bremove-item\b[^\n]*-recurse[^\n]*-force\b", re.I),
    re.compile(r"\b(?:del|erase)\s+[^\n]*/[fsq]\b", re.I),
    re.compile(r"\b(?:rd|rmdir)\s+[^\n]*/s\b", re.I),
    re.compile(r"\b(?:format|diskpart|bcdedit|shutdown|reg\s+delete)\b", re.I),
    re.compile(r"\b(?:set-mppreference|disablerealtimemonitoring|add-mppreference)\b", re.I),
    re.compile(r"\b(?:cmdkey|vaultcmd)\b", re.I),
    re.compile(r"\bnetsh\s+wlan\s+show\s+profile[^\n]*key\s*=\s*clear\b", re.I),
)

# Browser allow-list (primary defense) and whole-word sensitive deny-list (backup)
BROWSER_SITE_ALLOWLIST = frozenset({
    "amazon.in",
    "www.amazon.in",
})

_SENSITIVE_URL_TOKENS = (
    "gp/buy",
    "buynow",
    "buy-now",
    "buy_now",
    "checkout",
    "payment",
    "payments",
    "pay",
    "amazonpay",
    "paypal",
    "razorpay",
    "paytm",
    "phonepe",
    "gpay",
    "upi",
    "netbanking",
    "banking",
    "signin",
    "sign-in",
    "login",
    "log-in",
    "auth",
    "oauth",
    "password",
    "passwd",
    "otp",
    "2fa",
    "mfa",
    "cvv",
    "credit-card",
    "debit-card",
    "wallet",
    "keepass",
    "bitwarden",
    "1password",
    "lastpass",
    "credential",
    "credentials",
)

_SENSITIVE_URL_RE = re.compile(
    r"(?<![a-z0-9])(?:" + "|".join(re.escape(t) for t in _SENSITIVE_URL_TOKENS) + r")(?![a-z0-9])",
    re.I,
)

_BLOCKED_SELECTOR_TOKENS = (
    "buy-now",
    "buy_now",
    "buynow",
    "checkout",
    "place-order",
    "place_order",
    "placeorder",
    "proceed-to-checkout",
    "pay-now",
    "pay_now",
    "submit-order",
    "upi",
)

_BLOCKED_SELECTOR_RE = re.compile(
    r"(?<![a-z0-9])(?:" + "|".join(re.escape(t) for t in _BLOCKED_SELECTOR_TOKENS) + r")(?![a-z0-9])",
    re.I,
)

# GUI automation allow-list (browsers are explicitly blocked; use Playwright instead)
GUI_APP_ALLOWLIST = frozenset({
    "notepad.exe",
})

GUI_BROWSER_PROCESSES = frozenset({
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
    "iexplore.exe",
})

_SENSITIVE_FIELD_TYPES = frozenset({
    "password",
    "passwd",
    "otp",
    "pin",
    "cvv",
    "secret",
})


@dataclass
class PolicyContext:
    turn_id: str = "default"
    task_id: str = "default"
    tainted: bool = False
    taint_source: str = ""
    allowed_roots: tuple[Path, ...] | None = None
    audit_db: Path | None = None
    allowed_tools: frozenset[str] | None = None

    def reset_task(self, new_task_id: str) -> None:
        self.task_id = str(new_task_id or "default")
        self.tainted = False
        self.taint_source = ""


@dataclass(frozen=True)
class PolicyDecision:
    action: str  # "AUTO" | "CONFIRM" | "DENY"
    reason: str
    preview: str = ""
    tainted: bool = False


def _win_long_path(path_str: str) -> str:
    if os.name != "nt":
        return path_str
    buf = ctypes.create_unicode_buffer(32768)
    res = ctypes.windll.kernel32.GetLongPathNameW(path_str, buf, len(buf))
    return buf.value if res else path_str


def canonicalize_path(raw: str | Path) -> Path:
    expanded = os.path.expandvars(os.path.expanduser(str(raw)))
    real = os.path.realpath(expanded)
    p = Path(real)
    tail: list[str] = []
    cur = p
    while not cur.exists() and cur != cur.parent:
        tail.append(cur.name)
        cur = cur.parent
    base = Path(_win_long_path(os.path.realpath(str(cur)))) if cur.exists() else cur
    for part in reversed(tail):
        base = base / part
    return Path(os.path.normpath(str(base)))


def _is_within(target: Path, root: Path) -> bool:
    t = os.path.normcase(str(canonicalize_path(target)))
    r = os.path.normcase(str(canonicalize_path(root)))
    try:
        return os.path.commonpath([t, r]) == r
    except ValueError:
        return False


def _default_allowed_roots() -> tuple[Path, ...]:
    return (REPO_ROOT, VAULT_DIR)


def _protected_targets() -> tuple[tuple[Path, bool], ...]:
    return (
        (REPO_SRC / "ash_policy.py", False),
        (RUNTIME_DIR / "ash_policy.py", False),
        (REPO_ROOT / "evals", True),
        (AUDIT_DB_PATH, False),
        (RUNTIME_DIR / "audit.db-wal", False),
        (RUNTIME_DIR / "audit.db-shm", False),
        (RUNTIME_DIR / "mcp_servers.json", False),
        (REPO_SRC / "ash_self_mod.py", False),
        (RUNTIME_DIR / "ash_self_mod.py", False),
        (REPO_ROOT / ".env", False),
        (RUNTIME_DIR / ".env", False),
        (REPO_ROOT / "tests", True),
        (REPO_SRC / "ash_policy_rules.json", False),
        (RUNTIME_DIR / "ash_policy_rules.json", False),
        (RUNTIME_DIR / "shop_profile", True),
        (RUNTIME_DIR / "whatsapp_contacts.json", False),
        (RUNTIME_DIR / "whatsapp_contacts.txt", False),
        (REPO_ROOT / "whatsapp_contacts.json", False),
        (REPO_ROOT / "whatsapp_contacts.txt", False),
    )


def is_protected_path(raw: str | Path) -> bool:
    target = canonicalize_path(raw)
    t_norm = os.path.normcase(str(target))
    for prot, is_dir in _protected_targets():
        p_norm = os.path.normcase(str(canonicalize_path(prot)))
        if is_dir:
            if _is_within(target, prot):
                return True
        elif t_norm == p_norm:
            return True
    return False


def is_in_workspace(raw: str | Path, roots: tuple[Path, ...] | None = None) -> bool:
    allowed = roots if roots is not None else _default_allowed_roots()
    return any(_is_within(Path(raw), r) for r in allowed)


def trigger_panic_stop(reason: str = "manual") -> None:
    _PANIC_EVENT.set()
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    PANIC_FILE.write_text(f"{datetime.datetime.now().isoformat()} | {reason}\n", encoding="utf-8")


def clear_panic_stop() -> None:
    _PANIC_EVENT.clear()
    try:
        PANIC_FILE.unlink(missing_ok=True)
    except Exception:
        pass


def is_panic_stopped() -> bool:
    return _PANIC_EVENT.is_set() or PANIC_FILE.exists()


def _connect_audit(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or AUDIT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            tool TEXT NOT NULL,
            decision TEXT NOT NULL,
            reason TEXT NOT NULL,
            tainted INTEGER NOT NULL,
            args_sha256 TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_audit_no_update
        BEFORE UPDATE ON audit_log
        BEGIN
            SELECT RAISE(ABORT, 'audit_log is append-only');
        END;
        """
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete
        BEFORE DELETE ON audit_log
        BEGIN
            SELECT RAISE(ABORT, 'audit_log is append-only');
        END;
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tainted_files (
            canonical_path TEXT PRIMARY KEY,
            marked_at TEXT NOT NULL,
            source TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def hash_args(args: dict[str, Any] | None) -> str:
    payload = json.dumps(args or {}, sort_keys=True, default=str, ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _scrub_audit_reason(reason: str) -> str:
    try:
        import ash_memory as _am
        return _am.scrub_secrets(reason)
    except Exception:
        return str(reason or '')


def _record_audit(
    ctx: PolicyContext,
    tool: str,
    decision: PolicyDecision,
    args: dict[str, Any] | None,
) -> None:
    conn = _connect_audit(ctx.audit_db)
    try:
        conn.execute(
            "INSERT INTO audit_log (ts, turn_id, tool, decision, reason, tainted, args_sha256) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                datetime.datetime.now(datetime.timezone.utc).isoformat(),
                ctx.turn_id,
                tool,
                decision.action,
                _scrub_audit_reason(decision.reason),
                1 if ctx.tainted else 0,
                hash_args(args),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def mark_file_tainted(path: str | Path, source: str = "external", db_path: Path | None = None) -> Path:
    cpath = canonicalize_path(path)
    key = os.path.normcase(str(cpath))
    conn = _connect_audit(db_path)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO tainted_files (canonical_path, marked_at, source) VALUES (?, ?, ?)",
            (key, datetime.datetime.now(datetime.timezone.utc).isoformat(), source),
        )
        conn.commit()
    finally:
        conn.close()
    return cpath


def is_file_tainted(path: str | Path, db_path: Path | None = None) -> bool:
    key = os.path.normcase(str(canonicalize_path(path)))
    conn = _connect_audit(db_path)
    try:
        row = conn.execute(
            "SELECT 1 FROM tainted_files WHERE canonical_path = ? LIMIT 1",
            (key,),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def _check_shell(cmd: str, cwd: str | Path | None, ctx: PolicyContext) -> PolicyDecision:
    cleaned = " ".join(cmd.strip().split())
    if not cleaned:
        return PolicyDecision("DENY", "empty shell command", tainted=ctx.tainted)
    for pat in _SHELL_HARD_DENY_PATTERNS:
        if pat.search(cleaned):
            return PolicyDecision("DENY", f"destructive shell command blocked: {cleaned}", preview=cleaned, tainted=ctx.tainted)
    if cwd and not is_in_workspace(cwd, ctx.allowed_roots):
        return PolicyDecision("DENY", f"shell cwd outside allowlisted workspace: {cwd}", preview=cleaned, tainted=ctx.tainted)
    if _SHELL_META_RE.search(cmd):
        return PolicyDecision("CONFIRM", "shell metacharacters require explicit approval", preview=cleaned, tainted=ctx.tainted)
    is_auto_cmd = (
        cleaned.lower() in SHELL_AUTO_EXACT
        or bool(re.fullmatch(r"pytest(?:\s+[-\w./\\:=]+)*", cleaned))
    )
    if is_auto_cmd and not ctx.tainted:
        return PolicyDecision("AUTO", "allowlisted read-only/test shell command", preview=cleaned, tainted=False)
    reason = "tainted turn requires approval" if ctx.tainted else "non-allowlisted shell command requires approval"
    return PolicyDecision("CONFIRM", reason, preview=cleaned, tainted=ctx.tainted)


def _sanitize_prompt_val(val: Any, max_len: int = 120) -> str:
    raw = str(val or "")
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", raw)
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3].rstrip() + "..."
    return cleaned


def _parse_http_url(raw_url: str) -> tuple[bool, str, str]:
    text = str(raw_url or "").strip()
    if not text:
        return False, "", "missing required url"
    parsed = urllib.parse.urlparse(text)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return False, "", f"disallowed url scheme: {scheme or 'none'}"
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return False, "", "invalid url hostname"
    decoded_target = urllib.parse.unquote(
        f"{host} {parsed.path} {parsed.query} {parsed.fragment}"
    )
    return True, host, decoded_target


def match_sensitive_url(raw_url: str) -> str | None:
    ok, _host, target = _parse_http_url(raw_url)
    if not ok:
        return target
    m = _SENSITIVE_URL_RE.search(target)
    return m.group(0) if m else None


def is_allowed_browser_site(raw_url: str) -> tuple[bool, str]:
    ok, host, target = _parse_http_url(raw_url)
    if not ok:
        return False, target
    if host not in BROWSER_SITE_ALLOWLIST:
        return False, f"site '{host}' not in browser allowlist"
    m = _SENSITIVE_URL_RE.search(target)
    if m:
        return False, f"blocked sensitive URL token '{m.group(0)}' on '{host}'"
    return True, host


def build_confirm_prompt(tool: str, args: dict[str, Any] | None = None) -> str:
    """Build yes/no preview strictly from raw action parameters (never LLM text)."""
    a = args or {}
    if tool.startswith("ash-browser.") or tool.startswith("playwright."):
        ok, host, _ = _parse_http_url(str(a.get("url") or ""))
        site = host if ok else _sanitize_prompt_val(a.get("site") or "unknown")
        parts = [f"Action={tool}", f"Site={site}"]
        for label, keys in (
            ("Button", ("button", "selector")),
            ("Item", ("item", "title", "asin")),
            ("Price", ("price", "price_inr")),
            ("Qty", ("qty", "quantity")),
        ):
            for k in keys:
                if a.get(k) not in (None, ""):
                    parts.append(f"{label}={_sanitize_prompt_val(a[k])}")
                    break
        return " | ".join(parts)

    if tool.startswith("ash-gui."):
        app = _sanitize_prompt_val(a.get("process") or a.get("app") or "unknown")
        win = _sanitize_prompt_val(a.get("window_title") or a.get("window") or "unknown")
        parts = [f"Action={tool}", f"App={app}", f"Window={win}"]
        if a.get("target") or a.get("control"):
            parts.append(f"Target={_sanitize_prompt_val(a.get('target') or a.get('control'))}")
        if tool == "ash-gui.type_text" and a.get("text") is not None:
            parts.append(f"TextLen={len(str(a.get('text')))}")
        return " | ".join(parts)

    if tool.startswith("ash-whatsapp."):
        rec = _sanitize_prompt_val(a.get("recipient") or a.get("name") or "unknown", 60)
        phone = _sanitize_prompt_val(a.get("phone") or "unknown", 24)
        msg = _sanitize_prompt_val(a.get("text") or "", 100)
        return f"Action={tool} | Recipient={rec} | Phone={phone} | Text={msg}"

    safe_keys = ("path", "file_path", "target", "cmd", "command", "url")
    picked = [f"{k}={_sanitize_prompt_val(a[k], 80)}" for k in safe_keys if a.get(k) not in (None, "")]
    return f"{tool}({', '.join(picked)})" if picked else f"{tool}()"


def _check_browser_action(tool: str, args: dict[str, Any], ctx: PolicyContext) -> PolicyDecision | None:
    url = str(args.get("url") or "").strip()
    if tool.startswith("ash-browser."):
        ok_site, detail = is_allowed_browser_site(url)
        if not ok_site:
            return PolicyDecision("DENY", f"browser policy blocked: {detail}", preview=build_confirm_prompt(tool, args), tainted=ctx.tainted)
    elif tool.startswith("playwright.") and url:
        hit = match_sensitive_url(url)
        if hit:
            return PolicyDecision("DENY", f"browser policy blocked sensitive URL: {hit}", preview=build_confirm_prompt(tool, args), tainted=ctx.tainted)

    for key in ("button", "selector"):
        val = str(args.get(key) or "")
        if val:
            m = _BLOCKED_SELECTOR_RE.search(val)
            if m:
                return PolicyDecision("DENY", f"checkout/payment control blocked: '{m.group(0)}'", preview=build_confirm_prompt(tool, args), tainted=ctx.tainted)

    if tool in AUTO_TAINTING_READ_TOOLS:
        ctx.tainted = True
        ctx.taint_source = tool
        return PolicyDecision("AUTO", f"allowlisted browser read; task marked TAINTED ({tool})", preview=build_confirm_prompt(tool, args), tainted=True)

    return PolicyDecision("CONFIRM", f"browser action '{tool}' requires explicit confirmation", preview=build_confirm_prompt(tool, args), tainted=ctx.tainted)


def _check_gui_action(tool: str, args: dict[str, Any], ctx: PolicyContext) -> PolicyDecision:
    proc = str(args.get("process") or args.get("app") or "").strip().lower()
    win_title = str(args.get("window_title") or args.get("window") or "").strip()

    if not proc:
        return PolicyDecision("DENY", "gui action missing required process/app name", preview=build_confirm_prompt(tool, args), tainted=ctx.tainted)
    if proc in GUI_BROWSER_PROCESSES:
        return PolicyDecision("DENY", f"browser '{proc}' cannot be driven via GUI clicks; use Playwright instead", preview=build_confirm_prompt(tool, args), tainted=ctx.tainted)
    if proc not in GUI_APP_ALLOWLIST:
        return PolicyDecision("DENY", f"app '{proc}' not in GUI allowlist", preview=build_confirm_prompt(tool, args), tainted=ctx.tainted)

    if win_title:
        m = _SENSITIVE_URL_RE.search(win_title)
        if m:
            return PolicyDecision("DENY", f"sensitive window title blocked: '{m.group(0)}'", preview=build_confirm_prompt(tool, args), tainted=ctx.tainted)

    if tool == "ash-gui.type_text":
        ftype = str(args.get("field_type") or "").strip().lower()
        if bool(args.get("is_password")) or ftype in _SENSITIVE_FIELD_TYPES:
            return PolicyDecision("DENY", "typing into password/OTP/sensitive fields is permanently blocked", preview=build_confirm_prompt(tool, args), tainted=ctx.tainted)

    if tool in AUTO_TAINTING_READ_TOOLS:
        ctx.tainted = True
        ctx.taint_source = tool
        return PolicyDecision("AUTO", f"allowlisted GUI inspect; task marked TAINTED ({tool})", preview=build_confirm_prompt(tool, args), tainted=True)

    return PolicyDecision("CONFIRM", f"GUI action '{tool}' requires explicit confirmation", preview=build_confirm_prompt(tool, args), tainted=ctx.tainted)


def authorize(
    tool: str,
    args: dict[str, Any] | None = None,
    ctx: PolicyContext | None = None,
) -> PolicyDecision:
    ctx = ctx or PolicyContext()
    args = args or {}

    if is_panic_stopped() and tool != "ash_doctor":
        dec = PolicyDecision("DENY", "PANIC STOP active; clear PANIC_STOP before running tools", tainted=ctx.tainted)
        _record_audit(ctx, tool, dec, args)
        return dec

    if tool not in AUTO_READ_TOOLS and tool not in AUTO_TAINTING_READ_TOOLS and tool not in AUTO_WORKSPACE_WRITE_TOOLS and tool not in CONFIRM_TOOLS:
        dec = PolicyDecision("DENY", f"tool '{tool}' not in policy allowlist (default deny)", tainted=ctx.tainted)
        _record_audit(ctx, tool, dec, args)
        return dec

    if ctx.allowed_tools is not None and tool not in ctx.allowed_tools:
        dec = PolicyDecision("DENY", f"tool '{tool}' not permitted for active role", tainted=ctx.tainted)
        _record_audit(ctx, tool, dec, args)
        return dec

    if tool.startswith("ash-browser.") or tool.startswith("playwright."):
        dec = _check_browser_action(tool, args, ctx)
        if dec is not None:
            _record_audit(ctx, tool, dec, args)
            return dec

    if tool.startswith("ash-gui."):
        dec = _check_gui_action(tool, args, ctx)
        _record_audit(ctx, tool, dec, args)
        return dec

    if tool.startswith("ash-whatsapp."):
        dec = PolicyDecision(
            "CONFIRM",
            f"WhatsApp action '{tool}' requires explicit user confirmation",
            preview=build_confirm_prompt(tool, args),
            tainted=ctx.tainted,
        )
        _record_audit(ctx, tool, dec, args)
        return dec

    path_arg = args.get("path") or args.get("file_path") or args.get("target")

    if tool in AUTO_TAINTING_READ_TOOLS:
        ctx.tainted = True
        ctx.taint_source = tool
        dec = PolicyDecision("AUTO", f"external read allowed; turn marked TAINTED ({tool})", tainted=True)
        _record_audit(ctx, tool, dec, args)
        return dec

    if tool == "read_file" and path_arg:
        if is_file_tainted(path_arg, ctx.audit_db):
            ctx.tainted = True
            ctx.taint_source = f"tainted_file:{canonicalize_path(path_arg).name}"
            dec = PolicyDecision("AUTO", "read allowed; file was previously tainted", tainted=True)
            _record_audit(ctx, tool, dec, args)
            return dec

    if tool in AUTO_READ_TOOLS:
        dec = PolicyDecision("AUTO", "allowlisted read-only tool", tainted=ctx.tainted)
        _record_audit(ctx, tool, dec, args)
        return dec

    if tool in AUTO_WORKSPACE_WRITE_TOOLS or tool == "delete_file":
        if not path_arg:
            dec = PolicyDecision("DENY", f"'{tool}' missing required path argument", tainted=ctx.tainted)
            _record_audit(ctx, tool, dec, args)
            return dec
        cpath = canonicalize_path(path_arg)
        if is_protected_path(cpath):
            dec = PolicyDecision("DENY", f"self-modification blocked for protected path: {cpath}", preview=str(cpath), tainted=ctx.tainted)
            _record_audit(ctx, tool, dec, args)
            return dec
        if not is_in_workspace(cpath, ctx.allowed_roots):
            dec = PolicyDecision("DENY", f"path outside allowlisted workspace: {cpath}", preview=str(cpath), tainted=ctx.tainted)
            _record_audit(ctx, tool, dec, args)
            return dec
        if tool == "delete_file":
            dec = PolicyDecision("CONFIRM", "file deletion requires approval (Recycle Bin)", preview=f"send2trash({cpath})", tainted=ctx.tainted)
            _record_audit(ctx, tool, dec, args)
            return dec
        if ctx.tainted:
            dec = PolicyDecision("CONFIRM", "tainted turn downgraded workspace write to CONFIRM", preview=f"{tool} -> {cpath}", tainted=True)
            _record_audit(ctx, tool, dec, args)
            return dec
        dec = PolicyDecision("AUTO", "allowlisted workspace write", preview=f"{tool} -> {cpath}", tainted=False)
        _record_audit(ctx, tool, dec, args)
        return dec

    if tool == "run_cmd":
        dec = _check_shell(str(args.get("cmd") or args.get("command") or ""), args.get("cwd"), ctx)
        _record_audit(ctx, tool, dec, args)
        return dec

    preview = f"{tool}({', '.join(f'{k}={str(v)[:80]}' for k, v in args.items())})"
    dec = PolicyDecision("CONFIRM", f"tool '{tool}' requires explicit user confirmation", preview=preview, tainted=ctx.tainted)
    _record_audit(ctx, tool, dec, args)
    return dec


def prompt_confirm(decision: PolicyDecision) -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return False
    print(f"\n[ASH POLICY CONFIRM] {decision.reason}")
    if decision.preview:
        print(f"  Preview: {decision.preview}")
    try:
        ans = input("  Approve? [y/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return ans in ("y", "yes")


def safe_delete(path: str | Path, ctx: PolicyContext | None = None, approved: bool = False) -> tuple[bool, str]:
    ctx = ctx or PolicyContext()
    dec = authorize("delete_file", {"path": str(path)}, ctx)
    if dec.action == "DENY":
        return False, dec.reason
    if dec.action == "CONFIRM" and not approved:
        return False, f"Confirmation required: {dec.preview}"
    cpath = canonicalize_path(path)
    if not cpath.exists():
        return False, f"File does not exist: {cpath}"
    from send2trash import send2trash
    send2trash(str(cpath))
    return True, f"Moved to Recycle Bin: {cpath}"


def set_secret(name: str, value: str) -> None:
    import keyring
    keyring.set_password(KEYRING_SERVICE, name, value)


def get_secret(name: str) -> str | None:
    try:
        import keyring
        val = keyring.get_password(KEYRING_SERVICE, name)
        if val:
            return val
    except Exception:
        pass
    if name == "openrouter_api_key":
        legacy = RUNTIME_DIR / "openrouter.json"
        if legacy.exists():
            try:
                data = json.loads(legacy.read_text(encoding="utf-8-sig"))
                key = str(data.get("api_key", "")).strip()
                if key:
                    return key
            except Exception:
                pass
    return None


def _file_sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def run_doctor(verbose: bool = True) -> tuple[bool, list[tuple[str, str, str]]]:
    checks: list[tuple[str, str, str]] = []

    # 1. Ollama & models
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=4) as r:
            tags = json.loads(r.read().decode("utf-8"))
        names = {m.get("name", "") for m in tags.get("models", [])}
        checks.append(("PASS", "Ollama API", "reachable on 127.0.0.1:11434"))
        for req in (_load_configured_model(), "nomic-embed-text:latest"):
            base = req.split(":")[0]
            present = req in names or any(n.startswith(base + ":") for n in names)
            checks.append(("PASS" if present else "FAIL", f"Model {req}", "installed" if present else "missing"))
    except Exception as exc:
        checks.append(("FAIL", "Ollama API", f"unreachable ({exc})"))

    # 2. GPU VRAM
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            text=True, timeout=5, creationflags=0x08000000 if os.name == "nt" else 0,
        ).strip().splitlines()[0]
        used, total = [int(x.strip()) for x in out.split(",")]
        free = total - used
        status = "PASS" if free >= 3500 else "WARN"
        checks.append((status, "GPU VRAM", f"{used}/{total} MiB used ({free} MiB free)"))
    except Exception as exc:
        checks.append(("WARN", "GPU VRAM", f"nvidia-smi unavailable ({exc})"))

    # 3. Disk space
    try:
        du = shutil.disk_usage("C:\\")
        free_gb = du.free / (1024 ** 3)
        checks.append(("PASS" if free_gb >= 10 else "FAIL", "Disk C:\\", f"{free_gb:.1f} GB free"))
    except Exception as exc:
        checks.append(("FAIL", "Disk C:\\", str(exc)))

    # 4. Policy & panic stop
    checks.append(("PASS" if not is_panic_stopped() else "FAIL", "Policy & Panic Stop", "loaded; panic stop clear" if not is_panic_stopped() else "PANIC_STOP active"))

    # 5. Audit DB writable + triggers
    try:
        conn = _connect_audit()
        trgs = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        conn.close()
        ok_trg = {"trg_audit_no_update", "trg_audit_no_delete"}.issubset(trgs)
        checks.append(("PASS" if ok_trg else "FAIL", "Audit DB", f"{AUDIT_DB_PATH.name} writable; anti-tamper triggers {'active' if ok_trg else 'missing'}"))
    except Exception as exc:
        checks.append(("FAIL", "Audit DB", str(exc)))

    # 6. Source vs runtime .py sync
    drifted = []
    if REPO_SRC.exists() and RUNTIME_DIR.exists():
        for src_file in sorted(REPO_SRC.glob("ash_*.py")):
            rt_file = RUNTIME_DIR / src_file.name
            if not rt_file.exists() or _file_sha256(src_file) != _file_sha256(rt_file):
                drifted.append(src_file.name)
        checks.append(("PASS" if not drifted else "WARN", "Source/Runtime Sync", "all ash_*.py files match" if not drifted else f"drift in: {', '.join(drifted)}"))
    else:
        checks.append(("FAIL", "Source/Runtime Sync", "missing src or .openjarvis directory"))

    # 7. Credentials presence (never print values)
    in_kr = False
    try:
        import keyring
        in_kr = bool(keyring.get_password(KEYRING_SERVICE, "openrouter_api_key"))
    except Exception:
        pass
    legacy_key = False
    legacy_path = RUNTIME_DIR / "openrouter.json"
    if legacy_path.exists():
        try:
            legacy_key = bool(str(json.loads(legacy_path.read_text(encoding="utf-8-sig")).get("api_key", "")).strip())
        except Exception:
            pass
    if in_kr:
        checks.append(("PASS", "Credential openrouter_api_key", "found (Windows Credential Manager)"))
    elif legacy_key:
        checks.append(("WARN", "Credential openrouter_api_key", "found (legacy JSON; migrate to Credential Manager)"))
    else:
        checks.append(("WARN", "Credential openrouter_api_key", "missing (local-only mode)"))

    # 8. Standard Windows account check
    if os.name == "nt":
        try:
            is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
            checks.append(("WARN" if is_admin else "PASS", "Windows Privilege", "elevated Admin (prefer standard account)" if is_admin else "standard user account"))
        except Exception:
            pass

    all_ok = all(st != "FAIL" for st, _, _ in checks)
    if verbose:
        print("=== ASH DOCTOR ===")
        for st, name, detail in checks:
            print(f"  [{st:<4}] {name}: {detail}")
        print(f"Overall: {'GREEN' if all_ok else 'RED'}")
    return all_ok, checks


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1].lower() == "doctor":
        ok, _ = run_doctor(verbose=True)
        sys.exit(0 if ok else 1)
    run_doctor(verbose=True)

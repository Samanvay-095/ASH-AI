from __future__ import annotations

import datetime
import difflib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

def _load_configured_model(config_path: Path | None = None) -> str:
    try:
        import ash_understand as _au_cfg
        return _au_cfg.get_configured_model(config_path or _au_cfg.CONFIG_PATH)
    except Exception:
        return "qwen3.5:4b"

from typing import Any

OPENROUTER_CONFIG = Path.home() / ".openjarvis" / "openrouter.json"
BACKUP_DIR = Path.home() / ".openjarvis" / "agent_backups"
LAST_EDIT_META = Path.home() / ".openjarvis" / "last_agent_backup.json"
DOWNLOADS_UNDO_META = Path.home() / ".openjarvis" / "last_downloads_undo.json"
NOTES_FILE = Path.home() / "Documents" / "Ash_Notes.md"

_WORKSPACE: Path = Path.home() / "ASH-AI" if (Path.home() / "ASH-AI").exists() else Path.home()
_PENDING: dict[str, Any] | None = None
_AUTO_OPEN_VSCODE: bool = True

_PROTECTED_PROCS = {
    "system", "idle", "registry", "smss", "csrss", "wininit", "winlogon",
    "services", "lsass", "svchost", "dwm", "fontdrvhost", "explorer",
    "memory compression", "audiodg", "ctfmon", "sihost", "taskhostw",
    "msmpeng", "securityhealthservice", "runtimebroker", "searchhost",
}

_DOWNLOAD_CATEGORIES: dict[str, set[str]] = {
    "Images": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".ico", ".heic"},
    "Documents": {".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".csv", ".txt", ".md", ".rtf"},
    "Installers": {".exe", ".msi", ".msix", ".appx", ".bat"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso"},
    "Code": {".py", ".cpp", ".c", ".h", ".hpp", ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".json", ".sql", ".java", ".rs", ".go", ".ps1"},
    "Media": {".mp4", ".mkv", ".mov", ".avi", ".webm", ".mp3", ".wav", ".flac", ".m4a", ".ogg"},
}

_DANGEROUS_CMD_RE = re.compile(
    r"(?i)(?:^|[\s;|&(])(?:"
    r"format-volume|format-disk|clear-disk|diskpart|bcdedit|cipher\s+/w|"
    r"shutdown|restart-computer|stop-computer|reg\s+delete|remove-itemproperty|"
    r"icacls\s+c:\\windows|takeown\s+/f\s+c:\\windows|"
    r"rm\s+-rf\s+[/\\]|del\s+/[sqf]+\s+c:\\windows|rmdir\s+/s\s+/q\s+c:\\"
    r")(?:\b|$)",
)

_YES_WORDS = {"yes", "y", "yeah", "yep", "yup", "confirm", "do it", "proceed", "go ahead", "ok", "okay", "sure"}
_NO_WORDS = {"no", "n", "nope", "cancel", "stop", "abort", "never mind", "nevermind", "dont", "don't"}


HUD_UDP_PORT = 50555

_SECRET_FILE_RE = re.compile(
    r"(?i)(?:^|[\\/])(?:openrouter\.json|spotify\.json|whatsapp_contacts\.json|\.env(?:\.[^\\/]+)?|credentials\.json|token\.json|[^\\/]+\.(?:pem|key|pfx|p12))$"
)
_SECRET_LINE_RE = re.compile(
    r"(?:sk-or-v1-[A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)"
)


def _hud_emit(state: str, detail: str = "", speaker: str = "Ash Code") -> None:
    """Push live Ash Code / Git Copilot status to the floating Holodesk HUD on UDP 50555."""
    try:
        main_mod = sys.modules.get("__main__")
        fn = getattr(main_mod, "set_hud_state", None) if main_mod else None
        if callable(fn):
            try:
                fn(state, detail)
            except TypeError:
                fn(state)
    except Exception:
        pass
    try:
        payload = json.dumps({
            "state": state,
            "status": detail,
            "text": detail,
            "transcript": detail,
            "speaker": speaker,
            "agent_step": detail,
            "ts": time.time(),
        }).encode("utf-8")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(payload, ("127.0.0.1", HUD_UDP_PORT))
    except Exception:
        pass


def _short_step_label(tool: str, action: dict[str, Any]) -> str:
    if tool in ("read_file", "write_file", "patch_file", "list_dir", "repo_map", "open_in_vscode"):
        val = str(action.get("path", ".")).strip()
        base = Path(val).name if val not in ("", ".") else val
        if tool == "open_in_vscode" and action.get("line"):
            return f"{base}:{action.get('line')}"
        return base
    if tool == "scaffold_project":
        return f"{action.get('template', '')} {action.get('name', '')}".strip()
    if tool == "grep_search":
        return str(action.get("pattern", ""))[:32]
    if tool == "run_cmd":
        return str(action.get("command", ""))[:36]
    return ""



def _fmt_bytes(num: int | float) -> str:
    val = float(max(0, num))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.2f} {unit}" if unit in ("GB", "TB") else f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.2f} TB"


def has_pending_action() -> bool:
    global _PENDING
    if _PENDING and time.monotonic() > _PENDING.get("expires", 0.0):
        _PENDING = None
    return _PENDING is not None


def _set_pending(kind: str, payload: dict[str, Any]) -> None:
    global _PENDING
    _PENDING = {"kind": kind, "payload": payload, "expires": time.monotonic() + 120.0}


def _safe_roots() -> list[Path]:
    home = Path.home()
    roots = [
        _WORKSPACE,
        home / "ASH-AI",
        home / "Desktop",
        home / "OneDrive" / "Desktop",
        home / "Documents",
        home / "OneDrive" / "Documents",
        home / "Downloads",
        home / ".openjarvis",
    ]
    return [r.resolve() for r in roots if r.exists()]


def _resolve_workspace_path(raw_path: str) -> Path:
    p = Path(os.path.expandvars(raw_path)).expanduser()
    if not p.is_absolute():
        p = _WORKSPACE / p
    return p.resolve()


def _is_writable_path(path: Path) -> bool:
    try:
        res = path.resolve()
        for root in _safe_roots():
            if res == root or root in res.parents:
                return True
    except Exception:
        pass
    return False


def _backup_file(path: Path) -> Path | None:
    if not path.exists() or not path.is_file():
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:18]
    bpath = BACKUP_DIR / f"{path.name}.{stamp}.bak"
    shutil.copy2(path, bpath)
    stack: list[dict[str, str]] = []
    if LAST_EDIT_META.exists():
        try:
            prev = json.loads(LAST_EDIT_META.read_text(encoding="utf-8-sig"))
            if isinstance(prev, list):
                stack = prev[-19:]
            elif isinstance(prev, dict) and prev.get("original"):
                stack = [prev]
        except Exception:
            stack = []
    stack.append({"original": str(path), "backup": str(bpath), "ts": stamp})
    LAST_EDIT_META.write_text(json.dumps(stack, indent=2), encoding="utf-8")
    return bpath



# ---------------------------------------------------------------------------
# Part A: Confirmation-Gated Daily Laptop Operator
# ---------------------------------------------------------------------------

def _scan_temp_targets() -> tuple[list[Path], int, int]:
    candidates: list[Path] = []
    env_temp = os.environ.get("TEMP") or os.environ.get("TMP")
    if env_temp:
        candidates.append(Path(env_temp))
    candidates.extend([
        Path(r"C:\Windows\Temp"),
        Path.home() / "AppData" / "Local" / "pip" / "cache",
    ])
    seen: set[str] = set()
    roots: list[Path] = []
    total_bytes = 0
    file_count = 0

    for c in candidates:
        key = str(c).lower()
        if key in seen or not c.exists():
            continue
        seen.add(key)
        roots.append(c)
        stack = [str(c)]
        while stack:
            cur = stack.pop()
            try:
                with os.scandir(cur) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                stack.append(e.path)
                            else:
                                total_bytes += e.stat(follow_symlinks=False).st_size
                                file_count += 1
                        except OSError:
                            continue
            except OSError:
                continue
    return roots, file_count, total_bytes


def _exec_clean_temp(payload: dict[str, Any]) -> str:
    freed = 0
    deleted = 0
    skipped = 0
    for rstr in payload.get("roots", []):
        root = Path(rstr)
        if not root.exists():
            continue
        try:
            with os.scandir(root) as it:
                entries = list(it)
        except OSError:
            continue
        for e in entries:
            p = Path(e.path)
            try:
                if e.is_dir(follow_symlinks=False):
                    sz = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
                    shutil.rmtree(p, ignore_errors=False)
                    freed += sz
                    deleted += 1
                else:
                    sz = e.stat(follow_symlinks=False).st_size
                    p.unlink()
                    freed += sz
                    deleted += 1
            except OSError:
                skipped += 1
    print(f"[Ash Ops] Cleaned temp/pip caches: freed {_fmt_bytes(freed)} ({deleted} items removed, {skipped} locked/skipped)")
    return f"Done, Master. I freed {_fmt_bytes(freed)} across {deleted} temporary items, skipping {skipped} active system files."


def _plan_downloads_org() -> tuple[list[tuple[str, str]], dict[str, int]]:
    dl = Path.home() / "Downloads"
    if not dl.exists():
        return [], {}
    moves: list[tuple[str, str]] = []
    counts: dict[str, int] = {}
    skip_exts = {".crdownload", ".part", ".tmp", ".ini"}
    try:
        with os.scandir(dl) as it:
            for e in it:
                if not e.is_file(follow_symlinks=False):
                    continue
                ext = Path(e.name).suffix.lower()
                if ext in skip_exts or e.name.lower() == "desktop.ini":
                    continue
                cat = "Other"
                for cname, exts in _DOWNLOAD_CATEGORIES.items():
                    if ext in exts:
                        cat = cname
                        break
                dest_dir = dl / cat
                dest = dest_dir / e.name
                moves.append((e.path, str(dest)))
                counts[cat] = counts.get(cat, 0) + 1
    except OSError:
        pass
    return moves, counts


def _exec_organize_downloads(payload: dict[str, Any]) -> str:
    moved: list[dict[str, str]] = []
    for src_s, dst_s in payload.get("moves", []):
        src, dst = Path(src_s), Path(dst_s)
        if not src.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        final_dst = dst
        n = 1
        while final_dst.exists():
            final_dst = dst.with_name(f"{dst.stem}_{n}{dst.suffix}")
            n += 1
        try:
            shutil.move(str(src), str(final_dst))
            moved.append({"src": str(src), "dst": str(final_dst)})
        except OSError:
            continue
    if moved:
        DOWNLOADS_UNDO_META.write_text(json.dumps(moved, indent=2), encoding="utf-8")
    print(f"[Ash Ops] Organized {len(moved)} file(s) in Downloads (undo saved to {DOWNLOADS_UNDO_META.name})")
    return f"Done, Master. I organized {len(moved)} files in Downloads by type. Say undo organize downloads anytime to revert."


def _undo_organize_downloads() -> str:
    if not DOWNLOADS_UNDO_META.exists():
        return "Master, I do not have a saved Downloads organization history to undo."
    try:
        items = json.loads(DOWNLOADS_UNDO_META.read_text(encoding="utf-8-sig"))
    except Exception:
        return "Master, the Downloads undo manifest could not be read."
    restored = 0
    for rec in reversed(items):
        src, dst = Path(rec["src"]), Path(rec["dst"])
        if dst.exists() and not src.exists():
            try:
                shutil.move(str(dst), str(src))
                restored += 1
            except OSError:
                continue
    try:
        DOWNLOADS_UNDO_META.unlink()
    except OSError:
        pass
    return f"Restored {restored} files back to the main Downloads folder, Master."


def _inspect_recycle_bin() -> tuple[int, int]:
    ps = (
        "$rb = (New-Object -ComObject Shell.Application).NameSpace(0xA); "
        "$items = @($rb.Items()); "
        "$sz = ($items | Measure-Object -Property Size -Sum).Sum; "
        "if (-not $sz) {$sz = 0 }; "
        "Write-Output \"$($items.Count)\vert{}$sz\""
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=6, creationflags=0x08000000,
        ).stdout.strip()
        if "|" in out:
            c, s = out.split("|", 1)
            return int(c.strip() or 0), int(float(s.strip() or 0))
    except Exception:
        pass
    return 0, 0


def _exec_empty_recycle_bin() -> str:
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Clear-RecycleBin -Force -ErrorAction SilentlyContinue"],
            capture_output=True, text=True, timeout=15, creationflags=0x08000000,
        )
        return "Recycle Bin emptied, Master."
    except Exception as exc:
        return f"Master, I could not empty the Recycle Bin: {exc}"


def _find_matching_processes(target: str) -> list[dict[str, Any]]:
    clean = re.sub(r"[^a-z0-9._ -]", "", target.lower()).strip()
    if not clean:
        return []
    aliases = {
        "chrome": "chrome",
        "edge": "msedge",
        "brave": "brave",
        "vscode": "code",
        "vs code": "code",
        "notepad": "notepad",
        "spotify": "spotify",
        "discord": "discord",
        "epic games": "epicgameslauncher",
        "epic": "epicgameslauncher",
        "steam": "steam",
        "genshin": "genshinimpact",
        "genshin impact": "genshinimpact",
        "sekiro": "sekiro",
        "whatsapp": "whatsapp",
    }
    needle = aliases.get(clean, clean.replace(" ", ""))
    ps = (
        "Get-Process | ForEach-Object { [PSCustomObject]@{Name=$_.ProcessName; Id=$_.Id; MB=[math]::Round($_.WorkingSet64/1MB,1)} } "
        "| ConvertTo-Json -Compress"
    )
    try:
        raw = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=6, creationflags=0x08000000,
        ).stdout.strip()
        procs = json.loads(raw) if raw else []
        if isinstance(procs, dict):
            procs = [procs]
    except Exception:
        return []

    my_pid = os.getpid()
    hits = []
    for p in procs:
        pname = str(p.get("Name", "")).lower()
        pid = int(p.get("Id", 0))
        if pid == my_pid or pname in _PROTECTED_PROCS:
            continue
        if needle == pname or (len(needle) >= 3 and needle in pname):
            hits.append({"name": p["Name"], "pid": pid, "mb": float(p.get("MB", 0.0))})
    return hits


def _exec_kill_process(payload: dict[str, Any]) -> str:
    pids = payload.get("pids", [])
    name = payload.get("name", "app")
    killed = 0
    for pid in pids:
        res = subprocess.run(
            ["taskkill", "/PID", str(pid), "/F"],
            capture_output=True, text=True, timeout=6, creationflags=0x08000000,
        )
        if res.returncode == 0:
            killed += 1
    return f"Closed {killed} {name} process{'es' if killed != 1 else ''}, Master."


def _undo_last_agent_edit() -> str:
    if not LAST_EDIT_META.exists():
        return "Master, there is no recent Ash Code file edit to undo."
    try:
        raw = json.loads(LAST_EDIT_META.read_text(encoding="utf-8-sig"))
        stack = raw if isinstance(raw, list) else ([raw] if isinstance(raw, dict) else [])
        if not stack:
            return "Master, the Ash Code undo stack is empty."
        meta = stack.pop()
        orig, bak = Path(meta["original"]), Path(meta["backup"])
        if not bak.exists():
            return "Master, the backup file is no longer available."
        shutil.copy2(bak, orig)
        if stack:
            LAST_EDIT_META.write_text(json.dumps(stack, indent=2), encoding="utf-8")
        else:
            LAST_EDIT_META.unlink(missing_ok=True)
        if _AUTO_OPEN_VSCODE:
            _open_in_vscode(orig, line=1)
        print(f"[Ash Code Undo] Restored {orig} from {bak.name} ({len(stack)} undo step(s) left)")
        return f"Restored {orig.name} to its previous version, Master. {len(stack)} more undo step{'s' if len(stack) != 1 else ''} remaining."
    except Exception as exc:
        return f"Master, undo failed: {exc}"



# ---------------------------------------------------------------------------
# Part B: Autonomous Coding & Terminal Agent ("Ash Code" Mode)
# ---------------------------------------------------------------------------

def _load_or_cfg() -> tuple[str, list[str]]:
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:
        try:
            import ash_policy as _ap
            key = (_ap.get_secret("openrouter_api_key") or "").strip()
        except Exception:
            pass
    models = ["openrouter/free"]
    if OPENROUTER_CONFIG.exists():
        try:
            data = json.loads(OPENROUTER_CONFIG.read_text(encoding="utf-8-sig"))
            key = str(data.get("api_key", "") or key).strip()
            ms = [str(m).strip() for m in (data.get("models") or []) if str(m).strip()]
            if ms:
                models = ms
        except Exception:
            pass
    return key, models


def _call_agent_llm(messages: list[dict[str, str]]) -> str:
    import httpx

    api_key, models = _load_or_cfg()
    if api_key:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/Samanvay-095/ASH-AI",
            "X-Title": "ASH AI Code Agent",
        }
        for mid in models:
            try:
                r = httpx.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers=headers,
                    json={"model": mid, "messages": messages, "max_tokens": 1800, "temperature": 0.15},
                    timeout=35.0,
                )
                if r.status_code != 200:
                    print(f"[Ash Code skip {mid}: HTTP {r.status_code}]")
                    continue
                content = (r.json()["choices"][0]["message"].get("content") or "").strip()
                if content:
                    return content
            except Exception as exc:
                print(f"[Ash Code error {mid}: {exc}]")
                continue

    # Local Ollama fallback
    r = httpx.post(
        "http://127.0.0.1:11434/api/chat",
        json={"model": _load_configured_model(), "messages": messages, "stream": False, "options": {"temperature": 0.15, "num_predict": 1000}},
        timeout=45.0,
    )
    r.raise_for_status()
    return (r.json().get("message", {}).get("content") or "").strip()


def _extract_json_obj(raw: str) -> dict[str, Any] | None:
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    m_fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if m_fence:
        try:
            return json.loads(m_fence.group(1))
        except Exception:
            pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(cleaned[start : end + 1])
        except Exception:
            pass
    return None


_SYMBOL_RE = re.compile(
    r"^\s*(?:async\s+def\s+|def\s+|class\s+|struct\s+|enum\s+|function\s+|export\s+(?:default\s+)?(?:function|class|const)\s+)([A-Za-z_][A-Za-z0-9_]*)"
)
_CPP_MAIN_RE = re.compile(r"^\s*(?:int|void|double|float|bool|auto|std::[A-Za-z0-9_:<>]+)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(")


def _find_vscode_cmd() -> str | None:
    for name in ("code.cmd", "code"):
        found = shutil.which(name)
        if found:
            return found
    candidates = [
        Path.home() / "AppData" / "Local" / "Programs" / "Microsoft VS Code" / "bin" / "code.cmd",
        Path(r"C:\Program Files\Microsoft VS Code\bin\code.cmd"),
        Path(r"C:\Program Files (x86)\Microsoft VS Code\bin\code.cmd"),
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return None


def _locate_folder_path(raw_query: str) -> Path | None:
    q = re.sub(r"[^a-z0-9_ .-]", " ", raw_query.lower()).strip()
    q_norm = re.sub(r"[\s_-]+", "", q)
    known = {
        "ashai": Path.home() / "ASH-AI",
        "ash": Path.home() / "ASH-AI",
        "openjarvis": Path.home() / ".openjarvis",
        "ashvault": Path.home() / "Documents" / "Ash_Vault",
        "vault": Path.home() / "Documents" / "Ash_Vault",
        "downloads": Path.home() / "Downloads",
        "documents": Path.home() / "Documents",
        "desktop": Path.home() / "Desktop",
    }
    if q_norm in known and known[q_norm].exists():
        return known[q_norm].resolve()

    search_roots = [
        Path.home(),
        Path.home() / "Desktop",
        Path.home() / "OneDrive" / "Desktop",
        Path.home() / "Documents",
        Path.home() / "Downloads",
    ]
    skip = {"appdata", ".venv", ".git", "node_modules", "__pycache__"}
    for root in search_roots:
        if not root.exists():
            continue
        try:
            for e in os.scandir(root):
                if not e.is_dir(follow_symlinks=False) or e.name.lower() in skip:
                    continue
                e_norm = re.sub(r"[\s_-]+", "", e.name.lower())
                if e_norm == q_norm or (len(q_norm) >= 3 and q_norm in e_norm):
                    return Path(e.path).resolve()
        except OSError:
            continue
    return None


def _open_in_vscode(target: Path, line: int = 1, col: int = 1, new_window: bool = False) -> tuple[bool, str]:
    cmd = _find_vscode_cmd()
    if not cmd:
        return False, "VS Code CLI (code.cmd) not found on PATH or default install paths."
    target = target.resolve()
    if not target.exists():
        return False, f"Path not found: {target}"
    win_flag = "--new-window" if new_window else "--reuse-window"
    if target.is_dir():
        args = [cmd, win_flag, str(target)]
        label = str(target)
    else:
        ln = max(1, int(line or 1))
        cl = max(1, int(col or 1))
        args = [cmd, win_flag, "--goto", f"{target}:{ln}:{cl}"]
        label = f"{target.name}:{ln}"
    try:
        subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=0x08000000,
        )
        print(f"[VS Code -> {label}]")
        return True, f"Opened {label} in VS Code"
    except Exception as exc:
        return False, f"Failed to launch VS Code: {exc}"


def _locate_file_for_vscode(query: str) -> Path | None:
    q = query.strip().strip('"\' ')
    if not q:
        return _WORKSPACE
    direct = _resolve_workspace_path(q)
    if direct.exists():
        return direct
    q_low = q.lower()
    if q_low in ("workspace", "repo", "project", "current workspace"):
        return _WORKSPACE
    if q_low in ("ash", "ash-ai"):
        return Path.home() / "ASH-AI"
    roots = [_WORKSPACE, Path.home() / "ASH-AI", Path.home() / ".openjarvis", Path.home() / "Desktop", Path.home() / "OneDrive" / "Desktop"]
    skip = {".git", ".venv", "__pycache__", "node_modules", "backups", "agent_backups"}
    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if any(part in skip for part in p.parts):
                continue
            if p.name.lower() == q_low:
                return p
    return None


def _build_repo_map(root: Path | None = None, max_files: int = 40) -> str:
    base = (root or _WORKSPACE).resolve()
    if not base.exists() or not base.is_dir():
        return f"Directory not found: {base}"
    skip = {".git", ".venv", "__pycache__", "node_modules", "backups", "agent_backups", "build", "dist", ".vs"}
    code_exts = {".py", ".cpp", ".c", ".h", ".hpp", ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".ps1"}
    entries: list[str] = []
    file_count = 0

    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in skip and not d.startswith(".pytest"))
        rel_dir = Path(dirpath).relative_to(base)
        if len(rel_dir.parts) > 4:
            dirnames[:] = []
            continue
        for fname in sorted(filenames):
            if file_count >= max_files:
                break
            fpath = Path(dirpath) / fname
            rel = fpath.relative_to(base)
            file_count += 1
            syms: list[str] = []
            if fpath.suffix.lower() in code_exts:
                try:
                    raw_lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()[:260]
                    for ln in raw_lines:
                        m = _SYMBOL_RE.match(ln)
                        if m:
                            syms.append(m.group(1))
                        elif fpath.suffix.lower() in (".cpp", ".c", ".h", ".hpp"):
                            mc = _CPP_MAIN_RE.match(ln)
                            if mc and mc.group(1) not in ("if", "for", "while", "switch", "return"):
                                syms.append(mc.group(1))
                        if len(syms) >= 8:
                            break
                except OSError:
                    pass
            sym_note = f"  [{', '.join(syms)}]" if syms else ""
            entries.append(f"- {rel}{sym_note}")
        if file_count >= max_files:
            break

    branch_info = ""
    try:
        r_br = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(base), capture_output=True, text=True, timeout=3, creationflags=0x08000000,
        )
        if r_br.returncode == 0 and r_br.stdout.strip():
            r_st = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=str(base), capture_output=True, text=True, timeout=3, creationflags=0x08000000,
            )
            dirty = len([x for x in r_st.stdout.splitlines() if x.strip()])
            branch_info = f" (git branch: {r_br.stdout.strip()}, {dirty} uncommitted)"
    except Exception:
        pass

    header = f"REPO MAP: {base}{branch_info} ({len(entries)} files shown)"
    return header + "\n" + ("\n".join(entries) if entries else "(empty folder)")


def _scaffold_project(template: str, name: str, parent_hint: str = "") -> tuple[bool, Path | None, str]:
    global _WORKSPACE
    tpl = template.lower().strip()
    if tpl in ("c++", "cxx", "cc"):
        tpl = "cpp"
    elif tpl in ("py",):
        tpl = "python"
    elif tpl in ("html", "js", "frontend", "site"):
        tpl = "web"
    if tpl not in ("cpp", "python", "web"):
        return False, None, f"Unsupported template '{template}'. Choose cpp, python, or web."

    clean_name = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_-")
    if not clean_name:
        return False, None, "Please provide a valid project name."
    ident = re.sub(r"[^A-Za-z0-9_]", "_", clean_name)
    if ident[0].isdigit():
        ident = "p_" + ident
    guard = ident.upper() + "_HPP"

    hint = parent_hint.lower().strip()
    if "desktop" in hint:
        parent = Path.home() / "Desktop"
        if not parent.exists():
            parent = Path.home() / "OneDrive" / "Desktop"
    elif "document" in hint:
        parent = Path.home() / "Documents"
    elif hint and Path(parent_hint).exists():
        parent = Path(parent_hint)
    else:
        parent = Path.home() / "Desktop"

    proj = (parent / clean_name).resolve()
    if not _is_writable_path(proj):
        return False, None, f"BLOCKED: {proj} is outside safe workspace roots."
    if proj.exists() and any(proj.iterdir()):
        return False, proj, f"Folder {proj} already exists and is not empty."

    files: dict[str, str] = {}
    entry_rel = "README.md"

    if tpl == "cpp":
        entry_rel = "src/main.cpp"
        files = {
            f"include/{ident}.hpp": (
                f"#ifndef {guard}\n#define {guard}\n\n"
                "#include <vector>\n\n"
                f"namespace {ident} {{\n"
                "double compute_average(const std::vector<int>& values);\n"
                f"}} // namespace {ident}\n\n"
                "#endif\n"
            ),
            f"src/{ident}.cpp": (
                f'#include "{ident}.hpp"\n'
                "#include <numeric>\n\n"
                f"namespace {ident} {{\n"
                "double compute_average(const std::vector<int>& values) {\n"
                "    if (values.empty()) return 0.0;\n"
                "    long long sum = std::accumulate(values.begin(), values.end(), 0LL);\n"
                "    return static_cast<double>(sum) / static_cast<double>(values.size());\n"
                "}\n"
                f"}} // namespace {ident}\n"
            ),
            "src/main.cpp": (
                "#include <iostream>\n"
                "#include <vector>\n"
                f'#include "{ident}.hpp"\n\n'
                "int main() {\n"
                "    std::vector<int> nums = {10, 20, 30, 40, 50};\n"
                f'    std::cout << "{clean_name} ready | avg = " << {ident}::compute_average(nums) << std::endl;\n'
                "    return 0;\n"
                "}\n"
            ),
            "build.ps1": (
                "New-Item -ItemType Directory -Force -Path build | Out-Null\n"
                f'g++ -std=c++17 -Wall -Wextra -Iinclude src/*.cpp -o "build/{clean_name}.exe"\n'
                f'if ($?) {{ & "./build/{clean_name}.exe" }}\n'
            ),
            ".vscode/tasks.json": json.dumps({
                "version": "2.0.0",
                "tasks": [{
                    "label": f"Build & Run {clean_name}",
                    "type": "shell",
                    "command": "powershell",
                    "args": ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "${workspaceFolder}/build.ps1"],
                    "group": {"kind": "build", "isDefault": True},
                }],
            }, indent=2) + "\n",
            ".gitignore": "build/\n*.exe\n*.o\n",
            "README.md": f"# {clean_name}\n\nRun `.\\build.ps1` (or Ctrl+Shift+B in VS Code) to compile with `g++` and execute.\n",
        }
    elif tpl == "python":
        entry_rel = "src/main.py"
        files = {
            "src/__init__.py": "",
            "src/main.py": (
                "from __future__ import annotations\n\n\n"
                "def greet(name: str = \"Master\") -> str:\n"
                f"    return f\"{clean_name} initialized for {{name}}.\"\n\n\n"
                "if __name__ == \"__main__\":\n"
                "    print(greet())\n"
            ),
            "tests/test_main.py": (
                "import unittest\n"
                "from src.main import greet\n\n\n"
                "class TestMain(unittest.TestCase):\n"
                "    def test_greet(self) -> None:\n"
                f"        self.assertIn(\"{clean_name}\", greet(\"Ash\"))\n\n\n"
                "if __name__ == \"__main__\":\n"
                "    unittest.main()\n"
            ),
            "requirements.txt": "# Add third-party packages here\n",
            ".gitignore": "__pycache__/\n.venv/\n*.pyc\n",
            "README.md": f"# {clean_name}\n\nRun `python -m src.main` or `python -m unittest discover -s tests`.\n",
        }
    else:
        entry_rel = "index.html"
        files = {
            "index.html": (
                "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n"
                "  <meta charset=\"UTF-8\" />\n"
                "  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />\n"
                f"  <title>{clean_name}</title>\n"
                "  <link rel=\"stylesheet\" href=\"styles.css\" />\n"
                "</head>\n<body>\n"
                "  <main class=\"card\">\n"
                f"    <h1>{clean_name}</h1>\n"
                "    <p id=\"status\">Scaffolded by ASH AI.</p>\n"
                "    <button id=\"actionBtn\">Run Action</button>\n"
                "  </main>\n"
                "  <script src=\"app.js\"></script>\n"
                "</body>\n</html>\n"
            ),
            "styles.css": (
                ":root { color-scheme: dark; }\n"
                "body { margin: 0; min-height: 100vh; display: grid; place-items: center; "
                "background: #09111b; color: #ecf8ff; font-family: 'Segoe UI', sans-serif; }\n"
                ".card { padding: 2rem 2.5rem; border-radius: 16px; background: #101d2d; "
                "border: 1px solid #00e5ff55; text-align: center; box-shadow: 0 12px 32px #0008; }\n"
                "button { margin-top: 1rem; padding: 0.65rem 1.4rem; border: none; border-radius: 8px; "
                "background: #00e5ff; color: #05131e; font-weight: 700; cursor: pointer; }\n"
            ),
            "app.js": (
                "let clicks = 0;\n"
                "const btn = document.getElementById('actionBtn');\n"
                "const statusEl = document.getElementById('status');\n"
                "btn?.addEventListener('click', () => {\n"
                "  clicks += 1;\n"
                "  statusEl.textContent = `Interactive state active (${clicks} click${clicks === 1 ? '' : 's'}).`;\n"
                "});\n"
            ),
            ".gitignore": "node_modules/\ndist/\n",
            "README.md": f"# {clean_name}\n\nOpen `index.html` in your browser or launch VS Code Live Server.\n",
        }

    for rel, content in files.items():
        fpath = proj / rel
        fpath.parent.mkdir(parents=True, exist_ok=True)
        fpath.write_text(content, encoding="utf-8")

    _WORKSPACE = proj
    if _AUTO_OPEN_VSCODE:
        _open_in_vscode(proj, new_window=False)
        _open_in_vscode(proj / entry_rel, line=1)

    created_list = ", ".join(files.keys())
    print(f"\n[Ash Code Scaffold] Created {tpl.upper()} project at {proj}\nFiles: {created_list}")
    return True, proj, f"Created {tpl.upper()} project {clean_name} at {proj} ({len(files)} files: {created_list}). Active workspace switched to {proj}."


def _run_active_project(tests_only: bool = False) -> str:
    ws = _WORKSPACE.resolve()
    venv_py = r"C:\Users\krish\AppData\Local\OpenJarvis\src\.venv\Scripts\python.exe"
    py_exe = f'"{venv_py}"' if Path(venv_py).exists() else "python"

    _hud_emit("thinking", f"Ash Code v2: running {ws.name}...")

    if tests_only:
        if (ws / "tests").is_dir():
            out = _tool_run_cmd(f"{py_exe} -m unittest discover -s tests -v", str(ws))
            ok = out.startswith("EXIT_CODE=0")
            _hud_emit("speaking" if ok else "idle", f"Ash Code v2: tests {'passed' if ok else 'failed'}")
            return f"Master, unit tests for {ws.name} {'passed' if ok else 'failed'}. Full output is in your console."
        _hud_emit("idle", "Ash Code v2: no tests folder")
        return f"Master, I did not find a tests folder inside {ws.name}."

    if (ws / "build.ps1").is_file():
        out = _tool_run_cmd("powershell -NoProfile -ExecutionPolicy Bypass -File build.ps1", str(ws))
        ok = out.startswith("EXIT_CODE=0")
        body = [ln.strip() for ln in out.splitlines()[1:] if ln.strip()]
        snippet = "; ".join(body[:2])[:180] if body else "no console output"
        _hud_emit("speaking" if ok else "idle", f"Ash Code v2: {ws.name} {'succeeded' if ok else 'build failed'}")
        return f"Master, built and ran {ws.name} via build.ps1 {'successfully' if ok else 'with errors'}. Output: {snippet}."

    if (ws / "src" / "main.py").is_file():
        out = _tool_run_cmd(f"{py_exe} -m src.main", str(ws))
        ok = out.startswith("EXIT_CODE=0")
        body = [ln.strip() for ln in out.splitlines()[1:] if ln.strip()]
        snippet = "; ".join(body[:2])[:180] if body else "no console output"
        _hud_emit("speaking" if ok else "idle", f"Ash Code v2: {ws.name} {'complete' if ok else 'failed'}")
        return f"Master, ran {ws.name} {'successfully' if ok else 'with errors'}. Output: {snippet}."

    if (ws / "main.py").is_file():
        out = _tool_run_cmd(f"{py_exe} main.py", str(ws))
        ok = out.startswith("EXIT_CODE=0")
        body = [ln.strip() for ln in out.splitlines()[1:] if ln.strip()]
        snippet = "; ".join(body[:2])[:180] if body else "no console output"
        _hud_emit("speaking" if ok else "idle", f"Ash Code v2: {ws.name} {'complete' if ok else 'failed'}")
        return f"Master, ran main.py {'successfully' if ok else 'with errors'}. Output: {snippet}."

    if (ws / "index.html").is_file():
        os.startfile(str(ws / "index.html"))
        _hud_emit("speaking", f"Ash Code v2: launched {ws.name}")
        return f"Opened {ws.name} index.html in your browser, Master."

    _hud_emit("idle", "Ash Code v2: no runnable entrypoint")
    return f"Master, I could not find a build.ps1, main.py, or index.html inside {ws.name}."


def _tool_list_dir(path_str: str = ".") -> str:
    p = _resolve_workspace_path(path_str or ".")
    if not p.exists() or not p.is_dir():
        return f"Directory not found: {p}"
    skip = {".git", ".venv", "__pycache__", "node_modules"}
    rows = []
    try:
        for e in sorted(os.scandir(p), key=lambda x: (not x.is_dir(), x.name.lower())):
            if e.name in skip:
                continue
            tag = "[DIR]" if e.is_dir(follow_symlinks=False) else _fmt_bytes(e.stat(follow_symlinks=False).st_size)
            rows.append(f"{e.name}  ({tag})")
    except OSError as exc:
        return f"Error listing {p}: {exc}"
    return f"DIR {p}:\n" + "\n".join(rows[:80])


_ACTIVE_POLICY_CTX: Any = None


def _get_policy_ctx(reset: bool = False):
    global _ACTIVE_POLICY_CTX
    import time as _t
    import ash_policy as _ap
    roots = tuple(dict.fromkeys([_ap.REPO_ROOT, _ap.VAULT_DIR, _WORKSPACE]))
    if reset or _ACTIVE_POLICY_CTX is None:
        _ACTIVE_POLICY_CTX = _ap.PolicyContext(turn_id=f"ops-{int(_t.time())}", allowed_roots=roots)
    else:
        _ACTIVE_POLICY_CTX.allowed_roots = roots
    return _ACTIVE_POLICY_CTX


def _enforce_policy(tool: str, args: dict[str, Any]) -> tuple[bool, str, Any]:
    import ash_policy as _ap
    ctx = _get_policy_ctx()
    dec = _ap.authorize(tool, args, ctx)
    if dec.action == "DENY":
        return False, f"POLICY DENIED ({tool}): {dec.reason}", ctx
    if dec.action == "CONFIRM":
        if not _ap.prompt_confirm(dec):
            return False, f"POLICY BLOCKED ({tool}): confirmation required ({dec.preview})", ctx
    return True, "", ctx


def _tool_read_file(path_str: str, start_line: int = 1, end_line: int = 160) -> str:
    p = _resolve_workspace_path(path_str)
    ok_pol, pol_msg, _ = _enforce_policy("read_file", {"path": str(p)})
    if not ok_pol:
        return pol_msg
    if not p.exists() or not p.is_file():
        return f"File not found: {p}"
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return f"Read error: {exc}"
    s = max(1, int(start_line or 1))
    e = min(len(lines), int(end_line or (s + 150)))
    body = "\n".join(f"{i}: {lines[i-1]}" for i in range(s, e + 1))
    return f"FILE {p} (lines {s}-{e} of {len(lines)}):\n{body[:6000]}"


def _tool_grep(pattern: str, path_str: str = ".") -> str:
    root = _resolve_workspace_path(path_str or ".")
    if not root.exists():
        return f"Path not found: {root}"
    try:
        rx = re.compile(pattern, re.IGNORECASE)
    except re.error:
        rx = re.compile(re.escape(pattern), re.IGNORECASE)
    skip = {".git", ".venv", "__pycache__", "node_modules", "backups", "agent_backups"}
    hits: list[str] = []
    files = [root] if root.is_file() else [
        f for f in root.rglob("*")
        if f.is_file() and not any(part in skip for part in f.parts) and f.stat().st_size < 1_000_000
    ]
    for f in files:
        try:
            for idx, ln in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if rx.search(ln):
                    hits.append(f"{f.relative_to(root) if root.is_dir() else f.name}:{idx}: {ln.strip()[:140]}")
                    if len(hits) >= 40:
                        return "GREP MATCHES (first 40):\n" + "\n".join(hits)
        except OSError:
            continue
    return "GREP MATCHES:\n" + ("\n".join(hits) if hits else "(no matches)")


def _tool_write_file(path_str: str, content: str) -> str:
    p = _resolve_workspace_path(path_str)
    ok_pol, pol_msg, pol_ctx = _enforce_policy("write_file", {"path": str(p)})
    if not ok_pol:
        return pol_msg
    if not _is_writable_path(p):
        return f"BLOCKED: {p} is outside safe workspace roots."
    old = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
    bak = _backup_file(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    if getattr(pol_ctx, "tainted", False):
        import ash_policy as _ap
        _ap.mark_file_tainted(p, source=getattr(pol_ctx, "taint_source", "") or "tainted_write", db_path=pol_ctx.audit_db)
    old_lines = old.splitlines()
    new_lines = content.splitlines()
    first_diff = 1
    for idx, (a, b) in enumerate(zip(old_lines, new_lines), 1):
        if a != b:
            first_diff = idx
            break
    else:
        if len(new_lines) != len(old_lines):
            first_diff = min(len(old_lines), len(new_lines)) + 1
    diff = "".join(difflib.unified_diff(
        old.splitlines(keepends=True), content.splitlines(keepends=True),
        fromfile=f"a/{p.name}", tofile=f"b/{p.name}", n=2,
    ))
    if diff:
        print("\n--- Ash Code Diff ---\n" + diff[:2200] + "\n---------------------")
    vs_note = ""
    if _AUTO_OPEN_VSCODE:
        ok, _ = _open_in_vscode(p, line=first_diff)
        if ok:
            vs_note = f" | opened in VS Code at L{first_diff}"
    return f"Wrote {len(content)} chars to {p}" + (f" (backup: {bak.name})" if bak else " (new file)") + vs_note


def _tool_patch_file(path_str: str, old_text: str, new_text: str) -> str:
    p = _resolve_workspace_path(path_str)
    ok_pol, pol_msg, pol_ctx = _enforce_policy("patch_file", {"path": str(p)})
    if not ok_pol:
        return pol_msg
    if not _is_writable_path(p):
        return f"BLOCKED: {p} is outside safe workspace roots."
    if not p.exists():
        return f"File not found: {p}"
    src = p.read_text(encoding="utf-8", errors="replace")
    target_old = old_text
    target_new = new_text
    if target_old in src:
        pos = src.find(target_old)
        updated = src.replace(target_old, target_new, 1)
    elif old_text.replace("\n", "\r\n") in src:
        target_old = old_text.replace("\n", "\r\n")
        target_new = new_text.replace("\n", "\r\n")
        pos = src.find(target_old)
        updated = src.replace(target_old, target_new, 1)
    else:
        return f"PATCH FAILED: old_text not found in {p}. Re-read the exact lines first."
    changed_line = src[:pos].count("\n") + 1 if pos >= 0 else 1
    bak = _backup_file(p)
    p.write_text(updated, encoding="utf-8")
    if getattr(pol_ctx, "tainted", False):
        import ash_policy as _ap
        _ap.mark_file_tainted(p, source=getattr(pol_ctx, "taint_source", "") or "tainted_patch", db_path=pol_ctx.audit_db)
    diff = "".join(difflib.unified_diff(
        src.splitlines(keepends=True), updated.splitlines(keepends=True),
        fromfile=f"a/{p.name}", tofile=f"b/{p.name}", n=2,
    ))
    if diff:
        print("\n--- Ash Code Diff ---\n" + diff[:2200] + "\n---------------------")
    vs_note = ""
    if _AUTO_OPEN_VSCODE:
        ok, _ = _open_in_vscode(p, line=changed_line)
        if ok:
            vs_note = f" | opened in VS Code at L{changed_line}"
    return f"Patched {p} at line {changed_line} successfully" + (f" (backup: {bak.name})" if bak else "") + vs_note



def _tool_run_cmd(cmd: str, cwd_str: str = "") -> str:
    if not cmd.strip():
        return "Empty command."
    cwd = _resolve_workspace_path(cwd_str) if cwd_str else _WORKSPACE
    if not cwd.exists():
        cwd = _WORKSPACE
    ok_pol, pol_msg, _ = _enforce_policy("run_cmd", {"cmd": cmd, "cwd": str(cwd)})
    if not ok_pol:
        return pol_msg
    if _DANGEROUS_CMD_RE.search(cmd):
        return f"BLOCKED: dangerous command rejected: {cmd}"
    print(f"[Ash Code $] ({cwd}) {cmd}")
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
            cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=25, creationflags=0x08000000,
        )
        out = ((res.stdout or "") + ("\nSTDERR:\n" + res.stderr if res.stderr else "")).strip()
        preview = out[:2500] if out else "(no output)"
        print(f"[Ash Code exit={res.returncode}]\n{preview[:900]}")
        return f"EXIT_CODE={res.returncode}\n{preview}"
    except subprocess.TimeoutExpired:
        return "ERROR: command timed out after 25s."
    except Exception as exc:
        return f"ERROR running command: {exc}"


def _run_code_agent(task: str, task_id: str | None = None) -> str:
    _get_policy_ctx(reset=True)
    _task_rec = None
    try:
        import ash_tasks as _at
        _task_rec = _at.get_task(task_id) if task_id else _at.create_task(task, workspace=_WORKSPACE)
    except Exception as _texc:
        print(f'[AshTasks init error: {_texc}]')
    repo_overview = _build_repo_map(_WORKSPACE, max_files=30)
    sys_prompt = (
        "You are Ash Code v2, an autonomous Windows 11 coding, scaffolding, and VS Code agent "
        f"working for Master. Active workspace: {_WORKSPACE}\n"
        f"Python venv: C:\\Users\\krish\\AppData\\Local\\OpenJarvis\\src\\.venv\\Scripts\\python.exe\n"
        f"WORKSPACE OVERVIEW:\n{repo_overview[:2200]}\n\n"
        "Respond with ONLY a single valid JSON object (no prose outside JSON) using one of these actions:\n"
        '1. {"tool":"repo_map","path":"."}\n'
        '2. {"tool":"list_dir","path":"."}\n'
        '3. {"tool":"read_file","path":"rel/or/abs","start_line":1,"end_line":160}\n'
        '4. {"tool":"grep_search","pattern":"regex","path":"."}\n'
        '5. {"tool":"scaffold_project","template":"cpp|python|web","name":"proj_name","parent":"desktop|documents|."}\n'
        '6. {"tool":"write_file","path":"rel/or/abs","content":"full file text"}\n'
        '7. {"tool":"patch_file","path":"rel/or/abs","old_text":"exact snippet","new_text":"replacement"}\n'
        '8. {"tool":"open_in_vscode","path":"rel/or/abs","line":1}\n'
        '9. {"tool":"run_cmd","command":"powershell/python/g++/git command","cwd":""}\n'
        '10. {"tool":"done","summary":"1-3 concise spoken sentences addressing Master with exact results."}\n'
        "Rules: Shell is Windows PowerShell 5.1 (NEVER use &&; chain commands with ; if ($?) { ... }). "
        "Use the workspace overview to avoid redundant directory listings. Inspect files before patching. "
        "write_file and patch_file automatically open the changed line in VS Code. "
        "After writing or editing code, run a compile/test command with run_cmd to verify it works, "
        "and fix any errors before calling done. Keep summary short and natural for speech."
    )
    messages: list[dict[str, str]] = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": task},
    ]

    max_steps = 12
    print(f"\n=== Ash Code v2 Agent Started (workspace: {_WORKSPACE}) ===")
    _hud_emit("thinking", "Ash Code v2: planning...")
    for step in range(1, max_steps + 1):
        raw = _call_agent_llm(messages)
        action = _extract_json_obj(raw)
        if not action or "tool" not in action:
            messages.append({"role": "assistant", "content": raw[:800]})
            messages.append({"role": "user", "content": 'Invalid format. Reply ONLY with a single JSON object like {"tool":"done","summary":"..."}.'})
            continue

        tool = str(action.get("tool", "")).strip()
        if tool == "done":
            summary = str(action.get("summary") or "Task completed, Master.").strip()
            _hud_emit("speaking", "Ash Code v2: complete")
            print("=== Ash Code v2 Agent Complete ===\n")
            return summary

        preview_args = {k: (v[:60] + "..." if isinstance(v, str) and len(v) > 60 else v) for k, v in action.items() if k != "tool"}
        print(f"[Ash Code Step {step}/{max_steps}] {tool} -> {preview_args}")
        _hud_emit("thinking", f"Ash Code [{step}/{max_steps}]: {tool} {_short_step_label(tool, action)}")

        if tool == "repo_map":
            obs = _build_repo_map(_resolve_workspace_path(str(action.get("path", "."))))
        elif tool == "list_dir":
            obs = _tool_list_dir(str(action.get("path", ".")))
        elif tool == "read_file":
            obs = _tool_read_file(str(action.get("path", "")), action.get("start_line", 1), action.get("end_line", 160))
        elif tool == "grep_search":
            obs = _tool_grep(str(action.get("pattern", "")), str(action.get("path", ".")))
        elif tool == "scaffold_project":
            ok, _, msg = _scaffold_project(
                str(action.get("template", "python")),
                str(action.get("name", "new_project")),
                str(action.get("parent", "desktop")),
            )
            obs = ("SUCCESS: " if ok else "ERROR: ") + msg
        elif tool == "write_file":
            _wp = _resolve_workspace_path(str(action.get("path", "")))
            _bmeta = None
            if _task_rec:
                try:
                    import ash_tasks as _at
                    _bmeta = _at.backup_before_edit(_task_rec["id"], _wp)
                except Exception:
                    _bmeta = None
            obs = _tool_write_file(str(action.get("path", "")), str(action.get("content", "")))
            if _task_rec and _bmeta and obs.startswith("Wrote "):
                try:
                    import ash_tasks as _at
                    _at.record_file_edit(_task_rec["id"], _wp, _bmeta["before_sha256"], _bmeta["backup_path"])
                except Exception:
                    pass
        elif tool == "patch_file":
            _pp = _resolve_workspace_path(str(action.get("path", "")))
            _bmeta = None
            if _task_rec:
                try:
                    import ash_tasks as _at
                    _bmeta = _at.backup_before_edit(_task_rec["id"], _pp)
                except Exception:
                    _bmeta = None
            obs = _tool_patch_file(str(action.get("path", "")), str(action.get("old_text", "")), str(action.get("new_text", "")))
            if _task_rec and _bmeta and obs.startswith("Patched "):
                try:
                    import ash_tasks as _at
                    _at.record_file_edit(_task_rec["id"], _pp, _bmeta["before_sha256"], _bmeta["backup_path"])
                except Exception:
                    pass
        elif tool == "open_in_vscode":
            p = _resolve_workspace_path(str(action.get("path", ".")))
            _, obs = _open_in_vscode(p, line=int(action.get("line", 1) or 1))
        elif tool == "run_cmd":
            _cmd_str = str(action.get("command", ""))
            _cwd_str = str(action.get("cwd", ""))
            obs = _tool_run_cmd(_cmd_str, _cwd_str)
            if _task_rec and re.search(r"\bpytest\b", _cmd_str, re.I) and not obs.startswith(("POLICY ", "BLOCKED:")):
                try:
                    import ash_tasks as _at
                    _cwd_p = _resolve_workspace_path(_cwd_str) if _cwd_str else _WORKSPACE
                    _tres = _at.run_structured_pytest(_cwd_p)
                    _rec = _at.record_test_result(_task_rec["id"], _tres)
                    obs += f"\n[STRUCTURED TEST] {_rec['summary']} (status={_rec['status']})"
                    if _rec["should_stop"]:
                        _hud_emit("idle", "Ash Code v2: retry cap reached")
                        return f"Master, I stopped task {_task_rec['id']} after 3 identical test failures: {_rec['summary']}."
                except Exception as _rexc:
                    print(f"[AshTasks test parse error: {_rexc}]")
        else:
            obs = f"Unknown tool: {tool}"

        messages.append({"role": "assistant", "content": json.dumps(action)})
        if _task_rec:
            try:
                import ash_tasks as _at
                _at.update_plan_step(_task_rec["id"], current_step=step)
            except Exception:
                pass
        messages.append({"role": "user", "content": f"TOOL OUTPUT:\n{obs}\nContinue or call done."})

    _hud_emit("idle", "Ash Code v2: step cap reached")
    print("=== Ash Code v2 Agent Reached Step Cap ===\n")
    return "Master, I reached the 12-step agent limit. Check the console output for my progress and tell me if you want me to continue."



# ---------------------------------------------------------------------------
# Part C: Git Copilot (Diff Review, Secret Guard, Auto-Commit & Push)
# ---------------------------------------------------------------------------

def _resolve_git_repo() -> Path | None:
    for cand in (_WORKSPACE, Path.home() / "ASH-AI"):
        if not cand.exists():
            continue
        res = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(cand), capture_output=True, text=True, timeout=6, creationflags=0x08000000,
        )
        if res.returncode == 0 and res.stdout.strip():
            return Path(res.stdout.strip())
    return None


def _run_git(repo: Path, args: list[str], timeout: int = 20) -> tuple[int, str]:
    res = subprocess.run(
        ["git"] + args,
        cwd=str(repo), capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, creationflags=0x08000000,
    )
    out = ((res.stdout or "") + ("\n" + res.stderr if res.stderr else "")).strip()
    return res.returncode, out


def _scan_git_secrets(repo: Path, porcelain_lines: list[str], diff_text: str) -> list[str]:
    flagged: list[str] = []
    for ln in porcelain_lines:
        path_part = ln[3:].strip().strip('"')
        if " -> " in path_part:
            path_part = path_part.split(" -> ")[-1].strip().strip('"')
        if _SECRET_FILE_RE.search(path_part):
            flagged.append(f"Sensitive file: {path_part}")
    for ln in diff_text.splitlines():
        if ln.startswith("+") and not ln.startswith("+++"):
            if _SECRET_LINE_RE.search(ln):
                flagged.append("Potential API key or private key detected in added diff lines")
                break
    return flagged


def _collect_git_changes(repo: Path) -> tuple[list[str], str, str]:
    _, status_raw = _run_git(repo, ["status", "--porcelain"])
    lines = [ln for ln in status_raw.splitlines() if ln.strip()]
    _, stat_u = _run_git(repo, ["diff", "--stat"])
    _, stat_c = _run_git(repo, ["diff", "--cached", "--stat"])
    stat_txt = "\n".join(x for x in (stat_c, stat_u) if x).strip()
    _, diff_u = _run_git(repo, ["diff"])
    _, diff_c = _run_git(repo, ["diff", "--cached"])
    full_diff = "\n".join(x for x in (diff_c, diff_u) if x).strip()
    return lines, stat_txt, full_diff


def _draft_commit_message(repo: Path, status_lines: list[str], stat_txt: str, diff_txt: str) -> str:
    prompt = (
        "Write ONE concise, accurate imperative Git commit message (max 70 characters, no quotes, "
        "no markdown, no explanation) summarizing these real changes.\n\n"
        f"REPO: {repo.name}\n"
        f"CHANGED FILES:\n" + "\n".join(status_lines[:25]) + "\n\n"
        f"DIFF STAT:\n{stat_txt[:1000]}\n\n"
        f"DIFF SNIPPET:\n{diff_txt[:4200]}"
    )
    try:
        raw = _call_agent_llm([
            {"role": "system", "content": "Output only a single plain-text Git commit subject line under 70 characters."},
            {"role": "user", "content": prompt},
        ])
        cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
        first = next((ln.strip().strip('`"\'') for ln in cleaned.splitlines() if ln.strip()), "")
        first = re.sub(r"^(?:commit\s+message\s*:\s*)", "", first, flags=re.IGNORECASE).strip('`"\' ')
        if 8 <= len(first) <= 85:
            return first
    except Exception as exc:
        print(f"[Git Copilot LLM fallback: {exc}]")
    names = [ln[3:].strip().split("/")[-1] for ln in status_lines[:3]]
    return f"Update {', '.join(names)}"[:70] if names else "Update repository files"


def _review_git_diff() -> str:
    repo = _resolve_git_repo()
    if not repo:
        return "Master, I could not find a Git repository in your active workspace."
    _hud_emit("thinking", f"Git Copilot: reviewing {repo.name}...", speaker="Git Copilot")
    lines, stat_txt, diff_txt = _collect_git_changes(repo)
    if not lines:
        _hud_emit("idle", "", speaker="Git Copilot")
        return f"Master, {repo.name} has a clean working tree with no uncommitted changes."
    print(f"\n--- Git Copilot Diff Review ({repo}) ---\n" + "\n".join(lines))
    if stat_txt:
        print("\n" + stat_txt)
    print("----------------------------------------")
    flagged = _scan_git_secrets(repo, lines, diff_txt)
    warn = f" Warning: {'; '.join(flagged)}." if flagged else ""
    _hud_emit("idle", "", speaker="Git Copilot")
    files_preview = ", ".join(ln[3:].strip().split("/")[-1] for ln in lines[:4])
    return (
        f"Master, {repo.name} has {len(lines)} modified or untracked item{'s' if len(lines) != 1 else ''}: "
        f"{files_preview}.{warn} Full diff stats are printed in your console."
    )


def _plan_git_commit_push(custom_msg: str = "") -> str:
    repo = _resolve_git_repo()
    if not repo:
        return "Master, I could not find a Git repository in your active workspace."

    _hud_emit("thinking", f"Git Copilot: inspecting {repo.name}...", speaker="Git Copilot")
    lines, stat_txt, diff_txt = _collect_git_changes(repo)

    if not lines:
        rc, ahead = _run_git(repo, ["rev-list", "--count", "@{u}..HEAD"])
        if rc == 0 and ahead.isdigit() and int(ahead) > 0:
            _set_pending("git_commit_push", {"repo": str(repo), "message": "", "push_only": True})
            _hud_emit("thinking", f"Git Copilot: {ahead} commit(s) ready to push", speaker="Git Copilot")
            return f"Master, {repo.name} has no uncommitted edits, but {ahead} local commit(s) are ready to push. Say or type yes to push."
        _hud_emit("idle", "", speaker="Git Copilot")
        return f"Master, {repo.name} is already clean and up to date with no changes to commit."

    flagged = _scan_git_secrets(repo, lines, diff_txt)
    if flagged:
        _hud_emit("idle", "Git Copilot: blocked secret leak", speaker="Git Copilot")
        print("\n[Git Copilot BLOCKED] Secret guard triggered:\n- " + "\n- ".join(flagged))
        return f"Master, I blocked this commit because the secret guard detected: {flagged[0]}. Remove or ignore it first."

    _hud_emit("thinking", "Git Copilot: drafting commit message...", speaker="Git Copilot")
    msg = custom_msg.strip() if custom_msg.strip() else _draft_commit_message(repo, lines, stat_txt, diff_txt)

    print(f"\n--- Git Copilot Commit Preview ({repo}) ---")
    print("\n".join(lines))
    if stat_txt:
        print("\n" + stat_txt)
    print(f'\nProposed commit message: "{msg}"')
    print("-------------------------------------------")

    _set_pending("git_commit_push", {"repo": str(repo), "message": msg, "push_only": False})
    _hud_emit("thinking", f"Git Copilot ready: {msg[:46]}", speaker="Git Copilot")
    return (
        f"Master, I reviewed {len(lines)} changed file{'s' if len(lines) != 1 else ''} in {repo.name} "
        f"and drafted the commit message: {msg}. Say or type yes to commit and push, "
        f"or type 'message: your text' to change it."
    )


def _exec_git_commit_push(payload: dict[str, Any]) -> str:
    repo = Path(payload["repo"])
    msg = str(payload.get("message", "")).strip()
    push_only = bool(payload.get("push_only", False))

    if not push_only:
        _hud_emit("thinking", "Git Copilot: staging & committing...", speaker="Git Copilot")
        rc, out = _run_git(repo, ["add", "-A"])
        if rc != 0:
            _hud_emit("idle", "", speaker="Git Copilot")
            return f"Master, git add failed: {out[:140]}"
        rc, out = _run_git(repo, ["commit", "-m", msg])
        if rc != 0:
            _hud_emit("idle", "", speaker="Git Copilot")
            return f"Master, git commit failed: {out[:160]}"
        print(f"[Git Copilot commit]\n{out}")

    _hud_emit("thinking", "Git Copilot: pushing to GitHub...", speaker="Git Copilot")
    rc, out = _run_git(repo, ["push"], timeout=35)
    if rc != 0:
        _hud_emit("idle", "Git Copilot: push failed", speaker="Git Copilot")
        print(f"[Git Copilot push error]\n{out}")
        return f"Master, the commit succeeded locally but git push failed: {out[:140]}"
    _, short_hash = _run_git(repo, ["rev-parse", "--short", "HEAD"])
    _hud_emit("speaking", f"Git Copilot: pushed {short_hash} to GitHub", speaker="Git Copilot")
    print(f"[Git Copilot push]\n{out}")
    return f"Done, Master. Commit {short_hash} is pushed live to GitHub for {repo.name}."


def handle_command(command: str) -> str | None:
    global _PENDING, _WORKSPACE, _AUTO_OPEN_VSCODE
    low = command.lower().strip(" .!?")

    # 1. Resolve pending confirmation first
    if has_pending_action():
        pending = _PENDING
        if low in _YES_WORDS or any(low.startswith(w + " ") for w in ("yes", "confirm", "go ahead")):
            _PENDING = None
            kind = pending["kind"]
            payload = pending["payload"]
            if kind == "clean_temp":
                return _exec_clean_temp(payload)
            if kind == "organize_downloads":
                return _exec_organize_downloads(payload)
            if kind == "empty_recycle":
                return _exec_empty_recycle_bin()
            if kind == "kill_proc":
                return _exec_kill_process(payload)
            if kind == "git_commit_push":
                return _exec_git_commit_push(payload)
            if kind == "resume_task":
                return _run_code_agent(str(payload.get("goal", "")), task_id=str(payload.get("task_id", "")))
        m_custom = re.match(r"^(?:message|commit\s+message|use\s+message)\s*[:,-]?\s+(.+)$", command.strip(), re.IGNORECASE)
        if pending["kind"] == "git_commit_push" and m_custom:
            payload = dict(pending["payload"])
            payload["message"] = m_custom.group(1).strip().strip('"')
            _PENDING = None
            return _exec_git_commit_push(payload)
        if low in _NO_WORDS or low.startswith("cancel"):
            _PENDING = None
            return "Cancelled, Master. Nothing was changed."

    # 1b. Persistent Task Memory commands (Phase 4)
    if re.search(r"\b(?:task\s+status|active\s+task|show\s+tasks?)\b", low):
        import ash_tasks as _at
        _t = _at.get_task()
        if not _t:
            return "Master, you have no active tasks right now."
        print("\n" + _at.format_task_summary(_t) + "\n")
        return f"Master, active task {_t['id']} is {_t['status']}: {_t['goal']}."

    if re.search(r"\b(?:continue\s+task|resume\s+task)\b", low):
        import ash_tasks as _at
        _res = _at.prepare_resume()
        if not _res["found"]:
            return "Master, there is no active task to continue."
        _t = _res["task"]
        if _res["needs_confirmation"]:
            _set_pending("resume_task", {"task_id": _t["id"], "goal": _t["goal"]})
            return f"Master, {_res['message']} Say yes to continue anyway or cancel."
        return _run_code_agent(_t["goal"], task_id=_t["id"])

    if re.search(r"\b(?:mark\s+task\s+done|complete\s+task|finish\s+task)\b", low):
        import ash_tasks as _at
        _t = _at.get_task()
        if not _t:
            return "Master, there is no active task to mark done."
        try:
            _done = _at.mark_reviewed_done(_t["id"])
            return f"Master, task {_done['id']} is marked done. Changes are ready for your Git commit whenever you choose."
        except ValueError as _vexc:
            return f"Master, cannot mark task done yet: {_vexc}"

    # 2. Undo commands
    if re.search(r"\bundo\b.*\bdownloads?\b", low):
        return _undo_organize_downloads()
    if re.search(r"\bundo\b.*\b(?:last\s+edit|code\s+edit|file\s+edit|change)\b", low):
        return _undo_last_agent_edit()

    # 3. Quick Notes
    m_note = re.match(r"^(?:take\s+a\s+note|add\s+(?:to\s+)?notes?|quick\s+note|note\s+down|save\s+note)\s*[:,-]?\s+(.+)$", command.strip(), re.IGNORECASE)
    if m_note:
        note_body = m_note.group(1).strip()
        try:
            import ash_memory as _am_ops
            note_body = _am_ops.scrub_secrets(note_body)
        except Exception:
            pass
        NOTES_FILE.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        with NOTES_FILE.open("a", encoding="utf-8") as f:
            f.write(f"- [{stamp}] {note_body}\n")
        print(f"[Ash Notes] Saved to {NOTES_FILE}")
        return "Saved to your Ash notes, Master."

    if re.search(r"\b(?:read|show|list)\s+(?:my\s+)?(?:ash\s+)?notes\b", low):
        if not NOTES_FILE.exists():
            return "Master, you don't have any saved Ash notes yet."
        lines = [ln.strip() for ln in NOTES_FILE.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
        recent = lines[-5:]
        print("\n--- Ash Notes ---\n" + "\n".join(recent) + "\n-----------------")
        return f"Master, your latest {len(recent)} note{'s are' if len(recent) != 1 else ' is'}: " + "; ".join(re.sub(r"^- \[[^\]]+\]\s*", "", x) for x in recent) + "."

    # 4. Workspace Switcher
    m_ws = re.search(r"\b(?:set|switch|change)\s+workspace\s+(?:to\s+)?([A-Za-z]:\\[^\r\n\"']+|desktop|documents|downloads|ash(?:-ai)?)\b", command, re.IGNORECASE)
    if m_ws:
        raw_ws = m_ws.group(1).strip()
        ws_map = {
            "desktop": Path.home() / "OneDrive" / "Desktop" if (Path.home() / "OneDrive" / "Desktop").exists() else Path.home() / "Desktop",
            "documents": Path.home() / "Documents",
            "downloads": Path.home() / "Downloads",
            "ash": Path.home() / "ASH-AI",
            "ash-ai": Path.home() / "ASH-AI",
        }
        cand = ws_map.get(raw_ws.lower(), Path(raw_ws))
        if cand.exists() and cand.is_dir():
            _WORKSPACE = cand.resolve()
            return f"Ash Code workspace switched to {_WORKSPACE}, Master."
        return f"Master, folder {cand} does not exist."

    # 5. Clean Temp / Cache (Confirmation-Gated)
    if re.search(r"\b(?:clean|clear|purge|delete)\b.*\b(?:temp|temporary|cache|junk)\b", low):
        roots, cnt, sz = _scan_temp_targets()
        if cnt == 0:
            return "Master, your Windows temp and pip cache folders are already clean."
        _set_pending("clean_temp", {"roots": [str(r) for r in roots]})
        print(f"\n[Ash Ops Preview] Temp/Pip Cache: {cnt} files totaling {_fmt_bytes(sz)} across {[str(r) for r in roots]}")
        return f"Master, I found {cnt} temporary and cache files totaling {_fmt_bytes(sz)}. Say or type yes to clean them, or no to cancel."

    # 6. Organize Downloads (Confirmation-Gated)
    if re.search(r"\b(?:organize|sort|clean\s+up|tidy)\b.*\bdownloads?\b", low):
        moves, counts = _plan_downloads_org()
        if not moves:
            return "Master, your Downloads folder has no loose files to organize."
        _set_pending("organize_downloads", {"moves": moves})
        breakdown = ", ".join(f"{v} {k}" for k, v in sorted(counts.items(), key=lambda x: x[1], reverse=True))
        print(f"\n[Ash Ops Preview] Downloads plan ({len(moves)} files): {breakdown}")
        return f"Master, I can sort {len(moves)} files in Downloads into subfolders: {breakdown}. Say or type yes to proceed, or no to cancel."

    # 7. Empty Recycle Bin (Confirmation-Gated)
    if re.search(r"\b(?:empty|clear)\b.*\brecycle\s+bin\b", low):
        cnt, sz = _inspect_recycle_bin()
        if cnt == 0:
            return "Master, your Recycle Bin is already empty."
        _set_pending("empty_recycle", {})
        return f"Master, your Recycle Bin holds {cnt} items totaling {_fmt_bytes(sz)}. Say or type yes to permanently empty it, or no to cancel."

    # 8. Force-Close / Kill Frozen App (Confirmation-Gated)
    m_kill = re.search(r"\b(?:kill|force\s+close|end\s+task|terminate)\s+(?:the\s+)?(?:app\s+|process\s+)?([a-z0-9._ -]{2,30})$", low)
    if m_kill:
        target = m_kill.group(1).strip()
        hits = _find_matching_processes(target)
        if not hits:
            return f"Master, I found no running closeable process matching {target}."
        total_mb = sum(h["mb"] for h in hits)
        _set_pending("kill_proc", {"name": hits[0]["name"], "pids": [h["pid"] for h in hits]})
        print(f"\n[Ash Ops Preview] Matching processes for '{target}': {hits}")
        return f"Master, I found {len(hits)} {hits[0]['name']} process{'es' if len(hits) != 1 else ''} using {total_mb:.0f} MB RAM. Say or type yes to force-close, or no to cancel."

    # 8b. VS Code Auto-Open Toggle, Direct Open, Repo Map, and Instant Project Scaffolding
    if re.search(r"\b(?:auto\s+open\s+vs\s*code|vs\s*code\s+auto\s+open)\s+(on|off|enable|disable)\b", low):
        turn_on = bool(re.search(r"\b(on|enable)\b", low))
        _AUTO_OPEN_VSCODE = turn_on
        return f"VS Code auto-open on file edits is now {'enabled' if turn_on else 'disabled'}, Master."

    m_vsc = re.search(
        r"^(?:open|show|jump\s+to)\s+(.+?)\s+(?:in|with)\s+(?:vs\s*code|vscode|code)(?:\s+(?:at\s+)?line\s+(\d+))?$",
        command.strip(),
        re.IGNORECASE,
    )
    if m_vsc:
        target_q = m_vsc.group(1).strip()
        ln_num = int(m_vsc.group(2)) if m_vsc.group(2) else 1
        found = _locate_file_for_vscode(target_q)
        if not found:
            return f"Master, I could not find {target_q} to open in VS Code."
        ok, msg = _open_in_vscode(found, line=ln_num)
        return f"{msg}, Master." if ok else f"Master, {msg}"

    if re.search(r"\b(?:show|print|build|generate)\s+(?:the\s+)?(?:repo|codebase|workspace)\s+map\b|\bmap\s+(?:the\s+)?(?:repo|codebase|workspace)\b", low):
        rmap = _build_repo_map(_WORKSPACE, max_files=45)
        print("\n--- Ash Code Repo Map ---\n" + rmap + "\n-------------------------")
        n_files = max(0, len(rmap.splitlines()) - 1)
        return f"Master, I mapped {n_files} files and their key symbols in {_WORKSPACE.name}. The full map is printed in your console."

    m_scaf = re.match(
        r"^(?:scaffold|init|initialize|bootstrap|create\s+(?:a\s+)?new)\s+(c\+\+|cpp|python|py|web|html)\s+project\s+(?:named\s+|called\s+)?([A-Za-z0-9_-]+)(?:\s+(?:on|in)\s+(desktop|documents|[A-Za-z]:\\[^\r\n]+))?\s*$",
        command.strip(),
        re.IGNORECASE,
    )
    if m_scaf:
        tpl, pname, hint = m_scaf.group(1), m_scaf.group(2), (m_scaf.group(3) or "desktop")
        _hud_emit("thinking", f"Ash Code v2: scaffolding {tpl} {pname}...")
        ok, proj, msg = _scaffold_project(tpl, pname, hint)
        if ok and proj:
            _hud_emit("speaking", f"Ash Code v2: scaffolded {proj.name} in VS Code")
            return f"Done, Master. I created your {tpl.upper()} project {proj.name}, switched your active workspace, and opened it in VS Code."
        _hud_emit("idle", "Ash Code v2: scaffold failed")
        return f"Master, {msg}"

    if re.match(r"^(?:auto\s+)?(?:build\s+and\s+)?(?:run|build|execute)\s+(?:this\s+|the\s+|my\s+|current\s+)?(?:project|workspace|app|code)\s*$", low):
        return _run_active_project(tests_only=False)
    if re.match(r"^(?:run|execute)\s+(?:the\s+|my\s+)?(?:unit\s+)?tests?\s*$", low):
        return _run_active_project(tests_only=True)

    # 8c. Zero-Hallucination Folder Location / PowerShell cd Helper
    if (
        not low.startswith("ash code")
        and re.search(r"\b(?:location|where\s+is|search\s+(?:my\s+)?folder|find\s+(?:my\s+)?folder|powershell|cd\s+to|direct\w*\s+(?:it|me|powershell))\b", low)
        and re.search(r"\b(?:folder|directory|path|location|powershell|ash\s*[-_ ]?ai|ash\s*[-_ ]?vault)\b", low)
    ):
        cand_name = ""
        m_named = re.search(r"\bfolder\s+(?:named|called)\s+([a-z0-9_ .-]{2,35}?)(?:\s+in\s+|\s+and\s+|$)", low)
        m_of = re.search(r"\b(?:location|path)\s+(?:of|og|for)\s+(?:the\s+|my\s+)?([a-z0-9_ .-]{2,35}?)(?:\s+folder|\s+directory|\s+through|\s+in\s+|$)", low)
        m_to = re.search(r"\b(?:direct\w*\s+(?:it|me|powershell)\s+to|where\s+is|find)\s+(?:the\s+|my\s+)?([a-z0-9_ .-]{2,35}?)(?:\s+folder|\s+directory|\s+in\s+|$)", low)
        if m_named:
            cand_name = m_named.group(1)
        elif m_of:
            cand_name = m_of.group(1)
        elif m_to:
            cand_name = m_to.group(1)
        elif re.search(r"\bash[\s_-]*vault\b", low):
            cand_name = "ash_vault"
        elif re.search(r"\bash[\s_-]*ai\b|\bash\s+folder\b", low):
            cand_name = "ash-ai"
        cand_name = re.sub(r"\b(?:folder|directory|path|location|powershell|the|my)\b", "", cand_name).strip()
        if cand_name:
            found_dir = _locate_folder_path(cand_name)
            if found_dir:
                cd_cmd = f'cd "{found_dir}"'
                print(f"\n[Ash Folder Path] {found_dir}\nPowerShell: {cd_cmd}")
                return f"Master, {found_dir.name} is located at {found_dir}. Paste {cd_cmd} into PowerShell to jump straight there."

    # 9. Git Copilot: Status, Diff Review, and Confirmation-Gated Commit & Push
    if low in ("git status", "check git status", "repo status"):
        out = _tool_run_cmd("git status -sb")
        clean = "clean" if len(out.splitlines()) <= 2 else f"{len(out.splitlines()) - 2} changed item(s)"
        return f"Master, your repository status is {clean}. Full details are printed in the console."

    if re.search(r"\b(?:review|show|check|summarize)\b.*\b(?:git\s+diff|my\s+changes|repo\s+changes)\b|\bwhat\s+changed\s+in\s+git\b", low):
        return _review_git_diff()

    m_push = re.search(
        r"\b(?:ash\s+code\s+)?(?:auto\s+)?(?:git\s+)?commit\s+(?:and\s+push|&\s*push|changes)\b|\bpush\s+(?:my\s+)?(?:changes|code|repo)\b",
        low,
    )
    if m_push:
        m_msg = re.search(r"(?:with\s+message|message)\s*[:,-]?\s+(.+)$", command.strip(), re.IGNORECASE)
        return _plan_git_commit_push(m_msg.group(1) if m_msg else "")

    # 10. Autonomous "Ash Code" Agent Trigger
    is_agent = bool(re.search(
        r"\b(?:ash\s+code|code\s+agent|agent\s+mode|build\s+and\s+run|compile\s+and\s+run|run\s+and\s+fix|"
        r"run\s+tests|debug\s+and\s+fix|create\s+(?:a\s+)?(?:new\s+)?(?:python|c\+\+|cpp|html|web|project|script|file)|"
        r"edit\s+[a-z0-9_.-]+\.[a-z0-9]{1,5}|patch\s+[a-z0-9_.-]+\.[a-z0-9]{1,5}|"
        r"fix\s+(?:the\s+)?(?:bug|error|issue)\s+in|refactor\s+[a-z0-9_.-]+\.[a-z0-9]{1,5}|"
        r"search\s+(?:the\s+)?codebase|grep\s+for)\b",
        low,
    ))
    if is_agent:
        return _run_code_agent(command)

    return None


if __name__ == "__main__":
    roots, cnt, sz = _scan_temp_targets()
    print(f"Temp preview: {cnt} files, {_fmt_bytes(sz)}")
    moves, counts = _plan_downloads_org()
    print(f"Downloads preview: {len(moves)} loose files -> {counts}")


def _hud_pids() -> list[int]:
    import subprocess
    ps = "(Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like '*ash_hud.py*' }).ProcessId"
    r = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True, text=True, timeout=6, creationflags=0x08000000,
    )
    import os; return [int(x) for x in (r.stdout or "").split() if x.isdigit() and int(x) != os.getpid()]


def handle_hud_command(command: str) -> str | None:
    import re, subprocess, sys
    from pathlib import Path as _P
    low = command.strip().lower().strip(" .!?")
    show = bool(re.search(r"\b(?:show|open|start|launch|bring\s+back|restore)\s+(?:the\s+)?(?:hud|orb|overlay)\b", low))
    hide = bool(re.search(r"\b(?:hide|close|stop|kill|exit)\s+(?:the\s+)?(?:hud|orb|overlay)\b", low))
    redo = bool(re.search(r"\b(?:restart|reload|reset)\s+(?:the\s+)?(?:hud|orb|overlay)\b", low))
    if not (show or hide or redo):
        return None
    pids = _hud_pids()
    if hide or redo:
        for pid in pids:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, creationflags=0x08000000)
        if hide:
            return "Closed the HUD orb, Master." if pids else "Master, the HUD orb is already closed."
    if show and pids and not redo:
        return "Master, the HUD orb is already active."
    hud_py = _P.home() / ".openjarvis" / "ash_hud.py"
    if not hud_py.exists():
        return f"Master, I could not find {hud_py}."
    subprocess.Popen([sys.executable, str(hud_py)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000, close_fds=True)
    return "Restarted the HUD orb, Master." if redo else "Brought the HUD orb back online, Master."

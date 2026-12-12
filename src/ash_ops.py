from __future__ import annotations

import datetime
import difflib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

OPENROUTER_CONFIG = Path.home() / ".openjarvis" / "openrouter.json"
BACKUP_DIR = Path.home() / ".openjarvis" / "agent_backups"
LAST_EDIT_META = Path.home() / ".openjarvis" / "last_agent_backup.json"
DOWNLOADS_UNDO_META = Path.home() / ".openjarvis" / "last_downloads_undo.json"
NOTES_FILE = Path.home() / "Documents" / "Ash_Notes.md"

_WORKSPACE: Path = Path.home() / "ASH-AI" if (Path.home() / "ASH-AI").exists() else Path.home()
_PENDING: dict[str, Any] | None = None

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
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    bpath = BACKUP_DIR / f"{path.name}.{stamp}.bak"
    shutil.copy2(path, bpath)
    LAST_EDIT_META.write_text(
        json.dumps({"original": str(path), "backup": str(bpath), "ts": stamp}, indent=2),
        encoding="utf-8",
    )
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
        meta = json.loads(LAST_EDIT_META.read_text(encoding="utf-8-sig"))
        orig, bak = Path(meta["original"]), Path(meta["backup"])
        if not bak.exists():
            return "Master, the backup file is no longer available."
        shutil.copy2(bak, orig)
        print(f"[Ash Code Undo] Restored {orig} from {bak.name}")
        return f"Restored {orig.name} back to its previous version, Master."
    except Exception as exc:
        return f"Master, undo failed: {exc}"


# ---------------------------------------------------------------------------
# Part B: Autonomous Coding & Terminal Agent ("Ash Code" Mode)
# ---------------------------------------------------------------------------

def _load_or_cfg() -> tuple[str, list[str]]:
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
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
        json={"model": "qwen3.5:4b", "messages": messages, "stream": False, "options": {"temperature": 0.15, "num_predict": 1000}},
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


def _tool_read_file(path_str: str, start_line: int = 1, end_line: int = 160) -> str:
    p = _resolve_workspace_path(path_str)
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
    if not _is_writable_path(p):
        return f"BLOCKED: {p} is outside safe workspace roots."
    old = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
    bak = _backup_file(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    diff = "".join(difflib.unified_diff(
        old.splitlines(keepends=True), content.splitlines(keepends=True),
        fromfile=f"a/{p.name}", tofile=f"b/{p.name}", n=2,
    ))
    if diff:
        print("\n--- Ash Code Diff ---\n" + diff[:2200] + "\n---------------------")
    return f"Wrote {len(content)} chars to {p}" + (f" (backup: {bak.name})" if bak else " (new file)")


def _tool_patch_file(path_str: str, old_text: str, new_text: str) -> str:
    p = _resolve_workspace_path(path_str)
    if not _is_writable_path(p):
        return f"BLOCKED: {p} is outside safe workspace roots."
    if not p.exists():
        return f"File not found: {p}"
    src = p.read_text(encoding="utf-8", errors="replace")
    if old_text in src:
        updated = src.replace(old_text, new_text, 1)
    elif old_text.replace("\n", "\r\n") in src:
        updated = src.replace(old_text.replace("\n", "\r\n"), new_text.replace("\n", "\r\n"), 1)
    else:
        return f"PATCH FAILED: old_text not found in {p}. Re-read the exact lines first."
    bak = _backup_file(p)
    p.write_text(updated, encoding="utf-8")
    diff = "".join(difflib.unified_diff(
        src.splitlines(keepends=True), updated.splitlines(keepends=True),
        fromfile=f"a/{p.name}", tofile=f"b/{p.name}", n=2,
    ))
    if diff:
        print("\n--- Ash Code Diff ---\n" + diff[:2200] + "\n---------------------")
    return f"Patched {p} successfully" + (f" (backup: {bak.name})" if bak else "")


def _tool_run_cmd(cmd: str, cwd_str: str = "") -> str:
    if not cmd.strip():
        return "Empty command."
    if _DANGEROUS_CMD_RE.search(cmd):
        return f"BLOCKED: dangerous command rejected: {cmd}"
    cwd = _resolve_workspace_path(cwd_str) if cwd_str else _WORKSPACE
    if not cwd.exists():
        cwd = _WORKSPACE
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


def _run_code_agent(task: str) -> str:
    sys_prompt = (
        "You are Ash Code, an autonomous Windows 11 coding and terminal agent (superior to Claude Code) "
        f"working for Master. Active workspace: {_WORKSPACE}\n"
        f"Python venv: C:\\Users\\krish\\AppData\\Local\\OpenJarvis\\src\\.venv\\Scripts\\python.exe\n"
        "Respond with ONLY a single valid JSON object (no prose outside JSON) using one of these actions:\n"
        '1. {"tool":"list_dir","path":"."}\n'
        '2. {"tool":"read_file","path":"rel/or/abs","start_line":1,"end_line":160}\n'
        '3. {"tool":"grep_search","pattern":"regex","path":"."}\n'
        '4. {"tool":"write_file","path":"rel/or/abs","content":"full file text"}\n'
        '5. {"tool":"patch_file","path":"rel/or/abs","old_text":"exact snippet","new_text":"replacement"}\n'
        '6. {"tool":"run_cmd","command":"powershell/python/g++/git command","cwd":""}\n'
        '7. {"tool":"done","summary":"1-3 concise spoken sentences addressing Master with exact results."}\n'
        "Rules: Inspect files before editing. After writing or editing code, run a compile/test command with run_cmd "
        "to verify it works, and fix any errors before calling done. Keep summary short and natural for speech."
    )
    messages: list[dict[str, str]] = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": task},
    ]

    print(f"\n=== Ash Code Agent Started (workspace: {_WORKSPACE}) ===")
    for step in range(1, 9):
        raw = _call_agent_llm(messages)
        action = _extract_json_obj(raw)
        if not action or "tool" not in action:
            messages.append({"role": "assistant", "content": raw[:800]})
            messages.append({"role": "user", "content": 'Invalid format. Reply ONLY with a single JSON object like {"tool":"done","summary":"..."}.'})
            continue

        tool = str(action.get("tool", "")).strip()
        if tool == "done":
            summary = str(action.get("summary") or "Task completed, Master.").strip()
            print("=== Ash Code Agent Complete ===\n")
            return summary

        print(f"[Ash Code Step {step}/8] {tool} -> { {k: (v[:60] + '...' if isinstance(v, str) and len(v) > 60 else v) for k, v in action.items() if k != 'tool'} }")
        if tool == "list_dir":
            obs = _tool_list_dir(str(action.get("path", ".")))
        elif tool == "read_file":
            obs = _tool_read_file(str(action.get("path", "")), action.get("start_line", 1), action.get("end_line", 160))
        elif tool == "grep_search":
            obs = _tool_grep(str(action.get("pattern", "")), str(action.get("path", ".")))
        elif tool == "write_file":
            obs = _tool_write_file(str(action.get("path", "")), str(action.get("content", "")))
        elif tool == "patch_file":
            obs = _tool_patch_file(str(action.get("path", "")), str(action.get("old_text", "")), str(action.get("new_text", "")))
        elif tool == "run_cmd":
            obs = _tool_run_cmd(str(action.get("command", "")), str(action.get("cwd", "")))
        else:
            obs = f"Unknown tool: {tool}"

        messages.append({"role": "assistant", "content": json.dumps(action)})
        messages.append({"role": "user", "content": f"TOOL OUTPUT:\n{obs}\nContinue or call done."})

    print("=== Ash Code Agent Reached Step Cap ===\n")
    return "Master, I reached the 8-step agent limit. Check the console output for my progress and tell me if you want me to continue."


# ---------------------------------------------------------------------------
# Unified Router Entry Point
# ---------------------------------------------------------------------------

def handle_command(command: str) -> str | None:
    global _PENDING, _WORKSPACE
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
        if low in _NO_WORDS or low.startswith("cancel"):
            _PENDING = None
            return "Cancelled, Master. Nothing was changed."

    # 2. Undo commands
    if re.search(r"\bundo\b.*\bdownloads?\b", low):
        return _undo_organize_downloads()
    if re.search(r"\bundo\b.*\b(?:last\s+edit|code\s+edit|file\s+edit|change)\b", low):
        return _undo_last_agent_edit()

    # 3. Quick Notes
    m_note = re.match(r"^(?:take\s+a\s+note|add\s+(?:to\s+)?notes?|quick\s+note|note\s+down|save\s+note)\s*[:,-]?\s+(.+)$", command.strip(), re.IGNORECASE)
    if m_note:
        note_body = m_note.group(1).strip()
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

    # 9. Quick Git Status / Diff shortcut
    if low in ("git status", "check git status", "repo status"):
        out = _tool_run_cmd("git status -sb")
        clean = "clean" if len(out.splitlines()) <= 2 else f"{len(out.splitlines()) - 2} changed item(s)"
        return f"Master, your repository status is {clean}. Full details are printed in the console."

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

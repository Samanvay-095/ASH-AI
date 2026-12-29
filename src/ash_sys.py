from __future__ import annotations

import ctypes
import datetime
import difflib
import json
import os
import re
import shutil
import subprocess
import time
import winreg
from pathlib import Path
from typing import Any

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400

_DISK_CACHE: dict[str, Any] = {"ts": 0.0, "text": "", "console": "", "spoken": ""}
_CATALOG_CACHE: dict[str, Any] = {"ts": 0.0, "items": []}

_GENERIC_WORDS = {
    "how", "much", "space", "spcae", "disk", "drive", "drives", "storage", "storge",
    "file", "files", "folder", "folders", "directory", "take", "taken", "taking",
    "used", "using", "most", "mospt", "more", "tell", "about", "what", "which",
    "where", "with", "this", "that", "from", "have", "does", "your", "right",
    "also", "game", "games", "store", "named", "called", "size", "sizes", "check",
    "show", "find", "open", "read", "laptop", "system", "distribution", "available",
    "free", "left", "memory", "running", "apps", "app", "currently", "now", "please",
    "summarize", "explain", "largest", "biggest", "heavy", "heaviest", "consume",
    "consumes", "consuming", "occupies", "occupying", "windows", "local", "installed",
}

_APP_ALIASES: dict[str, list[str]] = {
    "genshin": ["genshin impact", "genshinimpact", "hoyoplay"],
    "hoyoplay": ["hoyoplay", "genshin impact"],
    "epic": ["epic games", "epicgames"],
    "steam": ["steam"],
    "sekiro": ["sekiro"],
    "valorant": ["valorant", "riot games"],
    "vscode": ["microsoft vs code", "visual studio code", "code"],
    "vs code": ["microsoft vs code", "visual studio code"],
    "ollama": [".ollama", "ollama"],
    "openjarvis": [".openjarvis", "openjarvis"],
    "ash": ["ash-ai", ".openjarvis"],
    "huggingface": ["huggingface"],
    "chrome": ["chrome"],
}

_TEXT_EXTS = {
    ".py", ".cpp", ".c", ".h", ".hpp", ".txt", ".md", ".json", ".csv", ".log",
    ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".bat", ".ps1", ".yaml",
    ".yml", ".toml", ".ini", ".cfg", ".xml", ".sql", ".java", ".rs", ".go",
}

_PS_BLOCKED_RE = re.compile(
    r"(?i)(?:^|[\s;|&(])(?:"
    r"remove-item|rm|del|erase|rmdir|rd|move-item|mv|rename-item|ren|"
    r"copy-item|cp|new-item|ni|set-content|sc|add-content|ac|out-file|clear-content|"
    r"stop-process|kill|taskkill|stop-service|restart-service|start-process|saps|"
    r"restart-computer|stop-computer|shutdown|format-|clear-disk|set-item|sp|"
    r"set-itemproperty|new-itemproperty|remove-itemproperty|reg\.exe|reg\s+(?:add|delete)|"
    r"invoke-expression|iex|invoke-webrequest|iwr|invoke-restmethod|irm|curl|wget|"
    r"icacls|takeown|net\s+user|net\s+localgroup|bcdedit|diskpart|cipher|schtasks"
    r")(?:\b|$)|>>?|[`]",
)


def _fmt_bytes(num: int | float) -> str:
    val = float(max(0, num))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.2f} {unit}" if unit in ("GB", "TB") else f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.2f} TB"


def _fmt_spoken_bytes(num: int | float) -> str:
    val = float(max(0, num))
    for unit, spoken in (("B", "bytes"), ("KB", "KB"), ("MB", "MB"), ("GB", "GB"), ("TB", "TB")):
        if val < 1024.0 or unit == "TB":
            return f"{val:.1f} {spoken}" if unit in ("GB", "TB") else f"{val:.0f} {spoken}"
        val /= 1024.0
    return f"{val:.1f} TB"


def _get_fixed_drives() -> list[str]:
    drives: list[str] = []
    try:
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for i in range(26):
            if mask & (1 << i):
                root = f"{chr(65 + i)}:\\"
                if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:
                    drives.append(root)
    except Exception:
        pass
    return drives or ["C:\\"]


def _dir_size(path: Path, deadline: float | None = None) -> tuple[int, bool]:
    if not path.exists():
        return 0, False
    if path.is_file():
        try:
            return path.stat().st_size, False
        except OSError:
            return 0, False

    total = 0
    truncated = False
    stack = [str(path)]
    visited = 0

    while stack:
        cur = stack.pop()
        visited += 1
        if deadline and (visited & 127) == 0 and time.monotonic() > deadline:
            truncated = True
            break
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        st = entry.stat(follow_symlinks=False)
                        if getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        else:
                            total += st.st_size
                    except OSError:
                        continue
        except OSError:
            continue

    return total, truncated


def _dir_size_balanced(path: Path, per_child_budget: float = 0.30, max_total: float = 6.0) -> tuple[int, bool]:
    if not path.exists():
        return 0, False
    total = 0
    truncated = False
    overall_deadline = time.monotonic() + max_total
    try:
        with os.scandir(path) as it:
            entries = list(it)
    except OSError:
        return 0, True
    for entry in entries:
        try:
            st = entry.stat(follow_symlinks=False)
            if getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                continue
            if entry.is_dir(follow_symlinks=False):
                if time.monotonic() > overall_deadline:
                    truncated = True
                    continue
                sz, tr = _dir_size(Path(entry.path), min(overall_deadline, time.monotonic() + per_child_budget))
                total += sz
                if tr:
                    truncated = True
            else:
                total += st.st_size
        except OSError:
            continue
    return total, truncated


def get_disk_distribution(force_refresh: bool = False) -> tuple[str, str, str]:
    now = time.monotonic()
    if not force_refresh and _DISK_CACHE["text"] and (now - _DISK_CACHE["ts"]) < 300.0:
        return _DISK_CACHE["text"], _DISK_CACHE["console"], _DISK_CACHE["spoken"]

    drives = _get_fixed_drives()
    drive_lines: list[str] = []
    drive_spoken: list[str] = []
    for drv in drives:
        try:
            du = shutil.disk_usage(drv)
            pct = (du.used / du.total * 100.0) if du.total else 0.0
            drive_lines.append(
                f"{drv} Total {_fmt_bytes(du.total)} | Used {_fmt_bytes(du.used)} ({pct:.1f}%) | Free {_fmt_bytes(du.free)}"
            )
            drive_spoken.append(
                f"Drive {drv[0]} has {_fmt_spoken_bytes(du.free)} free out of {_fmt_spoken_bytes(du.total)} ({pct:.0f}% used)"
            )
        except OSError:
            continue

    home = Path.home()
    scan_targets: list[tuple[str, Path, float]] = [
        ("Program Files", Path("C:\\Program Files"), 1.6),
        ("Program Files (x86)", Path("C:\\Program Files (x86)"), 1.4),
        ("ProgramData", Path("C:\\ProgramData"), 1.0),
        (f"Users\\{home.name}\\AppData", home / "AppData", 1.8),
        ("Downloads", home / "Downloads", 0.8),
        ("Desktop", home / "Desktop", 0.6),
        ("OneDrive", home / "OneDrive", 1.0),
        ("Documents", home / "Documents", 0.6),
        ("Videos", home / "Videos", 0.5),
        ("Ollama Models (.ollama)", home / ".ollama", 0.5),
        ("AI Cache (.cache)", home / ".cache", 0.6),
        ("ASH-AI Repo", home / "ASH-AI", 0.4),
    ]

    balanced_labels = {"Program Files", "Program Files (x86)", "ProgramData", f"Users\\{home.name}\\AppData"}
    top_buckets: list[tuple[str, int, bool]] = []
    measured_c_total = 0
    for label, p, budget in scan_targets:
        if p.exists():
            if label in balanced_labels:
                sz, trunc = _dir_size_balanced(p, per_child_budget=0.30, max_total=6.0)
            else:
                sz, trunc = _dir_size(p, time.monotonic() + budget)
            measured_c_total += sz
            if sz > 50 * 1024 * 1024:
                top_buckets.append((label, sz, trunc))

    try:
        c_used = shutil.disk_usage("C:\\").used
        other_sys = max(0, c_used - measured_c_total)
        if other_sys > 1024 ** 3:
            top_buckets.append(("Windows OS and System Files", other_sys, True))
    except OSError:
        pass

    top_buckets.sort(key=lambda x: x[1], reverse=True)

    extra_roots = [
        Path("C:\\Program Files"),
        Path("C:\\Program Files (x86)"),
        Path("C:\\Program Files\\Epic Games"),
        Path("C:\\Program Files\\HoYoPlay\\games"),
        Path("C:\\Program Files (x86)\\Steam\\steamapps\\common"),
        Path("C:\\Games"),
        Path("C:\\XboxGames"),
        Path("C:\\Riot Games"),
    ]
    for drv in drives:
        if drv.upper() != "C:\\":
            extra_roots.append(Path(drv))

    app_buckets: list[tuple[str, int, bool, str]] = []
    seen_paths: set[str] = set()
    sub_deadline = time.monotonic() + 4.5
    for root in extra_roots:
        if not root.exists() or time.monotonic() > sub_deadline:
            continue
        try:
            with os.scandir(root) as it:
                for entry in it:
                    if time.monotonic() > sub_deadline:
                        break
                    try:
                        if not entry.is_dir(follow_symlinks=False):
                            continue
                        low_n = entry.name.lower()
                        if low_n in ("$recycle.bin", "system volume information", "windowsapps", "common files"):
                            continue
                        ep = Path(entry.path)
                        key = str(ep).lower()
                        if key in seen_paths:
                            continue
                        seen_paths.add(key)
                        sz, trunc = _dir_size(ep, min(sub_deadline, time.monotonic() + 0.55))
                        if sz >= 300 * 1024 * 1024:
                            app_buckets.append((entry.name, sz, trunc, str(ep)))
                    except OSError:
                        continue
        except OSError:
            continue

    try:
        with os.scandir(home) as it:
            for entry in it:
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                    if entry.name.lower() in ("appdata", "onedrive", "downloads", "desktop", "documents", "videos"):
                        continue
                    ep = Path(entry.path)
                    key = str(ep).lower()
                    if key in seen_paths:
                        continue
                    seen_paths.add(key)
                    sz, trunc = _dir_size(ep, time.monotonic() + 0.4)
                    if sz >= 300 * 1024 * 1024:
                        app_buckets.append((entry.name, sz, trunc, str(ep)))
                except OSError:
                    continue
    except OSError:
        pass

    app_buckets.sort(key=lambda x: x[1], reverse=True)

    ctx_lines = ["DRIVES:"] + drive_lines
    ctx_lines.append("\nSTORAGE DISTRIBUTION (TOP BUCKETS):")
    for lbl, sz, trunc in top_buckets[:10]:
        ctx_lines.append(f"- {lbl}: {'~' if trunc else ''}{_fmt_bytes(sz)}")

    if app_buckets:
        ctx_lines.append("\nLARGEST INDIVIDUAL APPS / GAMES / FOLDERS:")
        for name, sz, trunc, pstr in app_buckets[:10]:
            ctx_lines.append(f"- {name}: {'~' if trunc else ''}{_fmt_bytes(sz)} ({pstr})")

    summary = "\n".join(ctx_lines)
    console = "\n--- Live Disk & Storage Report ---\n" + summary + "\n----------------------------------"

    # Exact spoken summary (zero LLM hallucination)
    bucket_parts = [f"{lbl} at {_fmt_spoken_bytes(sz)}" for lbl, sz, _ in top_buckets[:4]]
    top_app_note = ""
    if app_buckets:
        # Prefer the most specific subfolder if top two share the exact same size (e.g., Epic Games -> GenshinImpact)
        top_app = app_buckets[0]
        if len(app_buckets) > 1 and app_buckets[1][3].lower().startswith(top_app[3].lower() + "\\"):
            top_app = app_buckets[1]
        top_app_note = f" Your largest single app folder is {top_app[0]} at {_fmt_spoken_bytes(top_app[1])}."
    spoken = (
        f"Master, {'; '.join(drive_spoken)}. "
        f"The main storage buckets are {', '.join(bucket_parts)}.{top_app_note}"
    )

    _DISK_CACHE.update({"ts": time.monotonic(), "text": summary, "console": console, "spoken": spoken})
    return summary, console, spoken


def _build_app_catalog() -> list[dict[str, Any]]:
    now = time.monotonic()
    if _CATALOG_CACHE["items"] and (now - _CATALOG_CACHE["ts"]) < 300.0:
        return _CATALOG_CACHE["items"]

    items: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def _add(name: str, path: str = "", reg_kb: int = 0) -> None:
        clean = name.strip()
        if not clean:
            return
        key = (clean.lower(), path.lower())
        if key in seen:
            return
        seen.add(key)
        items.append({"name": clean, "path": path, "reg_kb": reg_kb})

    reg_locs = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, sub in reg_locs:
        try:
            with winreg.OpenKey(hive, sub) as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    try:
                        sk_name = winreg.EnumKey(k, i)
                        with winreg.OpenKey(k, sk_name) as sk:
                            try:
                                dname = str(winreg.QueryValueEx(sk, "DisplayName")[0]).strip()
                            except OSError:
                                continue
                            iloc = ""
                            try:
                                iloc = str(winreg.QueryValueEx(sk, "InstallLocation")[0]).strip().strip('"')
                            except OSError:
                                pass
                            est_kb = 0
                            try:
                                est_kb = int(winreg.QueryValueEx(sk, "EstimatedSize")[0])
                            except (OSError, ValueError, TypeError):
                                pass
                            _add(dname, iloc, est_kb)
                    except OSError:
                        continue
        except OSError:
            continue

    home = Path.home()
    roots: list[Path] = [
        home,
        home / "Desktop",
        home / "OneDrive" / "Desktop",
        home / "Documents",
        home / "OneDrive" / "Documents",
        home / "Downloads",
        home / "AppData" / "Local",
        home / "AppData" / "Local" / "Programs",
        home / "AppData" / "Roaming",
    ]
    for drv in _get_fixed_drives():
        d = Path(drv)
        roots.extend([
            d,
            d / "Program Files",
            d / "Program Files (x86)",
            d / "ProgramData",
            d / "Program Files" / "Epic Games",
            d / "Program Files" / "HoYoPlay",
            d / "Program Files" / "HoYoPlay" / "games",
            d / "Program Files (x86)" / "Epic Games",
            d / "Program Files (x86)" / "Steam" / "steamapps" / "common",
            d / "SteamLibrary" / "steamapps" / "common",
            d / "Games",
            d / "Epic Games",
            d / "HoYoPlay" / "games",
            d / "Riot Games",
            d / "XboxGames",
        ])

    for root in roots:
        if not root.exists():
            continue
        try:
            with os.scandir(root) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            _add(entry.name, entry.path, 0)
                    except OSError:
                        continue
        except OSError:
            continue

    _CATALOG_CACHE.update({"ts": now, "items": items})
    return items


def inspect_named_targets(command: str) -> tuple[str, str, str] | None:
    catalog = _build_app_catalog()
    words = re.findall(r"[a-z0-9][a-z0-9._+-]*", command.lower())
    if not words:
        return None

    phrases: list[str] = []
    for n in (3, 2, 1):
        for i in range(len(words) - n + 1):
            chunk = words[i : i + n]
            if n == 1 and (chunk[0] in _GENERIC_WORDS or len(chunk[0]) < 3):
                continue
            if all(w in _GENERIC_WORDS for w in chunk):
                continue
            phrase = " ".join(chunk)
            if phrase not in phrases:
                phrases.append(phrase)

    low_cmd = command.lower()
    for alias, targets in _APP_ALIASES.items():
        if alias in low_cmd:
            for t in targets:
                if t not in phrases:
                    phrases.insert(0, t)

    matches: list[tuple[float, dict[str, Any]]] = []
    for item in catalog:
        iname = item["name"].lower()
        clean_iname = re.sub(r"[^a-z0-9 ]+", " ", iname).strip()
        if not clean_iname or len(clean_iname) < 3:
            continue
        best = 0.0
        for ph in phrases:
            if ph == clean_iname:
                best = max(best, 1.0)
                break
            if len(ph) >= 5 and ph in clean_iname:
                best = max(best, 0.93)
            elif len(clean_iname) >= 5 and clean_iname in ph:
                best = max(best, 0.90)
            elif len(ph) >= 5 and abs(len(ph) - len(clean_iname)) <= 4:
                r = difflib.SequenceMatcher(None, ph, clean_iname).ratio()
                if r >= 0.82:
                    best = max(best, r)
        if best >= 0.82:
            matches.append((best, item))

    if not matches:
        return None

    matches.sort(key=lambda x: (x[0], 1 if x[1]["path"] else 0, x[1]["reg_kb"]), reverse=True)

    picked: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    seen_names: set[str] = set()
    for _, item in matches:
        p = item["path"].strip()
        p_norm = p.lower()
        n_norm = item["name"].lower()
        if p_norm and p_norm in seen_paths:
            continue
        if not p_norm and n_norm in seen_names:
            continue
        if p_norm:
            seen_paths.add(p_norm)
        seen_names.add(n_norm)
        picked.append(item)
        if len(picked) >= 8:
            break

    lines: list[str] = ["MATCHED APPS / GAMES / FOLDERS ON THIS LAPTOP:"]
    measured: list[dict[str, Any]] = []
    for item in picked:
        pstr = item["path"]
        if pstr and Path(pstr).exists():
            sz, trunc = _dir_size(Path(pstr), time.monotonic() + 2.5)
            lines.append(f"- {item['name']}: {'~' if trunc else ''}{_fmt_bytes(sz)} | Path: {pstr}")
            measured.append({"name": item["name"], "size": sz, "path": pstr})
        elif item["reg_kb"] > 0:
            sz = item["reg_kb"] * 1024
            lines.append(f"- {item['name']}: ~{_fmt_bytes(sz)} (Windows Uninstall Registry)")
            measured.append({"name": item["name"], "size": sz, "path": ""})

    if not measured:
        return None

    # Build a clean spoken summary that detects parent/child folder nesting (e.g., Epic Games -> GenshinImpact)
    measured.sort(key=lambda x: x["size"], reverse=True)
    spoken_parts: list[str] = []
    used_idx: set[int] = set()
    for i, item in enumerate(measured):
        if i in used_idx or item["size"] < 5 * 1024 * 1024:
            continue
        p_low = item["path"].lower()
        child_match = None
        if p_low:
            for j, other in enumerate(measured):
                if j != i and j not in used_idx and other["path"].lower().startswith(p_low + "\\"):
                    child_match = (j, other)
                    break
        if child_match:
            j, child = child_match
            used_idx.add(i)
            used_idx.add(j)
            spoken_parts.append(
                f"{child['name']} takes {_fmt_spoken_bytes(child['size'])} inside {item['name']}, "
                f"which totals {_fmt_spoken_bytes(item['size'])}"
            )
        else:
            used_idx.add(i)
            loc = " in AppData" if "\\appdata\\" in p_low else ""
            spoken_parts.append(f"{item['name']}{loc} takes {_fmt_spoken_bytes(item['size'])}")
        if len(spoken_parts) >= 3:
            break

    summary = "\n".join(lines)
    console = "\n--- Live App & Folder Size Lookup ---\n" + summary + "\n-------------------------------------"
    spoken = "Master, " + "; ".join(spoken_parts) + "." if spoken_parts else "Master, the matched folders are empty or under 5 MB."
    return summary, console, spoken


def find_files(query: str, max_results: int = 10) -> tuple[str, str, str]:
    tokens = [w for w in re.findall(r"[a-z0-9._-]+", query.lower()) if w not in _GENERIC_WORDS and len(w) >= 2]
    if not tokens:
        return "No search keywords detected.", "", "Master, tell me the filename or keyword you want me to search for."

    home = Path.home()
    roots = [
        home / "Desktop",
        home / "OneDrive" / "Desktop",
        home / "Documents",
        home / "OneDrive" / "Documents",
        home / "Downloads",
        home / "ASH-AI",
        home / ".openjarvis",
    ]
    for drv in _get_fixed_drives():
        if drv.upper() != "C:\\":
            roots.append(Path(drv))

    skip_dirs = {"node_modules", ".git", ".venv", "__pycache__", "$recycle.bin", "system volume information", "windows"}
    hits: list[tuple[int, float, str, int]] = []
    deadline = time.monotonic() + 4.0

    for root in roots:
        if not root.exists() or time.monotonic() > deadline:
            continue
        stack = [(str(root), 0)]
        while stack and time.monotonic() <= deadline:
            cur, depth = stack.pop()
            if depth > 4:
                continue
            try:
                with os.scandir(cur) as it:
                    for entry in it:
                        try:
                            ename = entry.name.lower()
                            if entry.is_dir(follow_symlinks=False):
                                if ename not in skip_dirs:
                                    stack.append((entry.path, depth + 1))
                            score = sum(1 for t in tokens if t in ename)
                            if score > 0:
                                st = entry.stat(follow_symlinks=False)
                                hits.append((score, st.st_mtime, entry.path, st.st_size))
                        except OSError:
                            continue
            except OSError:
                continue

    hits.sort(key=lambda x: (x[0], x[1]), reverse=True)
    if not hits:
        msg = f"No files or folders matched: {' '.join(tokens)}"
        return msg, f"\n--- File Search ---\n{msg}\n-------------------", f"Master, I could not find any files matching {' '.join(tokens)}."

    lines = [f"FILE SEARCH RESULTS FOR '{' '.join(tokens)}':"]
    top_names: list[str] = []
    for _, mtime, pstr, sz in hits[:max_results]:
        dt = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
        lines.append(f"- {pstr} ({_fmt_bytes(sz)}, modified {dt})")
        if len(top_names) < 3:
            p = Path(pstr)
            top_names.append(f"{p.name} in {p.parent.name}")

    summary = "\n".join(lines)
    spoken = f"Master, I found {len(hits)} match{'es' if len(hits) != 1 else ''}, starting with {', '.join(top_names)}. Full paths are printed in your console."
    return summary, "\n--- Live File Search ---\n" + summary + "\n------------------------", spoken


def get_recent_downloads(limit: int = 8) -> tuple[str, str, str]:
    dl = Path.home() / "Downloads"
    if not dl.exists():
        return "Downloads folder not found.", "", "Master, I could not find your Downloads folder."
    entries: list[tuple[float, str, int]] = []
    try:
        with os.scandir(dl) as it:
            for e in it:
                try:
                    st = e.stat(follow_symlinks=False)
                    entries.append((st.st_mtime, e.name, st.st_size))
                except OSError:
                    continue
    except OSError:
        pass
    entries.sort(key=lambda x: x[0], reverse=True)
    if not entries:
        return "Downloads folder is empty.", "", "Master, your Downloads folder is empty."
    lines = ["RECENT FILES IN DOWNLOADS:"]
    top_spoken: list[str] = []
    for mtime, name, sz in entries[:limit]:
        dt = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
        lines.append(f"- {name} ({_fmt_bytes(sz)}, {dt})")
        if len(top_spoken) < 3:
            top_spoken.append(f"{name} at {_fmt_spoken_bytes(sz)}")
    summary = "\n".join(lines)
    spoken = f"Master, your most recent downloads are {', '.join(top_spoken)}."
    return summary, "\n--- Recent Downloads ---\n" + summary + "\n------------------------", spoken


def read_file_snippet(command: str) -> tuple[str, str] | None:
    m_path = re.search(r"([A-Za-z]:\\[^\s\"']+)", command)
    target: Path | None = Path(m_path.group(1)) if m_path else None
    fname = ""

    if target is None or not target.exists():
        m_file = re.search(r"\b([A-Za-z0-9_.-]+\.[A-Za-z0-9]{1,5})\b", command)
        if not m_file:
            return None
        fname = m_file.group(1).lower()
        search_roots = [
            Path.home() / "ASH-AI",
            Path.home() / ".openjarvis",
            Path.home() / "Desktop",
            Path.home() / "OneDrive" / "Desktop",
            Path.home() / "Documents",
            Path.home() / "Downloads",
        ]
        skip_parts = {"backups", ".venv", "__pycache__", ".git", "node_modules"}
        for root in search_roots:
            if not root.exists():
                continue
            for p in root.rglob(fname):
                if p.is_file() and not any(part.lower() in skip_parts for part in p.parts):
                    target = p
                    break
            if target:
                break

    if not target or not target.is_file():
        return None
    if target.suffix.lower() not in _TEXT_EXTS:
        return f"Found {target} ({_fmt_bytes(target.stat().st_size)}), binary file (cannot read raw text).", ""

    try:
        full_text = target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"Could not read {target}: {exc}", ""

    if len(full_text) <= 7500:
        content = full_text
    else:
        lines = full_text.splitlines()
        q_tokens = [
            w for w in re.findall(r"[a-z0-9_]+", command.lower())
            if len(w) >= 3 and w not in _GENERIC_WORDS and w not in fname
        ]
        matched_idx: set[int] = set()
        if q_tokens:
            for i, ln in enumerate(lines):
                low_ln = ln.lower()
                if any(tok in low_ln for tok in q_tokens):
                    for j in range(max(0, i - 4), min(len(lines), i + 5)):
                        matched_idx.add(j)

        parts = [f"[File Head]\n" + full_text[:2000]]
        if matched_idx:
            hit_lines = [f"L{i+1}: {lines[i]}" for i in sorted(matched_idx)]
            parts.append("[Keyword-Matched Sections]\n" + "\n".join(hit_lines)[:5000])
        else:
            parts.append("[File Tail]\n" + full_text[-3500:])
        content = "\n\n".join(parts)

    summary = f"FILE CONTENT ({target}, {_fmt_bytes(target.stat().st_size)}):\n{content}"
    console = f"\n[Read File: {target} ({len(content)} of {len(full_text)} chars loaded into Ash context)]"
    return summary, console



def get_system_health() -> tuple[str, str, str]:
    lines: list[str] = ["LIVE SYSTEM HEALTH & TOP PROCESSES:"]
    ram_spoken = ""
    gpu_spoken = ""
    proc_spoken: list[str] = []

    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        mem = MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            tot = mem.ullTotalPhys / (1024 ** 3)
            used = (mem.ullTotalPhys - mem.ullAvailPhys) / (1024 ** 3)
            lines.append(f"- RAM: {used:.1f} / {tot:.1f} GB ({mem.dwMemoryLoad}% used)")
            ram_spoken = f"RAM is at {used:.1f} of {tot:.1f} GB ({mem.dwMemoryLoad}% used)"
    except Exception:
        pass

    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, creationflags=0x08000000,
        ).stdout.strip()
        if out:
            p = [x.strip() for x in out.splitlines()[0].split(",")]
            if len(p) >= 5:
                v_u, v_t = float(p[3]) / 1024.0, float(p[4]) / 1024.0
                lines.append(f"- GPU ({p[0]}): {p[1]}°C | {p[2]}% load | VRAM {v_u:.1f}/{v_t:.1f} GB")
                gpu_spoken = f"your RTX 4060 is at {p[1]} degrees with {v_u:.1f} of {v_t:.1f} GB VRAM used"
    except Exception:
        pass

    try:
        ps = (
            "Get-Process | Group-Object ProcessName | "
            "ForEach-Object { [PSCustomObject]@{Name=$_.Name; MB=[math]::Round((($_.Group | Measure-Object WorkingSet64 -Sum).Sum / 1MB),1); Count=$_.Count} } | "
            "Sort-Object MB -Descending | Select-Object -First 8 | ConvertTo-Json -Compress"
        )
        raw = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=6, creationflags=0x08000000,
        ).stdout.strip()
        if raw:
            procs = json.loads(raw)
            if isinstance(procs, dict):
                procs = [procs]
            lines.append("TOP RAM-USING APPS:")
            for pr in procs:
                mb = float(pr["MB"])
                lines.append(f"- {pr['Name']}: {mb:.1f} MB ({pr['Count']} proc)")
                if len(proc_spoken) < 4:
                    sz_str = f"{mb / 1024.0:.1f} GB" if mb >= 1024 else f"{mb:.0f} MB"
                    proc_spoken.append(f"{pr['Name']} at {sz_str}")
    except Exception:
        pass

    summary = "\n".join(lines)
    parts = [p for p in (ram_spoken, gpu_spoken) if p]
    head = "Master, " + " and ".join(parts) + "." if parts else "Master, here is your live system health."
    tail = f" Top memory users right now are {', '.join(proc_spoken)}." if proc_spoken else ""
    return summary, "\n--- Live System Health ---\n" + summary + "\n--------------------------", head + tail


def run_safe_ps_diagnostic(ps_cmd: str) -> tuple[bool, str]:
    cmd = (ps_cmd or "").strip()
    if not cmd or "\n" in cmd or len(cmd) > 350:
        return False, "Blocked: command must be a concise single-line read-only query."
    if _PS_BLOCKED_RE.search(cmd):
        return False, "Blocked: command contains modifying or unsafe PowerShell operations."
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
            capture_output=True, text=True, timeout=10, creationflags=0x08000000,
        )
        out = (res.stdout or res.stderr or "").strip()
        return True, out[:3200] if out else "(no output)"
    except Exception as exc:
        return False, f"Diagnostic failed: {exc}"


def _try_open_folder(command: str) -> dict[str, str] | None:
    low = command.lower().strip(" .!?")
    folder_map = {
        "downloads": Path.home() / "Downloads",
        "desktop": Path.home() / "OneDrive" / "Desktop" if (Path.home() / "OneDrive" / "Desktop").exists() else Path.home() / "Desktop",
        "documents": Path.home() / "Documents",
        "ash folder": Path.home() / "ASH-AI",
        "ash repo": Path.home() / "ASH-AI",
        "openjarvis": Path.home() / ".openjarvis",
    }
    if re.search(r"\b(?:open|show)\b.*?\b(?:folder|directory|explorer|downloads|desktop|documents)\b", low):
        for k, p in folder_map.items():
            if k in low and p.exists():
                try:
                    os.startfile(str(p))
                    return {"direct_reply": f"Opened your {k} folder in File Explorer, Master."}
                except OSError:
                    pass
    return None


def _norm_lookup_name(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _name_match_score(target_norm: str, candidate_norm: str) -> float:
    if not target_norm or not candidate_norm:
        return 0.0
    if target_norm == candidate_norm:
        return 1.0
    if len(target_norm) >= 4 and target_norm in candidate_norm:
        return 0.92
    if len(candidate_norm) >= 4 and candidate_norm in target_norm:
        return 0.88
    if len(target_norm) >= 4 and abs(len(target_norm) - len(candidate_norm)) <= 6:
        ratio = difflib.SequenceMatcher(None, target_norm, candidate_norm).ratio()
        if ratio >= 0.80:
            return ratio
    return 0.0


def parse_steam_library_dirs(steam_roots: list[Path] | None = None) -> list[Path]:
    """Read-only Steam library discovery via steamapps/libraryfolders.vdf."""
    if steam_roots is None:
        candidates = [
            Path(r"C:\Program Files (x86)\Steam"),
            Path(r"C:\Program Files\Steam"),
        ]
        for drv in _get_fixed_drives():
            candidates.append(Path(drv) / "SteamLibrary")
            candidates.append(Path(drv) / "Steam")
    else:
        candidates = list(steam_roots)

    steamapps_dirs: list[Path] = []
    seen: set[str] = set()

    def _add_sa(sa: Path) -> None:
        key = str(sa).lower().rstrip("\\/")
        if key in seen:
            return
        try:
            if sa.is_dir():
                seen.add(key)
                steamapps_dirs.append(sa)
        except OSError:
            return

    for root in candidates:
        sa = root if root.name.lower() == "steamapps" else (root / "steamapps")
        _add_sa(sa)
        vdf = sa / "libraryfolders.vdf"
        try:
            if vdf.is_file():
                txt = vdf.read_text(encoding="utf-8-sig", errors="replace")
                for raw_p in re.findall(r'"path"\s+"([^"]+)"', txt, re.I):
                    lib = Path(raw_p.replace("\\\\", "\\"))
                    _add_sa(lib / "steamapps")
        except OSError:
            continue
    return steamapps_dirs


def _extract_size_target(command: str) -> str | None:
    raw = re.sub(r"\s+", " ", str(command or "").strip()).strip(" .?!,")
    patterns = (
        r"\b(?:folder|game|app)\s+size\s+(?:of|for)\s+(.+)$",
        r"\bsize\s+of\s+(.+)$",
        r"\bhow\s+big\s+is\s+(.+)$",
        r"\bhow\s+much\s+space\s+(?:does|is)\s+(.+?)\s+(?:take|taking|using|use)\b",
        r"^(?:(?:what(?:'s|\s+is)|tell\s+me|check|show(?:\s+me)?|get)\s+)?(?:the\s+)?(?:current\s+|total\s+)?(.+?)\s+(?:(?:folder|game|app)\s+)?size(?:\s+(?:in|on)\s+(?:my\s+)?(?:pc|laptop|computer|disk|drive|steam))?(?:\s+right\s+now)?$",
    )
    target = ""
    for pat in patterns:
        m = re.search(pat, raw, re.I)
        if m:
            target = m.group(1).strip(" .?!,'\"")
            break
    if not target:
        return None
    for _ in range(3):
        target = re.sub(
            r"^(?:the|my|a|an|current|total|game|folder|app)\s+",
            "",
            target,
            flags=re.I,
        ).strip(" .?!,'\"")
    for _ in range(3):
        target = re.sub(
            r"\s+(?:take|taking(?:\s+up)?|use|using|(?:in|on)\s+(?:my\s+)?(?:pc|laptop|disk|drive|computer)|"
            r"in\s+steam|right\s+now|please|folder|game|app)\s*$",
            "",
            target,
            flags=re.I,
        ).strip(" .?!,'\"")
    low_t = target.lower()
    if not low_t or re.fullmatch(
        r"(?:disk|disks|drive|drives|[a-z](?:\s*:|\s+drive)?|storage|my\s+pc|pc|laptop|"
        r"hard\s+drive|ssd|hdd|space|free\s+space|available\s+space|it|this|that|"
        r"font|screen|window|paper|shoe|shirt|team|sample|batch|array|matrix|page|text|image|video|screen)",
        low_t,
    ):
        return None
    return target


def find_game_or_folder_size(
    target: str,
    steam_roots: list[Path] | None = None,
    game_roots: list[Path] | None = None,
    user_roots: list[Path] | None = None,
) -> tuple[str, str, str] | None:
    """Strictly read-only size lookup across Steam libraries, game folders, and user folders."""
    t_norm = _norm_lookup_name(target)
    if not t_norm:
        return None

    if game_roots is None:
        g_roots: list[Path] = [
            Path(r"C:\Games"),
            Path(r"C:\XboxGames"),
            Path(r"C:\Riot Games"),
            Path(r"C:\Program Files\Epic Games"),
            Path(r"C:\Program Files\HoYoPlay\games"),
            Path(r"C:\Program Files (x86)\Steam\steamapps\common"),
        ]
        for drv in _get_fixed_drives():
            if drv.upper() != "C:\\":
                for sub in ("Games", "XboxGames", "Riot Games", "Epic Games", r"HoYoPlay\games"):
                    g_roots.append(Path(drv) / sub)
    else:
        g_roots = list(game_roots)

    if user_roots is None:
        home = Path.home()
        u_roots: list[Path] = [home / n for n in ("Downloads", "Desktop", "Documents", "Videos", "Music", "Pictures")]
    else:
        u_roots = list(user_roots)

    candidates: list[tuple[float, str, Path | None, int, str]] = []
    seen_paths: set[str] = set()

    def _add_candidate(score: float, label: str, path: Path | None, fallback_bytes: int, source: str) -> None:
        if score < 0.80:
            return
        if path is not None:
            key = str(path).lower().rstrip("\\/")
            if key in seen_paths:
                return
            seen_paths.add(key)
        candidates.append((score, label, path, fallback_bytes, source))

    # 1. Steam libraries (.acf manifests + steamapps/common subdirs)
    for sa in parse_steam_library_dirs(steam_roots):
        try:
            for acf in sa.glob("appmanifest_*.acf"):
                try:
                    txt = acf.read_text(encoding="utf-8-sig", errors="replace")
                except OSError:
                    continue
                m_name = re.search(r'"name"\s+"([^"]+)"', txt, re.I)
                m_dir = re.search(r'"installdir"\s+"([^"]+)"', txt, re.I)
                m_sz = re.search(r'"SizeOnDisk"\s+"(\d+)"', txt, re.I)
                g_name = m_name.group(1).strip() if m_name else ""
                inst_dir = m_dir.group(1).strip() if m_dir else ""
                acf_bytes = int(m_sz.group(1)) if m_sz else 0
                score = max(_name_match_score(t_norm, _norm_lookup_name(g_name)), _name_match_score(t_norm, _norm_lookup_name(inst_dir)))
                if score >= 0.80:
                    game_path = (sa / "common" / inst_dir) if inst_dir else None
                    if game_path is not None and (not game_path.exists() or game_path.is_symlink()):
                        game_path = None
                    _add_candidate(score, g_name or inst_dir, game_path, acf_bytes, "Steam")
        except OSError:
            pass
        common_dir = sa / "common"
        try:
            if common_dir.is_dir():
                with os.scandir(common_dir) as it:
                    for entry in it:
                        try:
                            if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                                continue
                            sc = _name_match_score(t_norm, _norm_lookup_name(entry.name))
                            if sc >= 0.80:
                                _add_candidate(sc, entry.name, Path(entry.path), 0, "Steam")
                        except OSError:
                            continue
        except OSError:
            continue

    # 2. Normal game folders (direct child folders only, read-only)
    for groot in g_roots:
        try:
            if not groot.is_dir() or groot.is_symlink():
                continue
            with os.scandir(groot) as it:
                for entry in it:
                    try:
                        if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                            continue
                        sc = _name_match_score(t_norm, _norm_lookup_name(entry.name))
                        if sc >= 0.80:
                            _add_candidate(sc, entry.name, Path(entry.path), 0, str(groot.name))
                    except OSError:
                        continue
        except OSError:
            continue

    # 3. Normal user folders (exact folder match or direct child folder, read-only)
    for uroot in u_roots:
        try:
            if not uroot.is_dir() or uroot.is_symlink():
                continue
            sc_self = _name_match_score(t_norm, _norm_lookup_name(uroot.name))
            if sc_self >= 0.80:
                _add_candidate(sc_self, uroot.name, uroot, 0, "User folder")
            with os.scandir(uroot) as it:
                for entry in it:
                    try:
                        if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                            continue
                        sc = _name_match_score(t_norm, _norm_lookup_name(entry.name))
                        if sc >= 0.80:
                            _add_candidate(sc, entry.name, Path(entry.path), 0, uroot.name)
                    except OSError:
                        continue
        except OSError:
            continue

    if not candidates:
        return None

    candidates.sort(key=lambda c: (c[0], 1 if c[2] is not None else 0, c[3]), reverse=True)
    _, label, path, fallback_bytes, source = candidates[0]
    if path is not None:
        sz, trunc = _dir_size(path, time.monotonic() + 2.5)
        if trunc and fallback_bytes > sz:
            sz, trunc = fallback_bytes, False
        size_txt = f"{'~' if trunc else ''}{_fmt_bytes(sz)}"
        spoken_sz = _fmt_spoken_bytes(sz)
        line = f"- {label} ({source}): {size_txt} | Path: {path}"
    else:
        size_txt = f"~{_fmt_bytes(fallback_bytes)} (Steam manifest)"
        spoken_sz = _fmt_spoken_bytes(fallback_bytes)
        line = f"- {label} ({source}): {size_txt}"

    summary = "GAME / FOLDER SIZE LOOKUP (READ-ONLY):\n" + line
    console = "\n--- Live Game / Folder Size Lookup ---\n" + line + "\n--------------------------------------"
    spoken = f"Master, {label} ({source}) takes {spoken_sz}."
    return summary, console, spoken


def handle_laptop_query(command: str) -> dict[str, str] | None:
    low = command.lower()

    if re.search(r"\b(?:time|space)\s+complexity\b", low):
        return None

    opened = _try_open_folder(command)
    if opened:
        return opened

    contexts: list[str] = []
    consoles: list[str] = []
    spoken_parts: list[str] = []
    needs_llm = False

    wants_read = bool(re.search(r"\b(?:read|summarize|inspect|explain|check)\b.*?\b[a-z0-9_-]+\.[a-z0-9]{1,5}\b", low))
    explicit_size_target = _extract_size_target(command)
    wants_app_size = bool(
        explicit_size_target
        or re.search(
            r"\b(?:how\s+much\s+space|how\s+muc\w*\s+sp\w*|how\s+big|size\s+of|space\s+does|has\s+taken|taking\s+up)\b",
            low,
        )
    )
    wants_general_disk = bool(re.search(
        r"\b(?:disk|drive|storage|storge|available\s+space|free\s+space|distribution|"
        r"most\s+of\s+the\s+space|mospt\s+of\s+the\s+space|largest\s+(?:app|apps|file|files|folder|folders)|"
        r"biggest\s+(?:app|apps|file|files|folder|folders)|taking\s+(?:up\s+)?the\s+most\s+space|"
        r"taken\s+the\s+most\s+space)\b",
        low,
    ))
    wants_downloads = bool(re.search(r"\b(?:recent|latest|last)\b.*?\bdownloads?\b|\bin\s+my\s+downloads?\b", low))
    wants_find = bool(re.search(r"\b(?:find|locate|search\s+(?:for|my\s+laptop\s+for)|where\s+is)\b.*?\b(?:file|folder|pdf|code|script|poster|document|project)\b", low))
    wants_health = bool(re.search(
        r"\b(?:eating\s+my\s+ram|using\s+(?:my\s+)?(?:ram|memory|cpu|gpu)|top\s+processes|running\s+apps|system\s+health|ram\s+usage|vram\s+usage|gpu\s+temp)\b",
        low,
    ))
    wants_net = bool(re.search(r"\b(?:my\s+ip|ip\s+address|wifi\s+name|wi-fi|network\s+status|startup\s+apps|windows\s+version)\b", low))

    if wants_read:
        rf = read_file_snippet(command)
        if rf:
            contexts.append(rf[0])
            if rf[1]:
                consoles.append(rf[1])
            needs_llm = True

    matched_named = False
    if wants_app_size:
        if explicit_size_target:
            res_gf = find_game_or_folder_size(explicit_size_target)
            if res_gf:
                contexts.append(res_gf[0])
                consoles.append(res_gf[1])
                spoken_parts.append(res_gf[2])
                matched_named = True
        if not matched_named:
            res = inspect_named_targets(command)
            if res:
                contexts.append(res[0])
                consoles.append(res[1])
                spoken_parts.append(res[2])
                matched_named = True
        if not matched_named and explicit_size_target and not wants_general_disk:
            nf_msg = (
                f"Master, I couldn't find a game or folder matching '{explicit_size_target}' "
                "in your Steam libraries or normal game folders."
            )
            contexts.append(f"GAME / FOLDER SIZE LOOKUP: NOT FOUND ({explicit_size_target})")
            consoles.append(
                f"\n--- Live Game / Folder Size Lookup ---\nNot found: {explicit_size_target}\n--------------------------------------"
            )
            spoken_parts.append(nf_msg)
            matched_named = True

    if wants_general_disk or (wants_app_size and not matched_named):
        d_ctx, d_con, d_spk = get_disk_distribution()
        contexts.append(d_ctx)
        consoles.append(d_con)
        spoken_parts.append(d_spk)

    if wants_downloads:
        dl_ctx, dl_con, dl_spk = get_recent_downloads()
        contexts.append(dl_ctx)
        consoles.append(dl_con)
        spoken_parts.append(dl_spk)

    if wants_find:
        f_ctx, f_con, f_spk = find_files(command)
        contexts.append(f_ctx)
        consoles.append(f_con)
        spoken_parts.append(f_spk)

    if wants_health:
        h_ctx, h_con, h_spk = get_system_health()
        contexts.append(h_ctx)
        consoles.append(h_con)
        spoken_parts.append(h_spk)

    if wants_net:
        if "startup" in low:
            ok, out = run_safe_ps_diagnostic("Get-CimInstance Win32_StartupCommand | Select-Object Name, Command | Format-Table -AutoSize | Out-String")
            lbl = "STARTUP APPS"
        elif "windows version" in low:
            ok, out = run_safe_ps_diagnostic("Get-ComputerInfo | Select-Object OsName, OsVersion, OsBuildNumber | Format-List | Out-String")
            lbl = "WINDOWS VERSION"
        else:
            ok, out = run_safe_ps_diagnostic("Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | Select-Object InterfaceAlias, IPAddress | Format-Table -AutoSize | Out-String")
            lbl = "NETWORK / IP INFO"
        if ok:
            contexts.append(f"{lbl}:\n{out}")
            consoles.append(f"\n--- {lbl} ---\n{out}\n---------------------")
            needs_llm = True

    if not contexts:
        return None

    result: dict[str, str] = {
        "context": "\n\n".join(contexts),
        "console_report": "\n".join(c for c in consoles if c),
    }
    if not needs_llm and spoken_parts:
        result["direct_reply"] = " ".join(spoken_parts)
    return result


if __name__ == "__main__":
    print(get_disk_distribution()[2])
    res = inspect_named_targets("how much space does epic games store and genshin imapct take")
    if res:
        print(res[2])
    print(get_system_health()[2])

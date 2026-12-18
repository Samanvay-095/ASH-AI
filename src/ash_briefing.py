"""100% local daily briefing for ASH-AI (system health + local SQLite notes/tasks + ASH status)."""

from __future__ import annotations

import datetime
import os
import re
import shutil
from pathlib import Path
from typing import Any, Callable

_BRIEFING_RE = re.compile(
    r"^(?:(?:give\s+me\s+)?(?:my\s+)?)?(?:morning|daily)\s+briefing$|^give\s+me\s+my\s+briefing$",
    re.I,
)


def _get_disk_summary(drive: str = "C:\\") -> str:
    try:
        total, used, free = shutil.disk_usage(drive)
        free_gb = free / (1024 ** 3)
        total_gb = total / (1024 ** 3)
        pct_free = (free / total) * 100 if total else 0.0
        return f"Drive {drive} {free_gb:.1f} GB free / {total_gb:.1f} GB ({pct_free:.0f}% free)"
    except Exception as exc:
        return f"Disk unavailable ({exc})"


def _get_notes_summary(limit: int = 5) -> list[str]:
    try:
        import ash_tasks
        for fn_name in ("list_notes", "get_notes", "recent_notes"):
            fn = getattr(ash_tasks, fn_name, None)
            if callable(fn):
                items = fn()
                if isinstance(items, list) and items:
                    out = []
                    for it in items[:limit]:
                        if isinstance(it, dict):
                            txt = it.get("content") or it.get("text") or it.get("title") or str(it)
                            out.append(str(txt).strip())
                        else:
                            out.append(str(it).strip())
                    return out
    except Exception:
        pass
    return []


def _get_tasks_summary(limit: int = 5) -> list[str]:
    try:
        import ash_tasks
        for fn_name in ("list_tasks", "get_tasks", "list_open_tasks"):
            fn = getattr(ash_tasks, fn_name, None)
            if callable(fn):
                items = fn()
                if isinstance(items, list) and items:
                    out = []
                    for it in items[:limit]:
                        if isinstance(it, dict):
                            txt = it.get("title") or it.get("task") or it.get("content") or str(it)
                            status = it.get("status")
                            out.append(f"{txt} [{status}]" if status else str(txt))
                        else:
                            out.append(str(it).strip())
                    return out
    except Exception:
        pass
    return []


def build_daily_briefing(
    now: datetime.datetime | None = None,
    disk_fn: Callable[[], str] = _get_disk_summary,
    notes_fn: Callable[[], list[str]] = _get_notes_summary,
    tasks_fn: Callable[[], list[str]] = _get_tasks_summary,
    status_fn: Callable[[], str] | None = None,
) -> dict[str, Any]:
    ts = now or datetime.datetime.now()
    disk = disk_fn()
    notes = notes_fn()
    tasks = tasks_fn()

    if status_fn is not None:
        ash_status = status_fn()
    else:
        try:
            import ash_devtools
            ash_status = ash_devtools.get_ash_status()
        except Exception:
            ash_status = "ASH Status: local runtime active."

    lines = [
        f"# ASH Daily Briefing ? {ts.strftime('%A, %B %d, %Y (%I:%M %p)')}",
        "",
        "## System & Runtime (Local-Only)",
        f"- {disk}",
        f"- {ash_status}",
        "",
        "## Recent Local Notes",
    ]
    if notes:
        lines.extend(f"- {n}" for n in notes)
    else:
        lines.append("- No saved notes yet.")

    lines.extend(["", "## Local Tasks"])
    if tasks:
        lines.extend(f"- {t}" for t in tasks)
    else:
        lines.append("- No open tasks.")

    markdown = "\n".join(lines).strip() + "\n"
    return {
        "ok": True,
        "timestamp": ts.isoformat(timespec="seconds"),
        "disk": disk,
        "notes_count": len(notes),
        "tasks_count": len(tasks),
        "markdown": markdown,
    }


def handle_briefing_command(
    command: str,
    save_report: bool = True,
    reports_dir: Path | None = None,
    briefing_fn: Callable[..., dict[str, Any]] = build_daily_briefing,
) -> str | None:
    text = str(command or "").strip()
    if not text or not _BRIEFING_RE.match(text):
        return None

    res = briefing_fn()
    print("\n" + res["markdown"])

    saved_note = ""
    if save_report:
        try:
            import ash_devtools
            kwargs = {"reports_dir": reports_dir} if reports_dir is not None else {}
            saved_path = ash_devtools.save_markdown_report("briefing", "daily", res["markdown"], **kwargs)
            saved_note = f" (saved -> {saved_path.name})"
        except Exception:
            pass

    return (
        f"Local daily briefing ready: {res['notes_count']} notes, "
        f"{res['tasks_count']} tasks{saved_note}, Master."
    )

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import ash_policy as pol

REPO_ROOT = pol.REPO_ROOT
ALLOWED_INSPECT_DIRS = (REPO_ROOT / "src", REPO_ROOT / "docs")


@dataclass(frozen=True)
class FeatureSpec:
    name: str
    description: str
    examples: tuple[str, ...]
    safety: str  # "GREEN" | "YELLOW" | "RED"


REGISTRY: tuple[FeatureSpec, ...] = (
    FeatureSpec(
        name="System & Hardware Inspectors",
        description="Check CPU/RAM health, disk space, GPU status, network adapters, battery, startup apps, and top processes.",
        examples=("system health snapshot", "top cpu processes", "disk space summary", "gpu status summary"),
        safety="GREEN",
    ),
    FeatureSpec(
        name="Port & Process Lookup",
        description="Inspect listening ports or see which process owns a specific port.",
        examples=("listening ports summary", "who is on port 11434"),
        safety="GREEN",
    ),
    FeatureSpec(
        name="Offline Vector Metrics",
        description="Compute wavehedges, motyka, ruzicka, clark, and pearson metrics offline and copy results to clipboard.",
        examples=("pearson 1, 2, 3 | 2, 4, 6", "ruzicka 1, 2, 3 | 2, 4, 6"),
        safety="GREEN",
    ),
    FeatureSpec(
        name="Clipboard Stats",
        description="Count lines, total words, unique words, and characters in the current clipboard.",
        examples=("clipboard stats",),
        safety="GREEN",
    ),
    FeatureSpec(
        name="Self-Knowledge & Code Reader",
        description="List ASH-AI features and inspect its own source files and docs in read-only mode.",
        examples=("what can you do", "list ash files"),
        safety="GREEN",
    ),
    FeatureSpec(
        name="Personal Notes & Tasks",
        description="Save, list, and search local notes in SQLite (stays on your laptop).",
        examples=("save note review chess openings", "show notes", "search notes chess"),
        safety="GREEN",
    ),
    FeatureSpec(
        name="Safety Policy & Audit Log",
        description="Enforce GREEN/YELLOW/RED rules, taint tracking, append-only audit log, and PANIC_STOP.",
        examples=("ASH stop",),
        safety="GREEN",
    ),
    FeatureSpec(
        name="Web & Reddit Research",
        description="Search web pages and Reddit threads via Tavily free tier (quick ~5 pages, deep ~30 pages) with source links.",
        examples=("research best free local LLM", "deep research RTX 4060 ollama settings"),
        safety="GREEN",
    ),
    FeatureSpec(
        name="Multi-AI Council",
        description="Compare local Ollama with free Gemini for public questions, or copy prompts to clipboard for GPT/Claude. Private data stays local.",
        examples=("council compare Nimzowitsch-Larsen vs Bird opening", "copy for claude explain async python"),
        safety="GREEN",
    ),
    FeatureSpec(
        name="Permission-Gated Self-Edit",
        description="Propose code edits with dated .bak backups, plain-English diff preview, typed 'yes' gate, and automatic rollback on new test failures.",
        examples=("propose self-edit via ash_self_mod.propose_and_apply_edit()",),
        safety="YELLOW",
    ),
)


def get_registry() -> list[dict[str, Any]]:
    return [
        {
            "name": f.name,
            "description": f.description,
            "examples": list(f.examples),
            "safety": f.safety,
        }
        for f in REGISTRY
    ]


SPOKEN_CAPABILITY_LINES: tuple[str, ...] = (
    'On your PC, I check health, battery, disk, game and folder sizes, ports, brightness, apps, cleanups, stopwatch, and daily briefings. Try "size of Downloads".',
    'For messages and media, I check email, calendar, weather, and WhatsApp alerts, send WhatsApp after your okay, and play music. Try "check my email".',
    'For notes and memory, I save and search notes, remember or forget facts, and index vault folders or YouTube videos. Try "save note buy pens".',
    'For shopping, I search Amazon India, open items from results, and save liked or blocked brands. Try "search amazon for USB hub".',
    'For web and screen help, I research the web and Reddit, compare AIs, read web pages, and check or watch your screen. Try "what am I doing".',
    'For extras and safety, I do quick math, clipboard stats, status, tests, skills, and my files, or pause all actions. Try "show ash status".',
)


def format_capabilities() -> str:
    return "\n".join(SPOKEN_CAPABILITY_LINES)


def list_ash_files() -> list[str]:
    files: list[str] = []
    for base in ALLOWED_INSPECT_DIRS:
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if p.is_file() and p.suffix.lower() in {".py", ".md"}:
                files.append(str(p.relative_to(REPO_ROOT)).replace("\\", "/"))
    return files


def read_ash_file(rel_path: str, max_chars: int = 4000) -> tuple[bool, str]:
    clean = str(rel_path or "").strip().replace("\\", "/").lstrip("/")
    if not clean or ".." in clean.split("/") or ".env" in clean.lower():
        return False, "Blocked: only read-only src/ and docs/ files are allowed."
    target = pol.canonicalize_path(REPO_ROOT / clean)
    if not any(pol._is_within(target, d) for d in ALLOWED_INSPECT_DIRS):
        return False, "Blocked: path is outside src/ and docs/."
    if not target.exists() or not target.is_file():
        return False, f"File not found: {clean}"
    text = target.read_text(encoding="utf-8-sig", errors="replace")
    if len(text) > max_chars:
        return True, text[:max_chars] + f"\n... [truncated at {max_chars} chars]"
    return True, text

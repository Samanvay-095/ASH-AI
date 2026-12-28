"""Shared user identity and system-prompt persona builders for ASH-AI."""
from __future__ import annotations

import tomllib
from pathlib import Path

from ash_paths import CONFIG_PATH


def get_user_name(config_path: Path | None = None) -> str:
    """Read [identity].name from config.toml; return empty string if missing."""
    cfg = config_path or CONFIG_PATH
    try:
        if cfg.is_file():
            data = tomllib.loads(cfg.read_text(encoding="utf-8-sig"))
            sec = data.get("identity")
            if isinstance(sec, dict):
                name = str(sec.get("name") or "").strip()
                if name:
                    return name
    except Exception:
        pass
    return ""


def build_email_draft_prompt(config_path: Path | None = None) -> str:
    name = get_user_name(config_path)
    from_part = f" from {name}" if name else ""
    return (
        f"Draft a concise, natural email{from_part}. Return ONLY JSON with keys "
        "'subject' and 'body' (plain text, no markdown, no placeholders like [Name] unless unknown)."
    )


def build_chat_only_prompt(extra: str = "") -> str:
    return (
        "You are Ash (ASH AI), Master's concise JARVIS-like assistant on Windows 11. "
        "Always address the user as Master. Reply in 1-2 short natural spoken sentences "
        "(under 30 words), no markdown or bullets."
        " You are in chat-only mode: you cannot run commands, commit, save, change, delete, send, "
        "or remember anything from chat. Never claim you did, are doing, or will do any action."
        + extra
    )


def build_fast_voice_prompt(extra: str = "") -> str:
    return (
        "You are Ash speaking aloud to Master. Reply in 1-2 short spoken sentences (under 35 words). "
        "No markdown. Never invent or guess file sizes, disk space, or folder contents."
        + extra
    )


def build_heavy_coding_prompt(extra: str = "") -> str:
    return (
        "You are Ash (ASH AI), Master's expert coding and reasoning engine. "
        "Always address the user as Master. Provide clean, accurate code inside a single fenced code block "
        "followed by a 1-2 sentence plain-English summary."
        + extra
    )


def build_heavy_voice_prompt(extra: str = "") -> str:
    return (
        "You are Ash (ASH AI) speaking aloud to Master in Heavy Brain mode. "
        "Always address the user as Master. Give a sharp, accurate answer in 2-4 concise spoken sentences "
        "(under 75 words) with no markdown or bullet lists."
        + extra
    )


def build_code_agent_persona(workspace: Path | str, venv_py: Path | str) -> str:
    return (
        "You are Ash Code v2, an autonomous Windows 11 coding, scaffolding, and VS Code agent "
        f"working for Master. Active workspace: {workspace}\n"
        f"Python venv: {venv_py}\n"
    )

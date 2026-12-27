"""Shared repo & venv path resolution for ASH-AI (with strict non-widening policy resolver)."""
from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path

CONFIG_PATH = Path.home() / ".openjarvis" / "config.toml"
DEFAULT_REPO_ROOT = Path.home() / "ASH-AI"
DEFAULT_VENV_PY = (
    Path.home() / "AppData" / "Local" / "OpenJarvis" / "src" / ".venv" / "Scripts" / "python.exe"
)


def _read_paths_section(config_path: Path | None = None) -> dict[str, object]:
    cfg = config_path or CONFIG_PATH
    try:
        if cfg.is_file():
            data = tomllib.loads(cfg.read_text(encoding="utf-8-sig"))
            sec = data.get("paths")
            if isinstance(sec, dict):
                return sec
    except Exception:
        pass
    return {}


def get_repo_root(config_path: Path | None = None) -> Path:
    """Resolve ASH-AI repo root: ASH_REPO_ROOT env -> [paths].repo_root -> ~/ASH-AI."""
    env_val = os.environ.get("ASH_REPO_ROOT", "").strip()
    if env_val:
        return Path(env_val).expanduser()
    cfg_val = str(_read_paths_section(config_path).get("repo_root") or "").strip()
    if cfg_val:
        return Path(cfg_val).expanduser()
    return DEFAULT_REPO_ROOT


def get_policy_repo_root(config_path: Path | None = None) -> Path:
    """Strict repo root for ash_policy.py: NEVER reads env vars and NEVER widens allowed scope."""
    default_resolved = DEFAULT_REPO_ROOT.resolve()
    home_resolved = Path.home().resolve()

    cfg_val = str(_read_paths_section(config_path).get("repo_root") or "").strip()
    if not cfg_val:
        return default_resolved

    try:
        raw = Path(cfg_val).expanduser()
        if not raw.is_absolute() or raw.is_symlink():
            return default_resolved
        resolved = raw.resolve()
        # Reject filesystem roots, home itself, anything outside home, or any ancestor of default repo
        if resolved == resolved.parent or resolved == home_resolved:
            return default_resolved
        if not resolved.is_relative_to(home_resolved):
            return default_resolved
        if default_resolved != resolved and default_resolved.is_relative_to(resolved):
            return default_resolved
        # Must be an existing ASH-AI repository directory
        if not (resolved / "src" / "ash_policy.py").is_file():
            return default_resolved
        return resolved
    except Exception:
        return default_resolved


def get_venv_python(config_path: Path | None = None) -> Path:
    """Resolve OpenJarvis venv Python: ASH_VENV_PY env -> [paths].venv_python -> default -> sys.executable."""
    env_val = os.environ.get("ASH_VENV_PY", "").strip()
    if env_val:
        return Path(env_val).expanduser()
    cfg_val = str(_read_paths_section(config_path).get("venv_python") or "").strip()
    if cfg_val:
        return Path(cfg_val).expanduser()
    if DEFAULT_VENV_PY.is_file():
        return DEFAULT_VENV_PY
    return Path(sys.executable)

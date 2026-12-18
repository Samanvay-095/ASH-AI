"""Built-in developer diagnostics and full Markdown report storage for ASH-AI."""

from __future__ import annotations

import datetime
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(r"C:\Users\krish\ASH-AI")
REPORTS_DIR = REPO_ROOT / "reports"
DEFAULT_VENV_PY = Path(r"C:\Users\krish\AppData\Local\OpenJarvis\src\.venv\Scripts\python.exe")

_STATUS_RE = re.compile(r"^(?:show\s+)?ash\s+status$", re.I)
_TESTS_RE = re.compile(r"^run\s+(?:ash\s+)?tests$", re.I)
_SCOREBOARD_RE = re.compile(r"^run\s+(?:ash\s+)?scoreboard$", re.I)
_LAST_REPORT_RE = re.compile(r"^(?:show\s+)?last\s+report$", re.I)
_OPEN_REPORT_RE = re.compile(r"^open\s+last\s+report$", re.I)
_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def _python_exe() -> str:
    return str(DEFAULT_VENV_PY) if DEFAULT_VENV_PY.exists() else sys.executable


def _run_hidden(cmd: list[str], timeout: int = 60, run_fn: Callable[..., Any] = subprocess.run):
    kwargs: dict[str, Any] = {"capture_output": True, "text": True, "timeout": timeout}
    if os.name == "nt":
        kwargs["creationflags"] = 0x08000000
    return run_fn(cmd, **kwargs)


def save_markdown_report(
    kind: str,
    title: str,
    content: str,
    reports_dir: Path = REPORTS_DIR,
) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = _SLUG_RE.sub("-", f"{kind}-{title}".strip().lower()).strip("-")[:48] or "report"
    out_path = reports_dir / f"{stamp}_{slug}.md"
    out_path.write_text(str(content or "").strip() + "\n", encoding="utf-8")
    return out_path


def get_latest_report(reports_dir: Path = REPORTS_DIR) -> Path | None:
    if not reports_dir.exists():
        return None
    files = sorted(reports_dir.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


def get_ash_status(
    repo_root: Path = REPO_ROOT,
    reports_dir: Path = REPORTS_DIR,
    run_fn: Callable[..., Any] = subprocess.run,
) -> str:
    commit = "unknown"
    dirty = 0
    try:
        res_c = _run_hidden(["git", "-C", str(repo_root), "rev-parse", "--short", "HEAD"], timeout=5, run_fn=run_fn)
        if res_c.returncode == 0 and res_c.stdout.strip():
            commit = res_c.stdout.strip()
        res_s = _run_hidden(["git", "-C", str(repo_root), "status", "--porcelain"], timeout=5, run_fn=run_fn)
        if res_s.returncode == 0:
            dirty = len([ln for ln in res_s.stdout.splitlines() if ln.strip()])
    except Exception:
        pass

    skills_dir = repo_root / "skills"
    skill_count = len(list(skills_dir.glob("*.md"))) if skills_dir.exists() else 0
    report_count = len(list(reports_dir.glob("*.md"))) if reports_dir.exists() else 0

    keys = []
    try:
        import ash_council
        if ash_council.get_gemini_key():
            keys.append("Gemini")
        if ash_council.get_openrouter_key():
            keys.append("OpenRouter")
    except Exception:
        pass
    try:
        import ash_policy as pol
        if pol.get_secret("tavily_api_key") or os.environ.get("TAVILY_API_KEY"):
            keys.append("Tavily")
    except Exception:
        pass

    key_str = ", ".join(keys) if keys else "local-only"
    return (
        f"ASH Status: commit={commit} | dirty_files={dirty} | skills={skill_count} | "
        f"saved_reports={report_count} | cloud_keys=[{key_str}], Master."
    )


def run_ash_tests(
    repo_root: Path = REPO_ROOT,
    run_fn: Callable[..., Any] = subprocess.run,
) -> str:
    try:
        res = _run_hidden([_python_exe(), "-m", "pytest", str(repo_root / "evals"), "-q"], timeout=120, run_fn=run_fn)
    except Exception as exc:
        return f"Test run failed: {exc}, Master."
    lines = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]
    summary = lines[-1] if lines else f"exit code {res.returncode}"
    status = "PASS" if res.returncode == 0 else "FAIL"
    return f"ASH Tests [{status}]: {summary}, Master."


def run_ash_scoreboard(
    repo_root: Path = REPO_ROOT,
    run_fn: Callable[..., Any] = subprocess.run,
) -> str:
    try:
        res = _run_hidden([_python_exe(), str(repo_root / "evals" / "ash_eval.py"), "--scoreboard30"], timeout=120, run_fn=run_fn)
    except Exception as exc:
        return f"Scoreboard run failed: {exc}, Master."
    score_line = ""
    for ln in (res.stdout or "").splitlines():
        if ln.strip().startswith("Score:"):
            score_line = ln.strip()
            break
    if not score_line:
        lines = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]
        score_line = lines[-1] if lines else f"exit code {res.returncode}"
    status = "PASS" if res.returncode == 0 else "FAIL"
    return f"ASH Scoreboard [{status}]: {score_line}, Master."


def handle_dev_command(
    command: str,
    repo_root: Path = REPO_ROOT,
    reports_dir: Path = REPORTS_DIR,
    run_fn: Callable[..., Any] = subprocess.run,
) -> str | None:
    text = str(command or "").strip()
    if not text:
        return None

    if _STATUS_RE.match(text):
        return get_ash_status(repo_root=repo_root, reports_dir=reports_dir, run_fn=run_fn)

    if _TESTS_RE.match(text):
        return run_ash_tests(repo_root=repo_root, run_fn=run_fn)

    if _SCOREBOARD_RE.match(text):
        return run_ash_scoreboard(repo_root=repo_root, run_fn=run_fn)

    if _LAST_REPORT_RE.match(text):
        latest = get_latest_report(reports_dir=reports_dir)
        if not latest:
            return "No saved reports found yet, Master."
        print(f"\n=== LATEST REPORT: {latest} ===\n")
        print(latest.read_text(encoding="utf-8", errors="replace"))
        return f"Displayed latest report: {latest.name}, Master."

    if _OPEN_REPORT_RE.match(text):
        latest = get_latest_report(reports_dir=reports_dir)
        if not latest:
            return "No saved reports found yet, Master."
        if os.name == "nt" and run_fn is subprocess.run:
            os.startfile(str(latest))
        else:
            _run_hidden(["notepad", str(latest)], timeout=5, run_fn=run_fn)
        return f"Opened latest report: {latest.name}, Master."

    return None

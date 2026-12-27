"""Modular Markdown skill-pack loader for ASH-AI (runs on local Ollama or parallel Multi-AI Council)."""

from __future__ import annotations

import re
from pathlib import Path
from ash_paths import get_repo_root
from typing import Any, Callable

import ash_council

SKILLS_DIR = get_repo_root() / "skills"
_SAFE_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")

_LIST_RE = re.compile(r"^(?:list|show)\s+skills$|^what\s+skills\s+do\s+you\s+have\??$", re.I)
_SHOW_RE = re.compile(r"^(?:show|read|view)\s+skill\s+([a-zA-Z0-9_.-]+)$", re.I)
_RUN_RE = re.compile(
    r"^(?:run|use)\s+(?:(local)\s+)?skill\s+([a-zA-Z0-9_.-]+)(?:\s+(.+))?$",
    re.I | re.S,
)


def _parse_skill_file(path: Path) -> dict[str, str]:
    raw = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").strip()
    title = path.stem
    description = ""
    mode = "council"
    body_lines: list[str] = []

    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("# ") and title == path.stem:
            title = s[2:].strip()
        elif s.lower().startswith("description:") and not description:
            description = s.split(":", 1)[1].strip()
        elif s.lower().startswith("mode:"):
            val = s.split(":", 1)[1].strip().lower()
            if val in ("local", "council"):
                mode = val
        else:
            body_lines.append(line)

    return {
        "name": path.stem,
        "title": title,
        "description": description or "Custom Markdown skill pack.",
        "mode": mode,
        "instructions": "\n".join(body_lines).strip(),
        "path": str(path),
    }


def list_skills(skills_dir: Path = SKILLS_DIR) -> list[dict[str, str]]:
    if not skills_dir.exists():
        return []
    out: list[dict[str, str]] = []
    for p in sorted(skills_dir.glob("*.md")):
        if _SAFE_NAME_RE.match(p.stem):
            out.append(_parse_skill_file(p))
    return out


def load_skill(name: str, skills_dir: Path = SKILLS_DIR) -> dict[str, str] | None:
    clean = str(name or "").strip().removesuffix(".md")
    if not _SAFE_NAME_RE.match(clean):
        return None
    path = skills_dir / f"{clean}.md"
    if not path.is_file():
        return None
    return _parse_skill_file(path)


def run_skill(
    name: str,
    user_input: str,
    mode: str | None = None,
    skills_dir: Path = SKILLS_DIR,
    council_fn: Callable[..., dict[str, Any]] = ash_council.run_council,
) -> dict[str, Any]:
    skill = load_skill(name, skills_dir=skills_dir)
    if not skill:
        return {"ok": False, "error": f"Skill '{name}' not found."}

    topic = str(user_input or "").strip()
    if not topic:
        return {"ok": False, "error": f"Provide a topic after 'run skill {skill['name']} <topic>'."}

    effective_mode = (mode or skill["mode"]).lower()
    if ash_council.is_private_prompt(topic):
        effective_mode = "local"

    prompt = (
        f"[SKILL: {skill['title']}]\n"
        f"{skill['instructions']}\n\n"
        f"User request:\n{topic}"
    )
    res = council_fn(prompt, mode=effective_mode)
    res["skill"] = skill["name"]
    res["mode"] = effective_mode
    return res


def handle_skill_command(
    command: str,
    skills_dir: Path = SKILLS_DIR,
    council_fn: Callable[..., dict[str, Any]] = ash_council.run_council,
) -> str | None:
    text = str(command or "").strip()
    if not text:
        return None

    if _LIST_RE.match(text):
        skills = list_skills(skills_dir=skills_dir)
        if not skills:
            return f"No skills found in {skills_dir}, Master."
        summary = "; ".join(f"{s['name']} [{s['mode']}] ({s['description']})" for s in skills)
        return f"Available skills ({len(skills)}): {summary}, Master."

    m_show = _SHOW_RE.match(text)
    if m_show:
        skill = load_skill(m_show.group(1), skills_dir=skills_dir)
        if not skill:
            return f"Skill '{m_show.group(1)}' not found, Master."
        return f"Skill '{skill['name']}' [{skill['mode']}]: {skill['description']}\n{skill['instructions']}"

    m_run = _RUN_RE.match(text)
    if m_run:
        force_local, skill_name, topic = m_run.group(1), m_run.group(2), m_run.group(3) or ""
        res = run_skill(
            skill_name,
            topic,
            mode="local" if force_local else None,
            skills_dir=skills_dir,
            council_fn=council_fn,
        )
        if not res.get("ok"):
            return f"Skill error: {res.get('error') or 'failed'}, Master."
        print("\n" + ash_council.format_council_report(res))
        saved_note = ""
        if skills_dir == SKILLS_DIR:
            try:
                import ash_devtools
                md = ash_council.format_full_council_markdown(res, title=f"Skill {res['skill']}: {topic[:60]}")
                saved_path = ash_devtools.save_markdown_report("skill", res["skill"], md)
                saved_note = f" (full report saved -> {saved_path.name})"
            except Exception:
                pass
        models = ", ".join(res.get("answers", {}).keys())
        return f"Ran skill '{res['skill']}' using {models}{saved_note}, Master."

    return None

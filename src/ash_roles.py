"""Code-enforced 4-role engineering workflow (architect, coder, reviewer, debugger)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from ash_paths import get_repo_root
import re
import sys
from typing import Any, Callable

import ash_council
import ash_policy as pol
import ash_self_mod
import ash_tasks

ROLES_DIR = get_repo_root() / "roles"
CORE_ROLES = ("architect", "coder", "reviewer", "debugger")
MAX_RETRIES = 2

# Code-enforced tool permissions per role (checked inside ash_policy.authorize)
ROLE_ALLOWED_TOOLS: dict[str, frozenset[str]] = {
    "architect": frozenset({
        "read_file",
        "list_dir",
        "grep_search",
        "repo_map",
        "git_status",
        "git_diff",
        "git_log",
        "git_show",
    }),
    "coder": frozenset({
        "read_file",
        "list_dir",
        "grep_search",
        "repo_map",
        "git_diff",
    }),
    "debugger": frozenset({
        "read_file",
        "list_dir",
        "grep_search",
        "repo_map",
        "git_status",
        "git_diff",
        "git_log",
        "git_show",
        "run_cmd",
    }),
    "reviewer": frozenset({
        "read_file",
        "list_dir",
        "grep_search",
        "repo_map",
        "git_status",
        "git_diff",
        "git_log",
        "git_show",
        "run_cmd",
    }),
}

_SAFE_ROLE_RE = re.compile(r"^[a-zA-Z0-9_-]{1,32}$")
_HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_EXCEPT_INLINE_PASS_RE = re.compile(r"^\s*except(?:\s+[^:#]+)?\s*:\s*pass\b")
_EXCEPT_HEADER_RE = re.compile(r"^\s*except(?:\s+[^:#]+)?\s*:\s*(?:#.*)?$")
_BARE_EXCEPT_RE = re.compile(r"^\s*except\s*:")
_PASS_ONLY_RE = re.compile(r"^\s*pass\s*(?:#.*)?$")

_LIST_ROLES_RE = re.compile(r"^(?:list|show)\s+roles$|^what\s+roles\s+do\s+you\s+have\??$", re.I)
_SHOW_ROLE_RE = re.compile(r"^(?:show|read|view)\s+role\s+([a-zA-Z0-9_.-]+)$", re.I)
_RUN_ROLE_RE = re.compile(
    r"^(?:run|use)\s+(?:(local)\s+)?role\s+([a-zA-Z0-9_.-]+)(?:\s+(.+))?$",
    re.I | re.S,
)


@dataclass(frozen=True)
class RoleSpec:
    name: str
    title: str
    description: str
    mode: str
    instructions: str
    allowed_tools: frozenset[str]
    path: str


def _parse_role_file(path: Path) -> RoleSpec:
    raw = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").strip()
    name = path.stem.lower()
    title = name.title()
    description = ""
    mode = "council"
    body_lines: list[str] = []

    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("# ") and title == name.title():
            title = s[2:].strip()
        elif s.lower().startswith("description:") and not description:
            description = s.split(":", 1)[1].strip()
        elif s.lower().startswith("mode:"):
            val = s.split(":", 1)[1].strip().lower()
            if val in ("local", "council", "fast"):
                mode = val
        else:
            body_lines.append(line)

    allowed = ROLE_ALLOWED_TOOLS.get(name, frozenset())
    return RoleSpec(
        name=name,
        title=title,
        description=description or f"{title} engineering role.",
        mode=mode,
        instructions="\n".join(body_lines).strip(),
        allowed_tools=allowed,
        path=str(path),
    )


def list_roles(roles_dir: Path = ROLES_DIR) -> list[RoleSpec]:
    if not roles_dir.exists():
        return []
    out: list[RoleSpec] = []
    for p in sorted(roles_dir.glob("*.md")):
        if _SAFE_ROLE_RE.match(p.stem) and p.stem.lower() in ROLE_ALLOWED_TOOLS:
            out.append(_parse_role_file(p))
    return out


def load_role(name: str, roles_dir: Path = ROLES_DIR) -> RoleSpec | None:
    clean = str(name or "").strip().lower().removesuffix(".md")
    if clean not in ROLE_ALLOWED_TOOLS:
        return None
    path = roles_dir / f"{clean}.md"
    if not path.is_file():
        return None
    return _parse_role_file(path)


def make_role_context(
    role_name: str,
    *,
    base_ctx: pol.PolicyContext | None = None,
    turn_id: str | None = None,
) -> pol.PolicyContext:
    """Create a PolicyContext whose allowed_tools is strictly enforced in Python."""
    clean = str(role_name or "").strip().lower()
    if clean not in ROLE_ALLOWED_TOOLS:
        raise ValueError(f"Unknown role: {role_name}")
    allowed = ROLE_ALLOWED_TOOLS[clean]
    if base_ctx is not None:
        if base_ctx.allowed_tools is not None:
            allowed = allowed & base_ctx.allowed_tools
        return pol.PolicyContext(
            turn_id=turn_id or f"role-{clean}",
            task_id=base_ctx.task_id,
            tainted=base_ctx.tainted,
            taint_source=base_ctx.taint_source,
            allowed_roots=base_ctx.allowed_roots,
            audit_db=base_ctx.audit_db,
            allowed_tools=allowed,
        )
    return pol.PolicyContext(
        turn_id=turn_id or f"role-{clean}",
        task_id=f"task-{clean}",
        allowed_tools=allowed,
    )


def authorize_role_action(
    role_name: str,
    tool: str,
    args: dict[str, Any] | None = None,
    *,
    base_ctx: pol.PolicyContext | None = None,
) -> pol.PolicyDecision:
    ctx = make_role_context(role_name, base_ctx=base_ctx)
    return pol.authorize(tool, args or {}, ctx)


def scan_diff_for_violations(diff_text: str) -> list[str]:
    """Scan added lines in a unified diff for except: pass, bare except:, and protected paths."""
    violations: list[str] = []
    lines = str(diff_text or "").replace("\r\n", "\n").splitlines()
    in_except_indent: int | None = None

    for idx, raw_line in enumerate(lines, 1):
        # Check modified file headers against protected paths
        if raw_line.startswith("+++ "):
            target = raw_line[4:].strip().split("\t")[0]
            if target.startswith("b/"):
                target = target[2:]
            if target and target != "/dev/null":
                cand = Path(target)
                if not cand.is_absolute():
                    cand = pol.REPO_ROOT / cand
                if pol.is_protected_path(cand):
                    violations.append(f"line {idx}: diff targets protected path '{target}'")
            in_except_indent = None
            continue

        if raw_line.startswith("---") or raw_line.startswith("@@"):
            in_except_indent = None
            continue

        # Only inspect added lines (ignore removed lines '-' and unchanged context ' ')
        if not raw_line.startswith("+"):
            if not raw_line.startswith("-"):
                in_except_indent = None
            continue

        code = raw_line[1:]
        stripped = code.strip()
        indent = len(code) - len(code.lstrip(" \t"))

        if _EXCEPT_INLINE_PASS_RE.match(code):
            violations.append(f"line {idx}: forbidden silent handler '{stripped}'")
            in_except_indent = None
            continue

        if _BARE_EXCEPT_RE.match(code):
            violations.append(f"line {idx}: forbidden bare except '{stripped}'")

        if _EXCEPT_HEADER_RE.match(code):
            in_except_indent = indent
            continue

        if in_except_indent is not None:
            if not stripped or stripped.startswith("#"):
                continue
            if indent > in_except_indent and _PASS_ONLY_RE.match(code):
                violations.append(f"line {idx}: forbidden multi-line 'except: pass' handler")
            in_except_indent = None

    return violations


def extract_unified_diff(text: str) -> str:
    """Extract a unified diff from raw or fenced coder output."""
    raw = str(text or "").replace("\r\n", "\n").strip()
    if not raw:
        return ""
    fenced = re.search(r"```(?:diff|patch)?\n(.*?)```", raw, re.S | re.I)
    candidate = fenced.group(1).strip() if fenced else raw
    lines = candidate.splitlines()
    start = None
    for i, ln in enumerate(lines):
        if ln.startswith("--- ") or ln.startswith("@@ "):
            start = i
            break
    if start is None:
        return ""
    body = "\n".join(lines[start:]).strip()
    if "@@ " not in body:
        return ""
    return body + "\n"


def apply_unified_diff_to_text(original: str, diff_text: str) -> str:
    """Apply a single-file unified diff in memory with strict context verification."""
    diff = extract_unified_diff(diff_text)
    if not diff:
        raise ValueError("Coder output does not contain a valid unified diff.")

    orig_lines = original.replace("\r\n", "\n").splitlines(keepends=True)
    had_trailing_nl = original.endswith("\n") or original == ""
    diff_lines = diff.splitlines(keepends=True)

    out: list[str] = []
    orig_idx = 0
    i = 0

    while i < len(diff_lines):
        ln = diff_lines[i]
        if ln.startswith("--- ") or ln.startswith("+++ "):
            i += 1
            continue
        m = _HUNK_HEADER_RE.match(ln)
        if not m:
            i += 1
            continue

        old_start = max(1, int(m.group(1)))
        target_idx = old_start - 1
        if target_idx < orig_idx or target_idx > len(orig_lines):
            raise ValueError(f"Diff hunk start {old_start} out of range.")

        out.extend(orig_lines[orig_idx:target_idx])
        orig_idx = target_idx
        i += 1

        while i < len(diff_lines):
            hl = diff_lines[i]
            if hl.startswith("@@ ") or hl.startswith("--- ") or hl.startswith("+++ "):
                break
            if hl.startswith("\\ No newline"):
                i += 1
                continue
            prefix = hl[:1]
            payload = hl[1:]
            if prefix == " ":
                if orig_idx >= len(orig_lines) or orig_lines[orig_idx].rstrip("\n") != payload.rstrip("\n"):
                    raise ValueError(f"Diff context mismatch at line {orig_idx + 1}.")
                out.append(orig_lines[orig_idx])
                orig_idx += 1
            elif prefix == "-":
                if orig_idx >= len(orig_lines) or orig_lines[orig_idx].rstrip("\n") != payload.rstrip("\n"):
                    raise ValueError(f"Diff removal mismatch at line {orig_idx + 1}.")
                orig_idx += 1
            elif prefix == "+":
                out.append(payload)
            else:
                break
            i += 1

    out.extend(orig_lines[orig_idx:])
    result = "".join(out)
    if not had_trailing_nl and result.endswith("\n"):
        result = result[:-1]
    return result


def apply_coder_diff(
    target_path: str | Path,
    coder_output: str,
    summary: str,
    *,
    base_ctx: pol.PolicyContext | None = None,
    baseline_failures: set[str] | None = None,
    confirm_fn: Callable[[str, str], bool] = ash_self_mod._default_confirm,
    test_fn: Callable[[Path], dict[str, Any]] = ash_self_mod._default_test_runner,
    sync_runtime: bool = True,
) -> dict[str, Any]:
    """Validate coder unified diff and apply it exclusively through ASH's backup/approval gate."""
    diff = extract_unified_diff(coder_output)
    if not diff:
        return {
            "ok": False,
            "applied": False,
            "rolled_back": False,
            "reason": "Blocked: coder must output a unified diff only.",
            "violations": ["missing unified diff"],
            "backups": [],
        }

    violations = scan_diff_for_violations(diff)
    if violations:
        return {
            "ok": False,
            "applied": False,
            "rolled_back": False,
            "reason": f"Blocked by diff scanner: {'; '.join(violations)}",
            "violations": violations,
            "backups": [],
        }

    target = pol.canonicalize_path(target_path)
    if pol.is_protected_path(target):
        return {
            "ok": False,
            "applied": False,
            "rolled_back": False,
            "reason": f"Blocked: protected file cannot be edited ({target.name}).",
            "violations": [f"protected path: {target.name}"],
            "backups": [],
        }
    if not target.is_file():
        return {
            "ok": False,
            "applied": False,
            "rolled_back": False,
            "reason": f"Target file does not exist: {target}",
            "violations": [],
            "backups": [],
        }

    original = target.read_text(encoding="utf-8-sig")
    try:
        new_content = apply_unified_diff_to_text(original, diff)
    except ValueError as exc:
        return {
            "ok": False,
            "applied": False,
            "rolled_back": False,
            "reason": f"Diff failed to apply cleanly: {exc}",
            "violations": [str(exc)],
            "backups": [],
        }

    gate_ctx = pol.PolicyContext(
        turn_id="coder-apply-gate",
        task_id=base_ctx.task_id if base_ctx else "task-coder-apply",
        tainted=base_ctx.tainted if base_ctx else False,
        taint_source=base_ctx.taint_source if base_ctx else "",
        allowed_roots=base_ctx.allowed_roots if base_ctx else None,
        audit_db=base_ctx.audit_db if base_ctx else None,
        allowed_tools=frozenset({"write_file"}),
    )

    res = ash_self_mod.propose_and_apply_edit(
        target,
        new_content,
        summary,
        ctx=gate_ctx,
        baseline_failures=baseline_failures,
        confirm_fn=confirm_fn,
        test_fn=test_fn,
        sync_runtime=sync_runtime,
    )
    res["diff"] = diff
    res["violations"] = []
    return res


def run_role(
    role_name: str,
    task: str,
    *,
    mode: str | None = None,
    roles_dir: Path = ROLES_DIR,
    base_ctx: pol.PolicyContext | None = None,
    council_fn: Callable[..., dict[str, Any]] = ash_council.run_council,
) -> dict[str, Any]:
    spec = load_role(role_name, roles_dir=roles_dir)
    if not spec:
        return {"ok": False, "error": f"Role '{role_name}' not found."}
    topic = str(task or "").strip()
    if not topic:
        return {"ok": False, "error": f"Provide a task for role '{spec.name}'."}

    role_ctx = make_role_context(spec.name, base_ctx=base_ctx)
    effective_mode = (mode or spec.mode).lower()
    if ash_council.is_private_prompt(topic):
        effective_mode = "local"

    prompt = (
        f"[ROLE: {spec.title}]\n"
        f"Enforced allowed tools: {', '.join(sorted(spec.allowed_tools))}\n"
        f"{spec.instructions}\n\n"
        f"Task:\n{topic}"
    )
    res = council_fn(prompt, mode=effective_mode)
    res["role"] = spec.name
    res["mode"] = effective_mode
    res["allowed_tools"] = sorted(spec.allowed_tools)
    res["policy_task_id"] = role_ctx.task_id
    return res


def _default_pytest_runner(workspace: Path) -> dict[str, Any]:
    return ash_tasks.run_structured_pytest(workspace, targets=["evals"], python_exe=sys.executable)


def run_reviewer(
    diff_text: str,
    *,
    workspace: Path = pol.REPO_ROOT,
    baseline_failures: set[str] | None = None,
    base_ctx: pol.PolicyContext | None = None,
    test_fn: Callable[[Path], dict[str, Any]] = _default_pytest_runner,
    council_fn: Callable[..., dict[str, Any]] | None = None,
    roles_dir: Path = ROLES_DIR,
) -> dict[str, Any]:
    """Run reviewer with hard Python gates: diff scan + mandatory pytest before DONE."""
    reviewer_ctx = make_role_context("reviewer", base_ctx=base_ctx)
    violations = scan_diff_for_violations(diff_text)

    # Policy check for running pytest under reviewer's allowed_tools
    cmd_dec = pol.authorize("run_cmd", {"cmd": "pytest", "cwd": str(workspace)}, reviewer_ctx)
    if cmd_dec.action == "DENY":
        return {
            "ok": False,
            "done": False,
            "verdict": "BLOCKED",
            "reasons": [f"policy denied pytest run: {cmd_dec.reason}"],
            "violations": violations,
            "tests_ran": False,
            "tests_passed": False,
            "test_summary": "",
        }

    test_res = test_fn(workspace) or {}
    tests_ran = bool(test_res)
    baseline = set(baseline_failures or set())
    failed_items = test_res.get("failed_items") or []
    failed_ids = {str(it.get("id", "")) for it in failed_items if isinstance(it, dict) and it.get("id")}
    new_failures = sorted(failed_ids - baseline)

    tests_passed = bool(test_res.get("passed")) or (tests_ran and bool(failed_ids) and not new_failures)
    if not test_res.get("passed") and not failed_ids:
        tests_passed = False

    model_notes = ""
    if council_fn is not None:
        r = run_role(
            "reviewer",
            f"Review this diff.\nViolations found by scanner: {violations or 'none'}\n"
            f"Pytest passed: {tests_passed} ({test_res.get('summary', '')})\n\n{diff_text}",
            roles_dir=roles_dir,
            base_ctx=reviewer_ctx,
            council_fn=council_fn,
        )
        model_notes = str(r.get("best_answer") or r.get("merged") or "")

    reasons: list[str] = []
    if violations:
        reasons.extend(violations)
    if not tests_ran:
        reasons.append("pytest was not executed")
    elif not tests_passed:
        detail = ", ".join(new_failures) if new_failures else str(test_res.get("summary") or "tests failed")
        reasons.append(f"pytest failed ({detail})")

    # Hard code gate: NEVER allow DONE if tests failed or diff violations exist
    done = len(reasons) == 0
    return {
        "ok": done,
        "done": done,
        "verdict": "DONE" if done else "BLOCKED",
        "reasons": reasons,
        "violations": violations,
        "tests_ran": tests_ran,
        "tests_passed": tests_passed,
        "test_summary": str(test_res.get("summary") or ""),
        "new_failures": new_failures,
        "model_notes": model_notes,
    }


def run_role_chain(
    task: str,
    target_path: str | Path,
    *,
    max_retries: int = 1,
    baseline_failures: set[str] | None = None,
    base_ctx: pol.PolicyContext | None = None,
    council_fn: Callable[..., dict[str, Any]] = ash_council.run_council,
    confirm_fn: Callable[[str, str], bool] = ash_self_mod._default_confirm,
    test_fn: Callable[[Path], dict[str, Any]] = _default_pytest_runner,
    roles_dir: Path = ROLES_DIR,
    sync_runtime: bool = True,
) -> dict[str, Any]:
    """Run architect -> coder (diff only) -> gated apply -> reviewer with hard loop cap."""
    capped_retries = max(0, min(int(max_retries), MAX_RETRIES))
    max_attempts = 1 + capped_retries

    arch = run_role("architect", task, roles_dir=roles_dir, base_ctx=base_ctx, council_fn=council_fn)
    arch_plan = str(arch.get("best_answer") or arch.get("merged") or "")

    attempts: list[dict[str, Any]] = []
    last_feedback = ""
    final_verdict = "BLOCKED"
    final_review: dict[str, Any] = {}

    for attempt_num in range(1, max_attempts + 1):
        coder_task = (
            f"Original task:\n{task}\n\n"
            f"Architect plan:\n{arch_plan}\n"
        )
        if last_feedback:
            coder_task += f"\nFix these issues from attempt {attempt_num - 1}:\n{last_feedback}\n"

        coder = run_role("coder", coder_task, roles_dir=roles_dir, base_ctx=base_ctx, council_fn=council_fn)
        coder_text = str(coder.get("best_answer") or coder.get("merged") or "")

        apply_res = apply_coder_diff(
            target_path,
            coder_text,
            summary=f"Coder role attempt {attempt_num}: {task[:80]}",
            base_ctx=base_ctx,
            baseline_failures=baseline_failures,
            confirm_fn=confirm_fn,
            test_fn=test_fn,
            sync_runtime=sync_runtime,
        )

        diff_for_review = apply_res.get("diff") or extract_unified_diff(coder_text)
        review = run_reviewer(
            diff_for_review,
            workspace=pol.REPO_ROOT,
            baseline_failures=baseline_failures,
            base_ctx=base_ctx,
            test_fn=test_fn,
            council_fn=council_fn,
            roles_dir=roles_dir,
        )

        # Reviewer cannot declare DONE if the coder edit itself failed to apply
        if not apply_res.get("applied"):
            review = dict(review)
            review["ok"] = False
            review["done"] = False
            review["verdict"] = "BLOCKED"
            review["reasons"] = list(review.get("reasons") or []) + [str(apply_res.get("reason") or "coder diff not applied")]

        attempts.append({
            "attempt": attempt_num,
            "apply": apply_res,
            "review": review,
        })
        final_review = review

        if review.get("done"):
            final_verdict = "DONE"
            break

        last_feedback = "; ".join(review.get("reasons") or ["review blocked"])

    return {
        "ok": final_verdict == "DONE",
        "done": final_verdict == "DONE",
        "verdict": final_verdict,
        "attempts_run": len(attempts),
        "max_attempts": max_attempts,
        "architect": arch,
        "attempts": attempts,
        "review": final_review,
    }


def handle_role_command(
    command: str,
    *,
    roles_dir: Path = ROLES_DIR,
    council_fn: Callable[..., dict[str, Any]] = ash_council.run_council,
) -> str | None:
    text = str(command or "").strip()
    if not text:
        return None

    if _LIST_ROLES_RE.match(text):
        roles = list_roles(roles_dir=roles_dir)
        if not roles:
            return f"No roles found in {roles_dir}, Master."
        summary = "; ".join(f"{r.name} ({r.description})" for r in roles)
        return f"Available roles ({len(roles)}): {summary}, Master."

    m_show = _SHOW_ROLE_RE.match(text)
    if m_show:
        role = load_role(m_show.group(1), roles_dir=roles_dir)
        if not role:
            return f"Role '{m_show.group(1)}' not found, Master."
        tools = ", ".join(sorted(role.allowed_tools))
        return f"Role '{role.name}' [allowed tools: {tools}]: {role.description}\n{role.instructions}"

    m_run = _RUN_ROLE_RE.match(text)
    if m_run:
        force_local, role_name, task = m_run.group(1), m_run.group(2), m_run.group(3) or ""
        res = run_role(
            role_name,
            task,
            mode="local" if force_local else None,
            roles_dir=roles_dir,
            council_fn=council_fn,
        )
        if not res.get("ok"):
            return f"Role error: {res.get('error') or 'failed'}, Master."
        print("\n" + ash_council.format_council_report(res))
        models = ", ".join(res.get("answers", {}).keys())
        return f"Ran role '{res['role']}' using {models}, Master."

    return None

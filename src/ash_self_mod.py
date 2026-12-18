"""Permission-gated self-editing for ASH-AI with dated backups and safe rollback."""

from __future__ import annotations

import datetime
import difflib
import py_compile
import shutil
import sys
from pathlib import Path
from typing import Any, Callable

import ash_policy as pol
import ash_tasks


def _make_dated_backup(path: Path) -> Path:
    """Create a unique timestamped .bak copy next to path; never overwrite an existing backup."""
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    bak = path.with_name(f"{path.name}.{ts}.bak")
    counter = 1
    while bak.exists():
        bak = path.with_name(f"{path.name}.{ts}_{counter}.bak")
        counter += 1
    shutil.copy2(path, bak)
    return bak


def build_diff_preview(path: Path, new_content: str, max_lines: int = 40) -> str:
    old_lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines(keepends=True) if path.exists() else []
    new_lines = new_content.splitlines(keepends=True)
    diff = list(difflib.unified_diff(old_lines, new_lines, fromfile=f"a/{path.name}", tofile=f"b/{path.name}", n=2))
    if not diff:
        return "(no changes)"
    if len(diff) > max_lines:
        return "".join(diff[:max_lines]) + f"\n... ({len(diff) - max_lines} more diff lines)"
    return "".join(diff)


def _default_confirm(summary: str, diff_preview: str) -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return False
    print(f"\n[ASH SELF-EDIT PROPOSAL] {summary}")
    print(diff_preview)
    try:
        ans = input('Type "yes" to apply this edit: ').strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return ans == "yes"


def _default_test_runner(workspace: Path) -> dict[str, Any]:
    return ash_tasks.run_structured_pytest(workspace, targets=["evals"], python_exe=sys.executable)


def _restore_backups(backup_map: list[tuple[Path, Path]]) -> None:
    """Restore only the specific files backed up for this edit (never git reset/checkout/clean)."""
    for target, bak in backup_map:
        if bak.exists():
            shutil.copy2(bak, target)


def propose_and_apply_edit(
    target_path: str | Path,
    new_content: str,
    summary: str,
    *,
    ctx: pol.PolicyContext | None = None,
    baseline_failures: set[str] | None = None,
    confirm_fn: Callable[[str, str], bool] = _default_confirm,
    test_fn: Callable[[Path], dict[str, Any]] = _default_test_runner,
    sync_runtime: bool = True,
) -> dict[str, Any]:
    """Safely propose, approve, back up, apply, compile, and test a single-file self-edit."""
    policy_ctx = ctx or pol.PolicyContext(turn_id="self-edit")
    target = pol.canonicalize_path(target_path)

    # 1. Hard policy & protected-path checks
    if pol.is_protected_path(target):
        return {
            "ok": False,
            "applied": False,
            "rolled_back": False,
            "reason": f"Blocked: protected file cannot be self-edited ({target.name}).",
            "backups": [],
        }

    dec = pol.authorize("write_file", {"path": str(target)}, policy_ctx)
    if dec.action == "DENY":
        return {
            "ok": False,
            "applied": False,
            "rolled_back": False,
            "reason": f"Policy denied: {dec.reason}",
            "backups": [],
        }

    if not target.exists() or not target.is_file():
        return {
            "ok": False,
            "applied": False,
            "rolled_back": False,
            "reason": f"Target file does not exist: {target}",
            "backups": [],
        }

    # 2. Show plain-English summary + diff and wait for explicit "yes"
    diff_preview = build_diff_preview(target, new_content)
    if not confirm_fn(summary, diff_preview):
        return {
            "ok": False,
            "applied": False,
            "rolled_back": False,
            "reason": "Cancelled: explicit 'yes' approval not given.",
            "backups": [],
        }

    # 3. Create dated backups before editing (repo file + runtime mirror if applicable)
    backup_map: list[tuple[Path, Path]] = []
    bak_main = _make_dated_backup(target)
    backup_map.append((target, bak_main))

    rt_mirror: Path | None = None
    if sync_runtime and target.parent == pol.REPO_SRC and target.name.startswith("ash_") and target.suffix == ".py":
        cand = pol.RUNTIME_DIR / target.name
        if cand.exists() and cand.is_file():
            rt_mirror = cand
            backup_map.append((rt_mirror, _make_dated_backup(rt_mirror)))

    # 4. Write updated file (and runtime mirror if applicable)
    try:
        target.write_text(new_content, encoding="utf-8")
        if rt_mirror is not None:
            rt_mirror.write_text(new_content, encoding="utf-8")

        # 5. Syntax check with py_compile
        if target.suffix.lower() == ".py":
            py_compile.compile(str(target), doraise=True)
    except Exception as exc:
        _restore_backups(backup_map)
        return {
            "ok": False,
            "applied": False,
            "rolled_back": True,
            "reason": f"Compile/write failed ({exc}); restored dated backups.",
            "backups": [str(b) for _, b in backup_map],
        }

    # 6. Run tests and compare against baseline failures
    test_res = test_fn(pol.REPO_ROOT)
    baseline = set(baseline_failures or set())
    failed_ids = {str(it.get("id", "")) for it in (test_res.get("failed_items") or []) if it.get("id")}
    new_failures = failed_ids - baseline

    if not test_res.get("passed") and (new_failures or not failed_ids):
        _restore_backups(backup_map)
        return {
            "ok": False,
            "applied": False,
            "rolled_back": True,
            "reason": f"New test failure(s): {sorted(new_failures) or [test_res.get('summary')]}; restored dated backups.",
            "backups": [str(b) for _, b in backup_map],
            "test_summary": test_res.get("summary", ""),
        }

    return {
        "ok": True,
        "applied": True,
        "rolled_back": False,
        "reason": "Edit applied, compiled, and verified with no new test failures.",
        "backups": [str(b) for _, b in backup_map],
        "test_summary": test_res.get("summary", ""),
    }

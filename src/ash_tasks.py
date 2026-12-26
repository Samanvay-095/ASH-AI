from __future__ import annotations

import datetime
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import ash_policy as pol

TASKS_DB_PATH = Path.home() / ".openjarvis" / "tasks.db"
TASK_BACKUPS_ROOT = (
    Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    / "ASH-AI"
    / "task_backups"
)
MAX_SAME_FAILURE_RETRIES = 3
ACTIVE_STATUSES = ("active", "paused", "needs_review", "blocked_retries")


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def sha256_file(path: str | Path) -> str:
    p = pol.canonicalize_path(path)
    if not p.exists() or not p.is_file():
        return ""
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or TASKS_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY,
            goal TEXT NOT NULL,
            status TEXT NOT NULL,
            workspace TEXT NOT NULL,
            plan_json TEXT NOT NULL,
            current_step INTEGER NOT NULL DEFAULT 0,
            modified_files_json TEXT NOT NULL DEFAULT '[]',
            file_hashes_json TEXT NOT NULL DEFAULT '{}',
            backup_paths_json TEXT NOT NULL DEFAULT '[]',
            retry_counts_json TEXT NOT NULL DEFAULT '{}',
            last_failure_sig TEXT NOT NULL DEFAULT '',
            last_test_passed INTEGER NOT NULL DEFAULT 0,
            last_test_summary TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tag TEXT NOT NULL DEFAULT 'general',
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "goal": row["goal"],
        "status": row["status"],
        "workspace": row["workspace"],
        "plan": json.loads(row["plan_json"] or "[]"),
        "current_step": int(row["current_step"]),
        "modified_files": json.loads(row["modified_files_json"] or "[]"),
        "file_hashes": json.loads(row["file_hashes_json"] or "{}"),
        "backup_paths": json.loads(row["backup_paths_json"] or "[]"),
        "retry_counts": json.loads(row["retry_counts_json"] or "{}"),
        "last_failure_sig": row["last_failure_sig"] or "",
        "last_test_passed": bool(row["last_test_passed"]),
        "last_test_summary": row["last_test_summary"] or "",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }



def _scrub_task_text(text: str) -> str:
    try:
        import ash_memory as _am_t
        return _am_t.scrub_secrets(str(text))
    except Exception:
        return str(text)

def create_task(
    goal: str,
    plan: list[str] | None = None,
    workspace: str | Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    goal = _scrub_task_text(goal)
    task_id = f"task-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    now = _utc_now()
    ws = str(pol.canonicalize_path(workspace)) if workspace else str(pol.REPO_ROOT)
    steps = [str(s).strip() for s in (plan or []) if str(s).strip()]
    conn = _connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO tasks (
                id, goal, status, workspace, plan_json, current_step,
                modified_files_json, file_hashes_json, backup_paths_json,
                retry_counts_json, last_failure_sig, last_test_passed,
                last_test_summary, created_at, updated_at
            ) VALUES (?, ?, 'active', ?, ?, 0, '[]', '{}', '[]', '{}', '', 0, '', ?, ?)
            """,
            (task_id, goal.strip(), ws, json.dumps(steps), now, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _row_to_dict(row)  # type: ignore[return-value]
    finally:
        conn.close()


def get_task(task_id: str | None = None, db_path: Path | None = None) -> dict[str, Any] | None:
    conn = _connect(db_path)
    try:
        if task_id:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM tasks WHERE status IN ('active','paused','needs_review','blocked_retries') "
                "ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
        return _row_to_dict(row)
    finally:
        conn.close()


def list_tasks(limit: int = 10, db_path: Path | None = None) -> list[dict[str, Any]]:
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM tasks ORDER BY updated_at DESC LIMIT ?", (max(1, int(limit)),)
        ).fetchall()
        return [_row_to_dict(r) for r in rows if r is not None]  # type: ignore[misc]
    finally:
        conn.close()


def update_plan_step(
    task_id: str,
    current_step: int,
    plan: list[str] | None = None,
    status: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            raise ValueError(f"Task not found: {task_id}")
        new_plan = json.dumps(plan) if plan is not None else row["plan_json"]
        new_status = status if status is not None else row["status"]
        conn.execute(
            "UPDATE tasks SET plan_json = ?, current_step = ?, status = ?, updated_at = ? WHERE id = ?",
            (new_plan, max(0, int(current_step)), new_status, _utc_now(), task_id),
        )
        conn.commit()
        return _row_to_dict(conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())  # type: ignore[return-value]
    finally:
        conn.close()


def backup_before_edit(
    task_id: str,
    file_path: str | Path,
    backup_root: Path | None = None,
) -> dict[str, str]:
    """Create a pre-edit backup copy outside the Git repo and return before-hash metadata."""
    cpath = pol.canonicalize_path(file_path)
    if pol.is_protected_path(cpath):
        raise PermissionError(f"Protected path cannot be backed up/edited by task engine: {cpath}")

    before_hash = sha256_file(cpath)
    root = pol.canonicalize_path(backup_root or TASK_BACKUPS_ROOT)
    if pol._is_within(root, pol.REPO_ROOT):
        raise ValueError(f"Backup directory must stay outside Git repo: {root}")

    backup_str = ""
    if cpath.exists() and cpath.is_file():
        tdir = root / task_id
        tdir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        dest = tdir / f"{stamp}_{cpath.name}.bak"
        shutil.copy2(cpath, dest)
        backup_str = str(dest)

    return {
        "path": str(cpath),
        "before_sha256": before_hash,
        "backup_path": backup_str,
    }


def record_file_edit(
    task_id: str,
    file_path: str | Path,
    before_sha256: str,
    backup_path: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    cpath = pol.canonicalize_path(file_path)
    key = str(cpath)
    after_hash = sha256_file(cpath)

    conn = _connect(db_path)
    try:
        task = _row_to_dict(conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())
        if not task:
            raise ValueError(f"Task not found: {task_id}")

        modified = list(task["modified_files"])
        if key not in modified:
            modified.append(key)

        hashes = dict(task["file_hashes"])
        prev = hashes.get(key)
        hashes[key] = {
            "before": prev["before"] if isinstance(prev, dict) and "before" in prev else before_sha256,
            "after": after_hash,
        }

        backups = list(task["backup_paths"])
        if backup_path and backup_path not in backups:
            backups.append(backup_path)

        conn.execute(
            """
            UPDATE tasks
            SET modified_files_json = ?, file_hashes_json = ?, backup_paths_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (json.dumps(modified), json.dumps(hashes), json.dumps(backups), _utc_now(), task_id),
        )
        conn.commit()
        return _row_to_dict(conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())  # type: ignore[return-value]
    finally:
        conn.close()


def _signature_for_items(tool: str, items: list[dict[str, str]]) -> str:
    if not items:
        return ""
    canonical = sorted(
        (
            str(it.get("id", "")).strip(),
            str(it.get("kind", "")).strip(),
            str(it.get("message", "")).strip().splitlines()[0][:200] if it.get("message") else "",
        )
        for it in items
    )
    blob = json.dumps({"tool": tool, "items": canonical}, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def parse_junit_xml(xml_path: str | Path) -> dict[str, Any]:
    """Parse pytest --junitxml output into a structured result with a deterministic failure signature."""
    p = Path(xml_path)
    if not p.exists():
        sig = _signature_for_items("pytest", [{"id": "junit", "kind": "missing_xml", "message": str(p)}])
        return {
            "tool": "pytest",
            "passed": False,
            "total": 0,
            "failures": 0,
            "errors": 1,
            "failed_items": [{"id": "junit", "kind": "missing_xml", "message": f"JUnit XML missing: {p}"}],
            "failure_signature": sig,
            "summary": "pytest failed: JUnit XML report missing",
        }

    root = ET.parse(p).getroot()
    total = 0
    failed_items: list[dict[str, str]] = []
    failures = 0
    errors = 0

    for tc in root.iter("testcase"):
        total += 1
        cid = f"{tc.attrib.get('classname', '')}::{tc.attrib.get('name', '')}".strip(":")
        fail_el = tc.find("failure")
        err_el = tc.find("error")
        if fail_el is not None:
            failures += 1
            msg = fail_el.attrib.get("message") or (fail_el.text or "").strip()
            failed_items.append({"id": cid, "kind": fail_el.attrib.get("type", "failure"), "message": msg[:300]})
        elif err_el is not None:
            errors += 1
            msg = err_el.attrib.get("message") or (err_el.text or "").strip()
            failed_items.append({"id": cid, "kind": err_el.attrib.get("type", "error"), "message": msg[:300]})

    passed = total > 0 and failures == 0 and errors == 0
    sig = _signature_for_items("pytest", failed_items) if not passed else ""
    if passed:
        summary = f"pytest PASSED: {total}/{total} tests"
    elif total == 0:
        sig = _signature_for_items("pytest", [{"id": "collection", "kind": "no_tests", "message": "0 tests collected"}])
        summary = "pytest FAILED: 0 tests collected"
    else:
        first_id = failed_items[0]["id"] if failed_items else "unknown"
        summary = f"pytest FAILED: {failures} failed, {errors} errors of {total} (first: {first_id})"

    return {
        "tool": "pytest",
        "passed": passed,
        "total": total,
        "failures": failures,
        "errors": errors,
        "failed_items": failed_items,
        "failure_signature": sig,
        "summary": summary,
    }


def parse_cargo_json(ndjson_text: str) -> dict[str, Any]:
    """Parse Cargo JSON lines (compiler-message errors and JSON test events)."""
    failed_items: list[dict[str, str]] = []
    passed_tests = 0
    saw_json = False

    for raw in (ndjson_text or "").splitlines():
        line = raw.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        saw_json = True

        reason = obj.get("reason")
        if reason == "compiler-message":
            msg = obj.get("message") or {}
            if msg.get("level") == "error":
                code = (msg.get("code") or {}).get("code") or "compile_error"
                spans = msg.get("spans") or []
                loc = f"{spans[0].get('file_name', '')}:{spans[0].get('line_start', '')}" if spans else "cargo"
                failed_items.append({"id": loc, "kind": str(code), "message": str(msg.get("message", ""))[:300]})
        elif obj.get("type") == "test":
            ev = obj.get("event")
            if ev == "ok":
                passed_tests += 1
            elif ev == "failed":
                failed_items.append({
                    "id": str(obj.get("name", "test")),
                    "kind": "test_failed",
                    "message": str(obj.get("stdout", "") or "failed")[:300],
                })

    passed = saw_json and len(failed_items) == 0
    if not saw_json:
        failed_items.append({"id": "cargo", "kind": "no_json", "message": "No Cargo JSON output received"})
    sig = _signature_for_items("cargo", failed_items) if not passed else ""
    summary = (
        f"cargo test PASSED ({passed_tests} tests)"
        if passed
        else f"cargo FAILED: {len(failed_items)} issue(s) (first: {failed_items[0]['id']})"
    )
    return {
        "tool": "cargo",
        "passed": passed,
        "passed_tests": passed_tests,
        "failed_items": failed_items,
        "failure_signature": sig,
        "summary": summary,
    }


def run_structured_pytest(
    workspace: str | Path,
    targets: list[str] | None = None,
    python_exe: str | None = None,
    timeout_s: int = 60,
) -> dict[str, Any]:
    ws = pol.canonicalize_path(workspace)
    py = python_exe or sys.executable
    with tempfile.TemporaryDirectory(prefix="ash_junit_") as td:
        xml_out = Path(td) / "junit.xml"
        cmd = [py, "-m", "pytest", f"--junitxml={xml_out}", "-q"] + list(targets or [])
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(ws),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
                creationflags=0x08000000 if os.name == "nt" else 0,
            )
        except subprocess.TimeoutExpired:
            sig = _signature_for_items("pytest", [{"id": "timeout", "kind": "timeout", "message": f"{timeout_s}s"}])
            return {
                "tool": "pytest",
                "passed": False,
                "total": 0,
                "failures": 0,
                "errors": 1,
                "failed_items": [{"id": "timeout", "kind": "timeout", "message": f"pytest timed out after {timeout_s}s"}],
                "failure_signature": sig,
                "summary": f"pytest FAILED: timed out after {timeout_s}s",
            }
        result = parse_junit_xml(xml_out)
        if proc.returncode != 0 and result["passed"]:
            sig = _signature_for_items("pytest", [{"id": "exit", "kind": "nonzero", "message": f"rc={proc.returncode}"}])
            result["passed"] = False
            result["failure_signature"] = sig
            result["summary"] = f"pytest FAILED: exit code {proc.returncode}"
        return result


def record_test_result(
    task_id: str,
    test_result: dict[str, Any],
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Persist structured test outcome and enforce the 3-retry cap per identical failure."""
    conn = _connect(db_path)
    try:
        task = _row_to_dict(conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())
        if not task:
            raise ValueError(f"Task not found: {task_id}")

        passed = bool(test_result.get("passed"))
        summary = str(test_result.get("summary") or "")[:400]
        sig = str(test_result.get("failure_signature") or "")
        retries = dict(task["retry_counts"])

        should_stop = False
        same_count = 0
        if passed:
            new_status = "needs_review"
            sig = ""
        else:
            if not sig:
                sig = _signature_for_items(str(test_result.get("tool", "test")), [{"id": "err", "kind": "fail", "message": summary}])
            same_count = int(retries.get(sig, 0)) + 1
            retries[sig] = same_count
            if same_count >= MAX_SAME_FAILURE_RETRIES:
                new_status = "blocked_retries"
                should_stop = True
            else:
                new_status = "active"

        conn.execute(
            """
            UPDATE tasks
            SET status = ?, retry_counts_json = ?, last_failure_sig = ?,
                last_test_passed = ?, last_test_summary = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_status, json.dumps(retries), sig, 1 if passed else 0, summary, _utc_now(), task_id),
        )
        conn.commit()
        updated = _row_to_dict(conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())
        return {
            "task": updated,
            "status": new_status,
            "passed": passed,
            "failure_signature": sig,
            "same_failure_count": same_count,
            "should_stop": should_stop,
            "summary": summary,
        }
    finally:
        conn.close()


def prepare_resume(task_id: str | None = None, db_path: Path | None = None) -> dict[str, Any]:
    """Inspect active task before resuming; flag any file changed manually since Ash last edited it."""
    task = get_task(task_id, db_path=db_path)
    if not task:
        return {"found": False, "task": None, "drift_files": [], "needs_confirmation": False, "message": "No active task found."}

    drift_files: list[dict[str, str]] = []
    for fpath, info in (task.get("file_hashes") or {}).items():
        expected_after = str((info or {}).get("after") or "")
        live_hash = sha256_file(fpath)
        if live_hash != expected_after:
            drift_files.append({
                "path": fpath,
                "expected_after": expected_after,
                "current": live_hash or "(deleted)",
            })

    needs_confirm = len(drift_files) > 0
    if needs_confirm:
        names = ", ".join(Path(d["path"]).name for d in drift_files)
        msg = f"Files modified externally since last step ({names}). Ask user before continuing task {task['id']}."
    else:
        msg = f"Task {task['id']} verified clean (status={task['status']}). Ready to continue."

    return {
        "found": True,
        "task": task,
        "drift_files": drift_files,
        "needs_confirmation": needs_confirm,
        "message": msg,
    }


def mark_reviewed_done(task_id: str, db_path: Path | None = None) -> dict[str, Any]:
    """Mark a task 'done' only after tests pass and user has reviewed changes (never auto-commits)."""
    conn = _connect(db_path)
    try:
        task = _row_to_dict(conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())
        if not task:
            raise ValueError(f"Task not found: {task_id}")
        if not task["last_test_passed"]:
            raise ValueError("Cannot mark task done: tests have not passed yet.")
        conn.execute(
            "UPDATE tasks SET status = 'done', updated_at = ? WHERE id = ?",
            (_utc_now(), task_id),
        )
        conn.commit()
        return _row_to_dict(conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())  # type: ignore[return-value]
    finally:
        conn.close()


def format_task_summary(task: dict[str, Any]) -> str:
    plan = task.get("plan") or []
    step_str = f"{task.get('current_step', 0)}/{len(plan)}" if plan else str(task.get("current_step", 0))
    return (
        f"Task {task['id']} [{task['status']}]\n"
        f"  Goal: {task['goal']}\n"
        f"  Step: {step_str} | Files modified: {len(task.get('modified_files') or [])} | Backups: {len(task.get('backup_paths') or [])}\n"
        f"  Last test: {task.get('last_test_summary') or '(none)'}"
    )



def save_note(content: str, tag: str = "general", db_path: Path | None = None) -> dict[str, Any]:
    text = str(content or "").strip()
    if not text:
        raise ValueError("Note content cannot be empty.")
    clean_tag = str(tag or "general").strip().lower() or "general"
    now = _utc_now()
    conn = _connect(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO notes (tag, content, created_at) VALUES (?, ?, ?)",
            (clean_tag, text, now),
        )
        conn.commit()
        return {"id": int(cur.lastrowid), "tag": clean_tag, "content": text, "created_at": now}
    finally:
        conn.close()


def list_notes(limit: int = 10, db_path: Path | None = None) -> list[dict[str, Any]]:
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT id, tag, content, created_at FROM notes ORDER BY id DESC LIMIT ?",
            (max(1, int(limit)),),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def search_notes(query: str, limit: int = 10, db_path: Path | None = None) -> list[dict[str, Any]]:
    q = str(query or "").strip()
    if not q:
        return list_notes(limit=limit, db_path=db_path)
    like = f"%{q}%"
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT id, tag, content, created_at FROM notes "
            "WHERE content LIKE ? OR tag LIKE ? ORDER BY id DESC LIMIT ?",
            (like, like, max(1, int(limit))),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


if __name__ == "__main__":
    active = get_task()
    print(format_task_summary(active) if active else "No active ASH tasks.")

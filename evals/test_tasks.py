import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, r"C:\Users\krish\ASH-AI\src")
import ash_policy as pol
import ash_tasks as tasks


def test_task_persists_plan_and_step_across_reopen(tmp_path):
    db = tmp_path / "tasks.db"
    t = tasks.create_task("Fix parser edge case", plan=["Inspect", "Patch", "Run pytest"], workspace=tmp_path, db_path=db)
    tasks.update_plan_step(t["id"], current_step=1, db_path=db)

    reloaded = tasks.get_task(db_path=db)
    assert reloaded is not None
    assert reloaded["id"] == t["id"]
    assert reloaded["goal"] == "Fix parser edge case"
    assert reloaded["plan"] == ["Inspect", "Patch", "Run pytest"]
    assert reloaded["current_step"] == 1
    assert reloaded["status"] == "active"


def test_backup_outside_repo_hashes_and_protected_refusal(tmp_path):
    db = tmp_path / "tasks.db"
    broot = tmp_path / "external_backups"
    target = tmp_path / "demo.py"
    target.write_text("x = 1\n", encoding="utf-8")

    t = tasks.create_task("Update demo.py", workspace=tmp_path, db_path=db)
    meta = tasks.backup_before_edit(t["id"], target, backup_root=broot)
    assert meta["backup_path"] and Path(meta["backup_path"]).exists()
    assert not pol._is_within(Path(meta["backup_path"]), pol.REPO_ROOT)

    target.write_text("x = 2\n", encoding="utf-8")
    updated = tasks.record_file_edit(t["id"], target, meta["before_sha256"], meta["backup_path"], db_path=db)
    hashes = updated["file_hashes"][meta["path"]]
    assert hashes["before"] != hashes["after"]
    assert hashes["after"] == tasks.sha256_file(target)

    with pytest.raises(PermissionError):
        tasks.backup_before_edit(t["id"], pol.REPO_SRC / "ash_policy.py", backup_root=broot)


def test_parse_junit_xml_and_cargo_json(tmp_path):
    xml_file = tmp_path / "report.xml"
    xml_file.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<testsuite name="pytest" tests="2" failures="1" errors="0">'
        '  <testcase classname="test_app" name="test_ok"/>'
        '  <testcase classname="test_app" name="test_bug">'
        '    <failure type="AssertionError" message="expected 4 got 5">trace</failure>'
        '  </testcase>'
        '</testsuite>',
        encoding="utf-8",
    )
    jres = tasks.parse_junit_xml(xml_file)
    assert jres["passed"] is False
    assert jres["total"] == 2 and jres["failures"] == 1
    assert len(jres["failure_signature"]) == 16

    cargo_ndjson = "\n".join([
        '{"reason":"compiler-message","message":{"level":"error","code":{"code":"E0308"},"message":"mismatched types","spans":[{"file_name":"src/main.rs","line_start":12}]}}',
        '{"type":"test","event":"failed","name":"tests::it_works","stdout":"assertion failed"}',
    ])
    cres = tasks.parse_cargo_json(cargo_ndjson)
    assert cres["passed"] is False
    assert len(cres["failed_items"]) == 2
    assert len(cres["failure_signature"]) == 16


def test_retry_cap_counts_identical_failure_only(tmp_path):
    db = tmp_path / "tasks.db"
    t = tasks.create_task("Repair failing test", workspace=tmp_path, db_path=db)

    fail_a = {"tool": "pytest", "passed": False, "failure_signature": "sig_aaa", "summary": "fail A"}
    fail_b = {"tool": "pytest", "passed": False, "failure_signature": "sig_bbb", "summary": "fail B"}

    r1 = tasks.record_test_result(t["id"], fail_a, db_path=db)
    assert r1["should_stop"] is False and r1["same_failure_count"] == 1

    r_other = tasks.record_test_result(t["id"], fail_b, db_path=db)
    assert r_other["should_stop"] is False and r_other["same_failure_count"] == 1

    r2 = tasks.record_test_result(t["id"], fail_a, db_path=db)
    assert r2["should_stop"] is False and r2["same_failure_count"] == 2

    r3 = tasks.record_test_result(t["id"], fail_a, db_path=db)
    assert r3["should_stop"] is True
    assert r3["same_failure_count"] == 3
    assert r3["status"] == "blocked_retries"


def test_continue_task_flags_manual_file_modification(tmp_path):
    db = tmp_path / "tasks.db"
    broot = tmp_path / "backups"
    f = tmp_path / "module.py"
    f.write_text("v = 1\n", encoding="utf-8")

    t = tasks.create_task("Refactor module.py", workspace=tmp_path, db_path=db)
    meta = tasks.backup_before_edit(t["id"], f, backup_root=broot)
    f.write_text("v = 2\n", encoding="utf-8")
    tasks.record_file_edit(t["id"], f, meta["before_sha256"], meta["backup_path"], db_path=db)

    clean = tasks.prepare_resume(t["id"], db_path=db)
    assert clean["found"] is True and clean["needs_confirmation"] is False

    # User edits the file manually outside Ash
    f.write_text("v = 999  # manual user edit\n", encoding="utf-8")
    drifted = tasks.prepare_resume(t["id"], db_path=db)
    assert drifted["needs_confirmation"] is True
    assert len(drifted["drift_files"]) == 1
    assert "module.py" in drifted["message"]


def test_done_requires_passing_tests_and_explicit_review_without_git(tmp_path):
    db = tmp_path / "tasks.db"
    t = tasks.create_task("Add helper", workspace=tmp_path, db_path=db)

    with pytest.raises(ValueError, match="tests have not passed"):
        tasks.mark_reviewed_done(t["id"], db_path=db)

    with patch("subprocess.run") as m_sub:
        res = tasks.record_test_result(
            t["id"],
            {"tool": "pytest", "passed": True, "failure_signature": "", "summary": "pytest PASSED: 3/3 tests"},
            db_path=db,
        )
        assert res["status"] == "needs_review"
        done_task = tasks.mark_reviewed_done(t["id"], db_path=db)
        assert done_task["status"] == "done"
        m_sub.assert_not_called()


def test_save_list_and_search_notes(tmp_path):
    import ash_tasks
    db = tmp_path / "tasks.db"
    n1 = ash_tasks.save_note("Study Nimzowitsch-Larsen opening", tag="chess", db_path=db)
    n2 = ash_tasks.save_note("Check Ollama VRAM usage", tag="ash", db_path=db)
    assert n1["id"] < n2["id"]
    all_notes = ash_tasks.list_notes(limit=5, db_path=db)
    assert len(all_notes) == 2
    assert all_notes[0]["tag"] == "ash"
    hits = ash_tasks.search_notes("Nimzowitsch", db_path=db)
    assert len(hits) == 1 and hits[0]["tag"] == "chess"

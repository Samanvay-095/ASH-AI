import sys
from pathlib import Path

SRC = Path(r"C:\Users\krish\ASH-AI\src")
sys.path.insert(0, str(SRC))

import ash_policy as pol
import ash_roles as roles


def _base_ctx(tmp_path: Path) -> pol.PolicyContext:
    return pol.PolicyContext(
        turn_id="step2",
        task_id="task-step2",
        allowed_roots=(pol.REPO_ROOT, tmp_path),
        audit_db=tmp_path / "audit.db",
    )


def test_four_core_role_files_exist_with_do_and_never_rules():
    loaded = roles.list_roles()
    names = {r.name for r in loaded}
    assert names == {"architect", "coder", "reviewer", "debugger"}
    for spec in loaded:
        low = spec.instructions.lower()
        assert "what this role does" in low
        assert "must never do" in low


def test_role_tool_limits_enforced_in_python(tmp_path):
    ctx = _base_ctx(tmp_path)
    sample_file = str(tmp_path / "demo.py")

    # Architect and coder are strictly read-only in Python policy
    for rname in ("architect", "coder"):
        assert roles.authorize_role_action(rname, "read_file", {"path": sample_file}, base_ctx=ctx).action == "AUTO"
        assert roles.authorize_role_action(rname, "write_file", {"path": sample_file}, base_ctx=ctx).action == "DENY"
        assert roles.authorize_role_action(rname, "delete_file", {"path": sample_file}, base_ctx=ctx).action == "DENY"
        assert roles.authorize_role_action(rname, "run_cmd", {"cmd": "pytest"}, base_ctx=ctx).action == "DENY"
        assert roles.authorize_role_action(rname, "git_commit", {}, base_ctx=ctx).action == "DENY"

    # Reviewer and debugger can run pytest via run_cmd, but cannot write/delete/commit
    for rname in ("reviewer", "debugger"):
        assert roles.authorize_role_action(rname, "run_cmd", {"cmd": "pytest"}, base_ctx=ctx).action == "AUTO"
        assert roles.authorize_role_action(rname, "write_file", {"path": sample_file}, base_ctx=ctx).action == "DENY"
        assert roles.authorize_role_action(rname, "delete_file", {"path": sample_file}, base_ctx=ctx).action == "DENY"
        assert roles.authorize_role_action(rname, "git_push", {}, base_ctx=ctx).action == "DENY"


def test_reviewer_scans_diff_for_except_pass_and_bare_except():
    bad_inline = (
        "--- a/src/sample.py\n"
        "+++ b/src/sample.py\n"
        "@@ -1,2 +1,5 @@\n"
        " def f():\n"
        "+    try:\n"
        "+        return 1\n"
        "+    except Exception: pass\n"
    )
    v1 = roles.scan_diff_for_violations(bad_inline)
    assert any("silent handler" in v for v in v1)

    bad_multiline = (
        "--- a/src/sample.py\n"
        "+++ b/src/sample.py\n"
        "@@ -1,2 +1,6 @@\n"
        " def f():\n"
        "+    try:\n"
        "+        return 1\n"
        "+    except ValueError:\n"
        "+        # swallow\n"
        "+        pass\n"
    )
    v2 = roles.scan_diff_for_violations(bad_multiline)
    assert any("except: pass" in v for v in v2)

    bad_bare = (
        "--- a/src/sample.py\n"
        "+++ b/src/sample.py\n"
        "@@ -1,2 +1,5 @@\n"
        " def f():\n"
        "+    try:\n"
        "+        return 1\n"
        "+    except:\n"
        "+        return 0\n"
    )
    v3 = roles.scan_diff_for_violations(bad_bare)
    assert any("bare except" in v for v in v3)

    # Removing an old except: pass should NOT trigger a violation
    clean_fix = (
        "--- a/src/sample.py\n"
        "+++ b/src/sample.py\n"
        "@@ -1,4 +1,4 @@\n"
        " try:\n"
        "     do_work()\n"
        "-except: pass\n"
        "+except ValueError as exc:\n"
        "+    return str(exc)\n"
    )
    assert roles.scan_diff_for_violations(clean_fix) == []


def test_reviewer_blocks_done_when_tests_fail_even_if_llm_says_done(tmp_path):
    ctx = _base_ctx(tmp_path)
    clean_diff = (
        "--- a/src/demo.py\n"
        "+++ b/src/demo.py\n"
        "@@ -1,1 +1,1 @@\n"
        "-x = 1\n"
        "+x = 2\n"
    )

    def fake_council(prompt, mode="council"):
        return {"ok": True, "answers": {"Ollama": "DONE - looks great!"}, "best_answer": "DONE - looks great!"}

    def failing_pytest(workspace):
        return {"passed": False, "summary": "1 failed, 827 passed", "failed_items": [{"id": "test_demo::test_x"}]}

    res = roles.run_reviewer(
        clean_diff,
        workspace=tmp_path,
        base_ctx=ctx,
        test_fn=failing_pytest,
        council_fn=fake_council,
    )
    assert res["verdict"] == "BLOCKED"
    assert res["done"] is False
    assert res["tests_ran"] is True
    assert res["tests_passed"] is False
    assert any("pytest failed" in r for r in res["reasons"])


def test_reviewer_blocks_done_on_except_pass_even_if_tests_pass(tmp_path):
    ctx = _base_ctx(tmp_path)
    bad_diff = (
        "--- a/src/demo.py\n"
        "+++ b/src/demo.py\n"
        "@@ -1,1 +1,4 @@\n"
        "+try:\n"
        "+    x = 1\n"
        "+except Exception:\n"
        "+    pass\n"
    )
    passing_pytest = lambda ws: {"passed": True, "summary": "828 passed", "failed_items": []}
    res = roles.run_reviewer(bad_diff, workspace=tmp_path, base_ctx=ctx, test_fn=passing_pytest)
    assert res["verdict"] == "BLOCKED"
    assert res["done"] is False
    assert res["violations"]


def test_coder_diff_only_applies_through_gate_with_bak_backup(tmp_path):
    ctx = _base_ctx(tmp_path)
    target = tmp_path / "calc.py"
    target.write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")

    # Non-diff output is rejected before touching disk
    bad = roles.apply_coder_diff(
        target,
        "def add(a, b):\n    return a + b\n",
        "bad raw rewrite",
        base_ctx=ctx,
        confirm_fn=lambda s, d: True,
        test_fn=lambda ws: {"passed": True, "summary": "ok", "failed_items": []},
        sync_runtime=False,
    )
    assert bad["applied"] is False
    assert "unified diff" in bad["reason"].lower()

    # Valid unified diff applies through ash_self_mod with .bak backup
    good_diff = (
        "```diff\n"
        "--- a/calc.py\n"
        "+++ b/calc.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def add(a, b):\n"
        "-    return a - b\n"
        "+    return a + b\n"
        "```\n"
    )
    ok = roles.apply_coder_diff(
        target,
        good_diff,
        "fix add()",
        base_ctx=ctx,
        confirm_fn=lambda s, d: True,
        test_fn=lambda ws: {"passed": True, "summary": "1 passed", "failed_items": []},
        sync_runtime=False,
    )
    assert ok["ok"] is True
    assert ok["applied"] is True
    assert len(ok["backups"]) == 1
    assert Path(ok["backups"][0]).suffix == ".bak"
    assert "return a + b" in target.read_text(encoding="utf-8")


def test_role_chain_enforces_loop_cap_and_blocks_done_on_failing_tests(tmp_path):
    ctx = _base_ctx(tmp_path)
    target = tmp_path / "demo.py"
    target.write_text("val = 1\n", encoding="utf-8")

    diff_reply = (
        "--- a/demo.py\n"
        "+++ b/demo.py\n"
        "@@ -1,1 +1,1 @@\n"
        "-val = 1\n"
        "+val = 2\n"
    )

    def fake_council(prompt, mode="council"):
        if "[ROLE: Coder" in prompt:
            return {"ok": True, "answers": {"Ollama": diff_reply}, "best_answer": diff_reply}
        return {"ok": True, "answers": {"Ollama": "DONE"}, "best_answer": "DONE"}

    always_fail = lambda ws: {"passed": False, "summary": "1 failed", "failed_items": [{"id": "test_val"}]}

    # Requesting 10 retries must be clamped to MAX_RETRIES (2) -> max 3 total attempts
    out = roles.run_role_chain(
        "update val to 2",
        target,
        max_retries=10,
        base_ctx=ctx,
        council_fn=fake_council,
        confirm_fn=lambda s, d: True,
        test_fn=always_fail,
        sync_runtime=False,
    )
    assert out["verdict"] == "BLOCKED"
    assert out["done"] is False
    assert out["max_attempts"] == 1 + roles.MAX_RETRIES
    assert out["attempts_run"] == 1 + roles.MAX_RETRIES
    # Because self-mod rolls back on test failure, file stays unchanged
    assert target.read_text(encoding="utf-8") == "val = 1\n"

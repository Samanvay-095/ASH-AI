import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Users\krish\ASH-AI\src")))
import ash_policy as pol
import ash_self_mod


def test_self_mod_blocks_protected_files(tmp_path):
    ctx = pol.PolicyContext(turn_id="sm-prot", audit_db=tmp_path / "audit.db")
    for prot in (
        pol.REPO_SRC / "ash_policy.py",
        pol.REPO_SRC / "ash_self_mod.py",
        pol.REPO_ROOT / ".env",
        pol.REPO_ROOT / "evals" / "test_policy.py",
    ):
        res = ash_self_mod.propose_and_apply_edit(
            prot, "# bad", "try protected", ctx=ctx, confirm_fn=lambda s, d: True
        )
        assert not res["ok"] and not res["applied"]
        assert "protected" in res["reason"].lower()


def test_self_mod_requires_approval(tmp_path):
    f = tmp_path / "demo.py"
    f.write_text("x = 1\n", encoding="utf-8")
    ctx = pol.PolicyContext(turn_id="sm-no", allowed_roots=(tmp_path,), audit_db=tmp_path / "audit.db")
    res = ash_self_mod.propose_and_apply_edit(
        f, "x = 2\n", "change x", ctx=ctx, confirm_fn=lambda s, d: False, sync_runtime=False
    )
    assert not res["ok"] and not res["applied"]
    assert f.read_text(encoding="utf-8") == "x = 1\n"


def test_self_mod_applies_creates_dated_backup_and_rolls_back_on_new_failure(tmp_path):
    f = tmp_path / "demo.py"
    f.write_text("x = 1\n", encoding="utf-8")
    ctx = pol.PolicyContext(turn_id="sm-rb", allowed_roots=(tmp_path,), audit_db=tmp_path / "audit.db")

    # 1. Rollback on new test failure
    res_fail = ash_self_mod.propose_and_apply_edit(
        f,
        "x = 2\n",
        "break test",
        ctx=ctx,
        baseline_failures={"test_old_fail"},
        confirm_fn=lambda s, d: True,
        test_fn=lambda ws: {
            "passed": False,
            "failed_items": [{"id": "test_new_regression"}],
            "summary": "1 failed",
        },
        sync_runtime=False,
    )
    assert not res_fail["ok"] and res_fail["rolled_back"]
    assert f.read_text(encoding="utf-8") == "x = 1\n"
    assert len(res_fail["backups"]) == 1 and Path(res_fail["backups"][0]).exists()

    # 2. Keep edit when only pre-existing baseline failure occurs
    res_ok = ash_self_mod.propose_and_apply_edit(
        f,
        "x = 3\n",
        "valid update",
        ctx=ctx,
        baseline_failures={"test_old_fail"},
        confirm_fn=lambda s, d: True,
        test_fn=lambda ws: {
            "passed": False,
            "failed_items": [{"id": "test_old_fail"}],
            "summary": "only baseline failed",
        },
        sync_runtime=False,
    )
    assert res_ok["ok"] and res_ok["applied"] and not res_ok["rolled_back"]
    assert f.read_text(encoding="utf-8") == "x = 3\n"
    assert res_ok["backups"][0] != res_fail["backups"][0]

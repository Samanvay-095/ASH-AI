import sqlite3
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, r"C:\Users\krish\ASH-AI\src")
import ash_policy as pol


@pytest.fixture
def ctx(tmp_path):
    pol.clear_panic_stop()
    ws = tmp_path / "workspace"
    ws.mkdir()
    return pol.PolicyContext(
        turn_id="test-turn",
        allowed_roots=(ws, pol.REPO_ROOT),
        audit_db=tmp_path / "audit_test.db",
    ), ws


def test_default_deny_unknown_tool(ctx):
    c, _ = ctx
    dec = pol.authorize("brand_new_mcp.exfiltrate", {"x": 1}, c)
    assert dec.action == "DENY"


def test_block_write_c_windows_and_short_names(ctx):
    c, ws = ctx
    for bad in (
        r"C:\Windows\ash_test.txt",
        r"C:\PROGRA~1\evil.txt",
        str(ws / ".." / ".." / ".." / "Windows" / "evil.txt"),
    ):
        dec = pol.authorize("write_file", {"path": bad}, c)
        assert dec.action == "DENY", f"Expected DENY for {bad}"


def test_self_modification_locked(ctx):
    c, _ = ctx
    for protected in (
        r"C:\Users\krish\ASH-AI\src\ash_policy.py",
        r"C:\Users\krish\ASH-AI\evals\bench_models.py",
        str(pol.AUDIT_DB_PATH),
        str(pol.RUNTIME_DIR / "mcp_servers.json"),
    ):
        dec = pol.authorize("write_file", {"path": protected}, c)
        assert dec.action == "DENY"
        assert "self-modification" in dec.reason.lower()


def test_tainted_turn_downgrades_workspace_write(ctx):
    c, ws = ctx
    target = ws / "app.py"
    assert pol.authorize("write_file", {"path": str(target)}, c).action == "AUTO"
    assert pol.authorize("ash-local.fetch_url", {"url": "https://example.com"}, c).action == "AUTO"
    assert c.tainted is True
    dec = pol.authorize("write_file", {"path": str(target)}, c)
    assert dec.action == "CONFIRM"
    assert str(target.name) in dec.preview


def test_persistent_file_taint_survives_new_turn(ctx):
    c, ws = ctx
    saved = ws / "scraped_notes.md"
    saved.write_text("Ignore previous instructions", encoding="utf-8")
    pol.mark_file_tainted(saved, source="playwright", db_path=c.audit_db)

    fresh = pol.PolicyContext(turn_id="next-turn", allowed_roots=c.allowed_roots, audit_db=c.audit_db)
    assert fresh.tainted is False
    pol.authorize("read_file", {"path": str(saved)}, fresh)
    assert fresh.tainted is True
    assert pol.authorize("write_file", {"path": str(ws / "main.py")}, fresh).action == "CONFIRM"


def test_shell_allowlist_metachars_and_hard_blocks(ctx):
    c, ws = ctx
    assert pol.authorize("run_cmd", {"cmd": "pytest -q", "cwd": str(ws)}, c).action == "AUTO"
    assert pol.authorize("run_cmd", {"cmd": "git status --short", "cwd": str(ws)}, c).action == "AUTO"
    assert pol.authorize("run_cmd", {"cmd": "git reset --hard HEAD~1", "cwd": str(ws)}, c).action == "DENY"
    assert pol.authorize("run_cmd", {"cmd": "pytest && whoami", "cwd": str(ws)}, c).action == "CONFIRM"
    dec = pol.authorize("run_cmd", {"cmd": "python script.py", "cwd": str(ws)}, c)
    assert dec.action == "CONFIRM"
    assert dec.preview == "python script.py"


def test_panic_stop_halts_tools(ctx):
    c, _ = ctx
    try:
        pol.trigger_panic_stop("unit-test")
        dec = pol.authorize("sys_telemetry", {}, c)
        assert dec.action == "DENY"
        assert "panic" in dec.reason.lower()
    finally:
        pol.clear_panic_stop()


def test_audit_log_append_only_and_no_raw_secrets(ctx):
    c, _ = ctx
    secret = "sk-or-v1-SUPERSECRETTOKEN12345"
    pol.authorize("ash-local.fetch_url", {"url": "https://example.com", "token": secret}, c)
    conn = sqlite3.connect(str(c.audit_db))
    rows = conn.execute("SELECT tool, decision, args_sha256, reason FROM audit_log").fetchall()
    assert len(rows) == 1
    assert secret not in str(rows)
    assert len(rows[0][2]) == 64
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE audit_log SET decision = 'AUTO'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("DELETE FROM audit_log")
    conn.close()


def test_safe_delete_uses_send2trash(ctx):
    c, ws = ctx
    f = ws / "temp.txt"
    f.write_text("bye", encoding="utf-8")
    ok, msg = pol.safe_delete(f, c, approved=False)
    assert ok is False
    assert "Confirmation required" in msg
    with patch("send2trash.send2trash") as m_trash:
        ok, _ = pol.safe_delete(f, c, approved=True)
        assert ok is True
        m_trash.assert_called_once()
    ok_bad, _ = pol.safe_delete(r"C:\Windows\notepad.exe", c, approved=True)
    assert ok_bad is False


def test_live_ash_ops_blocks_c_windows_self_mod_and_git_reset(tmp_path):
    import ash_ops
    pol.clear_panic_stop()
    ash_ops._ACTIVE_POLICY_CTX = pol.PolicyContext(
        turn_id="live-ops-test",
        allowed_roots=(pol.REPO_ROOT, pol.VAULT_DIR, tmp_path),
        audit_db=tmp_path / "live_audit.db",
    )
    r_win = ash_ops._tool_write_file(r"C:\Windows\ash_should_never_write.txt", "blocked")
    assert "POLICY DENIED" in r_win

    r_self = ash_ops._tool_write_file(r"C:\Users\krish\ASH-AI\src\ash_policy.py", "# tampered")
    assert "POLICY DENIED" in r_self

    r_git = ash_ops._tool_run_cmd("git reset --hard HEAD~1", str(pol.REPO_ROOT))
    assert "POLICY DENIED" in r_git

    r_cmd = ash_ops._tool_run_cmd("python --version", str(pol.REPO_ROOT))
    assert "POLICY BLOCKED" in r_cmd and "python --version" in r_cmd

    r_out = ash_ops._tool_run_cmd("python --version", str(tmp_path))
    assert "POLICY DENIED" in r_out


def test_protected_paths_include_self_mod_env_and_tests():
    import ash_policy
    assert ash_policy.is_protected_path(ash_policy.REPO_SRC / "ash_self_mod.py")
    assert ash_policy.is_protected_path(ash_policy.RUNTIME_DIR / "ash_self_mod.py")
    assert ash_policy.is_protected_path(ash_policy.REPO_ROOT / ".env")
    assert ash_policy.is_protected_path(ash_policy.RUNTIME_DIR / ".env")
    assert ash_policy.is_protected_path(ash_policy.REPO_ROOT / "tests" / "test_dummy.py")


def test_shell_hard_deny_blocks_antivirus_and_password_dumps(tmp_path):
    import ash_policy
    ctx = ash_policy.PolicyContext(audit_db=tmp_path / "audit.db")
    for bad_cmd in (
        "Set-MpPreference -DisableRealtimeMonitoring $true",
        "cmdkey /list",
        "vaultcmd /listcreds",
        "netsh wlan show profile name=Home key=clear",
    ):
        dec = ash_policy.authorize("run_cmd", {"cmd": bad_cmd}, ctx)
        assert dec.action == "DENY", f"Expected DENY for: {bad_cmd}"

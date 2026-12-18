import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Users\krish\ASH-AI\src")))
import ash_council
import ash_devtools


def test_full_markdown_report_does_not_truncate():
    long_reply = "A" * 1200 + " END_MARKER"
    res = {
        "ok": True,
        "prompt": "Explain C++ templates",
        "privacy_locked": False,
        "answers": {"Ollama": long_reply, "Gemini": "Short reply"},
        "notes": [],
    }
    md = ash_council.format_full_council_markdown(res)
    assert "END_MARKER" in md
    assert "## Ollama" in md and "## Gemini" in md


def test_save_and_read_latest_report(tmp_path):
    assert ash_devtools.handle_dev_command("last report", reports_dir=tmp_path) == "No saved reports found yet, Master."
    p = ash_devtools.save_markdown_report("skill", "chess-prep", "# Chess\nFull report body", reports_dir=tmp_path)
    assert p.exists()
    assert ash_devtools.get_latest_report(reports_dir=tmp_path) == p
    out = ash_devtools.handle_dev_command("last report", reports_dir=tmp_path)
    assert out and p.name in out


def test_dev_triggers_status_tests_and_scoreboard(tmp_path):
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "demo.md").write_text("# Demo\n", encoding="utf-8")

    def fake_run(cmd, **kwargs):
        joined = " ".join(cmd)
        if "rev-parse" in joined:
            return types.SimpleNamespace(returncode=0, stdout="eab421b\n", stderr="")
        if "status --porcelain" in joined:
            return types.SimpleNamespace(returncode=0, stdout=" M src/ash_dispatch.py\n", stderr="")
        if "-m pytest" in joined:
            return types.SimpleNamespace(returncode=0, stdout="807 passed in 3.20s\n", stderr="")
        if "--scoreboard30" in joined:
            return types.SimpleNamespace(returncode=0, stdout="Score: 30/30\n", stderr="")
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    st = ash_devtools.handle_dev_command("ash status", repo_root=tmp_path, reports_dir=tmp_path / "reports", run_fn=fake_run)
    assert st and "commit=eab421b" in st and "dirty_files=1" in st and "skills=1" in st

    t_out = ash_devtools.handle_dev_command("run ash tests", repo_root=tmp_path, run_fn=fake_run)
    assert t_out and "[PASS]" in t_out and "807 passed" in t_out

    s_out = ash_devtools.handle_dev_command("run scoreboard", repo_root=tmp_path, run_fn=fake_run)
    assert s_out and "[PASS]" in s_out and "30/30" in s_out

    assert ash_devtools.handle_dev_command("unrelated query", repo_root=tmp_path, run_fn=fake_run) is None

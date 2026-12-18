import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Users\krish\ASH-AI\src")))
import ash_briefing


def test_build_daily_briefing_contains_local_sections():
    res = ash_briefing.build_daily_briefing(
        now=datetime.datetime(2026, 12, 19, 8, 30),
        disk_fn=lambda: "Drive C:\\ 120.5 GB free / 500.0 GB (24% free)",
        notes_fn=lambda: ["Review Nimzowitsch-Larsen lines"],
        tasks_fn=lambda: ["Submit CS-213 lab [open]"],
        status_fn=lambda: "ASH Status: commit=3c677cc | dirty_files=0",
    )
    assert res["ok"]
    assert res["notes_count"] == 1
    assert res["tasks_count"] == 1
    assert "Review Nimzowitsch-Larsen lines" in res["markdown"]
    assert "Submit CS-213 lab [open]" in res["markdown"]
    assert "120.5 GB free" in res["markdown"]


def test_handle_briefing_command_matches_and_saves_report(tmp_path):
    assert ash_briefing.handle_briefing_command("what's eating ram", reports_dir=tmp_path) is None

    fake_res = {
        "ok": True,
        "timestamp": "2026-12-19T08:30:00",
        "disk": "Drive C:\\ 100 GB free",
        "notes_count": 2,
        "tasks_count": 1,
        "markdown": "# ASH Daily Briefing\n- All good\n",
    }
    out = ash_briefing.handle_briefing_command(
        "morning briefing",
        save_report=True,
        reports_dir=tmp_path,
        briefing_fn=lambda: fake_res,
    )
    assert out and "2 notes, 1 tasks" in out
    saved = list(tmp_path.glob("*briefing-daily.md"))
    assert len(saved) == 1

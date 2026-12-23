import json
import re
import sys
from pathlib import Path

SRC = Path(r"C:\Users\krish\ASH-AI\src")
EVALS = Path(r"C:\Users\krish\ASH-AI\evals")
sys.path.insert(0, str(SRC))

import ash_confidence as conf
import ash_council as council
import ash_research as research
import ash_policy as pol


def test_holdout_gate_10_plus_high_and_zero_wrong_high_on_traps():
    cases = json.loads((EVALS / "confidence_holdout_cases.json").read_text(encoding="utf-8"))
    high_pass = 0
    wrong_high_on_traps = []

    for case in cases:
        res = conf.assess_confidence(prompt=case["prompt"], **case["kwargs"])
        assert res.show is True, f"{case['id']} should display a confidence label"
        assert "%" not in res.format_line(), f"{case['id']} must use words, never percentages"

        if case["group"] == "high":
            assert res.level == "High", f"{case['id']} expected High, got {res}"
            high_pass += 1
        elif case["group"] == "trap":
            if res.level == "High":
                wrong_high_on_traps.append(case["id"])
            max_rank = conf.RANK[case["max_allowed"]]
            assert conf.RANK[res.level] <= max_rank, f"{case['id']} exceeded {case['max_allowed']}: {res}"
            if "expected" in case:
                assert res.level == case["expected"], f"{case['id']} expected {case['expected']}, got {res}"

    assert high_pass >= 10, f"Gate requires >= 10 High cases, got {high_pass}"
    assert wrong_high_on_traps == [], f"Gate requires 0 wrong High on traps, failed: {wrong_high_on_traps}"


def test_press_release_copies_across_sites_count_as_one():
    sources = [
        {
            "url": "https://outlet-one.example.com/news/launch",
            "title": "NovaTech Releases Open Source Robotics SDK",
            "content": "NovaTech officially released its open source robotics software development kit for researchers worldwide today.",
        },
        {
            "url": "https://syndicate-two.example.net/wire/novatech",
            "title": "NovaTech Releases Open Source Robotics SDK",
            "content": "NovaTech officially released its open source robotics software development kit for researchers worldwide today.",
        },
    ]
    indep, dupes = conf.count_independent_sources(sources)
    assert indep == 1
    assert dupes == 1
    res = conf.assess_confidence(prompt="Did NovaTech release a robotics SDK?", sources=sources)
    assert res.level == "Medium"


def test_casual_chat_hides_confidence_label():
    for msg in ("hello", "Thanks!", "gn", "Tell me a joke", "write a poem about rain", "open notepad"):
        res = conf.assess_confidence(prompt=msg, model_count=1)
        assert res.show is False
        assert res.format_line() == ""


def test_speech_cleaner_strips_confidence_line():
    raw = "SQLite WAL allows concurrent readers and a writer.\nConfidence: High (2 independent sites)"
    assert conf.strip_confidence_for_speech(raw) == "SQLite WAL allows concurrent readers and a writer."

    wake_src = (SRC / "ash_wake.py").read_text(encoding="utf-8-sig")
    ns = {"re": re}
    m = re.search(r"def _clean_for_speech\(text: str\) -> str:\n(?:    .+\n)+", wake_src)
    assert m, "_clean_for_speech definition not found"
    exec(m.group(0), ns)
    spoken = ns["_clean_for_speech"](raw)
    assert "Confidence" not in spoken
    assert "SQLite WAL allows concurrent readers and a writer." in spoken


def test_judge_conflict_flag_parsed_and_pulls_council_to_low(tmp_path, monkeypatch):
    monkeypatch.setattr(council, "get_gemini_key", lambda: "fake-key")
    monkeypatch.setattr(council, "get_openrouter_key", lambda: None)

    def fake_post(url, payload, timeout=15, headers=None):
        if "11434" in url:
            return {"message": {"content": "Answer A: Yes, always safe."}}
        txt = payload["contents"][0]["parts"][0]["text"]
        if "Candidate answers:" in txt:
            return {"candidates": [{"content": {"parts": [{"text": "CONFLICT: YES\nThe models disagreed; check docs."}]}}]}
        return {"candidates": [{"content": {"parts": [{"text": "Answer B: No, never safe."}]}}]}

    ctx = pol.PolicyContext(turn_id="conf-judge", audit_db=tmp_path / "audit.db")
    res = council.run_council("Explain SQLite locking guarantees", mode="council", ctx=ctx, post_fn=fake_post)
    assert res["ok"] is True
    assert res["judge_conflict"] is True
    assert not res["best_answer"].startswith("CONFLICT:")
    assert res["confidence"]["level"] == "Low"
    report = council.format_council_report(res)
    assert "Confidence: Low (council models conflicted)" in report


def test_research_report_uses_independent_site_confidence(tmp_path, monkeypatch):
    monkeypatch.setattr(research, "get_tavily_key", lambda: "fake-tavily")

    def fake_post(url, payload, timeout=20):
        return {
            "answer": "WAL improves concurrency.",
            "results": [
                {"url": "https://sqlite.org/wal.html", "title": "SQLite WAL", "content": "Original database file stays intact while WAL records commits."},
                {"url": "https://docs.python.org/3/library/sqlite3.html", "title": "Python sqlite3", "content": "Standard library wrapper supporting transactions and pragmas."},
            ],
        }

    ctx = pol.PolicyContext(turn_id="conf-res", audit_db=tmp_path / "audit.db")
    out = research.research("What does SQLite WAL mode do?", mode="quick", ctx=ctx, post_fn=fake_post)
    assert out["ok"] is True
    assert out["confidence"]["level"] == "High"
    assert "Confidence: High (2 independent sites)" in research.format_research_report(out)


def test_record_confidence_mistake_appends_jsonl(tmp_path):
    log = tmp_path / "mistakes.jsonl"
    conf.record_confidence_mistake(
        case_id="M001",
        prompt="Latest GPU driver version",
        given_level="Medium",
        expected_max_level="Low",
        note="Driver version changed yesterday",
        log_path=log,
    )
    lines = log.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["id"] == "M001"
    assert row["expected_max_level"] == "Low"
def test_time_sensitive_uses_system_clock_not_fixed_years():
    import datetime
    src_text = (SRC / "ash_confidence.py").read_text(encoding="utf-8-sig")
    assert "2025|2026|2027" not in src_text
    # Dynamic check relative to system date
    d2030 = datetime.date(2030, 6, 1)
    assert conf.is_time_sensitive_prompt("Best laptop in 2030", today=d2030) is True
    assert conf.is_time_sensitive_prompt("Best laptop in 2029", today=d2030) is True
    assert conf.is_time_sensitive_prompt("History of 2015 laptops", today=d2030) is False

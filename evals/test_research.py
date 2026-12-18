import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Users\krish\ASH-AI\src")))
import ash_policy as pol
import ash_research


def test_research_requires_key_when_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(ash_research, "get_tavily_key", lambda: None)
    ctx = pol.PolicyContext(turn_id="t-nokey", audit_db=tmp_path / "audit.db")
    res = ash_research.research("test topic", mode="quick", ctx=ctx)
    assert not res["ok"]
    assert "Tavily API key" in res["error"]
    assert ctx.tainted


def test_research_quick_and_deep_dedupe_and_taint(monkeypatch, tmp_path):
    monkeypatch.setattr(ash_research, "get_tavily_key", lambda: "tvly-fake-key")
    calls = []

    def fake_post(url, payload, timeout):
        calls.append(payload)
        if payload.get("include_domains") == ["reddit.com"]:
            return {
                "results": [
                    {"title": "Reddit RTX 4060 thread", "url": "https://www.reddit.com/r/LocalLLaMA/1", "content": "Works great"},
                    {"title": "Duplicate", "url": "https://example.com/a", "content": "dup"},
                ]
            }
        return {
            "answer": "RTX 4060 handles 4b-9b quantized models well.",
            "results": [
                {"title": "Guide A", "url": "https://example.com/a", "content": "Details A"},
                {"title": "Guide B", "url": "https://example.com/b", "content": "Details B"},
            ],
        }

    ctx = pol.PolicyContext(turn_id="t-deep", audit_db=tmp_path / "audit.db")
    res = ash_research.research("RTX 4060 ollama", mode="deep", ctx=ctx, post_fn=fake_post)
    assert res["ok"]
    assert ctx.tainted
    assert len(calls) == 2
    assert len(res["results"]) == 3  # deduplicated
    assert res["web_count"] == 2 and res["reddit_count"] == 1
    report = ash_research.format_research_report(res)
    assert "reddit.com/r/LocalLLaMA/1" in report

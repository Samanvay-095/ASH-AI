import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Users\krish\ASH-AI\src")))
import ash_council
import ash_policy as pol


def test_privacy_lock_blocks_external_models(monkeypatch, tmp_path):
    monkeypatch.setattr(ash_council, "get_gemini_key", lambda: "fake-gem-key")
    monkeypatch.setattr(ash_council, "get_openrouter_key", lambda: "fake-or-key")
    called_urls = []

    def fake_post(url, payload, timeout):
        called_urls.append(url)
        return {"message": {"content": "Local private summary"}}

    ctx = pol.PolicyContext(turn_id="c-priv", audit_db=tmp_path / "audit.db")
    res = ash_council.run_council(
        "Summarize my email from C:\\Users\\krish\\secret.txt",
        mode="council",
        ctx=ctx,
        post_fn=fake_post,
    )
    assert res["ok"]
    assert res["privacy_locked"]
    assert list(res["answers"].keys()) == ["Ollama"]
    assert all("127.0.0.1:11434" in u for u in called_urls)


def test_public_council_synthesizes_one_best_answer(monkeypatch, tmp_path):
    monkeypatch.setattr(ash_council, "get_gemini_key", lambda: "fake-gem-key")
    monkeypatch.setattr(ash_council, "get_openrouter_key", lambda: None)

    def fake_post(url, payload, timeout):
        if "127.0.0.1:11434" in url:
            return {"message": {"content": "Ollama says b3 is flexible."}}
        text_in = str(payload)
        if "expert AI synthesizer" in text_in:
            return {"candidates": [{"content": {"parts": [{"text": "Best unified answer: 1.b3 is flexible and avoids main theory."}]}}]}
        return {"candidates": [{"content": {"parts": [{"text": "Gemini says b3 controls e5."}]}}]}

    ctx = pol.PolicyContext(turn_id="c-pub", audit_db=tmp_path / "audit.db")
    res = ash_council.run_council(
        "Compare Nimzowitsch-Larsen vs Bird opening",
        mode="council",
        external_replies={"Claude": "Claude says b3 avoids theory."},
        ctx=ctx,
        post_fn=fake_post,
    )
    assert res["ok"]
    assert res["synthesized"]
    assert "Best unified answer" in res["best_answer"]
    assert set(res["answers"].keys()) == {"Ollama", "Gemini", "Claude"}
    report = ash_council.format_council_report(res)
    assert "SYNTHESIZED" in report and "Best unified answer" in report


def test_auto_mode_fast_vs_deep(monkeypatch, tmp_path):
    monkeypatch.setattr(ash_council, "get_gemini_key", lambda: "fake-gem-key")
    monkeypatch.setattr(ash_council, "get_openrouter_key", lambda: "fake-or-key")
    calls = []

    def fake_post(url, payload, timeout):
        calls.append(url)
        if "127.0.0.1:11434" in url:
            return {"message": {"content": "Local reply"}}
        if "openrouter.ai" in url:
            return {"choices": [{"message": {"content": "OpenRouter reply"}}]}
        return {"candidates": [{"content": {"parts": [{"text": "Gemini reply"}]}}]}

    ctx = pol.PolicyContext(turn_id="c-auto", audit_db=tmp_path / "audit.db")
    fast = ash_council.run_council("What is HTTP 404?", mode="auto", ctx=ctx, post_fn=fake_post)
    assert fast["ok"] and fast["mode"] == "fast"
    assert list(fast["answers"].keys()) == ["Gemini"]

    deep = ash_council.run_council("Think carefully: should I use SQLite or Postgres?", mode="auto", ctx=ctx, post_fn=fake_post)
    assert deep["ok"] and deep["mode"] == "council"
    assert deep["synthesized"]
    assert set(deep["answers"].keys()) == {"Ollama", "Gemini", "OpenRouter"}


def test_gemini_fallback_on_503(monkeypatch, tmp_path):
    monkeypatch.setattr(ash_council, "get_gemini_key", lambda: "fake-gem-key")
    tried = []

    def fake_post(url, payload, timeout):
        tried.append(url)
        if "gemini-3.8-flash" in url:
            raise RuntimeError("HTTP Error 503: Service Unavailable")
        return {"candidates": [{"content": {"parts": [{"text": "Fallback OK"}]}}]}

    ctx = pol.PolicyContext(turn_id="c-fb", audit_db=tmp_path / "audit.db")
    ok, text = ash_council.ask_gemini("Say hi", ctx=ctx, post_fn=fake_post)
    assert ok and text == "Fallback OK"
    assert len(tried) == 2
    assert "gemini-3.5-flash-lite" in tried[1]


def test_openrouter_free_in_council_and_privacy_block(monkeypatch, tmp_path):
    monkeypatch.setattr(ash_council, "get_gemini_key", lambda: "fake-gem-key")
    monkeypatch.setattr(ash_council, "get_openrouter_key", lambda: "fake-or-key")

    ok_priv, msg_priv = ash_council.ask_openrouter("Read C:\\Users\\krish\\secret.txt")
    assert not ok_priv and "Blocked" in msg_priv

    def fake_post(url, payload, timeout):
        if "127.0.0.1:11434" in url:
            return {"message": {"content": "Local answer"}}
        if "generativelanguage" in url:
            return {"candidates": [{"content": {"parts": [{"text": "Gemini answer"}]}}]}
        if "openrouter.ai" in url:
            return {"choices": [{"message": {"content": "OpenRouter free answer"}}]}
        raise AssertionError(f"Unexpected URL: {url}")

    ctx = pol.PolicyContext(turn_id="c-or", audit_db=tmp_path / "audit.db")
    res = ash_council.run_council("Explain Python GIL", mode="council", ctx=ctx, post_fn=fake_post)
    assert res["ok"]
    assert ctx.tainted
    assert set(res["answers"].keys()) == {"Ollama", "Gemini", "OpenRouter"}


def test_copy_prompt_for_manual_ai_blocks_private_and_copies_public():
    copied = []

    def fake_run(cmd, **kwargs):
        copied.append(cmd)
        return types.SimpleNamespace(stdout="", returncode=0)

    ok_priv, msg_priv = ash_council.copy_prompt_for_manual_ai("Read my notes in C:\\test.txt", "CLAUDE", run_fn=fake_run)
    assert not ok_priv and "Blocked" in msg_priv
    assert not copied

    ok_pub, msg_pub = ash_council.copy_prompt_for_manual_ai("Explain Python asyncio", "GPT", run_fn=fake_run)
    assert ok_pub and "Copied prompt" in msg_pub
    assert len(copied) == 1

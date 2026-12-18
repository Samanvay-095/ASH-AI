import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Users\krish\ASH-AI\src")))
import ash_council
import ash_policy as pol


def test_privacy_lock_blocks_external_models(monkeypatch, tmp_path):
    monkeypatch.setattr(ash_council, "get_gemini_key", lambda: "fake-gem-key")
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


def test_public_council_queries_ollama_and_gemini(monkeypatch, tmp_path):
    monkeypatch.setattr(ash_council, "get_gemini_key", lambda: "fake-gem-key")

    def fake_post(url, payload, timeout):
        if "127.0.0.1:11434" in url:
            return {"message": {"content": "Ollama says b3 is flexible."}}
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
    assert not res["privacy_locked"]
    assert ctx.tainted
    assert set(res["answers"].keys()) == {"Ollama", "Gemini", "Claude"}
    assert "Council compared 3 models" in res["merged"]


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

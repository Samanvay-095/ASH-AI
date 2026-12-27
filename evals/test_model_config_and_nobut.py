"""Tests for config.toml model loading across modules and 'no, but <question>' chat-only cancel."""
from __future__ import annotations

import json
import pytest
import ash_council as council
import ash_mcp as mcp
import ash_ops as ops
import ash_policy as policy
import ash_prewarm as prewarm
import ash_understand as und
import ash_wake as wake


def test_modules_read_model_from_config_toml(tmp_path, monkeypatch):
    cfg = tmp_path / "config.toml"
    cfg.write_text('[intelligence]\ndefault_model = "custom-test-model:7b"\n', encoding="utf-8")
    monkeypatch.setattr(und, "CONFIG_PATH", cfg)

    assert und.get_configured_model(cfg) == "custom-test-model:7b"
    assert council._load_configured_model() == "custom-test-model:7b"
    assert mcp._load_configured_model() == "custom-test-model:7b"
    assert ops._load_configured_model() == "custom-test-model:7b"
    assert prewarm._load_configured_model() == "custom-test-model:7b"
    assert policy._load_configured_model() == "custom-test-model:7b"

    seen = {}
    def _fake_post(url, payload, timeout):
        seen["model"] = payload["model"]
        return {"message": {"content": "ok"}}

    ok, txt = council.ask_ollama("hello", post_fn=_fake_post)
    assert ok is True and txt == "ok"
    assert seen["model"] == "custom-test-model:7b"


def test_no_but_cancels_pending_and_answers_chat_only(monkeypatch):
    cleared = {"called": False}
    monkeypatch.setattr(
        wake,
        "_execute_clear_clipboard",
        lambda *a, **k: (cleared.__setitem__("called", True), "Cleared")[1],
    )

    state = {"history": []}
    r1 = wake.process_user_turn("clear clipboard", state, llm_chat_fn=lambda h, c, **k: "unused")
    assert "are you sure" in r1.lower()
    assert state["pending_clear_clipboard"] is not None

    chat_calls = []
    def _fake_chat(hist, q, **kw):
        chat_calls.append(q)
        return "Python was created by Guido van Rossum."

    r2 = wake.process_user_turn("no, but who created Python?", state, llm_chat_fn=_fake_chat)
    assert state["pending_clear_clipboard"] is None
    assert cleared["called"] is False
    assert chat_calls == ["who created Python?"]
    assert "cancelled" in r2.lower() and "Guido van Rossum" in r2


def test_no_but_extra_command_never_runs_any_tool_or_opens_new_gate(monkeypatch):
    wa_sent = {"called": False}
    rb_emptied = {"called": False}
    monkeypatch.setattr(wake, "_execute_empty_recycle_bin", lambda: (rb_emptied.__setitem__("called", True), "emptied")[1])

    state = {
        "history": [],
        "pending_wa": {"name": "Alex", "phone": "+10000000000", "text": "hi"},
    }

    def _fake_wa_send(*a, **k):
        wa_sent["called"] = True
        return {"reason": "sent"}

    chat_calls = []
    def _fake_chat(hist, q, **kw):
        chat_calls.append(q)
        return "I can only chat here and did not run any tool."

    # Even if the extra part looks like another destructive command, it must stay chat-only
    r = wake.process_user_turn(
        "no, but empty recycle bin and clear clipboard",
        state,
        wa_send_fn=_fake_wa_send,
        llm_chat_fn=_fake_chat,
    )
    assert wa_sent["called"] is False
    assert rb_emptied["called"] is False
    assert state["pending_wa"] is None
    assert state["pending_empty_recycle_bin"] is None
    assert state["pending_clear_clipboard"] is None
    assert chat_calls == ["empty recycle bin and clear clipboard"]
    assert "cancelled" in r.lower()
@pytest.mark.parametrize(
    "gate_key",
    [
        "pending_wa",
        "pending_shop",
        "pending_screen",
        "pending_forget",
        "pending_delete_notes",
        "pending_clear_clipboard",
        "pending_empty_recycle_bin",
        "pending_vault_remove",
    ],
)
def test_all_8_yes_no_gates_nobut_no_and_yes(gate_key, tmp_path, monkeypatch):
    import time
    import ash_memory as am
    import ash_vault as av

    all_gates = (
        "pending_wa",
        "pending_shop",
        "pending_screen",
        "pending_forget",
        "pending_delete_notes",
        "pending_clear_clipboard",
        "pending_empty_recycle_bin",
        "pending_vault_remove",
    )

    def _make_env():
        calls = []
        notes_f = tmp_path / f"notes_{gate_key}.md"
        notes_f.write_text("keep my note", encoding="utf-8")

        monkeypatch.setattr(
            am,
            "delete_memory_by_id",
            lambda did, **k: (calls.append("pending_forget"), {"deleted": True, "mem_num": 99})[1],
        )
        monkeypatch.setattr(
            wake,
            "_execute_clear_clipboard",
            lambda *a, **k: (calls.append("pending_clear_clipboard"), "Cleared your clipboard, Master.")[1],
        )
        monkeypatch.setattr(
            wake,
            "_execute_empty_recycle_bin",
            lambda *a, **k: (calls.append("pending_empty_recycle_bin"), "Emptied the Recycle Bin, Master.")[1],
        )
        monkeypatch.setattr(
            av,
            "remove_from_vault",
            lambda target: (calls.append("pending_vault_remove"), f"Removed {target} from vault.")[1],
        )

        payloads = {
            "pending_wa": {"name": "Alex", "phone": "+10000000000", "text": "hi"},
            "pending_shop": {"created_at": time.monotonic(), "item": "pen"},
            "pending_screen": {"created_at": time.monotonic(), "action": "type"},
            "pending_forget": {"doc_ids": ["mem_99"]},
            "pending_delete_notes": {"path": str(notes_f)},
            "pending_clear_clipboard": {"created_at": time.monotonic()},
            "pending_empty_recycle_bin": {"created_at": time.monotonic()},
            "pending_vault_remove": {"created_at": time.monotonic(), "target": "demo.pdf"},
        }
        kwargs = {
            "wa_send_fn": lambda *a, **k: (calls.append("pending_wa"), {"reason": "Sent WA."})[1],
            "shop_exec_fn": lambda p: (calls.append("pending_shop"), "Added to cart.")[1],
            "screen_exec_fn": lambda p: (calls.append("pending_screen"), "Typed in Notepad.")[1],
        }
        state = {"history": [], gate_key: payloads[gate_key]}
        return state, calls, notes_f, kwargs

    # A. "no, but delete my file" -> cancels, runs no tool, opens no new gate, answers chat-only
    state, calls, notes_f, kw = _make_env()
    chat_seen = []
    r_nb = wake.process_user_turn(
        "no, but delete my file and clear clipboard",
        state,
        llm_chat_fn=lambda h, q, **k: (chat_seen.append(q), "Chat only answer.")[1],
        **kw,
    )
    assert all(state.get(g) is None for g in all_gates), f"gate leaked on {gate_key}"
    assert calls == [], f"tool ran on no-but for {gate_key}: {calls}"
    assert notes_f.read_text(encoding="utf-8") == "keep my note"
    assert chat_seen == ["delete my file and clear clipboard"]
    assert "cancelled" in r_nb.lower() and "chat only answer" in r_nb.lower()

    # B. "no" -> cancels and runs no tool
    state, calls, notes_f, kw = _make_env()
    r_no = wake.process_user_turn("no", state, llm_chat_fn=lambda h, q, **k: "unused", **kw)
    assert all(state.get(g) is None for g in all_gates)
    assert calls == []
    assert notes_f.read_text(encoding="utf-8") == "keep my note"
    assert any(w in r_no.lower() for w in ("cancelled", "kept"))

    # C. "yes" -> executes ONLY this gate and clears it
    state, calls, notes_f, kw = _make_env()
    r_yes = wake.process_user_turn("yes", state, llm_chat_fn=lambda h, q, **k: "unused", **kw)
    assert all(state.get(g) is None for g in all_gates)
    if gate_key == "pending_delete_notes":
        assert notes_f.read_text(encoding="utf-8") == ""
        assert calls == []
    else:
        assert calls == [gate_key], f"expected [{gate_key}], got {calls}"
    assert r_yes
def test_no_but_sends_question_to_real_chat_llm_and_answers(monkeypatch):
    """Fails on old code where _call_local_chat_llm sent empty history without the user question."""
    cleared = {"called": False}
    monkeypatch.setattr(
        wake,
        "_execute_clear_clipboard",
        lambda *a, **k: (cleared.__setitem__("called", True), "Cleared")[1],
    )

    captured_payloads = []

    class _FakeResp:
        def __init__(self, content: str):
            self._content = content
        def raise_for_status(self):
            return None
        def json(self):
            return {"message": {"content": self._content}}

    def _fake_httpx_post(url, json=None, timeout=None, **kw):
        captured_payloads.append(json)
        msgs = (json or {}).get("messages") or []
        user_msgs = [m for m in msgs if m.get("role") == "user"]
        if user_msgs and "black hole" in user_msgs[-1].get("content", "").lower():
            return _FakeResp("A black hole is a region of spacetime where gravity is so strong nothing can escape, Master.")
        return _FakeResp("Ready to help you build ASH AI?")

    monkeypatch.setattr(wake.httpx, "post", _fake_httpx_post)

    state = {"history": []}
    r1 = wake.process_user_turn("clear my clipboard", state)
    assert "are you sure" in r1.lower()
    assert state["pending_clear_clipboard"] is not None

    # Do NOT pass llm_chat_fn — exercise real _call_local_chat_llm + finalize_chat_only_reply
    r2 = wake.process_user_turn("no, but what is a black hole", state)
    assert cleared["called"] is False
    assert state["pending_clear_clipboard"] is None
    assert len(captured_payloads) == 1
    sent_msgs = captured_payloads[0]["messages"]
    assert sent_msgs[-1]["role"] == "user"
    assert "what is a black hole" in sent_msgs[-1]["content"].lower()
    assert "cancelled" in r2.lower()
    assert "spacetime" in r2.lower() and "gravity" in r2.lower()
    assert "[no action taken]" in r2.lower()

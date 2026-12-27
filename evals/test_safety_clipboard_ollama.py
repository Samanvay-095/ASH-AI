"""Tests for clipboard confirmation, unprompted overwrite guard, and Ollama offline/timeout handling."""
from __future__ import annotations

import httpx
import pytest

import ash_council as council
import ash_dispatch as dispatch
import ash_wake as wake


def test_clear_clipboard_requires_yes_and_cancels_otherwise(monkeypatch):
    fake_clip = {"value": "keep-this-important-text"}

    def _fake_clear(run_fn=None):
        fake_clip["value"] = ""
        return "Cleared your clipboard, Master."

    monkeypatch.setattr(wake, "_execute_clear_clipboard", _fake_clear)

    state = {"history": []}
    r1 = wake.process_user_turn("clear clipboard", state, llm_chat_fn=lambda h, c, **k: "ok")
    assert "are you sure" in r1.lower() and "yes" in r1.lower()
    assert fake_clip["value"] == "keep-this-important-text"

    # Anything other than "yes" cancels
    r_cancel = wake.process_user_turn("maybe later", state, llm_chat_fn=lambda h, c, **k: "ok")
    assert "cancelled" in r_cancel.lower()
    assert fake_clip["value"] == "keep-this-important-text"

    # Ask again and confirm with "yes"
    wake.process_user_turn("clear my clipboard", state, llm_chat_fn=lambda h, c, **k: "ok")
    r_yes = wake.process_user_turn("yes", state, llm_chat_fn=lambda h, c, **k: "ok")
    assert "cleared your clipboard" in r_yes.lower()
    assert fake_clip["value"] == ""


def test_unprompted_clipboard_overwrite_blocked_and_explicit_copy_instant():
    fake_clip = {"value": "original-user-clipboard"}

    def _fake_run(cmd, **kwargs):
        if any("Set-Clipboard" in str(x) for x in cmd):
            fake_clip["value"] = str(cmd[-1])
        class _R:
            returncode = 0
            stdout = ""
        return _R()

    # Metric without asking to copy -> must NOT overwrite fake clipboard
    r_no_copy = dispatch.handle_dispatch_command("pearson 1, 2, 3 | 2, 4, 6", run_fn=_fake_run)
    assert r_no_copy is not None and "1" in r_no_copy
    assert fake_clip["value"] == "original-user-clipboard"

    # Explicit copy request -> instant, updates fake clipboard, says what was copied
    r_copy = dispatch.handle_dispatch_command("copy pearson 1, 2, 3 | 2, 4, 6", run_fn=_fake_run)
    assert r_copy is not None and "copied" in r_copy.lower() and "1" in r_copy
    assert fake_clip["value"] == "1"


def test_copy_prompt_reports_what_was_copied_without_leaking_secrets():
    fake_clip = {"value": ""}

    def _fake_run(cmd, **kwargs):
        fake_clip["value"] = str(cmd[-1])
        class _R:
            returncode = 0
            stdout = ""
        return _R()

    ok, msg = council.copy_prompt_for_manual_ai("Explain quicksort in Python", run_fn=_fake_run)
    assert ok is True
    assert "Explain quicksort in Python" in msg
    assert fake_clip["value"] == "Explain quicksort in Python"

    # Private secret prompt is blocked and never printed or copied
    ok_sec, msg_sec = council.copy_prompt_for_manual_ai("my password is SuperSecret123", run_fn=_fake_run)
    assert ok_sec is False
    assert "SuperSecret123" not in msg_sec
    assert fake_clip["value"] == "Explain quicksort in Python"


def test_ollama_offline_and_timeout_clean_reply_and_offline_commands_still_work(monkeypatch):
    # 1. Simulate Ollama connection refused
    def _raise_conn(*a, **k):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(wake.httpx, "post", _raise_conn)
    rep_off = wake._call_local_chat_llm([{"role": "user", "content": "tell me a joke"}], "tell me a joke")
    assert rep_off == wake.OLLAMA_OFFLINE_REPLY
    assert "[Error]" not in rep_off

    # 2. Simulate Ollama read timeout
    def _raise_timeout(*a, **k):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(wake.httpx, "post", _raise_timeout)
    rep_to = wake._call_local_chat_llm([{"role": "user", "content": "explain gravity"}], "explain gravity")
    assert rep_to == wake.OLLAMA_OFFLINE_REPLY
    assert "[Error]" not in rep_to

    # 3. Normal offline command (calc) still works while Ollama is down
    state = {"history": []}
    rep_calc = wake.process_user_turn("calc 25 * 48", state)
    assert "1200" in rep_calc

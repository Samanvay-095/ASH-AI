"""Tests for [identity] config reading, shared persona prompts, and single CONFIG_PATH."""
from __future__ import annotations

import re
from pathlib import Path

import ash_memory
import ash_ops
import ash_paths
import ash_persona
import ash_understand
import ash_vault
import ash_wake


def test_single_config_path_definition_in_src():
    src_dir = Path(__file__).resolve().parent.parent / "src"
    definers = []
    for p in sorted(src_dir.glob("*.py")):
        for ln in p.read_text(encoding="utf-8-sig").splitlines():
            if re.match(r"^CONFIG_PATH\s*=", ln.strip()):
                definers.append(p.name)
    assert definers == ["ash_paths.py"], f"CONFIG_PATH defined in multiple places: {definers}"
    assert ash_memory.CONFIG_PATH == ash_paths.CONFIG_PATH
    assert ash_understand.CONFIG_PATH == ash_paths.CONFIG_PATH
    assert ash_vault.CONFIG_PATH == ash_paths.CONFIG_PATH
    assert ash_persona.CONFIG_PATH == ash_paths.CONFIG_PATH


def test_identity_name_reads_config_and_defaults_empty(tmp_path):
    missing_cfg = tmp_path / "missing.toml"
    assert ash_persona.get_user_name(missing_cfg) == ""
    prompt_no_name = ash_persona.build_email_draft_prompt(missing_cfg)
    assert prompt_no_name.startswith("Draft a concise, natural email. Return ONLY JSON")

    empty_sec = tmp_path / "no_identity.toml"
    empty_sec.write_text('[intelligence]\ndefault_model = "qwen3.5:4b"\n', encoding="utf-8")
    assert ash_persona.get_user_name(empty_sec) == ""

    with_name = tmp_path / "with_identity.toml"
    with_name.write_text('[identity]\nname = "Alex Rivera"\n', encoding="utf-8")
    assert ash_persona.get_user_name(with_name) == "Alex Rivera"
    prompt_named = ash_persona.build_email_draft_prompt(with_name)
    assert prompt_named.startswith("Draft a concise, natural email from Alex Rivera. Return ONLY JSON")


def test_no_hardcoded_email_sender_name_in_src():
    src_dir = Path(__file__).resolve().parent.parent / "src"
    hits = []
    for p in sorted(src_dir.glob("*.py")):
        for i, ln in enumerate(p.read_text(encoding="utf-8-sig").splitlines(), 1):
            if re.search(r"Draft a concise, natural email from [A-Z]", ln):
                hits.append(f"{p.name}:{i}: {ln.strip()}")
    assert hits == [], f"Hard-coded sender name found: {hits}"


def test_shared_persona_used_by_wake_and_ops():
    assert ash_wake._build_chat_only_prompt is ash_persona.build_chat_only_prompt
    assert ash_wake._build_email_draft_prompt is ash_persona.build_email_draft_prompt
    assert ash_ops.build_code_agent_persona is ash_persona.build_code_agent_persona

    chat_p = ash_persona.build_chat_only_prompt(" [date]")
    assert "You are Ash (ASH AI)" in chat_p and "Master" in chat_p and chat_p.endswith(" [date]")
    ops_p = ash_persona.build_code_agent_persona("C:/repo", "C:/venv/python.exe")
    assert "Ash Code v2" in ops_p and "Active workspace: C:/repo" in ops_p

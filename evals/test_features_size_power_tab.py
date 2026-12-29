"""Tests for real feature list, read-only Steam/folder sizes, quit vs standby, and single-tab guard."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import ash_dispatch
import ash_registry
import ash_sys
import ash_wake


def test_features_queries_return_real_registry_list():
    expected = ash_registry.format_capabilities()
    for q in (
        "what can you do",
        "what do you do",
        "your features",
        "what are your features",
        "your capabilities",
        "list ash features",
        "show your commands",
    ):
        res = ash_dispatch.handle_dispatch_command(q)
        assert res == expected, f"Mismatch for {q!r}"
        assert len(res.splitlines()) <= 6 and "amazon" in res.lower()


def test_steam_vdf_and_readonly_game_folder_sizes(tmp_path):
    steam_root = tmp_path / "Steam"
    lib_root = tmp_path / "SteamLibrary"
    (steam_root / "steamapps").mkdir(parents=True)
    (lib_root / "steamapps" / "common" / "Hollow Knight").mkdir(parents=True)
    (lib_root / "steamapps" / "common" / "Hollow Knight" / "data.bin").write_bytes(b"x" * 4096)

    escaped_lib = str(lib_root).replace("\\", "\\\\")
    (steam_root / "steamapps" / "libraryfolders.vdf").write_text(
        f'"libraryfolders"\n{{\n\t"0"\n\t{{\n\t\t"path"\t\t"{escaped_lib}"\n\t}}\n}}\n',
        encoding="utf-8",
    )
    (lib_root / "steamapps" / "appmanifest_367520.acf").write_text(
        '"AppState"\n{\n\t"name"\t\t"Hollow Knight"\n\t"installdir"\t\t"Hollow Knight"\n\t"SizeOnDisk"\t\t"4096"\n}\n',
        encoding="utf-8",
    )

    games_dir = tmp_path / "Games"
    (games_dir / "My Indie Game").mkdir(parents=True)
    (games_dir / "My Indie Game" / "pak.bin").write_bytes(b"y" * 2048)

    dl_dir = tmp_path / "Downloads"
    dl_dir.mkdir()
    (dl_dir / "file.bin").write_bytes(b"z" * 1024)

    libs = ash_sys.parse_steam_library_dirs(steam_roots=[steam_root])
    assert (lib_root / "steamapps") in libs

    res_steam = ash_sys.find_game_or_folder_size(
        "Hollow Knight", steam_roots=[steam_root], game_roots=[games_dir], user_roots=[dl_dir]
    )
    assert res_steam is not None and "Hollow Knight" in res_steam[2] and "Steam" in res_steam[2]
    assert (lib_root / "steamapps" / "common" / "Hollow Knight" / "data.bin").stat().st_size == 4096

    res_game = ash_sys.find_game_or_folder_size(
        "My Indie Game", steam_roots=[steam_root], game_roots=[games_dir], user_roots=[dl_dir]
    )
    assert res_game is not None and "My Indie Game" in res_game[2]

    res_dl = ash_sys.find_game_or_folder_size(
        "Downloads", steam_roots=[steam_root], game_roots=[games_dir], user_roots=[dl_dir]
    )
    assert res_dl is not None and "Downloads" in res_dl[2]

    res_missing = ash_sys.find_game_or_folder_size(
        "NonExistentGameXYZ999", steam_roots=[steam_root], game_roots=[games_dir], user_roots=[dl_dir]
    )
    assert res_missing is None


def test_size_of_missing_game_says_not_found_instead_of_disk_dump():
    with (
        patch.object(ash_sys, "find_game_or_folder_size", return_value=None),
        patch.object(ash_sys, "inspect_named_targets", return_value=None),
        patch.object(ash_sys, "get_disk_distribution") as mock_disk,
    ):
        res = ash_sys.handle_laptop_query("size of TotallyFakeGameXYZ")
    assert res is not None
    assert "couldn't find" in res["direct_reply"].lower()
    assert "TotallyFakeGameXYZ" in res["direct_reply"]
    mock_disk.assert_not_called()


def test_general_disk_space_still_uses_disk_distribution():
    with patch.object(ash_sys, "get_disk_distribution", return_value=("CTX", "CON", "SPK")) as mock_disk:
        res = ash_sys.handle_laptop_query("disk space")
    assert res is not None and res["direct_reply"] == "SPK"
    mock_disk.assert_called_once()


def test_quit_ash_vs_stop_listening_and_ordinary_sentences():
    assert "stop listening" not in ash_wake.EXIT_PHRASES
    assert "go to sleep" not in ash_wake.EXIT_PHRASES
    assert "stop listening" in ash_wake.STANDBY_PHRASES

    for q in ("quit ash", "Quit ASH!", "please quit ash now", "exit ash", "close ash", "shut down ash", "turn off ash", "exit wake", "ash, quit"):
        assert ash_wake.classify_voice_power_command(q) == "quit", f"Expected quit for {q!r}"

    for s in ("stop listening", "Stop listening, please.", "stop listening ash", "go to sleep", "go to standby", "standby", "stand by"):
        assert ash_wake.classify_voice_power_command(s) == "standby", f"Expected standby for {s!r}"

    for benign in (
        "I want to quit my job",
        "he told me he might quit",
        "when did she quit",
        "I should quit playing games",
        "quit smoking tips",
        "don't quit ash",
        "how do I quit ash",
        "don't stop listening",
        "why did you stop listening",
    ):
        assert ash_wake.classify_voice_power_command(benign) is None, f"Expected None for {benign!r}"


def test_stop_listening_fast_action_does_not_mute_mic():
    prev = ash_wake._MIC_MUTED
    try:
        ash_wake._MIC_MUTED = False
        ash_wake._try_fast_action("stop listening")
        assert ash_wake._MIC_MUTED is False
    finally:
        ash_wake._MIC_MUTED = prev


def test_close_current_tab_never_closes_all_tabs_or_apps():
    with patch.object(ash_wake.subprocess, "run") as mock_run:
        for cmd in ("close current tab", "close this tab", "close the tab", "close tab", "close active browser tab"):
            reply = ash_wake._ask_llm_fast([], cmd)
            assert reply is not None
            assert "did not close any tab or app" in reply.lower(), f"Bad reply for {cmd!r}: {reply}"
        mock_run.assert_not_called()


def test_close_current_tabs_and_all_tabs_refuse_and_run_nothing():
    cmds = (
        "close the current tabs",
        "close current tabs",
        "close all tabs",
        "close all open tabs",
        "close all browser tabs",
        "close open tabs",
        "close tabs",
        "close all tabs except chrome",
        "close all open tabs except gemini",
        "close all tabs and shut down ash",
    )
    with (
        patch.object(ash_wake.subprocess, "run") as mock_run,
        patch.object(ash_wake.os, "_exit") as mock_exit,
        patch.object(ash_wake.httpx, "post") as mock_post,
    ):
        for cmd in cmds:
            reply = ash_wake._ask_llm_fast([], cmd)
            assert reply is not None, f"Got None for {cmd!r}"
            assert "did not close any tab or app" in reply.lower(), f"Bad reply for {cmd!r}: {reply}"
        mock_run.assert_not_called()
        mock_exit.assert_not_called()
        mock_post.assert_not_called()


def test_real_typing_entry_point_what_can_you_do_skips_chat_and_web():
    state = {"history": []}
    web_called = []

    def _fake_web(_q):
        web_called.append(_q)
        return "FAKE WEB SNIPPET"

    def _fail_chat(*_a, **_kw):
        raise AssertionError("Chat LLM must not be called for 'what can you do'")

    with (
        patch.object(ash_wake, "_call_local_chat_llm", side_effect=_fail_chat),
        patch.object(ash_wake, "_route_intent_llm", return_value=None),
    ):
        reply = ash_wake.process_user_turn(
            "what can you do",
            state,
            web_search_fn=_fake_web,
        )

    assert reply == ash_registry.format_capabilities()
    assert len(reply.splitlines()) <= 6 and "amazon" in reply.lower()
    assert web_called == []


def test_real_typing_entry_point_sekiro_size_variants_skip_chat_and_web(tmp_path):
    steam_root = tmp_path / "Steam"
    game_dir = steam_root / "steamapps" / "common" / "Sekiro"
    game_dir.mkdir(parents=True)
    (game_dir / "sekiro.exe").write_bytes(b"s" * (8 * 1024 * 1024))
    (steam_root / "steamapps" / "appmanifest_814380.acf").write_text(
        '"AppState"\n{\n\t"name"\t\t"Sekiro: Shadows Die Twice"\n\t"installdir"\t\t"Sekiro"\n\t"SizeOnDisk"\t\t"8388608"\n}\n',
        encoding="utf-8",
    )

    real_find = ash_sys.find_game_or_folder_size
    web_called = []

    def _fake_web(_q):
        web_called.append(_q)
        return "FAKE WEB SNIPPET ABOUT SEKIRO SIZE"

    def _fail_chat(*_a, **_kw):
        raise AssertionError("Chat LLM must not be called for local game size queries")

    def _scoped_find(target, **_kw):
        return real_find(target, steam_roots=[steam_root], game_roots=[], user_roots=[])

    queries = (
        "what is the size of Sekiro",
        "what is current sekiro size in my pc",
        "size of Sekiro in my pc",
        "current sekiro size",
        "how big is Sekiro",
    )

    with (
        patch.object(ash_sys, "find_game_or_folder_size", side_effect=_scoped_find),
        patch.object(ash_sys, "inspect_named_targets", return_value=None),
        patch.object(ash_wake, "_call_local_chat_llm", side_effect=_fail_chat),
        patch.object(ash_wake, "_route_intent_llm", return_value=None),
    ):
        for q in queries:
            reply = ash_wake.process_user_turn(q, {"history": []}, web_search_fn=_fake_web)
            assert "sekiro" in reply.lower(), f"Missing game name for {q!r}: {reply}"
            assert "8" in reply and "mb" in reply.lower(), f"Missing real size for {q!r}: {reply}"
    assert web_called == []


def test_real_typing_path_spoken_capabilities_format():
    import re

    web_called = []

    def _fake_web(q):
        web_called.append(q)
        return "FAKE WEB"

    def _fail_chat(*_a, **_kw):
        raise AssertionError("Chat LLM must not be called for capabilities query")

    with (
        patch.object(ash_wake, "_call_local_chat_llm", side_effect=_fail_chat),
        patch.object(ash_wake, "_route_intent_llm", return_value=None),
    ):
        for prompt in ("what can you do", "what are your features"):
            reply = ash_wake.process_user_turn(prompt, {"history": []}, web_search_fn=_fake_web)
            lines = reply.splitlines()
            assert 1 <= len(lines) <= 6, f"Expected max 6 lines for {prompt!r}, got {len(lines)}"
            for ln in lines:
                examples = re.findall(r'"([^"]+)"', ln)
                assert len(examples) == 1, f"Expected 1 quoted example in {ln!r}, got {examples}"
            low = reply.lower()
            assert not re.search(r"\b(?:green|yellow|red)\b", low), f"Found safety tag in reply: {reply}"
            for banned in ("[", "]", ".py", "ash_", "sqlite", "ollama", "tavily", "mcp", "json", "vram", "featurespec", "panic_stop"):
                assert banned not in low, f"Found banned token {banned!r} in reply: {reply}"
            for required in ("pc", "game", "folder", "email", "calendar", "whatsapp", "music", "notes", "vault", "amazon", "reddit", "screen", "math", "clipboard", "skills", "pause"):
                assert required in low, f"Missing feature {required!r} in reply: {reply}"
    assert web_called == []


def test_all_capabilities_try_examples_reach_real_handlers_via_process_user_turn(tmp_path):
    import os
    import re
    import shutil
    import types
    import webbrowser
    import ash_context
    import ash_ops
    import ash_policy
    import ash_shop
    import ash_tasks

    examples = re.findall(r'"([^"]+)"', ash_registry.format_capabilities())
    assert len(examples) == 6, f"Expected 6 Try examples, got {examples}"

    hits: list[str] = []
    web_called: list[str] = []
    fake_notes = tmp_path / "Ash_Notes.md"

    def _fake_web(q):
        web_called.append(q)
        return {
            "ok": True,
            "answer": "Fake web summary",
            "results": [{"title": "Web", "snippet": "Fake web snippet"}],
        }

    def _fail_chat(*_a, **_kw):
        raise AssertionError("Chat LLM must not be called for any capabilities Try example")

    def _fail_external(*a, **kw):
        raise AssertionError(f"Blocked external side effect: args={a!r} kw={kw!r}")

    def _fake_size(target, **_kw):
        hits.append(f"size:{target}")
        return ("CTX", "", f"Master, {target} takes 1.5 GB.")

    def _fake_gmail():
        hits.append("gmail")
        return "Master, you have 2 unread emails."

    def _fake_shop(cmd, **_kw):
        assert ash_shop._SEARCH_AMZ_RE.match(cmd), f"Shop handler received non-search command: {cmd!r}"
        hits.append(f"shop:{cmd}")
        return "Found 3 Amazon India results for USB hub, Master."

    class _FakeSnap:
        process_name = "Code.exe"
        window_title = "ash_wake.py - Visual Studio Code"
        vscode_file = "ash_wake.py"
        vscode_folder = "ASH-AI"
        capture_ms = 1.2

    def _fake_snap(**_kw):
        hits.append("context_snapshot")
        return _FakeSnap()

    def _fake_doctor(**_kw):
        hits.append("status_doctor")
        return (True, "GREEN")

    def _fake_subproc(cmd, **_kw):
        if isinstance(cmd, (list, tuple)) and cmd and str(cmd[0]).lower() == "nvidia-smi":
            return types.SimpleNamespace(returncode=0, stdout="1024, 8192\n", stderr="")
        raise AssertionError(f"Unexpected subprocess.run: {cmd!r}")

    fake_du = types.SimpleNamespace(total=500 * 1024**3, used=400 * 1024**3, free=100 * 1024**3)

    with (
        patch.object(ash_wake, "_call_local_chat_llm", side_effect=_fail_chat),
        patch.object(ash_wake.httpx, "post", side_effect=_fail_external),
        patch.object(ash_wake, "_route_intent_llm", return_value=None),
        patch.object(webbrowser, "open", side_effect=_fail_external),
        patch.object(os, "startfile", side_effect=_fail_external, create=True),
        patch.object(ash_wake.subprocess, "run", side_effect=_fake_subproc),
        patch.object(ash_sys, "find_game_or_folder_size", side_effect=_fake_size),
        patch.object(ash_sys, "inspect_named_targets", return_value=None),
        patch.object(ash_wake, "_check_gmail", side_effect=_fake_gmail),
        patch.object(ash_ops, "NOTES_FILE", fake_notes),
        patch.object(ash_shop, "handle_shop_command", side_effect=_fake_shop),
        patch.object(ash_context, "capture_snapshot", side_effect=_fake_snap),
        patch.object(ash_context, "format_for_prompt", return_value="MOCK_SNAP"),
        patch.object(ash_policy, "is_panic_stopped", return_value=False),
        patch.object(ash_policy, "run_doctor", side_effect=_fake_doctor),
        patch.object(ash_tasks, "get_task", return_value=None),
        patch.object(shutil, "disk_usage", return_value=fake_du),
    ):
        replies = {}
        for ex in examples:
            rep = ash_wake.process_user_turn(
                ex,
                {"history": []},
                web_search_fn=_fake_web,
                llm_guess_fn=lambda *_a, **_k: None,
            )
            assert rep and isinstance(rep, str), f"Empty reply for {ex!r}"
            replies[ex] = rep

    assert web_called == [], f"Unexpected web search calls: {web_called}"
    assert "size:Downloads" in hits
    assert "gmail" in hits
    assert fake_notes.exists() and "buy pens" in fake_notes.read_text(encoding="utf-8")
    assert "shop:amazon search USB hub" in hits
    assert "context_snapshot" in hits
    assert "status_doctor" in hits
    assert "1.5 gb" in replies["size of Downloads"].lower()
    assert "unread emails" in replies["check my email"].lower()
    assert "saved" in replies["save note buy pens"].lower()
    assert "amazon india" in replies["search amazon for USB hub"].lower()
    assert "code.exe" in replies["what am I doing"].lower()
    assert "status briefing ready" in replies["show ash status"].lower()

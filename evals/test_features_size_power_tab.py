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
        assert "System & Hardware Inspectors" in res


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
    assert "System & Hardware Inspectors" in reply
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

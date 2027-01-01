import ast
import sys
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import ash_jarvis_screen as js
import ash_understand as au
import ash_wake


def test_show_and_hide_screen_commands_do_not_clash_with_screen_features():
    assert js.parse_jarvis_screen_command("show screen") == "show"
    assert js.parse_jarvis_screen_command("Show the screen.") == "show"
    assert js.parse_jarvis_screen_command("hide screen") == "hide"
    assert js.parse_jarvis_screen_command("Hide the screen!") == "hide"

    for other in (
        "check my screen",
        "watch my screen for 10 sec",
        "what's on my screen",
        "show me where to click for File",
        "highlight Settings",
    ):
        assert js.parse_jarvis_screen_command(other) is None, f"Clashed with: {other!r}"


def test_no_network_ports_or_conversation_disk_writes():
    src_path = Path(__file__).resolve().parents[1] / "src" / "ash_jarvis_screen.py"
    tree = ast.parse(src_path.read_text(encoding="utf-8"))
    banned_roots = {"socket", "http", "urllib", "requests", "httpx"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in banned_roots
                assert "QtNetwork" not in alias.name and "QtOpenGL" not in alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in banned_roots
            assert "QtNetwork" not in node.module and "QtOpenGL" not in node.module
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
            raise AssertionError("ash_jarvis_screen.py must not write conversation or files to disk")


def test_living_ember_states_and_hide_closes_process():
    for raw, exp in (
        ("idle", "Standby"),
        ("listening", "Listening"),
        ("thinking", "Thinking"),
        ("speaking", "Speaking"),
        ("error", "Error"),
        ("ollama_off", "Error"),
    ):
        assert js.normalize_hud_state(raw) == exp

    motions = {js.STATE_STYLE[s]["motion"] for s in ("Standby", "Listening", "Thinking", "Speaking", "Error")}
    assert len(motions) == 5

    ctrl = js.JarvisScreenController()
    closed = []
    with patch.object(ctrl, "close", side_effect=lambda: closed.append(True)):
        ctrl.hide()
    assert closed == [True]


def test_living_ember_renderer_produces_real_per_pixel_alpha():
    rend = js.LivingEmberRenderer(width=160, height=140)
    for st in ("Standby", "Listening", "Thinking", "Speaking", "Error"):
        rgba = rend.render_state_rgba(st, 1.7)
        assert rgba.shape == (140, 160, 4)
        a = rgba[..., 3]
        # Must have real transparent corners AND soft semi-transparent per-pixel glow
        assert float(a[0, 0]) < 0.05
        semi = np.sum((a > 0.05) & (a < 0.90))
        assert int(semi) > 200, f"Expected soft per-pixel alpha in {st}, got {semi}"
        bgra = rend.to_premultiplied_bgra(rgba)
        assert bgra.dtype == np.uint8 and bgra.shape == (140, 160, 4)


def test_cpu_metric_reports_real_nonzero_load():
    # Blocking short sample must report real non-zero system CPU (never stuck at 0%)
    m = js.read_system_metrics(cpu_interval=0.15)
    if m["cpu_pct"] <= 0.0:
        end = time.perf_counter() + 0.20
        _s = 0
        while time.perf_counter() < end:
            _s += 1
        m = js.read_system_metrics(cpu_interval=0.15)
    assert m["cpu_pct"] > 0.0
    assert m["ram_total_gb"] > 0.0


def test_dpi_scaled_layout_fits_display():
    w, h, eff = js.compute_scaled_layout(1.5, 1920, 1080)
    assert w <= int(1920 * 0.90) and h <= int(1080 * 0.86)
    assert eff > 1.0


def test_real_typing_path_show_and_hide_screen():
    called: list[str] = []
    with (
        patch.object(js._CONTROLLER, "show", side_effect=lambda: (called.append("show"), True)[1]),
        patch.object(js._CONTROLLER, "hide", side_effect=lambda: called.append("hide")),
        patch.object(ash_wake, "_call_local_chat_llm", side_effect=AssertionError("Must not call chat LLM")),
        patch.object(ash_wake, "_route_intent_llm", return_value=None),
    ):
        r1 = ash_wake.process_user_turn(
            "show screen", {"history": []},
            web_search_fn=lambda _q: "", llm_guess_fn=lambda *_a, **_k: None,
        )
        r2 = ash_wake.process_user_turn(
            "hide screen", {"history": []},
            web_search_fn=lambda _q: "", llm_guess_fn=lambda *_a, **_k: None,
        )
    assert "showing the ash screen" in r1.lower()
    assert "closed" in r2.lower()
    assert called == ["show", "hide"]


def test_black_hole_voice_question_never_triggers_amazon():
    cmd = "I was saying what is black hole"
    bogus_guess = {"intent": "amazon_search", "query": "black hole"}
    assert au.validate_llm_guess(cmd, bogus_guess) is None

    # Explicit shopping request is still accepted
    shop_guess = {"intent": "amazon_search", "query": "usb c cable"}
    assert au.validate_llm_guess("search amazon for usb c cable", shop_guess) is not None

    with (
        patch.object(ash_wake, "_call_local_chat_llm", return_value="A black hole is a region of spacetime with extreme gravity."),
        patch.object(ash_wake, "_route_intent_llm", return_value=None),
    ):
        reply = ash_wake.process_user_turn(
            cmd,
            {"history": []},
            web_search_fn=lambda _q: "",
            llm_guess_fn=lambda *_a, **_k: bogus_guess,
        )
    assert "amazon" not in reply.lower()
    assert "black hole" in reply.lower()

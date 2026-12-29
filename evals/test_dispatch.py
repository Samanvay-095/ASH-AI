import sys
from pathlib import Path
from types import SimpleNamespace
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ash_dispatch import METRIC_DISPATCH, INSPECTOR_DISPATCH, handle_dispatch_command


def _fake_run(stdout_text=""):
    calls = []
    def _runner(cmd, **kwargs):
        calls.append(cmd)
        return SimpleNamespace(stdout=stdout_text, returncode=0)
    return _runner, calls


@pytest.mark.parametrize(
    "cmd,expected",
    [
        ("wavehedges 1, 2, 3 | 2, 4, 6", "1.5"),
        ("motyka 1, 2, 3 | 2, 4, 6", "0.666667"),
        ("ruzicka 1, 2, 3 | 2, 4, 6", "0.5"),
        ("clark 1, 2, 3 | 2, 4, 6", "0.57735"),
        ("pearson 1, 2, 3 | 2, 4, 6", "1"),
    ],
)
def test_dispatch_metrics_end_to_end(cmd, expected):
    runner, calls = _fake_run()
    out = handle_dispatch_command(cmd, run_fn=runner)
    assert out is not None and expected in out
    assert len(calls) == 0


@pytest.mark.parametrize(
    "cmd",
    [
        "wavehedges 1, 2",
        "motyka 1, 2 | 3",
        "pearson abc | def",
    ],
)
def test_dispatch_metrics_invalid_input(cmd):
    runner, calls = _fake_run()
    out = handle_dispatch_command(cmd, run_fn=runner)
    assert out is not None and "requires two non-empty equal-length vectors" in out
    assert len(calls) == 0


@pytest.mark.parametrize(
    "cmd,sample_stdout,expected_fragment",
    [
        ("listening ports summary", "80\n443\n5432", "80, 443, 5432"),
        ("top memory processes", "chrome=812.5MB\ncode=410.2MB", "chrome=812.5MB"),
        ("top cpu processes", "python=42.1s\nsystem=18.0s", "python=42.1s"),
        ("startup apps summary", "OneDrive\nDiscord", "OneDrive, Discord"),
        ("battery health summary", "Charge=87% Status=2", "Charge=87%"),
        ("system health snapshot", "CPU=14.2% FreeRAM=8.5GB/16.0GB", "CPU=14.2%"),
        ("disk space summary", "C: 120.4GB free / 476.9GB", "120.4GB free"),
        ("network adapters summary", "Wi-Fi=866 Mbps", "Wi-Fi=866 Mbps"),
        ("gpu status summary", "NVIDIA GeForce RTX 4060 (OK)", "RTX 4060"),
    ],
)
def test_dispatch_inspectors_end_to_end(cmd, sample_stdout, expected_fragment):
    runner, calls = _fake_run(sample_stdout)
    out = handle_dispatch_command(cmd, run_fn=runner)
    assert out is not None and expected_fragment in out
    assert len(calls) == 1


def test_dispatch_port_lookup_active():
    runner, calls = _fake_run("Listen:python(PID 4242)")
    out = handle_dispatch_command("who is on port 8080", run_fn=runner)
    assert out is not None and "Port 8080: Listen:python(PID 4242)" in out
    assert len(calls) == 1


def test_dispatch_port_lookup_empty():
    runner, _ = _fake_run("")
    out = handle_dispatch_command("check port 9999", run_fn=runner)
    assert out is not None and "Nothing appears to be listening on port 9999" in out


def test_dispatch_port_lookup_invalid():
    runner, calls = _fake_run()
    out = handle_dispatch_command("check port 70000", run_fn=runner)
    assert out is not None and "between 1 and 65535" in out
    assert len(calls) == 0


def test_dispatch_clipboard_stats():
    runner, calls = _fake_run("hello world\nhello ash")
    out = handle_dispatch_command("clipboard stats", run_fn=runner)
    assert out is not None and "2 lines, 4 words (3 unique)" in out
    assert len(calls) == 1


def test_dispatch_clipboard_stats_empty():
    runner, _ = _fake_run("   ")
    out = handle_dispatch_command("clipboard stats", run_fn=runner)
    assert out is not None and "clipboard is empty" in out


def test_dispatch_help():
    runner, calls = _fake_run()
    out = handle_dispatch_command("dispatch help", run_fn=runner)
    assert out is not None and "pearson" in out and "System health snapshot" in out
    assert len(calls) == 0


def test_dispatch_inspector_empty_fallback():
    runner, _ = _fake_run("")
    out = handle_dispatch_command("battery health summary", run_fn=runner)
    assert out is not None and "couldn't retrieve" in out


def test_dispatch_unmatched_returns_none():
    runner, calls = _fake_run()
    assert handle_dispatch_command("open youtube", run_fn=runner) is None
    assert len(calls) == 0


def test_dispatch_hook_present_in_wake():
    wake_src = (Path(__file__).resolve().parents[1] / "src" / "ash_wake.py").read_text(encoding="utf-8")
    assert "Unified Dispatch Table Hook (ash_dispatch.py: metrics + Windows inspectors)" in wake_src
    assert len(METRIC_DISPATCH) >= 5
    assert len(INSPECTOR_DISPATCH) >= 9


def test_dispatch_docs_synced():
    doc = (Path(__file__).resolve().parents[1] / "docs" / "DISPATCH_COMMANDS.md").read_text(encoding="utf-8")
    for key in METRIC_DISPATCH:
        assert key in doc
    for _, title, _ in INSPECTOR_DISPATCH:
        assert title in doc


def test_dispatch_smoke_latency():
    import time
    runner, _ = _fake_run("hello ash")
    t0 = time.perf_counter()
    res = handle_dispatch_command("clipboard stats", run_fn=runner)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert res is not None and "2 words" in res
    assert elapsed_ms < 100.0


def test_natural_phrasing_and_self_knowledge():
    import types
    import ash_dispatch

    def fake_run(cmd, **kwargs):
        return types.SimpleNamespace(stdout="chrome=120.5s\n", returncode=0)

    res_cpu = ash_dispatch.handle_dispatch_command("tell me the top cpu procceses going on", run_fn=fake_run)
    assert res_cpu and "Top CPU processes" in res_cpu

    res_ram = ash_dispatch.handle_dispatch_command("what's eating ram right now", run_fn=fake_run)
    assert res_ram and "Top memory processes" in res_ram

    res_caps = ash_dispatch.handle_dispatch_command("what can you do", run_fn=fake_run)
    assert res_caps and len(res_caps.splitlines()) <= 6
    assert "amazon" in res_caps.lower() and "GREEN" not in res_caps and ".py" not in res_caps

    res_files = ash_dispatch.handle_dispatch_command("list ash files", run_fn=fake_run)
    assert res_files and "src/ash_policy.py" in res_files

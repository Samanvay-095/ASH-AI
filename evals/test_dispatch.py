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
    assert len(calls) == 1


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
    ],
)
def test_dispatch_inspectors_end_to_end(cmd, sample_stdout, expected_fragment):
    runner, calls = _fake_run(sample_stdout)
    out = handle_dispatch_command(cmd, run_fn=runner)
    assert out is not None and expected_fragment in out
    assert len(calls) == 1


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
    assert len(INSPECTOR_DISPATCH) >= 5

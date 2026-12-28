"""Tests for _speak_interruptible key handling with a fake msvcrt."""
from __future__ import annotations

import ash_wake


class _FakeStream:
    def __init__(self, active_polls: int):
        self._remaining = active_polls

    @property
    def active(self) -> bool:
        if self._remaining <= 0:
            return False
        self._remaining -= 1
        return True


class _FakeMsvcrt:
    def __init__(self, initial: list[bytes] | None = None):
        self.buf: list[bytes] = list(initial or [])

    def kbhit(self) -> bool:
        return bool(self.buf)

    def getch(self) -> bytes:
        return self.buf.pop(0)


class _FakeSoundDevice:
    def __init__(self, fake_msvcrt: _FakeMsvcrt, keys_on_play: list[bytes], active_polls: int = 5):
        self.fake_msvcrt = fake_msvcrt
        self.keys_on_play = list(keys_on_play)
        self.active_polls = active_polls
        self.stream: _FakeStream | None = None
        self.stop_calls = 0

    def play(self, data, sr):
        self.stream = _FakeStream(self.active_polls)
        self.fake_msvcrt.buf.extend(self.keys_on_play)

    def get_stream(self):
        return self.stream

    def stop(self):
        self.stop_calls += 1


def _run_with_keys(monkeypatch, keys: list[bytes], pre_play: list[bytes] | None = None):
    fake_msvcrt = _FakeMsvcrt(pre_play)
    fake_sd = _FakeSoundDevice(fake_msvcrt, keys)
    monkeypatch.setattr(ash_wake, "msvcrt", fake_msvcrt)
    monkeypatch.setattr(ash_wake, "sd", fake_sd)
    monkeypatch.setattr(ash_wake.sf, "read", lambda *_a, **_kw: ([0.0], 24000))
    monkeypatch.setattr(ash_wake.time, "sleep", lambda _s: None)
    result = ash_wake._speak_interruptible(b"fake-wav")
    return result, fake_msvcrt, fake_sd


def test_space_interrupts_and_prints_key(monkeypatch, capsys):
    res, ms, fake_sd = _run_with_keys(monkeypatch, [b" "])
    assert res is True
    assert fake_sd.stop_calls >= 1
    assert ms.buf == []
    assert capsys.readouterr().out.strip() == "[Interrupted (b' ') - listening...]"


def test_lone_esc_interrupts_and_prints_key(monkeypatch, capsys):
    res, ms, fake_sd = _run_with_keys(monkeypatch, [b"\x1b"])
    assert res is True
    assert fake_sd.stop_calls >= 1
    assert ms.buf == []
    assert capsys.readouterr().out.strip() == "[Interrupted (b'\\x1b') - listening...]"


def test_enter_does_not_interrupt(monkeypatch, capsys):
    res, ms, _sd = _run_with_keys(monkeypatch, [b"\r"])
    assert res is False
    assert ms.buf == []
    assert capsys.readouterr().out == ""


def test_escape_sequence_does_not_interrupt(monkeypatch, capsys):
    res, ms, _sd = _run_with_keys(monkeypatch, [b"\x1b", b"[", b"I"])
    assert res is False
    assert ms.buf == []
    assert capsys.readouterr().out == ""


def test_escape_sequence_does_not_swallow_later_space(monkeypatch, capsys):
    res, ms, _sd = _run_with_keys(monkeypatch, [b"\x1b", b"[", b"I", b" "])
    assert res is True
    assert ms.buf == []
    assert capsys.readouterr().out.strip() == "[Interrupted (b' ') - listening...]"


def test_extended_key_and_newline_do_not_interrupt(monkeypatch, capsys):
    for keys in ([b"\n"], [b"\x00", b" "], [b"\xe0", b"H"]):
        res, ms, _sd = _run_with_keys(monkeypatch, keys)
        assert res is False
        assert ms.buf == []
        assert capsys.readouterr().out == ""


def test_pre_play_buffer_is_drained(monkeypatch, capsys):
    res, ms, _sd = _run_with_keys(monkeypatch, [], pre_play=[b" ", b"\x1b"])
    assert res is False
    assert ms.buf == []
    assert capsys.readouterr().out == ""

"""ASH Chat Window — PyQt6 desktop interface (Part 2).

- Reuses LivingEmberRenderer and states from ash_jarvis_screen.py (zero GPU VRAM).
- All typed, spoken, wake-word, and Yes/No inputs route through ash_wake.process_user_turn()
  with every safety gate intact.
- Built-in "Hey Ash" wake word listener with a Mic On/Off button:
  * Self-voice mute guard: never listens while ASH is speaking (+ cooldown window).
  * Single-ASH mic lock: refuses mic capture if terminal ASH (ash_wake.py) or another
    ASH chat window already owns the microphone.
- System tray icon (ASH icon) with Open, Mute/Unmute Mic, and Quit. Closing the window
  hides it to the tray and notifies once.
- Strips "[no action taken]" from displayed replies in the window.
- Each Yes/No confirmation pair is bound to a single-use token for the exact pending
  question it was shown for; stale or reused clicks are ignored.
- All chat text (including web, email, or screen content) is rendered strictly as
  Qt.TextFormat.PlainText — never executed, no auto-loaded links or images.
- Zero open network ports, zero chat history saved to disk, background worker threads
  so the UI never freezes while ASH thinks.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from typing import Any, Callable
import urllib.request

import numpy as np
import psutil

import ash_jarvis_screen as ember_mod
import ash_wake

# Palette
COL_BG = "#1D1519"
COL_SIDE = "#171013"
COL_TEXT = "#EFE6DC"
COL_USER_GREY = "#ABA098"
COL_MUTED = "#8A7E77"
COL_EMBER = "#FFB454"
COL_MAPLE = "#C2434F"
COL_BTN_RED = "#A8323E"
COL_TEAL = "#8FC4B8"
COL_INPUT_BG = "#261C21"
COL_BORDER = "#35282F"

PENDING_STATE_KEYS: tuple[str, ...] = (
    "pending_wa",
    "pending_shop",
    "pending_screen",
    "pending_forget",
    "pending_delete_notes",
    "pending_clear_clipboard",
    "pending_empty_recycle_bin",
    "pending_vault_remove",
)

_NO_ACTION_TAG_RE = re.compile(r"\s*\[\s*no\s+action\s+taken\s*\]\s*", re.IGNORECASE)
_SELF_VOICE_COOLDOWN_S = 0.65
_MIC_MUTEX_NAME = "Local\\ASH_AI_Chat_Mic_Lock"
_INSTANCE_MUTEX_NAME = "Local\\ASH_AI_Chat_Single_Instance"
_RAISE_EVENT_NAME = "Local\\ASH_AI_Chat_Raise_Event"


def format_reply_for_display(text: str) -> str:
    """Remove '[no action taken]' tags from replies shown in the chat window."""
    raw = str(text or "")
    cleaned = _NO_ACTION_TAG_RE.sub(" ", raw)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([.,!?;:])", r"\1", cleaned)
    return cleaned.strip()


_WAKE_PHRASE_RE = re.compile(
    r"\b(?:(?:hey|he|here|ok|okay|yo|hi|hello|listen|wake\s+up)\s+)?(?:ash(?:\s+ai)?|ashe|hash|jarvis)\b",
    re.IGNORECASE,
)


def extract_wake_command(transcript: str) -> tuple[bool, str]:
    """Check if transcript contains the 'Hey Ash' wake phrase.

    Returns (woke, remaining_command).
    """
    raw = str(transcript or "").strip()
    if not raw:
        return False, ""
    m = _WAKE_PHRASE_RE.search(raw)
    if not m:
        return False, ""
    tail = raw[m.end():].strip(" ,.!?:;-")
    return True, tail


def _active_pending_fingerprint(state: dict[str, Any]) -> str | None:
    """Return a stable fingerprint for the currently active pending confirmation, or None."""
    parts: list[str] = []
    for k in PENDING_STATE_KEYS:
        val = state.get(k)
        if val is not None:
            parts.append(f"{k}:{repr(val)}")
    clarifier = state.get("clarifier")
    if clarifier is not None:
        pend = getattr(clarifier, "pending", None)
        if pend is not None:
            parts.append(f"clarifier:{repr(pend)}")
    if not parts:
        return None
    raw = "|".join(parts).encode("utf-8", errors="replace")
    return hashlib.sha256(raw).hexdigest()[:16]


def find_ash_icon_path() -> Path | None:
    """Locate the user's ASH .ico icon without hardcoding any username."""
    home = Path.home()
    candidates = (
        Path(__file__).resolve().parent / "ash.ico",
        home / ".openjarvis" / "ash.ico",
        home / "Downloads" / "ash.ico",
    )
    for cand in candidates:
        try:
            if cand.is_file():
                return cand
        except Exception:
            continue
    return None


def compute_chat_window_geometry(
    avail_x: int,
    avail_y: int,
    avail_w: int,
    avail_h: int,
    target_w: int = 1100,
    target_h: int = 720,
    frame_w: int = 18,
    frame_h: int = 44,
) -> tuple[int, int, int, int]:
    """Return (x, y, client_w, client_h) guaranteed to fit above the taskbar at any DPI scale."""
    max_w = max(680, int(avail_w) - frame_w - 16)
    max_h = max(460, int(avail_h) - frame_h - 16)
    w = min(int(target_w), max_w)
    h = min(int(target_h), max_h)
    x = int(avail_x) + max(8, (int(avail_w) - w - frame_w) // 2)
    y = int(avail_y) + max(6, (int(avail_h) - h - frame_h) // 2)
    return x, y, w, h


def has_other_ash_process(
    proc_records: list[dict[str, Any]],
    my_pid: int,
    script_names: tuple[str, ...],
) -> bool:
    """Return True if any unrelated Python process runs one of script_names.

    Excludes my_pid, its ancestor chain (e.g., venv pythonw.exe launcher shim),
    and its direct child processes so a single ASH launch never flags itself.
    """
    ppid_by_pid: dict[int, int] = {}
    children_of_me: set[int] = set()
    for rec in proc_records:
        pid = rec.get("pid")
        ppid = rec.get("ppid")
        if isinstance(pid, int) and isinstance(ppid, int):
            ppid_by_pid[pid] = ppid
            if ppid == my_pid:
                children_of_me.add(pid)

    ignored_pids: set[int] = {my_pid} | children_of_me
    cur = my_pid
    for _ in range(16):
        par = ppid_by_pid.get(cur)
        if not par or par in ignored_pids or par <= 0:
            break
        ignored_pids.add(par)
        cur = par

    for rec in proc_records:
        pid = rec.get("pid")
        if not isinstance(pid, int) or pid in ignored_pids:
            continue
        name = str(rec.get("name") or "").lower()
        if "python" not in name:
            continue
        cmdline = rec.get("cmdline") or []
        for arg in cmdline:
            low = str(arg or "").replace("/", "\\").lower()
            for target in script_names:
                if low.endswith("\\" + target) or low == target:
                    return True
    return False


def _find_other_ash_script(script_names: tuple[str, ...]) -> bool:
    my_pid = os.getpid()
    records: list[dict[str, Any]] = []
    try:
        for proc in psutil.process_iter(["pid", "ppid", "name", "cmdline"]):
            try:
                records.append(dict(proc.info))
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
    except Exception:
        return False
    return has_other_ash_process(records, my_pid, script_names)


class SingleInstanceGuard:
    """OS-level single-instance guard + wake-to-front signal (no network ports or disk writes)."""

    def __init__(
        self,
        mutex_name: str = _INSTANCE_MUTEX_NAME,
        event_name: str = _RAISE_EVENT_NAME,
    ) -> None:
        self._mutex = SingleMicMutex(name=mutex_name)
        self._event_name = event_name
        self._event_handle: int | None = None
        self._stop_ev = threading.Event()
        self._thread: threading.Thread | None = None

    def acquire(self) -> bool:
        if not self._mutex.acquire():
            return False
        if os.name == "nt":
            try:
                k32 = ctypes.windll.kernel32
                h = k32.CreateEventW(None, False, False, self._event_name)
                if h:
                    self._event_handle = int(h)
            except Exception:
                self._event_handle = None
        return True

    def signal_existing(self) -> bool:
        if os.name != "nt":
            return False
        signaled = False
        try:
            k32 = ctypes.windll.kernel32
            h = k32.OpenEventW(0x0002, False, self._event_name)  # EVENT_MODIFY_STATE
            if h:
                k32.SetEvent(h)
                k32.CloseHandle(h)
                signaled = True
        except Exception:
            pass
        try:
            u32 = ctypes.windll.user32
            hwnd = u32.FindWindowW(None, "ASH")
            if hwnd:
                u32.ShowWindow(hwnd, 9)  # SW_RESTORE
                u32.SetForegroundWindow(hwnd)
                signaled = True
        except Exception:
            pass
        return signaled

    def start_raise_listener(self, on_raise: Callable[[], None]) -> None:
        if os.name != "nt" or not self._event_handle:
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_ev.clear()
        ev_h = self._event_handle

        def _waiter() -> None:
            k32 = ctypes.windll.kernel32
            while not self._stop_ev.is_set():
                res = k32.WaitForSingleObject(ev_h, 250)
                if res == 0 and not self._stop_ev.is_set():
                    try:
                        on_raise()
                    except Exception:
                        pass

        self._thread = threading.Thread(target=_waiter, name="ash-chat-raise", daemon=True)
        self._thread.start()

    def release(self) -> None:
        self._stop_ev.set()
        if self._event_handle is not None and os.name == "nt":
            h = self._event_handle
            self._event_handle = None
            try:
                ctypes.windll.kernel32.SetEvent(h)
                ctypes.windll.kernel32.CloseHandle(h)
            except Exception:
                pass
        self._mutex.release()


def is_terminal_ash_running() -> bool:
    """Return True if another Python process is running terminal ASH (ash_wake.py)."""
    return _find_other_ash_script(("ash_wake.py",))


def is_other_ash_running() -> bool:
    """Return True if terminal ASH (ash_wake.py) or another ASH chat window is running."""
    return _find_other_ash_script(("ash_wake.py", "ash_chat_window.py"))


class SingleMicMutex:
    """OS-level named mutex (zero disk writes) ensuring only one ASH chat window holds the mic."""

    def __init__(self, name: str = _MIC_MUTEX_NAME) -> None:
        self._name = name
        self._handle: int | None = None

    def acquire(self) -> bool:
        if self._handle is not None:
            return True
        if os.name != "nt":
            self._handle = 1
            return True
        try:
            k32 = ctypes.windll.kernel32
            h = k32.CreateMutexW(None, True, self._name)
            if not h:
                return False
            err = k32.GetLastError()
            if err == 183:  # ERROR_ALREADY_EXISTS
                k32.CloseHandle(h)
                return False
            self._handle = int(h)
            return True
        except Exception:
            return True

    def release(self) -> None:
        if self._handle is None:
            return
        h = self._handle
        self._handle = None
        if os.name == "nt":
            try:
                k32 = ctypes.windll.kernel32
                k32.ReleaseMutex(h)
                k32.CloseHandle(h)
            except Exception:
                pass


def check_ollama_online(timeout_s: float = 0.8) -> bool:
    """Client-only loopback check to local Ollama (opens no listening port)."""
    try:
        req = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return int(getattr(resp, "status", 0)) == 200
    except Exception:
        return False


def check_mic_available() -> bool:
    """Best-effort check whether an audio input device is present."""
    try:
        import sounddevice as sd
        devs = sd.query_devices()
        return any(int(d.get("max_input_channels", 0)) > 0 for d in devs)
    except Exception:
        return False


# Lazy-loaded local Whisper model shared by Speak and Hey Ash wake listener
_STT_LOCK = threading.Lock()
_STT_MODEL: Any = None


def _get_stt_model() -> Any:
    global _STT_MODEL
    if _STT_MODEL is not None:
        return _STT_MODEL
    with _STT_LOCK:
        if _STT_MODEL is None:
            from faster_whisper import WhisperModel
            _STT_MODEL = WhisperModel("small.en", device="cpu", compute_type="int8", local_files_only=True)
    return _STT_MODEL


def _capture_voice_once(wake_mode: bool = False, startup_silence_seconds: float = 6.0) -> str:
    """Record one utterance using ash_wake's local microphone + faster-whisper."""
    try:
        wav_bytes = ash_wake.record_until_silence(startup_silence_seconds=startup_silence_seconds)
        if not wav_bytes:
            return ""
        stt = _get_stt_model()
        return str(ash_wake._transcribe(stt, wav_bytes, wake_mode=wake_mode) or "").strip()
    except Exception:
        return ""


class WakeWordEngine:
    """Background 'Hey Ash' wake-word listener with self-voice mute and single-ASH mic lock."""

    def __init__(
        self,
        *,
        on_wake_command: Callable[[str], None],
        on_wake_only: Callable[[], None] | None = None,
        on_conflict: Callable[[], None] | None = None,
        listen_fn: Callable[[bool], str] | None = None,
        other_ash_running_fn: Callable[[], bool] | None = None,
        mic_mutex: SingleMicMutex | None = None,
        cooldown_s: float = _SELF_VOICE_COOLDOWN_S,
        auto_start_thread: bool = True,
    ) -> None:
        self._on_wake_command = on_wake_command
        self._on_wake_only = on_wake_only
        self._on_conflict = on_conflict
        self._listen_fn = listen_fn or (
            lambda wake_mode: _capture_voice_once(
                wake_mode=wake_mode,
                startup_silence_seconds=1.6 if wake_mode else 5.5,
            )
        )
        self._other_ash_fn = other_ash_running_fn or is_other_ash_running
        self._mutex = mic_mutex or SingleMicMutex()
        self._cooldown_s = float(cooldown_s)
        self._auto_start_thread = bool(auto_start_thread)

        self._stop_ev = threading.Event()
        self._enabled_ev = threading.Event()
        self._speaking_ev = threading.Event()
        self._busy_ev = threading.Event()
        self._last_spoke_end = 0.0
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    @property
    def enabled(self) -> bool:
        return self._enabled_ev.is_set()

    @property
    def is_speaking(self) -> bool:
        return self._speaking_ev.is_set()

    def in_self_voice_guard(self, now: float | None = None) -> bool:
        """True while ASH is speaking or inside the post-speech echo cooldown."""
        if self._speaking_ev.is_set():
            return True
        t = time.monotonic() if now is None else now
        return (t - self._last_spoke_end) < self._cooldown_s

    def set_speaking(self, speaking: bool) -> None:
        if speaking:
            self._speaking_ev.set()
        else:
            self._last_spoke_end = time.monotonic()
            self._speaking_ev.clear()

    def set_busy(self, busy: bool) -> None:
        if busy:
            self._busy_ev.set()
        else:
            self._busy_ev.clear()

    def set_enabled(self, on: bool) -> tuple[bool, str]:
        """Enable or disable wake-word listening. Enforces single-ASH mic ownership."""
        with self._lock:
            if not on:
                self._enabled_ev.clear()
                self._mutex.release()
                return False, "muted"
            if self._other_ash_fn():
                self._enabled_ev.clear()
                self._mutex.release()
                return False, "conflict"
            if not self._mutex.acquire():
                self._enabled_ev.clear()
                return False, "conflict"
            self._enabled_ev.set()
            if self._auto_start_thread and (self._thread is None or not self._thread.is_alive()):
                self._stop_ev.clear()
                self._thread = threading.Thread(target=self._loop, name="ash-chat-wake", daemon=True)
                self._thread.start()
            return True, "listening"

    def stop(self) -> None:
        self._stop_ev.set()
        self._enabled_ev.clear()
        self._mutex.release()

    def poll_once(self) -> str | None:
        """Run one guarded wake-word listen cycle (also directly testable).

        Returns the extracted command if triggered, or None if skipped/no wake word.
        """
        if not self._enabled_ev.is_set() or self._stop_ev.is_set():
            return None
        if self._busy_ev.is_set() or self.in_self_voice_guard():
            return None
        if self._other_ash_fn():
            self._enabled_ev.clear()
            self._mutex.release()
            if self._on_conflict:
                self._on_conflict()
            return None

        started_at = time.monotonic()
        heard = str(self._listen_fn(True) or "").strip()

        # Discard anything captured if ASH spoke during recording or mic was muted mid-capture
        if (
            not heard
            or not self._enabled_ev.is_set()
            or self._stop_ev.is_set()
            or self.in_self_voice_guard()
            or self._last_spoke_end >= started_at
        ):
            return None

        woke, cmd = extract_wake_command(heard)
        if not woke:
            return None

        if not cmd:
            if self._on_wake_only:
                self._on_wake_only()
            # Record the follow-up command immediately after "Hey Ash"
            cmd_start = time.monotonic()
            cmd = str(self._listen_fn(False) or "").strip()
            if (
                not cmd
                or not self._enabled_ev.is_set()
                or self.in_self_voice_guard()
                or self._last_spoke_end >= cmd_start
            ):
                return None

        self._on_wake_command(cmd)
        return cmd

    def _loop(self) -> None:
        while not self._stop_ev.is_set():
            if not self._enabled_ev.is_set() or self._busy_ev.is_set() or self.in_self_voice_guard():
                self._stop_ev.wait(0.15)
                continue
            try:
                self.poll_once()
            except Exception:
                self._stop_ev.wait(0.4)


class ChatSessionController:
    """Thread-safe controller routing all UI inputs through ash_wake.process_user_turn()."""

    def __init__(
        self,
        *,
        turn_fn: Callable[..., str] | None = None,
        turn_kwargs: dict[str, Any] | None = None,
        state: dict[str, Any] | None = None,
    ) -> None:
        self._turn_fn = turn_fn or ash_wake.process_user_turn
        self._turn_kwargs = dict(turn_kwargs or {})
        self.state: dict[str, Any] = state if state is not None else {"history": []}
        self._lock = threading.Lock()
        self._busy = False
        self._token_seq = 0
        self._active_token: str | None = None
        self._active_fingerprint: str | None = None

    @property
    def active_confirmation_token(self) -> str | None:
        with self._lock:
            return self._active_token

    @property
    def is_busy(self) -> bool:
        with self._lock:
            return self._busy

    def _refresh_pending_token_locked(self) -> str | None:
        fp = _active_pending_fingerprint(self.state)
        if fp is None:
            self._active_fingerprint = None
            self._active_token = None
            return None
        if fp != self._active_fingerprint or self._active_token is None:
            self._token_seq += 1
            self._active_fingerprint = fp
            self._active_token = f"confirm_{self._token_seq}_{fp[:8]}"
        return self._active_token

    def run_turn_sync(self, text: str) -> tuple[str, str | None]:
        """Run one user turn through process_user_turn() and return (reply, confirm_token)."""
        cmd = str(text or "").strip()
        if not cmd:
            return "", self.active_confirmation_token
        with self._lock:
            self._busy = True
        try:
            reply = str(self._turn_fn(cmd, self.state, source="user", **self._turn_kwargs) or "")
            with self._lock:
                tok = self._refresh_pending_token_locked()
            return reply, tok
        finally:
            with self._lock:
                self._busy = False

    def answer_confirmation_sync(self, token: str, accepted: bool) -> tuple[bool, str, str | None]:
        """Answer a pending confirmation ONLY if token matches the active pending question."""
        with self._lock:
            if not token or token != self._active_token:
                return False, "", self._active_token
            fp = _active_pending_fingerprint(self.state)
            if fp is None or fp != self._active_fingerprint:
                self._active_token = None
                self._active_fingerprint = None
                return False, "", None
            self._active_token = None
            self._active_fingerprint = None

        reply, next_tok = self.run_turn_sync("yes" if accepted else "no")
        return True, reply, next_tok

    def submit_async(
        self,
        text: str,
        on_done: Callable[[str, str, str | None, Exception | None], None],
    ) -> bool:
        """Execute a turn on a daemon thread so the UI never freezes."""
        cmd = str(text or "").strip()
        if not cmd:
            return False
        with self._lock:
            if self._busy:
                return False
            self._busy = True

        def _worker() -> None:
            try:
                reply = str(self._turn_fn(cmd, self.state, source="user", **self._turn_kwargs) or "")
                with self._lock:
                    tok = self._refresh_pending_token_locked()
                    self._busy = False
                on_done(cmd, reply, tok, None)
            except Exception as exc:
                with self._lock:
                    self._busy = False
                on_done(cmd, "", self.active_confirmation_token, exc)

        threading.Thread(target=_worker, name="ash-chat-turn", daemon=True).start()
        return True

    def answer_confirmation_async(
        self,
        token: str,
        accepted: bool,
        on_done: Callable[[str, str, str | None, Exception | None], None],
    ) -> bool:
        """Validate token for the exact pending question, then run yes/no on a background thread."""
        with self._lock:
            if self._busy or not token or token != self._active_token:
                return False
            fp = _active_pending_fingerprint(self.state)
            if fp is None or fp != self._active_fingerprint:
                self._active_token = None
                self._active_fingerprint = None
                return False
            self._active_token = None
            self._active_fingerprint = None
            self._busy = True

        cmd = "yes" if accepted else "no"

        def _worker() -> None:
            try:
                reply = str(self._turn_fn(cmd, self.state, source="user", **self._turn_kwargs) or "")
                with self._lock:
                    tok = self._refresh_pending_token_locked()
                    self._busy = False
                on_done(cmd, reply, tok, None)
            except Exception as exc:
                with self._lock:
                    self._busy = False
                on_done(cmd, "", self.active_confirmation_token, exc)

        threading.Thread(target=_worker, name="ash-chat-confirm", daemon=True).start()
        return True


# ==============================================================================
# PyQt6 UI Widgets (pure software raster, plain-text-only chat bubbles)
# ==============================================================================

def create_chat_window(
    controller: ChatSessionController | None = None,
    *,
    voice_fn: Callable[[], str] | None = None,
    wake_listen_fn: Callable[[bool], str] | None = None,
    ollama_check_fn: Callable[[], bool] | None = None,
    mic_check_fn: Callable[[], bool] | None = None,
    terminal_ash_running_fn: Callable[[], bool] | None = None,
    enable_tray: bool = True,
    auto_enable_wake: bool = False,
    demo_mode: bool = False,
) -> Any:
    """Build and return the ASH PyQt6 MainWindow (caller owns QApplication)."""
    from PyQt6.QtCore import QObject, QRectF, Qt, QTimer, pyqtSignal
    from PyQt6.QtGui import (
        QAction,
        QColor,
        QFont,
        QFontDatabase,
        QIcon,
        QImage,
        QLinearGradient,
        QPainter,
        QPen,
    )
    from PyQt6.QtWidgets import (
        QApplication,
        QFrame,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMenu,
        QPushButton,
        QScrollArea,
        QSizePolicy,
        QSystemTrayIcon,
        QVBoxLayout,
        QWidget,
    )

    text_font_name, cjk_font_name = ember_mod._pick_qt_fonts(QFontDatabase)
    ctrl = controller or ChatSessionController()
    _voice = voice_fn or (lambda: _capture_voice_once(wake_mode=False))
    _check_ollama = ollama_check_fn or check_ollama_online
    _check_mic = mic_check_fn or check_mic_available
    _check_other_ash = terminal_ash_running_fn or is_other_ash_running

    class _Bridge(QObject):
        turn_finished = pyqtSignal(str, str, object, object)
        voice_finished = pyqtSignal(str, object)
        wake_command = pyqtSignal(str)
        wake_only = pyqtSignal()
        wake_conflict = pyqtSignal()
        status_updated = pyqtSignal(bool, bool, bool, dict)
        raise_requested = pyqtSignal()

    class _EmberCanvas(QWidget):
        """Left-panel widget rendering LivingEmberRenderer + red 灰 hanko seal."""

        def __init__(self) -> None:
            super().__init__()
            self.setMinimumSize(200, 170)
            self.setMaximumHeight(224)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            self._renderer = ember_mod.LivingEmberRenderer(width=256, height=224)
            self._bgra_buf: np.ndarray | None = None
            self._state = "Standby"
            self._prev_state = "Standby"
            self._blend = 1.0
            self._state_age = 10.0
            self._t = 0.0

            self._timer = QTimer(self)
            self._timer.timeout.connect(self._tick)
            self._timer.start(60)

        def set_ember_state(self, state: str) -> None:
            nxt = ember_mod.normalize_hud_state(state)
            if nxt != self._state:
                self._prev_state = self._state
                self._state = nxt
                self._blend = 0.0
                self._state_age = 0.0

        def _tick(self) -> None:
            if self._blend < 1.0:
                self._blend = min(1.0, self._blend + 0.14)
            self._state_age += 0.06
            self._t += 0.06
            self.update()

        def paintEvent(self, event: Any) -> None:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

            w, h = self.width(), self.height()
            curr_rgba = self._renderer.render_state_rgba(self._state, self._t, self._state_age)
            if self._blend < 0.99 and self._prev_state != self._state:
                prev_rgba = self._renderer.render_state_rgba(self._prev_state, self._t, 10.0)
                rgba = prev_rgba * (1.0 - self._blend) + curr_rgba * self._blend
            else:
                rgba = curr_rgba
            self._bgra_buf = self._renderer.to_premultiplied_bgra(rgba)
            qimg = QImage(
                self._bgra_buf.data,
                self._renderer.w,
                self._renderer.h,
                self._renderer.w * 4,
                QImage.Format.Format_ARGB32_Premultiplied,
            )

            art_h = max(120, min(h - 6, 214))
            art_w = int(art_h * (self._renderer.w / float(self._renderer.h)))
            art_x = (w - art_w) // 2
            art_y = (h - art_h) // 2
            p.drawImage(QRectF(art_x, art_y, art_w, art_h), qimg)

            # Red square hanko seal (灰) nestled beside the ember
            seal_sz = 28
            sx = min(w - seal_sz - 10, art_x + art_w - 32)
            sy = art_y + art_h - 48
            p.setPen(QPen(QColor("#8E2C36"), 1.5))
            p.setBrush(QColor(COL_MAPLE))
            p.drawRoundedRect(QRectF(sx, sy, seal_sz, seal_sz), 3.0, 3.0)
            sf = QFont(cjk_font_name, 13)
            sf.setBold(True)
            p.setFont(sf)
            p.setPen(QColor("#F5EFE8"))
            p.drawText(QRectF(sx, sy - 1, seal_sz, seal_sz), Qt.AlignmentFlag.AlignCenter, "灰")
            p.end()

    class _EmberMapleBar(QWidget):
        """Thin vertical ember-to-maple (#FFB454 -> #C2434F) line beside ASH replies."""

        def __init__(self) -> None:
            super().__init__()
            self.setFixedWidth(3)
            self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

        def paintEvent(self, event: Any) -> None:
            p = QPainter(self)
            grad = QLinearGradient(0.0, 0.0, 0.0, float(max(1, self.height())))
            grad.setColorAt(0.0, QColor(COL_EMBER))
            grad.setColorAt(1.0, QColor(COL_MAPLE))
            p.fillRect(self.rect(), grad)
            p.end()

    class AshChatWindow(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.controller = ctrl
            self.setWindowTitle("ASH")

            icon_path = find_ash_icon_path()
            self._app_icon: QIcon | None = None
            if icon_path is not None:
                ic = QIcon(str(icon_path))
                if not ic.isNull():
                    self._app_icon = ic
                    self.setWindowIcon(ic)

            self.setMinimumSize(760, 480)
            screen = QApplication.primaryScreen()
            if screen is not None:
                sg = screen.availableGeometry()
                gx, gy, gw, gh = compute_chat_window_geometry(sg.x(), sg.y(), sg.width(), sg.height())
                self.resize(gw, gh)
                self.move(gx, gy)
            else:
                self.resize(1020, 640)

            self._stop_ev = threading.Event()
            self._bridge = _Bridge()
            self._bridge.turn_finished.connect(self._on_turn_finished)
            self._bridge.voice_finished.connect(self._on_voice_finished)
            self._bridge.wake_command.connect(self._on_wake_command)
            self._bridge.wake_only.connect(self._on_wake_only)
            self._bridge.wake_conflict.connect(self._on_wake_conflict)
            self._bridge.status_updated.connect(self._on_status_updated)
            self._bridge.raise_requested.connect(self.open_from_tray)

            self._confirm_rows: dict[str, tuple[QPushButton, QPushButton, QLabel]] = {}
            self._message_labels: list[QLabel] = []
            self._ollama_online = True
            self._mic_ready = True
            self._other_ash_active = bool(_check_other_ash())
            self._term_warn_shown = False
            self._listening = False
            self._quitting = False
            self._tray_notice_shown = False
            self.tray_notice_count = 0

            self.wake_engine = WakeWordEngine(
                on_wake_command=lambda cmd: self._bridge.wake_command.emit(cmd),
                on_wake_only=lambda: self._bridge.wake_only.emit(),
                on_conflict=lambda: self._bridge.wake_conflict.emit(),
                listen_fn=wake_listen_fn,
                other_ash_running_fn=_check_other_ash,
            )

            self.setStyleSheet(
                f"QMainWindow, QWidget#root {{ background-color: {COL_BG}; color: {COL_TEXT}; }}"
                f"QFrame#sidePanel {{ background-color: {COL_SIDE}; border-right: 1px solid {COL_BORDER}; }}"
                f"QScrollArea {{ background-color: {COL_BG}; border: none; }}"
                f"QWidget#chatBody {{ background-color: {COL_BG}; }}"
                f"QLineEdit#inputBox {{"
                f"  background-color: {COL_INPUT_BG}; color: {COL_TEXT};"
                f"  border: 1px solid {COL_BORDER}; border-radius: 8px; padding: 9px 14px;"
                f"  font-family: '{text_font_name}'; font-size: 12pt;"
                f"}}"
                f"QLineEdit#inputBox:focus {{ border: 1px solid {COL_EMBER}; }}"
                f"QPushButton#sendBtn {{"
                f"  background-color: {COL_BTN_RED}; color: {COL_TEXT}; border: none;"
                f"  border-radius: 8px; padding: 9px 18px; font-family: '{text_font_name}'; font-size: 11pt; font-weight: bold;"
                f"}}"
                f"QPushButton#sendBtn:hover {{ background-color: {COL_MAPLE}; }}"
                f"QPushButton#sendBtn:disabled {{ background-color: #4A2B30; color: #8A7E77; }}"
                f"QPushButton#speakBtn {{"
                f"  background-color: #271E23; color: {COL_TEAL}; border: 1px solid {COL_TEAL};"
                f"  border-radius: 8px; padding: 9px 14px; font-family: '{text_font_name}'; font-size: 11pt;"
                f"}}"
                f"QPushButton#speakBtn:hover {{ background-color: #2E282C; }}"
                f"QPushButton#speakBtn:disabled {{ background-color: #221A1E; color: #7C726C; border-color: #44373D; }}"
                f"QPushButton#micToggleBtn {{"
                f"  background-color: #241B20; color: {COL_TEXT}; border: 1px solid {COL_BORDER};"
                f"  border-radius: 7px; padding: 7px 12px; font-family: '{text_font_name}'; font-size: 9pt;"
                f"}}"
                f"QPushButton#micToggleBtn[active='true'] {{"
                f"  background-color: #1F2A2A; color: {COL_TEAL}; border: 1px solid {COL_TEAL};"
                f"}}"
                f"QPushButton#yesBtn {{"
                f"  background-color: {COL_BTN_RED}; color: {COL_TEXT}; border: none;"
                f"  border-radius: 6px; padding: 6px 18px; font-family: '{text_font_name}'; font-size: 10pt; font-weight: bold;"
                f"}}"
                f"QPushButton#yesBtn:hover {{ background-color: {COL_MAPLE}; }}"
                f"QPushButton#noBtn {{"
                f"  background-color: #292025; color: {COL_TEXT}; border: 1px solid {COL_BORDER};"
                f"  border-radius: 6px; padding: 6px 18px; font-family: '{text_font_name}'; font-size: 10pt;"
                f"}}"
                f"QPushButton#noBtn:hover {{ border-color: {COL_EMBER}; }}"
                f"QScrollBar:vertical {{ background: {COL_BG}; width: 8px; margin: 0px; }}"
                f"QScrollBar::handle:vertical {{ background: #3A2C33; border-radius: 4px; min-height: 24px; }}"
                f"QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}"
            )

            root = QWidget()
            root.setObjectName("root")
            self.setCentralWidget(root)
            main_lay = QHBoxLayout(root)
            main_lay.setContentsMargins(0, 0, 0, 0)
            main_lay.setSpacing(0)

            # ---- Left Side Panel ----
            side = QFrame()
            side.setObjectName("sidePanel")
            side.setFixedWidth(276)
            side_lay = QVBoxLayout(side)
            side_lay.setContentsMargins(18, 16, 18, 14)
            side_lay.setSpacing(7)

            title_row = QHBoxLayout()
            title_lbl = QLabel("ASH")
            title_lbl.setFont(QFont(text_font_name, 15, QFont.Weight.Bold))
            title_lbl.setStyleSheet(f"color: {COL_TEXT}; letter-spacing: 3px;")
            title_row.addWidget(title_lbl)
            title_row.addStretch(1)
            side_lay.addLayout(title_row)

            self.ember_widget = _EmberCanvas()
            side_lay.addWidget(self.ember_widget, 1)

            self.state_lbl = QLabel("Standby")
            self.state_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.state_lbl.setFont(QFont(text_font_name, 12, QFont.Weight.Bold))
            self.state_lbl.setStyleSheet(f"color: {COL_EMBER}; margin-top: 1px;")
            side_lay.addWidget(self.state_lbl)

            self.mic_toggle_btn = QPushButton("Mic: Off (Hey Ash)")
            self.mic_toggle_btn.setObjectName("micToggleBtn")
            self.mic_toggle_btn.setProperty("active", "false")
            self.mic_toggle_btn.clicked.connect(self.toggle_mic_wake)
            side_lay.addWidget(self.mic_toggle_btn)

            sep = QFrame()
            sep.setFrameShape(QFrame.Shape.HLine)
            sep.setStyleSheet(f"background-color: {COL_BORDER}; max-height: 1px; margin: 5px 0px;")
            side_lay.addWidget(sep)

            def _status_row(caption: str, initial: str, col: str) -> QLabel:
                row = QHBoxLayout()
                k = QLabel(caption)
                k.setFont(QFont(text_font_name, 9))
                k.setStyleSheet(f"color: {COL_MUTED};")
                v = QLabel(initial)
                v.setFont(QFont(text_font_name, 9))
                v.setStyleSheet(f"color: {col};")
                v.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                row.addWidget(k)
                row.addStretch(1)
                row.addWidget(v)
                side_lay.addLayout(row)
                return v

            self.ollama_lbl = _status_row("Ollama", "Checking...", COL_EMBER)
            self.mic_lbl = _status_row(
                "Mic",
                "Busy (other ASH)" if self._other_ash_active else "Muted",
                COL_MAPLE if self._other_ash_active else COL_MUTED,
            )
            self.ram_lbl = _status_row("Memory", "—", COL_TEXT)
            self.vram_lbl = _status_row("GPU VRAM", "—", COL_TEXT)

            side_lay.addStretch(1)

            self.foot_lbl = QLabel("Local • No port • Not saved")
            self.foot_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.foot_lbl.setFont(QFont(text_font_name, 8))
            self.foot_lbl.setStyleSheet(f"color: {COL_MUTED};")
            side_lay.addWidget(self.foot_lbl)

            main_lay.addWidget(side)

            # ---- Right Chat Column ----
            right = QWidget()
            right_lay = QVBoxLayout(right)
            right_lay.setContentsMargins(24, 18, 24, 14)
            right_lay.setSpacing(12)

            self.scroll = QScrollArea()
            self.scroll.setWidgetResizable(True)
            self.chat_body = QWidget()
            self.chat_body.setObjectName("chatBody")
            self.chat_lay = QVBoxLayout(self.chat_body)
            self.chat_lay.setContentsMargins(4, 4, 10, 6)
            self.chat_lay.setSpacing(14)
            self.chat_lay.addStretch(1)
            self.scroll.setWidget(self.chat_body)
            right_lay.addWidget(self.scroll, 1)

            # Input bar
            input_row = QHBoxLayout()
            input_row.setSpacing(10)
            self.input_box = QLineEdit()
            self.input_box.setObjectName("inputBox")
            self.input_box.setPlaceholderText("Ask ASH anything, or say \"Hey Ash\"...")
            self.input_box.returnPressed.connect(self.on_send_clicked)

            self.speak_btn = QPushButton("Speak")
            self.speak_btn.setObjectName("speakBtn")
            self.speak_btn.clicked.connect(self.on_speak_clicked)

            self.send_btn = QPushButton("Send")
            self.send_btn.setObjectName("sendBtn")
            self.send_btn.clicked.connect(self.on_send_clicked)

            input_row.addWidget(self.input_box, 1)
            input_row.addWidget(self.speak_btn)
            input_row.addWidget(self.send_btn)
            right_lay.addLayout(input_row)

            main_lay.addWidget(right, 1)

            # ---- System Tray Icon (Open, Mute/Unmute Mic, Quit) ----
            self.tray_icon: QSystemTrayIcon | None = None
            self.tray_open_action: QAction | None = None
            self.tray_mute_action: QAction | None = None
            self.tray_quit_action: QAction | None = None
            if enable_tray and QSystemTrayIcon.isSystemTrayAvailable():
                tray = QSystemTrayIcon(self)
                if self._app_icon is not None:
                    tray.setIcon(self._app_icon)
                tray.setToolTip("ASH AI")
                menu = QMenu()
                self.tray_open_action = QAction("Open", self)
                self.tray_open_action.triggered.connect(self.open_from_tray)
                self.tray_mute_action = QAction("Unmute Mic (Hey Ash)", self)
                self.tray_mute_action.triggered.connect(self.toggle_mic_wake)
                self.tray_quit_action = QAction("Quit", self)
                self.tray_quit_action.triggered.connect(self.quit_app)
                menu.addAction(self.tray_open_action)
                menu.addAction(self.tray_mute_action)
                menu.addSeparator()
                menu.addAction(self.tray_quit_action)
                tray.setContextMenu(menu)
                tray.activated.connect(self._on_tray_activated)
                tray.show()
                self.tray_icon = tray

            if demo_mode:
                self._populate_demo()
            else:
                self.append_ash_message(
                    "Embers are warm, Master. Type below, press Speak, or turn on the mic for \"Hey Ash\"."
                )
                if self._other_ash_active:
                    self._notify_other_ash_mic_lock()
                elif auto_enable_wake:
                    self.set_mic_wake_enabled(True)

            threading.Thread(target=self._status_loop, name="ash-chat-status", daemon=True).start()

        def _sync_mic_ui(self) -> None:
            on = self.wake_engine.enabled
            if on:
                self.mic_toggle_btn.setText("Mic: On (Hey Ash)")
                self.mic_toggle_btn.setProperty("active", "true")
                if self.tray_mute_action is not None:
                    self.tray_mute_action.setText("Mute Mic")
                if not self._listening:
                    self.mic_lbl.setText("Hey Ash On")
                    self.mic_lbl.setStyleSheet(f"color: {COL_TEAL};")
            else:
                self.mic_toggle_btn.setText("Mic: Off (Hey Ash)")
                self.mic_toggle_btn.setProperty("active", "false")
                if self.tray_mute_action is not None:
                    self.tray_mute_action.setText("Unmute Mic")
                if self._other_ash_active:
                    self.mic_lbl.setText("Busy (other ASH)")
                    self.mic_lbl.setStyleSheet(f"color: {COL_MAPLE};")
                elif self._mic_ready:
                    self.mic_lbl.setText("Muted")
                    self.mic_lbl.setStyleSheet(f"color: {COL_MUTED};")
                else:
                    self.mic_lbl.setText("Unavailable")
                    self.mic_lbl.setStyleSheet(f"color: {COL_MUTED};")
            self.mic_toggle_btn.style().unpolish(self.mic_toggle_btn)
            self.mic_toggle_btn.style().polish(self.mic_toggle_btn)

        def set_mic_wake_enabled(self, on: bool) -> bool:
            ok, reason = self.wake_engine.set_enabled(on)
            if on and not ok and reason == "conflict":
                self._other_ash_active = True
                self._notify_other_ash_mic_lock()
            self._sync_mic_ui()
            return ok

        def toggle_mic_wake(self) -> None:
            self.set_mic_wake_enabled(not self.wake_engine.enabled)

        def _on_tray_activated(self, reason: Any) -> None:
            from PyQt6.QtWidgets import QSystemTrayIcon
            if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
                self.open_from_tray()

        def request_raise_from_thread(self) -> None:
            try:
                self._bridge.raise_requested.emit()
            except RuntimeError:
                pass

        def open_from_tray(self) -> None:
            self.showNormal()
            self.raise_()
            self.activateWindow()

        def quit_app(self) -> None:
            self._quitting = True
            self._stop_ev.set()
            self.wake_engine.stop()
            if self.tray_icon is not None:
                self.tray_icon.hide()
            self.close()
            app = QApplication.instance()
            if app is not None:
                app.quit()

        def _notify_other_ash_mic_lock(self) -> None:
            self.mic_lbl.setText("Busy (other ASH)")
            self.mic_lbl.setStyleSheet(f"color: {COL_MAPLE};")
            self.speak_btn.setToolTip("Another ASH instance already owns the mic. Close it to use voice here.")
            if not self._term_warn_shown:
                self._term_warn_shown = True
                self.append_ash_message(
                    "Another ASH instance (terminal ASH or another window) is already running and owns the microphone, Master. "
                    "Voice is paused here so only one ASH uses the mic — typing works normally."
                )

        def _on_wake_conflict(self) -> None:
            self._other_ash_active = True
            self._notify_other_ash_mic_lock()
            self._sync_mic_ui()

        def _on_wake_only(self) -> None:
            self.set_ui_state("Listening")
            self.mic_lbl.setText("Listening")
            self.mic_lbl.setStyleSheet(f"color: {COL_TEAL};")

        def _on_wake_command(self, cmd: str) -> None:
            text = str(cmd or "").strip()
            if not text or self.controller.is_busy:
                return
            if not self.isVisible():
                self.open_from_tray()
            self.input_box.setText(text)
            self.on_send_clicked()

        def _populate_demo(self) -> None:
            self.set_ui_state("Standby")
            self.append_user_message("what is a black hole")
            self.append_ash_message(
                "A black hole is a region of spacetime where gravity is so strong that nothing, not even light, can escape."
            )
            self.append_user_message("clear clipboard")
            self.append_ash_message(
                "Clear your Windows clipboard now, Master? Reply yes or no.",
                confirm_token="demo_confirm_1",
            )

        def _status_loop(self) -> None:
            psutil.cpu_percent(interval=None)
            while not self._stop_ev.is_set():
                ol = bool(_check_ollama())
                mc = bool(_check_mic())
                other = bool(_check_other_ash())
                m = ember_mod.read_system_metrics(cpu_interval=0.1)
                try:
                    self._bridge.status_updated.emit(ol, mc, other, m)
                except RuntimeError:
                    break
                self._stop_ev.wait(3.5)

        def _on_status_updated(self, ollama_ok: bool, mic_ok: bool, other_running: bool, metrics: dict[str, Any]) -> None:
            self._ollama_online = ollama_ok
            self._mic_ready = mic_ok
            self._other_ash_active = other_running

            if ollama_ok:
                self.ollama_lbl.setText("Online")
                self.ollama_lbl.setStyleSheet(f"color: {COL_TEAL};")
                if not self.controller.is_busy and not self._listening:
                    self.set_ui_state("Standby")
            else:
                self.ollama_lbl.setText("Offline")
                self.ollama_lbl.setStyleSheet(f"color: {COL_MAPLE};")
                if not self.controller.is_busy:
                    self.set_ui_state("Error")

            if other_running:
                if self.wake_engine.enabled:
                    self.wake_engine.set_enabled(False)
                self._notify_other_ash_mic_lock()
            else:
                self._term_warn_shown = False
                self.speak_btn.setToolTip("")
            self._sync_mic_ui()

            ram_u = float(metrics.get("ram_used_gb", 0.0))
            ram_t = float(metrics.get("ram_total_gb", 0.0))
            ram_p = float(metrics.get("ram_pct", 0.0))
            self.ram_lbl.setText(f"{ram_u:.1f}/{ram_t:.0f} GB ({ram_p:.0f}%)")

            gu = metrics.get("gpu_used_mb")
            gt = metrics.get("gpu_total_mb")
            if gu is not None and gt:
                self.vram_lbl.setText(f"{gu}/{gt} MB")
            else:
                self.vram_lbl.setText("N/A")

        def set_ui_state(self, state: str) -> None:
            norm = ember_mod.normalize_hud_state(state)
            self.ember_widget.set_ember_state(norm)
            self.state_lbl.setText(norm)
            accent = ember_mod.STATE_STYLE.get(norm, ember_mod.STATE_STYLE["Standby"])["accent"]
            self.state_lbl.setStyleSheet(f"color: {accent}; margin-top: 1px;")

        def _scroll_to_bottom(self) -> None:
            QTimer.singleShot(
                20,
                lambda: self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum()),
            )

        def _make_plain_label(self, text: str, font: QFont, style: str, align: Qt.AlignmentFlag) -> QLabel:
            lbl = QLabel()
            lbl.setTextFormat(Qt.TextFormat.PlainText)
            lbl.setOpenExternalLinks(False)
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lbl.setWordWrap(True)
            lbl.setAlignment(align)
            lbl.setFont(font)
            lbl.setStyleSheet(style)
            lbl.setText(str(text or ""))
            self._message_labels.append(lbl)
            return lbl

        def append_user_message(self, text: str) -> QLabel:
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(80, 0, 0, 0)
            lay.addStretch(1)
            f = QFont(text_font_name, 11)
            f.setItalic(True)
            lbl = self._make_plain_label(
                text,
                f,
                f"color: {COL_USER_GREY}; padding: 4px 2px;",
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
            )
            lbl.setMaximumWidth(560)
            lay.addWidget(lbl)
            self.chat_lay.insertWidget(self.chat_lay.count() - 1, row)
            self._scroll_to_bottom()
            return lbl

        def append_ash_message(self, text: str, confirm_token: str | None = None) -> QLabel:
            display_text = format_reply_for_display(text)
            wrap = QWidget()
            outer = QVBoxLayout(wrap)
            outer.setContentsMargins(0, 0, 60, 0)
            outer.setSpacing(8)

            msg_row = QHBoxLayout()
            msg_row.setContentsMargins(0, 0, 0, 0)
            msg_row.setSpacing(12)
            bar = _EmberMapleBar()
            msg_row.addWidget(bar)

            f = QFont(text_font_name, 11)
            lbl = self._make_plain_label(
                display_text,
                f,
                f"color: {COL_TEXT}; padding: 2px 0px;",
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            )
            msg_row.addWidget(lbl, 1)
            outer.addLayout(msg_row)

            if confirm_token:
                btn_row = QHBoxLayout()
                btn_row.setContentsMargins(15, 2, 0, 0)
                btn_row.setSpacing(10)
                yes_btn = QPushButton("Yes")
                yes_btn.setObjectName("yesBtn")
                no_btn = QPushButton("No")
                no_btn.setObjectName("noBtn")
                status_tag = QLabel("")
                status_tag.setTextFormat(Qt.TextFormat.PlainText)
                status_tag.setFont(QFont(text_font_name, 9))
                status_tag.setStyleSheet(f"color: {COL_MUTED};")

                yes_btn.clicked.connect(lambda _checked=False, tok=confirm_token: self._on_confirm_clicked(tok, True))
                no_btn.clicked.connect(lambda _checked=False, tok=confirm_token: self._on_confirm_clicked(tok, False))

                btn_row.addWidget(yes_btn)
                btn_row.addWidget(no_btn)
                btn_row.addWidget(status_tag)
                btn_row.addStretch(1)
                outer.addLayout(btn_row)
                self._confirm_rows[confirm_token] = (yes_btn, no_btn, status_tag)

            self.chat_lay.insertWidget(self.chat_lay.count() - 1, wrap)
            self._scroll_to_bottom()
            return lbl

        def _disable_confirm_row(self, token: str, note: str) -> None:
            row = self._confirm_rows.get(token)
            if not row:
                return
            yb, nb, tag = row
            yb.setEnabled(False)
            nb.setEnabled(False)
            tag.setText(note)

        def _disable_all_stale_confirm_rows(self, keep_token: str | None = None) -> None:
            for tok, (yb, nb, tag) in list(self._confirm_rows.items()):
                if tok != keep_token and yb.isEnabled():
                    yb.setEnabled(False)
                    nb.setEnabled(False)
                    if not tag.text():
                        tag.setText("expired")

        def _set_busy_controls(self, busy: bool) -> None:
            self.wake_engine.set_busy(busy)
            self.send_btn.setEnabled(not busy)
            self.speak_btn.setEnabled(not busy)
            self.input_box.setEnabled(not busy)

        def on_send_clicked(self) -> None:
            text = self.input_box.text().strip()
            if not text or self.controller.is_busy:
                return
            self.input_box.clear()
            self._disable_all_stale_confirm_rows(keep_token=None)
            self.append_user_message(text)
            self._set_busy_controls(True)
            self.set_ui_state("Thinking")
            started = self.controller.submit_async(
                text,
                lambda cmd, rep, tok, err: self._bridge.turn_finished.emit(cmd, rep, tok, err),
            )
            if not started:
                self._set_busy_controls(False)
                self.set_ui_state("Standby" if self._ollama_online else "Error")

        def _on_confirm_clicked(self, token: str, accepted: bool) -> None:
            if self.controller.is_busy:
                return
            label_word = "Yes" if accepted else "No"
            started = self.controller.answer_confirmation_async(
                token,
                accepted,
                lambda cmd, rep, tok, err: self._bridge.turn_finished.emit(cmd, rep, tok, err),
            )
            if not started:
                self._disable_confirm_row(token, "expired")
                return
            self._disable_confirm_row(token, "answered: " + label_word.lower())
            self._disable_all_stale_confirm_rows(keep_token=None)
            self.append_user_message(label_word)
            self._set_busy_controls(True)
            self.set_ui_state("Thinking")

        def _on_turn_finished(self, _cmd: str, reply: str, confirm_token: object, err: object) -> None:
            self._set_busy_controls(False)
            if err is not None:
                self.set_ui_state("Error")
                self.append_ash_message(f"Could not complete that turn, Master ({type(err).__name__}).")
                return
            tok_str = str(confirm_token) if confirm_token else None
            self._disable_all_stale_confirm_rows(keep_token=tok_str)
            # Mark speaking while the Speaking state / reply is active so wake listener never hears ASH
            self.wake_engine.set_speaking(True)
            self.set_ui_state("Speaking")
            self.append_ash_message(reply or "Done, Master.", confirm_token=tok_str)

            def _end_speaking() -> None:
                self.wake_engine.set_speaking(False)
                if not self.controller.is_busy and not self._listening:
                    self.set_ui_state("Standby" if self._ollama_online else "Error")

            QTimer.singleShot(1400, _end_speaking)

        def on_speak_clicked(self) -> None:
            if self.controller.is_busy or self._listening:
                return
            if bool(_check_other_ash()):
                self._other_ash_active = True
                self._notify_other_ash_mic_lock()
                return

            self._listening = True
            self._set_busy_controls(True)
            self.set_ui_state("Listening")
            self.mic_lbl.setText("Listening")
            self.mic_lbl.setStyleSheet(f"color: {COL_TEAL};")

            def _rec_worker() -> None:
                try:
                    heard = str(_voice() or "").strip()
                    self._bridge.voice_finished.emit(heard, None)
                except Exception as exc:
                    self._bridge.voice_finished.emit("", exc)

            threading.Thread(target=_rec_worker, name="ash-chat-voice", daemon=True).start()

        def _on_voice_finished(self, heard: str, err: object) -> None:
            self._listening = False
            self._sync_mic_ui()
            if err is not None or not heard:
                self._set_busy_controls(False)
                self.set_ui_state("Standby" if self._ollama_online else "Error")
                return
            self.input_box.setText(heard)
            self._set_busy_controls(False)
            self.on_send_clicked()

        def closeEvent(self, event: Any) -> None:
            # Closing the window hides it to the system tray and notifies once (unless Quitting)
            if not self._quitting and self.tray_icon is not None:
                event.ignore()
                self.hide()
                if not self._tray_notice_shown:
                    self._tray_notice_shown = True
                    self.tray_notice_count += 1
                    try:
                        self.tray_icon.showMessage(
                            "ASH",
                            "ASH is still running in the system tray. Right-click the tray icon to open, mute mic, or quit.",
                            self._app_icon or self.tray_icon.icon(),
                            4000,
                        )
                    except Exception:
                        pass
                return
            self._stop_ev.set()
            self.wake_engine.stop()
            if self.tray_icon is not None:
                self.tray_icon.hide()
            super().closeEvent(event)

    return AshChatWindow()


def run_chat_app(screenshot_path: str | None = None, demo_mode: bool = False) -> None:
    os.environ.setdefault("QT_OPENGL", "software")
    os.environ.setdefault("QT_QUICK_BACKEND", "software")

    instance_guard: SingleInstanceGuard | None = None
    if not screenshot_path:
        instance_guard = SingleInstanceGuard()
        if not instance_guard.acquire():
            instance_guard.signal_existing()
            return

    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ASH.AI.ChatWindow")
        except Exception:
            pass

    from PyQt6.QtCore import Qt, QTimer
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QApplication

    QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseSoftwareOpenGL)
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    icon_path = find_ash_icon_path()
    if icon_path is not None:
        ic = QIcon(str(icon_path))
        if not ic.isNull():
            app.setWindowIcon(ic)

    win = create_chat_window(demo_mode=demo_mode, enable_tray=not bool(screenshot_path), auto_enable_wake=not demo_mode and not bool(screenshot_path))
    if instance_guard is not None:
        instance_guard.start_raise_listener(win.request_raise_from_thread)
        app.aboutToQuit.connect(instance_guard.release)
    win.show()
    win.raise_()

    if screenshot_path:
        def _capture_and_exit() -> None:
            try:
                app.processEvents()
                fg = win.frameGeometry()
                dpr = float(win.devicePixelRatioF())
                gx, gy = int(round(fg.x() * dpr)), int(round(fg.y() * dpr))
                gw, gh = int(round(fg.width() * dpr)), int(round(fg.height() * dpr))
                ps_cmd = (
                    "Add-Type -AssemblyName System.Drawing; "
                    f"$bmp = New-Object System.Drawing.Bitmap({gw}, {gh}); "
                    "$g = [System.Drawing.Graphics]::FromImage($bmp); "
                    f"$g.CopyFromScreen({gx}, {gy}, 0, 0, $bmp.Size); "
                    "$g.Dispose(); "
                    f"$bmp.Save('{screenshot_path.replace(chr(39), chr(39)*2)}', [System.Drawing.Imaging.ImageFormat]::Png); "
                    "$bmp.Dispose()"
                )
                flags = 0x08000000 if os.name == "nt" else 0
                subprocess.run(
                    ["powershell", "-NoProfile", "-Command", ps_cmd],
                    check=True, capture_output=True, text=True, timeout=10, creationflags=flags,
                )
                sg = app.primaryScreen().availableGeometry()
                fits = (fg.y() >= sg.y()) and (fg.y() + fg.height() <= sg.y() + sg.height())
                print(
                    f"CHAT_P2_SS: frame={fg.width()}x{fg.height()} avail={sg.width()}x{sg.height()} "
                    f"fits_above_taskbar={fits} path={screenshot_path}"
                )
            finally:
                win.quit_app()

        QTimer.singleShot(1100, _capture_and_exit)

    app.exec()


if __name__ == "__main__":
    ss = None
    demo = "--demo" in sys.argv
    if "--screenshot" in sys.argv:
        idx = sys.argv.index("--screenshot")
        if idx + 1 < len(sys.argv):
            ss = sys.argv[idx + 1]
    run_chat_app(screenshot_path=ss, demo_mode=demo)

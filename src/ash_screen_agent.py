"""Scoped Windows screen control (Notepad-only, global kill switch, UI Automation)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import asdict, dataclass
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable

import psutil

import ash_policy as pol

# Win32 constants for global kill switch: Ctrl + Alt + Shift + F12
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
VK_F12 = 0x7B
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

DEFAULT_HOTKEY_ID = 0x4153  # "AS"
DEFAULT_HOTKEY_MODS = MOD_CONTROL | MOD_ALT | MOD_SHIFT | MOD_NOREPEAT
DEFAULT_HOTKEY_VK = VK_F12
DEFAULT_HOTKEY_LABEL = "Ctrl+Alt+Shift+F12"

KILL_LATENCY_GATE_MS = 200.0


@dataclass(frozen=True)
class ForegroundWindow:
    hwnd: int
    pid: int
    process: str
    title: str


@dataclass(frozen=True)
class ScreenAction:
    tool: str  # "ash-gui.click" | "ash-gui.type_text"
    expected_process: str
    expected_title_substr: str = ""
    target: str = ""
    text: str = ""
    field_type: str = ""
    is_password: bool = False


def is_running_as_admin() -> bool:
    if os.name != "nt":
        return False
    try:
        shell32 = ctypes.windll.shell32
        shell32.IsUserAnAdmin.restype = wintypes.BOOL
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False


def _user32():
    u32 = ctypes.windll.user32
    u32.GetForegroundWindow.restype = wintypes.HWND
    u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    u32.GetWindowTextLengthW.restype = ctypes.c_int
    u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u32.GetWindowTextW.restype = ctypes.c_int
    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    u32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    u32.GetCursorPos.restype = wintypes.BOOL
    u32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    u32.RegisterHotKey.restype = wintypes.BOOL
    u32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    u32.UnregisterHotKey.restype = wintypes.BOOL
    u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    u32.GetMessageW.restype = wintypes.BOOL
    u32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u32.PostThreadMessageW.restype = wintypes.BOOL
    return u32


def is_corner_failsafe_active() -> bool:
    """Secondary failsafe: cursor slammed to top-left corner (0, 0)."""
    if os.name != "nt":
        return False
    try:
        pt = wintypes.POINT()
        if _user32().GetCursorPos(ctypes.byref(pt)):
            return pt.x <= 1 and pt.y <= 1
    except Exception:
        return False
    return False


def get_foreground_window() -> ForegroundWindow | None:
    """Return the currently active foreground window's hwnd, pid, process name, and title."""
    if os.name != "nt":
        return None
    u32 = _user32()
    hwnd = int(u32.GetForegroundWindow() or 0)
    if not hwnd:
        return None
    length = u32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(max(length + 1, 256))
    u32.GetWindowTextW(hwnd, buf, len(buf))
    pid = wintypes.DWORD(0)
    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    proc_name = ""
    if pid.value:
        try:
            proc_name = psutil.Process(int(pid.value)).name().lower()
        except Exception:
            proc_name = ""
    return ForegroundWindow(hwnd=hwnd, pid=int(pid.value), process=proc_name, title=buf.value)


class GlobalKillSwitch:
    """Win32 RegisterHotKey listener that works even when another app has foreground focus."""

    def __init__(
        self,
        *,
        hotkey_id: int = DEFAULT_HOTKEY_ID,
        modifiers: int = DEFAULT_HOTKEY_MODS,
        vk: int = DEFAULT_HOTKEY_VK,
        label: str = DEFAULT_HOTKEY_LABEL,
        register_fn: Callable[[int, int, int], bool] | None = None,
        unregister_fn: Callable[[int], bool] | None = None,
    ) -> None:
        self.hotkey_id = int(hotkey_id)
        self.modifiers = int(modifiers)
        self.vk = int(vk)
        self.label = label
        self._register_fn = register_fn
        self._unregister_fn = unregister_fn

        self._triggered = threading.Event()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._registered = False
        self._start_error: str = ""
        self.triggered_at: float | None = None

    @property
    def registered(self) -> bool:
        return self._registered

    @property
    def thread_id(self) -> int:
        return self._thread_id

    def is_triggered(self) -> bool:
        return self._triggered.is_set() or pol.is_panic_stopped() or is_corner_failsafe_active()

    def trigger_manual(self) -> None:
        self.triggered_at = time.perf_counter()
        self._triggered.set()

    def reset(self) -> None:
        self._triggered.clear()
        self.triggered_at = None

    def _run_message_loop(self) -> None:
        k32 = ctypes.windll.kernel32
        k32.GetCurrentThreadId.restype = wintypes.DWORD
        self._thread_id = int(k32.GetCurrentThreadId())
        u32 = _user32()

        if self._register_fn is not None:
            ok = bool(self._register_fn(self.hotkey_id, self.modifiers, self.vk))
        else:
            ok = bool(u32.RegisterHotKey(None, self.hotkey_id, self.modifiers, self.vk))

        if not ok:
            err_code = int(ctypes.get_last_error() or k32.GetLastError())
            self._registered = False
            self._start_error = (
                f"Failed to register global kill switch '{self.label}' "
                f"(Win32 error {err_code}); refusing to start screen control."
            )
            self._ready.set()
            return

        self._registered = True
        self._ready.set()

        try:
            msg = wintypes.MSG()
            while True:
                ret = u32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == WM_HOTKEY and int(msg.wParam) == self.hotkey_id:
                    self.triggered_at = time.perf_counter()
                    self._triggered.set()
        finally:
            if self._unregister_fn is not None:
                self._unregister_fn(self.hotkey_id)
            else:
                u32.UnregisterHotKey(None, self.hotkey_id)
            self._registered = False

    def start(self, timeout_s: float = 2.0) -> None:
        if is_running_as_admin():
            raise PermissionError("Refusing to start screen control as Administrator.")
        if self._thread is not None and self._thread.is_alive():
            return
        self._triggered.clear()
        self._ready.clear()
        self._start_error = ""
        self.triggered_at = None

        self._thread = threading.Thread(target=self._run_message_loop, name="ash-kill-switch", daemon=True)
        self._thread.start()

        if not self._ready.wait(timeout=timeout_s):
            raise RuntimeError(f"Timed out registering global kill switch '{self.label}'.")
        if not self._registered:
            raise RuntimeError(self._start_error or f"Kill switch '{self.label}' failed to register.")

    def stop(self, timeout_s: float = 2.0) -> None:
        if self._thread is None:
            return
        if self._thread.is_alive() and self._thread_id:
            try:
                _user32().PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception as exc:
                self._start_error = str(exc)
        self._thread.join(timeout=timeout_s)
        self._thread = None
        self._thread_id = 0


def inspect_window_uia(hwnd: int, max_controls: int = 30) -> dict[str, Any]:
    """Read visible controls from an allowlisted window via Windows UI Automation and measure ms."""
    t0 = time.perf_counter()
    try:
        import uiautomation as auto
    except ImportError as exc:
        return {"ok": False, "elapsed_ms": 0.0, "error": f"uiautomation not installed: {exc}", "controls": []}

    controls: list[dict[str, Any]] = []
    try:
        win = auto.ControlFromHandle(hwnd)
        if not win:
            elapsed = (time.perf_counter() - t0) * 1000.0
            return {"ok": False, "elapsed_ms": round(elapsed, 2), "error": "ControlFromHandle returned None", "controls": []}

        # Walk top-level and immediate descendants (bounded to keep read fast and deterministic)
        queue = [(win, 0)]
        while queue and len(controls) < max_controls:
            ctrl, depth = queue.pop(0)
            try:
                rect = ctrl.BoundingRectangle
                controls.append({
                    "name": str(ctrl.Name or "")[:80],
                    "type": str(ctrl.ControlTypeName or ""),
                    "automation_id": str(ctrl.AutomationId or "")[:60],
                    "rect": [rect.left, rect.top, rect.right, rect.bottom] if rect else [],
                })
                if depth < 3:
                    for child in ctrl.GetChildren():
                        queue.append((child, depth + 1))
            except Exception:
                continue

        elapsed = (time.perf_counter() - t0) * 1000.0
        return {
            "ok": True,
            "elapsed_ms": round(elapsed, 2),
            "window_name": str(win.Name or ""),
            "control_count": len(controls),
            "controls": controls,
        }
    except Exception as exc:
        elapsed = (time.perf_counter() - t0) * 1000.0
        return {"ok": False, "elapsed_ms": round(elapsed, 2), "error": str(exc), "controls": []}


def _default_confirm_gui(preview: str, action: ScreenAction) -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return False
    print("\n[ASH SCREEN CONTROL CONFIRM ? SINGLE ACTION]")
    print(f"  {preview}")
    try:
        ans = input('  Type "yes" to run this single GUI action: ').strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return ans == "yes"


def _default_uia_executor(action: ScreenAction, win: ForegroundWindow) -> tuple[bool, str]:
    """Execute one verified action against the currently focused allowlisted window via UI Automation."""
    import uiautomation as auto

    ctrl = auto.ControlFromHandle(win.hwnd)
    if not ctrl:
        return False, "Could not bind UI Automation handle to active window."

    if action.tool == "ash-gui.type_text":
        edit = ctrl.DocumentControl(searchDepth=5)
        if not edit.Exists(0.5, 0.05):
            edit = ctrl.EditControl(searchDepth=5)
        if not edit.Exists(0.5, 0.05):
            return False, "No editable text area found in active Notepad window."
        edit.SetFocus()
        edit.SendKeys(action.text, interval=0.01, waitTime=0.05)
        return True, f"Typed {len(action.text)} characters into {win.process}."

    if action.tool == "ash-gui.click":
        if not action.target:
            return False, "Click action requires a target control name."
        btn = ctrl.ButtonControl(searchDepth=5, Name=action.target)
        if not btn.Exists(0.5, 0.05):
            btn = ctrl.MenuItemControl(searchDepth=5, Name=action.target)
        if not btn.Exists(0.5, 0.05):
            return False, f"Control '{action.target}' not found in {win.process}."
        btn.Click()
        return True, f"Clicked '{action.target}' in {win.process}."

    return False, f"Unsupported GUI tool: {action.tool}"


class ScreenAgent:
    """Single-action-at-a-time screen agent with mandatory kill switch, standard-user check, and focus re-check."""

    def __init__(
        self,
        *,
        kill_switch: GlobalKillSwitch | None = None,
        ctx: pol.PolicyContext | None = None,
        foreground_fn: Callable[[], ForegroundWindow | None] = get_foreground_window,
        admin_check_fn: Callable[[], bool] = is_running_as_admin,
        confirm_fn: Callable[[str, ScreenAction], bool] = _default_confirm_gui,
        executor_fn: Callable[[ScreenAction, ForegroundWindow], tuple[bool, str]] = _default_uia_executor,
    ) -> None:
        self.kill_switch = kill_switch or GlobalKillSwitch()
        self.ctx = ctx or pol.PolicyContext(turn_id="screen-agent", task_id="task-screen")
        self._foreground_fn = foreground_fn
        self._admin_check_fn = admin_check_fn
        self._confirm_fn = confirm_fn
        self._executor_fn = executor_fn

    def _preflight_guard(self, require_registered: bool = True) -> tuple[bool, str]:
        if self._admin_check_fn():
            return False, "Blocked: ASH screen control refuses to run as Administrator."
        if require_registered and not self.kill_switch.registered:
            return False, f"Blocked: global kill switch ({self.kill_switch.label}) is not registered."
        if self.kill_switch.is_triggered():
            return False, "Aborted: kill switch or PANIC_STOP is active."
        return True, "ok"

    def inspect_active_window(self) -> dict[str, Any]:
        ok, reason = self._preflight_guard(require_registered=False)
        if not ok:
            return {"ok": False, "reason": reason}
        win = self._foreground_fn()
        if win is None:
            return {"ok": False, "reason": "No foreground window detected."}
        dec = pol.authorize(
            "ash-gui.inspect_ui",
            {"process": win.process, "window_title": win.title},
            self.ctx,
        )
        if dec.action == "DENY":
            return {"ok": False, "reason": dec.reason, "window": asdict(win)}
        uia = inspect_window_uia(win.hwnd)
        uia["window"] = asdict(win)
        uia["tainted"] = self.ctx.tainted
        return uia

    def execute_single_action(
        self,
        action: ScreenAction,
        *,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Validate policy, confirm via raw params, re-check kill flag + focus right before execution, run ONE action."""
        # 1. Pre-flight: standard user + registered kill switch + kill flag
        ok, reason = self._preflight_guard(require_registered=not dry_run)
        if not ok:
            return {"ok": False, "executed": False, "reason": reason}

        # 2. Check planned window against policy BEFORE asking user
        planned_win = self._foreground_fn()
        if planned_win is None:
            return {"ok": False, "executed": False, "reason": "No foreground window detected."}

        if planned_win.process.lower() != action.expected_process.lower():
            return {
                "ok": False,
                "executed": False,
                "reason": (
                    f"Focus mismatch before planning: active process is '{planned_win.process}', "
                    f"expected '{action.expected_process}'."
                ),
            }
        if action.expected_title_substr and action.expected_title_substr.lower() not in planned_win.title.lower():
            return {
                "ok": False,
                "executed": False,
                "reason": (
                    f"Window title mismatch: active title '{planned_win.title}' does not contain "
                    f"'{action.expected_title_substr}'."
                ),
            }

        policy_args = {
            "process": planned_win.process,
            "window_title": planned_win.title,
            "target": action.target,
            "text": action.text if action.tool == "ash-gui.type_text" else None,
            "field_type": action.field_type,
            "is_password": action.is_password,
        }
        dec = pol.authorize(action.tool, policy_args, self.ctx)
        if dec.action == "DENY":
            return {"ok": False, "executed": False, "preview": dec.preview, "reason": dec.reason}

        if dry_run:
            return {
                "ok": True,
                "executed": False,
                "dry_run": True,
                "preview": dec.preview,
                "window": asdict(planned_win),
                "reason": "Dry-run preview only; no click or keystroke sent.",
            }

        # 3. Explicit confirmation built strictly from raw action parameters
        if not self._confirm_fn(dec.preview, action):
            return {"ok": False, "executed": False, "preview": dec.preview, "reason": "Cancelled: user did not confirm."}

        # 4. RE-CHECK kill flag RIGHT BEFORE executing
        if self.kill_switch.is_triggered():
            return {"ok": False, "executed": False, "preview": dec.preview, "reason": "Aborted: kill switch triggered before execution."}

        # 5. RE-CHECK active foreground window RIGHT BEFORE executing (focus can change after planning!)
        live_win = self._foreground_fn()
        if live_win is None:
            return {"ok": False, "executed": False, "reason": "Aborted: foreground window disappeared before execution."}
        if live_win.hwnd != planned_win.hwnd or live_win.process.lower() != action.expected_process.lower():
            return {
                "ok": False,
                "executed": False,
                "reason": (
                    f"Aborted: active window changed before execution "
                    f"(was {planned_win.process} hwnd={planned_win.hwnd}, now {live_win.process} hwnd={live_win.hwnd})."
                ),
            }
        # Re-authorize against live window title in case the title changed to a sensitive document
        re_dec = pol.authorize(
            action.tool,
            {**policy_args, "process": live_win.process, "window_title": live_win.title},
            self.ctx,
        )
        if re_dec.action == "DENY":
            return {"ok": False, "executed": False, "reason": f"Aborted on pre-click re-check: {re_dec.reason}"}

        # 6. Execute ONE action only
        exec_ok, exec_msg = self._executor_fn(action, live_win)
        return {
            "ok": bool(exec_ok),
            "executed": bool(exec_ok),
            "preview": re_dec.preview,
            "window": asdict(live_win),
            "reason": exec_msg,
        }
# ------------------------------------------------------------------
# Voice / Text Dispatch & Non-Blocking Confirmation Wiring (Step 4)
# ------------------------------------------------------------------
import re as _sa_re

_SCREEN_STATUS_RE = _sa_re.compile(r"^screen(?:\s+agent)?\s+status$", _sa_re.I)
_SCREEN_INSPECT_RE = _sa_re.compile(r"^(?:screen\s+inspect|inspect\s+active\s+window)$", _sa_re.I)
_SCREEN_DRYRUN_RE = _sa_re.compile(
    r"^(?:screen\s+dry[-\s]?run\s+notepad|notepad\s+dry[-\s]?run)(?:\s+(?:type\s+)?(.+))?$",
    _sa_re.I,
)
_NOTEPAD_TYPE_RE = _sa_re.compile(
    r"^(?:notepad\s+type|type\s+(?:in|into)\s+notepad|screen\s+type\s+notepad)\s+(.+)$",
    _sa_re.I,
)


def _process_name_for_pid(pid: int) -> str:
    if os.name != "nt" or pid <= 0:
        return ""
    try:
        kernel32 = ctypes.windll.kernel32
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(520)
            size = ctypes.c_uint32(len(buf))
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return Path(buf.value).name
            return ""
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return ""


def find_window_by_process(process_name: str) -> ForegroundWindow | None:
    """Find the first visible top-level window belonging to an allowlisted process (e.g., notepad.exe)."""
    if os.name != "nt":
        return None
    target = process_name.strip().lower()
    if not target:
        return None

    user32 = _user32()
    found: list[ForegroundWindow] = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _cb(hwnd, _lparam):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            pid = ctypes.c_uint32(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            proc = _process_name_for_pid(pid.value)
            if proc.lower() != target:
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title:
                return True
            found.append(ForegroundWindow(hwnd=int(hwnd), pid=int(pid.value), process=proc, title=title))
            return False
        except Exception:
            return True

    try:
        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        return None
    return found[0] if found else None


def _focus_window(hwnd: int) -> bool:
    """Bring an existing verified window handle to foreground before ScreenAgent re-verifies focus."""
    if os.name != "nt" or not hwnd:
        return False
    try:
        user32 = _user32()
        SW_RESTORE = 9
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.18)
        fg = get_foreground_window()
        return fg is not None and fg.hwnd == int(hwnd)
    except Exception:
        return False


def handle_screen_command(
    command: str,
    *,
    foreground_fn: Callable[[], ForegroundWindow | None] | None = None,
    find_notepad_fn: Callable[[], ForegroundWindow | None] | None = None,
    admin_check_fn: Callable[[], bool] | None = None,
) -> str | None:
    """Handle read-only screen agent commands routed via ash_dispatch.py."""
    raw = str(command or "").strip()
    if not raw:
        return None
    foreground_fn = foreground_fn or get_foreground_window
    admin_check_fn = admin_check_fn or is_running_as_admin
    _find_np = find_notepad_fn or (lambda: find_window_by_process("notepad.exe"))

    if _SCREEN_STATUS_RE.match(raw):
        fg = foreground_fn()
        fg_desc = f"{fg.process} ({fg.title[:50]})" if fg else "none"
        np_win = _find_np()
        np_desc = f"open ({np_win.title[:40]})" if np_win else "not open"
        admin_s = "ADMIN (blocked)" if admin_check_fn() else "standard user (OK)"
        panic_s = "ACTIVE" if bool(pol.is_panic_stopped()) else "clear"
        return (
            f"Screen agent status: {admin_s} | panic stop: {panic_s} | "
            f"kill switch: Ctrl+Alt+Shift+F12 | active window: {fg_desc} | "
            f"Notepad: {np_desc}, Master."
        )

    if _SCREEN_INSPECT_RE.match(raw):
        agent = ScreenAgent(foreground_fn=foreground_fn, admin_check_fn=admin_check_fn)
        res = agent.inspect_active_window()
        if not res.get("ok"):
            return f"Screen inspect stopped: {res.get('reason')}, Master."
        win = res.get("window") or {}
        ctrls = res.get("controls") or []
        return (
            f"Inspected {win.get('process', 'unknown')} ({str(win.get('title', ''))[:45]}): "
            f"found {len(ctrls)} UIA controls, Master."
        )

    m_dry = _SCREEN_DRYRUN_RE.match(raw)
    if m_dry:
        sample_text = (m_dry.group(1) or "ASH dry-run test").strip()
        np_win = _find_np()
        fg = foreground_fn()
        target_win = fg if (fg and fg.process.lower() == "notepad.exe") else np_win
        if target_win is None:
            return "Screen dry-run stopped: no open Notepad window found. Open Notepad first, Master."
        agent = ScreenAgent(
            foreground_fn=lambda: target_win,
            admin_check_fn=admin_check_fn,
        )
        action = ScreenAction(
            tool="ash-gui.type_text",
            expected_process="notepad.exe",
            target="Text Editor",
            text=sample_text,
        )
        res = agent.execute_single_action(action, dry_run=True)
        if not res.get("ok"):
            return f"Screen dry-run blocked: {res.get('reason')}, Master."
        print(f"\n[ASH SCREEN DRY-RUN]\n  {res.get('preview')}\n  {res.get('reason')}", flush=True)
        return (
            f"Dry-run OK for Notepad ({target_win.title[:40]}): would type '{sample_text[:50]}' "
            "(no keystrokes sent), Master."
        )

    return None


def prepare_screen_command(
    command: str,
    *,
    foreground_fn: Callable[[], ForegroundWindow | None] | None = None,
    find_notepad_fn: Callable[[], ForegroundWindow | None] | None = None,
    admin_check_fn: Callable[[], bool] | None = None,
) -> dict[str, Any] | None:
    """Validate a confirmed single-action screen command without blocking stdin (for ash_wake.py)."""
    raw = str(command or "").strip()
    if not raw:
        return None
    foreground_fn = foreground_fn or get_foreground_window
    admin_check_fn = admin_check_fn or is_running_as_admin
    m_type = _NOTEPAD_TYPE_RE.match(raw)
    if not m_type:
        return None

    text_to_type = m_type.group(1).strip()
    if len(text_to_type) >= 2 and (
        (text_to_type[0] == '"' and text_to_type[-1] == '"')
        or (text_to_type[0] == "'" and text_to_type[-1] == "'")
    ):
        text_to_type = text_to_type[1:-1]
    if not text_to_type:
        return {"pending": None, "reply": "Tell me what text to type into Notepad, Master."}

    if admin_check_fn():
        return {"pending": None, "reply": "Blocked: ASH screen control refuses to run as Administrator, Master."}
    if bool(pol.is_panic_stopped()):
        return {"pending": None, "reply": "Aborted: PANIC_STOP is active. Clear it before running screen actions, Master."}

    _find_np = find_notepad_fn or (lambda: find_window_by_process("notepad.exe"))
    fg = foreground_fn()
    target_win = fg if (fg and fg.process.lower() == "notepad.exe") else _find_np()
    if target_win is None:
        return {"pending": None, "reply": "Screen action stopped: Notepad is not open. Open Notepad first, Master."}

    action = ScreenAction(
        tool="ash-gui.type_text",
        expected_process="notepad.exe",
        target="Text Editor",
        text=text_to_type,
    )
    agent = ScreenAgent(foreground_fn=lambda: target_win, admin_check_fn=admin_check_fn)
    dry = agent.execute_single_action(action, dry_run=True)
    if not dry.get("ok"):
        return {"pending": None, "reply": f"Screen action blocked: {dry.get('reason')}, Master."}

    preview = str(dry.get("preview") or "")
    short_txt = text_to_type[:60] + ("..." if len(text_to_type) > 60 else "")
    print(
        f"\n[ASH SCREEN CONFIRM - SINGLE ACTION (KILL SWITCH: Ctrl+Alt+Shift+F12)]\n"
        f"  {preview}\n"
        f"  Window: {target_win.process} - {target_win.title}\n"
        f"  Say or type 'yes' to focus Notepad and type this text, or 'no' to cancel.",
        flush=True,
    )
    pending = {
        "tool": action.tool,
        "expected_process": action.expected_process,
        "target": action.target,
        "text": action.text,
        "hwnd": target_win.hwnd,
        "title": target_win.title,
        "preview": preview,
        "created_at": time.monotonic(),
    }
    return {
        "pending": pending,
        "reply": (
            f"Ready to type '{short_txt}' into Notepad (single action; press Ctrl+Alt+Shift+F12 anytime to kill). "
            "Say yes to confirm or no to cancel, Master."
        ),
    }


def execute_pending_screen_action(
    pending: dict[str, Any],
    *,
    kill_switch: GlobalKillSwitch | None = None,
    foreground_fn: Callable[[], ForegroundWindow | None] = get_foreground_window,
    focus_fn: Callable[[int], bool] = _focus_window,
    admin_check_fn: Callable[[], bool] = is_running_as_admin,
    executor_fn: Callable[[ScreenAction, ForegroundWindow], tuple[bool, str]] = _default_uia_executor,
) -> str:
    """Execute one previously confirmed Notepad UIA action with an active global kill switch."""
    action = ScreenAction(
        tool=str(pending.get("tool") or "ash-gui.type_text"),
        expected_process=str(pending.get("expected_process") or "notepad.exe"),
        target=str(pending.get("target") or "Text Editor"),
        text=str(pending.get("text") or ""),
    )
    hwnd = int(pending.get("hwnd") or 0)
    ks = kill_switch or GlobalKillSwitch()
    started_here = False
    try:
        if not ks.registered:
            ks.start()
            started_here = True
        fg = foreground_fn()
        if fg is None or fg.process.lower() != action.expected_process.lower():
            if hwnd:
                focus_fn(hwnd)
        agent = ScreenAgent(
            kill_switch=ks,
            foreground_fn=foreground_fn,
            admin_check_fn=admin_check_fn,
            confirm_fn=lambda _preview, _act: True,
            executor_fn=executor_fn,
        )
        res = agent.execute_single_action(action, dry_run=False)
        if res.get("ok") and res.get("executed"):
            return f"Typed into Notepad ({res.get('reason', 'done')}), Master."
        return f"Screen action stopped: {res.get('reason')}, Master."
    finally:
        if started_here:
            ks.stop()

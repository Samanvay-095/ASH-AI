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


# ==============================================================================
# Read-only UIA Highlight ("show me where to click" / "highlight X" / "where is X")
# Never clicks, types, presses keys, or steals focus. Screen text is data only.
# ==============================================================================

TERMINAL_PROCESSES: frozenset[str] = frozenset({
    "windowsterminal.exe",
    "powershell.exe",
    "pwsh.exe",
    "cmd.exe",
    "conhost.exe",
    "mintty.exe",
    "alacritty.exe",
    "wezterm-gui.exe",
})

_SKIP_WINDOW_CLASSES: frozenset[str] = frozenset({
    "progman",
    "workerw",
    "shell_traywnd",
    "shell_secondarytraywnd",
    "notifyiconoverflowwindow",
    "ashhighlightoverlay",
})

_CLICKABLE_CONTROL_TYPES: frozenset[str] = frozenset({
    "buttoncontrol",
    "menuitemcontrol",
    "tabitemcontrol",
    "hyperlinkcontrol",
    "editcontrol",
    "checkboxcontrol",
    "radiobuttoncontrol",
    "comboboxcontrol",
    "listitemcontrol",
    "treeitemcontrol",
    "splitbuttoncontrol",
})

_UI_TYPE_HINTS: dict[str, tuple[str, ...]] = {
    "button": ("buttoncontrol", "splitbuttoncontrol"),
    "btn": ("buttoncontrol", "splitbuttoncontrol"),
    "icon": ("buttoncontrol", "menuitemcontrol", "listitemcontrol", "imagecontrol"),
    "menu": ("menuitemcontrol", "menucontrol", "buttoncontrol"),
    "tab": ("tabitemcontrol",),
    "link": ("hyperlinkcontrol",),
    "checkbox": ("checkboxcontrol",),
    "toggle": ("checkboxcontrol", "buttoncontrol"),
    "switch": ("checkboxcontrol", "buttoncontrol"),
    "input": ("editcontrol", "comboboxcontrol"),
    "field": ("editcontrol", "comboboxcontrol"),
    "box": ("editcontrol", "comboboxcontrol", "checkboxcontrol"),
    "dropdown": ("comboboxcontrol", "buttoncontrol"),
    "option": ("menuitemcontrol", "listitemcontrol", "radiobuttoncontrol", "buttoncontrol"),
}

_UI_WHERE_IS_CUES: frozenset[str] = frozenset({
    "button", "btn", "icon", "tab", "menu", "option", "link", "field", "box",
    "input", "toolbar", "checkbox", "toggle", "switch", "slider", "dropdown",
    "sidebar", "panel", "bar", "settings", "preferences", "extensions",
    "terminal", "explorer", "debug", "run", "save", "close", "minimize",
    "maximize", "refresh", "reload", "back", "forward", "search", "find",
    "filter", "sort", "share", "copy", "paste", "undo", "redo", "print",
    "export", "import", "zoom", "notifications", "profile", "account",
    "sign in", "log in", "login", "logout", "compose", "reply", "send",
    "submit", "play", "pause", "mute", "volume", "bookmarks", "history",
    "downloads", "new tab", "address bar", "search bar", "file", "edit",
    "view", "help", "cart", "checkout", "home", "back button",
})

_NON_UI_WHERE_IS_RE = _sa_re.compile(
    r"\b(?:located|situated|born|capital\s+of|country|city|state|continent|"
    r"river|mountain|ocean|lake|planet|airport|station|university|college|"
    r"institute|hospital|temple|tower|bridge|island|desert|forest|nearest|"
    r"closest|headquarters|population|weather|located\s+in|from\s*\??$)\b",
    _sa_re.I,
)

_SHOW_CLICK_RE = _sa_re.compile(
    r"^(?:please(?:[,.:;\-]*\s+|\s+))?(?:show\s+me(?:[,.:;\-]*\s+|\s+))?"
    r"where\s+to\s+click(?:(?:[,.:;\-]*\s+|\s+)(?:for|on|to))?(?:[,.:;\-]+\s*|\s+)(.+)$",
    _sa_re.I,
)
_HIGHLIGHT_RE = _sa_re.compile(
    r"^(?:please(?:[,.:;\-]*\s+|\s+))?highlight(?:[,.:;\-]+\s*|\s+)(.+)$",
    _sa_re.I,
)
_WHERE_IS_RE = _sa_re.compile(
    r"^(?:please(?:[,.:;\-]*\s+|\s+))?where(?:'s|\s+is)(?:[,.:;\-]+\s*|\s+)(.+)$",
    _sa_re.I,
)
_ORDINARY_HIGHLIGHT_SENTENCE_RE = _sa_re.compile(
    r"^(?:why|how|what|when|who|that|whether|if|some|several|all|both|every|"
    r"key\s+points?|main\s+(?:points?|differences?|reasons?|ideas?)|"
    r"pros\s+and\s+cons|differences?\s+between|summary\s+of)\b",
    _sa_re.I,
)
_EXPLICIT_SCREEN_SUFFIX_RE = _sa_re.compile(
    r"\b(?:on\s+(?:my\s+|the\s+)?screen|in\s+this\s+(?:window|app|page|tab)|right\s+here|here|to\s+click)\b",
    _sa_re.I,
)
_CTRL_CHARS_RE = _sa_re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\ufeff]+")

# Win32 overlay constants (click-through, no-activate, topmost)
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
OVERLAY_EX_STYLE = (
    WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
)
SW_SHOWNOACTIVATE = 4
LWA_COLORKEY = 0x00000001
VK_ESCAPE = 0x1B
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4

_ACTIVE_HIGHLIGHT_LOCK = threading.Lock()
_ACTIVE_HIGHLIGHT_CANCEL: threading.Event | None = None


def _sanitize_screen_text(raw: Any, max_len: int = 80) -> str:
    """Treat screen text as inert display data only: strip control/bidi chars and bound length."""
    txt = _CTRL_CHARS_RE.sub(" ", str(raw or ""))
    txt = " ".join(txt.split()).strip()
    if len(txt) > max_len:
        txt = txt[: max_len - 3].rstrip() + "..."
    return txt


def parse_highlight_request(command: str) -> str | None:
    """Parse UI highlight triggers; return None for ordinary sentences and place/fact questions."""
    raw = str(command or "").strip().strip(" ,.?!;:\"'")
    if not raw:
        return None

    m_show = _SHOW_CLICK_RE.match(raw)
    m_hl = None if m_show else _HIGHLIGHT_RE.match(raw)
    m = m_show or m_hl
    explicit_ui = m is not None
    if not m:
        m = _WHERE_IS_RE.match(raw)
        if not m:
            return None

    target_raw = m.group(1).strip().strip(" ,.?!;:\"'")
    if not target_raw:
        return None

    has_screen_cue = bool(_EXPLICIT_SCREEN_SUFFIX_RE.search(target_raw))
    target_clean = _EXPLICIT_SCREEN_SUFFIX_RE.sub("", target_raw).strip(" ,.-?!;:\"'")
    target_clean = _sa_re.sub(r"^(?:the|a|an)\s+", "", target_clean, flags=_sa_re.I).strip(" ,.-?!;:\"'")
    if not target_clean:
        return None

    low_full = target_raw.lower()
    low_clean = target_clean.lower()
    words_list = _sa_re.findall(r"[a-z0-9]+", low_clean)
    words = set(words_list)
    cue_hit = has_screen_cue or (low_clean in _UI_WHERE_IS_CUES) or any(
        cue in low_clean if " " in cue else (cue in words)
        for cue in _UI_WHERE_IS_CUES
    )

    if m_hl is not None:
        if _ORDINARY_HIGHLIGHT_SENTENCE_RE.search(low_clean):
            return None
        if len(words_list) > 4 and not cue_hit:
            return None
    elif not explicit_ui:
        if _NON_UI_WHERE_IS_RE.search(low_full):
            return None
        if not cue_hit:
            return None

    return target_clean


def _is_window_cloaked(hwnd: int) -> bool:
    if os.name != "nt":
        return False
    try:
        dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
        cloaked = wintypes.DWORD(0)
        DWMWA_CLOAKED = 14
        hr = dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(DWMWA_CLOAKED),
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return hr == 0 and bool(cloaked.value)
    except Exception:
        return False


def list_visible_windows_z_order() -> list[ForegroundWindow]:
    """Return visible, non-minimized, non-cloaked top-level windows in Z-order (front to back)."""
    if os.name != "nt":
        return []
    u32 = _user32()
    results: list[ForegroundWindow] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd: int, _lparam: int) -> bool:
        try:
            if not u32.IsWindowVisible(hwnd) or u32.IsIconic(hwnd):
                return True
            ex_style = int(u32.GetWindowLongW(hwnd, -20) or 0)
            if ex_style & (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE):
                return True
            cls_buf = ctypes.create_unicode_buffer(128)
            u32.GetClassNameW(hwnd, cls_buf, len(cls_buf))
            if cls_buf.value.lower() in _SKIP_WINDOW_CLASSES:
                return True
            length = u32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(min(length + 1, 512))
            u32.GetWindowTextW(hwnd, buf, len(buf))
            title = _sanitize_screen_text(buf.value, max_len=120)
            if not title or title.lower().startswith(("ash highlight", "ash hud")):
                return True
            if _is_window_cloaked(int(hwnd)):
                return True
            pid = wintypes.DWORD(0)
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            proc = _process_name_for_pid(int(pid.value)) if pid.value else ""
            results.append(ForegroundWindow(hwnd=int(hwnd), pid=int(pid.value), process=proc, title=title))
        except Exception:
            pass
        return True

    u32.EnumWindows(_cb, 0)
    return results


def resolve_target_window(
    *,
    foreground_fn: Callable[[], ForegroundWindow | None] | None = None,
    z_order_fn: Callable[[], list[ForegroundWindow]] | None = None,
) -> tuple[ForegroundWindow | None, bool]:
    """Resolve active window; if a terminal is focused (typed mode), pick the last window before it."""
    fg_fn = foreground_fn or get_foreground_window
    z_fn = z_order_fn or list_visible_windows_z_order
    fg = fg_fn()
    if fg is not None and fg.process.lower() not in TERMINAL_PROCESSES:
        return fg, False

    fg_hwnd = fg.hwnd if fg is not None else 0
    for win in z_fn():
        if win.hwnd == fg_hwnd:
            continue
        if win.process.lower() in TERMINAL_PROCESSES:
            continue
        if not win.title.strip():
            continue
        return win, True
    return None, (fg is not None)


def _walk_window_controls_uia(
    hwnd: int,
    *,
    max_controls: int = 450,
    max_depth: int = 12,
    timeout_s: float = 2.5,
) -> dict[str, Any]:
    """Read-only BFS over visible UIA controls in a window. Never clicks, types, or focuses."""
    t0 = time.perf_counter()
    try:
        import uiautomation as auto
    except ImportError as exc:
        return {"ok": False, "error": f"uiautomation not installed: {exc}", "controls": []}

    controls: list[dict[str, Any]] = []
    try:
        win = auto.ControlFromHandle(hwnd)
        if not win:
            return {"ok": False, "error": "Could not attach to target window via UI Automation", "controls": []}

        queue: list[tuple[Any, int]] = [(win, 0)]
        while queue and len(controls) < max_controls:
            if (time.perf_counter() - t0) > timeout_s:
                break
            ctrl, depth = queue.pop(0)
            try:
                is_off = False
                try:
                    is_off = bool(getattr(ctrl, "IsOffscreen", False))
                except Exception:
                    is_off = False
                rect = ctrl.BoundingRectangle
                r_list = [int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)] if rect else []
                valid_rect = len(r_list) == 4 and (r_list[2] - r_list[0] >= 4) and (r_list[3] - r_list[1] >= 4)
                if not is_off and valid_rect and depth > 0:
                    controls.append({
                        "name": _sanitize_screen_text(getattr(ctrl, "Name", ""), max_len=100),
                        "type": _sanitize_screen_text(getattr(ctrl, "ControlTypeName", ""), max_len=40),
                        "automation_id": _sanitize_screen_text(getattr(ctrl, "AutomationId", ""), max_len=60),
                        "rect": r_list,
                    })
                if depth < max_depth:
                    for child in ctrl.GetChildren():
                        queue.append((child, depth + 1))
            except Exception:
                continue
        return {"ok": True, "controls": controls}
    except Exception as exc:
        return {"ok": False, "error": _sanitize_screen_text(str(exc), max_len=120), "controls": []}


def _split_target_and_type_hint(target: str) -> tuple[str, tuple[str, ...]]:
    """Separate optional trailing control type (e.g. 'Save button' -> ('save', ('buttoncontrol', ...)))."""
    clean = " ".join(str(target or "").strip().split())
    parts = clean.split()
    if len(parts) >= 2 and parts[-1].lower() in _UI_TYPE_HINTS:
        return " ".join(parts[:-1]).lower(), _UI_TYPE_HINTS[parts[-1].lower()]
    return clean.lower(), ()


def _dedupe_overlapping_matches(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse nested parent/child controls representing the same visible widget at the same spot."""
    if len(matches) <= 1:
        return matches

    def _priority(item: dict[str, Any]) -> tuple[int, int]:
        ctype = str(item.get("type") or "").lower()
        r = item.get("rect") or [0, 0, 0, 0]
        area = max(1, (r[2] - r[0]) * (r[3] - r[1]))
        return (0 if ctype in _CLICKABLE_CONTROL_TYPES else 1, area)

    ordered = sorted(matches, key=_priority)
    kept: list[dict[str, Any]] = []
    for cand in ordered:
        r = cand["rect"]
        cx, cy = (r[0] + r[2]) / 2.0, (r[1] + r[3]) / 2.0
        same_spot = False
        for ex in kept:
            er = ex["rect"]
            ecx, ecy = (er[0] + er[2]) / 2.0, (er[1] + er[3]) / 2.0
            if abs(cx - ecx) <= 12 and abs(cy - ecy) <= 12:
                same_spot = True
                break
        if not same_spot:
            kept.append(cand)
    return kept


def match_uia_controls(controls: list[dict[str, Any]], target: str) -> dict[str, Any]:
    """Deterministically match UIA controls for target. Never guesses on 0 or multiple matches."""
    query_core, type_hints = _split_target_and_type_hint(target)
    query_full = " ".join(str(target or "").strip().lower().split())
    if not query_core:
        return {"status": "not_found", "matches": []}

    valid: list[dict[str, Any]] = []
    for c in controls:
        r = c.get("rect") or []
        if len(r) != 4 or (r[2] - r[0] < 4) or (r[3] - r[1] < 4):
            continue
        name = _sanitize_screen_text(c.get("name", ""), max_len=100)
        aid = _sanitize_screen_text(c.get("automation_id", ""), max_len=60)
        ctype = _sanitize_screen_text(c.get("type", ""), max_len=40)
        if not name and not aid:
            continue
        valid.append({"name": name, "automation_id": aid, "type": ctype, "rect": [int(x) for x in r]})

    def _filter_by_hint(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not type_hints or len(items) <= 1:
            return items
        narrowed = [it for it in items if it["type"].lower() in type_hints]
        return narrowed if narrowed else items

    # 1. Exact name match
    exact = [c for c in valid if c["name"].lower() in (query_core, query_full)]
    exact = _dedupe_overlapping_matches(_filter_by_hint(exact))
    if len(exact) == 1:
        return {"status": "unique", "match": exact[0], "matches": exact}
    if len(exact) > 1:
        return {"status": "ambiguous", "matches": exact}

    # 2. Whole-word / substring match on name (or automation_id when name is blank)
    word_rx = _sa_re.compile(rf"(?<!\w){_sa_re.escape(query_core)}(?!\w)", _sa_re.I)
    word_hits = [
        c for c in valid
        if word_rx.search(c["name"]) or (not c["name"] and word_rx.search(c["automation_id"]))
    ]
    word_hits = _dedupe_overlapping_matches(_filter_by_hint(word_hits))
    if len(word_hits) == 1:
        return {"status": "unique", "match": word_hits[0], "matches": word_hits}
    if len(word_hits) > 1:
        return {"status": "ambiguous", "matches": word_hits}

    sub_hits = [
        c for c in valid
        if (query_core in c["name"].lower()) or (not c["name"] and query_core in c["automation_id"].lower())
    ]
    sub_hits = _dedupe_overlapping_matches(_filter_by_hint(sub_hits))
    if len(sub_hits) == 1:
        return {"status": "unique", "match": sub_hits[0], "matches": sub_hits}
    if len(sub_hits) > 1:
        return {"status": "ambiguous", "matches": sub_hits}

    return {"status": "not_found", "matches": []}


def normalize_overlay_rect(
    rect: list[int] | tuple[int, int, int, int],
    *,
    dpi_scale: float = 1.0,
    process_dpi_aware: bool = True,
    padding: int = 4,
) -> tuple[int, int, int, int]:
    """Convert a UIA physical-pixel [l, t, r, b] rect to (x, y, width, height) for the overlay."""
    l, t, r, b = [int(v) for v in rect]
    scale = 1.0 if process_dpi_aware else max(0.5, float(dpi_scale or 1.0))
    x1 = int(round(l / scale)) - padding
    y1 = int(round(t / scale)) - padding
    x2 = int(round(r / scale)) + padding
    y2 = int(round(b / scale)) + padding
    return (x1, y1, max(12, x2 - x1), max(12, y2 - y1))


def close_active_highlight() -> None:
    """Signal any running highlight box overlay to close immediately."""
    with _ACTIVE_HIGHLIGHT_LOCK:
        if _ACTIVE_HIGHLIGHT_CANCEL is not None:
            _ACTIVE_HIGHLIGHT_CANCEL.set()


def show_highlight_box(
    rect: list[int] | tuple[int, int, int, int],
    *,
    duration_s: float = 5.0,
    border_px: int = 5,
    border_rgb: tuple[int, int, int] = (0, 230, 255),
) -> threading.Event:
    """Draw a bright click-through, no-focus border around rect for ~5s; Esc closes it."""
    cancel_ev = threading.Event()
    with _ACTIVE_HIGHLIGHT_LOCK:
        global _ACTIVE_HIGHLIGHT_CANCEL
        if _ACTIVE_HIGHLIGHT_CANCEL is not None:
            _ACTIVE_HIGHLIGHT_CANCEL.set()
        _ACTIVE_HIGHLIGHT_CANCEL = cancel_ev

    if os.name != "nt":
        cancel_ev.set()
        return cancel_ev

    def _run_overlay() -> None:
        u32 = _user32()
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)

        # Ensure exact 1:1 physical coordinates matching UIA BoundingRectangle across DPI scaling
        dpi_aware = False
        try:
            u32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            u32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            if u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)):
                dpi_aware = True
        except Exception:
            dpi_aware = False

        dpi_scale = 1.0
        if not dpi_aware:
            try:
                hdc_scr = u32.GetDC(None)
                if hdc_scr:
                    dpi_scale = max(1.0, float(gdi32.GetDeviceCaps(hdc_scr, 88)) / 96.0)
                    u32.ReleaseDC(None, hdc_scr)
            except Exception:
                dpi_scale = 1.0

        x, y, w, h = normalize_overlay_rect(rect, dpi_scale=dpi_scale, process_dpi_aware=dpi_aware, padding=4)
        colorkey = 0x00FF00FF  # magenta key -> fully transparent interior
        border_colorref = (int(border_rgb[2]) << 16) | (int(border_rgb[1]) << 8) | int(border_rgb[0])

        class _PAINTSTRUCT(ctypes.Structure):
            _fields_ = [
                ("hdc", wintypes.HDC),
                ("fErase", wintypes.BOOL),
                ("rcPaint", wintypes.RECT),
                ("fRestore", wintypes.BOOL),
                ("fIncUpdate", wintypes.BOOL),
                ("rgbReserved", ctypes.c_byte * 32),
            ]

        WNDPROC = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
        )

        class _WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.UINT),
                ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
                ("hIconSm", wintypes.HICON),
            ]

        u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u32.DefWindowProcW.restype = ctypes.c_ssize_t

        def _wnd_proc(hwnd, msg, wparam, lparam):
            if msg == 0x000F:  # WM_PAINT
                ps = _PAINTSTRUCT()
                hdc = u32.BeginPaint(hwnd, ctypes.byref(ps))
                if hdc:
                    bg_brush = gdi32.CreateSolidBrush(colorkey)
                    rc_full = wintypes.RECT(0, 0, w, h)
                    u32.FillRect(hdc, ctypes.byref(rc_full), bg_brush)
                    gdi32.DeleteObject(bg_brush)

                    bd_brush = gdi32.CreateSolidBrush(border_colorref)
                    b = max(2, int(border_px))
                    for rc in (
                        wintypes.RECT(0, 0, w, b),
                        wintypes.RECT(0, max(0, h - b), w, h),
                        wintypes.RECT(0, 0, b, h),
                        wintypes.RECT(max(0, w - b), 0, w, h),
                    ):
                        u32.FillRect(hdc, ctypes.byref(rc), bd_brush)
                    gdi32.DeleteObject(bd_brush)
                    u32.EndPaint(hwnd, ctypes.byref(ps))
                return 0
            if msg == 0x0014:  # WM_ERASEBKGND
                return 1
            return u32.DefWindowProcW(hwnd, msg, wparam, lparam)

        wnd_proc_cb = WNDPROC(_wnd_proc)
        hinst = k32.GetModuleHandleW(None)
        cls_name = f"AshHighlightOverlay_{threading.get_ident()}_{int(time.monotonic() * 1000)}"
        wc = _WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
        wc.lpfnWndProc = wnd_proc_cb
        wc.hInstance = hinst
        wc.lpszClassName = cls_name

        atom = u32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            return
        hwnd = 0
        try:
            hwnd = u32.CreateWindowExW(
                OVERLAY_EX_STYLE,
                cls_name,
                "ASH Highlight",
                WS_POPUP,
                x, y, w, h,
                None, None, hinst, None,
            )
            if not hwnd:
                return
            u32.SetLayeredWindowAttributes(hwnd, colorkey, 255, LWA_COLORKEY)
            u32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            u32.UpdateWindow(hwnd)

            # Clear any stale Esc press state before polling
            u32.GetAsyncKeyState(VK_ESCAPE)
            deadline = time.monotonic() + max(0.5, float(duration_s))
            msg = wintypes.MSG()
            while time.monotonic() < deadline and not cancel_ev.is_set():
                if u32.GetAsyncKeyState(VK_ESCAPE) & 0x8000:
                    cancel_ev.set()
                    break
                while u32.PeekMessageW(ctypes.byref(msg), hwnd, 0, 0, 1):
                    u32.TranslateMessage(ctypes.byref(msg))
                    u32.DispatchMessageW(ctypes.byref(msg))
                time.sleep(0.03)
        finally:
            if hwnd:
                try:
                    u32.DestroyWindow(hwnd)
                except Exception:
                    pass
            try:
                u32.UnregisterClassW(cls_name, hinst)
            except Exception:
                pass

    t = threading.Thread(target=_run_overlay, name="ash-highlight-overlay", daemon=True)
    t.start()
    return cancel_ev


def handle_highlight_command(
    command: str,
    *,
    foreground_fn: Callable[[], ForegroundWindow | None] | None = None,
    z_order_fn: Callable[[], list[ForegroundWindow]] | None = None,
    controls_fn: Callable[[int], dict[str, Any]] | None = None,
    overlay_fn: Callable[..., Any] | None = None,
    duration_s: float = 5.0,
) -> str | None:
    """Read-only 'show me where to click' handler. Never clicks, types, presses keys, or guesses."""
    target = parse_highlight_request(command)
    if not target:
        return None

    win, used_prev = resolve_target_window(foreground_fn=foreground_fn, z_order_fn=z_order_fn)
    if win is None:
        return "I couldn't find an app window behind the terminal to inspect, Master."

    walk = (controls_fn or _walk_window_controls_uia)(win.hwnd)
    if not walk.get("ok"):
        err = _sanitize_screen_text(walk.get("error", "UI Automation failed"), max_len=100)
        return f"I couldn't inspect {win.title} right now ({err}), Master."

    res = match_uia_controls(walk.get("controls") or [], target)
    win_label = _sanitize_screen_text(win.title or win.process or "that window", max_len=60)
    where_note = f"in {win_label}" + (" (the last window before the terminal)" if used_prev else "")

    if res["status"] == "not_found":
        return f"I couldn't find '{target}' {where_note}, Master."

    if res["status"] == "ambiguous":
        matches = res["matches"]
        sample_names = [
            _sanitize_screen_text(m.get("name") or m.get("automation_id") or "unnamed", max_len=35)
            for m in matches[:4]
        ]
        joined = ", ".join(f"'{n}'" for n in sample_names)
        return (
            f"I found {len(matches)} matches for '{target}' {where_note} ({joined}). "
            "Be a bit more specific and I'll highlight the right one, Master."
        )

    match = res["match"]
    draw = overlay_fn or show_highlight_box
    draw(match["rect"], duration_s=duration_s)
    found_name = _sanitize_screen_text(match.get("name") or target, max_len=50)
    return (
        f"Highlighted '{found_name}' {where_note} for {int(round(duration_s))} seconds. "
        "Press Esc to close it, Master."
    )

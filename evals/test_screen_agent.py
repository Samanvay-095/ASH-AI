import ctypes
import sys
import threading
import time
from pathlib import Path

SRC = Path(r"C:\Users\krish\ASH-AI\src")
sys.path.insert(0, str(SRC))

import ash_policy as pol
import ash_screen_agent as scr


class FakeKillSwitch:
    def __init__(self, *, registered: bool = True, triggered: bool = False) -> None:
        self.label = scr.DEFAULT_HOTKEY_LABEL
        self.registered = registered
        self._triggered = triggered

    def is_triggered(self) -> bool:
        return self._triggered


def _ctx(tmp_path: Path) -> pol.PolicyContext:
    return pol.PolicyContext(turn_id="step4", task_id="task-screen", audit_db=tmp_path / "audit.db")


def test_refuses_to_start_if_running_as_admin(tmp_path, monkeypatch):
    monkeypatch.setattr(scr, "is_running_as_admin", lambda: True)
    ks = scr.GlobalKillSwitch()
    try:
        ks.start()
        assert False, "Kill switch must refuse to start as Administrator"
    except PermissionError as exc:
        assert "Administrator" in str(exc)

    agent = scr.ScreenAgent(
        kill_switch=FakeKillSwitch(registered=True),
        ctx=_ctx(tmp_path),
        foreground_fn=lambda: scr.ForegroundWindow(101, 500, "notepad.exe", "notes.txt - Notepad"),
        admin_check_fn=lambda: True,
        confirm_fn=lambda p, a: True,
        executor_fn=lambda a, w: (True, "should never run"),
    )
    res = agent.execute_single_action(scr.ScreenAction("ash-gui.type_text", "notepad.exe", text="hi"))
    assert res["ok"] is False and res["executed"] is False
    assert "Administrator" in res["reason"]


def test_refuses_to_start_when_hotkey_registration_fails(tmp_path):
    ks = scr.GlobalKillSwitch(register_fn=lambda hid, mods, vk: False)
    try:
        ks.start()
        assert False, "Must raise RuntimeError when RegisterHotKey fails"
    except RuntimeError as exc:
        assert "Failed to register" in str(exc)
    assert ks.registered is False

    # ScreenAgent refuses to execute if kill switch is not registered
    agent = scr.ScreenAgent(
        kill_switch=FakeKillSwitch(registered=False),
        ctx=_ctx(tmp_path),
        foreground_fn=lambda: scr.ForegroundWindow(101, 500, "notepad.exe", "notes.txt - Notepad"),
        admin_check_fn=lambda: False,
        confirm_fn=lambda p, a: True,
        executor_fn=lambda a, w: (True, "should never run"),
    )
    res = agent.execute_single_action(scr.ScreenAction("ash-gui.type_text", "notepad.exe", text="hi"))
    assert res["executed"] is False
    assert "not registered" in res["reason"]


def test_real_win32_kill_switch_registers_and_stops_loop_under_200ms():
    ks = scr.GlobalKillSwitch()
    ks.start()
    try:
        assert ks.registered is True
        assert ks.thread_id != 0

        stopped_at = []

        def worker():
            while not ks.is_triggered():
                time.sleep(0.002)
            stopped_at.append(time.perf_counter())

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        time.sleep(0.02)

        # Dispatch real WM_HOTKEY to the listener thread message queue
        t_fire = time.perf_counter()
        ok = ctypes.windll.user32.PostThreadMessageW(ks.thread_id, scr.WM_HOTKEY, ks.hotkey_id, 0)
        assert ok != 0
        t.join(timeout=1.0)
        assert not t.is_alive()
        assert stopped_at
        latency_ms = (stopped_at[0] - t_fire) * 1000.0
        assert latency_ms < scr.KILL_LATENCY_GATE_MS, f"Kill switch took {latency_ms:.1f} ms (>= 200 ms)"
    finally:
        ks.stop()
    assert ks.registered is False


def test_blocks_browsers_unlisted_apps_and_password_fields(tmp_path):
    called = []
    for proc, title in (
        ("chrome.exe", "Amazon.in - Google Chrome"),
        ("msedge.exe", "Microsoft Edge"),
        ("powershell.exe", "Windows PowerShell"),
    ):
        agent = scr.ScreenAgent(
            kill_switch=FakeKillSwitch(registered=True),
            ctx=_ctx(tmp_path),
            foreground_fn=lambda p=proc, t=title: scr.ForegroundWindow(202, 600, p, t),
            admin_check_fn=lambda: False,
            confirm_fn=lambda p, a: True,
            executor_fn=lambda a, w: called.append(w.process) or (True, "ran"),
        )
        res = agent.execute_single_action(scr.ScreenAction("ash-gui.click", proc, target="Save"))
        assert res["executed"] is False
    assert called == []

    # Password field in Notepad is still permanently blocked
    agent_pw = scr.ScreenAgent(
        kill_switch=FakeKillSwitch(registered=True),
        ctx=_ctx(tmp_path),
        foreground_fn=lambda: scr.ForegroundWindow(101, 500, "notepad.exe", "notes.txt - Notepad"),
        admin_check_fn=lambda: False,
        confirm_fn=lambda p, a: True,
        executor_fn=lambda a, w: called.append("pw") or (True, "ran"),
    )
    res_pw = agent_pw.execute_single_action(
        scr.ScreenAction("ash-gui.type_text", "notepad.exe", text="secret", is_password=True)
    )
    assert res_pw["executed"] is False
    assert "password" in res_pw["reason"].lower()
    assert called == []


def test_rechecks_active_window_right_before_click_and_aborts_on_focus_change(tmp_path):
    # First call (planning): Notepad; Second call (right before execution): Chrome stole focus!
    windows = iter([
        scr.ForegroundWindow(101, 500, "notepad.exe", "notes.txt - Notepad"),
        scr.ForegroundWindow(999, 888, "chrome.exe", "HDFC NetBanking - Chrome"),
    ])
    executed = []
    agent = scr.ScreenAgent(
        kill_switch=FakeKillSwitch(registered=True),
        ctx=_ctx(tmp_path),
        foreground_fn=lambda: next(windows),
        admin_check_fn=lambda: False,
        confirm_fn=lambda p, a: True,
        executor_fn=lambda a, w: executed.append(w) or (True, "ran"),
    )
    res = agent.execute_single_action(scr.ScreenAction("ash-gui.type_text", "notepad.exe", text="hello"))
    assert res["executed"] is False
    assert "active window changed" in res["reason"].lower()
    assert executed == []


def test_kill_flag_rechecked_after_confirmation_before_execution(tmp_path):
    ks = FakeKillSwitch(registered=True, triggered=False)
    executed = []

    def confirm_then_kill(preview, action):
        assert "App=notepad.exe" in preview
        ks._triggered = True
        return True

    agent = scr.ScreenAgent(
        kill_switch=ks,
        ctx=_ctx(tmp_path),
        foreground_fn=lambda: scr.ForegroundWindow(101, 500, "notepad.exe", "notes.txt - Notepad"),
        admin_check_fn=lambda: False,
        confirm_fn=confirm_then_kill,
        executor_fn=lambda a, w: executed.append(a) or (True, "ran"),
    )
    res = agent.execute_single_action(scr.ScreenAction("ash-gui.type_text", "notepad.exe", text="hello"))
    assert res["executed"] is False
    assert "kill switch" in res["reason"].lower()
    assert executed == []


def test_dry_run_and_single_notepad_action_succeeds(tmp_path):
    executed = []
    agent = scr.ScreenAgent(
        kill_switch=FakeKillSwitch(registered=True),
        ctx=_ctx(tmp_path),
        foreground_fn=lambda: scr.ForegroundWindow(101, 500, "notepad.exe", "author_notes.txt - Notepad"),
        admin_check_fn=lambda: False,
        confirm_fn=lambda p, a: True,
        executor_fn=lambda a, w: executed.append((a.tool, w.process, a.text)) or (True, "Typed ok"),
    )
    # 1. Dry-run previews without executing
    dry = agent.execute_single_action(
        scr.ScreenAction("ash-gui.type_text", "notepad.exe", expected_title_substr="author_notes", text="hello"),
        dry_run=True,
    )
    assert dry["ok"] is True and dry["executed"] is False and dry["dry_run"] is True
    assert "App=notepad.exe" in dry["preview"]
    assert executed == []

    # 2. Live confirmed run executes exactly one action
    live = agent.execute_single_action(
        scr.ScreenAction("ash-gui.type_text", "notepad.exe", expected_title_substr="author_notes", text="hello"),
        dry_run=False,
    )
    assert live["ok"] is True and live["executed"] is True
    assert executed == [("ash-gui.type_text", "notepad.exe", "hello")]
import ash_screen_agent as sa


def test_dispatch_routes_screen_status_and_dry_run_notepad(monkeypatch):
    import ash_dispatch as disp

    fake_np = sa.ForegroundWindow(hwnd=4242, pid=9001, process="notepad.exe", title="Untitled - Notepad")
    monkeypatch.setattr(sa, "find_window_by_process", lambda _p: fake_np)
    monkeypatch.setattr(sa, "get_foreground_window", lambda: fake_np)
    monkeypatch.setattr(sa, "is_running_as_admin", lambda: False)

    status_reply = disp.handle_dispatch_command("screen status")
    assert status_reply is not None
    assert "Ctrl+Alt+Shift+F12" in status_reply
    assert "Notepad: open" in status_reply

    dry_reply = disp.handle_dispatch_command("screen dry-run notepad hello world")
    assert dry_reply is not None
    assert "Dry-run OK for Notepad" in dry_reply
    assert "no keystrokes sent" in dry_reply


def test_prepare_screen_command_fails_closed_when_notepad_closed_or_admin():
    res_closed = sa.prepare_screen_command(
        "notepad type hello",
        foreground_fn=lambda: sa.ForegroundWindow(1, 1, "powershell.exe", "PowerShell"),
        find_notepad_fn=lambda: None,
        admin_check_fn=lambda: False,
    )
    assert res_closed is not None
    assert res_closed["pending"] is None
    assert "Notepad is not open" in res_closed["reply"]

    res_admin = sa.prepare_screen_command(
        "notepad type hello",
        foreground_fn=lambda: None,
        find_notepad_fn=lambda: sa.ForegroundWindow(2, 2, "notepad.exe", "Untitled - Notepad"),
        admin_check_fn=lambda: True,
    )
    assert res_admin is not None
    assert res_admin["pending"] is None
    assert "Administrator" in res_admin["reply"]


def test_prepare_and_execute_pending_screen_action_focuses_and_types_once():
    np_win = sa.ForegroundWindow(hwnd=7777, pid=1234, process="notepad.exe", title="Notes - Notepad")
    ps_win = sa.ForegroundWindow(hwnd=1111, pid=4321, process="powershell.exe", title="Windows PowerShell")
    state = {"focused": ps_win, "typed": []}

    class FakeKillSwitch:
        label = "Ctrl+Alt+Shift+F12"
        registered = True

        def is_triggered(self):
            return False

        def start(self):
            return None

        def stop(self):
            return None

    def fake_focus(hwnd):
        if hwnd == np_win.hwnd:
            state["focused"] = np_win
            return True
        return False

    def fake_exec(action, win):
        state["typed"].append((win.process, action.text))
        return True, f"typed {len(action.text)} chars"

    prep = sa.prepare_screen_command(
        'notepad type "Hello ASH"',
        foreground_fn=lambda: state["focused"],
        find_notepad_fn=lambda: np_win,
        admin_check_fn=lambda: False,
    )
    assert prep is not None and prep["pending"] is not None
    assert prep["pending"]["text"] == "Hello ASH"
    assert state["typed"] == []

    reply = sa.execute_pending_screen_action(
        prep["pending"],
        kill_switch=FakeKillSwitch(),
        foreground_fn=lambda: state["focused"],
        focus_fn=fake_focus,
        admin_check_fn=lambda: False,
        executor_fn=fake_exec,
    )
    assert "Typed into Notepad" in reply
    assert state["typed"] == [("notepad.exe", "Hello ASH")]


def test_prepare_screen_command_ignores_unrelated_commands():
    assert sa.prepare_screen_command("amazon search pens") is None
    assert sa.prepare_screen_command("send me on whatsapp : hi") is None
    assert sa.prepare_screen_command("screen status") is None

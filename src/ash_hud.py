import ctypes
import datetime
import json
import math
import shutil
import subprocess
import sys
import threading
import time

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPen,
    QRadialGradient,
    QTextOption,
)
from PyQt6.QtNetwork import QHostAddress, QUdpSocket
from PyQt6.QtWidgets import QApplication, QMenu, QWidget

STATE_CONFIG = {
    "idle": {"color": QColor(100, 160, 210), "label": "ASH"},
    "listening": {"color": QColor(0, 220, 255), "label": "LISTENING"},
    "thinking": {"color": QColor(175, 100, 255), "label": "THINKING"},
    "speaking": {"color": QColor(0, 245, 160), "label": "SPEAKING"},
}


class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", ctypes.c_ulong),
        ("BatteryFullLifeTime", ctypes.c_ulong),
    ]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _read_local_telemetry() -> dict:
    info = {
        "gpu_temp": None,
        "gpu_util": None,
        "vram_used": None,
        "vram_total": None,
        "ram_pct": 0,
        "ram_used_gb": 0.0,
        "ram_total_gb": 0.0,
        "disk_free_gb": 0.0,
        "disk_total_gb": 0.0,
        "bat_pct": None,
        "ac_online": False,
    }
    try:
        mem = MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            total = mem.ullTotalPhys / (1024 ** 3)
            used = (mem.ullTotalPhys - mem.ullAvailPhys) / (1024 ** 3)
            info["ram_pct"] = int(mem.dwMemoryLoad)
            info["ram_used_gb"] = used
            info["ram_total_gb"] = total
    except Exception:
        pass

    try:
        pwr = SYSTEM_POWER_STATUS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(pwr)):
            if pwr.BatteryLifePercent <= 100:
                info["bat_pct"] = int(pwr.BatteryLifePercent)
            info["ac_online"] = pwr.ACLineStatus == 1
    except Exception:
        pass

    try:
        du = shutil.disk_usage("C:\\")
        info["disk_free_gb"] = du.free / (1024 ** 3)
        info["disk_total_gb"] = du.total / (1024 ** 3)
    except Exception:
        pass

    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=temperature.gpu,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=0x08000000,
        ).stdout.strip()
        if out and "," in out:
            parts = [p.strip() for p in out.splitlines()[0].split(",")]
            if len(parts) >= 4:
                info["gpu_temp"] = int(float(parts[0]))
                info["gpu_util"] = int(float(parts[1]))
                info["vram_used"] = float(parts[2]) / 1024.0
                info["vram_total"] = float(parts[3]) / 1024.0
    except Exception:
        pass

    return info


class HolodeskPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(360, 520)

        self.state = "idle"
        self.phase = 0.0
        self.drag_offset = None
        self.close_rect = QRectF(self.width() - 34, 12, 22, 22)

        self._lock = threading.Lock()
        self._telemetry = _read_local_telemetry()
        self._polling = False
        self.emails: list[str] = ["Say 'Activate Holodesk' to sync Gmail"]
        self.events: list[str] = ["Say 'Activate Holodesk' to sync Calendar"]
        self.timers: list[dict] = []
        self.last_user = ""
        self.last_ash = "Standing by, Master."

        self._place_default()

        self.ui_timer = QTimer(self)
        self.ui_timer.timeout.connect(self._tick)
        self.ui_timer.start(100)

        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll_async)
        self.poll_timer.start(2500)

    def _place_default(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        g = screen.availableGeometry()
        x = g.right() - self.width() - 24
        y = max(g.top() + 20, g.bottom() - self.height() - 175)
        self.move(x, y)

    def show_panel(self) -> None:
        self._poll_async()
        self.show()
        self.raise_()
        self.update()

    def hide_panel(self) -> None:
        self.hide()

    def toggle_panel(self) -> None:
        if self.isVisible():
            self.hide_panel()
        else:
            self.show_panel()

    def set_state(self, state: str) -> None:
        if state in STATE_CONFIG:
            self.state = state

    def add_timer(self, label: str, end_ts: float) -> None:
        self.timers.append({"label": label or "Timer", "end_ts": float(end_ts)})
        self.timers = [t for t in self.timers if t["end_ts"] > time.time()][-4:]
        self.update()

    def update_feeds(self, emails: list[str] | None, events: list[str] | None) -> None:
        if emails is not None:
            self.emails = emails[:3] if emails else ["No recent inbox emails"]
        if events is not None:
            self.events = events[:2] if events else ["No upcoming events"]
        self.update()

    def update_transcript(self, user_txt: str, ash_txt: str) -> None:
        if user_txt:
            self.last_user = user_txt
        if ash_txt:
            self.last_ash = ash_txt
        self.update()

    def _poll_async(self) -> None:
        if not self.isVisible() or self._polling:
            return
        self._polling = True

        def _worker():
            try:
                data = _read_local_telemetry()
                with self._lock:
                    self._telemetry = data
            finally:
                self._polling = False

        threading.Thread(target=_worker, daemon=True).start()

    def _tick(self) -> None:
        if not self.isVisible():
            return
        self.phase = (self.phase + 0.12) % (math.tau * 10)
        now = time.time()
        self.timers = [t for t in self.timers if t["end_ts"] > now - 3.0]
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            if self.close_rect.contains(pos):
                self.hide_panel()
                return
            self.drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event) -> None:
        if self.drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self.drag_offset)

    def mouseReleaseEvent(self, event) -> None:
        self.drag_offset = None

    def _draw_bar(self, p: QPainter, x: float, y: float, w: float, h: float, pct: float, accent: QColor) -> None:
        pct = max(0.0, min(100.0, pct))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 22))
        p.drawRoundedRect(QRectF(x, y, w, h), 3, 3)
        fill_w = w * (pct / 100.0)
        if fill_w > 1:
            grad = QLinearGradient(x, y, x + w, y)
            c1 = QColor(accent)
            c1.setAlpha(185)
            c2 = QColor(accent.lighter(130))
            c2.setAlpha(245)
            grad.setColorAt(0.0, c1)
            grad.setColorAt(1.0, c2)
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(QRectF(x, y, fill_w, h), 3, 3)

    def _draw_section_header(self, p: QPainter, x: float, y: float, w: float, title: str, accent: QColor) -> None:
        p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
        c = QColor(accent)
        c.setAlpha(220)
        p.setPen(c)
        p.drawText(QRectF(x, y, w, 14), title, QTextOption(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter))
        line_c = QColor(accent)
        line_c.setAlpha(55)
        p.setPen(QPen(line_c, 1))
        p.drawLine(QPointF(x, y + 16), QPointF(x + w, y + 16))

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = float(self.width()), float(self.height())
        accent = STATE_CONFIG.get(self.state, STATE_CONFIG["idle"])["color"]

        # Main glass background
        bg_rect = QRectF(4, 4, w - 8, h - 8)
        bg_grad = QLinearGradient(0, 0, 0, h)
        bg_grad.setColorAt(0.0, QColor(9, 17, 30, 226))
        bg_grad.setColorAt(1.0, QColor(5, 10, 20, 236))
        p.setBrush(QBrush(bg_grad))
        border_c = QColor(accent)
        border_c.setAlpha(125)
        p.setPen(QPen(border_c, 1.4))
        p.drawRoundedRect(bg_rect, 14, 14)

        # Glowing HUD corner brackets
        bracket_c = QColor(accent)
        bracket_c.setAlpha(235)
        p.setPen(QPen(bracket_c, 2.2))
        bl = 16.0
        for cx, cy, dx, dy in [
            (10, 10, 1, 1),
            (w - 10, 10, -1, 1),
            (10, h - 10, 1, -1),
            (w - 10, h - 10, -1, -1),
        ]:
            p.drawLine(QPointF(cx, cy), QPointF(cx + dx * bl, cy))
            p.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy * bl))

        # Subtle scanning pulse line at top
        scan_x = 18.0 + ((math.sin(self.phase * 0.4) + 1.0) * 0.5) * (w - 96.0)
        scan_c = QColor(accent)
        scan_c.setAlpha(140)
        p.setPen(QPen(scan_c, 2.0))
        p.drawLine(QPointF(scan_x, 6), QPointF(scan_x + 60.0, 6))

        pad = 18.0
        cw = w - pad * 2

        # Header
        p.setFont(QFont("Consolas", 11, QFont.Weight.Bold))
        p.setPen(QColor(230, 245, 255))
        p.drawText(QRectF(pad, 14, 180, 22), "ASH // HOLODESK", QTextOption(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter))

        now_str = datetime.datetime.now().strftime("%I:%M %p").lstrip("0")
        p.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
        p.setPen(QColor(170, 210, 235))
        p.drawText(QRectF(w - 135, 14, 92, 22), now_str, QTextOption(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))

        # Close button
        p.setPen(QPen(QColor(180, 210, 230, 170), 1.3))
        p.setBrush(QColor(255, 255, 255, 14))
        p.drawRoundedRect(self.close_rect, 5, 5)
        p.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        p.drawText(self.close_rect, "\u00d7", QTextOption(Qt.AlignmentFlag.AlignCenter))

        # Status subtitle
        state_lbl = STATE_CONFIG.get(self.state, STATE_CONFIG["idle"])["label"]
        p.setFont(QFont("Consolas", 8))
        p.setPen(accent)
        p.drawText(QRectF(pad, 36, cw, 14), f"STATUS: {state_lbl}  \u2022  RTX 4060 LOCAL CORE", QTextOption(Qt.AlignmentFlag.AlignLeft))

        # --- SECTION 1: SYSTEM TELEMETRY ---
        with self._lock:
            t = dict(self._telemetry)

        y = 58.0
        self._draw_section_header(p, pad, y, cw, "SYSTEM TELEMETRY", accent)
        y += 22.0

        p.setFont(QFont("Consolas", 8))
        left_opt = QTextOption(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        right_opt = QTextOption(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        # GPU Temp & Load
        gpu_temp = t["gpu_temp"]
        gpu_util = t["gpu_util"]
        p.setPen(QColor(210, 230, 245))
        p.drawText(QRectF(pad, y, 140, 14), "RTX 4060 GPU", left_opt)
        gpu_txt = f"{gpu_temp}\u00b0C  |  {gpu_util}% LOAD" if gpu_temp is not None else "Reading..."
        p.setPen(QColor(255, 130, 90) if (gpu_temp and gpu_temp >= 78) else QColor(120, 245, 195))
        p.drawText(QRectF(pad + 120, y, cw - 120, 14), gpu_txt, right_opt)
        self._draw_bar(p, pad, y + 16, cw, 6, float(gpu_util or 0), accent)
        y += 30.0

        # VRAM
        v_used, v_tot = t["vram_used"], t["vram_total"]
        v_pct = (v_used / v_tot * 100.0) if (v_used is not None and v_tot) else 0.0
        p.setPen(QColor(210, 230, 245))
        p.drawText(QRectF(pad, y, 120, 14), "VRAM", left_opt)
        v_txt = f"{v_used:.1f} / {v_tot:.1f} GB" if (v_used is not None and v_tot) else "--"
        p.setPen(QColor(190, 220, 245))
        p.drawText(QRectF(pad + 120, y, cw - 120, 14), v_txt, right_opt)
        self._draw_bar(p, pad, y + 16, cw, 6, v_pct, QColor(175, 110, 255))
        y += 30.0

        # RAM
        p.setPen(QColor(210, 230, 245))
        p.drawText(QRectF(pad, y, 120, 14), "SYSTEM RAM", left_opt)
        r_txt = f"{t['ram_used_gb']:.1f} / {t['ram_total_gb']:.0f} GB ({t['ram_pct']}%)"
        p.setPen(QColor(190, 220, 245))
        p.drawText(QRectF(pad + 100, y, cw - 100, 14), r_txt, right_opt)
        self._draw_bar(p, pad, y + 16, cw, 6, float(t["ram_pct"]), QColor(0, 210, 255))
        y += 30.0

        # Disk & Battery row
        bat_str = f"BAT {t['bat_pct']}%" + (" [AC]" if t["ac_online"] else "") if t["bat_pct"] is not None else "AC POWER"
        disk_str = f"C: {t['disk_free_gb']:.0f} GB FREE"
        p.setPen(QColor(155, 200, 225))
        p.drawText(QRectF(pad, y, cw * 0.55, 15), disk_str, left_opt)
        p.drawText(QRectF(pad + cw * 0.45, y, cw * 0.55, 15), bat_str, right_opt)
        y += 26.0

        # --- SECTION 2: ACTIVE TIMERS ---
        self._draw_section_header(p, pad, y, cw, "ACTIVE TIMERS", accent)
        y += 22.0
        now = time.time()
        if not self.timers:
            p.setPen(QColor(125, 150, 175))
            p.drawText(QRectF(pad, y, cw, 16), "No active timers", left_opt)
            y += 24.0
        else:
            for tm in self.timers[:2]:
                rem = max(0, int(round(tm["end_ts"] - now)))
                hrs, rem_m = divmod(rem, 3600)
                mins, secs = divmod(rem_m, 60)
                clk = f"{hrs:02d}:{mins:02d}:{secs:02d}" if hrs else f"{mins:02d}:{secs:02d}"
                p.setPen(QColor(225, 240, 255))
                p.drawText(QRectF(pad, y, cw - 72, 16), tm["label"][:30], left_opt)
                p.setPen(QColor(0, 245, 160) if rem > 0 else QColor(255, 120, 100))
                p.drawText(QRectF(pad + cw - 72, y, 72, 16), clk if rem > 0 else "DONE", right_opt)
                y += 18.0
            y += 8.0

        # --- SECTION 3: CALENDAR & GMAIL ---
        self._draw_section_header(p, pad, y, cw, "CALENDAR & GMAIL", accent)
        y += 22.0
        p.setFont(QFont("Segoe UI", 8))
        for ev in self.events[:2]:
            p.setPen(QColor(115, 230, 255))
            p.drawText(QRectF(pad, y, cw, 16), f"\u2022 {ev[:46]}", left_opt)
            y += 17.0
        y += 4.0
        for em in self.emails[:3]:
            p.setPen(QColor(200, 215, 232))
            p.drawText(QRectF(pad, y, cw, 16), f"\u2709 {em[:46]}", left_opt)
            y += 17.0
        y += 10.0

        # --- SECTION 4: LIVE TRANSCRIPT ---
        self._draw_section_header(p, pad, y, cw, "LIVE TRANSCRIPT", accent)
        y += 22.0
        wrap_opt = QTextOption(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        wrap_opt.setWrapMode(QTextOption.WrapMode.WordWrap)
        p.setFont(QFont("Segoe UI", 8))

        if self.last_user:
            p.setPen(QColor(125, 220, 255))
            p.drawText(QRectF(pad, y, cw, 28), f"YOU: {self.last_user[:85]}", wrap_opt)
            y += 28.0

        p.setPen(QColor(225, 240, 248))
        rem_h = max(24.0, h - y - 14.0)
        p.drawText(QRectF(pad, y, cw, rem_h), f"ASH: {self.last_ash[:145]}", wrap_opt)


class AshHUD(QWidget):
    def __init__(self, port: int = 50555):
        super().__init__()
        self.state = "idle"
        self.phase = 0.0
        self.current_color = QColor(STATE_CONFIG["idle"]["color"])
        self.drag_offset = None
        self.holodesk = HolodeskPanel()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(140, 140)
        self._place_bottom_right()

        self.sock = QUdpSocket(self)
        self.sock.bind(QHostAddress.SpecialAddress.LocalHost, port)
        self.sock.readyRead.connect(self._on_udp)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(16)

    def _place_bottom_right(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        g = screen.availableGeometry()
        self.move(g.right() - self.width() - 24, g.bottom() - self.height() - 24)

    def _on_udp(self) -> None:
        while self.sock.hasPendingDatagrams():
            size = self.sock.pendingDatagramSize()
            data, _, _ = self.sock.readDatagram(size)
            raw = data.decode("utf-8", errors="ignore").strip()
            if not raw:
                continue
            if raw.startswith("{"):
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                cmd = msg.get("cmd")
                if cmd == "feeds":
                    self.holodesk.update_feeds(msg.get("emails"), msg.get("events"))
                elif cmd == "timer":
                    self.holodesk.add_timer(str(msg.get("label", "Timer")), float(msg.get("end_ts", 0)))
                elif cmd == "transcript":
                    self.holodesk.update_transcript(str(msg.get("user", "")), str(msg.get("ash", "")))
                continue

            low = raw.lower()
            if low == "quit":
                self.holodesk.close()
                QApplication.quit()
                return
            if low == "holodesk_on":
                self.holodesk.show_panel()
            elif low == "holodesk_off":
                self.holodesk.hide_panel()
            elif low == "holodesk_toggle":
                self.holodesk.toggle_panel()
            elif low in STATE_CONFIG:
                self.state = low
                self.holodesk.set_state(low)

    def _tick(self) -> None:
        speeds = {"idle": 0.035, "listening": 0.09, "thinking": 0.13, "speaking": 0.18}
        self.phase = (self.phase + speeds.get(self.state, 0.04)) % (math.tau * 20)

        target = STATE_CONFIG[self.state]["color"]
        r = self.current_color.red() + (target.red() - self.current_color.red()) * 0.14
        g = self.current_color.green() + (target.green() - self.current_color.green()) * 0.14
        b = self.current_color.blue() + (target.blue() - self.current_color.blue()) * 0.14
        self.current_color = QColor(int(r), int(g), int(b))
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.holodesk.toggle_panel()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        elif event.button() == Qt.MouseButton.RightButton:
            menu = QMenu(self)
            toggle_act = QAction("Toggle Holodesk", self)
            toggle_act.triggered.connect(self.holodesk.toggle_panel)
            menu.addAction(toggle_act)
            menu.addSeparator()
            for st in ("idle", "listening", "thinking", "speaking"):
                act = QAction(st.capitalize(), self)
                act.triggered.connect(lambda _=False, s=st: (setattr(self, "state", s), self.holodesk.set_state(s)))
                menu.addAction(act)
            menu.addSeparator()
            quit_act = QAction("Exit HUD", self)
            quit_act.triggered.connect(lambda: (self.holodesk.close(), QApplication.quit()))
            menu.addAction(quit_act)
            menu.exec(event.globalPosition().toPoint())

    def mouseMoveEvent(self, event) -> None:
        if self.drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self.drag_offset)

    def mouseReleaseEvent(self, event) -> None:
        self.drag_offset = None

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        cx, cy = self.width() / 2.0, self.height() / 2.0
        pulse = math.sin(self.phase)
        base_r = 34.0 + pulse * (2.5 if self.state == "idle" else 4.5)

        # Outer radial glow
        glow = QRadialGradient(QPointF(cx, cy), 64.0)
        c_mid = QColor(self.current_color)
        c_mid.setAlpha(135)
        c_edge = QColor(self.current_color)
        c_edge.setAlpha(0)
        glow.setColorAt(0.0, c_mid)
        glow.setColorAt(0.55, QColor(self.current_color.red(), self.current_color.green(), self.current_color.blue(), 45))
        glow.setColorAt(1.0, c_edge)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(cx, cy), 64.0, 64.0)

        # State-specific motion rings
        if self.state == "listening":
            rip = (self.phase * 14.0) % 24.0
            rc = QColor(self.current_color)
            rc.setAlpha(max(0, int(210 * (1.0 - rip / 24.0))))
            p.setPen(QPen(rc, 2.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), base_r + rip, base_r + rip)
        elif self.state == "thinking":
            arc_r = base_r + 11.0
            rect = QRectF(cx - arc_r, cy - arc_r, arc_r * 2, arc_r * 2)
            p.setPen(QPen(self.current_color, 3.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            start_deg = int((self.phase * 65.0) % 360)
            p.drawArc(rect, start_deg * 16, 100 * 16)
            p.drawArc(rect, (start_deg + 180) * 16, 100 * 16)
        elif self.state == "speaking":
            p.setPen(QPen(self.current_color, 2.2))
            for i in range(12):
                ang = i * (math.tau / 12.0) + self.phase * 0.25
                amp = 5.0 + abs(math.sin(self.phase * 2.2 + i * 0.9)) * 12.0
                x1 = cx + math.cos(ang) * (base_r + 3.0)
                y1 = cy + math.sin(ang) * (base_r + 3.0)
                x2 = cx + math.cos(ang) * (base_r + 3.0 + amp)
                y2 = cy + math.sin(ang) * (base_r + 3.0 + amp)
                p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        # Dark core sphere
        core_grad = QRadialGradient(QPointF(cx - 8, cy - 8), base_r * 1.3)
        core_grad.setColorAt(0.0, QColor(32, 48, 72, 235))
        core_grad.setColorAt(1.0, QColor(8, 14, 24, 245))
        p.setBrush(QBrush(core_grad))
        p.setPen(QPen(self.current_color, 2.2))
        p.drawEllipse(QPointF(cx, cy), base_r, base_r)

        # Center label
        p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
        p.setPen(QColor(235, 248, 255))
        lbl = STATE_CONFIG[self.state]["label"]
        p.drawText(QRectF(cx - base_r, cy - 12, base_r * 2, 24), lbl, QTextOption(Qt.AlignmentFlag.AlignCenter))


def main() -> None:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    hud = AshHUD()
    hud.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

import math
import sys
from PyQt6.QtCore import Qt, QTimer, QPointF, QRectF
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QFont,
    QPainter,
    QPen,
    QRadialGradient,
)
from PyQt6.QtNetwork import QHostAddress, QUdpSocket
from PyQt6.QtWidgets import QApplication, QMenu, QWidget


STATE_CONFIG = {
    "idle": {"color": QColor(100, 160, 210), "label": "ASH"},
    "listening": {"color": QColor(0, 220, 255), "label": "LISTENING"},
    "thinking": {"color": QColor(175, 100, 255), "label": "THINKING"},
    "speaking": {"color": QColor(0, 245, 160), "label": "SPEAKING"},
}


class AshHUD(QWidget):
    def __init__(self, port: int = 50555):
        super().__init__()
        self.state = "idle"
        self.phase = 0.0
        self.current_color = QColor(STATE_CONFIG["idle"]["color"])
        self.drag_offset = None

        # Frameless, always-on-top, hidden from taskbar & Alt+Tab
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(160, 160)

        # Position at bottom-right above taskbar
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(screen.width() - self.width() - 28, screen.height() - self.height() - 28)

        # Non-blocking UDP listener for state updates from ash_wake.py
        self.sock = QUdpSocket(self)
        self.sock.bind(QHostAddress.SpecialAddress.LocalHost, port)
        self.sock.readyRead.connect(self._read_udp)

        # ~40 FPS animation loop (smooth + minimal CPU)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(25)

    def _read_udp(self):
        while self.sock.hasPendingDatagrams():
            data, _, _ = self.sock.readDatagram(self.sock.pendingDatagramSize())
            msg = data.decode("utf-8", errors="ignore").strip().lower()
            if msg in STATE_CONFIG:
                self.set_state(msg)
            elif msg == "quit":
                QApplication.quit()

    def set_state(self, new_state: str):
        if new_state in STATE_CONFIG:
            self.state = new_state

    def _lerp_color(self, c1: QColor, c2: QColor, t: float) -> QColor:
        return QColor(
            int(c1.red() + (c2.red() - c1.red()) * t),
            int(c1.green() + (c2.green() - c1.green()) * t),
            int(c1.blue() + (c2.blue() - c1.blue()) * t),
        )

    def _tick(self):
        speed = {
            "idle": 0.05,
            "listening": 0.14,
            "thinking": 0.18,
            "speaking": 0.22,
        }[self.state]
        self.phase += speed

        target_color = STATE_CONFIG[self.state]["color"]
        self.current_color = self._lerp_color(self.current_color, target_color, 0.15)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        cx, cy = self.width() / 2, self.height() / 2 - 10
        color = self.current_color

        # 1. Outer ambient glow
        pulse = 0.5 + 0.5 * math.sin(self.phase)
        glow_radius = 48 + (10 * pulse if self.state != "idle" else 4 * pulse)
        glow = QRadialGradient(QPointF(cx, cy), glow_radius)
        c_inner = QColor(color)
        c_inner.setAlpha(110 if self.state != "idle" else 55)
        c_outer = QColor(color)
        c_outer.setAlpha(0)
        glow.setColorAt(0.0, c_inner)
        glow.setColorAt(1.0, c_outer)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(cx, cy), glow_radius, glow_radius)

        # 2. Core dark glass orb
        core_r = 30.0
        p.setBrush(QColor(14, 18, 28, 215))
        rim_pen = QPen(color, 2.0)
        p.setPen(rim_pen)
        p.drawEllipse(QPointF(cx, cy), core_r, core_r)

        # 3. State-specific animation
        if self.state == "idle":
            # Subtle breathing center dot
            dot_r = 5.0 + 2.0 * pulse
            dot_c = QColor(color)
            dot_c.setAlpha(180)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(dot_c)
            p.drawEllipse(QPointF(cx, cy), dot_r, dot_r)

        elif self.state == "listening":
            # Expanding radar ripple + live input bars
            ripple_t = (self.phase * 0.25) % 1.0
            ripple_r = core_r + ripple_t * 28
            ripple_c = QColor(color)
            ripple_c.setAlpha(int((1.0 - ripple_t) * 180))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(ripple_c, 2.0))
            p.drawEllipse(QPointF(cx, cy), ripple_r, ripple_r)
            self._draw_waveform(p, cx, cy, color, bars=5, max_h=18, amp=0.85)

        elif self.state == "thinking":
            # Dual orbiting arcs
            arc_r = core_r + 8
            rect = QRectF(cx - arc_r, cy - arc_r, arc_r * 2, arc_r * 2)
            pen = QPen(color, 3.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)

            angle1 = int((self.phase * 45) % 360)
            p.drawArc(rect, -angle1 * 16, 110 * 16)
            p.drawArc(rect, -(angle1 + 180) * 16, 110 * 16)

            # Inner pulsing ring
            inner_r = 8 + 4 * pulse
            p.setPen(QPen(color, 1.8))
            p.drawEllipse(QPointF(cx, cy), inner_r, inner_r)

        elif self.state == "speaking":
            # Dynamic multi-bar voice waveform
            self._draw_waveform(p, cx, cy, color, bars=7, max_h=22, amp=1.0)

        # 4. Minimal status pill below orb
        label = STATE_CONFIG[self.state]["label"]
        p.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        text_c = QColor(color)
        text_c.setAlpha(220 if self.state != "idle" else 130)
        p.setPen(text_c)
        p.drawText(QRectF(0, cy + core_r + 14, self.width(), 20), Qt.AlignmentFlag.AlignCenter, label)

    def _draw_waveform(self, p: QPainter, cx: float, cy: float, color: QColor, bars: int, max_h: float, amp: float):
        spacing = 6.5
        start_x = cx - ((bars - 1) * spacing) / 2
        pen = QPen(color, 3.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)

        for i in range(bars):
            # Taper outer bars so it fits cleanly inside the circular orb
            center_weight = 1.0 - abs(i - (bars - 1) / 2) / ((bars + 1) / 2)
            wave = 0.3 + 0.7 * abs(math.sin(self.phase * 1.4 + i * 0.9))
            h = max(3.0, max_h * center_weight * wave * amp)
            x = start_x + i * spacing
            p.drawLine(QPointF(x, cy - h), QPointF(x, cy + h))

    # --- Drag & Context Menu ---
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        elif event.button() == Qt.MouseButton.RightButton:
            menu = QMenu(self)
            for s in STATE_CONFIG:
                act = QAction(s.capitalize(), self)
                act.triggered.connect(lambda checked=False, st=s: self.set_state(st))
                menu.addAction(act)
            menu.addSeparator()
            quit_act = QAction("Exit HUD", self)
            quit_act.triggered.connect(QApplication.quit)
            menu.addAction(quit_act)
            menu.exec(event.globalPosition().toPoint())

    def mouseMoveEvent(self, event):
        if self.drag_offset and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self.drag_offset)

    def mouseReleaseEvent(self, event):
        self.drag_offset = None


if __name__ == "__main__":
    app = QApplication(sys.argv)
    hud = AshHUD()
    hud.show()
    sys.exit(app.exec())
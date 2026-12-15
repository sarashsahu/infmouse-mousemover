"""InfMouse: Playful, uncluttered smart keep-awake desktop & tray app."""

from __future__ import annotations

from collections import deque
import ctypes.wintypes as wintypes
import math
import random
import sys
import time

from PyQt6.QtCore import QAbstractNativeEventFilter, QPointF, QRectF, QSettings, Qt, QTimer
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtGui import (
    QAction,
    QColor,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSpinBox,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from motion import IdleStateTracker, MoverState, generate_circle_path
from win_input import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    RUN_KEY_PATH,
    WM_HOTKEY,
    WM_WTSSESSION_CHANGE,
    WTS_SESSION_LOCK,
    WTS_SESSION_UNLOCK,
    get_cursor_pos,
    get_idle_info,
    get_monitor_bounds_at,
    get_startup_command,
    is_autostart_enabled,
    move_mouse_to,
    register_hotkey,
    register_session_notification,
    send_zero_move,
    set_autostart_enabled,
    set_keep_awake,
    unregister_hotkey,
    unregister_session_notification,
)

HOTKEY_ID = 1
SINGLE_INSTANCE_KEY = "InfMouseSingleInstance"
HOTKEY_PRESETS: list[tuple[str, int, int]] = [
    ("Ctrl + Alt + M", MOD_CONTROL | MOD_ALT, ord("M")),
    ("Ctrl + Shift + M", MOD_CONTROL | MOD_SHIFT, ord("M")),
    ("Ctrl + Alt + P", MOD_CONTROL | MOD_ALT, ord("P")),
    ("Ctrl + Shift + Space", MOD_CONTROL | MOD_SHIFT, 0x20),
]

STATE_COLORS = {
    MoverState.ACTIVE: "#34d399",
    MoverState.WATCHING: "#38bdf8",
    MoverState.PAUSED: "#64748b",
}

APP_STYLESHEET = """
QWidget#rootWindow {
    background-color: #13151b;
    color: #f8fafc;
    font-family: "Segoe UI Variable Text", "Segoe UI", sans-serif;
    font-size: 13px;
}
QLabel#heroTitle {
    color: #f8fafc;
    font-size: 16px;
    font-weight: 600;
}
QLabel#heroSub {
    color: #94a3b8;
    font-size: 12px;
}
QPushButton#topPill {
    background-color: #1c1f29;
    color: #94a3b8;
    border: 1px solid #282c3a;
    border-radius: 7px;
    font-size: 12px;
    padding: 4px 10px;
}
QPushButton#topPill:hover {
    color: #f8fafc;
    border-color: #3a4054;
}
QPushButton#quitPill {
    background-color: #1c1f29;
    color: #94a3b8;
    border: 1px solid #282c3a;
    border-radius: 7px;
    font-size: 12px;
    padding: 4px 10px;
}
QPushButton#quitPill:hover {
    color: #fda4af;
    border-color: #7f1d1d;
    background-color: #26191e;
}
QFrame#modeSeg {
    background-color: #1b1e27;
    border: 1px solid #282c3a;
    border-radius: 10px;
}
QPushButton#segBtn {
    background: transparent;
    color: #94a3b8;
    border: none;
    border-radius: 7px;
    font-weight: 500;
    font-size: 12px;
    padding: 7px 10px;
}
QPushButton#segBtn:hover {
    color: #e2e8f0;
}
QPushButton#segBtn[active="true"] {
    background-color: #2b3040;
    color: #f8fafc;
    font-weight: 600;
}
QPushButton#segBtn:disabled {
    color: #475569;
}
QPushButton#footerChip {
    background-color: #1b1e27;
    color: #cbd5e1;
    border: 1px solid #282c3a;
    border-radius: 7px;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
    padding: 5px 10px;
}
QPushButton#footerChip:hover {
    border-color: #3a4054;
    color: #ffffff;
}
QPushButton#tuneBtn {
    background: transparent;
    color: #94a3b8;
    border: none;
    font-size: 12px;
    padding: 5px 6px;
}
QPushButton#tuneBtn:hover {
    color: #f8fafc;
}
QFrame#tuneCard {
    background-color: #1b1e27;
    border: 1px solid #282c3a;
    border-radius: 10px;
}
QLabel#tuneLabel {
    color: #94a3b8;
    font-size: 12px;
}
QFrame#stepperBox {
    background-color: #232734;
    border: 1px solid #313647;
    border-radius: 7px;
}
QSpinBox#stepperInput {
    background: transparent;
    border: none;
    color: #f8fafc;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 12px;
}
QPushButton#stepperBtn {
    background: transparent;
    border: none;
    border-radius: 5px;
    margin: 2px 0;
    color: #94a3b8;
    font-size: 14px;
    font-weight: 600;
    min-width: 24px;
    max-width: 24px;
}
QPushButton#stepperBtn:hover {
    background-color: #2f3546;
    color: #f8fafc;
}
QSpinBox#stepperInput:disabled, QPushButton#stepperBtn:disabled {
    color: #475569;
}
QMenu {
    background-color: #1b1e27;
    color: #f8fafc;
    border: 1px solid #2d3242;
    padding: 4px;
}
QMenu::item {
    padding: 6px 14px;
    border-radius: 5px;
}
QMenu::item:selected {
    background-color: #2b3040;
}
QMenu::item:disabled {
    color: #64748b;
}
QMenu::separator {
    height: 1px;
    background-color: #282c3a;
    margin: 4px 6px;
}
QCheckBox#tuneCheck {
    color: #cbd5e1;
    font-size: 12px;
    spacing: 8px;
}
QCheckBox#tuneCheck::indicator {
    width: 14px;
    height: 14px;
    border-radius: 4px;
    border: 1px solid #3a4054;
    background-color: #232734;
}
QCheckBox#tuneCheck::indicator:checked {
    border-color: #34d399;
    background-color: #34d399;
}
"""


def apply_dark_palette(app: QApplication | None) -> None:
    """Keep Fusion base colors aligned with the dark graphite palette."""
    if app is None:
        return
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#13151b"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#f8fafc"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#232734"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#1b1e27"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#f8fafc"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#f8fafc"))
    app.setPalette(palette)


STATE_ICON_PALETTES = {
    MoverState.ACTIVE: ("#10b981", "#059669", "#6ee7b7", "#ffffff", "#ffffff"),
    MoverState.WATCHING: ("#1c212d", "#11131a", "#3d465e", "#f1f5f9", "#34d399"),
    MoverState.PAUSED: ("#1d2029", "#14161d", "#2d3344", "#64748b", "#475569"),
}


def _squircle_path(cx: float, cy: float, half: float, power: float = 4.6, steps: int = 120) -> QPainterPath:
    path = QPainterPath()
    for i in range(steps + 1):
        a = (i / steps) * math.tau
        ca, sa = math.cos(a), math.sin(a)
        x = cx + half * math.copysign(abs(ca) ** (2.0 / power), ca)
        y = cy + half * math.copysign(abs(sa) ** (2.0 / power), sa)
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()
    return path


def _lemniscate_strand(
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    t_start: float,
    t_end: float,
    steps: int = 120,
) -> QPainterPath:
    """Build a smooth parametric figure-8 strand for the infinity emblem."""
    path = QPainterPath()
    for i in range(steps + 1):
        t = t_start + (t_end - t_start) * (i / steps)
        denom = 1.0 + math.sin(t) ** 2
        x = cx + rx * math.cos(t) / denom * 1.12
        y = cy + ry * math.sin(t) * math.cos(t) / denom * 1.95
        pt = QPointF(x, y)
        if i == 0:
            path.moveTo(pt)
        else:
            path.lineTo(pt)
    return path


def _draw_woven_infinity_and_chevron(
    painter: QPainter,
    cx: float,
    cy: float,
    scale: float,
    ribbon: QColor,
    chevron: QColor,
    mask_fill: QColor | None = None,
) -> None:
    """Draw the woven infinity ribbon and pointer chevron; uses transparent erase when mask_fill is None."""
    cy_inf = cy + scale * 0.085
    rx, ry, sw = scale * 0.255, scale * 0.142, scale * 0.056

    full = _lemniscate_strand(cx, cy_inf, rx, ry, 0.0, math.tau, steps=160)
    full.closeSubpath()
    mask_arc = _lemniscate_strand(cx, cy_inf, rx, ry, math.pi * 0.36, math.pi * 0.64, steps=32)
    over_arc = _lemniscate_strand(cx, cy_inf, rx, ry, math.pi * 0.28, math.pi * 0.72, steps=40)

    if mask_fill is None:
        size_px = max(1, round(scale))
        layer = QImage(size_px, size_px, QImage.Format.Format_RGBA8888)
        layer.fill(Qt.GlobalColor.transparent)
        lp = QPainter(layer)
        lp.setRenderHint(QPainter.RenderHint.Antialiasing)
        lp.setBrush(Qt.BrushStyle.NoBrush)
        lp.setPen(QPen(ribbon, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        lp.drawPath(full)
        lp.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        lp.setPen(QPen(Qt.GlobalColor.transparent, sw * 1.95, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        lp.drawPath(mask_arc)
        lp.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        lp.setPen(QPen(ribbon, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        lp.drawPath(over_arc)
        lp.end()
        painter.drawImage(0, 0, layer)
    else:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(ribbon, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(full)
        painter.setPen(QPen(mask_fill, sw * 1.95, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        painter.drawPath(mask_arc)
        painter.setPen(QPen(ribbon, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(over_arc)

    tip_y = cy - scale * 0.235
    arrow = QPainterPath()
    arrow.moveTo(cx, tip_y)
    arrow.lineTo(cx - scale * 0.092, tip_y + scale * 0.155)
    arrow.lineTo(cx, tip_y + scale * 0.118)
    arrow.lineTo(cx + scale * 0.092, tip_y + scale * 0.155)
    arrow.closeSubpath()
    painter.setPen(QPen(chevron, max(1.0, scale * 0.012), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(chevron)
    painter.drawPath(arrow)


def make_tray_icon(state: MoverState) -> QIcon:
    """Render the InfMouse logo with a state-coded tile background for taskbar and tray."""
    top_hex, bot_hex, border_hex, ribbon_hex, chev_hex = STATE_ICON_PALETTES[state]
    icon = QIcon()
    for size in (32, 64):
        img = QImage(size, size, QImage.Format.Format_RGBA8888)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        cx = cy = size / 2.0
        half = size * 0.455
        sq = _squircle_path(cx, cy, half)
        grad = QLinearGradient(cx, cy - half, cx, cy + half)
        grad.setColorAt(0.0, QColor(top_hex))
        grad.setColorAt(1.0, QColor(bot_hex))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawPath(sq)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(border_hex), max(1.2, size * 0.02)))
        p.drawPath(sq)

        _draw_woven_infinity_and_chevron(
            p, cx, cy, float(size), QColor(ribbon_hex), QColor(chev_hex), mask_fill=None
        )
        p.end()
        icon.addPixmap(QPixmap.fromImage(img))
    return icon


class GlobalHotkeyFilter(QAbstractNativeEventFilter):
    """Forwards Win32 WM_HOTKEY and WM_WTSSESSION_CHANGE events to callbacks."""

    def __init__(self, on_hotkey, on_session_change=None, hwnd: int | None = None) -> None:
        super().__init__()
        self._on_hotkey = on_hotkey
        self._on_session_change = on_session_change
        self._hwnd = hwnd

    def nativeEventFilter(self, eventType, message):  # noqa: N802 (Qt override)
        if eventType == b"windows_generic_MSG" and message is not None:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                self._on_hotkey()
                return True, 0
            if (
                msg.message == WM_WTSSESSION_CHANGE
                and self._on_session_change is not None
                and (self._hwnd is None or (msg.hWnd or 0) == self._hwnd)
            ):
                if msg.wParam == WTS_SESSION_LOCK:
                    self._on_session_change(True)
                elif msg.wParam == WTS_SESSION_UNLOCK:
                    self._on_session_change(False)
        return False, 0


class StepperSpin(QFrame):
    """Compact pill stepper wrapping a buttonless QSpinBox."""

    def __init__(self, minimum: int, maximum: int, value: int, suffix: str) -> None:
        super().__init__()
        self.setObjectName("stepperBox")
        self.setFixedHeight(30)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(0)

        self._minus = QPushButton("−")
        self._minus.setObjectName("stepperBtn")
        self._minus.setCursor(Qt.CursorShape.PointingHandCursor)
        self._minus.setAutoRepeat(True)
        self._minus.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._spin = QSpinBox()
        self._spin.setObjectName("stepperInput")
        self._spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._spin.setRange(minimum, maximum)
        self._spin.setValue(value)
        self._spin.setSuffix(suffix)
        self._spin.setKeyboardTracking(False)
        self.valueChanged = self._spin.valueChanged

        self._plus = QPushButton("+")
        self._plus.setObjectName("stepperBtn")
        self._plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self._plus.setAutoRepeat(True)
        self._plus.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._minus.clicked.connect(self._spin.stepDown)
        self._plus.clicked.connect(self._spin.stepUp)

        layout.addWidget(self._minus)
        layout.addWidget(self._spin, 1)
        layout.addWidget(self._plus)

    def value(self) -> int:
        return self._spin.value()

    def setValue(self, val: int) -> None:  # noqa: N802 (Qt naming parity)
        self._spin.setValue(val)


class MouseHeroButton(QPushButton):
    """Playful interactive mouse orb: shows state, idle ring, and toggles pause on click."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(148, 148)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFlat(True)

        self._state = MoverState.WATCHING
        self._idle_ratio = 0.0
        self._still_mode = True
        self._bounce = 0.0
        self._hovered = False
        self._trail: deque[tuple[float, float]] = deque(maxlen=20)

        self._bounce_timer = QTimer(self)
        self._bounce_timer.setInterval(25)
        self._bounce_timer.timeout.connect(self._tick_bounce)

    def set_status(self, state: MoverState, idle_ratio: float, still_mode: bool) -> None:
        clamped_ratio = max(0.0, min(1.0, idle_ratio))
        had_trail = bool(self._trail) and (state != MoverState.ACTIVE or still_mode)
        if had_trail:
            self._trail.clear()
        if (
            self._state == state
            and abs(self._idle_ratio - clamped_ratio) < 1e-4
            and self._still_mode == still_mode
            and not had_trail
        ):
            return
        self._state = state
        self._idle_ratio = clamped_ratio
        self._still_mode = still_mode
        self.update()

    def trigger_ping_bounce(self) -> None:
        self._bounce = 1.0
        if not self._bounce_timer.isActive():
            self._bounce_timer.start()
        self.update()

    def push_offset(self, dx: float, dy: float, max_drift: float = 45.0) -> None:
        nx = max(-1.0, min(1.0, dx / max(1.0, max_drift)))
        ny = max(-1.0, min(1.0, dy / max(1.0, max_drift)))
        self._trail.append((nx, ny))
        self.update()

    def _tick_bounce(self) -> None:
        self._bounce = max(0.0, self._bounce - 0.1)
        if self._bounce <= 0.0:
            self._bounce_timer.stop()
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802 (Qt override)
        self._hovered = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802 (Qt override)
        self._hovered = False
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt override)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        cx, cy = self.width() / 2.0, self.height() / 2.0
        accent = QColor(STATE_COLORS[self._state])
        ring_r = 62.0 + self._bounce * 3.0

        # Subtle outer halo on active state or ping bounce.
        if self._state == MoverState.ACTIVE:
            halo = QColor(accent)
            halo.setAlpha(round(26 + self._bounce * 40))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(QPointF(cx, cy), ring_r + 7, ring_r + 7)

        # Progress / status ring.
        ring_rect = QRectF(cx - ring_r, cy - ring_r, ring_r * 2, ring_r * 2)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#222633"), 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawEllipse(ring_rect)

        if self._state == MoverState.WATCHING and self._idle_ratio > 0.0:
            painter.setPen(QPen(accent, 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(ring_rect, 90 * 16, round(-self._idle_ratio * 360 * 16))
        elif self._state == MoverState.ACTIVE:
            painter.setPen(QPen(accent, 4.5))
            painter.drawEllipse(ring_rect)

        # Tactile inner button disc.
        disc_r = 49.0 - (1.5 if self.isDown() else 0.0)
        fill = QColor("#252938" if self._hovered else "#1d202b")
        painter.setPen(QPen(QColor("#2d3242"), 1.2))
        painter.setBrush(fill)
        painter.drawEllipse(QPointF(cx, cy), disc_r, disc_r)

        # Optional subtle motion trail inside the disc when Gentle Move is active.
        if self._state == MoverState.ACTIVE and not self._still_mode and len(self._trail) >= 2:
            pts = [QPointF(cx + nx * 30, cy + ny * 30) for nx, ny in self._trail]
            for i in range(len(pts) - 1):
                c = QColor(accent)
                c.setAlpha(round(40 + 130 * ((i + 1) / len(pts))))
                painter.setPen(QPen(c, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(pts[i], pts[i + 1])

        self._draw_infinity_emblem(painter, cx, cy - self._bounce * 3.0, accent, fill)
        painter.end()

    def _draw_infinity_emblem(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        accent: QColor,
        disc_fill: QColor,
    ) -> None:
        ribbon = QColor("#f1f5f9") if self._state != MoverState.PAUSED else QColor("#64748b")
        chevron_color = accent if self._state != MoverState.PAUSED else QColor("#475569")
        _draw_woven_infinity_and_chevron(painter, cx, cy, 98.0, ribbon, chevron_color, mask_fill=disc_fill)


class InfMouseWindow(QWidget):
    """Playful, low-clutter keep-awake window backed by a system tray icon."""

    def __init__(
        self,
        settings: QSettings | None = None,
        startup_subkey: str = RUN_KEY_PATH,
    ) -> None:
        super().__init__()
        self.setObjectName("rootWindow")
        self.setWindowTitle("InfMouse")
        self.setFixedWidth(316)

        self._settings = settings if settings is not None else QSettings("InfMouse", "InfMouse")
        self._startup_subkey = startup_subkey
        self._rng = random.Random()
        self._tracker = IdleStateTracker()
        self._quitting = False
        self._tray_notified = False
        self._pending_path: list[tuple[int, int]] = []
        self._expected_step_pos: tuple[int, int] | None = None
        self._last_icon_state: MoverState | None = None
        self._awake_flag = False
        self._input_blocked = False
        self._session_locked = False
        self._resume_on_unlock: MoverState | None = None
        self._still_mode = True
        self._hotkey_idx = 0
        self._hotkey_registered = False

        self._build_ui()
        self._load_settings()
        self._idle_spin.valueChanged.connect(self._save_settings)
        self._interval_spin.valueChanged.connect(self._save_settings)
        self._radius_spin.valueChanged.connect(self._save_settings)
        self._build_tray()
        self._init_autostart()
        self._setup_timers()

        self._hwnd = int(self.winId())
        self._register_initial_hotkey()
        register_session_notification(self._hwnd)
        self._refresh_ui(idle_ms=0)

    def _build_ui(self) -> None:
        apply_dark_palette(QApplication.instance())
        self.setStyleSheet(APP_STYLESHEET)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(14)

        # Quiet top bar
        top_bar = QHBoxLayout()
        top_bar.setSpacing(6)
        top_bar.addStretch(1)

        hide_btn = QPushButton("Tray")
        hide_btn.setObjectName("topPill")
        hide_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        hide_btn.setToolTip("Minimize to system tray")
        hide_btn.clicked.connect(self.hide)
        top_bar.addWidget(hide_btn)

        quit_btn = QPushButton("Quit")
        quit_btn.setObjectName("quitPill")
        quit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        quit_btn.clicked.connect(self.quit_app)
        top_bar.addWidget(quit_btn)
        root.addLayout(top_bar)

        # Playful interactive hero centerpiece
        hero_box = QVBoxLayout()
        hero_box.setSpacing(8)
        hero_box.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._hero_btn = MouseHeroButton()
        self._hero_btn.clicked.connect(self.toggle_pause)
        hero_box.addWidget(self._hero_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self._hero_title = QLabel("Watching")
        self._hero_title.setObjectName("heroTitle")
        self._hero_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_box.addWidget(self._hero_title)

        self._hero_sub = QLabel("Tap orb to pause")
        self._hero_sub.setObjectName("heroSub")
        self._hero_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_box.addWidget(self._hero_sub)
        root.addLayout(hero_box)

        # Clean 2-pill mode toggles (motion style + trigger mode)
        self._still_btn, self._move_btn, mode_frame = self._make_seg_pair(
            "Keep Still",
            "Gentle Move",
            lambda: self._set_mode(True),
            lambda: self._set_mode(False),
        )
        root.addWidget(mode_frame)

        self._auto_btn, self._manual_btn, trigger_frame = self._make_seg_pair(
            "Auto",
            "Manual",
            lambda: self._set_trigger_mode(False),
            lambda: self._set_trigger_mode(True),
        )
        root.addWidget(trigger_frame)

        # Optional collapsible timing drawer (hidden by default to stay uncluttered)
        self._tune_card = QFrame()
        self._tune_card.setObjectName("tuneCard")
        tune_root = QVBoxLayout(self._tune_card)
        tune_root.setContentsMargins(10, 10, 10, 10)
        tune_root.setSpacing(10)

        tune_layout = QHBoxLayout()
        tune_layout.setSpacing(10)

        col_wait = QVBoxLayout()
        col_wait.setSpacing(4)
        lbl_wait = QLabel("Idle wait")
        lbl_wait.setObjectName("tuneLabel")
        self._idle_spin = StepperSpin(3, 600, 15, " s")
        col_wait.addWidget(lbl_wait)
        col_wait.addWidget(self._idle_spin)

        col_int = QVBoxLayout()
        col_int.setSpacing(4)
        lbl_int = QLabel("Interval")
        lbl_int.setObjectName("tuneLabel")
        self._interval_spin = StepperSpin(2, 300, 8, " s")
        col_int.addWidget(lbl_int)
        col_int.addWidget(self._interval_spin)

        tune_layout.addLayout(col_wait, 1)
        tune_layout.addLayout(col_int, 1)
        tune_root.addLayout(tune_layout)

        radius_row = QHBoxLayout()
        radius_row.setSpacing(10)
        lbl_radius = QLabel("Circle radius")
        lbl_radius.setObjectName("tuneLabel")
        self._radius_spin = StepperSpin(8, 150, 28, " px")
        self._radius_spin.setFixedWidth(122)
        radius_row.addWidget(lbl_radius, 1)
        radius_row.addWidget(self._radius_spin)
        tune_root.addLayout(radius_row)

        self._startup_chk = QCheckBox("Start with Windows")
        self._startup_chk.setObjectName("tuneCheck")
        self._startup_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self._startup_chk.clicked.connect(self._set_autostart)
        tune_root.addWidget(self._startup_chk)

        self._tune_card.hide()
        root.addWidget(self._tune_card)

        # Quiet footer: clickable hotkey badge + Tune toggle
        footer = QHBoxLayout()
        footer.setSpacing(6)
        self._hotkey_btn = QPushButton("Ctrl + Alt + M")
        self._hotkey_btn.setObjectName("footerChip")
        self._hotkey_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hotkey_btn.setToolTip("Global pause/resume hotkey (click to switch)")
        self._hotkey_btn.clicked.connect(self._cycle_hotkey)
        footer.addWidget(self._hotkey_btn)

        footer.addStretch(1)

        self._tune_btn = QPushButton("Tune ▾")
        self._tune_btn.setObjectName("tuneBtn")
        self._tune_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tune_btn.clicked.connect(self._toggle_tune)
        footer.addWidget(self._tune_btn)
        root.addLayout(footer)

    def _build_tray(self) -> None:
        self._tray = QSystemTrayIcon(self)
        self._tray.activated.connect(self._on_tray_activated)

        menu = QMenu(self)
        self._tray_status_action = QAction("Status: Watching", self)
        self._tray_status_action.setEnabled(False)
        menu.addAction(self._tray_status_action)
        menu.addSeparator()

        self._tray_toggle_action = QAction("Pause", self)
        self._tray_toggle_action.triggered.connect(self.toggle_pause)
        menu.addAction(self._tray_toggle_action)

        show_action = QAction("Show Window", self)
        show_action.triggered.connect(self._show_window)
        menu.addAction(show_action)

        self._tray_autostart_action = QAction("Start with Windows", self)
        self._tray_autostart_action.setCheckable(True)
        self._tray_autostart_action.triggered.connect(self._set_autostart)
        menu.addAction(self._tray_autostart_action)

        self._tray_manual_action = QAction("Manual Trigger", self)
        self._tray_manual_action.setCheckable(True)
        self._tray_manual_action.triggered.connect(self._set_trigger_mode)
        menu.addAction(self._tray_manual_action)

        menu.addSeparator()
        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self.quit_app)
        menu.addAction(quit_action)

        self._tray.setContextMenu(menu)
        self._tray.show()

    def _setup_timers(self) -> None:
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(250)
        self._poll_timer.timeout.connect(self._on_poll)
        self._poll_timer.start()

        self._step_timer = QTimer(self)
        self._step_timer.setInterval(16)
        self._step_timer.timeout.connect(self._on_step)

    def _make_seg_pair(self, left_text: str, right_text: str, on_left, on_right):
        frame = QFrame()
        frame.setObjectName("modeSeg")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(4)
        buttons = []
        for label, handler in ((left_text, on_left), (right_text, on_right)):
            btn = QPushButton(label)
            btn.setObjectName("segBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(handler)
            layout.addWidget(btn, 1)
            buttons.append(btn)
        return buttons[0], buttons[1], frame

    def _load_settings(self) -> None:
        self._still_mode = self._settings.value("still_mode", True, type=bool)
        manual_mode = self._settings.value("manual_mode", False, type=bool)
        self._tracker.set_manual_mode(manual_mode)
        if manual_mode:
            self._still_mode = True
        idle_wait = self._settings.value("idle_wait", 15, type=int)
        interval = self._settings.value("interval", 8, type=int)
        circle_radius = self._settings.value("circle_radius", 28, type=int)
        hotkey_idx = self._settings.value("hotkey_idx", 0, type=int)
        self._idle_spin.setValue(max(3, min(600, idle_wait)))
        self._interval_spin.setValue(max(2, min(300, interval)))
        self._radius_spin.setValue(max(8, min(150, circle_radius)))
        self._hotkey_idx = hotkey_idx if 0 <= hotkey_idx < len(HOTKEY_PRESETS) else 0

    def _save_settings(self) -> None:
        self._settings.setValue("still_mode", self._still_mode)
        self._settings.setValue("manual_mode", self._tracker.manual_mode)
        self._settings.setValue("idle_wait", self._idle_spin.value())
        self._settings.setValue("interval", self._interval_spin.value())
        self._settings.setValue("circle_radius", self._radius_spin.value())
        self._settings.setValue("hotkey_idx", self._hotkey_idx)

    def _init_autostart(self) -> None:
        cmd = get_startup_command(__file__)
        if getattr(sys, "frozen", False):
            if not self._settings.contains("autostart_initialized"):
                set_autostart_enabled(True, command=cmd, subkey=self._startup_subkey)
                self._settings.setValue("autostart_initialized", True)
            elif is_autostart_enabled(subkey=self._startup_subkey):
                set_autostart_enabled(True, command=cmd, subkey=self._startup_subkey)
        self._sync_autostart_ui()

    def _sync_autostart_ui(self) -> None:
        enabled = is_autostart_enabled(subkey=self._startup_subkey)
        self._startup_chk.setChecked(enabled)
        self._tray_autostart_action.setChecked(enabled)

    def _set_autostart(self, enabled: bool) -> None:
        set_autostart_enabled(
            enabled,
            command=get_startup_command(__file__),
            subkey=self._startup_subkey,
        )
        self._settings.setValue("autostart_initialized", True)
        self._sync_autostart_ui()

    def _current_hotkey_label(self) -> str:
        return HOTKEY_PRESETS[self._hotkey_idx][0] if self._hotkey_registered else "No hotkey"

    def _register_initial_hotkey(self) -> None:
        order = [self._hotkey_idx] + [i for i in range(len(HOTKEY_PRESETS)) if i != self._hotkey_idx]
        for idx in order:
            _, mods, vk = HOTKEY_PRESETS[idx]
            if register_hotkey(self._hwnd, HOTKEY_ID, mods, vk):
                self._hotkey_idx = idx
                self._hotkey_registered = True
                return
        self._hotkey_registered = False

    def _cycle_hotkey(self) -> None:
        unregister_hotkey(self._hwnd, HOTKEY_ID)
        self._hotkey_registered = False
        for step in range(1, len(HOTKEY_PRESETS) + 1):
            idx = (self._hotkey_idx + step) % len(HOTKEY_PRESETS)
            _, mods, vk = HOTKEY_PRESETS[idx]
            if register_hotkey(self._hwnd, HOTKEY_ID, mods, vk):
                self._hotkey_idx = idx
                self._hotkey_registered = True
                self._save_settings()
                break
        self._refresh_ui(idle_ms=get_idle_info()[0])

    def _toggle_tune(self) -> None:
        visible = not self._tune_card.isVisible()
        self._tune_card.setVisible(visible)
        self._tune_btn.setText("Tune ▴" if visible else "Tune ▾")
        self.adjustSize()

    def _set_mode(self, still: bool) -> None:
        if self._tracker.manual_mode and not still:
            return
        self._still_mode = still
        if still:
            self._abort_motion()
        self._save_settings()
        self._refresh_ui(idle_ms=get_idle_info()[0])

    def _set_trigger_mode(self, manual: bool) -> None:
        if manual:
            self._still_mode = True
            self._abort_motion()
        new_state = self._tracker.set_manual_mode(manual)
        if new_state != MoverState.ACTIVE:
            self._abort_motion()
            self._sync_keep_awake(False)
            self._input_blocked = False
        self._save_settings()
        self._refresh_ui(idle_ms=get_idle_info()[0])

    def _is_still_mode(self) -> bool:
        return self._still_mode

    def _sync_keep_awake(self, active: bool) -> None:
        if active != self._awake_flag:
            set_keep_awake(active)
            self._awake_flag = active

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            if self.isVisible():
                self.hide()
            else:
                self._show_window()

    def _show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def toggle_pause(self) -> None:
        if self._session_locked:
            return
        now_ms = int(time.monotonic() * 1000)
        _, input_tick = get_idle_info()
        new_state = self._tracker.toggle_pause(
            now_ms=now_ms,
            cursor_pos=get_cursor_pos(),
            input_tick=input_tick,
        )
        self._input_blocked = False
        if new_state == MoverState.PAUSED:
            self._abort_motion()
            self._sync_keep_awake(False)
            self._refresh_ui(idle_ms=get_idle_info()[0])
        elif new_state == MoverState.ACTIVE:
            self._on_poll()
        else:
            self._refresh_ui(idle_ms=get_idle_info()[0])

    def on_session_lock_changed(self, locked: bool) -> None:
        """Stop keep-awake when Windows locks and restore previous state on unlock."""
        if locked:
            if self._session_locked:
                return
            self._session_locked = True
            self._resume_on_unlock = self._tracker.state
            self._abort_motion()
            self._sync_keep_awake(False)
            self._input_blocked = False
            self._tracker.state = MoverState.PAUSED
            self._tracker.anchor = None
            self._refresh_ui(idle_ms=0)
            return

        if not self._session_locked:
            return
        self._session_locked = False
        prev = self._resume_on_unlock
        self._resume_on_unlock = None
        if prev in (MoverState.WATCHING, MoverState.ACTIVE):
            if self._tracker.manual_mode:
                if prev == MoverState.ACTIVE:
                    now_ms = int(time.monotonic() * 1000)
                    _, input_tick = get_idle_info()
                    self._tracker._activate(now_ms, get_cursor_pos(), input_tick)
                    self._on_poll()
                    return
            else:
                self._tracker.state = MoverState.WATCHING
                self._tracker.anchor = None
        self._refresh_ui(idle_ms=get_idle_info()[0])

    def _abort_motion(self) -> None:
        self._step_timer.stop()
        self._pending_path.clear()
        self._expected_step_pos = None

    def _on_poll(self) -> None:
        if self._step_timer.isActive() or self._session_locked:
            return

        now_ms = int(time.monotonic() * 1000)
        idle_ms, input_tick = get_idle_info()
        cursor_pos = get_cursor_pos()

        should_move = self._tracker.evaluate(
            now_ms=now_ms,
            idle_ms=idle_ms,
            input_tick=input_tick,
            cursor_pos=cursor_pos,
            idle_threshold_s=float(self._idle_spin.value()),
        )
        if self._tracker.state != MoverState.ACTIVE:
            self._input_blocked = False
        self._sync_keep_awake(self._tracker.state == MoverState.ACTIVE)

        if should_move and self._tracker.anchor is not None:
            if self._still_mode:
                if send_zero_move():
                    self._input_blocked = False
                    _, after_tick = get_idle_info()
                    self._tracker.note_self_move_finished(
                        now_ms=now_ms,
                        cursor_pos=get_cursor_pos(),
                        input_tick=after_tick,
                        base_interval_s=float(self._interval_spin.value()),
                        rng=self._rng,
                    )
                    self._hero_btn.trigger_ping_bounce()
                    idle_ms = 0
                else:
                    self._input_blocked = True
                    self._tracker.next_move_at_ms = now_ms + 2000
            else:
                bounds = get_monitor_bounds_at(cursor_pos[0], cursor_pos[1])
                steps = self._rng.randint(24, 34)
                self._pending_path = generate_circle_path(
                    cursor_pos,
                    radius=self._radius_spin.value(),
                    bounds=bounds,
                    steps=steps,
                    rng=self._rng,
                )
                self._expected_step_pos = cursor_pos
                self._step_timer.start()

        self._refresh_ui(idle_ms=idle_ms)

    def _on_step(self) -> None:
        if self._tracker.state != MoverState.ACTIVE or not self._pending_path:
            self._abort_motion()
            return

        cur = get_cursor_pos()
        if self._expected_step_pos is not None:
            if abs(cur[0] - self._expected_step_pos[0]) > 8 or abs(cur[1] - self._expected_step_pos[1]) > 8:
                self._abort_motion()
                if self._tracker.manual_mode:
                    self._tracker.anchor = cur
                    self._tracker.last_known_pos = cur
                    self._tracker.next_move_at_ms = int(time.monotonic() * 1000) + 2000
                else:
                    self._tracker.cancel_active_to_watching()
                self._refresh_ui(idle_ms=get_idle_info()[0])
                return

        next_pt = self._pending_path.pop(0)
        if not move_mouse_to(next_pt[0], next_pt[1]):
            self._abort_motion()
            self._input_blocked = True
            self._tracker.next_move_at_ms = int(time.monotonic() * 1000) + 2000
            self._refresh_ui(idle_ms=get_idle_info()[0])
            return
        self._input_blocked = False
        self._expected_step_pos = next_pt
        if self._tracker.anchor is not None:
            self._hero_btn.push_offset(
                next_pt[0] - self._tracker.anchor[0],
                next_pt[1] - self._tracker.anchor[1],
                max_drift=float(max(10, self._radius_spin.value() * 2)),
            )

        if not self._pending_path:
            self._step_timer.stop()
            self._expected_step_pos = None
            now_ms = int(time.monotonic() * 1000)
            _, input_tick = get_idle_info()
            self._tracker.note_self_move_finished(
                now_ms=now_ms,
                cursor_pos=get_cursor_pos(),
                input_tick=input_tick,
                base_interval_s=float(self._interval_spin.value()),
                rng=self._rng,
            )
            self._hero_btn.trigger_ping_bounce()
            self._refresh_ui(idle_ms=0)

    def _refresh_ui(self, idle_ms: int) -> None:
        state = self._tracker.state
        hotkey = self._current_hotkey_label()
        wait_s = self._idle_spin.value()
        moves = self._tracker.moves_done
        unit = ("ping" if moves == 1 else "pings") if self._still_mode else ("move" if moves == 1 else "moves")

        if self._session_locked:
            idle_ratio = 0.0
            self._hero_title.setText("Session locked")
            self._hero_sub.setText("Stopped until you unlock")
            tray_state = "Locked"
            toggle_text = "Locked"
        elif state == MoverState.ACTIVE:
            idle_ratio = 1.0
            self._hero_title.setText("Keeping PC awake")
            mode_suffix = " (Manual)" if self._tracker.manual_mode else ""
            if self._input_blocked:
                self._hero_sub.setText("OS blocked input · retrying")
                tray_state = "Active (OS blocked)"
            elif self._step_timer.isActive():
                self._hero_sub.setText(f"Gliding gently · {moves} {unit}")
                tray_state = f"Active{mode_suffix}"
            else:
                rem_s = max(0, (self._tracker.next_move_at_ms - int(time.monotonic() * 1000) + 999) // 1000)
                self._hero_sub.setText(f"{moves} {unit} · next in {rem_s}s")
                tray_state = f"Active{mode_suffix}"
            toggle_text = "Stop" if self._tracker.manual_mode else "Pause"
        elif state == MoverState.WATCHING:
            idle_ratio = min(1.0, idle_ms / max(1, wait_s * 1000))
            rem_wait = max(0, wait_s - idle_ms // 1000)
            self._hero_title.setText("Watching for idle")
            self._hero_sub.setText(f"Starts in {rem_wait}s · tap orb to pause")
            tray_state = "Watching"
            toggle_text = "Pause"
        elif self._tracker.manual_mode:
            idle_ratio = 0.0
            self._hero_title.setText("Manual standby")
            self._hero_sub.setText("Tap orb or press hotkey to start")
            tray_state = "Manual standby"
            toggle_text = "Start"
        else:
            idle_ratio = 0.0
            self._hero_title.setText("Sleeping")
            self._hero_sub.setText("Tap orb or press hotkey to wake")
            tray_state = "Paused"
            toggle_text = "Resume"

        self._hero_btn.set_status(state, idle_ratio, self._still_mode)

        # Re-polish segmented buttons when active property changes.
        manual = self._tracker.manual_mode
        for btn, active in (
            (self._still_btn, self._still_mode),
            (self._move_btn, not self._still_mode),
            (self._auto_btn, not manual),
            (self._manual_btn, manual),
        ):
            if btn.property("active") != active:
                btn.setProperty("active", active)
                btn.style().unpolish(btn)
                btn.style().polish(btn)

        self._idle_spin.setEnabled(not manual)
        self._move_btn.setEnabled(not manual)
        self._move_btn.setToolTip("Gentle Move is only available in Auto mode" if manual else "")
        self._radius_spin.setEnabled(not self._still_mode and not manual)
        self._tray_manual_action.setChecked(manual)
        self._hotkey_btn.setText(hotkey)
        self._hotkey_btn.setToolTip(
            "Global pause/resume hotkey (click to switch)"
            if self._hotkey_registered
            else "No global hotkey available (click to retry)"
        )
        self._tray_toggle_action.setEnabled(not self._session_locked)
        self._tray_toggle_action.setText(f"{toggle_text} ({hotkey})" if self._hotkey_registered else toggle_text)
        self._tray_status_action.setText(f"Status: {tray_state}")
        self._tray.setToolTip(
            f"InfMouse — {tray_state} [{hotkey}]" if self._hotkey_registered else f"InfMouse — {tray_state}"
        )

        if state != self._last_icon_state:
            icon = make_tray_icon(state)
            self._tray.setIcon(icon)
            self.setWindowIcon(icon)
            self._last_icon_state = state

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if self._quitting:
            event.accept()
            return
        event.ignore()
        self.hide()
        if not self._tray_notified:
            self._tray_notified = True
            hint = (
                f"Press {self._current_hotkey_label()} anytime to pause or resume."
                if self._hotkey_registered
                else "Click the tray icon anytime to show or pause."
            )
            self._tray.showMessage(
                "InfMouse is running in the tray",
                hint,
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )

    def quit_app(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self._abort_motion()
        self._poll_timer.stop()
        self._sync_keep_awake(False)
        unregister_hotkey(self._hwnd, HOTKEY_ID)
        unregister_session_notification(self._hwnd)
        self._tray.hide()
        QApplication.quit()


def _handle_instance_ping(server: QLocalServer, on_show) -> None:
    while server.hasPendingConnections():
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.close()
    on_show()


def _acquire_single_instance(on_show, server_name: str = SINGLE_INSTANCE_KEY) -> QLocalServer | None:
    sock = QLocalSocket()
    sock.connectToServer(server_name)
    if sock.waitForConnected(150):
        sock.write(b"show")
        sock.waitForBytesWritten(150)
        sock.disconnectFromServer()
        return None
    QLocalServer.removeServer(server_name)
    server = QLocalServer()
    if server.listen(server_name):
        server.newConnection.connect(lambda: _handle_instance_ping(server, on_show))
    return server


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)

    holder: list[InfMouseWindow] = []
    server = _acquire_single_instance(lambda: holder[0]._show_window() if holder else None)
    if server is None:
        return 0

    window = InfMouseWindow()
    holder.append(window)

    hotkey_filter = GlobalHotkeyFilter(
        window.toggle_pause,
        on_session_change=window.on_session_lock_changed,
        hwnd=window._hwnd,
    )
    app.installNativeEventFilter(hotkey_filter)
    app.aboutToQuit.connect(lambda: (server.close(), window.quit_app()))

    if "--minimized" not in sys.argv[1:] and "--tray" not in sys.argv[1:]:
        window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

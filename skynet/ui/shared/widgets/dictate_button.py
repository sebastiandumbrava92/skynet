"""Composer dictation action button with explicit visual states."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QPushButton

from skynet.ui.shared.theme import color, icon_pixmap

DICTATE_STATE_IDLE = "idle"
DICTATE_STATE_STARTING = "starting"
DICTATE_STATE_LISTENING = "listening"
DICTATE_STATE_FINALIZING = "finalizing"

DICTATE_STATES = (
    DICTATE_STATE_IDLE,
    DICTATE_STATE_STARTING,
    DICTATE_STATE_LISTENING,
    DICTATE_STATE_FINALIZING,
)

DICTATE_STATE_TOOLTIPS = {
    DICTATE_STATE_IDLE: "Dictate · Ctrl+Shift+M",
    DICTATE_STATE_STARTING: "Starting microphone…",
    DICTATE_STATE_LISTENING: "Stop dictation · Ctrl+Shift+M",
    DICTATE_STATE_FINALIZING: "Finishing dictation…",
}

DICTATE_STATE_ACCESSIBLE_NAMES = {
    DICTATE_STATE_IDLE: "Dictate",
    DICTATE_STATE_STARTING: "Starting microphone",
    DICTATE_STATE_LISTENING: "Stop dictation",
    DICTATE_STATE_FINALIZING: "Finishing dictation",
}

_ANIMATED_STATES = (DICTATE_STATE_STARTING, DICTATE_STATE_FINALIZING)


class DictateButton(QPushButton):
    """Fixed-size dictate control whose glyph reflects the speech state.

    Idle uses the standard microphone glyph. Listening swaps to a stop square
    with the danger surface tokens; Starting and Finalizing show a quiet arc
    spinner that respects the application's motion policy.
    """

    def __init__(self, parent=None, *, icon_size=14, motion=None):
        super().__init__(parent)
        self._icon_size = max(10, int(icon_size))
        self._motion = motion
        self._state = DICTATE_STATE_IDLE
        self._phase = 0
        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._advance)
        self.setObjectName("dictateButton")
        self.setCheckable(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._apply_state(repolish=False)

    @property
    def state(self) -> str:
        return self._state

    def set_state(self, state) -> None:
        normalized = str(state or DICTATE_STATE_IDLE)
        if normalized not in DICTATE_STATES:
            normalized = DICTATE_STATE_IDLE
        if normalized != self._state:
            self._state = normalized
            self._phase = 0
        self._apply_state()

    def set_icon_size(self, size) -> None:
        size = max(10, int(size))
        if size != self._icon_size:
            self._icon_size = size
            self.update()

    def set_motion(self, motion) -> None:
        self._motion = motion
        self._sync_timer()
        self.update()

    def refresh_theme(self) -> None:
        self.update()

    def _apply_state(self, *, repolish=True) -> None:
        self.setProperty("dictateState", self._state)
        self.setEnabled(self._state != DICTATE_STATE_FINALIZING)
        self.setToolTip(DICTATE_STATE_TOOLTIPS[self._state])
        self.setAccessibleName(DICTATE_STATE_ACCESSIBLE_NAMES[self._state])
        if repolish:
            style = self.style()
            if style is not None:
                style.unpolish(self)
                style.polish(self)
        self._sync_timer()
        self.update()

    def _motion_enabled(self) -> bool:
        if self._motion is not None:
            resolved = getattr(self._motion, "resolved", None)
            return bool(getattr(resolved, "interface_enabled", True))
        app = QApplication.instance()
        if app is None:
            return True
        return not bool(app.property("skynet_reduced_motion"))

    def _sync_timer(self) -> None:
        should_run = (
            self._state in _ANIMATED_STATES
            and self.isVisible()
            and self._motion_enabled()
        )
        if should_run:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def _advance(self) -> None:
        if not self._motion_enabled() or not self.isVisible():
            self._timer.stop()
            self.update()
            return
        self._phase = (self._phase + 30) % 360
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._state in _ANIMATED_STATES:
            size = max(
                10,
                min(
                    round(self._icon_size * 0.86),
                    self.width() - 8,
                    self.height() - 8,
                ),
            )
            rect = QRectF(
                (self.width() - size) / 2.0,
                (self.height() - size) / 2.0,
                size,
                size,
            )
            tint = color(
                "accent_alt"
                if self._state == DICTATE_STATE_STARTING
                else "danger"
            )
            pen = QPen(QColor(tint), 1.5)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawArc(rect, -self._phase * 16, 265 * 16)
            painter.end()
            return
        if self._state == DICTATE_STATE_LISTENING:
            pressed = self.isEnabled() and self.underMouse()
            tint = color("accent_text" if pressed else "danger")
            size = max(8.0, self._icon_size * 0.58)
            rect = QRectF(
                (self.width() - size) / 2.0,
                (self.height() - size) / 2.0,
                size,
                size,
            )
            radius = max(2.0, size * 0.24)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tint))
            painter.drawRoundedRect(rect, radius, radius)
            painter.end()
            return
        tint = color("text_muted" if self.isEnabled() else "text_disabled")
        pixmap = icon_pixmap(
            "mic", self._icon_size, tint, self.devicePixelRatioF())
        x = (self.width() - self._icon_size) // 2
        y = (self.height() - self._icon_size) // 2
        painter.drawPixmap(x, y, pixmap)
        painter.end()

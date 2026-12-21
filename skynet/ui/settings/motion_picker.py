"""Visual, previewable picker for chat response motion."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.settings import (
    DEFAULT_HIGHLIGHT,
    HIGHLIGHT_CHOICES,
    HIGHLIGHT_DESCRIPTIONS,
    normalize_highlight,
)
from skynet.ui.settings.motion_card_text import _MotionCardText
from skynet.ui.shared.motion import DEFAULT_MOTION_ID, MOTION_SPECS
from skynet.ui.shared.theme import color
from skynet.ui.shared.widgets.components import label

MOTION_NONE_VALUE = "off"
ESSENTIAL_MOTION_IDS = (
    "fade", "rise", "slide", "pop", "wipe", "type",
    "decode", "ripple",
)
ALL_MOTION_IDS = ESSENTIAL_MOTION_IDS + ("snap", "glitch", "vortex")


class MotionOptionCard(QPushButton):
    """A selectable motion card with a live hover preview trigger."""

    preview_requested = Signal(str, bool)
    preview_cancelled = Signal(str)

    def __init__(self, value, title, description, *, cost="medium",
                 parent=None):
        super().__init__(parent)
        self.value = str(value)
        self.title = str(title)
        self.description = str(description)
        self.cost = str(cost)
        self.setObjectName("motionOption")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumHeight(72)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(f"{self.title}: {self.description}")
        self.setToolTip(
            f"{self.title} — {self.description} · {self.cost} cost")
        self._text_view = _MotionCardText(self)
        self._text_view.setGeometry(self.rect())

    def start_preview(self, kind, *, loop=True, intensity=1.0, extreme=False,
                      color=None, glyph_effect="none", glyph_color=None,
                      enter_ms=None, stagger_ms=None, bulk_span_ms=None):
        self._text_view.start_generation(
            kind, loop=loop, intensity=intensity, extreme=extreme,
            color=color, glyph_effect=glyph_effect,
            glyph_color=glyph_color, enter_ms=enter_ms,
            stagger_ms=stagger_ms, bulk_span_ms=bulk_span_ms)

    def start_highlight(self, highlight, *, loop=True, intensity=1.0,
                        extreme=False, color=None, glyph_effect="none",
                        glyph_color=None, motion_kind="fade", enter_ms=None,
                        stagger_ms=None, bulk_span_ms=None, strength=1.0):
        self._text_view.start_highlight(
            highlight, loop=loop, intensity=intensity, extreme=extreme,
            color=color, glyph_effect=glyph_effect,
            glyph_color=glyph_color, motion_kind=motion_kind,
            enter_ms=enter_ms, stagger_ms=stagger_ms,
            bulk_span_ms=bulk_span_ms, strength=strength)

    def stop_preview(self):
        self._text_view.stop_generation()

    def refresh_theme(self):
        self._text_view.refresh_theme()
        self.update()

    def sizeHint(self):
        return QSize(180, 72)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._text_view.setGeometry(self.rect())

    def enterEvent(self, event):
        self.update()
        self.preview_requested.emit(self.value, False)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        self.preview_cancelled.emit(self.value)
        super().leaveEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        selected = self.isChecked()
        hovered = self.underMouse()
        rect = self.rect().adjusted(1, 1, -1, -1)
        border = QColor(
            color("accent") if selected else
            color("border_strong") if hovered else color("border"))
        fill = QColor(
            color("surface_raised") if selected else
            color("surface_alt") if hovered else color("surface"))
        painter.setPen(QPen(border, 2 if selected else 1))
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, 10, 10)

        painter.end()


class MotionPicker(QWidget):
    """Grouped motion cards with delayed hover previews."""

    selected = Signal(str)
    preview_requested = Signal(str)
    preview_cancelled = Signal(str)

    HOVER_DELAY_MS = 180

    def __init__(self, current=None, parent=None):
        super().__init__(parent)
        self._cards = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._pending_preview = None
        self._preview_value = None
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._emit_preview)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        self._add_group(layout, "Flows", ALL_MOTION_IDS)
        self.set_current(current)

    def _add_group(self, layout, heading, motion_ids):
        heading_row = QHBoxLayout()
        heading_row.setContentsMargins(2, 5, 2, 0)
        heading_row.addWidget(label(heading, "themeGroupTitle"))
        heading_row.addStretch(1)
        layout.addLayout(heading_row)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        cards = []
        cards.append(self._card(
            MOTION_NONE_VALUE, "None",
            "Instant; no animation.", cost="light"))
        for motion_id in motion_ids:
            spec = MOTION_SPECS[motion_id]
            cards.append(self._card(
                spec.id, spec.label, spec.description, cost=spec.cost))
        for index, card in enumerate(cards):
            grid.addWidget(card, index // 3, index % 3)
        for column in range(3):
            grid.setColumnStretch(column, 1)
        layout.addLayout(grid)

    def _card(self, value, title, description, *, cost="medium"):
        card = MotionOptionCard(
            value, title, description, cost=cost, parent=self)
        self._group.addButton(card)
        self._cards[value] = card
        card.clicked.connect(
            lambda checked=False, selected=value: self._select(selected))
        card.preview_requested.connect(self._queue_preview)
        card.preview_cancelled.connect(self._cancel_preview)
        return card

    def _select(self, value):
        self.set_current(value)
        self.selected.emit(value)
        self._queue_preview(value, True)

    def _queue_preview(self, value, immediate=False):
        if not self.isEnabled():
            return
        self._pending_preview = value
        self._preview_timer.stop()
        self._preview_timer.start(0 if immediate else self.HOVER_DELAY_MS)

    def _cancel_preview(self, value):
        stopped = False
        if self._pending_preview == value:
            self._pending_preview = None
            self._preview_timer.stop()
            stopped = True
        if self._preview_value == value:
            self._preview_value = None
            stopped = True
        if stopped:
            self.preview_cancelled.emit(value)

    def _emit_preview(self):
        value = self._pending_preview
        self._pending_preview = None
        if value is not None:
            self._preview_value = value
            self.preview_requested.emit(value)

    def current(self):
        for value, card in self._cards.items():
            if card.isChecked():
                return value
        return DEFAULT_MOTION_ID

    def set_current(self, value):
        value = str(value or DEFAULT_MOTION_ID).lower()
        if value in ("", "theme", "default"):
            value = DEFAULT_MOTION_ID
        card = self._cards.get(value) or self._cards.get(DEFAULT_MOTION_ID)
        if card is not None:
            card.setChecked(True)

    def cards(self):
        """Expose cards for tests and signal wiring."""
        return dict(self._cards)

    def refresh_theme(self):
        for card in self._cards.values():
            card.refresh_theme()

    def hideEvent(self, event):
        self._preview_timer.stop()
        active = self._preview_value
        self._pending_preview = None
        self._preview_value = None
        if active is not None:
            self.preview_cancelled.emit(active)
        super().hideEvent(event)


class HighlightPicker(QWidget):
    """Gallery of highlight overlays that can accompany any text motion."""

    selected = Signal(str)
    preview_requested = Signal(str)
    preview_cancelled = Signal(str)

    HOVER_DELAY_MS = 180

    def __init__(self, current=None, parent=None):
        super().__init__(parent)
        self._cards = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._pending_preview = None
        self._preview_value = None
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._emit_preview)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        for index, (title, value) in enumerate(HIGHLIGHT_CHOICES):
            card = MotionOptionCard(
                value, title, HIGHLIGHT_DESCRIPTIONS[value], parent=self)
            self._group.addButton(card)
            self._cards[value] = card
            card.clicked.connect(
                lambda checked=False, selected=value: self._select(selected))
            card.preview_requested.connect(self._queue_preview)
            card.preview_cancelled.connect(self._cancel_preview)
            grid.addWidget(card, index // 3, index % 3)
        for column in range(3):
            grid.setColumnStretch(column, 1)
        layout.addLayout(grid)
        self.set_current(current)

    def _select(self, value):
        self.set_current(value)
        self.selected.emit(value)
        self._queue_preview(value, True)

    def _queue_preview(self, value, immediate=False):
        if not self.isEnabled():
            return
        self._pending_preview = value
        self._preview_timer.stop()
        self._preview_timer.start(0 if immediate else self.HOVER_DELAY_MS)

    def _cancel_preview(self, value):
        stopped = False
        if self._pending_preview == value:
            self._pending_preview = None
            self._preview_timer.stop()
            stopped = True
        if self._preview_value == value:
            self._preview_value = None
            stopped = True
        if stopped:
            self.preview_cancelled.emit(value)

    def _emit_preview(self):
        value = self._pending_preview
        self._pending_preview = None
        if value is not None:
            self._preview_value = value
            self.preview_requested.emit(value)

    def current(self):
        for value, card in self._cards.items():
            if card.isChecked():
                return value
        return DEFAULT_HIGHLIGHT

    def set_current(self, value):
        value = normalize_highlight(value)
        card = self._cards.get(value)
        if card is not None:
            card.setChecked(True)

    def cards(self):
        """Expose cards for tests and signal wiring."""
        return dict(self._cards)

    def refresh_theme(self):
        for card in self._cards.values():
            card.refresh_theme()

    def hideEvent(self, event):
        self._preview_timer.stop()
        active = self._preview_value
        self._pending_preview = None
        self._preview_value = None
        if active is not None:
            self.preview_cancelled.emit(active)
        super().hideEvent(event)

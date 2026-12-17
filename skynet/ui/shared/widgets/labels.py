from __future__ import annotations

from PySide6.QtCore import (
    Qt,
)
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.shared.theme import (
    color,
    icon_pixmap,
)


def label(text, name=None, muted=False):
    widget = QLabel(text)
    if name:
        widget.setObjectName(name)
    if muted:
        widget.setObjectName("muted")
        widget.setWordWrap(True)
    return widget


class WrappingLabel(QLabel):
    """A word-wrapped label whose height follows its current width.

    ``QLabel`` reports ``heightForWidth``, but a ``QVBoxLayout`` can still
    allocate the stale size-hint height when a width-limited card wraps a long
    prompt. The text then clips at the bottom while the card keeps the taller
    height, leaving the footer floating above empty space. Pinning the label
    to the height it needs at its actual width keeps both the text and the
    card's footer aligned.
    """

    _MAX_HEIGHT = 16777215

    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        self.setWordWrap(True)
        self._synced_width = -1
        self._syncing = False

    def _content_height(self, width):
        # Once a minimum height is set, QLabel answers heightForWidth() with
        # that value instead of remeasuring. Clear the temporary bounds while
        # measuring the wrapped document.
        minimum = self.minimumHeight()
        maximum = self.maximumHeight()
        self.setMinimumHeight(0)
        self.setMaximumHeight(self._MAX_HEIGHT)
        try:
            return self.heightForWidth(width)
        finally:
            self.setMinimumHeight(minimum)
            self.setMaximumHeight(maximum)

    def _sync_height(self):
        width = self.width()
        if self._syncing or width <= 0 or width == self._synced_width:
            return
        self._syncing = True
        try:
            target = self._content_height(width)
            if target <= 0:
                return
            self._synced_width = width
            # One-line labels need no pinning, and leaving their normal size
            # policy alone avoids extra layout passes for ordinary prompts.
            if (target == self.height()
                    and self.minimumHeight() == 0
                    and self.maximumHeight() == self._MAX_HEIGHT):
                return
            self.setFixedHeight(target)
            # The card's layout and the right-aligned row were measured
            # against the previous label height. Re-activate both so the
            # footer follows the wrapped text instead of a stale spacer.
            parent = self.parentWidget()
            if parent is not None:
                layout = parent.layout()
                if layout is not None:
                    layout.invalidate()
                    layout.activate()
                parent.updateGeometry()
                wrapper = parent.parentWidget()
                wrapper_layout = wrapper.layout() if wrapper is not None else None
                if wrapper_layout is not None:
                    wrapper_layout.invalidate()
                    wrapper_layout.activate()
        finally:
            self._syncing = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_height()

    def setText(self, text):
        super().setText(text)
        self._synced_width = -1
        self._sync_height()


class ElidedLabel(QLabel):
    """A single-line label that keeps long text from widening its container."""

    def __init__(self, text='', parent=None,
                 elide_mode=Qt.TextElideMode.ElideRight):
        super().__init__(text, parent)
        self._elide_mode = elide_mode
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        self.setText(text)

    def setText(self, text):
        super().setText(text)
        self.setToolTip(text)
        self.setAccessibleName(text)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.setFont(self.font())
        rect = self.contentsRect()
        text = self.fontMetrics().elidedText(self.text(), self._elide_mode, rect.width())
        painter.drawText(rect, self.alignment(), text)


def badge(text, status=""):
    widget = QLabel(text)
    widget.setObjectName("badge")
    if status:
        widget.setProperty("status", status)
    widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    widget.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return widget


def card_layout(parent, margins=(22, 20, 22, 20)):
    parent.setObjectName("card")
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(*margins)
    layout.setSpacing(9)
    return layout


def section_layout(parent, margins=(0, 0, 0, 14)):
    """Lay out a flat settings section with a divider instead of a card edge."""
    parent.setObjectName("settingsSection")
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(*margins)
    layout.setSpacing(9)
    return layout


def section_heading(title, description=""):
    block = QWidget()
    layout = QVBoxLayout(block)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    layout.addWidget(label(title, "dialogTitle"))
    if description:
        layout.addWidget(label(description, muted=True))
    return block


def scrollable(widget):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(widget)
    return area


def theme_icon_label(icon_name, size=16, tint="text_muted", dpr=1.5):
    """Build a label that repaints its icon when the theme changes.

    Qt labels keep the pixmap they were given, so an icon built with the old
    palette would otherwise outlive the theme that colored it.
    """
    mark = QLabel()
    mark.setProperty("skynetIconName", str(icon_name))
    mark.setProperty("skynetIconSize", int(size))
    mark.setProperty("skynetIconTint", str(tint))
    mark.setProperty("skynetIconDpr", float(dpr))
    refresh_theme_icon(mark)
    return mark


def refresh_theme_icon(widget):
    """Rebuild one themed icon label from the active palette."""
    try:
        name = widget.property("skynetIconName")
        if not name:
            return
        size = int(widget.property("skynetIconSize") or 16)
        tint = str(widget.property("skynetIconTint") or "text_muted")
        dpr = float(widget.property("skynetIconDpr") or 1.5)
        widget.setPixmap(icon_pixmap(name, size, color(tint), dpr))
    except RuntimeError:
        pass


def refresh_theme_icons(root):
    """Recolor every themed icon label below ``root`` for the active theme."""
    if root is None:
        return
    try:
        labels = root.findChildren(QLabel)
    except RuntimeError:
        return
    for widget in labels:
        if widget.property("skynetIconName"):
            refresh_theme_icon(widget)


def card_heading(icon_name, title):
    """Build the small icon/title row shared by settings and dialogs."""
    row = QHBoxLayout()
    row.setSpacing(8)
    mark = theme_icon_label(icon_name, 16, "accent", 1.5)
    mark.setFixedSize(20, 20)
    mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
    row.addWidget(mark)
    row.addWidget(label(title, "sectionTitle"))
    row.addStretch(1)
    return row

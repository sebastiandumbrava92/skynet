"""Mouse selection from the transcript margins.

The transcript column is narrower than the scroll viewport so prose keeps a
readable measure. Without help, a press at that measure's edge lands on layout
whitespace and does not start a text selection. This controller forwards a
margin press, drag, and release to the nearest selectable text widget at the
same vertical position, clamped to its first or last column.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QApplication,
    QWidget,
)

# A press in a vertical gap between two text blocks should still select the
# block the reader was aiming at. The transcript uses 36px between cards plus
# card headers, so the tolerance has to span a full inter-message gap without
# reaching a distant row.
MARGIN_TARGET_TOLERANCE = 64


def _text_widget(widget):
    """Return the widget that receives text-selection mouse events."""
    if isinstance(widget, QAbstractScrollArea):
        return widget.viewport()
    return widget


def _selectable_text_widgets(root):
    """Yield visible descendants that support mouse text selection."""
    stack = [root]
    while stack:
        parent = stack.pop()
        try:
            children = parent.children()
        except RuntimeError:
            continue
        for child in children:
            if not isinstance(child, QWidget):
                continue
            stack.append(child)
            try:
                if not child.isVisibleTo(root):
                    continue
                flags = child.textInteractionFlags()
            except (AttributeError, RuntimeError):
                continue
            if flags & Qt.TextInteractionFlag.TextSelectableByMouse:
                yield child


def focus_text_target(widget):
    """Focus the widget that owns ``widget``'s text selection.

    A forwarded margin press bypasses Qt's click-to-focus handling, so the
    selected text never receives the keyboard. Without this, Ctrl+C still
    copies from whichever widget was focused before the drag (usually the
    composer) instead of the highlighted prompt or reply.
    """
    current = widget
    while current is not None:
        try:
            if current.isVisible() and current.focusPolicy() != Qt.FocusPolicy.NoFocus:
                current.setFocus(Qt.FocusReason.MouseFocusReason)
                return current
            current = current.parentWidget()
        except RuntimeError:
            return None
    return None


def _widget_depth(widget, root):
    depth = 0
    current = widget
    while current is not None and current is not root:
        depth += 1
        current = current.parentWidget()
    return depth


def _vertical_distance(rect, y):
    if rect.top() <= y <= rect.bottom():
        return 0
    if y < rect.top():
        return rect.top() - y
    return y - rect.bottom()


def find_text_target(content, y):
    """Return ``(widget, rect)`` for the selectable text block nearest ``y``.

    ``widget`` is the mouse-event receiver (a scroll area's viewport, or the
    label itself) and ``rect`` is its bounds in ``content`` coordinates.
    """
    best = None
    for candidate in _selectable_text_widgets(content):
        event_widget = _text_widget(candidate)
        try:
            top_left = event_widget.mapTo(content, QPoint(0, 0))
            rect = QRect(top_left, event_widget.size())
        except RuntimeError:
            continue
        distance = _vertical_distance(rect, y)
        if distance > MARGIN_TARGET_TOLERANCE:
            continue
        score = (distance, -_widget_depth(candidate, content))
        if best is None or score < best[0]:
            best = (score, event_widget, rect)
    if best is None:
        return None
    return best[1], best[2]


class TranscriptMarginSelection(QObject):
    """Forward margin drags to the transcript text block beside the cursor."""

    def __init__(self, content, *margin_widgets, parent=None):
        super().__init__(parent or content)
        self.content = content
        self.margin_widgets = tuple(margin_widgets)
        self._target = None
        self._press_modifiers = Qt.KeyboardModifier.NoModifier
        for widget in self.margin_widgets:
            widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if watched not in self.margin_widgets:
            return super().eventFilter(watched, event)
        event_type = event.type()
        if event_type == QEvent.Type.MouseButtonPress:
            if event.button() != Qt.MouseButton.LeftButton:
                return super().eventFilter(watched, event)
            return self._begin(watched, event)
        if event_type == QEvent.Type.MouseMove and self._target is not None:
            if not event.buttons() & Qt.MouseButton.LeftButton:
                # A release outside the filtered margin never reaches _end().
                # Drop the latched target instead of forwarding later hover
                # moves as a left-button drag.
                self._cancel_drag()
                return super().eventFilter(watched, event)
            return self._move(watched, event)
        if event_type == QEvent.Type.MouseButtonRelease and self._target is not None:
            return self._end(watched, event)
        return super().eventFilter(watched, event)

    def _cancel_drag(self):
        self._target = None
        self._press_modifiers = Qt.KeyboardModifier.NoModifier

    def _begin(self, watched, event):
        # A previous drag can have ended outside the margin; never reuse its
        # target for this press.
        self._cancel_drag()
        point = self._content_point(watched, event)
        found = find_text_target(self.content, point.y())
        if found is None:
            return False
        target, rect = found
        local = self._target_point(target, rect, point)
        self._target = target
        self._press_modifiers = event.modifiers()
        self._send(
            QEvent.Type.MouseButtonPress, target, local,
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        focus_text_target(target)
        return True

    def _move(self, watched, event):
        if not event.buttons() & Qt.MouseButton.LeftButton:
            self._cancel_drag()
            return False
        point = self._content_point(watched, event)
        rect = self._target_rect()
        if rect is None:
            self._cancel_drag()
            return False
        local = self._target_point(self._target, rect, point)
        self._send(
            QEvent.Type.MouseMove, self._target, local,
            Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        return True

    def _end(self, watched, event):
        target = self._target
        if target is None:
            return False
        point = self._content_point(watched, event)
        rect = self._target_rect()
        self._target = None
        if rect is None:
            return True
        local = self._target_point(target, rect, point)
        try:
            self._send(
                QEvent.Type.MouseButtonRelease, target, local,
                Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        finally:
            self._press_modifiers = Qt.KeyboardModifier.NoModifier
        return True

    def _target_rect(self):
        try:
            top_left = self._target.mapTo(self.content, QPoint(0, 0))
            return QRect(top_left, self._target.size())
        except RuntimeError:
            return None

    def _content_point(self, watched, event):
        point = event.position().toPoint()
        if watched is self.content:
            return point
        try:
            return self.content.mapFrom(watched, point)
        except RuntimeError:
            return point

    def _target_point(self, target, rect, point):
        x = point.x()
        if x <= rect.left():
            x = rect.left() + 1
        elif x >= rect.right():
            x = rect.right() - 1
        try:
            local = target.mapFrom(self.content, QPoint(x, point.y()))
        except RuntimeError:
            local = QPoint(x, point.y())
        return QPoint(
            max(0, min(target.width() - 1, local.x())),
            max(0, min(target.height() - 1, local.y())),
        )

    def _send(self, event_type, target, local, button, buttons):
        event = QMouseEvent(
            event_type, QPointF(local),
            QPointF(target.mapToGlobal(local)),
            button, buttons, self._press_modifiers)
        QApplication.sendEvent(target, event)

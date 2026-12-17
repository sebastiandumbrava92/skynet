"""Session notifications and activity, available from the application header."""

import time

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.shared.theme import color, icon_pixmap
from skynet.ui.shared.widgets.components import ElidedLabel, label


def _relative_text(created):
    if not isinstance(created, (int, float)) or isinstance(created, bool):
        return ''
    delta = max(0, time.time() - created)
    if delta < 60:
        return 'now'
    if delta < 3600:
        return f'{int(delta // 60)}m'
    if delta < 86400:
        return f'{int(delta // 3600)}h'
    return f'{int(delta // 86400)}d'


class ActivityRow(QFrame):
    """One session notification or activity event."""

    activated = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('activityRow')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_id = ''
        self._created = 0.0
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(9)
        self.mark = QLabel()
        self.mark.setFixedSize(16, 16)
        layout.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignTop)
        copy = QVBoxLayout()
        copy.setSpacing(2)
        self.title = ElidedLabel()
        self.title.setObjectName('activityTitle')
        copy.addWidget(self.title)
        self.meta = ElidedLabel()
        self.meta.setObjectName('activityMeta')
        copy.addWidget(self.meta)
        layout.addLayout(copy, 1)
        self.unread = QLabel()
        self.unread.setObjectName('activityUnreadMark')
        self.unread.setFixedSize(6, 6)
        self.unread.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.unread, 0, Qt.AlignmentFlag.AlignTop)
        self.time = QLabel()
        self.time.setObjectName('activityTime')
        self.time.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.time, 0, Qt.AlignmentFlag.AlignTop)

    def update_event(self, event, chat_title, unread=False):
        self._chat_id = str(event.get('chat_id') or '')
        self._created = event.get('created') or 0.0
        unread = bool(unread)
        previous = self.property('unread')
        self.setProperty('unread', 'true' if unread else 'false')
        self.unread.setVisible(unread)
        if previous != self.property('unread'):
            self.style().unpolish(self)
            self.style().polish(self)
        kind = event.get('kind') or ''
        variant = event.get('variant') or ''
        if kind == 'needs_input':
            icon_name, tint = 'alert', 'warning'
        elif kind == 'started':
            icon_name, tint = 'agent', 'accent'
        elif variant in ('failed', 'disconnected'):
            icon_name, tint = 'x', 'danger'
        else:
            icon_name, tint = 'check', 'success'
        self.mark.setPixmap(icon_pixmap(icon_name, 14, color(tint), 1.5))
        self.title.setText(str(event.get('title') or 'Activity'))
        detail = chat_title or str(event.get('model') or '')
        self.meta.setText(detail)
        self.meta.setToolTip(detail)
        self.time.setText(_relative_text(self._created))
        suffix = ' · unread' if unread else ''
        self.setAccessibleName(f"{self.title.text()} · {detail}{suffix}")
        self.setToolTip(f"{self.title.text()}\n{detail}{suffix}")

    def refresh_time(self):
        self.time.setText(_relative_text(self._created))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._chat_id:
            self.activated.emit(self._chat_id)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _ActivitySurface(QFrame):
    """Opaque painted body inside the transparent popup window."""

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 12, 12)
        painter.fillPath(path, QColor(color('overlay')))
        painter.setPen(QPen(QColor(color('border_strong')), 1))
        painter.drawPath(path)
        painter.end()


class ActivityPopup(QFrame):
    """A compact dropdown listing notifications and session activity."""

    def __init__(self, host, *, actions):
        super().__init__(host, Qt.WindowType.Popup)
        self.host = host
        self.actions = actions
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAccessibleName('Notifications & activity')
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self.surface = _ActivitySurface(self)
        self.surface.setObjectName('activityPopup')
        self.surface.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        shell.addWidget(self.surface)
        layout = QVBoxLayout(self.surface)
        layout.setContentsMargins(6, 8, 6, 8)
        layout.setSpacing(6)

        heading = QHBoxLayout()
        heading.setContentsMargins(8, 2, 6, 0)
        heading.setSpacing(8)
        heading.addWidget(label('Notifications', 'activityPopupTitle'), 1)
        self.count = QLabel()
        self.count.setObjectName('activityCount')
        self.count.hide()
        heading.addWidget(self.count)
        clear = QPushButton('Clear')
        clear.setObjectName('quiet')
        clear.setAccessibleName('Clear notifications')
        clear.setCursor(Qt.CursorShape.PointingHandCursor)
        clear.clicked.connect(self._clear)
        self.clear_button = clear
        heading.addWidget(clear)
        layout.addLayout(heading)

        area = QScrollArea(self.surface)
        area.setObjectName('activityScroll')
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        area.viewport().setAutoFillBackground(False)
        content = QWidget()
        content.setAutoFillBackground(False)
        self.rows = QVBoxLayout(content)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(2)
        area.setWidget(content)
        layout.addWidget(area, 1)

        self.setFixedWidth(380)
        self._scroll = area
        self._signature = None
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.refresh)
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(0)
        self._resize_timer.timeout.connect(self._fit_to_content)
        self.refresh()

    def _activity_events(self):
        events = list(self.host.activity_events or [])
        events.sort(
            key=lambda item: float(item.get("created") or 0.0), reverse=True)
        return events[:40]

    def refresh(self):
        events = self._activity_events()
        titles = {chat['id']: chat.get('title', '') for chat in self.host.chats}
        signature = (tuple(tuple(sorted((key, value) for key, value in event.items()
                                         if key != 'read'))
                           for event in events),
                     tuple(titles.items()))
        if signature == self._signature:
            for index in range(self.rows.count()):
                widget = self.rows.itemAt(index).widget()
                if isinstance(widget, ActivityRow):
                    widget.refresh_time()
            self._mark_read()
            return
        self._signature = signature
        while self.rows.count():
            item = self.rows.takeAt(0)
            if (widget := item.widget()) is not None:
                widget.hide()
                widget.deleteLater()
        if events:
            self.count.setText(str(len(events)))
            self.count.show()
        else:
            self.count.hide()
        if not events:
            empty = label('No activity yet. Updates will appear here as you work.',
                          'activitySubtitle')
            empty.setWordWrap(True)
            empty.setContentsMargins(8, 10, 8, 10)
            self.rows.addWidget(empty)
        for event in events:
            row = ActivityRow()
            row.update_event(event, titles.get(event.get('chat_id'), ''),
                             unread=not event.get('read', True))
            row.activated.connect(self._open_conversation)
            self.rows.addWidget(row)
        self.rows.addStretch(1)
        self._resize_for_content()
        self._mark_read()

    def _mark_read(self):
        """Opening the viewer acknowledges the events currently on screen."""
        if not self.isVisible():
            return
        self.actions.mark_activity_read()

    def _resize_for_content(self):
        events = self._activity_events()
        rows_height = min(len(events), 8) * 52 + 6
        self._scroll.setFixedHeight(max(70, rows_height))
        if self.isVisible():
            # The popup is a top-level window, so changing its contents does
            # not resize it automatically. Defer the fit until removed rows
            # have actually been deleted, otherwise the old height is reused.
            self._resize_timer.start()

    def _fit_to_content(self):
        if not self.isVisible():
            return
        self.layout().activate()
        self.adjustSize()

    def _clear(self):
        events = self.host.activity_events
        if isinstance(events, list):
            events.clear()
        self._signature = None
        self.refresh()
        self.actions.update_activity_indicator()

    def _open_conversation(self, chat_id):
        if any(chat.get('id') == chat_id for chat in self.host.chats):
            self.close()
            loader = getattr(self.actions, 'load_chat_at_bottom', None)
            if callable(loader):
                loader(chat_id)
            else:
                self.actions.load_chat(chat_id)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)


def place_popup(popup, button, margin=6):
    """Anchor a popup below a header button, clamped to the screen."""
    popup.adjustSize()
    anchor = button.mapToGlobal(QPoint(0, button.height() + margin))
    x = anchor.x() + button.width() - popup.width()
    y = anchor.y()
    screen = button.screen().availableGeometry() if button.screen() else None
    if screen is not None:
        x = max(screen.left() + 8, min(x, screen.right() - popup.width() - 8))
        y = min(y, screen.bottom() - popup.height() - 8)
        y = max(screen.top() + 8, y)
    popup.move(x, y)

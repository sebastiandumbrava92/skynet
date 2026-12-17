"""Floating written-files panel for the Chat transcript."""

import time

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.platform.constants import (
    SIDE_RAIL_HEIGHT_MARGIN,
    SIDE_RAIL_INSET,
    TURN_MINIMAP_GUTTER,
    TURN_MINIMAP_LEFT,
    TURN_MINIMAP_WIDTH,
)
from skynet.platform.constants import (
    WRITTEN_FILES_RAIL_WIDTH as RAIL_WIDTH,
)
from skynet.ui.shared.theme import color, icon, icon_button, icon_pixmap
from skynet.ui.shared.widgets.components import ElidedLabel, release_focus_before_removal

MAX_RENDERED_FILES = 100


def _stat_values(entry):
    additions = entry.get('additions')
    deletions = entry.get('deletions')
    if (isinstance(additions, int) and not isinstance(additions, bool)
            and isinstance(deletions, int) and not isinstance(deletions, bool)):
        return additions, deletions
    return None, None


def _stats(entry):
    additions, deletions = _stat_values(entry)
    if additions is None:
        return ''
    parts = []
    if additions > 0:
        parts.append(f'+{additions}')
    if deletions > 0:
        parts.append(f'−{deletions}')
    return ' '.join(parts)


def _time_text(entry):
    finished = entry.get('finished')
    if not isinstance(finished, (int, float)) or isinstance(finished, bool):
        return ''
    try:
        return time.strftime('%H:%M', time.localtime(finished))
    except (OSError, OverflowError, ValueError):
        return ''


def _meta_text(entry):
    return ' · '.join(value for value in (_stats(entry), _time_text(entry)) if value)


def _directory_text(path):
    path = str(path or '')
    slash = path.rfind('/')
    return path[:slash] if slash > 0 else ''


def _operation_tone(operation):
    value = str(operation or '').strip().lower()
    if value in ('created', 'added', 'new'):
        return 'created'
    if value in ('deleted', 'removed'):
        return 'deleted'
    return 'edited'


def _repolish(widget):
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


class WrittenFileCard(QFrame):
    """One compact file-change row in the written-files rail."""

    activated = Signal(str)
    view_requested = Signal(str, str)

    def __init__(self, entry, parent=None):
        super().__init__(parent)
        self.setObjectName('writtenFileCard')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self._path = ''
        self._event_id = ''
        self._active = False
        self.setProperty('active', False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 7, 9, 7)
        layout.setSpacing(3)
        header = QHBoxLayout()
        header.setSpacing(7)
        self.icon = QLabel()
        self.icon.setPixmap(icon_pixmap('file', 14, color('text_muted'), 1.5))
        self.icon.setFixedWidth(14)
        header.addWidget(self.icon)
        self.title = ElidedLabel()
        self.title.setObjectName('writtenFileTitle')
        header.addWidget(self.title, 1)
        self.operation = QLabel()
        self.operation.setObjectName('writtenFileOperation')
        self.operation.setTextFormat(Qt.TextFormat.PlainText)
        header.addWidget(self.operation)
        layout.addLayout(header)
        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)
        # Keep an always-visible holder for the path so the stats stay pinned to
        # the right edge even when a root-level file has no directory to show.
        # Hiding the path label itself would remove the row's only stretch item.
        self.path_holder = QWidget()
        path_layout = QHBoxLayout(self.path_holder)
        path_layout.setContentsMargins(0, 0, 0, 0)
        path_layout.setSpacing(0)
        self.path = ElidedLabel()
        self.path.setObjectName('writtenFilePath')
        path_layout.addWidget(self.path)
        meta_row.addWidget(self.path_holder, 1)
        self.additions = QLabel()
        self.additions.setObjectName('writtenFileAdditions')
        self.additions.setTextFormat(Qt.TextFormat.PlainText)
        self.additions.hide()
        meta_row.addWidget(self.additions)
        self.deletions = QLabel()
        self.deletions.setObjectName('writtenFileDeletions')
        self.deletions.setTextFormat(Qt.TextFormat.PlainText)
        self.deletions.hide()
        meta_row.addWidget(self.deletions)
        self.time = QLabel()
        self.time.setObjectName('writtenFileTime')
        self.time.setTextFormat(Qt.TextFormat.PlainText)
        self.time.hide()
        meta_row.addWidget(self.time)
        layout.addLayout(meta_row)
        self.update_entry(entry)

    def set_active(self, active):
        active = bool(active)
        if active == self._active:
            return
        self._active = active
        self.setProperty('active', active)
        _repolish(self)

    def _apply_operation_tone(self, operation):
        tone = _operation_tone(operation)
        if self.operation.property('tone') == tone:
            return
        self.operation.setProperty('tone', tone)
        _repolish(self.operation)

    def update_entry(self, entry):
        entry = entry if isinstance(entry, dict) else {}
        self._path = str(entry.get('path') or '')
        self._event_id = str(entry.get('event_id') or '')
        self.title.setText(str(entry.get('name') or self._path or 'File'))
        directory = _directory_text(self._path)
        self.path.setText(directory)
        self.path.setVisible(bool(directory))
        operation = str(entry.get('operation') or 'Changed')
        self.operation.setText(operation)
        self._apply_operation_tone(operation)
        additions, deletions = _stat_values(entry)
        self.additions.setText(
            f'+{additions}' if additions is not None and additions > 0 else '')
        self.deletions.setText(
            f'−{deletions}' if deletions is not None and deletions > 0 else '')
        self.additions.setVisible(bool(self.additions.text()))
        self.deletions.setVisible(bool(self.deletions.text()))
        time_text = _time_text(entry)
        self.time.setText(f'· {time_text}' if time_text else '')
        self.time.setVisible(bool(time_text))
        detail = f'{operation} · {self._path}'
        meta = _meta_text(entry)
        if meta:
            detail += f' · {meta}'
        self.setToolTip(detail)
        self.setAccessibleName(detail)

    def _activate(self):
        if self._path:
            self.activated.emit(self._path)

    def _view(self):
        if self._path:
            self.view_requested.emit(self._path, self._event_id)

    def _context_menu(self, position):
        if not self._path:
            return
        menu = QMenu(self)
        menu.addAction('View full file', self._view)
        menu.addAction('Show in Inspect', self._activate)
        menu.addAction(
            'Copy path',
            lambda: QApplication.clipboard().setText(self._path))
        menu.exec(self.mapToGlobal(position))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            # Opening the reader is the primary action; Inspect stays available
            # from the context menu.
            self._view()
        super().mouseReleaseEvent(event)


class WrittenFilesPanel(QFrame):
    """Responsive left overlay listing files changed in the active chat."""

    file_activated = Signal(str)
    view_requested = Signal(str, str)
    expansion_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('writtenFilesPanel')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._entries = []
        self._cards = {}
        self._active_path = ''
        self._expanded = False
        self._left_inset = (
            TURN_MINIMAP_LEFT + TURN_MINIMAP_WIDTH + TURN_MINIMAP_GUTTER)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.shell = QFrame(self)
        self.shell.setObjectName('sideRail')
        self.shell.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        shell_layout = QVBoxLayout(self.shell)
        shell_layout.setContentsMargins(9, 9, 9, 9)
        shell_layout.setSpacing(6)

        self.header = QWidget(self.shell)
        self.header.setObjectName('sideRailHeader')
        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(2, 0, 2, 4)
        header_layout.setSpacing(5)
        self.title = QLabel('FILES CHANGED')
        self.title.setObjectName('sideRailTitle')
        header_layout.addWidget(self.title)
        self.count = QLabel('0')
        self.count.setObjectName('sideRailCount')
        self.count.setAccessibleName('Files changed count')
        header_layout.addWidget(self.count)
        self.additions = QLabel('')
        self.additions.setObjectName('writtenFilesAdditions')
        self.additions.setTextFormat(Qt.TextFormat.PlainText)
        header_layout.addWidget(self.additions)
        self.deletions = QLabel('')
        self.deletions.setObjectName('writtenFilesDeletions')
        self.deletions.setTextFormat(Qt.TextFormat.PlainText)
        header_layout.addWidget(self.deletions)
        header_layout.addStretch(1)
        self.hide_button = icon_button('chevron-up', 'Hide files changed',
                                       color('text_faint'), 11)
        self.hide_button.clicked.connect(self._user_collapse)
        header_layout.addWidget(self.hide_button)
        shell_layout.addWidget(self.header)

        self.body = QWidget(self.shell)
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(4)
        self.scroll = QScrollArea(self.body)
        self.scroll.setObjectName('sideRailScroll')
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.scroll.setAutoFillBackground(False)
        self.scroll.viewport().setAutoFillBackground(False)
        self.scroll.verticalScrollBar().setObjectName('sideRailScrollBar')
        self.rows = QWidget(self.scroll)
        self.rows.setObjectName('writtenFilesRows')
        self.rows.setAutoFillBackground(False)
        self.rows_layout = QVBoxLayout(self.rows)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(0)
        self.rows_layout.addStretch(1)
        self.scroll.setWidget(self.rows)
        body_layout.addWidget(self.scroll, 1)
        self.empty = QLabel('Files created or edited in this chat appear here.')
        self.empty.setObjectName('writtenFilesEmpty')
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setTextFormat(Qt.TextFormat.PlainText)
        body_layout.addWidget(self.empty)
        shell_layout.addWidget(self.body, 1)
        layout.addWidget(self.shell)

        self.more = QLabel('')
        self.more.setObjectName('writtenFilesMore')
        self.more.setTextFormat(Qt.TextFormat.PlainText)
        self.more.hide()
        self.rows_layout.insertWidget(0, self.more)

        self.pill = QPushButton()
        self.pill.setObjectName('sideRailPill')
        self.pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pill.setIcon(icon('file', color('text_muted'), 12))
        self.pill.setIconSize(QSize(12, 12))
        self.pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.pill.clicked.connect(self._user_expand)
        self.pill.hide()
        layout.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignLeft)

        self.shell.hide()
        self.hide()

    # -- state -------------------------------------------------------

    def entries(self):
        return list(self._entries)

    def is_expanded(self):
        return self._expanded

    def set_active_path(self, path):
        self._active_path = str(path or '')
        for card_path, card in self._cards.items():
            card.set_active(card_path == self._active_path)

    def set_entries(self, entries):
        entries = entries if isinstance(entries, list) else []
        self._entries = [entry for entry in entries if isinstance(entry, dict)]
        wanted = {entry.get('path'): entry for entry in self._entries[:MAX_RENDERED_FILES]}
        for path in list(self._cards):
            if path not in wanted:
                card = self._cards.pop(path)
                release_focus_before_removal(card, self)
                card.hide()
                card.deleteLater()
        if self._active_path and self._active_path not in self._cards:
            self._active_path = ''
        visible = []
        for entry in self._entries[:MAX_RENDERED_FILES]:
            path = entry.get('path')
            card = self._cards.get(path)
            if card is None:
                card = WrittenFileCard(entry, self.rows)
                card.activated.connect(self._file_activated)
                card.view_requested.connect(self.view_requested)
                self._cards[path] = card
                # Show eagerly so the row contributes to sizeHint() before the
                # next event-loop pass; otherwise the panel can keep the height
                # it had when it was first laid out.
                card.show()
            else:
                card.update_entry(entry)
            card.set_active(str(path or '') == self._active_path)
            visible.append(card)
        for card in visible:
            self.rows_layout.removeWidget(card)
        for index, card in enumerate(visible):
            self.rows_layout.insertWidget(index, card)
        remaining = max(0, len(self._entries) - len(visible))
        self.more.setText(f'… and {remaining} more file{"s" if remaining != 1 else ""}'
                          if remaining else '')
        self.more.setVisible(bool(remaining))
        if remaining:
            self.rows_layout.removeWidget(self.more)
            self.rows_layout.insertWidget(len(visible), self.more)
        total = len(self._entries)
        additions = 0
        deletions = 0
        for entry in self._entries:
            add, delete = _stat_values(entry)
            additions += add or 0
            deletions += delete or 0
        self.additions.setText(f'+{additions}' if additions else '')
        self.deletions.setText(f'−{deletions}' if deletions else '')
        self.count.setText(str(total))
        self.count.setAccessibleName(f'{total} file{"s" if total != 1 else ""} changed')
        self.pill.setText(f'{total} file{"s" if total != 1 else ""}')
        self.pill.setAccessibleName(f'Show {total} changed file{"s" if total != 1 else ""}')
        self.scroll.setVisible(bool(visible))
        self.empty.setVisible(not visible)
        self._sync_visibility()
        if self.isVisible():
            self.reposition()

    def set_expanded(self, expanded, remember=False):
        self._expanded = bool(expanded)
        self.shell.setVisible(self._expanded)
        self.header.setVisible(self._expanded)
        self.body.setVisible(self._expanded)
        self._sync_visibility()
        if remember:
            self.expansion_changed.emit(self._expanded)
        if self.isVisible():
            self.reposition()

    def _sync_visibility(self):
        total = len(self._entries)
        self.pill.setVisible(bool(total) and not self._expanded)
        if not total and not self._expanded:
            self.hide()
            return
        self.show()

    def _file_activated(self, path):
        self.set_active_path(path)
        self.file_activated.emit(path)

    def _user_collapse(self):
        self.set_expanded(False, remember=True)
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    def _user_expand(self):
        self.set_expanded(True, remember=True)
        # Focus the panel itself rather than letting focus fall to the first
        # card when the pill is hidden.
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    # -- geometry ----------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        # Entries can change while the chat page is hidden (for example when a
        # recent chat is opened from another page). The panel only repositions
        # while visible, so its fixed height would otherwise stay at the value
        # from the last visible chat and clip a longer list.
        self.reposition()

    def sizeHint(self):
        hint = super().sizeHint()
        if self._expanded:
            hint.setHeight(self._height_hint())
        return hint

    def _height_hint(self):
        """Expanded content height that ignores QScrollArea's cached hint."""
        layout = self.shell.layout()
        margins = layout.contentsMargins()
        height = margins.top() + margins.bottom()
        height += self.header.sizeHint().height()
        if self.scroll.isVisible():
            # QScrollArea caches its size hint from when its widget was set, so
            # adding or removing cards while the panel is shown leaves the
            # cached value stale. Size from the rows instead.
            content = max(self.scroll.minimumSizeHint().height(),
                          self.rows.sizeHint().height())
            # A couple of pixels of rounding can otherwise leave the rail's
            # scrollbar visible even when every row fits.
            content += 2
        else:
            content = self.body.sizeHint().height()
        height += layout.spacing() + content
        return height

    def set_left_inset(self, inset):
        self._left_inset = max(0, int(inset))

    def reposition(self):
        parent = self.parentWidget()
        if parent is None or not self.isVisible():
            return
        self.raise_()
        width = min(RAIL_WIDTH, max(180, parent.width() - 16))
        self.setFixedWidth(width)
        self.layout().activate()
        self.shell.layout().activate()
        height = min(self.sizeHint().height(),
                     max(120, parent.height() - SIDE_RAIL_HEIGHT_MARGIN))
        self.setFixedHeight(max(40, height))
        self.move(self._left_inset, SIDE_RAIL_INSET)
        self.raise_()

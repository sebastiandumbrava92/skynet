"""Sidebar Recent Chats panel and its compact row widgets."""


from functools import lru_cache

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.shared.theme import (
    UI_FONT,
    _preferred_family,
    color,
    icon_pixmap,
    text_scale,
    ui_font_family,
)
from skynet.ui.shared.widgets.components import BusySpinner, DismissButton, label, theme_icon_label
from skynet.ui.shared.widgets.conversation_list import remove_list_item

TITLE_BASE_PX = 12
META_BASE_PX = 10
MIN_ROW_HEIGHT = 44
MAX_ENTRIES = 20
MAX_VISIBLE_ROWS = 10
MIN_ROWS = 3
STATUS_GUTTER = 16
TIME_WIDTH = 34
REMOVE_WIDTH = 24


def _scaled(value):
    return max(1, round(value * text_scale()))


@lru_cache(maxsize=64)
def _cached_font(pixel_size, weight, scale, family):
    font = QFont(family)
    font.setPixelSize(max(1, round(pixel_size * scale)))
    font.setWeight(weight)
    return font


@lru_cache(maxsize=64)
def _cached_font_metrics(pixel_size, weight, scale, family):
    font = _cached_font(pixel_size, weight, scale, family)
    return font, QFontMetrics(font)


def _font_metrics(pixel_size, weight=QFont.Weight.Normal):
    family = ui_font_family() or _preferred_family(UI_FONT)
    return _cached_font_metrics(pixel_size, weight, text_scale(), family)


def _font(pixel_size, weight=QFont.Weight.Normal):
    family = ui_font_family() or _preferred_family(UI_FONT)
    return _cached_font(pixel_size, weight, text_scale(), family)


def recent_row_height():
    """Row height follows the application text scale instead of clipping."""
    _, title_metrics = _font_metrics(TITLE_BASE_PX, QFont.Weight.DemiBold)
    _, meta_metrics = _font_metrics(META_BASE_PX)
    return max(
        MIN_ROW_HEIGHT,
        title_metrics.height() + meta_metrics.height() + _scaled(15))


class RecentStatusIndicator(QWidget):
    """A fixed-width gutter for busy, attention, unread, and running state."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(STATUS_GUTTER, STATUS_GUTTER)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._kind = ''
        self._busy = False
        self._unread = False
        self.spinner = BusySpinner(self)
        self.spinner.move(2, 2)
        self.spinner.set_active(False)

    def set_state(self, busy, kind, unread=False):
        busy = bool(busy)
        kind = str(kind or '')
        unread = bool(unread)
        if self._busy == busy and self._kind == kind and self._unread == unread:
            return
        self._busy = busy
        self._kind = kind
        self._unread = unread
        self.spinner.set_active(busy and kind != 'attention')
        self.update()

    def paintEvent(self, event):
        if self._busy and self._kind != 'attention':
            return
        key = {'attention': 'warning', 'active': 'accent'}.get(self._kind)
        if key is None and self._unread:
            key = 'unread'
        if key is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color(key)))
        painter.drawEllipse(QRect(6, 6, 5, 5))
        painter.end()


class RecentChatOpenButton(QPushButton):
    """The conversation action; paints two lines of compact context."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('recentChatOpen')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.title = ''
        self.meta = ''
        self.time = ''
        self.status = ''
        self.favorite = False
        self.pinned = False
        self.active = False
        self.mirror = False

    def set_entry(self, entry):
        self.title = str(entry.get('title') or 'New chat')
        self.meta = str(entry.get('meta') or '')
        self.time = str(entry.get('time') or '')
        self.status = str(entry.get('status') or '')
        self.favorite = bool(entry.get('favorite'))
        self.pinned = bool(entry.get('pinned'))
        self.active = bool(entry.get('active'))
        self.mirror = bool(entry.get('mirror'))
        self.setAccessibleName(str(entry.get('accessible') or self.title))
        self.setToolTip(str(entry.get('tooltip') or self.title))
        self.update()

    def sizeHint(self):
        return QSize(160, recent_row_height())

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        title_font, title_metrics = _font_metrics(
            TITLE_BASE_PX, QFont.Weight.DemiBold)
        meta_font, meta_metrics = _font_metrics(META_BASE_PX)
        title_height = title_metrics.height()
        meta_height = meta_metrics.height()
        block_height = title_height + meta_height + _scaled(2)
        top = max(_scaled(3), (self.height() - block_height) // 2)
        area = self.rect().adjusted(_scaled(3), 0, -_scaled(2), 0)

        time_width = (min(_scaled(TIME_WIDTH),
                          meta_metrics.horizontalAdvance(self.time) + _scaled(2))
                      if self.time else 0)
        meta_top = top + title_height + _scaled(1)
        time_rect = QRect(area.right() - time_width + 1, meta_top,
                          time_width, meta_height)
        title_right = area.right() + 1
        if self.favorite:
            star = _scaled(11)
            painter.drawPixmap(title_right - star, top + (title_height - star) // 2,
                               icon_pixmap('star', star, color('warning')))
            title_right -= star + _scaled(2)
        if self.mirror:
            mark_width = meta_metrics.horizontalAdvance('⧉') + _scaled(2)
            painter.setFont(meta_font)
            painter.setPen(QColor(color('accent')))
            painter.drawText(
                QRect(title_right - mark_width, top, mark_width, title_height),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, '⧉')
            title_right -= mark_width

        title_rect = QRect(area.left(), top, max(0, title_right - area.left()), title_height)
        painter.setFont(title_font)
        painter.setPen(QColor(color('text')))
        painter.drawText(
            title_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            title_metrics.elidedText(self.title, Qt.TextElideMode.ElideRight,
                                     max(0, title_rect.width())))
        if time_width:
            painter.setFont(meta_font)
            painter.setPen(QColor(color('text_faint')))
            painter.drawText(
                time_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                meta_metrics.elidedText(self.time, Qt.TextElideMode.ElideRight, time_width))

        meta_left = area.left()
        if self.pinned:
            pin = _scaled(10)
            painter.drawPixmap(meta_left, meta_top + (meta_height - pin) // 2,
                               icon_pixmap('pin', pin, color('text_muted')))
            meta_left += pin + _scaled(3)
        if self.meta:
            painter.setFont(meta_font)
            painter.setPen(QColor(color('text_faint')))
            meta_rect = QRect(meta_left, meta_top,
                              max(0, (time_rect.left() - _scaled(4) if time_width
                                      else area.right() + 1) - meta_left),
                              meta_height)
            painter.drawText(
                meta_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                meta_metrics.elidedText(self.meta, Qt.TextElideMode.ElideRight,
                                        max(0, meta_rect.width())))
        painter.end()


class RecentChatRow(QWidget):
    activated = Signal(str)
    removed = Signal(str)

    def __init__(self, chat_id, parent=None):
        super().__init__(parent)
        self.chat_id = chat_id
        self._hovered = False
        self.setObjectName('recentChatRow')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(recent_row_height())
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, _scaled(2), 0)
        layout.setSpacing(0)
        self.status_indicator = RecentStatusIndicator(self)
        layout.addWidget(self.status_indicator)
        self.open_button = RecentChatOpenButton(self)
        self.open_button.clicked.connect(lambda: self.activated.emit(self.chat_id))
        layout.addWidget(self.open_button, 1)
        self.remove_button = DismissButton(self, glyph_size=_scaled(12), reveal=False)
        self.remove_button.setFixedSize(_scaled(REMOVE_WIDTH), recent_row_height())
        self.remove_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.remove_button.setAccessibleName('Hide from recent chats')
        self.remove_button.setToolTip('Hide from recent chats')
        self.remove_button.clicked.connect(lambda: self.removed.emit(self.chat_id))
        layout.addWidget(self.remove_button)
        self._sync_remove_visibility()

    def _sync_remove_visibility(self):
        self.remove_button.set_reveal(self._hovered)

    def set_row_height(self, height):
        self.setFixedHeight(height)
        self.remove_button.setFixedHeight(height)
        self.remove_button.setFixedWidth(_scaled(REMOVE_WIDTH))

    def set_entry(self, entry):
        self.open_button.set_entry(entry)
        self.status_indicator.set_state(entry.get('busy', False),
                                        entry.get('status_kind', ''),
                                        entry.get('unread', False))
        active = 'true' if entry.get('active') else 'false'
        if self.property('active') != active:
            self.setProperty('active', active)
            self.style().unpolish(self)
            self.style().polish(self)
        self.remove_button.setAccessibleName(
            f"Hide {entry.get('title', 'conversation')} from recent chats")
        self.remove_button.setToolTip('Hide from recent chats')
        self._sync_remove_visibility()

    def enterEvent(self, event):
        self._hovered = True
        self._sync_remove_visibility()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self._sync_remove_visibility()
        super().leaveEvent(event)


class RecentChatsList(QListWidget):
    """Own recent rows and reconcile them without clearing the whole model."""

    remove_requested = Signal(str)
    chat_selected = Signal(str)
    context_requested = Signal(str, QPoint)
    pin_requested = Signal(str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.setUniformItemSizes(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.verticalScrollBar().setObjectName('recentChatsScrollBar')
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName('Recent chats')
        self._current_id = ''
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)

    def sizeHint(self):
        hint = super().sizeHint()
        return QSize(hint.width(), min(self.count(), MAX_VISIBLE_ROWS) * recent_row_height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # QListWidget does not always resize embedded row widgets when the
        # sidebar shrinks; relayout so rows follow the new viewport width.
        self.doItemsLayout()

    def set_entries(self, entries):
        wanted = {entry['id'] for entry in entries}
        for index in range(self.count() - 1, -1, -1):
            item = self.item(index)
            if item.data(Qt.ItemDataRole.UserRole) not in wanted:
                remove_list_item(self, item)
        row_height = recent_row_height()
        for index, entry in enumerate(entries):
            item = self.item(index)
            if item is None or item.data(Qt.ItemDataRole.UserRole) != entry['id']:
                # Reordered rows get a new widget; unchanged rows keep their controls.
                for old_index in range(index + 1, self.count()):
                    old_item = self.item(old_index)
                    if old_item.data(Qt.ItemDataRole.UserRole) == entry['id']:
                        remove_list_item(self, old_item)
                        break
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, entry['id'])
                item.setSizeHint(QSize(0, row_height))
                self.insertItem(index, item)
                row = RecentChatRow(entry['id'])
                row.activated.connect(self._activate)
                row.removed.connect(self.remove_requested)
                self.setItemWidget(item, row)
            item.setSizeHint(QSize(0, row_height))
            row = self.itemWidget(item)
            row.set_row_height(row_height)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, entry.get('accessible') or entry['title'])
            item.setData(Qt.ItemDataRole.UserRole + 1, entry['status'])
            item.setData(Qt.ItemDataRole.UserRole + 5, entry.get('favorite', False))
            item.setData(Qt.ItemDataRole.UserRole + 6, entry.get('pinned', False))
            item.setToolTip(entry.get('tooltip') or entry['title'])
            row.set_entry(entry)
        if self._current_id not in wanted:
            active = next((entry['id'] for entry in entries if entry.get('active')), '')
            self._current_id = active or (entries[0]['id'] if entries else '')
        self.setMaximumHeight(min(self.count(), MAX_VISIBLE_ROWS) * row_height)
        self.setMinimumHeight(min(self.count(), MIN_ROWS) * row_height)
        self.doItemsLayout()

    def _activate(self, chat_id):
        self._current_id = chat_id
        self.chat_selected.emit(chat_id)

    def keyPressEvent(self, event):
        # The panel is pointer-driven; consume navigation and activation keys
        # so the underlying list widget cannot move or activate rows.
        if (event.key() == Qt.Key.Key_Menu
                or (event.key() == Qt.Key.Key_F10
                    and event.modifiers() & Qt.KeyboardModifier.ShiftModifier)):
            self._open_current_context_menu()
            event.accept()
            return
        if event.key() in (
                Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right,
                Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown,
                Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space,
                Qt.Key.Key_Delete, Qt.Key.Key_Menu, Qt.Key.Key_F10):
            event.accept()
            return
        super().keyPressEvent(event)

    def _open_current_context_menu(self):
        item = next((self.item(index) for index in range(self.count())
                     if self.item(index).data(Qt.ItemDataRole.UserRole) == self._current_id),
                    self.item(0) if self.count() else None)
        if item is None:
            return
        self._context_menu(self.visualItemRect(item).center())

    def _context_menu(self, position):
        item = self.itemAt(position)
        if item is None:
            return
        chat_id = item.data(Qt.ItemDataRole.UserRole)
        self._current_id = chat_id
        self.context_requested.emit(chat_id, self.viewport().mapToGlobal(position))


class RecentChatsPanel(QWidget):
    """Header, list, and empty state for the sidebar Recents section."""

    chat_selected = Signal(str)
    remove_requested = Signal(str)
    pin_requested = Signal(str, bool)
    clear_requested = Signal()
    context_requested = Signal(str, QPoint)
    collapsed_changed = Signal(bool)

    def __init__(self, collapsed=False, parent=None):
        super().__init__(parent)
        self._entries = []
        self._total = 0
        self._collapsed = bool(collapsed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.header = QWidget()
        self.header.setFixedHeight(28)
        header = QHBoxLayout(self.header)
        header.setContentsMargins(9, 0, 4, 0)
        header.setSpacing(6)
        self.title_label = label('RECENT CHATS', 'eyebrow')
        header.addWidget(self.title_label)
        self.count_label = label('0', 'recentsCount')
        # Keep the badge at its natural height instead of stretching it to the
        # full header height.
        header.addWidget(self.count_label, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch(1)
        self.clear_button = QPushButton('Clear')
        self.clear_button.setObjectName('sidebarLink')
        self.clear_button.setFixedHeight(20)
        self.clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_button.setAccessibleName('Clear recent chats')
        self.clear_button.setToolTip('Clear the recent chats list')
        self.clear_button.clicked.connect(lambda: self.clear_requested.emit())
        header.addWidget(self.clear_button)
        layout.addWidget(self.header)

        self.pinned_label = label('PINNED', 'recentGroup')
        self.pinned_label.hide()
        layout.addWidget(self.pinned_label)

        self.list = RecentChatsList(self)
        self.list.setObjectName('recentChats')
        self.list.chat_selected.connect(self.chat_selected)
        self.list.remove_requested.connect(self.remove_requested)
        self.list.pin_requested.connect(self.pin_requested)
        self.list.context_requested.connect(self.context_requested)
        layout.addWidget(self.list)

        self.empty = QWidget()
        empty = QHBoxLayout(self.empty)
        empty.setContentsMargins(10, 8, 8, 10)
        empty.setSpacing(9)
        self.empty_icon = theme_icon_label('recents', 16, 'text_faint', 1.0)
        self.empty_icon.setFixedSize(18, 18)
        empty.addWidget(self.empty_icon, 0, Qt.AlignmentFlag.AlignTop)
        copy = QVBoxLayout()
        copy.setContentsMargins(0, 0, 0, 0)
        copy.setSpacing(1)
        self.empty_title = label('No recent chats', 'recentEmptyTitle')
        self.empty_text = label('Conversations you open appear here.', 'recentEmptyText')
        self.empty_text.setWordWrap(True)
        copy.addWidget(self.empty_title)
        copy.addWidget(self.empty_text)
        empty.addLayout(copy, 1)
        layout.addWidget(self.empty)

        self.set_entries([], 0)
        self.set_collapsed(self._collapsed, emit=False)
        self.refresh_scale()

    def refresh_scale(self):
        self._refresh_title()

    def _refresh_title(self):
        compact = self.width() < 220 or text_scale() > 1.15
        self.title_label.setText('RECENT' if compact else 'RECENT CHATS')

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh_title()

    def entries(self):
        return list(self._entries)

    def scroll_to_active(self):
        """Keep the active conversation in view when the sidebar expands."""
        active_id = next(
            (entry['id'] for entry in self._entries if entry.get('active')), '')
        if not active_id:
            return
        for index in range(self.list.count()):
            item = self.list.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == active_id:
                self.list.scrollToItem(
                    item, QListWidget.ScrollHint.EnsureVisible)
                break

    def set_entries(self, entries, total):
        self._entries = list(entries)
        self._total = int(total)
        self.list.set_entries(self._entries)
        self.count_label.setText(str(self._total))
        self.count_label.setToolTip(
            f"{self._total} conversation{'s' if self._total != 1 else ''} in Recents")
        self.pinned_label.setVisible(
            bool(self._entries) and any(entry.get('pinned') for entry in self._entries))
        self.clear_button.setVisible(bool(self._entries))
        self.count_label.setVisible(bool(self._entries))
        self._apply_visibility()

    def _apply_visibility(self):
        show_rows = bool(self._entries) and not self._collapsed
        self.list.setVisible(show_rows)
        self.pinned_label.setVisible(
            show_rows and any(entry.get('pinned') for entry in self._entries))
        self.empty.setVisible(not self._entries and not self._collapsed)

    def set_collapsed(self, collapsed, emit=True):
        collapsed = bool(collapsed)
        self._collapsed = collapsed
        self._apply_visibility()
        if emit:
            self.collapsed_changed.emit(collapsed)

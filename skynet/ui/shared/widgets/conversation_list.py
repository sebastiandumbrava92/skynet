"""Shared interaction and lifetime rules for conversation lists and pages.

Selection identifies conversations for actions. Rows activate with the pointer;
there is no keyboard navigation cursor or keyboard focus styling. Refreshes must
not change those rules.
"""

from PySide6.QtCore import QEvent, QModelIndex, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.shared.widgets.components import MessageFrame
from skynet.ui.shared.widgets.scroll_fade import ScrollEdgeFade

HISTORY_STATUS_ROLE = Qt.ItemDataRole.UserRole + 7
HISTORY_SEARCH_PREVIEW_ROLE = Qt.ItemDataRole.UserRole + 8


def remove_list_item(view, item):
    """Remove an item and its item widget without leaving Qt ownership leaks."""
    if item is None:
        return
    row = view.row(item)
    widget = view.itemWidget(item)
    if row >= 0:
        view.takeItem(row)
    if widget is not None:
        widget.hide()
        widget.deleteLater()


class ConversationCard(MessageFrame):
    """Pointer activation for a custom list row."""

    activated = Signal()
    focus_exit_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class ConversationList(QListWidget):
    """Own selection, dismissal, and stable row updates.

    Membership and conversation actions belong to the caller. ``sync_rows``
    accepts (conversation ID, payload) pairs and a presentation callback, so it
    can preserve items, editors, selections, and scroll without knowing chats.
    """

    focus_exit_requested = Signal()

    def __init__(self, parent=None, *, selectable=True):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if selectable
                              else QAbstractItemView.SelectionMode.NoSelection)

    def clear_navigation(self, *, clear_selection=False):
        if clear_selection:
            self.clearSelection()
        self.selectionModel().setCurrentIndex(QModelIndex(), self.selectionModel().SelectionFlag.NoUpdate)
        self.viewport().update()

    def dismiss_interaction(self):
        self.clear_navigation(clear_selection=True)
        self.release_focus()
        self.focus_exit_requested.emit()

    def release_focus(self):
        focused = QApplication.focusWidget()
        if focused is self or (focused is not None and self.isAncestorOf(focused)):
            focused.clearFocus()
        self.viewport().update()

    def mousePressEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and not self.indexAt(event.position().toPoint()).isValid()):
            self.dismiss_interaction()
            event.accept()
            return
        super().mousePressEvent(event)

    def setItemWidget(self, item, widget):
        super().setItemWidget(item, widget)
        if isinstance(widget, ConversationCard):
            widget.focus_exit_requested.connect(self.dismiss_interaction)

    def keyPressEvent(self, event):
        # The list is pointer-driven; consume navigation and activation keys
        # so the underlying view cannot move or activate rows.
        if event.key() in (
                Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right,
                Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown,
                Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space,
                Qt.Key.Key_Delete, Qt.Key.Key_Menu, Qt.Key.Key_F10):
            event.accept()
            return
        super().keyPressEvent(event)

    def sync_rows(self, rows, update_row):
        rows = list(rows)
        ids = [key for key, _payload in rows]
        if len(set(ids)) != len(ids) or any(not key for key in ids):
            raise ValueError('Conversation rows require unique, nonempty IDs')
        wanted = set(ids)
        current = self.currentItem()
        current_id = current.data(Qt.ItemDataRole.UserRole) if current else None
        selected_before = {item.data(Qt.ItemDataRole.UserRole) for item in self.selectedItems()}
        scroll = self.verticalScrollBar().value()
        focused = QApplication.focusWidget()
        if not wanted and (focused is self or (focused is not None and self.isAncestorOf(focused))):
            self.release_focus()
            self.focus_exit_requested.emit()
            focused = QApplication.focusWidget()
        for row in range(self.count()):
            item = self.item(row)
            widget = self.itemWidget(item)
            if (item.data(Qt.ItemDataRole.UserRole) not in wanted and widget is not None
                    and focused is not None and (focused is widget or widget.isAncestorOf(focused))):
                # Transfer focus before removal; Qt must not pick the next row.
                # Emit outside the signal blocker used for the row transaction.
                self.release_focus()
                self.focus_exit_requested.emit()
                break
        updates_enabled = self.updatesEnabled()
        self.setUpdatesEnabled(False)
        try:
            with QSignalBlocker(self):
                for row in range(self.count() - 1, -1, -1):
                    item = self.item(row)
                    if item.data(Qt.ItemDataRole.UserRole) not in wanted:
                        remove_list_item(self, item)
                existing = {self.item(row).data(Qt.ItemDataRole.UserRole): self.item(row)
                            for row in range(self.count())}
                for row, (key, payload) in enumerate(rows):
                    item = existing.get(key)
                    if item is None:
                        item = QListWidgetItem()
                        item.setData(Qt.ItemDataRole.UserRole, key)
                        self.insertItem(row, item)
                    elif self.row(item) != row:
                        source = self.row(item)
                        destination = row + 1 if source < row else row
                        if not self.model().moveRows(QModelIndex(), source, 1, QModelIndex(), destination):
                            raise RuntimeError('Conversation list model could not move a row')
                    update_row(item, payload)
                if current_id is None or current_id not in wanted:
                    self.clear_navigation()
                self.doItemsLayout()
                self.verticalScrollBar().setValue(scroll)
        finally:
            self.setUpdatesEnabled(updates_enabled)
        selected_after = {item.data(Qt.ItemDataRole.UserRole) for item in self.selectedItems()}
        if selected_before != selected_after:
            self.itemSelectionChanged.emit()


class ConversationPage(QWidget):
    """Explicit page entry/exit policy, independent of window navigation."""

    def __init__(self, parent=None, *, scrollable=False, max_content_width=None):
        super().__init__(parent)
        self._max_content_width = (
            int(max_content_width) if max_content_width else None)
        self.content = QWidget(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.scroll_area = None
        self.scroll_fade = None
        if scrollable:
            area = QScrollArea(self)
            area.setWidgetResizable(True)
            area.setFrameShape(QScrollArea.Shape.NoFrame)
            area.setWidget(self.content)
            layout.addWidget(area)
            self.scroll_area = area
            self.scroll_fade = ScrollEdgeFade(area)
        else:
            layout.addWidget(self.content)
            if self._max_content_width:
                layout.setAlignment(
                    self.content, Qt.AlignmentFlag.AlignHCenter)
        self.conversation_list = None
        self.default_focus = None
        self._selection_actions = ()
        self._app = None
        self._filter_installed = False
        self._quit_hook_installed = False
        # The app-wide filter exists only to dismiss a selection when the reader
        # clicks elsewhere on the page. Installing it permanently makes every
        # application event pay a Python callback, which is measurable during
        # transcript layout and scrolling. Arm it only while a row is selected.
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.timeout.connect(self._sync_selection_filter)

    def resizeEvent(self, event):
        if self._max_content_width:
            self.content.setFixedWidth(
                min(self._max_content_width, max(0, self.width())))
        super().resizeEvent(event)

    def bind_list(self, conversation_list, default_focus, *, selection_actions=()):
        self.conversation_list = conversation_list
        self.default_focus = default_focus
        self._selection_actions = tuple(selection_actions)
        conversation_list.focus_exit_requested.connect(self._focus_default)
        conversation_list.itemSelectionChanged.connect(self._schedule_selection_filter)
        conversation_list.currentItemChanged.connect(self._schedule_selection_filter)
        self._app = QApplication.instance()
        self._sync_selection_filter()

    def _selection_active(self):
        view = self.conversation_list
        if view is None:
            return False
        return bool(view.selectedItems() or view.currentIndex().isValid())

    def _schedule_selection_filter(self, *_args):
        if not self._filter_timer.isActive():
            self._filter_timer.start(0)

    def _sync_selection_filter(self):
        app = self._app
        if app is None:
            return
        wanted = self.isVisible() and self._selection_active()
        if wanted and not self._filter_installed:
            app.installEventFilter(self)
            self._filter_installed = True
            if not self._quit_hook_installed:
                # Remove the filter while the QObject wrappers are still valid
                # when the application shuts down without closing the page.
                app.aboutToQuit.connect(self._remove_app_filter)
                self._quit_hook_installed = True
        elif not wanted and self._filter_installed:
            self._filter_installed = False
            try:
                app.removeEventFilter(self)
            except RuntimeError:
                # Qt may have destroyed the application wrapper already.
                pass

    def showEvent(self, event):
        super().showEvent(event)
        self._schedule_selection_filter()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._schedule_selection_filter()


    def _remove_app_filter(self):
        if not self._filter_installed:
            return
        self._filter_installed = False
        app, self._app = self._app, None
        if app is not None:
            try:
                app.removeEventFilter(self)
            except RuntimeError:
                # Qt may have destroyed the application wrapper already.
                pass

    def closeEvent(self, event):
        # QApplication owns the global filter registration. Remove it while
        # the QObject wrappers are still alive, before Qt/Python teardown.
        self._remove_app_filter()
        super().closeEvent(event)

    def eventFilter(self, watched, event):
        try:
            if (event.type() == QEvent.Type.MouseButtonPress
                    and event.button() == Qt.MouseButton.LeftButton
                    and self.isVisible() and isinstance(watched, QWidget)
                    and (watched is self or self.isAncestorOf(watched))):
                view = self.conversation_list
                inside_list = watched is view or view.isAncestorOf(watched)
                selection_action = any(watched is action or action.isAncestorOf(watched)
                                       for action in self._selection_actions)
                if (not inside_list and not selection_action
                        and (view.selectedItems() or view.currentIndex().isValid())):
                    # Let the original click continue, including focus on search and filters.
                    view.dismiss_interaction()
            return super().eventFilter(watched, event)
        except RuntimeError:
            # During interpreter shutdown PySide may invalidate the C++ event
            # or receiver while Python still holds the override callback.
            return False


    def _focus_default(self):
        self.default_focus.setFocus(Qt.FocusReason.OtherFocusReason)

    def enter(self):
        if self.default_focus is not None:
            self._focus_default()
        if self.conversation_list is not None:
            self.conversation_list.clear_navigation()

    def leave(self):
        if self.conversation_list is not None:
            self.conversation_list.release_focus()

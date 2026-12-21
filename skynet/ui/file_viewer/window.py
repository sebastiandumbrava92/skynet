"""Modeless read-only file and revision viewer window."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QPushButton,
    QSizeGrip,
    QTabWidget,
    QVBoxLayout,
)

from skynet.ui.file_viewer.tab import (
    FileViewerTab as FileViewerTab,
)
from skynet.ui.shared.theme import (
    color,
    icon,
    theme_name,
    theme_palette,
)
from skynet.ui.shared.widgets.components import refresh_theme_icons
from skynet.ui.shared.window_chrome import install_window_chrome


class FileViewerWindow(QDialog):
    """One reusable modeless window with one tab per open file."""

    open_external = Signal(str)
    open_external_at = Signal(str, int)
    reload_requested = Signal(str, str, str)
    reopen_requested = Signal(str, str, str, str, object)
    recent_requested = Signal(str, str, str)
    chat_text_requested = Signal(str)
    reveal_in_chat_requested = Signal(str, int)
    tabs_changed = Signal()
    closed = Signal()

    def __init__(self, host=None, parent=None):
        super().__init__(parent)
        self.host = host
        self.setObjectName("fileViewerWindow")
        self.setWindowTitle("File Viewer — Skynet")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setModal(False)
        self.setSizeGripEnabled(False)
        self.resize(1080, 760)
        self.setMinimumSize(760, 520)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self._default_tab_state = {}
        self._recent_files = []
        self._theme_name = theme_name()
        self.size_grip = QSizeGrip(self)
        self.size_grip.setObjectName("fileViewerSizeGrip")
        self.size_grip.setFixedSize(18, 18)
        self.size_grip.setToolTip("Resize window")
        self.size_grip.setAccessibleName("Resize File Viewer window")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        install_window_chrome(self)
        header = QHBoxLayout()
        header.setSpacing(8)
        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        self.title = QLabel("File Viewer")
        self.title.setObjectName("fileViewerTitle")
        self.meta = QLabel("Read-only file and revision viewer")
        self.meta.setObjectName("fileViewerMeta")
        title_box.addWidget(self.title)
        title_box.addWidget(self.meta)
        header.addLayout(title_box, 1)
        self.tabs_button = QPushButton()
        self.tabs_button.setObjectName("quiet")
        self.tabs_button.setIcon(icon("layers", color("text_muted"), 13))
        self.tabs_button.setToolTip("Open tabs")
        self.tabs_button.setAccessibleName("Open tabs")
        self.tabs_button.setEnabled(False)
        self.tabs_button.clicked.connect(self._show_tabs_menu)
        header.addWidget(self.tabs_button)
        self.recent_button = QPushButton()
        self.recent_button.setObjectName("quiet")
        self.recent_button.setIcon(icon("folder", color("text_muted"), 13))
        self.recent_button.setToolTip("Recent files")
        self.recent_button.setAccessibleName("Recent files")
        self.recent_button.setEnabled(False)
        self.recent_button.clicked.connect(self._show_recent_menu)
        header.addWidget(self.recent_button)
        layout.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("fileViewerTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.tabBar().setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabs.tabBar().customContextMenuRequested.connect(
            self._tab_context_menu)
        self.tabs.tabCloseRequested.connect(self._close_tab)
        layout.addWidget(self.tabs, 1)
        self._closed_tabs = []
        self._tab_use_order = []
        self.tabs.currentChanged.connect(self._tab_activated)
        self.tabs_changed.connect(self._sync_tabs_button)

        self.close_shortcut = QShortcut(QKeySequence("Ctrl+W"), self)
        self.close_shortcut.activated.connect(self._close_current_tab)
        self.find_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        self.find_shortcut.activated.connect(self._focus_find)
        self._shortcuts = []
        self._bind_shortcut("F3", lambda: self._find_in_tab(False))
        self._bind_shortcut("Shift+F3", lambda: self._find_in_tab(True))
        self._bind_shortcut("Alt+Left", lambda: self._navigate_tab_revision(-1))
        self._bind_shortcut("Alt+Right", lambda: self._navigate_tab_revision(1))
        self._bind_shortcut("Alt+Up", lambda: self._navigate_tab_change(-1))
        self._bind_shortcut("Alt+Down", lambda: self._navigate_tab_change(1))
        self._bind_shortcut("Ctrl+G", self._go_to_line)
        self._bind_shortcut("Ctrl+Home", self._go_to_start)
        self._bind_shortcut("Ctrl+End", self._go_to_end)
        for sequence in ("Ctrl++", "Ctrl+=", "Ctrl+Shift+="):
            self._bind_shortcut(
                sequence, lambda: self._adjust_tab_font_size(1))
        for sequence in ("Ctrl+-", "Ctrl+_"):
            self._bind_shortcut(
                sequence, lambda: self._adjust_tab_font_size(-1))
        self._bind_shortcut("Escape", self._close_find)
        self._bind_shortcut("Ctrl+Shift+T", self._reopen_closed_tab)
        self._bind_shortcut("Ctrl+Tab", lambda: self._cycle_tab(1),
                            context=Qt.ShortcutContext.ApplicationShortcut)
        self._bind_shortcut("Ctrl+Shift+Tab", lambda: self._cycle_tab(-1),
                            context=Qt.ShortcutContext.ApplicationShortcut)
        self._bind_shortcut("Ctrl+PageDown", lambda: self._cycle_tab(1))
        self._bind_shortcut("Ctrl+PageUp", lambda: self._cycle_tab(-1))

    def _bind_shortcut(self, sequence, callback, *, context=None):
        shortcut = QShortcut(QKeySequence(sequence), self)
        if context is not None:
            shortcut.setContext(context)
        shortcut.activated.connect(callback)
        self._shortcuts.append(shortcut)

    def _current_file_tab(self):
        widget = self.tabs.currentWidget()
        return widget if isinstance(widget, FileViewerTab) else None

    def _find_in_tab(self, backward=False):
        tab = self._current_file_tab()
        if tab is not None:
            tab.find(backward)

    def _navigate_tab_revision(self, delta):
        tab = self._current_file_tab()
        if tab is not None:
            tab.navigate_revision(delta)

    def _navigate_tab_change(self, delta):
        tab = self._current_file_tab()
        if tab is None:
            return
        if tab.mode != "changes" and tab.change_count:
            tab.set_mode("changes")
        tab.navigate_change(delta)

    def _go_to_line(self):
        tab = self._current_file_tab()
        if tab is None:
            return
        current = tab.text.textCursor().blockNumber() + 1
        maximum = max(1, tab.text.blockCount())
        value, accepted = QInputDialog.getInt(
            tab, "Go to line", f"Line number (1–{maximum}):",
            current, 1, maximum, 1)
        if accepted:
            tab.go_to_line(value)
            tab.text.setFocus()

    def _go_to_start(self):
        tab = self._current_file_tab()
        if tab is not None:
            tab.go_to_start()

    def _go_to_end(self):
        tab = self._current_file_tab()
        if tab is not None:
            tab.go_to_end()

    def _adjust_tab_font_size(self, delta):
        tab = self._current_file_tab()
        if tab is not None:
            tab.adjust_font_size(delta)

    def _close_find(self):
        tab = self._current_file_tab()
        if tab is not None:
            tab.close_find()

    def _file_tab(self, path, absolute_path=""):
        key = str(absolute_path or path)
        return next(
            (item for item in self._tabs()
             if (item.absolute_path or item.path) == key),
            None,
        )

    def _ensure_file_tab(self, path, absolute_path=""):
        tab = self._file_tab(path, absolute_path)
        if tab is not None:
            return tab
        tab = FileViewerTab(self)
        tab.open_external.connect(self.open_external.emit)
        tab.open_external_at.connect(self.open_external_at.emit)
        tab.reload_requested.connect(self.reload_requested.emit)
        tab.chat_text_requested.connect(self.chat_text_requested.emit)
        tab.reveal_in_chat_requested.connect(
            self.reveal_in_chat_requested.emit)
        tab.text.tab_switch_requested.connect(self._cycle_tab)
        if self._default_tab_state:
            tab.restore_state(self._default_tab_state)
        self.tabs.addTab(tab, Path(path).name or "File")
        self.tabs.setTabToolTip(
            self.tabs.indexOf(tab), str(absolute_path or path))
        self._tab_use_order.append(tab)
        return tab

    def _sync_window_title(self, path):
        self.setWindowTitle(
            f"File Viewer — {Path(path).name or path} — Skynet")

    def open_file(
        self,
        path,
        *,
        history,
        current_text,
        focus_event_id="",
        error="",
        external=False,
        absolute_path="",
        root="",
        current_truncated=False,
        drift=False,
        chat_id="",
    ):
        path = str(path or "")
        tab = self._ensure_file_tab(path, absolute_path)
        tab.set_content(
            path,
            history,
            current_text,
            focus_event_id=focus_event_id,
            error=error,
            external=external,
            absolute_path=absolute_path,
            root=root,
            current_truncated=current_truncated,
            drift=drift,
            chat_id=chat_id,
        )
        self._sync_tab_icon(tab)
        self.tabs.setCurrentWidget(tab)
        self._touch_tab(tab)
        self._sync_window_title(path)
        self.tabs_changed.emit()
        return tab

    def open_pending(self, path, *, absolute_path="", root="", external=False,
                     chat_id=""):
        """Show a tab immediately while its snapshot loads in the background."""
        path = str(path or "")
        tab = self._ensure_file_tab(path, absolute_path)
        tab.set_loading(
            path,
            absolute_path=absolute_path,
            root=root,
            external=external,
            chat_id=chat_id,
        )
        self._sync_tab_icon(tab)
        self.tabs.setCurrentWidget(tab)
        self._touch_tab(tab)
        self._sync_window_title(path)
        self.tabs_changed.emit()
        return tab

    def fill_file(
        self,
        path,
        *,
        history,
        current_text,
        focus_event_id="",
        error="",
        external=False,
        absolute_path="",
        root="",
        current_truncated=False,
        drift=False,
        chat_id="",
    ):
        """Fill an already-open tab without changing the active tab."""
        path = str(path or "")
        tab = self._file_tab(path, absolute_path)
        if tab is None:
            return None
        tab.set_content(
            path,
            history,
            current_text,
            focus_event_id=focus_event_id,
            error=error,
            external=external,
            absolute_path=absolute_path,
            root=root,
            current_truncated=current_truncated,
            drift=drift,
            chat_id=chat_id,
        )
        self._sync_tab_icon(tab)
        if self.tabs.currentWidget() is tab:
            self._sync_window_title(path)
        return tab

    def fail_file(self, path, message, *, absolute_path=""):
        """Show a load failure in an existing tab."""
        path = str(path or "")
        tab = self._file_tab(path, absolute_path)
        if tab is None:
            return None
        tab.set_load_error(message)
        self._sync_tab_icon(tab)
        if self.tabs.currentWidget() is tab:
            self._sync_window_title(path)
        return tab

    def refresh_file(
        self,
        path,
        *,
        history,
        current_text,
        error="",
        external=False,
        absolute_path="",
        root="",
        current_truncated=False,
        drift=False,
        chat_id="",
    ):
        """Update an already-open tab without changing the active tab."""
        path = str(path or "")
        tab = self._file_tab(path, absolute_path)
        if tab is None:
            return None
        tab.refresh_content(
            path,
            history,
            current_text,
            error=error,
            external=external,
            absolute_path=absolute_path,
            root=root,
            current_truncated=current_truncated,
            drift=drift,
            chat_id=chat_id,
        )
        self._sync_tab_icon(tab)
        if self.tabs.currentWidget() is tab:
            self._sync_window_title(path)
        return tab

    def _tabs(self):
        return [
            self.tabs.widget(index)
            for index in range(self.tabs.count())
            if isinstance(self.tabs.widget(index), FileViewerTab)
        ]

    def _touch_tab(self, tab):
        if tab is None:
            return
        try:
            self._tab_use_order.remove(tab)
        except ValueError:
            pass
        self._tab_use_order.append(tab)

    def _cycle_tab(self, delta):
        count = self.tabs.count()
        if count < 2:
            return
        self.tabs.setCurrentIndex(
            (self.tabs.currentIndex() + int(delta)) % count)

    def _sync_tab_icon(self, tab):
        index = self.tabs.indexOf(tab)
        if index < 0:
            return
        if tab.error:
            name, tone = "alert", "danger"
        elif tab.drift:
            name, tone = "alert", "warning"
        elif tab.current_truncated:
            name, tone = "file", "text_muted"
        else:
            self.tabs.setTabIcon(index, QIcon())
            return
        self.tabs.setTabIcon(index, icon(name, color(tone), 12))

    def _tab_activated(self, index):
        tab = self.tabs.widget(index)
        if not isinstance(tab, FileViewerTab):
            return
        self._touch_tab(tab)
        if tab.released:
            self.reload_requested.emit(
                tab.absolute_path or tab.path, tab.path, "")

    def release_for_budget(self, limit_bytes):
        """Release least-recently-used tab content over ``limit_bytes``."""
        limit = max(0, int(limit_bytes))
        tabs = self._tabs()
        total = sum(tab.content_bytes for tab in tabs)
        if total <= limit:
            return []
        current = self.tabs.currentWidget()
        released = []
        for tab in list(self._tab_use_order):
            if total <= limit:
                break
            if tab not in tabs or tab is current or tab.released:
                continue
            if tab.loading or tab.content_bytes <= 0:
                continue
            size = tab.content_bytes
            if tab.release_content():
                total -= size
                released.append(tab)
        return released

    def _close_tab(self, index):
        widget = self.tabs.widget(index)
        if widget is None:
            return
        if isinstance(widget, FileViewerTab):
            self._closed_tabs.append((
                widget.absolute_path or widget.path,
                widget.path,
                widget.current_event_id(),
                widget.chat_id,
                widget.save_state(),
            ))
            self._closed_tabs = self._closed_tabs[-10:]
        self.tabs.removeTab(index)
        try:
            self._tab_use_order.remove(widget)
        except ValueError:
            pass
        widget.deleteLater()
        self.tabs_changed.emit()
        if self.tabs.count() == 0:
            self.hide()
            self.closed.emit()

    def _close_current_tab(self):
        index = self.tabs.currentIndex()
        if index >= 0:
            self._close_tab(index)

    def _tab_context_menu(self, pos):
        index = self.tabs.tabBar().tabAt(pos)
        menu = self._build_tab_context_menu(index)
        menu.exec(self.tabs.tabBar().mapToGlobal(pos))

    def _build_tab_context_menu(self, index):
        menu = QMenu(self)
        tab = self.tabs.widget(index) if index >= 0 else None
        if isinstance(tab, FileViewerTab):
            close = menu.addAction("Close")
            close.triggered.connect(lambda *_: self._close_tab_widget(tab))
            close_others = menu.addAction("Close other tabs")
            close_others.setEnabled(self.tabs.count() > 1)
            close_others.triggered.connect(
                lambda *_: self._close_other_tabs(tab))
            close_right = menu.addAction("Close tabs to the right")
            close_right.setEnabled(index < self.tabs.count() - 1)
            close_right.triggered.connect(
                lambda *_: self._close_tabs_to_right(tab))
            copy_path = menu.addAction("Copy path")
            copy_path.setEnabled(bool(tab.path or tab.absolute_path))
            copy_path.triggered.connect(
                lambda *_: QGuiApplication.clipboard().setText(
                    tab.path or tab.absolute_path))
            menu.addSeparator()
        reopen = menu.addAction("Reopen closed tab")
        reopen.setEnabled(bool(self._closed_tabs))
        reopen.triggered.connect(self._reopen_closed_tab)
        return menu

    def _close_tab_widget(self, tab):
        index = self.tabs.indexOf(tab)
        if index >= 0:
            self._close_tab(index)

    def _close_other_tabs(self, tab):
        for index in range(self.tabs.count() - 1, -1, -1):
            if self.tabs.widget(index) is not tab:
                self._close_tab(index)

    def _close_tabs_to_right(self, tab):
        index = self.tabs.indexOf(tab)
        if index < 0:
            return
        for other in range(self.tabs.count() - 1, index, -1):
            self._close_tab(other)

    def _reopen_closed_tab(self):
        if not self._closed_tabs:
            return
        absolute_path, path, event_id, chat_id, state = self._closed_tabs.pop()
        self.reopen_requested.emit(
            absolute_path, path, event_id, chat_id, state)

    def _focus_find(self):
        tab = self._current_file_tab()
        if tab is not None:
            tab.focus_find()

    def set_new_tab_defaults(self, state):
        """Merge preferences applied to newly created tabs."""
        if isinstance(state, dict):
            self._default_tab_state.update(state)

    def apply_theme(self, *, force=False):
        name = theme_name()
        if not force and name == self._theme_name:
            return
        self._theme_name = name
        self.setPalette(theme_palette(name))
        refresh_theme_icons(self)
        for tab in self._tabs():
            tab.apply_theme()
            self._sync_tab_icon(tab)
        self.tabs_button.setIcon(icon("layers", color("text_muted"), 13))
        self.recent_button.setIcon(icon("folder", color("text_muted"), 13))

    def set_recent_files(self, entries):
        self._recent_files = [
            dict(entry) for entry in (entries or [])
            if isinstance(entry, dict)
            and (entry.get("absolute_path") or entry.get("path"))
        ]
        self.recent_button.setEnabled(bool(self._recent_files))

    def _sync_tabs_button(self):
        count = self.tabs.count()
        self.tabs_button.setEnabled(count > 0)
        label = f"Open tabs ({count})" if count else "Open tabs"
        self.tabs_button.setToolTip(label)
        self.tabs_button.setAccessibleName(label)

    def _build_tabs_menu(self):
        menu = QMenu(self)
        for index in range(self.tabs.count()):
            tab = self.tabs.widget(index)
            text = self.tabs.tabText(index)
            if not text and isinstance(tab, FileViewerTab):
                text = Path(tab.path).name or tab.path or f"Tab {index + 1}"
            action = menu.addAction(text or f"Tab {index + 1}")
            action.setCheckable(True)
            action.setChecked(index == self.tabs.currentIndex())
            if isinstance(tab, FileViewerTab) and tab.path:
                action.setToolTip(tab.path)
            action.triggered.connect(
                lambda *_args, target=index: self.tabs.setCurrentIndex(target))
        return menu

    def _show_tabs_menu(self):
        if self.tabs.count() == 0:
            return
        menu = self._build_tabs_menu()
        menu.exec(
            self.tabs_button.mapToGlobal(
                self.tabs_button.rect().bottomLeft()))

    def _show_recent_menu(self):
        if not self._recent_files:
            return
        menu = QMenu(self)
        for entry in self._recent_files:
            label = entry.get("path") or entry.get("absolute_path")
            action = menu.addAction(str(label))
            action.triggered.connect(
                lambda *_args, item=entry: self._open_recent(item))
        menu.exec(
            self.recent_button.mapToGlobal(
                self.recent_button.rect().bottomLeft()))

    def _open_recent(self, entry):
        absolute = str(entry.get("absolute_path") or "")
        path = str(entry.get("path") or "")
        if not absolute and not path:
            return
        self.recent_requested.emit(
            absolute, path, str(entry.get("chat_id") or ""))

    def save_state(self):
        geometry = self.normalGeometry() if self.isMaximized() else self.geometry()
        current = self.tabs.currentWidget()
        tabs = []
        for tab in self._tabs():
            state = tab.save_state()
            state["absolute_path"] = tab.absolute_path
            state["path"] = tab.path
            state["chat_id"] = tab.chat_id
            tabs.append(state)
        return {
            "geometry": [
                int(geometry.x()),
                int(geometry.y()),
                int(geometry.width()),
                int(geometry.height()),
            ],
            "maximized": bool(self.isMaximized()),
            "tab": current.save_state() if isinstance(current, FileViewerTab) else {},
            "tabs": tabs,
            "current": self.tabs.currentIndex(),
        }

    def restore_state(self, state):
        state = state if isinstance(state, dict) else {}
        self._default_tab_state = state.get("tab") if isinstance(state.get("tab"), dict) else {}
        geometry = state.get("geometry")
        if isinstance(geometry, (list, tuple)) and len(geometry) == 4:
            try:
                x, y, width, height = (int(value) for value in geometry)
            except (TypeError, ValueError):
                pass
            else:
                if width >= self.minimumWidth() and height >= self.minimumHeight():
                    screen = QGuiApplication.screenAt(QPoint(x, y)) or self.screen()
                    if screen is not None:
                        area = screen.availableGeometry()
                        width = min(width, area.width())
                        height = min(height, area.height())
                        x = max(area.left(), min(x, area.right() - width + 1))
                        y = max(area.top(), min(y, area.bottom() - height + 1))
                    self.setGeometry(x, y, width, height)
        self._restore_maximized = bool(state.get("maximized", False))

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self._position_size_grip()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_size_grip()

    def _position_size_grip(self):
        grip = getattr(self, "size_grip", None)
        if grip is not None:
            grip.move(max(0, self.width() - grip.width()), max(0, self.height() - grip.height()))
            grip.raise_()

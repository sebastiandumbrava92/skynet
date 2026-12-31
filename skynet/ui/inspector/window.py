"""Modeless Inspect window shell."""

from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizeGrip,
    QTabWidget,
    QVBoxLayout,
)

from skynet.ui.inspector.activity import ActivityDashboard
from skynet.ui.inspector.changes import ChangesView
from skynet.ui.inspector.context import ContextView
from skynet.ui.inspector.request import RequestView
from skynet.ui.inspector.search import InspectorSearchDialog
from skynet.ui.inspector.shell import ShellView
from skynet.ui.inspector.subagents import SubagentsView
from skynet.ui.inspector.trace import TraceView
from skynet.ui.shared.theme import (
    color,
    icon,
    text_scale,
    theme_name,
    theme_palette,
)
from skynet.ui.shared.widgets.components import refresh_theme_icons
from skynet.ui.shared.window_chrome import install_window_chrome


class InspectorWindow(QDialog):
    """One reusable, non-modal window for activity, request, and file changes."""

    closed = Signal()
    hidden = Signal()
    follow_active = Signal()
    live_paused = Signal(bool)
    export_report_requested = Signal()
    conversation_export_requested = Signal()
    graph_export_requested = Signal()

    TABS = (
        "Activity", "Shell", "Graph", "Subagents", "Trace", "Request",
        "Context", "Files",
    )

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.setObjectName("inspectorWindow")
        self.setWindowTitle("Inspect — Skynet")
        # A QDialog's window type is not maximizable under several window
        # managers, even with the maximize hint. Promote it to a normal
        # top-level window so double-clicking the title bar works.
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
        self.resize(1040, 720)
        self.setMinimumSize(780, 620)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self._chat = {}
        self._chat_id = None
        self._request = None
        self._request_id = None
        self._profile = {}
        self._server_tasks = []
        self._pinned = False
        self._pin_label = ""
        self._paused = False
        self._dirty_tabs = set()
        self._chat_changed_tabs = set()
        self._applied_theme = None
        self.size_grip = QSizeGrip(self)
        self.size_grip.setObjectName("inspectorSizeGrip")
        self.size_grip.setFixedSize(18, 18)
        self.size_grip.setToolTip("Resize window")
        self.size_grip.setAccessibleName("Resize Inspect window")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)
        install_window_chrome(self)
        header = QHBoxLayout()
        header.setSpacing(8)
        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        self.title = QLabel("Inspect")
        self.title.setObjectName("inspectorTitle")
        self.meta = QLabel("")
        self.meta.setObjectName("inspectorMeta")
        self.meta.setWordWrap(True)
        title_box.addWidget(self.title)
        title_box.addWidget(self.meta)
        header.addLayout(title_box, 1)
        self.pin_badge = QLabel("")
        self.pin_badge.setObjectName("inspectorPin")
        self.pin_badge.hide()
        header.addWidget(self.pin_badge)
        self.pause_button = QPushButton("Pause live updates")
        self.pause_button.setObjectName("quiet")
        self.pause_button.setCheckable(True)
        self.pause_button.setIcon(icon("pause", color("text_muted"), 14))
        self.pause_button.setAccessibleName("Pause live Inspect updates")
        self.pause_button.setToolTip("Freeze live Inspect updates while keeping the window open")
        self.pause_button.toggled.connect(self._pause_toggled)
        header.addWidget(self.pause_button)
        self.search_button = QPushButton("Find")
        self.search_button.setObjectName("quiet")
        self.search_button.setIcon(icon("search", color("text_muted"), 14))
        self.search_button.setAccessibleName("Search all Inspect tabs")
        self.search_button.setToolTip(
            "Search activity, shell commands, subagents, traces, requests, "
            "files, and context (Ctrl+Shift+F)"
        )
        self.search_button.clicked.connect(self.open_search)
        header.addWidget(self.search_button)
        self.export_menu = QMenu(self)
        self.export_report_action = self.export_menu.addAction(
            icon("notes", color("text_muted"), 14), "Inspect report…"
        )
        self.export_report_action.triggered.connect(lambda: self.export_report_requested.emit())
        self.export_conversation_action = self.export_menu.addAction(
            icon("database", color("text_muted"), 14), "Conversation…"
        )
        self.export_conversation_action.triggered.connect(
            lambda: self.conversation_export_requested.emit()
        )
        self.export_graph_action = self.export_menu.addAction(
            icon("layers", color("text_muted"), 14), "Visible graph view…"
        )
        self.export_graph_action.setToolTip(
            "Export the graph as currently shown: current depth, expanded "
            "file stacks, and turn isolation. Search dimming is omitted.")
        self.export_graph_action.triggered.connect(lambda: self.graph_export_requested.emit())
        self.export_button = QPushButton("Export")
        self.export_button.setObjectName("quiet")
        self.export_button.setIcon(icon("notes", color("text_muted"), 14))
        self.export_button.setAccessibleName("Export from Inspect")
        self.export_button.setToolTip(
            "Export this conversation, an Inspect report, or the visible graph view")
        self.export_button.setMenu(self.export_menu)
        header.addWidget(self.export_button)
        self.follow_button = QPushButton("Follow active chat")
        self.follow_button.setObjectName("quiet")
        self.follow_button.setAccessibleName("Follow the active chat")
        self.follow_button.clicked.connect(lambda: self.follow_active.emit())
        self.follow_button.hide()
        header.addWidget(self.follow_button)
        layout.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("inspectorTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.activity = ActivityDashboard(host, self)
        self.shell = ShellView(host, self)
        self.graph = self._make_graph_view()
        self.subagents = SubagentsView(host, self)
        self.trace = TraceView(host, self)
        self.request = RequestView(host, self)
        self.context = ContextView(host, self)
        self.changes = ChangesView(host, self)
        self.tabs.addTab(self.activity, "Activity")
        self.tabs.addTab(self.shell, "Shell")
        self.tabs.addTab(self.graph, "Graph")
        self.tabs.addTab(self.subagents, "Subagents")
        self.tabs.addTab(self.trace, "Trace")
        self.tabs.addTab(self.request, "Request")
        self.tabs.addTab(self.context, "Context")
        self.tabs.addTab(self.changes, "Files")
        layout.addWidget(self.tabs, 1)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.search_shortcut = QShortcut(QKeySequence("Ctrl+Shift+F"), self)
        self.search_shortcut.activated.connect(self.open_search)

    def _make_graph_view(self):
        # Keep the vendored graphcore import out of module import time.
        from skynet.ui.inspector.graph import GraphView

        return GraphView(self.host, self)

    def _all_tab_views(self):
        return (
            self.activity,
            self.shell,
            self.graph,
            self.subagents,
            self.trace,
            self.request,
            self.context,
            self.changes,
        )

    def _sync_tab(self, widget):
        if widget is None:
            return
        chat_changed = widget in self._chat_changed_tabs
        dirty = widget in self._dirty_tabs
        if not chat_changed and not dirty:
            return
        self._chat_changed_tabs.discard(widget)
        self._dirty_tabs.discard(widget)
        if widget is self.activity:
            self.activity.set_chat(
                self._chat, request=self._request, request_id=self._request_id)
            self.activity.set_server_tasks(self._server_tasks)
        elif widget is self.shell:
            self.shell.set_chat(
                self._chat, request=self._request, request_id=self._request_id)
            self.shell.set_server_tasks(self._server_tasks)
        elif widget is self.graph:
            if chat_changed:
                self.graph.set_chat(
                    self._chat, request=self._request, request_id=self._request_id,
                    profile=self._profile)
            else:
                self.graph.update_chat(
                    self._chat, request=self._request, request_id=self._request_id,
                    profile=self._profile)
        elif widget is self.subagents:
            method = self.subagents.set_chat if chat_changed else self.subagents.update_chat
            method(self._chat, request=self._request, request_id=self._request_id)
        elif widget is self.trace:
            method = self.trace.set_chat if chat_changed else self.trace.update_chat
            method(self._chat, request=self._request, request_id=self._request_id)
        elif widget is self.request:
            method = self.request.set_chat if chat_changed else self.request.update_chat
            method(self._chat)
        elif widget is self.context:
            method = self.context.set_chat if chat_changed else self.context.update_chat
            method(
                self._chat, request=self._request, request_id=self._request_id,
                profile=self._profile)
        elif widget is self.changes:
            method = self.changes.set_chat if chat_changed else self.changes.update_chat
            method(self._chat, request=self._request, request_id=self._request_id)

    def set_chat(self, chat, request=None, request_id=None, profile=None):
        chat = chat if isinstance(chat, dict) else {}
        changed = chat.get("id") != self._chat_id
        self._chat_id = chat.get("id")
        self._chat = chat
        self._request = request
        self._request_id = request_id
        self._profile = profile if isinstance(profile, dict) else {}
        title = str(self._chat.get("title") or "Chat")
        self._update_header()
        self.setWindowTitle(f"Inspect — {title} — Skynet")
        all_views = self._all_tab_views()
        self._dirty_tabs.update(all_views)
        if changed:
            self._chat_changed_tabs.update(all_views)
        self._sync_tab(self.tabs.currentWidget())
        self._update_meta(request)

    def set_server_tasks(self, tasks):
        """Keep command views on the same server-task snapshot.

        Activity and Shell both render command entries, including OpenCode
        shell tasks.  Forwarding through the window prevents one tab from
        showing stale output after a task refresh or an output page load.
        """
        normalized = [
            task for task in tasks or [] if isinstance(task, dict)]
        if normalized == self._server_tasks:
            return
        self._server_tasks = normalized
        self.activity.set_server_tasks(self._server_tasks)
        self.shell.set_server_tasks(self._server_tasks)

    def set_pin(self, label="", pinned=False):
        self._pinned = bool(pinned)
        self._pin_label = str(label or "") if pinned else ""
        self.pin_badge.setText(f"Pinned to {self._pin_label}" if self._pin_label else "")
        self.pin_badge.setVisible(self._pinned)
        self.pin_badge.setAccessibleName(f"Inspecting {self._pin_label}" if self._pin_label else "")
        self.follow_button.setVisible(self._pinned)
        self._update_header()

    def _pause_toggled(self, paused):
        self._paused = bool(paused)
        self._update_pause_button()
        self._update_meta(self._request)
        self.live_paused.emit(self._paused)

    def set_paused(self, paused):
        paused = bool(paused)
        self._paused = paused
        self.pause_button.blockSignals(True)
        self.pause_button.setChecked(paused)
        self.pause_button.blockSignals(False)
        self._update_pause_button()
        self._update_meta(self._request)

    def _update_pause_button(self):
        self.pause_button.setText("Resume live updates" if self._paused else "Pause live updates")
        self.pause_button.setIcon(
            icon("play" if self._paused else "pause", color("text_muted"), 14)
        )
        self.pause_button.setAccessibleName(
            "Resume live Inspect updates" if self._paused else "Pause live Inspect updates"
        )

    def _update_header(self):
        if self._pinned and self._pin_label:
            self.title.setText(f"Inspect — {self._pin_label}")
            self.title.setAccessibleName(f"Inspect pinned to {self._pin_label}")
        else:
            self.title.setText("Inspect")
            self.title.setAccessibleName("Inspect")

    def _update_meta(self, request=None):
        parts = []
        if self._paused:
            parts.append("❚❚ Paused")
        elif request:
            parts.append("● Live")
        else:
            parts.append("Idle")
        model = str(self._chat.get("model") or "")
        if not model and isinstance(request, Mapping):
            model = str(request.get("model") or "")
        if model:
            parts.append(model)
        project = str(self._chat.get("project_root") or "")
        if project:
            parts.append(project)
        self.meta.setText(" · ".join(parts))
        self.set_live(bool(request))

    def set_live(self, active):
        # Pausing freezes updates; the meta line should not keep the live tint.
        value = "true" if bool(active) and not self._paused else "false"
        if self.meta.property("live") == value:
            return
        self.meta.setProperty("live", value)
        self.meta.style().unpolish(self.meta)
        self.meta.style().polish(self.meta)

    def select_lens(self, name):
        mapping = {
            "Activity": "Activity",
            "Shell": "Shell",
            "Commands": "Shell",
            "Terminal": "Shell",
            "Graph": "Graph",
            "Map": "Graph",
            "Action Graph": "Graph",
            "Agents": "Subagents",
            "Subagents": "Subagents",
            "Execution": "Trace",
            "Trace": "Trace",
            "Context": "Context",
            "Usage": "Context",
            "Request": "Request",
            "Changes": "Files",
            "Files": "Files",
            "Tasks": "Activity",
        }
        tab = mapping.get(str(name), "Activity")
        index = self.TABS.index(tab)
        self.tabs.setCurrentIndex(index)
        self._sync_tab(self.tabs.currentWidget())
        if str(name) == "Tasks":
            self.activity.focus_commands()

    def _tab_changed(self, _index):
        self._sync_tab(self.tabs.currentWidget())

    def apply_theme(self, *, force=False):
        token = (theme_name(), text_scale())
        if not force and self._applied_theme == token:
            return
        self._applied_theme = token
        self.setPalette(theme_palette(theme_name()))
        refresh_theme_icons(self)
        self.activity.apply_theme()
        self.shell.apply_theme()
        self.graph.apply_theme()
        self.subagents.apply_theme()
        self.trace.apply_theme()
        self.request.refresh()
        self.context.apply_theme()
        self.changes.apply_theme()
        self._update_pause_button()

    def _collect_search_documents(self, graph_documents=None):
        documents = []
        for view, tab in (
            (self.activity, "Activity"),
            (self.shell, "Shell"),
            (self.graph, "Graph"),
            (self.subagents, "Subagents"),
            (self.trace, "Trace"),
            (self.request, "Request"),
            (self.changes, "Files"),
            (self.context, "Context"),
        ):
            if view is self.graph and graph_documents is not None:
                found = graph_documents
            else:
                search = getattr(view, "search_documents", None)
                found = search() if callable(search) else []
            for document in found or []:
                if not isinstance(document, dict):
                    continue
                document = dict(document)
                document.setdefault("tab", tab)
                documents.append(document)
        return documents

    def search_documents(self):
        for view in self._all_tab_views():
            self._sync_tab(view)
        return self._collect_search_documents()

    def _show_search_dialog(self, graph_documents=None):
        dialog = InspectorSearchDialog(
            self, self._collect_search_documents(graph_documents))
        dialog.activated.connect(self._activate_search_result)
        dialog.exec()

    def open_search(self):
        for view in self._all_tab_views():
            self._sync_tab(view)
        graph = self.graph
        prepare = getattr(graph, "search_documents_async", None)
        if getattr(graph, "_chat", None) and callable(prepare):
            prepare(self._show_search_dialog)
        else:
            self._show_search_dialog()

    def _activate_search_result(self, result):
        if not isinstance(result, dict):
            return
        tab = str(result.get("tab") or "")
        key = str(result.get("key") or "")
        self.select_lens(tab)
        handlers = {
            "Activity": (self.activity, "focus_key"),
            "Shell": (self.shell, "focus_key"),
            "Graph": (self.graph, "focus_key"),
            "Subagents": (self.subagents, "focus_session"),
            "Trace": (self.trace, "focus_key"),
            "Request": (self.request, "focus_section"),
            "Files": (self.changes, "focus_key"),
            "Context": (self.context, "focus_key"),
        }
        view, name = handlers.get(tab, (None, ""))
        focus = getattr(view, name, None) if view is not None else None
        if key and callable(focus):
            focus(key)

    def activity_layout(self):
        return self.activity.column_state()

    def restore_activity_layout(self, state):
        self.activity.restore_column_state(state)

    def splitter_state(self):
        return {
            "activity": list(self.activity.split.sizes()),
            "changes": list(self.changes.split.sizes()),
        }

    def restore_splitter_state(self, state):
        if not isinstance(state, dict):
            return
        for key, splitter in (("activity", self.activity.split), ("changes", self.changes.split)):
            sizes = state.get(key)
            if not isinstance(sizes, (list, tuple)) or len(sizes) != 2:
                continue
            try:
                values = [int(value) for value in sizes]
            except (TypeError, ValueError):
                continue
            if sum(values) > 0 and all(value >= 0 for value in values):
                splitter.setSizes(values)

    def keyPressEvent(self, event: QKeyEvent):
        # Inspect is a modeless tool window, so Escape must not dismiss it the
        # way QDialog::keyPressEvent would. The Graph tab steps back through
        # its own Escape shortcut before the key ever reaches this method;
        # elsewhere there is nothing to cancel, so swallow the key.
        if event.key() == Qt.Key.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)

    def hideEvent(self, event):
        self.hidden.emit()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self._position_size_grip()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_size_grip()

    def _position_size_grip(self):
        grip = getattr(self, "size_grip", None)
        if grip is None:
            return
        grip.move(max(0, self.width() - grip.width()), max(0, self.height() - grip.height()))
        grip.raise_()

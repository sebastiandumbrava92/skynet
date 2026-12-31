"""Graph tab for the Inspect window."""

from __future__ import annotations

import html
import logging
from collections.abc import Mapping
from copy import deepcopy
from types import SimpleNamespace

from PySide6.QtCore import (
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QLabel,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

try:  # graphcore is vendored in the repository root.
    from graphcore.model.graph import Graph
    from skynet.graph import (
        build_chat_graph,
        conversation_stats,
        file_impact_nodes,
        group_expanded,
        request_signature,
        request_text,
        visible_node_ids,
    )
    from skynet.graph.layout import layout_conversation, stabilize_layout
    from skynet.graph.signature import value_digest
    from skynet.graph.viewstate import diff_paths
    from skynet.ui.inspector.graph_canvas import ChatGraphCanvas
    from skynet.ui.inspector.graph_drawer import GraphDetailDrawer
    from skynet.ui.inspector.graph_minimap import GraphMinimap
    from skynet.ui.inspector.graph_presenter import ChatGraphPresenter
    from skynet.ui.inspector.graph_theme import GraphTheme

    GRAPH_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised by the install-hint test
    Graph = None
    ChatGraphCanvas = None
    GraphDetailDrawer = None
    GraphMinimap = None
    build_chat_graph = None
    conversation_stats = None
    file_impact_nodes = None
    group_expanded = None
    request_signature = None
    request_text = None
    visible_node_ids = None
    layout_conversation = None
    stabilize_layout = None
    value_digest = None
    diff_paths = None
    ChatGraphPresenter = None
    GraphTheme = None
    GRAPH_AVAILABLE = False


from skynet.ui.inspector.graph_turn_strip import (
    _FAILED_STATES as _FAILED_STATES,
)

_ISSUE_STATES = _FAILED_STATES | frozenset({
    "waiting",
    "awaiting_approval",
    "waiting_for_approval",
})


from skynet.ui.inspector.graph_motion import GraphMotionMixin
from skynet.ui.inspector.graph_revisions import (
    _conversation_digest as _conversation_digest,
)
from skynet.ui.inspector.graph_revisions import (
    _event_revision as _event_revision,
)
from skynet.ui.inspector.graph_revisions import (
    _message_revision as _message_revision,
)
from skynet.ui.inspector.graph_revisions import (
    _steps_revision as _steps_revision,
)
from skynet.ui.inspector.graph_revisions import (
    _subagents_revision as _subagents_revision,
)
from skynet.ui.inspector.graph_search import GraphSearchMixin
from skynet.ui.inspector.graph_toolbar import (
    build_search_box,
    build_toolbar,
    build_turn_row,
    button,
)
from skynet.ui.inspector.graph_turn_strip import GraphTurnStrip
from skynet.ui.inspector.graph_viewport import (
    pan_to_scene_point,
    position_minimap,
    sync_minimap,
    sync_minimap_viewport,
)
from skynet.ui.shared.theme import color

log = logging.getLogger(__name__)


def _compute_graph_snapshot(
    chat, messages, request, message_offset, previous_positions,
    expanded_paths, depth, group_expansion,
):
    """Build and lay out a graph without touching Qt widgets.

    All arguments are snapshots captured on the GUI thread so live streaming
    updates cannot mutate the input while the worker is reading it.
    """
    graph = build_chat_graph(
        chat,
        messages,
        request=request,
        message_offset=message_offset,
    )
    for node in graph.nodes.values():
        if node.kind == "action_group":
            node.meta["detail_preview"] = depth >= 2
            node.meta["manual_expanded"] = group_expansion.get(node.id)
    manual_expansion = any(
        group_expansion.get(node.id, False)
        for node in graph.nodes.values()
        if node.kind == "action_group"
    )
    paths = set(expanded_paths)
    if paths or depth >= 2 or manual_expansion:
        layout_conversation(graph, paths)
    if previous_positions and depth < 2 and not manual_expansion:
        stabilize_layout(graph, previous_positions, paths)
    for node in graph.nodes.values():
        if node.kind == "diff" and node.meta.get("path"):
            node.meta["stack_expanded"] = (
                str(node.meta["path"]) in paths)
    return graph


def _compute_layout_snapshot(nodes, edges, expanded_paths):
    """Run the pure node layout over lightweight snapshots off-thread."""
    layout_nodes = {
        node_id: SimpleNamespace(
            id=node_id, kind=kind, meta=meta, x=float(x), y=float(y))
        for node_id, (kind, meta, x, y) in nodes.items()
    }
    layout_edges = [
        SimpleNamespace(
            id=edge_id, source=source, target=target, meta=dict(meta))
        for edge_id, source, target, meta in edges
    ]
    graph = SimpleNamespace(nodes=layout_nodes, edges=layout_edges)
    layout_conversation(graph, expanded_paths)
    positions = {
        node_id: (node.x, node.y)
        for node_id, node in layout_nodes.items()
    }
    routes = {
        edge.id: {
            key: edge.meta[key]
            for key in ("route", "gutter_y", "fade")
            if key in edge.meta
        }
        for edge in layout_edges
        if edge.meta.get("route") == "gutter"
    }
    return positions, routes


def available() -> bool:
    """Return whether graphcore and the graph builder can be imported."""
    return GRAPH_AVAILABLE


class GraphView(GraphSearchMixin, GraphMotionMixin, QWidget):
    """Render one conversation as a milestone-hub action graph."""

    show_in_chat = Signal(int)
    focus_message = Signal(int)
    show_event = Signal(str)
    focus_file = Signal(str)
    open_file = Signal(str)
    view_file = Signal(str, str)
    open_subagent = Signal(str)

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.setObjectName("inspectorGraphView")
        self.host = host
        self._chat = {}
        self._chat_id = ""
        self._request = None
        self._request_id = None
        self._profile = {}
        self._graph = None
        self._signature = None
        self._expanded_paths: set[str] = set()
        self._group_expansion: dict[str, bool] = {}
        self._selected_id = None
        self._graph_visible = False
        self._follow_live = False
        self._followed_turn = None
        self._enter_animations = []
        self._edge_animations = []
        self._depth_animations = []
        self._depth = 1
        self._fit_scale = None
        self._reset_fit_scale = False
        self._search_query = ""
        self._followed_turn_size = 0
        self._isolated_turn = None
        self._turn_strip = GraphTurnStrip(self)
        self._visible_cache = None
        self._message_offset = 0
        self._scope_choice: dict[str, int] = {}
        self._search_view_state = None
        self._search_selected_id = None
        self._search_moved_view = False
        self._impact_path = ""
        self._impact_ids: set[str] = set()
        run_read = getattr(host, "run_read", None)
        self.run_read = run_read if callable(run_read) else None
        self._build_token = 0
        self._build_running = False
        self._build_again = False
        self._build_callbacks = []
        self._next_build_callbacks = []
        self._message_snapshot_key = None
        self._message_snapshot = None
        self._request_snapshot_key = None
        self._request_snapshot = None
        self._request_steps_revision = None
        self._request_steps_snapshot = None
        self._request_events_revision = None
        self._request_events_snapshot = None
        self._request_subagents_revision = None
        self._request_subagents_snapshot = None
        self.drawer = None
        self.minimap = None
        self._build_timer = QTimer(self)
        self._build_timer.setSingleShot(True)
        self._build_timer.setInterval(250)
        self._build_timer.timeout.connect(self._build_async)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self._apply_search_debounced)
        self._build_ui()

    # -- construction -------------------------------------------------------

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        if not GRAPH_AVAILABLE:
            hint = QLabel(
                "The action graph could not load its bundled graphcore module. "
                "Reinstall Skynet or run it from the repository root so the "
                "top-level graphcore package is importable.",
                self,
            )
            hint.setWordWrap(True)
            hint.setObjectName("inspectorEmpty")
            layout.addWidget(hint, 1)
            self.canvas = None
            self._toolbar_widget = None
            return

        self._build_toolbar(layout)
        self._build_turn_row(layout)
        self._build_canvas(layout)

    def _build_toolbar(self, layout):
        build_toolbar(self, layout)

    def _build_search_box(self, toolbar_layout):
        build_search_box(self, toolbar_layout)

    def _build_turn_row(self, layout):
        build_turn_row(self, layout)

    def _build_canvas(self, layout):
        theme = GraphTheme()
        self.canvas = ChatGraphCanvas(
            Graph(name="", description=""),
            ChatGraphPresenter(theme),
            theme,
            self,
        )
        self.canvas.node_selected.connect(self._node_selected)
        self.canvas.node_activated.connect(self._node_activated)
        self.canvas.toggle_stack_requested.connect(self._toggle_stack)
        self.canvas.toggle_group_requested.connect(self._toggle_group_expansion)
        self.canvas.show_in_chat_requested.connect(self.show_in_chat.emit)
        self.canvas.focus_message_requested.connect(self.focus_message.emit)
        self.canvas.show_event_requested.connect(self.show_event.emit)
        self.canvas.focus_file_requested.connect(self.focus_file.emit)
        self.canvas.file_impact_requested.connect(self.set_file_impact)
        self.canvas.open_file_requested.connect(self.open_file.emit)
        self.canvas.view_file_requested.connect(self.view_file.emit)
        self.canvas.open_subagent_requested.connect(self.open_subagent.emit)
        self.canvas.tidy_requested.connect(self._tidy)
        self.canvas.zoom_changed.connect(self._zoom_changed)

        self.drawer = GraphDetailDrawer(self)
        self.drawer.closed.connect(self._drawer_closed)
        self.drawer.impact_requested.connect(self.set_file_impact)
        self.drawer.view_file_requested.connect(self.view_file.emit)
        self.drawer.show_in_chat_requested.connect(self.show_in_chat.emit)
        self.drawer.show_event_requested.connect(self.show_event.emit)
        self.drawer.focus_message_requested.connect(self.focus_message.emit)
        self.drawer.focus_file_requested.connect(self.focus_file.emit)
        self.drawer.open_file_requested.connect(self.open_file.emit)
        self.drawer.open_subagent_requested.connect(self.open_subagent.emit)
        self.drawer.center_node_requested.connect(self._center_node)
        self.drawer.node_navigation_requested.connect(self._navigate_to_node)
        self.drawer.hide()

        self.canvas_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.canvas_splitter.setObjectName("graphCanvasSplitter")
        self.canvas_splitter.setChildrenCollapsible(False)
        self.canvas_splitter.addWidget(self.canvas)
        self.canvas_splitter.addWidget(self.drawer)
        self.canvas_splitter.setStretchFactor(0, 1)
        self.canvas_splitter.setStretchFactor(1, 0)
        self.canvas_splitter.setSizes([720, 340])
        self.canvas_splitter.splitterMoved.connect(self._on_canvas_viewport_changed)
        layout.addWidget(self.canvas_splitter, 1)

        # Parent to the QGraphicsView itself (not viewport()) so scrolling never
        # translates the overlay out of view.
        self.minimap = GraphMinimap(self.canvas)
        self.minimap.pan_requested.connect(
            lambda x, y: pan_to_scene_point(self, x, y))
        self.canvas.viewport().installEventFilter(self)
        self.canvas.horizontalScrollBar().valueChanged.connect(
            lambda *_: sync_minimap_viewport(self))
        self.canvas.verticalScrollBar().valueChanged.connect(
            lambda *_: sync_minimap_viewport(self))
        self.escape_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.escape_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.escape_shortcut.activated.connect(self._step_back)
        position_minimap(self)
        self._sync_altitude_bar()

    def _button(self, text, callback):
        return button(self, text, callback)

    def _message_limit(self):
        combo = getattr(self, "scope_combo", None)
        if combo is None:
            return 0
        try:
            return max(0, int(combo.currentData() or 0))
        except (TypeError, ValueError):
            return 0

    def _messages_for_graph(self):
        """Return the scoped message window and its absolute start index."""
        messages = self._chat.get("messages") or []
        if not isinstance(messages, list):
            return [], 0
        total = len(messages)
        limit = self._message_limit()
        if limit and total > limit:
            start = total - limit
            window = getattr(messages, "window", None)
            if callable(window):
                selected = window(start, total)
            else:
                selected = messages[start:total]
            selected = [
                message for message in selected if isinstance(message, dict)
            ]
            # Start on a prompt when possible so the scoped graph does not open
            # with an orphaned assistant milestone.
            drop = next(
                (index for index, message in enumerate(selected)
                 if message.get("role") == "user"),
                0,
            )
            if 0 < drop < len(selected):
                start += drop
                selected = selected[drop:]
            return selected, start
        return [
            message for message in messages if isinstance(message, dict)
        ], 0

    def _scope_value(self):
        combo = getattr(self, "scope_combo", None)
        if combo is None:
            return None
        try:
            return int(combo.currentData())
        except (TypeError, ValueError):
            return None

    def _remember_scope(self, value):
        try:
            value = int(value)
        except (TypeError, ValueError):
            return
        chat_id = str(self._chat_id or "")
        if not chat_id:
            return
        self._scope_choice[chat_id] = value
        if len(self._scope_choice) <= 64:
            return
        for key in list(self._scope_choice):
            if key == chat_id:
                continue
            del self._scope_choice[key]
            if len(self._scope_choice) <= 64:
                break

    def _apply_scope_default(self, chat):
        combo = getattr(self, "scope_combo", None)
        if combo is None:
            return
        chat_id = str(chat.get("id") or "") if isinstance(chat, dict) else ""
        remembered = self._scope_choice.get(chat_id) if chat_id else None
        index = combo.findData(remembered) if remembered is not None else -1
        if index < 0:
            messages = chat.get("messages") if isinstance(chat, dict) else None
            paged = getattr(messages, "complete", None) is False
            index = 0 if paged else 1
        if combo.currentIndex() == index:
            return
        combo.blockSignals(True)
        combo.setCurrentIndex(index)
        combo.blockSignals(False)

    def _scope_changed(self, _index):
        self._remember_scope(self._scope_value())
        self._signature = None
        self._fit_scale = None
        if self.isVisible() and self._chat:
            # A scope change can materially resize the graph. Fit after the
            # rebuild so the user does not land in empty space.
            self._build_async(
                force=True,
                after=lambda: QTimer.singleShot(0, self, self._fit))

    def _update_stats(self):
        label = getattr(self, "stats_label", None)
        if label is None:
            return
        if self._graph is None or conversation_stats is None:
            label.setText("")
            return
        stats = conversation_stats(self._graph)
        errors = sum(
            1 for node in self._graph.nodes.values()
            if str(
                node.meta.get("state") or node.meta.get("status") or ""
            ).strip().lower() in _FAILED_STATES
        )
        parts = [
            f"{stats['turns']} turn{'s' if stats['turns'] != 1 else ''}",
            f"{stats['actions']} action{'s' if stats['actions'] != 1 else ''}",
            f"{stats['files']} file{'s' if stats['files'] != 1 else ''}",
        ]
        if self._message_offset > 0:
            parts.insert(0, "recent window")
        if errors:
            parts.append(f"{errors} error{'s' if errors != 1 else ''}")
        label.setText(" · ".join(parts))

    # -- turn navigator -----------------------------------------------------

    def _turn_summaries(self):
        return self._turn_strip._turn_summaries()

    def _sync_turn_selection(self):
        self._turn_strip._sync_turn_selection()

    def _sync_turn_strip(self):
        self._turn_strip._sync_turn_strip()

    def _turn_chip_clicked(self, button_id):
        self._turn_strip._turn_chip_clicked(button_id)

    def _set_isolated_turn(self, turn):
        self._turn_strip._set_isolated_turn(turn)

    # -- public contract ----------------------------------------------------

    def set_chat(self, chat, request=None, request_id=None, profile=None):
        self._set_chat_values(chat, request, request_id, profile)
        if self.isVisible():
            self._schedule_build()

    def update_chat(self, chat, request=None, request_id=None, profile=None):
        self._set_chat_values(chat, request, request_id, profile)
        if self.isVisible():
            self._schedule_build()

    def _set_chat_values(self, chat, request, request_id, profile):
        chat = chat if isinstance(chat, dict) else {}
        new_id = str(chat.get("id") or "")
        if new_id != self._chat_id:
            self._chat_id = new_id
            self._reset_graph()
        self._chat = chat
        self._apply_scope_default(chat)
        self._request = request if isinstance(request, Mapping) else None
        self._request_id = request_id
        self._profile = profile if isinstance(profile, dict) else {}

    def showEvent(self, event):
        super().showEvent(event)
        position_minimap(self)
        if not self._graph_visible:
            self._graph_visible = True
            self._schedule_build()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        position_minimap(self)
        sync_minimap(self)

    def eventFilter(self, watched, event):
        if (self.canvas is not None
                and watched is self.canvas.viewport()
                and event.type().name in ("Resize", "Show")):
            position_minimap(self)
            sync_minimap_viewport(self)
        return super().eventFilter(watched, event)

    def _on_canvas_viewport_changed(self, *_args):
        position_minimap(self)
        sync_minimap_viewport(self)

    def hideEvent(self, event):
        self._graph_visible = False
        super().hideEvent(event)

    def apply_theme(self):
        if self.canvas is not None:
            # Card and grid colours are read live from the theme during paint,
            # but graphcore caches rendered cards at device resolution. A plain
            # viewport update would keep showing the previous theme until the
            # next graph rebuild, so invalidate those caches explicitly.
            self.canvas.refresh_theme()
        if self.drawer is not None:
            self.drawer.apply_theme()
        if self.minimap is not None:
            self.minimap.update()
        # The breadcrumb embeds theme colors in its rich text, so refresh it
        # instead of leaving the previous palette's link/separator colors.
        self._sync_altitude_bar()
        self.update()

    def _export_ready_graph(self, path):
        if not GRAPH_AVAILABLE or self.canvas is None:
            return False
        if self._graph is None or not self._graph.nodes:
            return False
        canvas = self.canvas
        node_filter = canvas._node_dim_filter
        edge_filter = canvas._edge_dim_filter
        search = str(getattr(canvas, "_search", "") or "")
        try:
            canvas.set_node_dim_filter(None)
            canvas.set_edge_dim_filter(None)
            canvas.set_search("")
            canvas.export_image(path)
        finally:
            canvas.set_search(search)
            canvas.set_edge_dim_filter(edge_filter)
            canvas.set_node_dim_filter(node_filter)
        return True

    def export_image(self, path):
        """Render the visible graph view to PNG, SVG, or PDF.

        The export matches the current structural view: semantic depth,
        expanded file stacks, and turn isolation. Transient search and other
        dimming are cleared so the artifact is readable, then restored.
        """
        if not GRAPH_AVAILABLE or self.canvas is None:
            return False
        if self._chat:
            # A live update may still be waiting on the rebuild timer. Export
            # must never write the previous graph.
            self._build_now(force=True)
        return self._export_ready_graph(path)

    def export_image_async(self, path, done):
        """Build in the background, then render the export on the GUI thread."""
        if not GRAPH_AVAILABLE or self.canvas is None:
            done(False, None)
            return

        def render():
            try:
                exported = self._export_ready_graph(path)
            except Exception as exc:
                log.debug("Graph export failed", exc_info=True)
                done(False, exc)
            else:
                done(exported, None)

        if self._chat:
            self._build_async(force=True, after=render)
        else:
            render()

    def clear(self):
        self._chat = {}
        self._chat_id = ""
        self._request = None
        self._request_id = None
        self._profile = {}
        self._reset_graph()

    def _reset_graph(self):
        self._build_token += 1
        self._build_running = False
        self._build_again = False
        self._build_callbacks = []
        self._next_build_callbacks = []
        self._message_snapshot_key = None
        self._message_snapshot = None
        self._request_snapshot_key = None
        self._request_snapshot = None
        self._request_steps_revision = None
        self._request_steps_snapshot = None
        self._request_events_revision = None
        self._request_events_snapshot = None
        self._request_subagents_revision = None
        self._request_subagents_snapshot = None
        self._discard_animations(
            self._enter_animations + self._edge_animations
            + self._depth_animations)
        self._enter_animations = []
        self._edge_animations = []
        self._depth_animations = []
        self._graph = None
        self._signature = None
        self._fit_scale = None
        self._depth = 1
        self._followed_turn = None
        self._followed_turn_size = 0
        self._isolated_turn = None
        self._visible_cache = None
        self._message_offset = 0
        self._search_query = ""
        self._search_view_state = None
        self._search_selected_id = None
        self._search_moved_view = False
        self._search_timer.stop()
        search_edit = getattr(self, "search_edit", None)
        if search_edit is not None:
            search_edit.blockSignals(True)
            search_edit.clear()
            search_edit.blockSignals(False)
        # A new chat starts with a clean, quiet toolbar. Do not run
        # _clear_search here: the canvas is about to be reset anyway.
        search_button = getattr(self, "search_button", None)
        if search_button is not None:
            search_button.blockSignals(True)
            search_button.setChecked(False)
            search_button.blockSignals(False)
        search_box = getattr(self, "search_box", None)
        if search_box is not None:
            search_box.hide()
        self._update_search_status()
        self._update_depth_button()
        self._expanded_paths.clear()
        self._group_expansion.clear()
        self._clear_selection()
        self._update_stats()
        self._sync_turn_strip()
        self.clear_file_impact()
        if self.drawer is not None:
            self.drawer.clear()
        if self.canvas is not None:
            self.canvas.cancel_motion()
            self.canvas.set_graph(Graph(name="", description=""), preserve_view=False)
        self._sync_altitude_bar()
        sync_minimap(self)

    def _clear_selection(self):
        """Forget the selected node and clear its canvas highlight."""
        self._selected_id = None
        if self.drawer is not None:
            self.drawer.clear()
        self._sync_altitude_bar()
        sync_minimap(self)
        canvas = self.canvas
        if canvas is None or not canvas.selected_node():
            return
        # Selecting None emits node_selected(""), which would re-enter this
        # method. Block that echo: the view state is already being cleared.
        canvas.blockSignals(True)
        try:
            canvas.select_node(None)
        except RuntimeError:
            pass
        finally:
            canvas.blockSignals(False)

    # -- semantic depth -----------------------------------------------------

    DEPTH_LABELS = ("Overview", "Actions", "Details")

    def _update_depth_button(self):
        button = getattr(self, "depth_button", None)
        if button is None:
            return
        label = self.DEPTH_LABELS[max(0, min(2, self._depth))]
        button.setText(f"Depth: {label}")
        button.setToolTip(
            "Graph detail level. Click to cycle; zoom in or out to reveal "
            "action groups and show their member previews. Double-click a "
            "group to expand its actions. File revisions stay visible at "
            "every level.")
        button.setAccessibleName(f"Graph depth: {label}")
        self._sync_altitude_bar()

    def _cycle_depth(self):
        self._set_depth((self._depth + 1) % 3, animate=True, refit=True)

    def _set_depth(self, level, *, animate=True, refit=False):
        level = max(0, min(2, int(level)))
        if level == self._depth:
            self._update_depth_button()
            return
        self._depth = level
        self._update_depth_button()
        self._apply_depth_meta()
        if self._graph is not None and self.canvas is not None:
            self._reflow()
        self._apply_visibility(animate=animate)
        if (self._selected_id is not None
                and self._selected_id not in self._visible_node_ids()):
            self._clear_selection()
        if refit:
            # Let the reflow's position animation settle before fitting.
            QTimer.singleShot(240, self, self._fit)

    def _apply_depth_meta(self, graph=None):
        graph = graph or self._graph
        if graph is None:
            return
        preview = self._depth >= 2
        for node in graph.nodes.values():
            if node.kind == "action_group":
                # Details adds a one-line member preview; opening the full
                # action list stays an explicit, per-group choice.
                node.meta["detail_preview"] = preview

    def _apply_expansion_meta(self, graph=None):
        graph = graph or self._graph
        if graph is None:
            return
        for node in graph.nodes.values():
            if node.kind == "action_group":
                node.meta["manual_expanded"] = self._group_expansion.get(node.id)

    def _toggle_group_expansion(self, node_id):
        if self._graph is None:
            return
        node = self._graph.nodes.get(str(node_id or ""))
        if node is None or node.kind != "action_group":
            return
        members = (node.meta or {}).get("members") or []
        if not members or group_expanded is None:
            return
        self._group_expansion[node.id] = not group_expanded(node.meta or {})
        self._apply_expansion_meta()
        self._reflow()
        self._apply_visibility(animate=True)

    def _visible_node_ids(self):
        if self._graph is None or visible_node_ids is None:
            return set()
        ids = visible_node_ids(self._graph, self._expanded_paths)
        # Edited files are part of the outcome of a turn, not a detail that
        # should require deep zoom. Hiding them until Details forced users to
        # zoom so far in that the rest of the graph stopped being navigable.
        allowed = {"prompt", "assistant", "agent", "diff"}
        if self._depth >= 1:
            allowed.add("action_group")
        return {
            node_id for node_id in ids
            if (self._graph.nodes.get(node_id) is not None
                and self._graph.nodes[node_id].kind in allowed
                and (
                    self._isolated_turn is None
                    or int(
                        (self._graph.nodes[node_id].meta or {}).get("turn")
                        or 0) == self._isolated_turn
                ))
        }

    def _zoom_changed(self, scale):
        try:
            scale = float(scale)
        except (TypeError, ValueError):
            return
        if scale <= 0.0:
            return
        if self._reset_fit_scale or self._fit_scale is None:
            self._fit_scale = scale
            self._reset_fit_scale = False
        else:
            ratio = scale / max(0.01, self._fit_scale)
            target = self._depth
            if ratio >= 2.05:
                target = 2
            elif ratio >= 1.4:
                target = 1
            elif ratio < 0.95:
                target = 0
            if self._depth == 2 and ratio < 1.55:
                target = 1
            if self._depth >= 1 and ratio < 0.95:
                target = 0
            if target != self._depth:
                self._set_depth(target, animate=True)
        sync_minimap_viewport(self)
    # -- building -----------------------------------------------------------

    def _schedule_build(self):
        if not GRAPH_AVAILABLE or self._build_timer.isActive():
            # Throttle, do not debounce. Live updates arrive faster than the
            # interval; restarting the timer each time would starve the build
            # until the stream ended.
            return
        if self._graph is None:
            self._build_timer.start(0)
        else:
            # ``start()`` keeps the adaptive interval chosen for dense graphs;
            # passing 250 here would undo the back-off on every update.
            self._build_timer.start()

    def _layout_state_key(self):
        return (
            self._depth,
            frozenset(self._expanded_paths),
            tuple(sorted((str(key), value)
                         for key, value in self._group_expansion.items())),
        )

    def _build_now(self, force: bool = False):
        self._build_timer.stop()
        self._build_token += 1
        self._build_running = False
        self._build_again = False
        if not GRAPH_AVAILABLE:
            return
        if not force and self._graph is not None and not self._graph_visible:
            return
        messages, message_offset = self._messages_for_graph()
        signature = self._signature_for(messages, message_offset)
        if signature == self._signature and self._graph is not None:
            return
        if not self._chat:
            self._reset_graph()
            self._signature = signature
            return
        previous_positions = (
            {node.id: (node.x, node.y)
             for node in self._graph.nodes.values()}
            if self._graph is not None else None)
        previous_edge_ids = (
            {edge.id for edge in self._graph.edges}
            if self._graph is not None else set())
        previous_states = (
            {node.id: self._node_state(node)
             for node in self._graph.nodes.values()
             if node.kind in ("agent", "action_group")}
            if self._graph is not None else {})
        graph = build_chat_graph(
            self._chat,
            messages,
            request=self._request,
            message_offset=message_offset,
        )
        self._apply_depth_meta(graph)
        self._apply_expansion_meta(graph)
        # A manual collapse is stored as False so it can override zoom
        # expansion. Test the current graph's values, not the dict itself: a
        # dict containing only False, or stale ids from a previous scope, must
        # not disable incremental layout for the rest of the session.
        manual_expansion = any(
            self._group_expansion.get(node.id, False)
            for node in graph.nodes.values()
            if node.kind == "action_group"
        )
        if self._expanded_paths or self._depth >= 2 or manual_expansion:
            layout_conversation(graph, self._expanded_paths)
        if previous_positions and self._depth < 2 and not manual_expansion:
            stabilize_layout(
                graph, previous_positions, self._expanded_paths)
        self._install_graph(
            graph, signature, message_offset,
            previous_positions, previous_edge_ids, previous_states)

    def _run_build_callbacks(self, callbacks):
        for callback in callbacks or ():
            if not callable(callback):
                continue
            try:
                callback()
            except Exception:
                log.warning("Graph build callback failed", exc_info=True)

    def _build_async(self, force: bool = False, after=None):
        """Build and lay out the graph on a worker when background reads exist."""
        self._build_timer.stop()
        callbacks = list(self._next_build_callbacks)
        self._next_build_callbacks.clear()
        if after is not None:
            callbacks.append(after)
        if not GRAPH_AVAILABLE:
            self._run_build_callbacks(callbacks)
            return
        if not force and self._graph is not None and not self._graph_visible:
            self._run_build_callbacks(callbacks)
            return
        if not callable(self.run_read):
            self._build_now(force=force)
            self._run_build_callbacks(callbacks)
            return
        if self._build_running:
            self._build_again = True
            if callbacks:
                self._next_build_callbacks.extend(callbacks)
            return
        messages, message_offset = self._messages_for_graph()
        message_digest = _conversation_digest(messages)
        request_revision = self._request_revision()
        signature = self._signature_for(
            messages, message_offset, message_digest,
            request_revision=request_revision)
        if signature == self._signature and self._graph is not None:
            self._run_build_callbacks(callbacks)
            return
        if not self._chat:
            self._reset_graph()
            self._signature = signature
            self._run_build_callbacks(callbacks)
            return
        previous_positions = (
            {node.id: (node.x, node.y)
             for node in self._graph.nodes.values()}
            if self._graph is not None else None)
        previous_edge_ids = (
            {edge.id for edge in self._graph.edges}
            if self._graph is not None else set())
        previous_states = (
            {node.id: self._node_state(node)
             for node in self._graph.nodes.values()
             if node.kind in ("agent", "action_group")}
            if self._graph is not None else {})
        expanded_paths = frozenset(self._expanded_paths)
        group_expansion = dict(self._group_expansion)
        depth = self._depth
        state_key = self._layout_state_key()
        message_key = (
            self._chat_id, message_offset, len(messages), message_digest)
        try:
            chat_snapshot = {
                "id": self._chat.get("id"),
                "title": self._chat.get("title"),
                "model": self._chat.get("model"),
                "project_root": self._chat.get("project_root"),
                "context_limit": self._chat.get("context_limit"),
                "subagents": deepcopy(self._chat.get("subagents")),
            }
            request_snapshot = None
            if isinstance(self._request, Mapping):
                request_key = (
                    self._request_id,
                    id(self._request),
                    request_revision,
                    request_text(self._request, "content"),
                    request_text(self._request, "thinking"),
                )
                if (self._request_snapshot_key == request_key
                        and self._request_snapshot is not None):
                    request_snapshot = self._request_snapshot
                else:
                    steps = self._request.get("execution_steps")
                    steps_revision = _steps_revision(steps)
                    if (self._request_steps_revision == steps_revision
                            and self._request_steps_snapshot is not None):
                        steps_snapshot = self._request_steps_snapshot
                    else:
                        steps_snapshot = deepcopy(steps)
                        self._request_steps_revision = steps_revision
                        self._request_steps_snapshot = steps_snapshot
                    events = self._request.get("tool_events")
                    events_revision = tuple(
                        _event_revision(event) for event in events or ()
                        if isinstance(event, Mapping)
                    ) if isinstance(events, list) else ()
                    if (self._request_events_revision == events_revision
                            and self._request_events_snapshot is not None):
                        events_snapshot = self._request_events_snapshot
                    else:
                        events_snapshot = deepcopy(events)
                        self._request_events_revision = events_revision
                        self._request_events_snapshot = events_snapshot
                    subagents = self._request.get("subagents")
                    subagents_revision = _subagents_revision(subagents)
                    if (self._request_subagents_revision == subagents_revision
                            and self._request_subagents_snapshot is not None):
                        subagents_snapshot = self._request_subagents_snapshot
                    else:
                        subagents_snapshot = deepcopy(subagents)
                        self._request_subagents_revision = subagents_revision
                        self._request_subagents_snapshot = subagents_snapshot
                    request_snapshot = {
                        "content": request_text(self._request, "content"),
                        "thinking": request_text(self._request, "thinking"),
                        "execution_steps": steps_snapshot,
                        "tool_events": events_snapshot,
                        "model": self._request.get("model"),
                        "status": self._request.get("status"),
                        "subagents": subagents_snapshot,
                    }
                    self._request_snapshot_key = request_key
                    self._request_snapshot = request_snapshot
            if (self._message_snapshot_key == message_key
                    and self._message_snapshot is not None):
                messages_snapshot = self._message_snapshot
            else:
                messages_snapshot = deepcopy(messages)
                self._message_snapshot_key = message_key
                self._message_snapshot = messages_snapshot
        except Exception:
            log.debug("Could not snapshot graph input", exc_info=True)
            self._build_now(force=force)
            self._run_build_callbacks(callbacks)
            return
        self._build_token += 1
        token = self._build_token
        self._build_running = True
        self._build_again = False
        self._build_callbacks = list(callbacks)

        def operation():
            return _compute_graph_snapshot(
                chat_snapshot, messages_snapshot, request_snapshot,
                message_offset, previous_positions, expanded_paths,
                depth, group_expansion)

        def ready(graph):
            if token != self._build_token:
                return
            self._build_running = False
            pending_callbacks = self._build_callbacks
            self._build_callbacks = []
            if state_key != self._layout_state_key():
                self._next_build_callbacks = (
                    pending_callbacks + self._next_build_callbacks)
                self._schedule_build()
                return
            self._install_graph(
                graph, signature, message_offset,
                previous_positions, previous_edge_ids, previous_states)
            if self._build_again:
                self._build_again = False
                self._next_build_callbacks = (
                    pending_callbacks + self._next_build_callbacks)
                self._schedule_build()
            else:
                self._run_build_callbacks(pending_callbacks)

        def failed(message):
            if token != self._build_token:
                return
            self._build_running = False
            pending_callbacks = (
                self._build_callbacks + self._next_build_callbacks)
            self._build_callbacks = []
            self._next_build_callbacks = []
            log.warning("Background graph build failed: %s", message)
            try:
                self._build_now(force=force)
            except Exception:
                log.debug("Graph rebuild fallback failed", exc_info=True)
            self._run_build_callbacks(pending_callbacks)

        try:
            self.run_read(operation, ready, failed)
        except Exception as exc:  # noqa: BLE001 - boundary: fall back to sync
            self._build_running = False
            pending_callbacks = (
                self._build_callbacks + self._next_build_callbacks)
            self._build_callbacks = []
            self._next_build_callbacks = []
            log.warning("Could not start background graph build: %s", exc)
            self._build_now(force=force)
            self._run_build_callbacks(pending_callbacks)

    def _install_graph(
        self, graph, signature, message_offset, previous_positions,
        previous_edge_ids, previous_states,
    ):
        self._message_offset = message_offset
        first = self._graph is None
        selected = self._selected_id
        self._graph = graph
        self._signature = signature
        self._discard_animations(
            self._enter_animations + self._edge_animations
            + self._depth_animations)
        self._enter_animations = []
        self._edge_animations = []
        self._depth_animations = []
        if self.canvas is not None:
            self.canvas.cancel_motion(center=False)
            for item in self.canvas.nodes.values():
                item.setOpacity(1.0)
                item.setScale(1.0)
            for edge in self.canvas.edges:
                edge.set_draw_progress(1.0)
        for node in graph.nodes.values():
            if node.kind == "diff" and node.meta.get("path"):
                node.meta["stack_expanded"] = (
                    str(node.meta["path"]) in self._expanded_paths)
        self.canvas.set_graph(
            graph, preserve_view=not first, fit=first)
        # Dense conversations cost more to rebuild than the 250 ms live
        # cadence. Back off instead of queueing builds that cannot finish.
        node_count = len(graph.nodes)
        interval = 250 if node_count < 700 else 350 if node_count < 1400 else 500
        if self._build_timer.interval() != interval:
            self._build_timer.setInterval(interval)
        self._sync_item_positions()
        if selected and selected in graph.nodes:
            self.canvas.select_node(selected, center=False)
        elif selected:
            self._clear_selection()
        self._apply_visibility()
        # set_graph resets canvas search state, so reapply the toolbar query
        # after every live rebuild.
        self._apply_search()
        self._update_stats()
        self._sync_turn_strip()
        if (self._selected_id is not None
                and self._selected_id not in self._visible_node_ids()):
            self._clear_selection()
        if previous_positions:
            self._animate_new_nodes(
                set(graph.nodes) - set(previous_positions))
            self._animate_new_edges(
                {edge.id for edge in graph.edges} - previous_edge_ids)
            self._animate_status_changes(previous_states)
        if self._follow_live:
            turn = self._live_turn()
            size = sum(
                1 for node in graph.nodes.values()
                if turn is not None
                and int((node.meta or {}).get("turn") or 0) == turn
            )
            if turn is None:
                self._followed_turn = None
                self._followed_turn_size = 0
            elif (turn != self._followed_turn
                  or size != self._followed_turn_size):
                animate = turn != self._followed_turn
                self._followed_turn = turn
                self._followed_turn_size = size
                QTimer.singleShot(
                    0,
                    lambda turn=turn, animate=animate: self._fit_turn(
                        turn, animate=animate),
                )
        self._reapply_file_impact()
        if (self.drawer is not None and self.drawer.isVisible()
                and self._selected_id in graph.nodes):
            self.drawer.set_node(graph.nodes[self._selected_id], graph)
        self._sync_altitude_bar()
        sync_minimap(self)

    def _sync_item_positions(self):
        """Move existing cards when the preserved layout shifts a node.

        ``stabilize_layout`` normally keeps every existing node in place, but
        the prompt rail can still re-center a prompt when its following
        milestone arrives (for example the first reply after a new chat). The
        canvas only positions newly created cards, so without this pass the
        card would stay at its old coordinate while the model and edges move.
        """
        if self._graph is None or self.canvas is None:
            return
        moved = {}
        for node_id, node in self._graph.nodes.items():
            item = self.canvas.nodes.get(node_id)
            if item is None:
                continue
            if (abs(item.x() - node.x) > 0.5
                    or abs(item.y() - node.y) > 0.5):
                moved[node_id] = (node.x, node.y)
        if not moved:
            return
        if self._graph_visible:
            self.canvas.animate_positions(moved)
        else:
            for node_id, (x, y) in moved.items():
                item = self.canvas.nodes.get(node_id)
                if item is not None:
                    item.setPos(x, y)

    def _request_revision(self):
        request = self._request if isinstance(self._request, Mapping) else None
        return (
            request_signature(self._request),
            _subagents_revision(
                request.get("subagents") if request is not None else None),
        )

    def _signature_for(self, messages, message_offset=0,
                       conversation_digest=None, request_revision=None):
        digest = (_conversation_digest(messages)
                  if conversation_digest is None else conversation_digest)
        if request_revision is None:
            request_revision = self._request_revision()
        return (
            self._chat_id,
            str(self._chat.get("title") or ""),
            str(self._chat.get("model") or ""),
            str(self._chat.get("project_root") or ""),
            int(message_offset or 0),
            len(messages),
            digest,
            _subagents_revision(self._chat.get("subagents")),
            self._request_id,
            request_revision,
        )

    # -- visibility and layout ---------------------------------------------

    def _fit(self):
        if self.canvas is None:
            return
        if self._graph is None:
            self.canvas.fit_to_content()
            return
        self._settle_positions()
        node_ids = self._visible_node_ids() or set(self._graph.nodes)
        self._reset_fit_scale = True
        self.canvas.animate_fit_nodes(node_ids)

    def _live_turn(self):
        if self._graph is None:
            return None
        turns = [int((node.meta or {}).get("turn") or 0)
                 for node in self._graph.nodes.values()]
        turns = [turn for turn in turns if turn]
        return max(turns, default=None)

    def _fit_turn(self, turn=None, *, animate=True):
        if self._graph is None or self.canvas is None:
            return
        if turn is None and self._selected_id in self._graph.nodes:
            meta = self._graph.nodes[self._selected_id].meta
            turn = int((meta or {}).get("turn") or 0) or None
        if turn is None:
            turn = self._live_turn()
        if turn is None:
            return
        visible = self._visible_node_ids()
        node_ids = [
            node.id for node in self._graph.nodes.values()
            if int((node.meta or {}).get("turn") or 0) == turn
            and node.id in visible
        ]
        self._settle_positions()
        self._reset_fit_scale = True
        if animate:
            self.canvas.animate_fit_nodes(node_ids)
        else:
            self.canvas.fit_nodes(node_ids)

    def _stop_follow_live(self):
        self._follow_live = False
        self._followed_turn = None
        self._followed_turn_size = 0
        button = getattr(self, "follow_button", None)
        if button is None or not button.isChecked():
            return
        button.blockSignals(True)
        button.setChecked(False)
        button.blockSignals(False)

    def _set_follow_live(self, enabled):
        if not enabled:
            self._stop_follow_live()
            return
        self._follow_live = True
        if self._isolated_turn is not None:
            self._isolated_turn = None
            self._sync_turn_selection()
            self._apply_visibility()
        self._followed_turn = self._live_turn()
        self._followed_turn_size = sum(
            1 for node in (self._graph.nodes.values() if self._graph else ())
            if self._followed_turn is not None
            and int((node.meta or {}).get("turn") or 0) == self._followed_turn
        )
        self._fit_turn(self._followed_turn)

    def _tidy_now(self):
        if self._graph is None or self.canvas is None:
            return
        layout_conversation(self._graph, self._expanded_paths)
        self.canvas.animate_positions({
            node_id: (node.x, node.y)
            for node_id, node in self._graph.nodes.items()
        })
        self._apply_visibility()

    def _tidy(self):
        if self._graph is None or self.canvas is None:
            return
        if not callable(self.run_read):
            self._tidy_now()
            return
        graph = self._graph
        token = self._build_token
        try:
            nodes = {
                node_id: (
                    node.kind,
                    dict(node.meta) if isinstance(node.meta, dict) else {},
                    node.x,
                    node.y,
                )
                for node_id, node in graph.nodes.items()
            }
            edges = [
                (
                    edge.id,
                    edge.source,
                    edge.target,
                    dict(edge.meta) if isinstance(edge.meta, dict) else {},
                )
                for edge in graph.edges
                if isinstance(getattr(edge, "meta", None), dict)
                and edge.meta.get("cross_turn")
            ]
        except Exception:
            log.debug("Could not snapshot graph layout input", exc_info=True)
            self._tidy_now()
            return
        expanded_paths = frozenset(self._expanded_paths)
        state_key = (
            expanded_paths,
            tuple(sorted(
                (str(key), value)
                for key, value in self._group_expansion.items())),
        )

        def operation():
            return _compute_layout_snapshot(nodes, edges, expanded_paths)

        def ready(result):
            if self._graph is not graph or self._build_token != token:
                return
            if state_key != (
                    frozenset(self._expanded_paths),
                    tuple(sorted(
                        (str(key), value)
                        for key, value in self._group_expansion.items()))):
                return
            positions, routes = result
            for node_id, (x, y) in positions.items():
                node = graph.nodes.get(node_id)
                if node is not None:
                    node.x = float(x)
                    node.y = float(y)
            for edge in graph.edges:
                route = routes.get(edge.id)
                if route:
                    edge.meta.update(route)
            positions = {
                node_id: (node.x, node.y)
                for node_id, node in graph.nodes.items()
            }
            self.canvas.animate_positions(positions)
            self._apply_visibility()

        def failed(message):
            if self._graph is not graph or self._build_token != token:
                return
            log.warning("Background graph layout failed: %s", message)
            try:
                self._tidy_now()
            except Exception:
                log.debug("Graph tidy fallback failed", exc_info=True)

        try:
            self.run_read(operation, ready, failed)
        except Exception as exc:  # noqa: BLE001 - boundary: fall back to sync
            log.warning("Could not start background graph layout: %s", exc)
            self._tidy_now()

    def _expand_all(self):
        if self._graph is None:
            return
        self._expanded_paths = diff_paths(self._graph)
        for node in self._graph.nodes.values():
            if node.kind == "action_group":
                self._group_expansion[node.id] = True
        self._apply_expansion_meta()
        self._apply_expanded_state()

    def _collapse_all(self):
        if self._graph is None:
            return
        self._expanded_paths.clear()
        for node in self._graph.nodes.values():
            if node.kind == "action_group":
                self._group_expansion[node.id] = False
        self._apply_expansion_meta()
        self._apply_expanded_state()

    # -- selection and activation ------------------------------------------

    def _node_selected(self, node_id):
        if self._graph is None:
            return
        node_id = str(node_id or "")
        if not node_id:
            # Clicking empty canvas clears the canvas selection. Forget it here
            # too, or the next live rebuild will restore the old card.
            self._clear_selection()
            return
        node = self._graph.nodes.get(node_id)
        if node is None:
            return
        self._selected_id = node.id
        if self.drawer is not None:
            self.drawer.set_node(node, self._graph)
            if not self.drawer.isVisible():
                self._set_drawer_visible(True)
        self._sync_altitude_bar()
        sync_minimap(self)

    def _set_drawer_visible(self, visible):
        visible = bool(visible)
        if self.drawer is not None:
            self.drawer.setVisible(visible)
            if visible and self._graph is not None and self._selected_id in self._graph.nodes:
                self.drawer.set_node(
                    self._graph.nodes[self._selected_id], self._graph)
        btn = getattr(self, "details_button", None)
        if btn is not None and btn.isChecked() != visible:
            btn.blockSignals(True)
            btn.setChecked(visible)
            btn.blockSignals(False)
        position_minimap(self)
        sync_minimap(self)

    def _drawer_closed(self):
        btn = getattr(self, "details_button", None)
        if btn is not None and btn.isChecked():
            btn.blockSignals(True)
            btn.setChecked(False)
            btn.blockSignals(False)
        position_minimap(self)
        sync_minimap(self)

    def set_file_impact(self, path):
        """Highlight every turn, action, and diff touching ``path`` across the graph."""
        target = str(path or "").strip()
        if not target or self._graph is None or file_impact_nodes is None:
            self.clear_file_impact()
            return
        impact = file_impact_nodes(self._graph, target)
        if not impact:
            self.clear_file_impact()
            return
        self._impact_path = target
        self._impact_ids = impact
        if self.canvas is not None:
            self.canvas.set_node_dim_filter(lambda node, keep=impact: node.id not in keep)
            self.canvas.set_edge_dim_filter(
                lambda edge, keep=impact: edge.source not in keep or edge.target not in keep
            )
            visible_impact = impact & (self._visible_node_ids() or impact)
            if visible_impact:
                self.canvas.animate_fit_nodes(visible_impact)
        btn = getattr(self, "impact_button", None)
        if btn is not None:
            btn.setText(f"Impact: {target} ×")
            btn.show()
        self._sync_altitude_bar()
        sync_minimap(self)

    def clear_file_impact(self):
        self._impact_path = ""
        self._impact_ids = set()
        btn = getattr(self, "impact_button", None)
        if btn is not None:
            btn.hide()
        if self.canvas is not None and not self._search_query:
            self.canvas.set_node_dim_filter(None)
            self.canvas.set_edge_dim_filter(None)
        self._sync_altitude_bar()
        sync_minimap(self)

    def _reapply_file_impact(self):
        if not self._impact_path or self._graph is None or file_impact_nodes is None:
            return
        impact = file_impact_nodes(self._graph, self._impact_path)
        self._impact_ids = impact
        if self.canvas is not None and not self._search_query:
            if impact:
                self.canvas.set_node_dim_filter(lambda node, keep=impact: node.id not in keep)
                self.canvas.set_edge_dim_filter(
                    lambda edge, keep=impact: edge.source not in keep or edge.target not in keep
                )
            else:
                self.canvas.set_node_dim_filter(None)
                self.canvas.set_edge_dim_filter(None)

    def _step_back(self):
        """Step out one navigation level on Escape: impact -> drawer -> turn isolation."""
        search_box = getattr(self, "search_box", None)
        if search_box is not None and search_box.isVisible():
            self._close_search()
            return
        if self._impact_path:
            self.clear_file_impact()
            return
        if self.drawer is not None and self.drawer.isVisible():
            self._set_drawer_visible(False)
            self._clear_selection()
            return
        if self._selected_id is not None:
            self._clear_selection()
            return
        if self._isolated_turn is not None:
            self._set_isolated_turn(None)

    def _center_node(self, node_id):
        node_id = str(node_id or "")
        if self.canvas is not None and node_id:
            self.canvas.animate_center_on(node_id)

    def _navigate_to_node(self, node_id):
        node_id = str(node_id or "")
        if self._graph is None or node_id not in self._graph.nodes:
            return
        node = self._graph.nodes[node_id]
        turn = int((node.meta or {}).get("turn") or 0)
        if self._isolated_turn is not None and turn != self._isolated_turn:
            self._set_isolated_turn(turn or None)
        if node.kind == "action_group" and self._depth < 1:
            self._set_depth(1, animate=True)
        self._node_selected(node_id)
        self._center_node(node_id)

    def _altitude_link_clicked(self, target):
        target = str(target or "")
        if target == "conversation":
            self.clear_file_impact()
            if self._isolated_turn is not None:
                self._set_isolated_turn(None)
            self._clear_selection()
            self._fit()
        elif target.startswith("turn:"):
            try:
                turn = int(target.split(":", 1)[1])
            except ValueError:
                return
            self._set_isolated_turn(turn)
        elif target == "depth":
            self._cycle_depth()
        elif target.startswith("node:"):
            node_id = target.split(":", 1)[1]
            if self._graph is not None and node_id in self._graph.nodes:
                self._node_selected(node_id)
                if self.canvas is not None:
                    self.canvas.animate_center_on(node_id)

    def _sync_altitude_bar(self):
        label = getattr(self, "altitude_label", None)
        if label is None:
            return
        depth_names = {0: "Overview", 1: "Actions", 2: "Details"}
        segments = [("conversation", "Conversation")]
        if self._isolated_turn is not None:
            segments.append((f"turn:{self._isolated_turn}", f"Turn {self._isolated_turn}"))
        segments.append(("depth", depth_names.get(self._depth, "Actions")))
        if self._graph is not None and self._selected_id in self._graph.nodes:
            node = self._graph.nodes[self._selected_id]
            meta = node.meta if isinstance(node.meta, dict) else {}
            if self._isolated_turn is None and meta.get("turn"):
                segments.insert(1, (f"turn:{meta['turn']}", f"Turn {meta['turn']}"))
            name = str(meta.get("path") or node.display_name or node.kind)
            if node.kind == "diff" and meta.get("version"):
                name = f"{name} v{meta['version']}"
            segments.append((f"node:{node.id}", name))
        links = [
            f'<a href="{html.escape(href, quote=True)}" style="color: {color("text")}; text-decoration: none;">'
            f'{html.escape(text)}</a>'
            for href, text in segments
        ]
        # A slash is unambiguous at this size and in every bundled theme; the
        # previous ``›`` glyph was easy to mistake for a stray question mark.
        separator = (
            f'<span style="color: {color("text_muted")};">'
            '&nbsp;&nbsp;/&nbsp;&nbsp;</span>'
        )
        label.setText(separator.join(links))

    def _node_activated(self, node_id):
        if self._graph is None:
            return
        node = self._graph.nodes.get(str(node_id))
        if node is None:
            return
        self._selected_id = node.id
        meta = node.meta if isinstance(node.meta, dict) else {}
        if node.kind == "diff":
            path = str(meta.get("path") or "")
            if path and int(meta.get("version_count") or 1) > 1:
                self._toggle_stack(path)
            return
        if node.kind == "action_group":
            self._toggle_group_expansion(node.id)

    def _toggle_stack(self, path):
        if path in self._expanded_paths:
            self._expanded_paths.remove(path)
        else:
            self._expanded_paths.add(path)
        self._apply_expanded_state()

    @property
    def _turn_buttons(self):
        return self._turn_strip._turn_buttons

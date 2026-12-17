"""End-to-end tests for the Chat -> Inspect -> Graph redesign."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget

from graphcore.model.graph import Graph
from skynet.graph import CHAT_PROFILE, build_chat_graph, file_impact_nodes
from skynet.ui.inspector.graph import GraphView
from skynet.ui.inspector.graph_drawer import (
    GraphDetailDrawer,
    _WheelToHorizontalFilter,
)


def _sample_conversation():
    chat = {"id": "redesign-1", "title": "Causal Graph", "project_root": "/repo"}
    messages = [
        {"role": "user", "content": "Fix alpha.py and run tests", "created": 1.0},
        {
            "role": "assistant",
            "content": "First attempt failed tests",
            "created": 2.0,
            "tool_events": [
                {
                    "id": "c1",
                    "name": "read_file",
                    "kind": "file_read",
                    "state": "completed",
                    "arguments": {"path": "alpha.py"},
                    "metadata": {"file": "alpha.py"},
                },
                {
                    "id": "c2",
                    "name": "edit_file",
                    "kind": "file_edit",
                    "state": "completed",
                    "arguments": {"path": "alpha.py"},
                    "metadata": {
                        "file": "alpha.py",
                        "changed": True,
                        "patch": "@@ -1 +1 @@\n-old\n+mid\n",
                    },
                },
                {
                    "id": "c3",
                    "name": "run_command",
                    "kind": "shell",
                    "state": "failed",
                    "arguments": {"command": "pytest"},
                    "metadata": {"command": "pytest", "exit_code": 1},
                    "output": "1 failed",
                },
            ],
        },
        {"role": "user", "content": "Fix the test failure", "created": 3.0},
        {
            "role": "assistant",
            "content": "Fixed alpha.py and unrelated beta.py",
            "created": 4.0,
            "tool_events": [
                {
                    "id": "c4",
                    "name": "edit_file",
                    "kind": "file_edit",
                    "state": "completed",
                    "arguments": {"path": "alpha.py"},
                    "metadata": {
                        "file": "alpha.py",
                        "changed": True,
                        "patch": "@@ -1 +1 @@\n-mid\n+good\n",
                    },
                },
                {
                    "id": "c5",
                    "name": "edit_file",
                    "kind": "file_edit",
                    "state": "completed",
                    "arguments": {"path": "beta.py"},
                    "metadata": {
                        "file": "beta.py",
                        "changed": True,
                        "patch": "@@ -1 +1 @@\n-x\n+y\n",
                    },
                },
            ],
        },
    ]
    return chat, messages


def test_causal_edges_connect_read_edit_and_retry():
    chat, messages = _sample_conversation()
    graph = build_chat_graph(chat, messages)
    edge_kinds = {edge.kind for edge in graph.edges}
    assert "informed" in edge_kinds
    assert "retries" in edge_kinds
    for edge in graph.edges:
        if edge.kind in ("informed", "retries"):
            assert edge.meta.get("fade") is True
            assert edge.meta.get("causal") is True


def test_file_impact_nodes_isolates_cross_turn_blast_radius():
    chat, messages = _sample_conversation()
    graph = build_chat_graph(chat, messages)
    impact = file_impact_nodes(graph, "alpha.py")
    assert impact
    diff_paths = {
        str(graph.nodes[nid].meta.get("path"))
        for nid in impact
        if graph.nodes[nid].kind == "diff"
    }
    assert diff_paths and all(p.endswith("alpha.py") for p in diff_paths)
    # Both turn prompts touched alpha.py, so both turns are represented.
    turns = {
        int(graph.nodes[nid].meta.get("turn") or 0)
        for nid in impact
        if graph.nodes[nid].kind == "prompt"
    }
    assert turns == {1, 2}


def test_graph_view_drawer_altitude_impact_and_minimap(qapp):
    class _Host(QWidget):
        def __init__(self):
            super().__init__()
            self.settings = {}
            self.connections = []
            self.subagent_follows = {}

    chat, messages = _sample_conversation()
    chat["messages"] = messages
    view = GraphView(_Host())
    view.resize(1000, 680)
    view.show()
    view.set_chat(chat)
    view._build_now(force=True)

    diff_node = next(
        n for n in view._graph.nodes.values()
        if n.kind == "diff" and str(n.meta.get("path") or "").endswith("alpha.py")
    )
    view._node_selected(diff_node.id)
    assert view.drawer.isVisible()
    assert "alpha.py" in view.drawer.title_label.text()
    assert "alpha.py" in view.altitude_label.text()
    # The breadcrumb uses an explicit slash: the old ``›`` glyph was too easy to
    # mistake for a question mark at the muted toolbar size.
    assert "/" in view.altitude_label.text()
    assert "\u203a" not in view.altitude_label.text()

    # Trigger file blast-radius highlighting
    view.set_file_impact("alpha.py")
    assert view._impact_path == "alpha.py"
    assert diff_node.id in view._impact_ids
    assert view.impact_button.isVisible()
    assert view.canvas._node_dim_filter is not None

    # Clear impact
    view.clear_file_impact()
    assert view._impact_path == ""
    assert not view.impact_button.isVisible()
    assert view.canvas._node_dim_filter is None

    # Minimap has nodes & edges and emits pan_requested on click
    assert len(view.minimap._nodes) >= 3
    assert len(view.minimap._edges) >= 2
    panned = []
    view.minimap.pan_requested.connect(lambda x, y: panned.append((x, y)))
    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(50.0, 50.0),
        QPointF(50.0, 50.0),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    view.minimap.mousePressEvent(press)
    assert len(panned) == 1

    # Interactive altitude breadcrumb & Escape step-back
    view._altitude_link_clicked("turn:1")
    assert view._isolated_turn == 1
    view.set_file_impact("alpha.py")
    view._step_back()
    assert view._impact_path == ""
    view._step_back()
    assert not view.drawer.isVisible()
    view._step_back()
    assert view._isolated_turn is None

    # Minimap is parented to canvas (not viewport), stays pinned in-view, and tracks zoom
    assert view.minimap.parent() is view.canvas
    before_vp_w = view.minimap._viewport.width()
    view.canvas.scale(2.0, 2.0)
    view._zoom_changed(view.canvas.transform().m11())
    after_vp_w = view.minimap._viewport.width()
    assert after_vp_w < before_vp_w
    vp_geo = view.canvas.viewport().geometry()
    assert vp_geo.contains(view.minimap.geometry())
    view.close()


def test_graph_detail_drawer_keeps_member_state_and_relations(qapp):
    graph = Graph(name="", description="", profile=CHAT_PROFILE)
    prompt = graph.add_node(
        "prompt", "You", id="prompt",
        meta={
            "kind": "prompt",
            "turn": 1,
            "turn_label": "Turn 1",
            "content": "Change both files",
            "message_index": 100,
        },
    )
    group = graph.add_node(
        "action_group", "Edit", id="group", status="failed",
        meta={
            "kind": "action_group",
            "group_kind": "edit",
            "turn": 1,
            "turn_label": "Turn 1",
            "segment": 1,
            "state": "failed",
            "event_id": "group-event",
            "message_index": 100,
            "files": ["a.py", "b.py"],
            "members": [
                {
                    "name": "edit_file",
                    "target": "a.py",
                    "state": "completed",
                    "duration": "0.2s",
                    "output": "updated a.py",
                    "event_id": "event-a",
                    "message_index": 101,
                    "files": ["a.py"],
                    "sequence": 1,
                },
                {
                    "name": "edit_file",
                    "target": "b.py",
                    "state": "failed",
                    "duration": "0.5s",
                    "output": "could not update b.py",
                    "event_id": "event-b",
                    "message_index": 102,
                    "files": ["b.py"],
                    "sequence": 2,
                },
            ],
        },
    )
    graph.add_edge(prompt.id, group.id, "performs")

    drawer = GraphDetailDrawer()
    drawer.show()
    qapp.processEvents()
    drawer.set_node(group, graph)
    qapp.processEvents()

    assert drawer.member_list.count() == 2
    assert drawer.files_list.count() == 2
    drawer.member_list.setCurrentRow(1)
    assert drawer._message_index == 102
    assert drawer._primary_file == "b.py"
    assert drawer.files_list.currentRow() == 1
    assert drawer.show_chat_button.isVisible()

    # A live rebuild must not bump the reader back to the first member.
    drawer.set_node(group, graph)
    qapp.processEvents()
    assert drawer.member_list.currentRow() == 1
    assert drawer._message_index == 102
    assert drawer._primary_file == "b.py"

    related = [drawer.related_list.item(i).text()
               for i in range(drawer.related_list.count())]
    assert any("Performed by" in text for text in related)
    drawer.close()


def test_vertical_wheel_scrolls_wide_diff_horizontally(qapp):
    content = QWidget()
    content.setFixedSize(900, 40)
    scroll = QScrollArea()
    scroll.setWidgetResizable(False)
    scroll.setWidget(content)
    scroll.resize(160, 100)
    scroll.show()
    qapp.processEvents()

    horizontal = scroll.horizontalScrollBar()
    assert horizontal.maximum() > 0
    assert scroll.verticalScrollBar().maximum() == 0

    filter_ = _WheelToHorizontalFilter(scroll)
    scroll.viewport().installEventFilter(filter_)
    before = horizontal.value()
    event = QWheelEvent(
        QPointF(20.0, 20.0),
        QPointF(20.0, 20.0),
        QPoint(),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(scroll.viewport(), event)
    assert horizontal.value() > before
    scroll.close()


def test_wide_diff_still_scrolls_vertically_when_tall(qapp):
    outer_content = QWidget()
    outer_content.setFixedSize(100, 800)
    outer = QScrollArea()
    outer.setWidgetResizable(False)
    outer.setWidget(outer_content)
    outer.resize(160, 100)
    outer.show()

    inner_content = QWidget()
    inner_content.setFixedSize(900, 40)
    inner = QScrollArea()
    inner.setWidgetResizable(False)
    inner.setWidget(inner_content)
    inner.resize(160, 80)
    inner.show()
    qapp.processEvents()

    outer_vertical = outer.verticalScrollBar()
    inner_horizontal = inner.horizontalScrollBar()
    assert outer_vertical.maximum() > 0
    assert inner_horizontal.maximum() > 0

    filter_ = _WheelToHorizontalFilter(inner, outer)
    inner.viewport().installEventFilter(filter_)
    outer_before = outer_vertical.value()
    inner_before = inner_horizontal.value()
    event = QWheelEvent(
        QPointF(20.0, 20.0),
        QPointF(20.0, 20.0),
        QPoint(),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(inner.viewport(), event)
    assert outer_vertical.value() > outer_before
    assert inner_horizontal.value() == inner_before
    inner.close()
    outer.close()

"""Offscreen tests for the Inspect Graph tab."""

from __future__ import annotations

import pytest

pytest.importorskip("graphcore")

from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QGraphicsItem, QLabel

from skynet.ui.inspector.graph import GraphView
from skynet.ui.inspector.graph_theme import GraphTheme
from skynet.ui.inspector.window import InspectorWindow


class _FakeInspector:
    def _inspector_request_turns(self, chat_id):
        return []

    def _inspector_request_context(self, chat_id, message_index=None):
        return {"source": "unavailable", "system_messages": None}

    def _inspector_preview_snapshot(self, chat_id=None):
        return {"source": "preview", "system_messages": [], "messages": []}

    def _server_context_system_messages(self, payload):
        return []


class _FakeProduct:
    inspector = _FakeInspector()

    @staticmethod
    def redact(value):
        return value

    @staticmethod
    def save():
        return None

    def schedule_save(self, delay_ms=500):
        return None


class _FakeWorkspace:
    @staticmethod
    def request_for_chat(chat_id):
        return None, None


class _FakeHost:
    def __init__(self):
        self.settings = {}
        self.connections = []
        self.subagent_follows = {}
        self.product_feature = _FakeProduct()
        self.workspace_feature = _FakeWorkspace()


def _chat():
    def edit(event_id, old, new):
        return {
            "id": event_id,
            "name": "edit_file",
            "kind": "edit",
            "state": "completed",
            "arguments": {
                "path": "a.py",
                "old_string": old,
                "new_string": new,
            },
        }

    return {
        "id": "graph-tab",
        "title": "Graph tab",
        "project_root": "/repo",
        "model": "provider/model",
        "messages": [
            {"role": "user", "content": "start", "created": 1.0},
            {
                "role": "assistant",
                "content": "first",
                "created": 2.0,
                "execution_steps": [{"kind": "tools", "events": [
                    edit("e1", "a", "b"),
                ]}],
            },
            {"role": "user", "content": "next", "created": 3.0},
            {
                "role": "assistant",
                "content": "second",
                "created": 4.0,
                "execution_steps": [{"kind": "tools", "events": [
                    edit("e2", "b", "c"),
                ]}],
            },
        ],
    }


def _window(qtbot):
    host = _FakeHost()
    window = InspectorWindow(host)
    qtbot.addWidget(window)
    window.show()
    window.set_chat(_chat())
    window.select_lens("Graph")
    qtbot.wait(30)
    return window


def test_graph_tab_is_registered_and_builds(qtbot):
    window = _window(qtbot)

    assert "Graph" in InspectorWindow.TABS
    assert window.tabs.currentWidget() is window.graph
    assert window.graph._graph is not None
    assert len(window.graph._graph.nodes) >= 6


def test_graph_background_build_and_layout(qtbot, monkeypatch):
    class _Job:
        def cancel(self):
            pass

    class _AsyncHost(_FakeHost):
        def __init__(self):
            super().__init__()
            self.jobs = []

        def run_read(self, operation, ready, error=None):
            self.jobs.append((operation, ready, error))
            return _Job()

    host = _AsyncHost()
    view = GraphView(host)
    qtbot.addWidget(view)
    view.set_chat(_chat())

    view._build_async(force=True)
    assert view._graph is None
    assert len(host.jobs) == 1
    operation, ready, _error = host.jobs[0]
    graph = operation()
    assert len(graph.nodes) >= 6
    ready(graph)
    assert view._graph is graph
    assert len(view._graph.nodes) >= 6

    scheduled = []
    monkeypatch.setattr(view, "_schedule_build", lambda: scheduled.append(True))
    view.clear()
    view.set_chat(_chat())
    view._build_async(force=True)
    stale_operation, stale_ready, _error = host.jobs[-1]
    view._set_depth(2, animate=False)
    stale_ready(stale_operation())
    assert view._graph is None
    assert scheduled == [True]

    view._build_async(force=True)
    current_operation, current_ready, _error = host.jobs[-1]
    current_ready(current_operation())
    assert view._graph is not None
    groups = [
        node for node in view._graph.nodes.values()
        if node.kind == "action_group"
    ]
    assert groups
    assert all(node.meta.get("detail_preview") for node in groups)


def test_graph_async_reuses_message_snapshot_for_live_request_updates(qtbot):
    class _Job:
        def cancel(self):
            pass

    class _AsyncHost(_FakeHost):
        def __init__(self):
            super().__init__()
            self.jobs = []

        def run_read(self, operation, ready, error=None):
            self.jobs.append((operation, ready, error))
            return _Job()

    host = _AsyncHost()
    view = GraphView(host)
    qtbot.addWidget(view)
    chat = _chat()
    request = {
        "content": "live one", "thinking": "", "status": "running",
        "model": "provider/model",
    }
    view.set_chat(chat, request=request, request_id="r1")
    view._build_async(force=True)
    operation, ready, _error = host.jobs[-1]
    ready(operation())
    snapshot = view._message_snapshot
    assert snapshot is not None

    request["content"] = "live two"
    view.update_chat(chat, request=request, request_id="r1")
    view._build_async(force=True)
    assert len(host.jobs) == 2
    assert view._message_snapshot is snapshot
    operation, ready, _error = host.jobs[-1]
    ready(operation())

    chat["messages"][1]["execution_steps"][0]["events"][0]["state"] = "failed"
    view.update_chat(chat, request=request, request_id="r1")
    view._build_async(force=True)
    assert len(host.jobs) == 3
    assert view._message_snapshot is not snapshot


def test_graph_async_reuses_steps_snapshot_while_content_streams(qtbot):
    class _Job:
        def cancel(self):
            pass

    class _AsyncHost(_FakeHost):
        def __init__(self):
            super().__init__()
            self.jobs = []

        def run_read(self, operation, ready, error=None):
            self.jobs.append((operation, ready, error))
            return _Job()

    host = _AsyncHost()
    view = GraphView(host)
    qtbot.addWidget(view)
    chat = _chat()
    request = {
        "content_parts": ["live "],
        "thinking": "",
        "execution_steps": [{"kind": "tools", "events": [{
            "id": "e1", "name": "read_file", "kind": "read",
            "state": "running", "arguments": {"path": "a.py"},
        }]}],
        "tool_events": [],
        "model": "provider/model",
        "status": "running",
    }
    view.set_chat(chat, request=request, request_id="r1")
    view._build_async(force=True)
    operation, ready, _error = host.jobs[-1]
    ready(operation())
    steps_snapshot = view._request_steps_snapshot
    assert steps_snapshot is not None

    request["content_parts"].append("more")
    view.update_chat(chat, request=request, request_id="r1")
    view._build_async(force=True)
    operation, ready, _error = host.jobs[-1]
    ready(operation())
    assert view._request_steps_snapshot is steps_snapshot

    request["execution_steps"][0]["events"][0]["state"] = "completed"
    view.update_chat(chat, request=request, request_id="r1")
    view._build_async(force=True)
    operation, ready, _error = host.jobs[-1]
    ready(operation())
    assert view._request_steps_snapshot is not steps_snapshot
    assert steps_snapshot[0]["events"][0]["state"] == "running"
    assert view._request_steps_snapshot[0]["events"][0]["state"] == "completed"


def test_collapsed_diff_stack_shows_only_newest_version(qtbot):
    window = _window(qtbot)
    window.graph._set_depth(2, animate=False)
    graph = window.graph._graph
    diffs = sorted(
        (node for node in graph.nodes.values() if node.kind == "diff"),
        key=lambda node: node.meta["version"],
    )

    assert not window.graph.canvas.nodes[diffs[0].id].isVisible()
    assert window.graph.canvas.nodes[diffs[1].id].isVisible()


def test_edited_files_are_visible_at_default_depth(qtbot):
    window = _window(qtbot)
    graph = window.graph._graph
    diffs = sorted(
        (node for node in graph.nodes.values() if node.kind == "diff"),
        key=lambda node: node.meta["version"],
    )

    assert window.graph._depth == 1
    # Collapsed stacks still show their newest version; that is a stack
    # expansion concern, not a depth concern.
    assert window.graph.canvas.nodes[diffs[-1].id].isVisible()
    assert all(
        window.graph.canvas.nodes[node.id].isVisible()
        for node in graph.nodes.values() if node.kind == "action_group")


def test_depth_cycles_structure_and_keeps_edited_files_visible(qtbot):
    window = _window(qtbot)
    graph = window.graph._graph
    groups = [node for node in graph.nodes.values()
              if node.kind == "action_group"]
    diffs = [node for node in graph.nodes.values() if node.kind == "diff"]

    window.graph._set_depth(0, animate=False)
    assert all(not window.graph.canvas.nodes[node.id].isVisible()
               for node in groups)
    assert any(window.graph.canvas.nodes[node.id].isVisible()
               for node in diffs)

    window.graph._set_depth(1, animate=False)
    assert all(window.graph.canvas.nodes[node.id].isVisible()
               for node in groups)
    assert any(window.graph.canvas.nodes[node.id].isVisible()
               for node in diffs)

    window.graph._fit_scale = 1.0
    window.graph._zoom_changed(2.2)
    assert window.graph._depth == 2
    assert any(node.id in window.graph._visible_node_ids() for node in diffs)


@pytest.mark.slow
def test_double_click_expands_older_diff_versions(qtbot):
    window = _window(qtbot)
    graph = window.graph._graph
    diffs = sorted(
        (node for node in graph.nodes.values() if node.kind == "diff"),
        key=lambda node: node.meta["version"],
    )

    window.graph._set_depth(2, animate=False)
    window.graph._node_activated(diffs[1].id)
    qtbot.wait(320)

    assert all(window.graph.canvas.nodes[node.id].isVisible() for node in diffs)


def test_theme_application_and_canvas_tokens(qtbot):
    window = _window(qtbot)

    window.apply_theme()

    theme = GraphTheme()
    assert theme.color("map_bg") != "#000000"
    assert theme.category_color("sequence") != theme.color("text_faint")


def test_every_theme_has_a_distinct_node_hover_surface():
    from skynet.ui.shared import theme as skynet_theme

    original = skynet_theme.theme_name()
    try:
        for name in skynet_theme.THEMES:
            skynet_theme.set_theme_name(name)
            colours = skynet_theme.theme_colors()
            theme = GraphTheme()

            assert theme.color("node_bg_hover") == colours["surface_raised"]
            assert theme.color("node_bg_hover") != theme.color("node_bg")
            # The graphcore fallback for an unmapped token is black, which made
            # light-theme hover fill unreadable. Never let that regress.
            assert theme.color("node_bg_hover") != "#000000"
    finally:
        skynet_theme.set_theme_name(original)


def _contrast_ratio(foreground, background):
    from skynet.ui.shared.theme import _relative_luminance

    first = _relative_luminance(foreground)
    second = _relative_luminance(background)
    return (
        (max(first, second) + 0.05)
        / (min(first, second) + 0.05)
    )


def test_graph_accent_colors_adapt_to_light_and_dark_themes():
    from skynet.ui.shared import theme as skynet_theme

    original = skynet_theme.theme_name()
    try:
        skynet_theme.set_theme_name("graphite")
        dark = GraphTheme()
        dark_prompt = dark.kind_color("prompt")
        dark_sequence = dark.category_color("sequence")
        dark_edit = dark.tool_color("edit")

        skynet_theme.set_theme_name("fog")
        light = GraphTheme()
        light_prompt = light.kind_color("prompt")
        light_sequence = light.category_color("sequence")
        light_edit = light.tool_color("edit")

        assert dark_prompt != light_prompt
        assert dark_sequence != light_sequence
        assert dark_edit != light_edit
    finally:
        skynet_theme.set_theme_name(original)


def test_graph_accents_track_same_mode_theme_character():
    from skynet.ui.shared import theme as skynet_theme

    original = skynet_theme.theme_name()
    try:
        skynet_theme.set_theme_name("hacker")
        hacker = GraphTheme()
        hacker_prompt = hacker.kind_color("prompt")
        hacker_shell = hacker.tool_color("shell")
        hacker_sequence = hacker.category_color("sequence")
        hacker_failed = hacker.state_color("failed")

        skynet_theme.set_theme_name("imperial")
        imperial = GraphTheme()
        imperial_prompt = imperial.kind_color("prompt")
        imperial_shell = imperial.tool_color("shell")
        imperial_sequence = imperial.category_color("sequence")
        imperial_failed = imperial.state_color("failed")

        # Both are dark themes, so any difference comes from the palette, not
        # from the dark/light split.
        assert hacker_prompt != imperial_prompt
        assert hacker_shell != imperial_shell
        assert hacker_sequence != imperial_sequence
        assert hacker_failed != imperial_failed
    finally:
        skynet_theme.set_theme_name(original)


def test_graph_accent_colors_meet_contrast_on_every_theme():
    from skynet.ui.shared import theme as skynet_theme

    original = skynet_theme.theme_name()
    try:
        for name in skynet_theme.THEMES:
            skynet_theme.set_theme_name(name)
            theme = GraphTheme()
            background = theme.color("node_bg")
            for kind in (
                    "prompt", "assistant", "agent", "action_group", "diff"):
                assert _contrast_ratio(
                    theme.kind_color(kind), background) >= 3.0, (name, kind)
            for kind in (
                    "read", "search", "edit", "shell", "subagent",
                    "question", "tool"):
                assert _contrast_ratio(
                    theme.tool_color(kind), background) >= 3.0, (name, kind)
            for category in ("sequence", "state", "work", "other"):
                assert _contrast_ratio(
                    theme.category_color(category), background) >= 3.0, (
                        name, category)
            for state in ("failed", "waiting", "running"):
                assert _contrast_ratio(
                    theme.state_color(state), background) >= 3.0, (
                        name, state)
    finally:
        skynet_theme.set_theme_name(original)


def test_state_colors_only_apply_to_live_and_issue_states():
    from skynet.ui.shared import theme as skynet_theme

    original = skynet_theme.theme_name()
    try:
        skynet_theme.set_theme_name("graphite")
        dark = GraphTheme()
        skynet_theme.set_theme_name("fog")
        light = GraphTheme()

        for theme in (dark, light):
            assert theme.state_color("failed") != theme.state_color("running")
            assert theme.state_color("waiting") != theme.state_color("failed")
            assert theme.state_color("complete", "") == ""
            assert theme.state_color("", "neutral") == "neutral"
    finally:
        skynet_theme.set_theme_name(original)


def test_unknown_canvas_token_uses_active_theme_fallback():
    from skynet.ui.shared import theme as skynet_theme

    original = skynet_theme.theme_name()
    try:
        skynet_theme.set_theme_name("fog")
        theme = GraphTheme()

        assert theme.color("node_bg") == skynet_theme.theme_colors()["surface"]
        assert theme.color("future_token") == skynet_theme.theme_colors()[
            "text_muted"]
    finally:
        skynet_theme.set_theme_name(original)


def test_card_accents_come_from_the_active_theme(qtbot):
    window = _window(qtbot)
    view = window.graph
    prompt = next(
        node for node in view._graph.nodes.values() if node.kind == "prompt")
    group = next(
        node for node in view._graph.nodes.values()
        if node.kind == "action_group")

    from skynet.ui.shared import theme as skynet_theme

    original = skynet_theme.theme_name()
    try:
        skynet_theme.set_theme_name("fog")
        theme = GraphTheme()
        assert view.canvas.presenter.card(prompt).accent == theme.kind_color(
            "prompt")
        assert view.canvas.presenter.card(group).accent == theme.tool_color(
            group.meta["group_kind"])
    finally:
        skynet_theme.set_theme_name(original)


@pytest.mark.slow
def test_failed_actions_get_a_semantic_card_outline(qtbot):
    window = _window(qtbot)
    view = window.graph
    chat = _chat()
    chat["messages"][1]["execution_steps"][0]["events"][0]["state"] = "failed"

    window.set_chat(chat)
    qtbot.wait(350)

    group = next(
        node for node in view._graph.nodes.values()
        if node.kind == "action_group" and node.meta["group_kind"] == "edit")
    card = view.canvas.presenter.card(group)
    theme = GraphTheme()

    assert group.meta["state"] == "failed"
    assert card.status_color == theme.state_color("failed")
    # The tile/dot also picks up the state so LOD blocks stay distinguishable.
    assert card.accent == theme.state_color("failed")


def test_apply_theme_invalidates_cached_canvas_cards(qtbot, monkeypatch):
    window = _window(qtbot)
    canvas = window.graph.canvas
    refreshed = []
    monkeypatch.setattr(
        canvas, "refresh_theme", lambda: refreshed.append(True))

    window.graph.apply_theme()

    assert refreshed == [True]


def test_search_documents_use_inspector_schema(qtbot):
    window = _window(qtbot)
    documents = [document for document in window.search_documents()
                 if document.get("tab") == "Graph"]

    assert documents
    assert all(document.get("detail") for document in documents)
    assert all(document.get("text") for document in documents)


def test_activation_expands_in_place_without_navigation(qtbot):
    window = _window(qtbot)
    view = window.graph
    graph = view._graph
    assistant = next(
        node for node in graph.nodes.values() if node.kind == "assistant")
    group = next(
        node for node in graph.nodes.values()
        if node.kind == "action_group" and node.meta["group_kind"] == "edit")
    messages = []
    events = []
    files = []
    view.focus_message.connect(messages.append)
    view.show_event.connect(events.append)
    view.focus_file.connect(files.append)

    view._node_activated(assistant.id)
    view._node_activated(group.id)
    view.canvas._activate_node_action(
        group, ("focus_file", group.meta["files"][0]))

    assert messages == []
    assert events == []
    assert files == [group.meta["files"][0]]
    assert view._group_expansion[group.id] is True
    assert view.canvas.nodes[group.id]._card.details

    view._node_activated(group.id)

    assert view._group_expansion[group.id] is False
    assert not view.canvas.nodes[group.id]._card.details


def test_graph_export_writes_svg(qtbot, tmp_path):
    window = _window(qtbot)
    path = tmp_path / "graph.svg"

    assert window.graph.export_image(path) is True
    assert path.exists()
    assert path.stat().st_size > 0


@pytest.mark.slow
def test_same_chat_updates_while_graph_is_visible(qtbot):
    window = _window(qtbot)
    before = len(window.graph._graph.nodes)
    chat = _chat()
    chat["messages"].append({
        "role": "assistant",
        "content": "third",
        "created": 5.0,
    })

    window.set_chat(chat)
    qtbot.wait(350)

    assert len(window.graph._graph.nodes) > before


@pytest.mark.slow
def test_clicking_away_is_not_restored_by_a_live_update(qtbot):
    window = _window(qtbot)
    canvas = window.graph.canvas
    assistant = next(
        node for node in window.graph._graph.nodes.values()
        if node.kind == "assistant")

    canvas.select_node(assistant.id)
    assert canvas.selected_node() == assistant.id

    canvas.select_node(None)
    assert canvas.selected_node() is None
    assert not any(item._selected for item in canvas.nodes.values())

    chat = _chat()
    chat["messages"].append({
        "role": "assistant",
        "content": "third",
        "created": 5.0,
    })
    window.set_chat(chat)
    qtbot.wait(400)

    assert canvas.selected_node() is None
    assert not any(item._selected for item in canvas.nodes.values())
    assert window.graph._selected_id is None


def _menu_texts(menu):
    return [
        action.text() for action in menu.actions()
        if not action.isSeparator()
    ]


def _diff_nodes(window):
    return sorted(
        (node for node in window.graph._graph.nodes.values()
         if node.kind == "diff"),
        key=lambda node: node.meta["version"],
    )


def test_file_nodes_can_jump_back_to_their_activity_event(qtbot):
    window = _window(qtbot)
    diff = _diff_nodes(window)[-1]
    texts = _menu_texts(window.graph.canvas.node_menu(diff))

    assert "Show in Activity" in texts
    assert "Show in Files" in texts
    assert "View file" in texts
    assert "Open externally" in texts


def test_action_groups_gain_file_and_member_affordances(qtbot):
    window = _window(qtbot)
    graph = window.graph._graph
    group = next(
        node for node in graph.nodes.values()
        if node.kind == "action_group" and node.meta["group_kind"] == "edit")
    group.meta["members"].append({
        **group.meta["members"][0],
        "name": "edit_file",
        "event_id": "second-edit",
        "message_index": 2,
    })
    menu = window.graph.canvas.node_menu(group)
    texts = _menu_texts(menu)

    assert "Show in Activity" in texts
    assert "Show in Files" in texts
    assert "View file" in texts
    assert "Open externally" in texts
    assert "Open action (2)" in texts
    members_menu = next(
        action.menu() for action in menu.actions()
        if action.menu() is not None)
    assert any(
        action.data() and action.data()[0] == "show_event"
        for action in members_menu.actions())


def test_action_groups_show_detail_previews_without_expanding(qtbot):
    window = _window(qtbot)
    view = window.graph
    group = next(
        node for node in view._graph.nodes.values()
        if node.kind == "action_group" and node.meta["group_kind"] == "edit")
    item = view.canvas.nodes[group.id]
    base_height = item.height
    base_subtitle = view.canvas.presenter.card(group).subtitle

    assert not group.meta.get("detail_preview")
    assert not item._card.details

    view._set_depth(2, animate=False)
    qtbot.wait(30)

    group = view._graph.nodes[group.id]
    item = view.canvas.nodes[group.id]
    assert group.meta["detail_preview"]
    assert group.meta.get("manual_expanded") is None
    assert not item._card.details
    assert item.height == base_height
    preview = view.canvas.presenter.card(group).subtitle
    assert preview != base_subtitle
    assert "edit_file" in preview

    view._node_activated(group.id)
    qtbot.wait(30)

    group = view._graph.nodes[group.id]
    item = view.canvas.nodes[group.id]
    assert view._group_expansion[group.id] is True
    assert item.height > base_height
    assert any("edit_file" in line for line in item._card.details)


def test_expand_all_and_collapse_all_include_action_groups(qtbot):
    window = _window(qtbot)
    view = window.graph
    group = next(
        node for node in view._graph.nodes.values()
        if node.kind == "action_group" and node.meta["group_kind"] == "edit")
    item = view.canvas.nodes[group.id]

    view._expand_all()
    qtbot.wait(30)

    assert view._group_expansion[group.id] is True
    assert view._graph.nodes[group.id].meta["manual_expanded"] is True
    assert item._card.details

    view._collapse_all()
    qtbot.wait(30)

    assert view._group_expansion[group.id] is False
    assert view._graph.nodes[group.id].meta["manual_expanded"] is False
    assert not item._card.details


def test_action_group_menu_toggles_details(qtbot):
    window = _window(qtbot)
    view = window.graph
    group = next(
        node for node in view._graph.nodes.values()
        if node.kind == "action_group" and node.meta["group_kind"] == "edit")

    menu = view.canvas.node_menu(group)
    assert "Expand details" in _menu_texts(menu)
    action = next(
        action for action in menu.actions()
        if action.data() and action.data()[0] == "toggle_group")
    view.canvas._activate_node_action(group, action.data())

    assert view._group_expansion[group.id] is True
    assert "Collapse details" in _menu_texts(view.canvas.node_menu(group))




def test_status_change_sends_an_edge_pulse(qtbot, monkeypatch):
    window = _window(qtbot)
    graph = window.graph._graph
    group = next(
        node for node in graph.nodes.values()
        if node.kind == "action_group" and node.meta["group_kind"] == "edit")
    assert group.id in window.graph._visible_node_ids()
    sent = []
    monkeypatch.setattr(
        window.graph.canvas, "pulse_edge",
        lambda edge_id: sent.append(edge_id) or True)
    monkeypatch.setattr(
        window.graph.canvas, "pulse_node", lambda node_id: True)

    window.graph._animate_status_changes({
        group.id: "complete",
    })
    group.meta["state"] = "running"
    window.graph._animate_status_changes({
        group.id: "complete",
    })

    assert sent
    assert sent[0]


def test_focus_key_keeps_edited_files_exposed_without_extra_zoom(qtbot):
    window = _window(qtbot)
    diff = _diff_nodes(window)[-1]

    assert window.graph.focus_key(diff.id) is True

    # Focusing an edited file expands its stack but must not force the user
    # into the deep-zoom Details level just to see the file.
    assert window.graph._depth == 1
    assert diff.id in window.graph._visible_node_ids()


def test_diff_context_menu_offers_expansion_without_editor_actions(qtbot):
    window = _window(qtbot)
    diff = _diff_nodes(window)[-1]
    menu = window.graph.canvas.node_menu(diff)
    texts = _menu_texts(menu)

    assert "Expand file stack (2 versions)" in texts
    assert "Show in Files" in texts
    assert "Center on map" in texts
    for forbidden in (
            "Open inspector", "Edit node", "Link to another node", "Remove node"):
        assert forbidden not in texts


@pytest.mark.slow
def test_diff_context_expansion_action_expands_the_stack(qtbot):
    window = _window(qtbot)
    window.graph._set_depth(2, animate=False)
    diffs = _diff_nodes(window)
    canvas = window.graph.canvas
    assert not canvas.nodes[diffs[0].id].isVisible()

    menu = canvas.node_menu(diffs[-1])
    action = next(
        action for action in menu.actions()
        if action.data() and action.data()[0] == "toggle_stack")
    canvas._activate_node_action(diffs[-1], action.data())
    qtbot.wait(320)

    assert all(canvas.nodes[node.id].isVisible() for node in diffs)
    assert all(node.meta["stack_expanded"] for node in diffs)


def test_context_menu_actions_route_to_real_inspector_targets(qtbot):
    window = _window(qtbot)
    graph = window.graph._graph
    assistant = next(
        node for node in graph.nodes.values() if node.kind == "assistant")
    group = next(
        node for node in graph.nodes.values()
        if node.kind == "action_group" and node.meta["group_kind"] == "edit")
    messages = []
    events = []
    window.graph.focus_message.connect(messages.append)
    window.graph.show_event.connect(events.append)

    assistant_menu = window.graph.canvas.node_menu(assistant)
    assistant_texts = _menu_texts(assistant_menu)
    assert "Show in Activity" in assistant_texts
    assert "Reveal in chat" in assistant_texts
    message_action = next(
        action for action in assistant_menu.actions()
        if action.data() and action.data()[0] == "focus_message")
    window.graph.canvas._activate_node_action(assistant, message_action.data())

    group_menu = window.graph.canvas.node_menu(group)
    event_action = next(
        action for action in group_menu.actions()
        if action.data() and action.data()[0] == "show_event")
    window.graph.canvas._activate_node_action(group, event_action.data())

    assert messages == [assistant.meta["message_index"]]
    assert events == [group.meta["event_id"]]


def test_top_rail_cards_show_their_turn_number(qtbot):
    window = _window(qtbot)
    assistant = next(
        node for node in window.graph._graph.nodes.values()
        if node.kind == "assistant")
    prompt = next(
        node for node in window.graph._graph.nodes.values()
        if node.kind == "prompt")

    assert "Turn 1" in window.graph.canvas.presenter.card(assistant).footer
    assert "Turn 1" in window.graph.canvas.presenter.card(prompt).footer


def test_diff_card_footer_advertises_stack_expansion(qtbot):
    window = _window(qtbot)
    diff = _diff_nodes(window)[-1]
    footer = window.graph.canvas.presenter.card(diff).footer

    assert "versions" in footer
    assert "▾" in footer


@pytest.mark.slow
def test_diff_footer_toggle_expands_the_stack(qtbot):
    window = _window(qtbot)
    window.graph._set_depth(2, animate=False)
    diffs = _diff_nodes(window)
    canvas = window.graph.canvas
    assert not canvas.nodes[diffs[0].id].isVisible()

    canvas._footer_toggle_path = str(diffs[-1].meta["path"])
    canvas._commit_footer_toggle()
    qtbot.wait(320)

    assert all(canvas.nodes[node.id].isVisible() for node in diffs)


def test_graph_toolbar_offers_fit_turn_and_follow_live(qtbot):
    window = _window(qtbot)
    graph = window.graph

    assert graph.fit_turn_button.text() == "Fit turn"
    assert graph.follow_button.isCheckable()
    graph.follow_button.click()
    assert graph.follow_button.isChecked()
    assert graph._follow_live
    graph.follow_button.click()
    assert not graph._follow_live
    graph._fit_turn(1)


def test_expanded_groups_show_member_details(qtbot):
    window = _window(qtbot)
    window.graph._set_depth(2, animate=False)
    group = next(
        node for node in window.graph._graph.nodes.values()
        if node.kind == "action_group" and node.meta["group_kind"] == "edit")
    window.graph._node_activated(group.id)
    qtbot.wait(30)
    details = window.graph.canvas.nodes[group.id]._card.details

    assert details
    assert any("edit_file" in line for line in details)
    assert any("a.py" in line for line in details)


def test_graph_canvas_is_pointer_only(qtbot):
    from skynet.ui.shared.focus import enforce_focus_policy

    window = _window(qtbot)
    canvas = window.graph.canvas

    enforce_focus_policy(canvas)
    enforce_focus_policy(canvas.viewport())

    assert canvas.focusPolicy() == Qt.FocusPolicy.NoFocus
    assert canvas.viewport().focusPolicy() == Qt.FocusPolicy.NoFocus


def test_selecting_a_node_does_not_dim_the_rest_of_the_graph(qtbot):
    window = _window(qtbot)
    canvas = window.graph.canvas
    assistant = next(
        node for node in window.graph._graph.nodes.values()
        if node.kind == "assistant")

    canvas.select_node(assistant.id)

    assert not any(item._dimmed for item in canvas.nodes.values())


@pytest.mark.slow
def test_new_edge_draw_progress_settles(qtbot):
    window = _window(qtbot)
    canvas = window.graph.canvas
    edge_id, edge = next(
        (edge_id, edge) for edge_id, edge in canvas.edge_items.items()
        if edge.isVisible())

    window.graph._animate_new_edges({edge_id})
    qtbot.wait(60)
    assert 0.0 <= edge._draw_progress < 1.0
    qtbot.wait(300)
    assert edge._draw_progress == pytest.approx(1.0)


def test_edge_relationship_labels_are_hidden_until_hovered(qtbot):
    window = _window(qtbot)
    canvas = window.graph.canvas
    edges = [edge for edge in canvas.edges if edge.isVisible()]

    assert edges
    assert all(not edge._show_label for edge in edges)

    hovered = edges[0]
    canvas._hovered_edge = str(hovered.edge.id)
    canvas._update_states()

    assert hovered._show_label
    assert all(not edge._show_label for edge in edges if edge is not hovered)


def test_status_change_pulses_without_scaling_the_card(qtbot, monkeypatch):
    window = _window(qtbot)
    agent = next(
        node for node in window.graph._graph.nodes.values()
        if node.kind == "agent")
    item = window.graph.canvas.nodes[agent.id]
    pulses = []
    monkeypatch.setattr(
        window.graph.canvas, "pulse_node",
        lambda node_id: pulses.append(node_id) or True)
    agent.meta["status"] = "live"

    window.graph._animate_status_changes({agent.id: "complete"})

    assert pulses == [agent.id]
    assert item.scale() == pytest.approx(1.0)


def test_graph_nodes_are_read_only_and_never_persist_drag_positions(qtbot):
    window = _window(qtbot)
    canvas = window.graph.canvas
    node = next(
        node for node in window.graph._graph.nodes.values()
        if node.kind == "assistant")
    item = canvas.nodes[node.id]
    before = (node.x, node.y)

    assert not (
        item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsMovable)
    item.setPos(item.pos() + QPointF(40, 20))
    item.drag_finished.emit()
    qtbot.wait(10)

    assert (node.x, node.y) == before


def test_repeated_rebuilds_do_not_drift_the_viewport(qtbot):
    window = _window(qtbot)
    canvas = window.graph.canvas
    horizontal = canvas.horizontalScrollBar().value()
    vertical = canvas.verticalScrollBar().value()
    transform = canvas.transform()

    for _ in range(6):
        canvas.rebuild(preserve_view=True)

    assert canvas.transform() == transform
    assert canvas.horizontalScrollBar().value() == horizontal
    assert canvas.verticalScrollBar().value() == vertical


def test_fit_content_centers_the_scene(qtbot):
    window = _window(qtbot)
    canvas = window.graph.canvas

    canvas.fit_to_content()
    qtbot.wait(20)

    visible = [node_id for node_id, item in canvas.nodes.items()
               if item.isVisible()]
    bounds = canvas._node_bounds(visible)
    view_center = canvas.mapToScene(canvas.viewport().rect().center())
    content_center = bounds.center()
    assert view_center.x() == pytest.approx(content_center.x(), abs=5.0)
    assert view_center.y() == pytest.approx(content_center.y(), abs=5.0)


@pytest.mark.slow
def test_tidy_animation_settles_on_the_canonical_layout(qtbot):
    window = _window(qtbot)
    window.graph._tidy()
    qtbot.wait(350)

    for node_id, node in window.graph._graph.nodes.items():
        item = window.graph.canvas.nodes[node_id]
        assert item.x() == pytest.approx(node.x)
        assert item.y() == pytest.approx(node.y)


@pytest.mark.slow
def test_new_chat_prompt_card_stays_aligned_when_the_first_reply_arrives(qtbot):
    host = _FakeHost()
    window = InspectorWindow(host)
    qtbot.addWidget(window)
    window.show()
    window.set_chat({
        "id": "first-prompt",
        "title": "First prompt",
        "model": "provider/model",
        "messages": [{"role": "user", "content": "start"}],
    })
    window.select_lens("Graph")
    qtbot.wait(40)
    prompt = next(
        node for node in window.graph._graph.nodes.values()
        if node.kind == "prompt")
    before = (prompt.x, prompt.y)

    window.set_chat({
        "id": "first-prompt",
        "title": "First prompt",
        "model": "provider/model",
        "messages": [
            {"role": "user", "content": "start"},
            {"role": "assistant", "content": "reply"},
        ],
    })
    qtbot.wait(400)

    prompt = window.graph._graph.nodes[prompt.id]
    assistant = next(
        node for node in window.graph._graph.nodes.values()
        if node.kind == "assistant")
    prompt_item = window.graph.canvas.nodes[prompt.id]
    assert (prompt.x, prompt.y) == before
    assert (prompt_item.x(), prompt_item.y()) == pytest.approx(before)
    assert assistant.x - prompt.x == pytest.approx(280.0)
    assert assistant.y == prompt.y


@pytest.mark.slow
def test_focus_key_selects_and_centers_a_node(qtbot):
    window = _window(qtbot)
    diff = _diff_nodes(window)[-1]

    assert window.graph.focus_key(diff.id) is True
    qtbot.wait(300)

    assert window.graph.canvas.selected_node() == diff.id
    assert window.graph._selected_id == diff.id


def test_canvas_context_menu_offers_fit_and_tidy(qtbot):
    window = _window(qtbot)
    texts = _menu_texts(window.graph.canvas.canvas_menu())

    assert texts == ["Fit graph", "Tidy layout"]
    assert "Auto-arrange" not in texts


@pytest.mark.slow
def test_live_request_streaming_text_updates_visible_graph(qtbot):
    window = _window(qtbot)
    chat = _chat()
    request = {
        "chat_id": chat["id"],
        "content": "first token",
        "thinking": "",
        "execution_steps": [],
        "model": "provider/model",
        "status": "streaming",
    }

    window.set_chat(chat, request=request, request_id="live-1")
    qtbot.wait(350)
    assert any(
        node.kind == "assistant" and node.meta.get("content") == "first token"
        for node in window.graph._graph.nodes.values())

    request["content"] = "first token plus more"
    request["thinking"] = "still reasoning"
    window.set_chat(chat, request=request, request_id="live-1")
    qtbot.wait(350)

    assert any(
        node.kind == "assistant"
        and node.meta.get("content") == "first token plus more"
        for node in window.graph._graph.nodes.values())


@pytest.mark.slow
def test_live_turn_record_updates_visible_graph(qtbot):
    from skynet.chat.lifecycle import TurnPhase, TurnRecord

    window = _window(qtbot)
    chat = _chat()
    record = TurnRecord(
        request_id="live-record",
        chat_id=chat["id"],
        phase=TurnPhase.STREAMING,
        model="provider/model",
    )
    record.append_text("content", "first")
    window.set_chat(chat, request=record, request_id="live-record")
    qtbot.wait(350)
    assert any(
        node.kind == "assistant" and node.meta.get("content") == "first"
        for node in window.graph._graph.nodes.values())

    record.append_text("content", " and second")
    window.set_chat(chat, request=record, request_id="live-record")
    qtbot.wait(350)
    assert any(
        node.kind == "assistant"
        and node.meta.get("content") == "first and second"
        for node in window.graph._graph.nodes.values())


def test_live_rebuild_reuses_edge_items(qtbot):
    window = _window(qtbot)
    view = window.graph
    edge = next(item for item in view.canvas.edges if item.edge.kind == "next")
    edge_id = edge.edge.id

    view._chat["messages"][-1]["content"] += " more"
    view._build_now(force=True)

    assert view.canvas.edge_items[edge_id] is edge


@pytest.mark.slow
def test_continuous_live_updates_do_not_starve_the_graph_build(qtbot):
    window = _window(qtbot)
    chat = _chat()
    request = {
        "chat_id": chat["id"],
        "content": "chunk 0",
        "execution_steps": [],
        "model": "provider/model",
        "status": "streaming",
    }
    window.set_chat(chat, request=request, request_id="live-2")
    qtbot.wait(60)

    for index in range(1, 8):
        request["content"] = f"chunk {index}"
        window.set_chat(chat, request=request, request_id="live-2")
        qtbot.wait(40)

    qtbot.wait(350)

    assert any(
        node.kind == "assistant" and node.meta.get("content") == "chunk 7"
        for node in window.graph._graph.nodes.values())


class _WindowedMessages(list):
    """List-compatible transcript that records full materialization."""

    complete = False

    def __init__(self, values):
        super().__init__()
        self._values = list(values)
        self.full_iterations = 0

    def __len__(self):
        return len(self._values)

    def window(self, start, end):
        return list(self._values[start:end])

    def __iter__(self):
        self.full_iterations += 1
        raise AssertionError("the graph materialized the full transcript")


def test_default_scope_reads_only_the_recent_message_window(qtbot):
    messages = []
    for index in range(151):
        messages.append({"role": "user", "content": f"prompt {index}"})
        messages.append({"role": "assistant", "content": f"reply {index}"})
    transcript = _WindowedMessages(messages)
    view = GraphView(_FakeHost())
    qtbot.addWidget(view)
    view.resize(1000, 700)
    view.show()
    view.set_chat({
        "id": "paged-graph",
        "title": "Paged graph",
        "model": "provider/model",
        "messages": transcript,
    })

    view._build_now(force=True)

    assert view.scope_combo.currentData() == 300
    assert transcript.full_iterations == 0
    assert view._message_offset == 2
    assert view._graph is not None
    assert all(
        int((node.meta or {}).get("message_index") or 0) >= 2
        for node in view._graph.nodes.values()
        if isinstance((node.meta or {}).get("message_index"), int)
    )
    prompt = next(
        node for node in view._graph.nodes.values() if node.kind == "prompt")
    assert prompt.meta["turn_label"] == "Recent turn 1"
    assert "Recent turn 1" in view.canvas.presenter.card(prompt).footer
    documents = view.search_documents()
    assert documents
    assert any("recent window" in document["detail"] for document in documents)


def test_missing_graphcore_renders_hint(qtbot, monkeypatch):
    import skynet.ui.inspector.graph as graph_module

    monkeypatch.setattr(graph_module, "GRAPH_AVAILABLE", False)
    view = graph_module.GraphView(_FakeHost())
    qtbot.addWidget(view)

    labels = view.findChildren(QLabel)
    assert view.canvas is None
    assert any("graphcore" in label.text() for label in labels)


def test_signature_tracks_earlier_events_and_subagents(qtbot):
    window = _window(qtbot)
    chat = _chat()
    window.set_chat(chat)
    view = window.graph
    messages = chat["messages"]

    first = view._signature_for(messages)
    messages[1]["execution_steps"][0]["events"][0]["state"] = "failed"
    assert view._signature_for(messages) != first

    chat["subagents"] = {
        "child": {
            "parent_call_id": "spawn-1",
            "title": "Child",
            "status": "running",
            "content": "working",
        },
    }
    with_child = view._signature_for(messages)
    chat["subagents"]["child"]["status"] = "completed"
    assert view._signature_for(messages) != with_child

    request = {"subagents": {"live-child": {"status": "running"}}}
    window.set_chat(chat, request=request, request_id="live")
    with_request_child = view._signature_for(messages)
    request["subagents"]["live-child"]["status"] = "completed"
    assert view._signature_for(messages) != with_request_child


@pytest.mark.slow
def test_fit_bounds_include_cross_turn_file_edges(qtbot):
    window = _window(qtbot)
    view = window.graph
    view._expand_all()
    qtbot.wait(320)

    graph = view._graph
    gutters = [
        float(edge.meta["gutter_y"])
        for edge in graph.edges
        if edge.meta.get("route") == "gutter"
    ]
    bounds = view.canvas._node_bounds(set(graph.nodes))

    assert gutters
    assert bounds is not None
    assert bounds.bottom() >= max(gutters)


def test_follow_live_refits_when_the_current_turn_grows(qtbot, monkeypatch):
    window = _window(qtbot)
    view = window.graph
    chat = {
        "id": "follow-growth",
        "title": "Follow growth",
        "project_root": "/repo",
        "model": "provider/model",
        "messages": [
            {"role": "user", "content": "start", "created": 1.0},
            {
                "role": "assistant",
                "content": "working",
                "created": 2.0,
                "execution_steps": [{"kind": "tools", "events": [
                    {
                        "id": "e1",
                        "name": "edit_file",
                        "kind": "edit",
                        "state": "completed",
                        "arguments": {
                            "path": "a.py",
                            "old_string": "a",
                            "new_string": "b",
                        },
                    },
                ]}],
            },
        ],
    }
    window.set_chat(chat)
    view._build_now(force=True)
    calls = []
    monkeypatch.setattr(
        view, "_fit_turn",
        lambda turn=None, **kwargs: calls.append(
            (turn, kwargs.get("animate", True))),
    )
    view._set_follow_live(True)
    calls.clear()

    chat["messages"][1]["execution_steps"][0]["events"].append({
        "id": "e2",
        "name": "read_file",
        "kind": "read",
        "state": "completed",
        "arguments": {"path": "b.py"},
    })
    view.set_chat(chat)
    view._build_now(force=True)
    qtbot.wait(30)

    assert calls
    assert calls[-1][0] == 1
    assert calls[-1][1] is False


@pytest.mark.slow
def test_graph_search_dims_non_matches_and_focuses_a_result(qtbot):
    window = _window(qtbot)
    view = window.graph

    assert "turn" in view.stats_label.text()
    view.search_edit.setText("a.py")
    assert view._search_timer.isActive()
    assert view.canvas._search == ""
    qtbot.wait(180)

    assert view.canvas._search == "a.py"
    assert "match" in view.search_status.text()

    prompt = next(
        node for node in view._graph.nodes.values() if node.kind == "prompt")
    assert view.canvas.nodes[prompt.id]._dimmed

    view._set_depth(0, animate=False)
    assert view.canvas.nodes[prompt.id]._dimmed

    view.search_edit.returnPressed.emit()
    qtbot.wait(30)

    selected = view.canvas.selected_node()
    assert selected is not None
    assert "a.py" in str(view._graph.nodes[selected].meta)


@pytest.mark.slow
def test_graph_search_stays_hidden_until_requested(qtbot):
    window = _window(qtbot)
    view = window.graph

    assert view.search_button.text() == "Search"
    assert not hasattr(view, "next_issue_button")
    assert not view.search_box.isVisible()
    assert not view.scope_combo.isVisible()
    assert not view.search_button.isChecked()

    view.search_shortcut.activated.emit()
    qtbot.wait(20)
    assert view.search_box.isVisible()
    assert view.scope_combo.isVisible()
    assert view.search_button.isChecked()

    view.search_edit.setText("a.py")
    qtbot.wait(180)
    assert view.canvas._search == "a.py"

    view.search_escape.activated.emit()
    qtbot.wait(20)
    assert not view.search_box.isVisible()
    assert not view.scope_combo.isVisible()
    assert not view.search_button.isChecked()
    assert view.search_edit.text() == ""
    assert view.canvas._search == ""


@pytest.mark.slow
def test_closing_search_restores_selection_and_viewport(qtbot):
    window = _window(qtbot)
    view = window.graph
    canvas = view.canvas
    canvas.resetTransform()
    canvas.scale(0.6, 0.6)
    canvas.centerOn(0.0, 0.0)
    original_scale = float(canvas.transform().m11())
    original_center = canvas.mapToScene(canvas.viewport().rect().center())
    prompt = next(
        node for node in view._graph.nodes.values() if node.kind == "prompt")
    canvas.select_node(prompt.id)
    assert view._selected_id == prompt.id

    view._open_search()
    view.search_edit.setText("a.py")
    qtbot.wait(180)
    view.search_edit.returnPressed.emit()
    qtbot.wait(260)
    assert canvas.selected_node() != prompt.id

    view._close_search()
    qtbot.wait(20)

    assert view._selected_id == prompt.id
    assert canvas.selected_node() == prompt.id
    restored_center = canvas.mapToScene(canvas.viewport().rect().center())
    assert abs(float(canvas.transform().m11()) - original_scale) < 0.01
    # Scrollbars are integer-valued, so a few scene units of rounding remain
    # at sub-unit zoom scales.
    assert abs(restored_center.x() - original_center.x()) < 4.0
    assert abs(restored_center.y() - original_center.y()) < 4.0


@pytest.mark.slow
def test_switching_chats_hides_graph_search(qtbot):
    window = _window(qtbot)
    view = window.graph
    view._open_search()
    view.search_edit.setText("a.py")
    qtbot.wait(180)
    chat = _chat()
    chat["id"] = "other-graph-tab"

    window.set_chat(chat)
    qtbot.wait(200)

    assert not view.search_box.isVisible()
    assert not view.search_button.isChecked()
    assert view._search_query == ""


@pytest.mark.slow
def test_graph_stats_count_failed_actions(qtbot):
    window = _window(qtbot)
    chat = _chat()
    chat["messages"][3]["execution_steps"][0]["events"].append({
        "id": "bad",
        "name": "edit_file",
        "kind": "edit",
        "state": "failed",
        "arguments": {
            "path": "b.py",
            "old_string": "a",
            "new_string": "b",
        },
    })
    window.set_chat(chat)
    qtbot.wait(300)

    assert "error" in window.graph.stats_label.text()


def test_turn_strip_isolates_and_restores_turns(qtbot):
    window = _window(qtbot)
    view = window.graph

    assert view.scope_combo.currentData() == 0
    assert set(view._turn_buttons) == {1, 2}

    view._turn_buttons[1].click()
    qtbot.wait(20)

    assert view._isolated_turn == 1
    visible = view._visible_node_ids()
    assert visible
    assert all(
        int((view._graph.nodes[node_id].meta or {}).get("turn") or 0) == 1
        for node_id in visible
    )
    assert not any(
        node.kind == "prompt"
        and int((node.meta or {}).get("turn") or 0) == 2
        and node.id in visible
        for node in view._graph.nodes.values()
    )

    view.turn_all_button.click()
    qtbot.wait(20)

    assert view._isolated_turn is None
    assert any(
        node.kind == "prompt"
        and int((node.meta or {}).get("turn") or 0) == 2
        and node.id in view._visible_node_ids()
        for node in view._graph.nodes.values()
    )


@pytest.mark.slow
def test_turn_strip_marks_a_failed_turn(qtbot):
    window = _window(qtbot)
    chat = _chat()
    chat["messages"][3]["execution_steps"][0]["events"].append({
        "id": "bad",
        "name": "edit_file",
        "kind": "edit",
        "state": "failed",
        "arguments": {
            "path": "b.py",
            "old_string": "a",
            "new_string": "b",
        },
    })
    window.set_chat(chat)
    qtbot.wait(300)

    assert "⚠" in window.graph._turn_buttons[2].text()


def test_isolating_a_turn_clears_a_hidden_selection(qtbot):
    window = _window(qtbot)
    view = window.graph
    diff = next(
        node for node in view._graph.nodes.values()
        if node.kind == "diff"
        and int((node.meta or {}).get("turn") or 0) == 2)
    view.canvas.select_node(diff.id)
    assert view._selected_id == diff.id

    view._turn_buttons[1].click()
    qtbot.wait(20)

    assert view._isolated_turn == 1
    assert view._selected_id is None


def test_follow_live_clears_turn_isolation(qtbot):
    window = _window(qtbot)
    view = window.graph
    view._turn_buttons[1].click()
    assert view._isolated_turn == 1

    view.follow_button.setChecked(True)

    assert view._isolated_turn is None
    assert view.turn_all_button.isChecked()


@pytest.mark.slow
def test_focus_message_expands_a_recent_scope(qtbot):
    messages = []
    for index in range(160):
        messages.append({"role": "user", "content": f"prompt {index}"})
        messages.append({"role": "assistant", "content": f"reply {index}"})
    view = GraphView(_FakeHost())
    qtbot.addWidget(view)
    view.resize(1000, 700)
    view.show()
    view.set_chat({
        "id": "deep-link",
        "title": "Deep link",
        "model": "provider/model",
        "messages": messages,
    })
    view.scope_combo.setCurrentIndex(0)
    view._build_now(force=True)

    assert view._message_offset > 0
    assert view.focus_chat_message(0) is True
    assert view.scope_combo.currentData() == 0
    assert view._message_offset == 0
    selected = view._graph.nodes[view._selected_id]
    assert selected.kind == "prompt"
    assert selected.meta["message_index"] == 0
    assert view._scope_choice["deep-link"] == 0


def test_clearing_hidden_selection_also_clears_canvas_selection(qtbot):
    window = _window(qtbot)
    view = window.graph
    diff = next(
        node for node in view._graph.nodes.values()
        if node.kind == "diff"
        and int((node.meta or {}).get("turn") or 0) == 1)

    view.canvas.select_node(diff.id)
    assert view._selected_id == diff.id

    view._set_isolated_turn(2)

    assert view._selected_id is None
    assert view.canvas.selected_node() is None
    assert not any(item._selected for item in view.canvas.nodes.values())


def test_search_enter_does_not_select_nodes_hidden_by_depth(qtbot):
    window = _window(qtbot)
    view = window.graph
    view._set_depth(0, animate=False)

    view.search_edit.setText("edit_file")
    assert view._visible_search_matches() == []
    assert any(
        node.matches("edit_file") for node in view._graph.nodes.values())

    view.search_edit.returnPressed.emit()
    qtbot.wait(20)

    assert view.canvas.selected_node() is None
    assert view._selected_id is None
    assert view.search_status.text() == "No visible match"


def test_focus_key_reveals_node_from_another_isolated_turn(qtbot):
    window = _window(qtbot)
    view = window.graph
    prompt = next(
        node for node in view._graph.nodes.values()
        if node.kind == "prompt"
        and int((node.meta or {}).get("turn") or 0) == 2)
    view._set_isolated_turn(1)

    assert prompt.id not in view._visible_node_ids()
    assert view.focus_key(prompt.id) is True

    assert view._isolated_turn is None
    assert view.turn_all_button.isChecked()
    assert prompt.id in view._visible_node_ids()
    assert view.canvas.selected_node() == prompt.id


def test_signature_tracks_model_metrics_metadata_and_subagent_title(qtbot):
    window = _window(qtbot)
    chat = _chat()
    window.set_chat(chat)
    view = window.graph
    messages = chat["messages"]

    first = view._signature_for(messages)
    messages[3]["model"] = "other/model"
    second = view._signature_for(messages)
    assert second != first

    messages[3]["metrics"] = {"input_tokens": 5000}
    third = view._signature_for(messages)
    assert third != second

    messages[3]["execution_steps"][0]["events"][0]["metadata"] = {
        "changed": False,
    }
    metadata_changed = view._signature_for(messages)
    assert metadata_changed != third

    chat["subagents"] = {
        "child": {
            "parent_call_id": "spawn-1",
            "title": "Child",
            "status": "running",
            "content": "working",
        },
    }
    with_child = view._signature_for(messages)
    chat["subagents"]["child"]["title"] = "Renamed child"
    assert view._signature_for(messages) != with_child


@pytest.mark.slow
def test_metadata_only_noop_change_rebuilds_and_removes_diffs(qtbot):
    window = _window(qtbot)
    chat = _chat()
    events = [
        chat["messages"][1]["execution_steps"][0]["events"][0],
        chat["messages"][3]["execution_steps"][0]["events"][0],
    ]
    for event in events:
        event["metadata"] = {"changed": True}
    window.set_chat(chat)
    qtbot.wait(300)
    assert any(
        node.kind == "diff" for node in window.graph._graph.nodes.values())

    for event in events:
        event["metadata"] = {"changed": False}
    window.set_chat(chat)
    qtbot.wait(350)

    assert not any(
        node.kind == "diff" for node in window.graph._graph.nodes.values())


def test_collapsing_a_group_keeps_incremental_layout(qtbot, monkeypatch):
    window = _window(qtbot)
    view = window.graph
    group = next(
        node for node in view._graph.nodes.values()
        if node.kind == "action_group")

    view._toggle_group_expansion(group.id)
    view._toggle_group_expansion(group.id)
    assert view._group_expansion[group.id] is False

    import skynet.ui.inspector.graph as graph_module

    calls = []
    original = graph_module.stabilize_layout

    def wrapped(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(graph_module, "stabilize_layout", wrapped)
    view._chat["messages"].append({
        "role": "assistant",
        "content": "third",
        "created": 5.0,
    })
    view._build_now(force=True)

    assert calls


def test_scope_choice_is_remembered_per_chat(qtbot):
    view = GraphView(_FakeHost())
    qtbot.addWidget(view)
    messages = [
        {"role": "user", "content": f"prompt {index}"}
        for index in range(200)
    ]
    chat_one = {
        "id": "scope-one",
        "messages": _WindowedMessages(messages),
    }
    chat_two = {
        "id": "scope-two",
        "messages": _WindowedMessages(messages),
    }

    view.set_chat(chat_one)
    assert view.scope_combo.currentData() == 300

    view.scope_combo.setCurrentIndex(1)
    assert view._scope_choice["scope-one"] == 0

    view.set_chat(chat_two)
    assert view.scope_combo.currentData() == 300

    view.set_chat(chat_one)
    assert view.scope_combo.currentData() == 0


@pytest.mark.slow
def test_switching_chat_still_rebuilds_for_the_new_chat(qtbot):
    window = _window(qtbot)
    second = {
        "id": "graph-tab-2",
        "title": "Second graph",
        "project_root": "/repo",
        "model": "provider/model",
        "messages": [
            {"role": "user", "content": "second prompt", "created": 1.0},
            {"role": "assistant", "content": "second reply", "created": 2.0},
        ],
    }

    window.set_chat(second)
    qtbot.wait(350)

    assert window.graph._chat_id == "graph-tab-2"
    assert any(
        node.kind == "prompt"
        and node.meta.get("content") == "second prompt"
        for node in window.graph._graph.nodes.values())


def test_isolating_a_turn_disables_follow_live(qtbot):
    window = _window(qtbot)
    view = window.graph
    view.follow_button.setChecked(True)
    assert view._follow_live is True

    view._turn_buttons[1].click()

    assert view._isolated_turn == 1
    assert view._follow_live is False
    assert view.follow_button.isChecked() is False


def test_scope_change_refits_the_graph(qtbot, monkeypatch):
    window = _window(qtbot)
    view = window.graph
    calls = []
    monkeypatch.setattr(view, "_fit", lambda: calls.append(True))

    view.scope_combo.setCurrentIndex(0)
    qtbot.wait(20)

    assert calls


def test_search_documents_include_diff_text(qtbot):
    window = _window(qtbot)

    documents = window.graph.search_documents()

    assert any(
        "- a" in document["text"] and "+ b" in document["text"]
        for document in documents)


def test_empty_graph_uses_chat_specific_copy(qtbot):
    view = GraphView(_FakeHost())
    qtbot.addWidget(view)

    assert view.canvas.empty_message() == (
        "No turns yet", "Send a message to see its action graph.")


def test_failure_transition_pulses_the_node(qtbot, monkeypatch):
    window = _window(qtbot)
    view = window.graph
    group = next(
        node for node in view._graph.nodes.values()
        if node.kind == "action_group")
    pulses = []
    monkeypatch.setattr(
        view.canvas, "pulse_node",
        lambda node_id: pulses.append(node_id) or True)
    monkeypatch.setattr(view.canvas, "pulse_edge", lambda edge_id: True)

    group.meta["state"] = "failed"
    view._animate_status_changes({group.id: "complete"})

    assert pulses == [group.id]


@pytest.mark.slow
def test_graph_export_forces_a_fresh_build(
        qtbot, tmp_path, monkeypatch):
    window = _window(qtbot)
    view = window.graph
    calls = []

    def fake_build(force=False):
        calls.append(force)

    monkeypatch.setattr(view, "_build_now", fake_build)
    path = tmp_path / "graph.png"

    assert view.export_image(path) is True
    assert calls == [True]


@pytest.mark.slow
def test_graph_export_clears_transient_dimming(
        qtbot, tmp_path, monkeypatch):
    window = _window(qtbot)
    view = window.graph
    view.search_edit.setText("a.py")
    qtbot.wait(180)
    assert view.canvas._search == "a.py"
    view.canvas.set_node_dim_filter(lambda node: True)
    view.canvas.set_edge_dim_filter(lambda edge: True)
    captured = {}

    def fake_export(path):
        captured["search"] = view.canvas._search
        captured["node"] = view.canvas._node_dim_filter
        captured["edge"] = view.canvas._edge_dim_filter

    monkeypatch.setattr(view.canvas, "export_image", fake_export)
    path = tmp_path / "graph.png"

    assert view.export_image(path) is True
    assert captured == {"search": "", "node": None, "edge": None}
    assert view.canvas._search == "a.py"
    assert view.canvas._node_dim_filter is not None
    assert view.canvas._edge_dim_filter is not None


@pytest.mark.slow
def test_finished_enter_animations_are_deleted(qtbot):
    window = _window(qtbot)
    view = window.graph
    view.canvas.cancel_motion()
    node = next(iter(view._graph.nodes.values()))

    view._animate_new_nodes({node.id})
    animation = view._enter_animations[0]
    qtbot.wait(250)

    import shiboken6

    assert view._enter_animations == []
    assert not shiboken6.isValid(animation)


def test_stale_group_expansion_does_not_disable_incremental_layout(
        qtbot, monkeypatch):
    window = _window(qtbot)
    view = window.graph
    view._group_expansion["group-from-another-scope"] = True

    import skynet.ui.inspector.graph as graph_module

    calls = []
    original = graph_module.stabilize_layout

    def wrapped(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(graph_module, "stabilize_layout", wrapped)
    view._chat["messages"].append({
        "role": "assistant",
        "content": "third",
        "created": 5.0,
    })
    view._build_now(force=True)

    assert calls


class _QueuedGraphHost(_FakeHost):
    def __init__(self):
        super().__init__()
        self.jobs = []

    def run_read(self, operation, ready, error=None):
        class _Job:
            def cancel(self):
                pass

        self.jobs.append((operation, ready, error))
        return _Job()


def test_scope_change_uses_background_build_then_fits(qtbot, monkeypatch):
    host = _QueuedGraphHost()
    view = GraphView(host)
    qtbot.addWidget(view)
    view.show()
    view.set_chat(_chat())
    view._build_now(force=True)
    host.jobs.clear()
    fits = []
    monkeypatch.setattr(view, "_fit", lambda: fits.append(True))

    combo = view.scope_combo
    target = 0 if combo.currentIndex() != 0 else combo.count() - 1
    combo.setCurrentIndex(target)
    assert host.jobs
    assert not fits
    operation, ready, _error = host.jobs[-1]
    ready(operation())
    qtbot.wait(20)
    assert fits


def test_tidy_runs_layout_in_background(qtbot, monkeypatch):
    host = _QueuedGraphHost()
    view = GraphView(host)
    qtbot.addWidget(view)
    view.set_chat(_chat())
    view._build_now(force=True)
    host.jobs.clear()
    for node in view._graph.nodes.values():
        node.x = 999.0
        node.y = 999.0
    animated = []
    monkeypatch.setattr(
        view.canvas, "animate_positions",
        lambda targets, **_kwargs: animated.append(dict(targets)))

    view._tidy()
    assert len(host.jobs) == 1
    operation, ready, _error = host.jobs[-1]
    ready(operation())
    assert animated
    assert all(
        abs(node.x) < 900 and abs(node.y) < 900
        for node in view._graph.nodes.values())


def test_graph_export_async_waits_for_background_build(qtbot, tmp_path):
    host = _QueuedGraphHost()
    view = GraphView(host)
    qtbot.addWidget(view)
    view.set_chat(_chat())
    path = tmp_path / "async-graph.svg"
    results = []

    view.export_image_async(str(path), lambda ok, error: results.append(
        (ok, error)))
    assert not results
    assert len(host.jobs) == 1
    operation, ready, _error = host.jobs[-1]
    ready(operation())
    assert results == [(True, None)]
    assert path.exists()


def test_graph_search_documents_async_builds_before_collecting(qtbot):
    host = _QueuedGraphHost()
    view = GraphView(host)
    qtbot.addWidget(view)
    view.set_chat(_chat())
    collected = []

    view.search_documents_async(collected.append)
    assert not collected
    operation, ready, _error = host.jobs[-1]
    ready(operation())
    assert collected
    assert any(document["tab"] == "Graph" for document in collected[0])

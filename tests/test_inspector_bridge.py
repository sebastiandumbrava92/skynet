"""Regression tests for the Chat -> Inspect bridge and InspectorWindow optimizations."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from skynet.ui.inspector.feature import InspectorFeature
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


class _FakeHost(QWidget):
    def __init__(self):
        super().__init__()
        self.settings = {}
        self.connections = []
        self.subagent_follows = {}
        self.product_feature = _FakeProduct()
        self.workspace_feature = _FakeWorkspace()


def test_inspector_window_updates_only_visible_tab_and_caches_theme(qapp):
    host = _FakeHost()
    win = InspectorWindow(host)
    calls = []

    orig_graph_set = win.graph.set_chat
    orig_changes_set = win.changes.set_chat
    orig_activity_apply = win.activity.apply_theme

    win.graph.set_chat = lambda *a, **kw: (calls.append("graph.set_chat"), orig_graph_set(*a, **kw))[1]
    win.changes.set_chat = lambda *a, **kw: (calls.append("changes.set_chat"), orig_changes_set(*a, **kw))[1]
    win.activity.apply_theme = lambda: (calls.append("activity.apply_theme"), orig_activity_apply())[1]

    chat = {"id": "c1", "title": "One", "messages": [{"role": "user", "content": "hi"}]}
    win.set_chat(chat)
    # Activity is the active tab, so Graph and Files must stay lazy until selected.
    assert "graph.set_chat" not in calls
    assert "changes.set_chat" not in calls

    win.select_lens("Files")
    assert "changes.set_chat" in calls
    assert "graph.set_chat" not in calls

    # apply_theme runs once for the current theme and skips redundant calls.
    win.apply_theme()
    win.apply_theme()
    assert calls.count("activity.apply_theme") == 1

    # search_documents syncs every tab including Graph.
    docs = win.search_documents()
    assert "graph.set_chat" in calls
    assert isinstance(docs, list)
    win.close()


def test_inspector_feature_respects_pause_proxy_url_and_focus_path(qapp):
    chats = [
        {"id": "c1", "title": "First", "opencode_session_id": "sess/1", "messages": []},
        {"id": "c2", "title": "Second", "messages": []},
    ]
    active = ["c1"]
    read_calls = []

    host = _FakeHost()
    feature = InspectorFeature(
        host=host,
        chats=chats,
        active_chat_id=lambda: active[0],
        settings={"proxy_url": "http://proxy.local:8080"},
        request_for_chat=lambda _cid: (None, None),
        connections=[],
        chat_context=lambda _chat: ("", ""),
        selected_profile=lambda: {"url": "http://127.0.0.1:4096", "api_key": "k"},
        current_project_root=lambda: "",
        redact=lambda x: x,
        toast=type("T", (), {"show": lambda *a, **kw: None})(),
        save=lambda: None,
        schedule_save=lambda _ms=500: None,
        run_read=lambda fn, ready, failed: read_calls.append((fn, ready, failed)),
        chat_actions=type("A", (), {})(),
        parent=host,
    )

    # _opencode_client forwards proxy_url
    client = feature._opencode_client({"url": "http://127.0.0.1:4096", "api_key": "k"})
    assert client.proxy_url == "http://proxy.local:8080"

    # focus_path switches to Files tab even when tab defaults to Activity
    win = feature.open_inspector(focus_path="src/app.py")
    assert win.TABS[win.tabs.currentIndex()] == "Files"

    # Pausing prevents chat-switch notifications from overwriting the frozen snapshot
    feature._set_live_paused(True)
    active[0] = "c2"
    feature.inspector_chat_changed()
    assert feature._chat_id == "c1"
    assert win._chat_id == "c1"
    win.close()

"""The Settings delete-all path uses the shared conversation purge."""

from __future__ import annotations

from types import SimpleNamespace

from skynet.ui.history.deletion import HistoryDeletionMixin
from skynet.ui.ports.host_actions import HostSettingsActions
from skynet.ui.settings import data_page


class _Actions:
    def __init__(self):
        self.purged = []
        self.saved = False
        self.rendered = []
        self.toast = ""

    def purge_deleted_chats(self, chat_ids):
        self.purged.append(list(chat_ids))

    def save_data(self):
        self.saved = True

    def render_chat_list(self, force=False):
        self.rendered.append(("chat_list", force))

    def render_dashboard_chats(self):
        self.rendered.append(("dashboard", None))

    def render_sidebar_recent(self):
        self.rendered.append(("recents", None))

    def navigate(self, page):
        self.rendered.append(("navigate", page))

    def show_toast(self, text, *args, **kwargs):
        self.toast = text


class _Composer:
    def __init__(self):
        self.cleared = False

    def clear(self):
        self.cleared = True


class _ChatPage:
    def __init__(self):
        self.scroll_positions = {"chat-1": 12}
        self.composer = _Composer()
        self.search_reset = False
        self.views_dropped = False
        self.rendered = False

    def reset_conversation_search(self):
        self.search_reset = True

    def drop_all_chat_views(self):
        self.views_dropped = True

    def render_chat(self):
        self.rendered = True


class _Queue:
    def __init__(self):
        self.cleared = []

    def clear(self, chat_id=None):
        self.cleared.append(chat_id)


class _Conversations:
    def __init__(self):
        self.removed = []

    def remove_many(self, chat_ids):
        self.removed.append(list(chat_ids))


class _Recents:
    def __init__(self):
        self.removed = []

    def remove(self, chat_ids):
        self.removed.append(list(chat_ids))


def _host():
    return SimpleNamespace(
        requests={},
        chats=[{"id": "chat-1"}],
        recents=SimpleNamespace(clear=lambda: None),
        _drafts={"chat-1": "draft"},
        _context_drafts={"chat-1": [{"path": "a.py"}]},
        _event_expansion={"chat-1": {"work:0": True}},
        chat_page_feature=_ChatPage(),
        session_chat_ids={"chat-1"},
        queue=_Queue(),
        settings={
            "chat_drafts": {"chat-1": "draft"},
            "context_drafts": {"chat-1": [{"path": "a.py"}]},
            "project_drafts": {"root": {"text": "draft"}},
            "inflight_requests": {"request-1": {}},
            "last_chat_id": "chat-1",
            "last_project_root": "/project",
        },
        active_chat_id="chat-1",
        shell_feature=SimpleNamespace(current_page="Chat"),
        _opencode_inbox_event_cache={"item-1": {}},
        _opencode_compactions={"request-1": {}},
    )


def test_clear_conversations_uses_shared_purge(monkeypatch):
    host = _host()
    actions = _Actions()
    page = data_page.SettingsDataPageMixin()
    page.host = host
    page.actions = actions
    page.parent = None
    monkeypatch.setattr(
        data_page, "confirm_secure_delete",
        lambda *args, **kwargs: (True, False))

    page._clear_conversations()

    assert actions.purged == [["chat-1"]]
    assert host.session_chat_ids == set()
    assert host.queue.cleared == [None]
    assert host._opencode_inbox_event_cache == {}
    assert host._opencode_compactions == {}
    assert host.active_chat_id is None
    assert host.chat_page_feature.composer.cleared is True
    assert host.chat_page_feature.search_reset is True
    assert actions.saved is True
    assert ("navigate", "Dashboard") in actions.rendered
    assert actions.toast == "Deleted all saved conversations."


def test_settings_actions_delegate_the_purge():
    calls = []
    host = SimpleNamespace(
        history_feature=SimpleNamespace(
            purge_deleted_chats=lambda chat_ids: calls.append(list(chat_ids))
        )
    )

    HostSettingsActions(host).purge_deleted_chats(["chat-1"])

    assert calls == [["chat-1"]]


def test_shared_purge_clears_queue_follows_and_caches():
    host = SimpleNamespace(
        session_chat_ids={"chat-1"},
        queue=_Queue(),
        cancel_subagent_follows=[],
        chat_page_feature=SimpleNamespace(scroll_positions={"chat-1": 12}),
        drop_chat_view=[],
        _history_search_cache={"chat-1": 1},
        _history_metadata_cache={"chat-1": 1},
        _minimap_turns_cache={"chat-1": 1},
        _dashboard_inline_drafts={"chat-1": "draft"},
        _dashboard_inline_open={"chat-1"},
        _dashboard_dismissed_chats={"chat-1"},
        dashboard_dismissed_at={"chat-1": 1},
    )
    host.cancel_subagent_follows = lambda chat_id: None
    host.drop_chat_view = lambda chat_id: None
    feature = HistoryDeletionMixin()
    feature._host = host
    feature.conversations = _Conversations()
    feature.recents = _Recents()
    feature.drafts = {"chat-1": "draft"}
    feature.context_drafts = {"chat-1": [{"path": "a.py"}]}
    feature.event_expansion = {"chat-1": {"work:0": True}}
    forgotten = []
    feature.actions = SimpleNamespace(
        forget_written_files_chat=forgotten.append)

    feature._purge_deleted_chats({"chat-1"})

    assert feature.conversations.removed == [["chat-1"]]
    assert feature.recents.removed == [["chat-1"]]
    assert host.session_chat_ids == set()
    assert host.queue.cleared == ["chat-1"]
    assert feature.drafts == {}
    assert feature.context_drafts == {}
    assert feature.event_expansion == {}
    assert host.chat_page_feature.scroll_positions == {}
    assert forgotten == ["chat-1"]
    assert host._history_search_cache == {}
    assert host._history_metadata_cache == {}
    assert host._minimap_turns_cache == {}
    assert host._dashboard_inline_drafts == {}
    assert host._dashboard_inline_open == set()
    assert host._dashboard_dismissed_chats == set()
    assert host.dashboard_dismissed_at == {}

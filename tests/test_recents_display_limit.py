"""The Recents count matches the number of rows actually displayed."""

from __future__ import annotations

from skynet.storage import RecentChats
from skynet.ui.history.recents import RecentsFeature
from skynet.ui.shared.widgets.recents import MAX_ENTRIES


class _PageState:
    def current_page(self):
        return "Chat"

    def active_chat_id(self):
        return ""


class _AgentStatus:
    def job_status(self, _chat_id):
        return ""

    def request(self, _chat_id):
        return (None, None)


class _Panel:
    def __init__(self):
        self.calls = []

    def set_entries(self, entries, total):
        self.calls.append((entries, total))


class _Panels:
    def __init__(self):
        self.panel = _Panel()

    def panels(self):
        return [self.panel]


def _feature(chat_ids):
    chats = [
        {'id': chat_id, 'title': chat_id, 'updated': None}
        for chat_id in chat_ids
    ]
    return RecentsFeature(
        chats=chats,
        recents=RecentChats(chat_ids),
        settings={},
        persistence=None,
        render=lambda: None,
        status=None,
        toast=None,
        page_state=_PageState(),
        agent_status=_AgentStatus(),
        panels=_Panels(),
    )


def test_sidebar_count_does_not_exceed_displayed_entries():
    chat_ids = [f"chat-{index}" for index in range(MAX_ENTRIES + 4)]
    feature = _feature(chat_ids)

    feature._render_sidebar_recent()

    entries, total = feature.panels.panel.calls[0]
    assert len(entries) == MAX_ENTRIES
    assert total == len(entries)

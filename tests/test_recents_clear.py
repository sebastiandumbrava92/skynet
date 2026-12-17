"""Clearing Recents keeps the conversation that is currently on screen."""

from __future__ import annotations

from skynet.storage import RecentChats
from skynet.ui.history import recents as recents_module
from skynet.ui.history.recents import RecentsFeature


def _confirm(*_args, **_kwargs):
    return True


class _PageState:
    def __init__(self, page, chat_id):
        self._page = page
        self._chat_id = chat_id

    def current_page(self):
        return self._page

    def active_chat_id(self):
        return self._chat_id


class _Persistence:
    def __init__(self):
        self.saves = 0

    def save(self):
        self.saves += 1


class _Status:
    def show(self, *_args, **_kwargs):
        pass


class _Toast:
    def show(self, *_args, **_kwargs):
        pass


def _feature(page, chat_id, recent_ids):
    feature = RecentsFeature(
        chats=[],
        recents=RecentChats(
            recent_ids,
            pinned_ids=[recent_ids[-1]],
            hidden_ids=[recent_ids[0]],
            unread_ids=[recent_ids[0]],
        ),
        settings={},
        persistence=_Persistence(),
        render=lambda: None,
        status=_Status(),
        toast=_Toast(),
        page_state=_PageState(page, chat_id),
    )
    return feature


def test_clear_keeps_active_chat_on_chat_page(monkeypatch):
    monkeypatch.setattr(recents_module, "confirm_action", _confirm)
    feature = _feature("Chat", "c2", ["c1", "c2"])

    assert feature.clear_recents() is True

    assert feature.recents.contains("c2")
    assert feature.recents.visible_ids() == ["c2"]
    assert feature.recents.contains("c1") is False
    assert feature.recents.pinned_ids() == []
    assert feature.recents.unread_ids() == []
    assert feature.persistence.saves == 1


def test_clear_drops_everything_outside_chat_page(monkeypatch):
    monkeypatch.setattr(recents_module, "confirm_action", _confirm)
    feature = _feature("History", "c2", ["c1", "c2"])

    assert feature.clear_recents() is True

    assert len(feature.recents) == 0
    assert feature.recents.visible_ids() == []

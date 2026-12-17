"""Declared state capabilities for the history presentation feature.

Only this adapter reaches into the composition root. There is no generic
attribute lookup or forwarding; optional attributes keep normal hasattr
semantics, and shared mutable values retain their identities.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from skynet.ui.shared.state_view import FeatureRefs, WindowStateAliases

if TYPE_CHECKING:
    from skynet.settings import SettingsService
    from skynet.storage import RecentChats
    from skynet.ui.chat import ChatPageFeature
    from skynet.ui.history import HistoryFeature
    from skynet.ui.shell import ShellFeature


class HistoryState(FeatureRefs, WindowStateAliases):
    __slots__ = ("_window",)

    def __init__(self, window: Any):
        self._window = window

    @property
    def _cancel_subagent_follows(self) -> Any:
        return self._window.chat_runtime_feature.cancel_subagent_follows

    @_cancel_subagent_follows.setter
    def _cancel_subagent_follows(self, value: Any) -> None:
        self._window.chat_runtime_feature.cancel_subagent_follows = value

    @property
    def _context_drafts(self) -> dict:
        return self._window._context_drafts

    @_context_drafts.setter
    def _context_drafts(self, value: dict) -> None:
        self._window._context_drafts = value

    @property
    def _dashboard_dismissed_at(self) -> Any:
        return self._window.dashboard_feature.dismissed_at

    @_dashboard_dismissed_at.setter
    def _dashboard_dismissed_at(self, value: Any) -> None:
        self._window.dashboard_feature.dismissed_at = value

    @property
    def _dashboard_dismissed_chats(self) -> Any:
        return self._window.dashboard_feature.dismissed_chats

    @_dashboard_dismissed_chats.setter
    def _dashboard_dismissed_chats(self, value: Any) -> None:
        self._window.dashboard_feature.dismissed_chats = value

    @property
    def _dashboard_inline_drafts(self) -> Any:
        return self._window.dashboard_feature.inline_drafts

    @_dashboard_inline_drafts.setter
    def _dashboard_inline_drafts(self, value: Any) -> None:
        self._window.dashboard_feature.inline_drafts = value

    @property
    def _dashboard_inline_open(self) -> Any:
        return self._window.dashboard_feature.inline_open

    @_dashboard_inline_open.setter
    def _dashboard_inline_open(self, value: Any) -> None:
        self._window.dashboard_feature.inline_open = value

    @property
    def _minimap_turns_cache(self) -> Any:
        return self._window.chat_page_feature.minimap_turns_cache

    @_minimap_turns_cache.setter
    def _minimap_turns_cache(self, value: Any) -> None:
        self._window.chat_page_feature.minimap_turns_cache = value

    @property
    def _drafts(self) -> dict:
        return self._window._drafts

    @_drafts.setter
    def _drafts(self, value: dict) -> None:
        self._window._drafts = value

    @property
    def _drop_chat_view(self) -> Any:
        return self._window.chat_page_feature.drop_chat_view

    @_drop_chat_view.setter
    def _drop_chat_view(self, value: Any) -> None:
        self._window.chat_page_feature.drop_chat_view = value

    @property
    def _event_expansion(self) -> dict:
        return self._window._event_expansion

    @_event_expansion.setter
    def _event_expansion(self, value: dict) -> None:
        self._window._event_expansion = value

    @property
    def _history_metadata_cache(self) -> Any:
        return self._window.history_feature.history_metadata_cache

    @_history_metadata_cache.setter
    def _history_metadata_cache(self, value: Any) -> None:
        self._window.history_feature.history_metadata_cache = value

    @property
    def _history_search_cache(self) -> Any:
        return self._window.history_feature.history_search_cache

    @_history_search_cache.setter
    def _history_search_cache(self, value: Any) -> None:
        self._window.history_feature.history_search_cache = value

    @property
    def active_chat_id(self) -> str | None:
        return self._window.active_chat_id

    @active_chat_id.setter
    def active_chat_id(self, value: str | None) -> None:
        self._window.active_chat_id = value

    @property
    def chat_page_feature(self) -> ChatPageFeature:
        return self._window.chat_page_feature

    @chat_page_feature.setter
    def chat_page_feature(self, value: ChatPageFeature) -> None:
        self._window.chat_page_feature = value

    @property
    def chat_query(self) -> Any:
        return self._window.history_feature.chat_query

    @chat_query.setter
    def chat_query(self, value: Any) -> None:
        self._window.history_feature.chat_query = value

    @property
    def chats(self) -> list[dict]:
        return self._window.chats

    @chats.setter
    def chats(self, value: list[dict]) -> None:
        self._window.chats = value

    @property
    def connections(self) -> list[dict]:
        return self._window.connections

    @connections.setter
    def connections(self, value: list[dict]) -> None:
        self._window.connections = value

    @property
    def conversations(self) -> Any:
        return self._window.conversations

    @conversations.setter
    def conversations(self, value: Any) -> None:
        self._window.conversations = value

    @property
    def delete_all_history_action(self) -> Any:
        return self._window.history_feature.delete_all_history_action

    @delete_all_history_action.setter
    def delete_all_history_action(self, value: Any) -> None:
        self._window.history_feature.delete_all_history_action = value

    @property
    def delete_chat_button(self) -> Any:
        return self._window.history_feature.delete_chat_button

    @delete_chat_button.setter
    def delete_chat_button(self, value: Any) -> None:
        self._window.history_feature.delete_chat_button = value

    @property
    def history_empty(self) -> Any:
        return self._window.history_feature.history_empty

    @history_empty.setter
    def history_empty(self, value: Any) -> None:
        self._window.history_feature.history_empty = value

    @property
    def history_empty_action(self) -> Any:
        return self._window.history_feature.history_empty_action

    @history_empty_action.setter
    def history_empty_action(self, value: Any) -> None:
        self._window.history_feature.history_empty_action = value

    @property
    def history_feature(self) -> HistoryFeature:
        return self._window.history_feature

    @history_feature.setter
    def history_feature(self, value: HistoryFeature) -> None:
        self._window.history_feature = value

    @property
    def history_filter(self) -> Any:
        return self._window.history_feature.history_filter

    @history_filter.setter
    def history_filter(self, value: Any) -> None:
        self._window.history_feature.history_filter = value

    @property
    def history_filter_buttons(self) -> Any:
        return self._window.history_feature.history_filter_buttons

    @history_filter_buttons.setter
    def history_filter_buttons(self, value: Any) -> None:
        self._window.history_feature.history_filter_buttons = value

    @property
    def history_filters_button(self) -> Any:
        return self._window.history_feature.history_filters_button

    @history_filters_button.setter
    def history_filters_button(self, value: Any) -> None:
        self._window.history_feature.history_filters_button = value

    @property
    def history_list(self) -> Any:
        return self._window.history_feature.history_list

    @history_list.setter
    def history_list(self, value: Any) -> None:
        self._window.history_feature.history_list = value

    @property
    def history_results(self) -> Any:
        return self._window.history_feature.history_results

    @history_results.setter
    def history_results(self, value: Any) -> None:
        self._window.history_feature.history_results = value

    @property
    def history_search(self) -> Any:
        return self._window.history_feature.history_search

    @history_search.setter
    def history_search(self, value: Any) -> None:
        self._window.history_feature.history_search = value

    @property
    def history_sort(self) -> Any:
        return self._window.history_feature.history_sort

    @history_sort.setter
    def history_sort(self, value: Any) -> None:
        self._window.history_feature.history_sort = value

    @property
    def pending_project_root(self) -> str:
        return self._window.pending_project_root

    @pending_project_root.setter
    def pending_project_root(self, value: str) -> None:
        self._window.pending_project_root = value

    @property
    def queue(self) -> Any:
        return self._window.queue

    @queue.setter
    def queue(self, value: Any) -> None:
        self._window.queue = value

    @property
    def recents(self) -> RecentChats:
        return self._window.recents

    @recents.setter
    def recents(self, value: RecentChats) -> None:
        self._window.recents = value

    @property
    def requests(self) -> dict:
        return self._window.requests

    @requests.setter
    def requests(self, value: dict) -> None:
        self._window.requests = value

    @property
    def session_chat_ids(self) -> set[str]:
        return self._window.session_chat_ids

    @session_chat_ids.setter
    def session_chat_ids(self, value: set[str]) -> None:
        self._window.session_chat_ids = value

    @property
    def settings(self) -> dict:
        return self._window.settings

    @settings.setter
    def settings(self, value: dict) -> None:
        self._window.settings = value

    @property
    def settings_service(self) -> SettingsService:
        return self._window.settings_service

    @settings_service.setter
    def settings_service(self, value: SettingsService) -> None:
        self._window.settings_service = value

    @property
    def shell_feature(self) -> ShellFeature:
        return self._window.shell_feature

    @shell_feature.setter
    def shell_feature(self, value: ShellFeature) -> None:
        self._window.shell_feature = value

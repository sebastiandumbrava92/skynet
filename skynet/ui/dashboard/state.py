"""Declared state capabilities for the dashboard presentation feature.

Only this adapter reaches into the composition root. There is no generic
attribute lookup or forwarding; optional attributes keep normal hasattr
semantics, and shared mutable values retain their identities.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from skynet.ui.shared.state_view import FeatureRefs, WindowStateAliases

if TYPE_CHECKING:
    from skynet.chat import ChatRuntimeFeature
    from skynet.ui.chat import ChatPageFeature
    from skynet.ui.dashboard import DashboardFeature
    from skynet.ui.shared.live_views import LiveViewRegistry
    from skynet.ui.shell import ShellFeature


class DashboardState(FeatureRefs, WindowStateAliases):
    __slots__ = ("_window",)

    def __init__(self, window: Any):
        self._window = window

    @property
    def _activity_events(self) -> Any:
        return self._window._activity_events

    @_activity_events.setter
    def _activity_events(self, value: Any) -> None:
        self._window._activity_events = value


    @property
    def _context_drafts(self) -> dict:
        return self._window._context_drafts

    @_context_drafts.setter
    def _context_drafts(self, value: dict) -> None:
        self._window._context_drafts = value

    @property
    def _dashboard_card_drafts(self) -> Any:
        return self._window._dashboard_card_drafts

    @_dashboard_card_drafts.setter
    def _dashboard_card_drafts(self, value: Any) -> None:
        self._window._dashboard_card_drafts = value

    @property
    def _dashboard_dirty(self) -> Any:
        return self._window.dashboard_feature.dirty

    @_dashboard_dirty.setter
    def _dashboard_dirty(self, value: Any) -> None:
        self._window.dashboard_feature.dirty = value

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
    def chat_runtime_feature(self) -> ChatRuntimeFeature:
        return self._window.chat_runtime_feature

    @chat_runtime_feature.setter
    def chat_runtime_feature(self, value: ChatRuntimeFeature) -> None:
        self._window.chat_runtime_feature = value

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
    def dashboard_feature(self) -> DashboardFeature:
        return self._window.dashboard_feature

    @dashboard_feature.setter
    def dashboard_feature(self, value: DashboardFeature) -> None:
        self._window.dashboard_feature = value

    @property
    def live_views(self) -> LiveViewRegistry:
        return self._window.live_views

    @live_views.setter
    def live_views(self, value: LiveViewRegistry) -> None:
        self._window.live_views = value

    @property
    def queue(self) -> Any:
        return self._window.queue

    @queue.setter
    def queue(self, value: Any) -> None:
        self._window.queue = value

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
    def shell_feature(self) -> ShellFeature:
        return self._window.shell_feature

    @shell_feature.setter
    def shell_feature(self, value: ShellFeature) -> None:
        self._window.shell_feature = value

    @property
    def sidebar_status(self) -> Any:
        return self._window.sidebar_status

    @sidebar_status.setter
    def sidebar_status(self, value: Any) -> None:
        self._window.sidebar_status = value

    @property
    def sidebar_status_connection(self) -> Any:
        return self._window.sidebar_status_connection

    @sidebar_status_connection.setter
    def sidebar_status_connection(self, value: Any) -> None:
        self._window.sidebar_status_connection = value

    @property
    def sidebar_status_dot(self) -> Any:
        return self._window.sidebar_status_dot

    @sidebar_status_dot.setter
    def sidebar_status_dot(self, value: Any) -> None:
        self._window.sidebar_status_dot = value

    @property
    def sidebar_status_model(self) -> Any:
        return self._window.sidebar_status_model

    @sidebar_status_model.setter
    def sidebar_status_model(self, value: Any) -> None:
        self._window.sidebar_status_model = value

    @property
    def subagent_follows(self) -> Any:
        return self._window.subagent_follows

    @subagent_follows.setter
    def subagent_follows(self, value: Any) -> None:
        self._window.subagent_follows = value

    @property
    def welcome_selection(self) -> Any:
        return self._window.chat_page_feature.welcome_selection

    @welcome_selection.setter
    def welcome_selection(self, value: Any) -> None:
        self._window.chat_page_feature.welcome_selection = value

    @property
    def workers(self) -> dict:
        return self._window.workers

    @workers.setter
    def workers(self, value: dict) -> None:
        self._window.workers = value

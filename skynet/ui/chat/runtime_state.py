"""Declared state adapter for chat orchestration; constructed by app."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from skynet.ui.shared.state_view import FeatureRefs, WindowStateAliases

if TYPE_CHECKING:
    from PySide6.QtCore import QThreadPool

    from skynet.storage import RecentChats
    from skynet.ui.chat import ChatPageFeature
    from skynet.ui.dashboard import DashboardFeature
    from skynet.ui.history import HistoryFeature
    from skynet.ui.shared.live_views import LiveViewRegistry
    from skynet.ui.shell import ShellFeature


class RuntimeState(FeatureRefs, WindowStateAliases):
    __slots__ = ("_window",)

    def __init__(self, window: Any):
        self._window = window


    @property
    def _closing(self) -> Any:
        return self._window._closing

    @_closing.setter
    def _closing(self, value: Any) -> None:
        self._window._closing = value

    @property
    def _context_drafts(self) -> Any:
        return self._window._context_drafts

    @_context_drafts.setter
    def _context_drafts(self, value: Any) -> None:
        self._window._context_drafts = value

    @property
    def _dashboard_inline_drafts(self) -> Any:
        return self._window.dashboard_feature.inline_drafts

    @_dashboard_inline_drafts.setter
    def _dashboard_inline_drafts(self, value: Any) -> None:
        self._window.dashboard_feature.inline_drafts = value

    @property
    def _dirty_stream_ids(self) -> Any:
        return self._window._dirty_stream_ids

    @_dirty_stream_ids.setter
    def _dirty_stream_ids(self, value: Any) -> None:
        self._window._dirty_stream_ids = value

    @property
    def _drafts(self) -> Any:
        return self._window._drafts

    @_drafts.setter
    def _drafts(self, value: Any) -> None:
        self._window._drafts = value

    @property
    def _inbox_cancel_workers(self) -> Any:
        return self._window._inbox_cancel_workers

    @_inbox_cancel_workers.setter
    def _inbox_cancel_workers(self, value: Any) -> None:
        self._window._inbox_cancel_workers = value

    @property
    def _inbox_submission_workers(self) -> Any:
        return self._window._inbox_submission_workers

    @_inbox_submission_workers.setter
    def _inbox_submission_workers(self, value: Any) -> None:
        self._window._inbox_submission_workers = value


    @property
    def _model_combo_profile_id(self) -> Any:
        return self._window._model_combo_profile_id

    @_model_combo_profile_id.setter
    def _model_combo_profile_id(self, value: Any) -> None:
        self._window._model_combo_profile_id = value


    @property
    def _opencode_compactions(self) -> Any:
        return getattr(self._window, "_opencode_compactions", None)

    @_opencode_compactions.setter
    def _opencode_compactions(self, value: Any) -> None:
        self._window._opencode_compactions = value

    @property
    def _opencode_inbox_event_cache(self) -> Any:
        return self._window._opencode_inbox_event_cache

    @_opencode_inbox_event_cache.setter
    def _opencode_inbox_event_cache(self, value: Any) -> None:
        self._window._opencode_inbox_event_cache = value


    @property
    def _schedule_save(self) -> Any:
        return self._window._schedule_save

    @_schedule_save.setter
    def _schedule_save(self, value: Any) -> None:
        self._window._schedule_save = value


    @property
    def _stream_rate_timer(self) -> Any:
        return self._window._stream_rate_timer

    @_stream_rate_timer.setter
    def _stream_rate_timer(self, value: Any) -> None:
        self._window._stream_rate_timer = value

    @property
    def _stream_render_timer(self) -> Any:
        return self._window._stream_render_timer

    @_stream_render_timer.setter
    def _stream_render_timer(self, value: Any) -> None:
        self._window._stream_render_timer = value


    @property
    def _written_files_model(self) -> Any:
        return self._window._written_files_model

    @_written_files_model.setter
    def _written_files_model(self, value: Any) -> None:
        self._window._written_files_model = value

    @property
    def active_chat_id(self) -> Any:
        return self._window.active_chat_id

    @active_chat_id.setter
    def active_chat_id(self, value: Any) -> None:
        self._window.active_chat_id = value

    @property
    def chat_page_feature(self) -> ChatPageFeature:
        return self._window.chat_page_feature

    @chat_page_feature.setter
    def chat_page_feature(self, value: ChatPageFeature) -> None:
        self._window.chat_page_feature = value

    @property
    def chats(self) -> Any:
        return self._window.chats

    @chats.setter
    def chats(self, value: Any) -> None:
        self._window.chats = value

    @property
    def connections(self) -> Any:
        return self._window.connections

    @connections.setter
    def connections(self, value: Any) -> None:
        self._window.connections = value

    @property
    def conversations(self) -> Any:
        return self._window.conversations

    @conversations.setter
    def conversations(self, value: Any) -> None:
        self._window.conversations = value

    @property
    def dashboard_feature(self) -> DashboardFeature:
        return self._window.dashboard_feature

    @dashboard_feature.setter
    def dashboard_feature(self, value: DashboardFeature) -> None:
        self._window.dashboard_feature = value

    @property
    def _record_activity(self) -> Any:
        return self._window.dashboard_feature.record_activity

    @property
    def generation(self) -> Any:
        return self._window.generation

    @generation.setter
    def generation(self, value: Any) -> None:
        self._window.generation = value

    @property
    def history_feature(self) -> HistoryFeature:
        return self._window.history_feature

    @history_feature.setter
    def history_feature(self, value: HistoryFeature) -> None:
        self._window.history_feature = value

    @property
    def isActiveWindow(self) -> Any:
        return self._window.isActiveWindow

    @isActiveWindow.setter
    def isActiveWindow(self, value: Any) -> None:
        self._window.isActiveWindow = value

    @property
    def live_views(self) -> LiveViewRegistry:
        return self._window.live_views

    @live_views.setter
    def live_views(self, value: LiveViewRegistry) -> None:
        self._window.live_views = value

    @property
    def pending_project_root(self) -> Any:
        return self._window.pending_project_root

    @pending_project_root.setter
    def pending_project_root(self, value: Any) -> None:
        self._window.pending_project_root = value

    @property
    def pool(self) -> QThreadPool:
        return self._window.pool

    @pool.setter
    def pool(self, value: QThreadPool) -> None:
        self._window.pool = value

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
    def requests(self) -> Any:
        return self._window.requests

    @requests.setter
    def requests(self, value: Any) -> None:
        self._window.requests = value

    @property
    def selected_connection_id(self) -> Any:
        return self._window.selected_connection_id

    @selected_connection_id.setter
    def selected_connection_id(self, value: Any) -> None:
        self._window.selected_connection_id = value

    @property
    def session_chat_ids(self) -> Any:
        return self._window.session_chat_ids

    @session_chat_ids.setter
    def session_chat_ids(self, value: Any) -> None:
        self._window.session_chat_ids = value

    @property
    def settings(self) -> Any:
        return self._window.settings

    @settings.setter
    def settings(self, value: Any) -> None:
        self._window.settings = value

    @property
    def shell_feature(self) -> ShellFeature:
        return self._window.shell_feature

    @shell_feature.setter
    def shell_feature(self, value: ShellFeature) -> None:
        self._window.shell_feature = value

    @property
    def statusBar(self) -> Any:
        return self._window.statusBar

    @statusBar.setter
    def statusBar(self, value: Any) -> None:
        self._window.statusBar = value

    @property
    def subagent_followers(self) -> Any:
        return self._window.subagent_followers

    @subagent_followers.setter
    def subagent_followers(self, value: Any) -> None:
        self._window.subagent_followers = value

    @property
    def subagent_follows(self) -> Any:
        return self._window.subagent_follows

    @subagent_follows.setter
    def subagent_follows(self, value: Any) -> None:
        self._window.subagent_follows = value

    @property
    def subagent_pool(self) -> QThreadPool:
        return self._window.subagent_pool

    @subagent_pool.setter
    def subagent_pool(self, value: QThreadPool) -> None:
        self._window.subagent_pool = value

    @property
    def toast(self) -> Any:
        return self._window.toast

    @toast.setter
    def toast(self, value: Any) -> None:
        self._window.toast = value

    @property
    def width(self) -> Any:
        return self._window.width

    @width.setter
    def width(self, value: Any) -> None:
        self._window.width = value

    @property
    def workers(self) -> Any:
        return self._window.workers

    @workers.setter
    def workers(self, value: Any) -> None:
        self._window.workers = value

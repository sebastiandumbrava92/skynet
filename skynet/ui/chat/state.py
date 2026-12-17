"""Declared state capabilities for the chat presentation feature.

Only this adapter reaches into the composition root. There is no generic
attribute lookup or forwarding; optional attributes keep normal hasattr
semantics, and shared mutable values retain their identities.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from skynet.ui.shared.state_view import FeatureRefs, WindowStateAliases

if TYPE_CHECKING:
    from skynet.chat import ChatRuntimeFeature
    from skynet.settings import SettingsService
    from skynet.storage import RecentChats
    from skynet.ui.history import HistoryFeature
    from skynet.ui.shared.live_views import LiveViewRegistry
    from skynet.ui.shell import ShellFeature


class ChatState(FeatureRefs, WindowStateAliases):
    __slots__ = ("_window",)

    def __init__(self, window: Any):
        self._window = window


    @property
    def _chat_workspace_opened(self) -> Any:
        return self._window._chat_workspace_opened

    @_chat_workspace_opened.setter
    def _chat_workspace_opened(self, value: Any) -> None:
        self._window._chat_workspace_opened = value

    @property
    def _context_drafts(self) -> dict:
        return self._window._context_drafts

    @_context_drafts.setter
    def _context_drafts(self, value: dict) -> None:
        self._window._context_drafts = value


    @property
    def _drafts(self) -> dict:
        return self._window._drafts

    @_drafts.setter
    def _drafts(self, value: dict) -> None:
        self._window._drafts = value

    @property
    def _event_expansion(self) -> dict:
        return self._window._event_expansion

    @_event_expansion.setter
    def _event_expansion(self, value: dict) -> None:
        self._window._event_expansion = value

    @property
    def _minimap_focus_guard(self) -> Any:
        return self._window.chat_page_feature.minimap_focus_guard

    @_minimap_focus_guard.setter
    def _minimap_focus_guard(self, value: Any) -> None:
        self._window.chat_page_feature.minimap_focus_guard = value

    @property
    def _older_autoload_timer(self) -> Any:
        return self._window.chat_page_feature.older_autoload_timer

    @_older_autoload_timer.setter
    def _older_autoload_timer(self, value: Any) -> None:
        self._window.chat_page_feature.older_autoload_timer = value

    @property
    def _older_autoload_armed(self) -> Any:
        return self._window.chat_page_feature.older_autoload_armed

    @_older_autoload_armed.setter
    def _older_autoload_armed(self, value: Any) -> None:
        self._window.chat_page_feature.older_autoload_armed = value

    @property
    def _deferred_callables(self) -> Any:
        return self._window.chat_page_feature.deferred_callables


    @property
    def active_chat_id(self) -> str | None:
        return self._window.active_chat_id

    @active_chat_id.setter
    def active_chat_id(self, value: str | None) -> None:
        self._window.active_chat_id = value

    @property
    def mirror_controller(self) -> Any:
        return getattr(self._window, "mirror_controller", None)

    @property
    def session_registry(self) -> Any:
        return getattr(self._window, "session_registry", None)

    @property
    def chat_page_feature(self) -> Any:
        return self._window.chat_page_feature

    @chat_page_feature.setter
    def chat_page_feature(self, value: Any) -> None:
        self._window.chat_page_feature = value

    @property
    def chat_runtime_feature(self) -> ChatRuntimeFeature:
        return self._window.chat_runtime_feature

    @chat_runtime_feature.setter
    def chat_runtime_feature(self, value: ChatRuntimeFeature) -> None:
        self._window.chat_runtime_feature = value

    @property
    def chat_scroll(self) -> Any:
        return self._window.chat_page_feature.chat_scroll

    @chat_scroll.setter
    def chat_scroll(self, value: Any) -> None:
        self._window.chat_page_feature.chat_scroll = value

    @property
    def chats(self) -> list[dict]:
        return self._window.chats

    @chats.setter
    def chats(self, value: list[dict]) -> None:
        self._window.chats = value

    @property
    def composer(self) -> Any:
        return self._window.chat_page_feature.composer

    @composer.setter
    def composer(self, value: Any) -> None:
        self._window.chat_page_feature.composer = value

    @property
    def connections(self) -> list[dict]:
        return self._window.connections

    @connections.setter
    def connections(self, value: list[dict]) -> None:
        self._window.connections = value

    @property
    def history_feature(self) -> HistoryFeature:
        return self._window.history_feature

    @history_feature.setter
    def history_feature(self, value: HistoryFeature) -> None:
        self._window.history_feature = value

    @property
    def jump_bottom_button(self) -> Any:
        return self._window.chat_page_feature.jump_bottom_button

    @jump_bottom_button.setter
    def jump_bottom_button(self, value: Any) -> None:
        self._window.chat_page_feature.jump_bottom_button = value

    @property
    def live_views(self) -> LiveViewRegistry:
        return self._window.live_views

    @live_views.setter
    def live_views(self, value: LiveViewRegistry) -> None:
        self._window.live_views = value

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
    def queue_panel(self) -> Any:
        return self._window.chat_page_feature.queue_panel

    @queue_panel.setter
    def queue_panel(self, value: Any) -> None:
        self._window.chat_page_feature.queue_panel = value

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

    @property
    def turn_minimap(self) -> Any:
        return self._window.chat_page_feature.turn_minimap

    @turn_minimap.setter
    def turn_minimap(self, value: Any) -> None:
        self._window.chat_page_feature.turn_minimap = value

    @property
    def request_for_chat(self):
        return self._window.workspace_feature.request_for_chat

    @property
    def active_chat(self):
        return self._window.workspace_feature.active_chat

    @property
    def chat_context(self):
        return self._window.workspace_feature.chat_context

    @property
    def selected_profile(self):
        return self._window.workspace_feature.selected_profile

    @property
    def save(self):
        return self._window.product_feature.save

    @property
    def show_toast(self):
        return self._window.shell_feature.show_toast

    @property
    def current_project_root(self):
        return self._window.workspace_feature.current_project_root

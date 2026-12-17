"""Declared state capabilities for the workspace presentation feature.

Only this adapter reaches into the composition root. There is no generic
attribute lookup or forwarding; optional attributes keep normal hasattr
semantics, and shared mutable values retain their identities.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from skynet.ui.shared.state_view import FeatureRefs, WindowStateAliases

if TYPE_CHECKING:
    from skynet.settings import SettingsService
    from skynet.storage import RecentChats, SkynetStore
    from skynet.ui.agent import AgentFeature
    from skynet.ui.connections import ConnectionsFeature
    from skynet.ui.models import ModelsFeature
    from skynet.ui.settings import SettingsFeature
    from skynet.ui.shell import ShellFeature


class WorkspaceState(FeatureRefs, WindowStateAliases):
    __slots__ = ("_window",)

    def __init__(self, window: Any):
        self._window = window

    @property
    def _connection_choices_signature(self) -> Any:
        return self._window._connection_choices_signature

    @_connection_choices_signature.setter
    def _connection_choices_signature(self, value: Any) -> None:
        self._window._connection_choices_signature = value

    @property
    def _context_drafts(self) -> dict:
        return self._window._context_drafts

    @_context_drafts.setter
    def _context_drafts(self, value: dict) -> None:
        self._window._context_drafts = value


    @property
    def _model_combo_profile_id(self) -> Any:
        return self._window._model_combo_profile_id

    @_model_combo_profile_id.setter
    def _model_combo_profile_id(self, value: Any) -> None:
        self._window._model_combo_profile_id = value

    @property
    def _project_choices_signature(self) -> Any:
        return self._window._project_choices_signature

    @_project_choices_signature.setter
    def _project_choices_signature(self, value: Any) -> None:
        self._window._project_choices_signature = value

    @property
    def _recovery_snapshot(self) -> Any:
        return self._window._recovery_snapshot

    @_recovery_snapshot.setter
    def _recovery_snapshot(self, value: Any) -> None:
        self._window._recovery_snapshot = value

    @property
    def active_chat_id(self) -> str | None:
        return self._window.active_chat_id

    @active_chat_id.setter
    def active_chat_id(self, value: str | None) -> None:
        self._window.active_chat_id = value

    @property
    def agent_feature(self) -> AgentFeature:
        return self._window.agent_feature

    @agent_feature.setter
    def agent_feature(self, value: AgentFeature) -> None:
        self._window.agent_feature = value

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
    def connections_feature(self) -> ConnectionsFeature:
        return self._window.connections_feature

    @connections_feature.setter
    def connections_feature(self, value: ConnectionsFeature) -> None:
        self._window.connections_feature = value

    @property
    def conversations(self) -> Any:
        return self._window.conversations

    @conversations.setter
    def conversations(self, value: Any) -> None:
        self._window.conversations = value

    @property
    def data(self) -> Any:
        return self._window.data

    @data.setter
    def data(self, value: Any) -> None:
        self._window.data = value

    @property
    def models_feature(self) -> ModelsFeature:
        return self._window.models_feature

    @models_feature.setter
    def models_feature(self, value: ModelsFeature) -> None:
        self._window.models_feature = value

    @property
    def pending_project_root(self) -> str:
        return self._window.pending_project_root

    @pending_project_root.setter
    def pending_project_root(self, value: str) -> None:
        self._window.pending_project_root = value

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
    def selected_connection_id(self) -> str:
        return self._window.selected_connection_id

    @selected_connection_id.setter
    def selected_connection_id(self, value: str) -> None:
        self._window.selected_connection_id = value

    @property
    def settings(self) -> dict:
        return self._window.settings

    @settings.setter
    def settings(self, value: dict) -> None:
        self._window.settings = value

    @property
    def settings_feature(self) -> SettingsFeature:
        return self._window.settings_feature

    @settings_feature.setter
    def settings_feature(self, value: SettingsFeature) -> None:
        self._window.settings_feature = value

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
    def store(self) -> SkynetStore:
        return self._window.store

    @store.setter
    def store(self, value: SkynetStore) -> None:
        self._window.store = value

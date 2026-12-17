"""Declared state capabilities for the connections presentation feature.

Only this adapter reaches into the composition root. There is no generic
attribute lookup or forwarding; optional attributes keep normal hasattr
semantics, and shared mutable values retain their identities.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from skynet.ui.shared.state_view import FeatureRefs, WindowStateAliases

if TYPE_CHECKING:
    from PySide6.QtCore import QThreadPool

    from skynet.settings import SettingsService
    from skynet.storage import SkynetStore
    from skynet.ui.shell import ShellFeature


class ConnectionsState(FeatureRefs, WindowStateAliases):
    __slots__ = ("_window",)

    def __init__(self, window: Any):
        self._window = window

    @property
    def _closing(self) -> bool:
        return self._window._closing

    @_closing.setter
    def _closing(self, value: bool) -> None:
        self._window._closing = value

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
    def connections_page(self) -> Any:
        return self._window.connections_feature.connections_page

    @connections_page.setter
    def connections_page(self, value: Any) -> None:
        self._window.connections_feature.connections_page = value

    @property
    def conversations(self) -> Any:
        return self._window.conversations

    @conversations.setter
    def conversations(self, value: Any) -> None:
        self._window.conversations = value

    @property
    def pool(self) -> QThreadPool:
        return self._window.pool

    @pool.setter
    def pool(self, value: QThreadPool) -> None:
        self._window.pool = value

    @property
    def quiet_model_errors(self) -> set[str]:
        return self._window.quiet_model_errors

    @quiet_model_errors.setter
    def quiet_model_errors(self, value: set[str]) -> None:
        self._window.quiet_model_errors = value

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
    def settings_service(self) -> SettingsService:
        return self._window.settings_service

    @settings_service.setter
    def settings_service(self, value: SettingsService) -> None:
        self._window.settings_service = value

    @property
    def settings_tabs(self) -> Any:
        return self._window.settings_feature.settings_tabs

    @settings_tabs.setter
    def settings_tabs(self, value: Any) -> None:
        self._window.settings_feature.settings_tabs = value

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

    @property
    def workers(self) -> dict:
        return self._window.workers

    @workers.setter
    def workers(self, value: dict) -> None:
        self._window.workers = value

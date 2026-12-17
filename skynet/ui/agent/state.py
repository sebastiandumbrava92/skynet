"""Declared state capabilities for the agent presentation feature.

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
    from skynet.ui.shell import ShellFeature


class AgentState(FeatureRefs, WindowStateAliases):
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
    def _model_detail_views(self) -> Any:
        return self._window.models_feature.model_detail_views

    @_model_detail_views.setter
    def _model_detail_views(self, value: Any) -> None:
        self._window.models_feature.model_detail_views = value

    @property
    def connections(self) -> list[dict]:
        return self._window.connections

    @connections.setter
    def connections(self, value: list[dict]) -> None:
        self._window.connections = value

    @property
    def pool(self) -> QThreadPool:
        return self._window.pool

    @pool.setter
    def pool(self, value: QThreadPool) -> None:
        self._window.pool = value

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
    def shell_feature(self) -> ShellFeature:
        return self._window.shell_feature

    @shell_feature.setter
    def shell_feature(self, value: ShellFeature) -> None:
        self._window.shell_feature = value

    @property
    def workers(self) -> dict:
        return self._window.workers

    @workers.setter
    def workers(self, value: dict) -> None:
        self._window.workers = value

"""Declared state capabilities for the product presentation feature.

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
    from skynet.storage import RecentChats, SkynetStore
    from skynet.ui.agent import AgentFeature
    from skynet.ui.chat import ChatPageFeature
    from skynet.ui.dashboard import DashboardFeature
    from skynet.ui.history import HistoryFeature
    from skynet.ui.models import ModelsFeature
    from skynet.ui.product import ProductFeature
    from skynet.ui.shell import ShellFeature
    from skynet.ui.workspace import WorkspaceFeature


class ProductState(FeatureRefs, WindowStateAliases):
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
    def _context_drafts(self) -> dict:
        return self._window._context_drafts

    @_context_drafts.setter
    def _context_drafts(self, value: dict) -> None:
        self._window._context_drafts = value


    @property
    def _diagnostics(self) -> Any:
        return self._window._diagnostics

    @_diagnostics.setter
    def _diagnostics(self, value: Any) -> None:
        self._window._diagnostics = value

    @property
    def _drafts(self) -> dict:
        return self._window._drafts

    @_drafts.setter
    def _drafts(self, value: dict) -> None:
        self._window._drafts = value

    @property
    def _model_combo_profile_id(self) -> Any:
        return self._window._model_combo_profile_id

    @_model_combo_profile_id.setter
    def _model_combo_profile_id(self, value: Any) -> None:
        self._window._model_combo_profile_id = value

    @property
    def _model_combo_signature(self) -> Any:
        return self._window._model_combo_signature

    @_model_combo_signature.setter
    def _model_combo_signature(self, value: Any) -> None:
        self._window._model_combo_signature = value

    @property
    def _notified_chat_id(self) -> Any:
        return self._window._notified_chat_id

    @_notified_chat_id.setter
    def _notified_chat_id(self, value: Any) -> None:
        self._window._notified_chat_id = value

    @property
    def _read_jobs(self) -> Any:
        return self._window._read_jobs

    @_read_jobs.setter
    def _read_jobs(self, value: Any) -> None:
        self._window._read_jobs = value


    @property
    def _tray(self) -> Any:
        return self._window._tray

    @_tray.setter
    def _tray(self, value: Any) -> None:
        self._window._tray = value

    @property
    def mirror_controller(self) -> Any:
        return getattr(self._window, "mirror_controller", None)

    @property
    def session_registry(self) -> Any:
        return getattr(self._window, "session_registry", None)

    @property
    def activateWindow(self) -> Any:
        return self._window.activateWindow

    @activateWindow.setter
    def activateWindow(self, value: Any) -> None:
        self._window.activateWindow = value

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
    def memory_summary_label(self) -> Any:
        return getattr(self._window, "memory_summary_label", None)

    @memory_summary_label.setter
    def memory_summary_label(self, value: Any) -> None:
        self._window.memory_summary_label = value

    @property
    def free_memory_button(self) -> Any:
        return getattr(self._window, "free_memory_button", None)

    @free_memory_button.setter
    def free_memory_button(self, value: Any) -> None:
        self._window.free_memory_button = value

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
    def isVisible(self) -> Any:
        return self._window.isVisible

    @isVisible.setter
    def isVisible(self, value: Any) -> None:
        self._window.isVisible = value

    @property
    def models_feature(self) -> ModelsFeature:
        return self._window.models_feature

    @models_feature.setter
    def models_feature(self, value: ModelsFeature) -> None:
        self._window.models_feature = value

    @property
    def notifier(self) -> Any:
        return self._window.notifier

    @notifier.setter
    def notifier(self, value: Any) -> None:
        self._window.notifier = value

    @property
    def pool(self) -> QThreadPool:
        return self._window.pool

    @pool.setter
    def pool(self, value: QThreadPool) -> None:
        self._window.pool = value

    @property
    def read_pool(self) -> QThreadPool:
        return self._window.read_pool

    @read_pool.setter
    def read_pool(self, value: QThreadPool) -> None:
        self._window.read_pool = value

    @property
    def product_feature(self) -> ProductFeature:
        return self._window.product_feature

    @product_feature.setter
    def product_feature(self, value: ProductFeature) -> None:
        self._window.product_feature = value

    @property
    def queue(self) -> Any:
        return self._window.queue

    @queue.setter
    def queue(self, value: Any) -> None:
        self._window.queue = value

    @property
    def raise_(self) -> Any:
        return self._window.raise_

    @raise_.setter
    def raise_(self, value: Any) -> None:
        self._window.raise_ = value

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
    def server_settings_button(self) -> Any:
        return self._window.server_settings_button

    @server_settings_button.setter
    def server_settings_button(self, value: Any) -> None:
        self._window.server_settings_button = value

    @property
    def settings(self) -> dict:
        return self._window.settings

    @settings.setter
    def settings(self, value: dict) -> None:
        self._window.settings = value

    @property
    def settings_nav(self) -> Any:
        return self._window.settings_feature.settings_nav

    @settings_nav.setter
    def settings_nav(self, value: Any) -> None:
        self._window.settings_feature.settings_nav = value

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
    def show(self) -> Any:
        return self._window.show

    @show.setter
    def show(self, value: Any) -> None:
        self._window.show = value

    @property
    def showNormal(self) -> Any:
        return self._window.showNormal

    @showNormal.setter
    def showNormal(self, value: Any) -> None:
        self._window.showNormal = value

    @property
    def statusBar(self) -> Any:
        return self._window.statusBar

    @statusBar.setter
    def statusBar(self, value: Any) -> None:
        self._window.statusBar = value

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

    @property
    def workspace_feature(self) -> WorkspaceFeature:
        return self._window.workspace_feature

    @workspace_feature.setter
    def workspace_feature(self, value: WorkspaceFeature) -> None:
        self._window.workspace_feature = value

    @property
    def winId(self) -> Any:
        return self._window.winId

    @winId.setter
    def winId(self, value: Any) -> None:
        self._window.winId = value

    @property
    def windowHandle(self) -> Any:
        return self._window.windowHandle

    @windowHandle.setter
    def windowHandle(self, value: Any) -> None:
        self._window.windowHandle = value

    @property
    def windowState(self) -> Any:
        return self._window.windowState

    @windowState.setter
    def windowState(self, value: Any) -> None:
        self._window.windowState = value

    @property
    def setWindowState(self) -> Any:
        return self._window.setWindowState

    @setWindowState.setter
    def setWindowState(self, value: Any) -> None:
        self._window.setWindowState = value

    @property
    def _chat_workspace_opened(self) -> Any:
        return self._window._chat_workspace_opened

    @_chat_workspace_opened.setter
    def _chat_workspace_opened(self, value: Any) -> None:
        self._window._chat_workspace_opened = value

    @property
    def _deferred_save_timer(self) -> Any:
        return self._window._deferred_save_timer

    @_deferred_save_timer.setter
    def _deferred_save_timer(self, value: Any) -> None:
        self._window._deferred_save_timer = value

    @property
    def _product_ready(self) -> Any:
        return self._window._product_ready

    @_product_ready.setter
    def _product_ready(self, value: Any) -> None:
        self._window._product_ready = value

    @property
    def _recovery_snapshot(self) -> Any:
        return self._window._recovery_snapshot

    @_recovery_snapshot.setter
    def _recovery_snapshot(self, value: Any) -> None:
        self._window._recovery_snapshot = value

    @property
    def chat_page_feature(self) -> ChatPageFeature:
        return self._window.chat_page_feature

    @chat_page_feature.setter
    def chat_page_feature(self, value: ChatPageFeature) -> None:
        self._window.chat_page_feature = value

    @property
    def pending_project_root(self) -> Any:
        return self._window.pending_project_root

    @pending_project_root.setter
    def pending_project_root(self, value: Any) -> None:
        self._window.pending_project_root = value

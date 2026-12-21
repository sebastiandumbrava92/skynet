"""Declared state capabilities for the shell presentation feature.

Only this adapter reaches into the composition root. There is no generic
attribute lookup or forwarding; optional attributes keep normal hasattr
semantics, and shared mutable values retain their identities.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from skynet.ui.shared.state_view import FeatureRefs, WindowStateAliases

if TYPE_CHECKING:
    from skynet.settings import SettingsService
    from skynet.ui.agent import AgentFeature
    from skynet.ui.chat import ChatPageFeature
    from skynet.ui.connections import ConnectionsFeature
    from skynet.ui.dashboard import DashboardFeature
    from skynet.ui.history import HistoryFeature
    from skynet.ui.models import ModelsFeature
    from skynet.ui.product import ProductFeature
    from skynet.ui.prompts import PromptsFeature
    from skynet.ui.settings import SettingsFeature
    from skynet.ui.shared.live_views import LiveViewRegistry


class ShellState(FeatureRefs, WindowStateAliases):
    __slots__ = ("_window",)

    def __init__(self, window: Any):
        self._window = window

    @property
    def PAGES(self) -> Any:
        return self._window.PAGES

    @PAGES.setter
    def PAGES(self, value: Any) -> None:
        self._window.PAGES = value

    @property
    def _chat_workspace_opened(self) -> Any:
        return self._window._chat_workspace_opened

    @_chat_workspace_opened.setter
    def _chat_workspace_opened(self, value: Any) -> None:
        self._window._chat_workspace_opened = value

    @property
    def _sidebar_animation(self) -> Any:
        return self._window.shell_feature.sidebar_animation

    @_sidebar_animation.setter
    def _sidebar_animation(self, value: Any) -> None:
        self._window.shell_feature.sidebar_animation = value

    @property
    def active_chat_id(self) -> str | None:
        return self._window.active_chat_id

    @active_chat_id.setter
    def active_chat_id(self, value: str | None) -> None:
        self._window.active_chat_id = value

    @property
    def activity_button(self) -> Any:
        return self._window.shell_feature.activity_button

    @activity_button.setter
    def activity_button(self, value: Any) -> None:
        self._window.shell_feature.activity_button = value

    @property
    def agent_feature(self) -> AgentFeature:
        return self._window.agent_feature

    @agent_feature.setter
    def agent_feature(self, value: AgentFeature) -> None:
        self._window.agent_feature = value

    @property
    def brain_mark(self) -> Any:
        return self._window.shell_feature.brain_mark

    @brain_mark.setter
    def brain_mark(self, value: Any) -> None:
        self._window.shell_feature.brain_mark = value

    @property
    def brand_mark(self) -> Any:
        """Compatibility alias for the fixed brain mark."""
        return self._window.shell_feature.brain_mark

    @brand_mark.setter
    def brand_mark(self, value: Any) -> None:
        self._window.shell_feature.brain_mark = value

    @property
    def chat_page_feature(self) -> ChatPageFeature:
        return self._window.chat_page_feature

    @chat_page_feature.setter
    def chat_page_feature(self, value: ChatPageFeature) -> None:
        self._window.chat_page_feature = value

    @property
    def mirror_controller(self) -> Any:
        return getattr(self._window, "mirror_controller", None)

    @property
    def chats(self) -> list[dict]:
        return self._window.chats

    @chats.setter
    def chats(self, value: list[dict]) -> None:
        self._window.chats = value

    @property
    def command_bar(self) -> Any:
        return self._window.command_bar

    @command_bar.setter
    def command_bar(self, value: Any) -> None:
        self._window.command_bar = value

    @property
    def command_button(self) -> Any:
        return self._window.command_button

    @command_button.setter
    def command_button(self, value: Any) -> None:
        self._window.command_button = value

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
    def dashboard_feature(self) -> DashboardFeature:
        return self._window.dashboard_feature

    @dashboard_feature.setter
    def dashboard_feature(self, value: DashboardFeature) -> None:
        self._window.dashboard_feature = value

    @property
    def delete_chat_button(self) -> Any:
        return self._window.history_feature.delete_chat_button

    @delete_chat_button.setter
    def delete_chat_button(self, value: Any) -> None:
        self._window.history_feature.delete_chat_button = value

    @property
    def findChildren(self) -> Any:
        return self._window.findChildren

    @findChildren.setter
    def findChildren(self, value: Any) -> None:
        self._window.findChildren = value

    @property
    def follow_system_check(self) -> Any:
        return self._window.settings_feature.follow_system_check

    @follow_system_check.setter
    def follow_system_check(self, value: Any) -> None:
        self._window.settings_feature.follow_system_check = value

    @property
    def height(self) -> Any:
        return self._window.height

    @height.setter
    def height(self, value: Any) -> None:
        self._window.height = value

    @property
    def history_feature(self) -> HistoryFeature:
        return self._window.history_feature

    @history_feature.setter
    def history_feature(self, value: HistoryFeature) -> None:
        self._window.history_feature = value

    @property
    def isFullScreen(self) -> Any:
        return self._window.isFullScreen

    @isFullScreen.setter
    def isFullScreen(self, value: Any) -> None:
        self._window.isFullScreen = value

    @property
    def isMaximized(self) -> Any:
        return self._window.isMaximized

    @isMaximized.setter
    def isMaximized(self, value: Any) -> None:
        self._window.isMaximized = value

    @property
    def live_views(self) -> LiveViewRegistry:
        return self._window.live_views

    @live_views.setter
    def live_views(self, value: LiveViewRegistry) -> None:
        self._window.live_views = value

    @property
    def minimumHeight(self) -> Any:
        return self._window.minimumHeight

    @minimumHeight.setter
    def minimumHeight(self, value: Any) -> None:
        self._window.minimumHeight = value

    @property
    def minimumWidth(self) -> Any:
        return self._window.minimumWidth

    @minimumWidth.setter
    def minimumWidth(self, value: Any) -> None:
        self._window.minimumWidth = value

    @property
    def models_feature(self) -> ModelsFeature:
        return self._window.models_feature

    @models_feature.setter
    def models_feature(self, value: ModelsFeature) -> None:
        self._window.models_feature = value

    @property
    def options_button(self) -> Any:
        return self._window.shell_feature.options_button

    @options_button.setter
    def options_button(self, value: Any) -> None:
        self._window.shell_feature.options_button = value

    @property
    def page_icon(self) -> Any:
        return self._window.shell_feature.page_icon

    @page_icon.setter
    def page_icon(self, value: Any) -> None:
        self._window.shell_feature.page_icon = value

    @property
    def prompts_feature(self) -> PromptsFeature:
        return self._window.prompts_feature

    @prompts_feature.setter
    def prompts_feature(self, value: PromptsFeature) -> None:
        self._window.prompts_feature = value

    @property
    def product_feature(self) -> ProductFeature:
        return self._window.product_feature

    @product_feature.setter
    def product_feature(self, value: ProductFeature) -> None:
        self._window.product_feature = value

    @property
    def quick_actions_button(self) -> Any:
        return self._window.quick_actions_button

    @quick_actions_button.setter
    def quick_actions_button(self, value: Any) -> None:
        self._window.quick_actions_button = value

    @property
    def screen(self) -> Any:
        return self._window.screen

    @screen.setter
    def screen(self, value: Any) -> None:
        self._window.screen = value

    @property
    def setCentralWidget(self) -> Any:
        return self._window.setCentralWidget

    @setCentralWidget.setter
    def setCentralWidget(self, value: Any) -> None:
        self._window.setCentralWidget = value

    @property
    def setGeometry(self) -> Any:
        return self._window.setGeometry

    @setGeometry.setter
    def setGeometry(self, value: Any) -> None:
        self._window.setGeometry = value

    @property
    def setPalette(self) -> Any:
        return self._window.setPalette

    @setPalette.setter
    def setPalette(self, value: Any) -> None:
        self._window.setPalette = value

    @property
    def setUpdatesEnabled(self) -> Any:
        return self._window.setUpdatesEnabled

    @setUpdatesEnabled.setter
    def setUpdatesEnabled(self, value: Any) -> None:
        self._window.setUpdatesEnabled = value

    @property
    def setWindowIcon(self) -> Any:
        return self._window.setWindowIcon

    @setWindowIcon.setter
    def setWindowIcon(self, value: Any) -> None:
        self._window.setWindowIcon = value

    @property
    def setWindowTitle(self) -> Any:
        return self._window.setWindowTitle

    @setWindowTitle.setter
    def setWindowTitle(self, value: Any) -> None:
        self._window.setWindowTitle = value

    @property
    def showFullScreen(self) -> Any:
        return self._window.showFullScreen

    @showFullScreen.setter
    def showFullScreen(self, value: Any) -> None:
        self._window.showFullScreen = value

    @property
    def showMaximized(self) -> Any:
        return self._window.showMaximized

    @showMaximized.setter
    def showMaximized(self, value: Any) -> None:
        self._window.showMaximized = value

    @property
    def showNormal(self) -> Any:
        return self._window.showNormal

    @showNormal.setter
    def showNormal(self, value: Any) -> None:
        self._window.showNormal = value

    @property
    def settings(self) -> dict:
        return self._window.settings

    @settings.setter
    def settings(self, value: dict) -> None:
        self._window.settings = value

    @property
    def motion(self):
        return self._window.motion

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
    def settings_tabs(self) -> Any:
        return self._window.settings_feature.settings_tabs

    @settings_tabs.setter
    def settings_tabs(self, value: Any) -> None:
        self._window.settings_feature.settings_tabs = value

    @property
    def sidebar_new_chat_button(self) -> Any:
        return self._window.shell_feature.sidebar_new_chat_button

    @sidebar_new_chat_button.setter
    def sidebar_new_chat_button(self, value: Any) -> None:
        self._window.shell_feature.sidebar_new_chat_button = value

    @property
    def sidebar_status_action(self) -> Any:
        return self._window.sidebar_status_action

    @sidebar_status_action.setter
    def sidebar_status_action(self, value: Any) -> None:
        self._window.sidebar_status_action = value

    @property
    def sidebar_toggle(self) -> Any:
        return self._window.shell_feature.sidebar_toggle

    @sidebar_toggle.setter
    def sidebar_toggle(self, value: Any) -> None:
        self._window.shell_feature.sidebar_toggle = value

    @property
    def statusBar(self) -> Any:
        return self._window.statusBar

    @statusBar.setter
    def statusBar(self, value: Any) -> None:
        self._window.statusBar = value

    @property
    def status_theme(self) -> Any:
        return self._window.shell_feature.status_theme

    @status_theme.setter
    def status_theme(self, value: Any) -> None:
        self._window.shell_feature.status_theme = value

    @property
    def toast(self) -> Any:
        return self._window.toast

    @toast.setter
    def toast(self, value: Any) -> None:
        self._window.toast = value

    @property
    def update(self) -> Any:
        return self._window.update

    @update.setter
    def update(self, value: Any) -> None:
        self._window.update = value

    @property
    def usage_button(self) -> Any:
        return self._window.shell_feature.usage_button

    @usage_button.setter
    def usage_button(self, value: Any) -> None:
        self._window.shell_feature.usage_button = value

    @property
    def width(self) -> Any:
        return self._window.width

    @width.setter
    def width(self, value: Any) -> None:
        self._window.width = value

    @property
    def workspace_splitter(self) -> Any:
        return self._window.shell_feature.workspace_splitter

    @workspace_splitter.setter
    def workspace_splitter(self, value: Any) -> None:
        self._window.shell_feature.workspace_splitter = value

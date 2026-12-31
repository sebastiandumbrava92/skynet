"""Feature factories split out of the composition root."""

from PySide6.QtWidgets import (
    QApplication,
)

from skynet.app.feature_wiring import create_file_viewer, create_inspector
from skynet.app.save_coordinator import SaveCoordinator
from skynet.chat.runtime import ChatRuntimeFeature
from skynet.platform.appearance import DEFAULT_THEME
from skynet.platform.logging import set_log_level, set_retention
from skynet.ui.agent import AgentFeature
from skynet.ui.agent.state import AgentState
from skynet.ui.chat import ChatPageFeature
from skynet.ui.chat.adapters import (
    HostChatPageActions,
    HostComposerSurface,
    HostConversationSearchSurface,
    HostMessageViewSurface,
    HostPaginationSurface,
)
from skynet.ui.chat.runtime_state import RuntimeState
from skynet.ui.chat.state import ChatState
from skynet.ui.connections import ConnectionsFeature
from skynet.ui.connections.state import ConnectionsState
from skynet.ui.dashboard import DashboardFeature, UsageFeature
from skynet.ui.dashboard.state import DashboardState
from skynet.ui.history import HistoryFeature, RecentsFeature
from skynet.ui.history.state import HistoryState
from skynet.ui.models import ModelsFeature
from skynet.ui.models.state import ModelsState
from skynet.ui.ports.host_actions import HostPageActions, HostSettingsActions
from skynet.ui.ports.host_adapters import (
    HostAgentStatus,
    HostConversationMenu,
    HostFormSurface,
    HostPageState,
    HostPersistence,
    HostRecentsPanels,
    HostRuntimeActions,
    HostSessionChats,
    HostStatusSink,
    HostToastSink,
)
from skynet.ui.product import ProductFeature
from skynet.ui.product.surface_state import ProductState
from skynet.ui.prompts import PromptsFeature
from skynet.ui.settings import SettingsFeature
from skynet.ui.settings.state import SettingsState
from skynet.ui.shared.localization import apply_language
from skynet.ui.shared.theme import (
    build_stylesheet,
    presentation_style,
    set_presentation_style,
    set_theme_name,
    set_ui_font_family,
    system_theme_name,
)
from skynet.ui.shell import ShellFeature
from skynet.ui.shell.state import ShellState
from skynet.ui.workspace import WorkspaceFeature
from skynet.ui.workspace.state import WorkspaceState


def init_core_features(window):
    persistence, toast, status = HostPersistence(window), HostToastSink(window), HostStatusSink(window)
    actions = HostPageActions(window)
    window.agent_feature = AgentFeature(
        AgentState(window), actions=actions, parent=window,
        persistence=persistence, toast=toast, status=status)
    window.workspace_feature = WorkspaceFeature(
        WorkspaceState(window), actions=actions, parent=window, status=status,
        save_coordinator_factory=SaveCoordinator,
        prepare_save=lambda: window.product_feature.prepare_save(),
        messages_for_request=lambda chat: window.chat_runtime_feature.messages_for_request(chat))
    window.settings_feature = SettingsFeature(
        SettingsState(window), actions=HostSettingsActions(window), parent=window,
        persistence=persistence, toast=toast, status=status,
        motion=window.motion)
    window.usage_feature = UsageFeature(
        chats=window.chats, parent=window, settings=window.settings,
        selected_profile=window.workspace_feature.selected_profile)
    window.connections_feature = ConnectionsFeature(
        ConnectionsState(window), actions=actions, parent=window,
        persistence=persistence, status=status,
        reconcile_default_chat_model=window.workspace_feature.reconcile_default_chat_model)
    window.models_feature = ModelsFeature(
        ModelsState(window), actions=actions, parent=window, persistence=persistence, status=status)
    window.prompts_feature = PromptsFeature(
        settings=window.settings, settings_service=window.settings_service,
        actions=actions, parent=window)
    window.dashboard_feature = DashboardFeature(
        DashboardState(window), actions=actions, parent=window,
        persistence=persistence, toast=toast, status=status,
        request_for_chat=window.workspace_feature.request_for_chat,
        selected_profile=window.workspace_feature.selected_profile,
        chat_context=window.workspace_feature.chat_context,
        last_context_tokens=lambda chat: window.chat_runtime_feature.last_context_tokens(chat))
    window.history_feature = HistoryFeature(
        HistoryState(window), actions=actions, parent=window,
        persistence=persistence, toast=toast, status=status,
        search_chat_ids=window.store.search_chat_ids,
        search_text_for_chat=window.store.search_text_for_chat,
        search_fields_for_chat=getattr(window.store, 'search_fields_for_chat', None),
        search_fields_for_chats=getattr(window.store, 'search_fields_for_chats', None),
        run_read=lambda operation, ready, error=None: window.product_feature.run_read(
            operation, ready, error))
    window.recents_feature = RecentsFeature(
        chats=window.chats, recents=window.recents, settings=window.settings,
        persistence=persistence, toast=toast, status=status, parent=window,
        render=lambda: window.recents_feature.render_sidebar_recent(),
        page_state=HostPageState(window), agent_status=HostAgentStatus(window),
        conversation_menu=HostConversationMenu(window), panels=HostRecentsPanels(window),
        session=HostSessionChats(window))


def init_chat_features(window):
    window.chat_page_feature = ChatPageFeature(
        ChatState(window), parent=window, actions=HostChatPageActions(window),
        search_surface=HostConversationSearchSurface(window),
        pagination_surface=HostPaginationSurface(window),
        composer_surface=HostComposerSurface(window), message_surface=HostMessageViewSurface(window),
        settings=window.settings, settings_service=window.settings_service,
        connections=window.connections, chats=window.chats, requests=window.requests, queue=window.queue,
        recents=window.recents, drafts=window._drafts,
        context_drafts=window._context_drafts, event_expansion=window._event_expansion,
        request_for_chat=window.workspace_feature.request_for_chat,
        active_chat=window.workspace_feature.active_chat,
        chat_context=window.workspace_feature.chat_context,
        selected_profile=window.workspace_feature.selected_profile,
        current_project_root=window.workspace_feature.current_project_root,
        save=lambda: window.product_feature.save(),
        show_toast=lambda *args, **kwargs: window.shell_feature.show_toast(*args, **kwargs),
        motion=window.motion,
        start_worker=lambda worker: window.pool.start(worker),
    )
    window.chat_runtime_feature = ChatRuntimeFeature(
        RuntimeState(window), parent=window, settings=window.settings, connections=window.connections,
        chats=window.chats, conversations=window.conversations,
        requests=window.requests, workers=window.workers, queue=window.queue,
        actions=HostRuntimeActions(window),
        turn_registry=window.turn_registry,
        session_registry=window.session_registry,
        finish_generation=lambda request_id, outcome: window.generation.finish(request_id, outcome),
        render_chat=window.chat_page_feature.render_chat,
        refresh_queue=window.chat_page_feature.refresh_queue,
        render_chat_list=lambda: window.product_feature.render_chat_list(),
        render_dashboard=lambda: window.product_feature.render_dashboard_chats(),
        load_chat=window.chat_page_feature.load_chat,
        notify_needs_input=lambda *args: window.product_feature.notify_needs_input(*args),
        form_requested=lambda *args: window.product_feature.on_form_requested(*args),
        form_updated=lambda *args: window.product_feature.on_form_updated(*args),
        request_phase=lambda *args: window.product_feature.on_request_phase(*args),
        work_changed=window.notify_work_changed,
        estimate_context=window.workspace_feature.estimate_chat_context,
        inspector_changed=lambda: window.product_feature.inspector_activity_changed(),
        inbox_submission_workers=window._inbox_submission_workers,
        inbox_event_cache=window._opencode_inbox_event_cache,
        recents=window.recents, drafts=window._drafts, context_drafts=window._context_drafts,
        request_for_chat=window.workspace_feature.request_for_chat,
        active_chat=window.workspace_feature.active_chat,
        chat_context=window.workspace_feature.chat_context,
        selected_profile=window.workspace_feature.selected_profile,
        save=lambda: window.product_feature.save(),
        show_status=lambda text, timeout=0: window.statusBar().showMessage(text, timeout),
        show_toast=lambda *args, **kwargs: window.shell_feature.show_toast(*args, **kwargs),
    )


def init_product_feature(window):
    window.product_feature = ProductFeature(
        ProductState(window), parent=window, actions=HostPageActions(window),
        inspector_factory=lambda product: create_inspector(window, product),
        file_viewer_factory=lambda product: create_file_viewer(window, product),
        settings=window.settings, settings_service=window.settings_service,
        connections=window.connections, chats=window.chats, conversations=window.conversations,
        requests=window.requests, workers=window.workers, queue=window.queue,
        recents=window.recents, drafts=window._drafts, context_drafts=window._context_drafts,
        request_for_chat=window.workspace_feature.request_for_chat,
        active_chat=window.workspace_feature.active_chat,
        selected_profile=window.workspace_feature.selected_profile,
        current_project_root=window.workspace_feature.current_project_root,
        persist_snapshot=window.workspace_feature.save,
        selected_connection_id=lambda: window.selected_connection_id,
        default_chat_model=window.workspace_feature.default_chat_model,
        remember_project_root=window.workspace_feature.remember_project_root,
        load_chat=window.chat_page_feature.load_chat,
        closing=lambda: window._closing,
        session_runtime=window.chat_runtime_feature,
        start_worker=lambda worker: window.pool.start(worker),
        record_activity=window.dashboard_feature.record_activity,
        form_surface=HostFormSurface(window),
        render_chat=window.chat_page_feature.render_chat,
        refresh_response_activity=window.chat_runtime_feature.refresh_response_activity,
        refresh_dashboard=lambda: window.product_feature.render_dashboard_chats(),
        refresh_history=lambda: window.product_feature.render_chat_list(),
        show_status=lambda text, timeout=0: window.statusBar().showMessage(text, timeout),
        show_toast=lambda *args, **kwargs: window.shell_feature.show_toast(*args, **kwargs),
        work_changed=window.notify_work_changed,
    )


def init_shell_and_theme(window):
    window.shell_feature = ShellFeature(
        ShellState(window), parent=window, actions=HostPageActions(window))
    window.settings_service.changed.connect(
        window.chat_page_feature.chat_surface_setting_changed)
    QApplication.instance().setProperty('skynet_text_scale', window.settings.get('text_scale', 100) / 100)
    QApplication.instance().setProperty(
        'skynet_reduced_motion',
        not window.motion.resolved.interface_enabled)
    from skynet.ui.shared.focus import install_focus_guard
    install_focus_guard(QApplication.instance())
    for key in ('chat_drafts', 'context_drafts', 'project_preferences', 'project_drafts', 'inflight_requests'):
        if not isinstance(window.settings.get(key, {}), dict):
            window.settings[key] = {}
    window.agent_feature.initialize_system_prompt_settings()
    window.agent_feature.initialize_agent_state_files()
    window.agent_feature.initialize_tool_policy()
    window.workspace_feature.init_save_coordinator()
    QApplication.instance().aboutToQuit.connect(window.workspace_feature.shutdown_saves)
    apply_language(QApplication.instance(), window.settings.get("language", ""))
    set_log_level(window.settings.get("log_level", "INFO"))
    set_retention(
        int(window.settings.get("log_max_mb", 5)) * 1024 * 1024,
        int(window.settings.get("log_backup_count", 3)),
    )
    initial_theme = str(window.settings.get("appearance", DEFAULT_THEME))
    if window.settings.get("appearance_follow_system"):
        initial_theme = system_theme_name()
    set_theme_name(initial_theme)
    set_ui_font_family(window.settings.get("font_family", ""))
    set_presentation_style(window.settings.get("presentation_style", "capsule"))
    window.shell_feature.restore_window_geometry()
    window.shell_feature.apply_presentation_layout(presentation_style())
    app = QApplication.instance()
    if app is not None:
        sheet = build_stylesheet()
        if app.styleSheet() != sheet:
            app.setStyleSheet(sheet)
    window.shell_feature.apply_palette()
    shadow = getattr(window.chat_page_feature, "composer_shadow", None)
    if shadow is not None and presentation_style() == "capsule":
        shadow.setEnabled(False)

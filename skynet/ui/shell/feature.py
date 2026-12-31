"""Extracted page and feature behavior for Skynet: ShellMixin."""

from PySide6.QtCore import QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from skynet.settings import is_opencode_agent_provider
from skynet.ui.ports.host_adapters import HostPageActions
from skynet.ui.settings.navigation import SETTINGS_TAB_ENTRIES
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import (
    icon,
    icon_button,
    presentation_style_spec,
    state_icon,
    theme_label,
    theme_name,
    theme_palette,
)
from skynet.ui.shared.widgets.activity import ActivityPopup, place_popup
from skynet.ui.shared.widgets.brain_mark import BrainMark
from skynet.ui.shared.widgets.chat_dock import ChatDock
from skynet.ui.shared.widgets.components import (
    label,
    refresh_theme_icons,
    set_theme_icon,
    theme_icon_label,
)
from skynet.ui.shared.widgets.conversation_list import ConversationPage
from skynet.ui.shared.widgets.model_picker import ModelPicker
from skynet.ui.shared.widgets.recents import RecentChatsPanel
from skynet.ui.shared.widgets.selectors import ProjectHistoryActions
from skynet.ui.shared.widgets.workspace import ChatSelector, WorkspaceSplitter
from skynet.ui.shell.chrome import ShellChromeMixin
from skynet.ui.shell.state import ShellState


class ShellFeature(ShellChromeMixin):
    """Explicit shell feature; the window is the host."""

    def __init__(self, host: ShellState, *, actions=None, parent=None):
        self.host, self.actions = host, actions or HostPageActions(host)
        self.parent = parent or host
        self.current_page, self.pages = "Dashboard", {}
        self._fullscreen_restore_maximized = False
        app = QApplication.instance()
        hints = app.styleHints() if app is not None else None
        signal = getattr(hints, "colorSchemeChanged", None)
        if signal is not None:
            signal.connect(self._system_color_scheme_changed)

    def _show_toast(self, text, action_text="", callback=None, timeout=5000):
        host = self.host
        toast = getattr(host, "toast", None)
        if toast is None:
            host.statusBar().showMessage(text, timeout)
            return
        toast.show_message(text, action_text, callback, timeout)

    def _update_window_title(self):
        host = self.host
        chat = self.actions.active_chat()
        title = str(chat.get("title") or "").strip() if chat else ""
        host.setWindowTitle(f"{title} — Skynet" if title and title != "New chat" else "Skynet")

    def _restore_window_geometry(self):
        host = self.host
        geometry = host.settings.get("window_geometry")
        if not isinstance(geometry, (list, tuple)) or len(geometry) != 4:
            return
        try:
            x, y, width, height = (int(value) for value in geometry)
        except (TypeError, ValueError):
            return
        if width >= host.minimumWidth() and height >= host.minimumHeight():
            host.setGeometry(x, y, width, height)

    def _apply_palette(self):
        host = self.host
        palette = theme_palette(theme_name())
        app = QApplication.instance()
        if app is not None:
            app.setPalette(palette)
        host.setPalette(palette)

    def _refresh_theme_assets(self):
        host = self.host
        chrome = getattr(host, "window_chrome", None)
        if chrome is not None:
            chrome.refresh()
        drop_views = getattr(host.chat_page_feature, '_drop_all_chat_views', None)
        if callable(drop_views):
            drop_views()
        self._refresh_shell_icons(host)
        self._refresh_chat_theme(host)
        self._refresh_settings_tabs(host)
        refresh_settings = getattr(host.settings_feature, "refresh_theme", None)
        if callable(refresh_settings):
            refresh_settings()
        refresh_theme_icons(host)
        motion = getattr(host, "motion", None)
        refresh_motion = getattr(motion, "refresh_theme", None)
        if callable(refresh_motion):
            refresh_motion()
        self._refresh_lists_and_pages(host)
        controller = getattr(host, "mirror_controller", None)
        if controller is not None:
            controller.apply_theme()

    def _refresh_shell_icons(self, host):
        self._refresh_brain_icon()
        sidebar_chat_size = 17 if getattr(
            self, "_sidebar_collapsed", False) else 15
        new_chat_icon = icon("message", theme_color("accent_text"), 15)
        if hasattr(host, "sidebar_new_chat_button"):
            self.sidebar_new_chat_button.setIcon(icon(
                "message", theme_color("accent_text"), sidebar_chat_size))
            self.sidebar_new_chat_button.setIconSize(
                QSize(sidebar_chat_size, sidebar_chat_size))
        dashboard = getattr(host, "dashboard_feature", None)
        start_chat = getattr(dashboard, "dashboard_start_button", None)
        if start_chat is not None:
            start_chat.setIcon(new_chat_icon)
        if hasattr(host, "sidebar_status_action"):
            host.sidebar_status_action.setIcon(icon("arrow-up-right", theme_color("text_faint"), 13))
        if hasattr(host, "command_bar"):
            host.command_bar.refresh()
        for name, icon_name in host.PAGES:
            button = self.nav_buttons.get(name)
            if button is None:
                continue
            button.setIcon(state_icon(
                icon_name, 18, theme_color("text_muted"), theme_color("accent")))
        if hasattr(host, "page_icon"):
            icons = {"Dashboard": "home", "Prompts": "notes",
                     "History": "history", "Agent": "agent",
                     "Settings": "settings", "Chat": "chat"}
            name = self.current_page
            set_theme_icon(
                self.page_icon, icons.get(name, "home"), 18,
                "accent" if name == "Chat" else "text_faint", 1.5)
        if hasattr(host, "sidebar_toggle"):
            self.sidebar_toggle.setIcon(icon("panel-left", theme_color("text_muted"), 17))
        if hasattr(host, "activity_button"):
            update_activity = getattr(host.dashboard_feature, "_update_activity_indicator", None)
            if callable(update_activity):
                update_activity()
            else:
                self.activity_button.setIcon(icon("bell", theme_color("text_muted"), 17))
        viewer = getattr(self, '_activity_popup', None)
        if viewer is not None:
            viewer._signature = None
            viewer.refresh()
        if hasattr(self, "options_button"):
            self.options_button.setIcon(icon("more", theme_color("text_muted"), 17))
        if hasattr(host, "usage_button"):
            self.usage_button.setIcon(icon("chart", theme_color("text_muted"), 17))
            self.usage_button.setToolTip(
                "Usage statistics from conversations saved in Skynet")
        for swatch in getattr(host.settings_feature, "theme_swatches", {}).values():
            swatch.update()
        if hasattr(host, "status_theme"):
            self.status_theme.setText(f"{theme_label()} theme")
        if hasattr(host, "command_button"):
            host.command_button.setIcon(icon("search", theme_color("text_muted"), 17))
        if hasattr(host, "quick_actions_button"):
            host.quick_actions_button.setIcon(icon("command", theme_color("text_faint"), 15))

    def _refresh_chat_theme(self, host):
        if hasattr(host, "delete_chat_button"):
            host.history_feature.delete_chat_button.setIcon(icon("trash", theme_color("danger"), 14))
        for key, button in getattr(host.history_feature, "history_filter_buttons", {}).items():
            icon_name = {"all": "layers", "recent": "recents", "favorites": "star",
                         "running": "clock"}.get(key, "layers")
            button.setIcon(icon(icon_name, theme_color("text_faint"), 13))
        panel = getattr(self, "sidebar_recent_panel", None)
        if panel is not None:
            set_theme_icon(panel.empty_icon, "recents", 16, "text_faint", 1.0)
            panel.refresh_scale()
            for index in range(panel.list.count()):
                row = panel.list.itemWidget(panel.list.item(index))
                if row is None:
                    continue
                row.update()
                for child in row.findChildren(QWidget):
                    child.update()
            panel.list.viewport().update()
        if hasattr(self, "sidebar_recents_rail"):
            self.sidebar_recents_rail.setIcon(icon("recents", theme_color("text_muted"), 17))
        dock = getattr(self, "sidebar_chat_dock", None)
        if dock is not None:
            dock.refresh_theme()
        if hasattr(host.chat_page_feature, "inspect_button"):
            host.chat_page_feature.inspect_button.setIcon(icon("layers", theme_color("text"), 16))
        inspector = getattr(host.product_feature, "inspector", None)
        inspector_window = getattr(inspector, "window", None)
        if inspector_window is not None and inspector_window.isVisible():
            inspector_window.apply_theme()
        viewer = getattr(host.product_feature, "file_viewer", None)
        viewer_window = getattr(viewer, "window", None)
        if viewer_window is not None and viewer_window.isVisible():
            viewer_window.apply_theme()
        if hasattr(host.chat_page_feature, "composer_tokens"):
            host.chat_page_feature.thinking_check.setStyleSheet("")
            host.chat_page_feature.context_button.setIcon(icon("plus", theme_color("text_muted"), 14))
            host.chat_page_feature.send_button.refresh_theme()
            refresh_mic = getattr(host.chat_page_feature.mic_button, "refresh_theme", None)
            if callable(refresh_mic):
                refresh_mic()
            refresh_bars = getattr(
                getattr(host.chat_page_feature, "signal_bars", None),
                "refresh_theme", None)
            if callable(refresh_bars):
                refresh_bars()
            host.chat_page_feature.stop_button.setIcon(icon("stop", theme_color("danger"), 20))
            host.chat_page_feature.chat_health.setIcon(icon("wifi", theme_color("text_faint"), 14))
        queue_panel = getattr(host.chat_page_feature, "queue_panel", None)
        refresh_queue_theme = getattr(queue_panel, "refresh_theme", None)
        if callable(refresh_queue_theme):
            refresh_queue_theme()
        empty_mark = getattr(host.chat_page_feature, "empty_chat_mark", None)
        refresh_empty_mark = getattr(empty_mark, "refresh_theme", None)
        if callable(refresh_empty_mark):
            refresh_empty_mark()

    def _refresh_settings_tabs(self, host):
        for tabs, entries in ((getattr(host.settings_feature, "settings_tabs", None),
                               SETTINGS_TAB_ENTRIES),
                (getattr(host.agent_feature, "agent_tabs", None), (
                    ("Permissions", "shield"), ("Tools", "tool"), ("State files", "file"),
                    ("System prompts", "edit"), ("Builder", "edit")))):
            if tabs is None:
                continue
            for index, (_title, icon_name) in enumerate(entries):
                tabs.setTabIcon(index, icon(icon_name, theme_color("text_muted"), 17))
        for shell in (getattr(host.settings_feature, "settings_nav", None), getattr(host.agent_feature, "agent_nav", None)):
            if shell is None:
                continue
            for button, (_title, icon_name) in zip(
                    getattr(shell, "nav_buttons", []),
                    getattr(shell, "nav_entries", []), strict=False):
                button.setIcon(state_icon(
                    icon_name, 17, theme_color("text_muted"), theme_color("accent")))

    def _refresh_lists_and_pages(self, host):
        # Custom-painted lists read theme colors during paint, so a viewport
        # update is enough. Item-widget cards only need their build-time icon
        # pixmaps refreshed.
        if hasattr(host.history_feature, "history_list"):
            host.history_feature.history_list.viewport().update()
        if hasattr(host.dashboard_feature, "dashboard_chat_list"):
            for row in range(host.dashboard_feature.dashboard_chat_list.count()):
                item = host.dashboard_feature.dashboard_chat_list.item(row)
                card = host.dashboard_feature.dashboard_chat_list.itemWidget(item)
                apply_theme = getattr(card, "apply_theme", None)
                if callable(apply_theme):
                    apply_theme()
            host.dashboard_feature.dashboard_chat_list.viewport().update()
        prompts_feature = getattr(host, "prompts_feature", None)
        apply_prompt_theme = getattr(prompts_feature, "_apply_theme", None)
        if callable(apply_prompt_theme):
            apply_prompt_theme()
        live_cards = getattr(host.dashboard_feature, "dashboard_live_cards", None)
        if live_cards is not None:
            live_cards.apply_theme()
        agents_panel = getattr(host.dashboard_feature, "dashboard_agents_panel", None)
        if agents_panel is not None:
            agents_panel.apply_theme()
        if hasattr(host.connections_feature, "connection_cards_layout"):
            if self.actions.connections_page_visible():
                self.actions.render_connection_cards(force=True)
            else:
                host.connections_feature.connections_dirty = True
        if hasattr(host.models_feature, "model_list_layout"):
            if self.actions.models_page_visible():
                self.actions.render_models(force=True)
            else:
                host.models_feature.models_dirty = True
        if hasattr(host.chat_page_feature, "chat_health"):
            self.actions.update_chat_status()



    def _build_shell(self):
        host = self.host
        outer = QFrame()
        outer.setObjectName("appShell")
        outer.setFrameShape(QFrame.Shape.NoFrame)
        row = QHBoxLayout(outer)
        row.setContentsMargins(0, 10, 10, 0)
        row.setSpacing(0)
        self._shell_row = row
        host.setCentralWidget(outer)

        self.sidebar = QWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.sidebar.setMinimumWidth(180)
        self.sidebar.setMaximumWidth(400)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(18, 20, 18, 16)
        side.setSpacing(6)
        self._sidebar_layout = side
        self._build_sidebar_contents(side)
        self.workspace_splitter = WorkspaceSplitter()
        self.workspace_splitter.addWidget(self.sidebar)
        row.addWidget(self.workspace_splitter)

        right = QWidget()
        right.setObjectName("workspaceSurface")
        right.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(28, 20, 28, 8)
        right_layout.setSpacing(18)
        self._workspace_layout = right_layout
        right.setMinimumWidth(660)
        self.workspace_splitter.addWidget(right)
        self.workspace_splitter.setStretchFactor(0, 0)
        self.workspace_splitter.setStretchFactor(1, 1)
        try:
            sidebar_width = max(180, min(400, int(host.settings.get("sidebar_width", 252))))
        except (ValueError, TypeError, OverflowError):
            sidebar_width = 252
        self.workspace_splitter.setSizes([sidebar_width, host.width() - sidebar_width - 6])
        self._sidebar_save_timer = QTimer(self.parent)
        self._sidebar_save_timer.setSingleShot(True)
        self._sidebar_save_timer.setInterval(250)
        self._sidebar_save_timer.timeout.connect(self.actions.save_data)
        self.workspace_splitter.splitterMoved.connect(self._sidebar_resized)
        self.workspace_splitter.reset_requested.connect(self._reset_sidebar_width)
        self._build_topbar(right_layout)

        self.stack = QStackedWidget()
        right_layout.addWidget(self.stack, 1)
        self._build_status_bar()
        self._sidebar_collapsed = False
        self._sidebar_animating = False
        self._sidebar_full_width = sidebar_width
        if host.settings.get("sidebar_collapsed"):
            QTimer.singleShot(0, lambda: self._set_sidebar_collapsed(True, animate=False, save=False))

    def _build_sidebar_contents(self, side):
        host = self.host
        brand_row = QHBoxLayout()
        brand_row.setSpacing(9)
        self.brain_mark = BrainMark(
            motion=getattr(host, "motion", None),
            settings=getattr(host, "settings", None),
            settings_service=getattr(host, "settings_service", None),
        )
        self.brain_mark.setFixedSize(36, 36)
        brand_row.addWidget(self.brain_mark)
        self._refresh_brain_icon()
        self.brand_copy_widget = QWidget()
        brand_copy = QVBoxLayout(self.brand_copy_widget)
        brand_copy.setContentsMargins(0, 0, 0, 0)
        brand_copy.setSpacing(0)
        brand = label("Skynet")
        brand.setObjectName("brand")
        brand_copy.addWidget(brand)
        brand_row.addWidget(self.brand_copy_widget, 1)
        side.addLayout(brand_row)
        side.addSpacing(25)

        self.sidebar_new_chat_button = QPushButton("New chat")
        self.sidebar_new_chat_button.setObjectName("sidebarNewChat")
        self.sidebar_new_chat_button.setIcon(icon("message", theme_color("accent_text"), 15))
        self.sidebar_new_chat_button.setIconSize(QSize(15, 15))
        self.sidebar_new_chat_button.setMinimumHeight(42)
        self.sidebar_new_chat_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_new_chat_button.setAccessibleName("New chat")
        self.sidebar_new_chat_button.clicked.connect(self.actions.new_chat)

        self.workspace_label = label("WORKSPACE", "eyebrow")
        self.workspace_label.setContentsMargins(11, 6, 0, 7)
        self.workspace_label.hide()

        self.nav_group = QButtonGroup(self.parent)
        self.nav_group.setExclusive(True)
        self.nav_buttons = {}
        for name, icon_name in host.PAGES:
            button = QPushButton(name)
            button.setObjectName("nav")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setCheckable(True)
            # Leave room for descenders ("g", "p", "y") instead of letting the
            # layout squeeze the text against the button's bottom edge.
            button.setMinimumHeight(40)
            button.setIcon(state_icon(
                icon_name, 18, theme_color("text_muted"), theme_color("accent")))
            button.setIconSize(QSize(18, 18))
            self.nav_group.addButton(button)
            self.nav_buttons[name] = button
            side.addWidget(button)
            button.clicked.connect(lambda checked=False, page=name: self._navigate(page))

        side.addSpacing(14)
        self.sidebar_recent_panel = RecentChatsPanel(
            collapsed=bool(host.settings.get("recents_collapsed", False)))
        self.sidebar_recent_panel.setObjectName("recentChatsPanel")
        self.sidebar_recent_panel.chat_selected.connect(self.actions.open_recent_chat)
        self.sidebar_recent_panel.remove_requested.connect(self.actions.remove_recent_chat)
        self.sidebar_recent_panel.pin_requested.connect(self.actions.set_recent_pinned)
        self.sidebar_recent_panel.clear_requested.connect(self.actions.clear_recents)
        self.sidebar_recent_panel.context_requested.connect(self.actions.recent_context_menu)
        self.sidebar_recent_panel.collapsed_changed.connect(self.actions.recents_collapsed_changed)
        side.addWidget(self.sidebar_recent_panel)
        self.recents_label = self.sidebar_recent_panel.title_label
        self.recents_count = self.sidebar_recent_panel.count_label
        self.recents_clear_button = self.sidebar_recent_panel.clear_button
        self.recent_header_widget = self.sidebar_recent_panel.header
        self.sidebar_recent_list = self.sidebar_recent_panel.list
        # The expanded panel and the collapsed chat dock share the same
        # stretch slot: only one of them is ever visible.
        self._sidebar_expanded_space = QWidget()
        self._sidebar_expanded_space.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self._sidebar_expanded_space.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        side.addWidget(self._sidebar_expanded_space, 1)
        self.sidebar_chat_dock = ChatDock()
        self.sidebar_chat_dock.chat_selected.connect(self.actions.open_recent_chat)
        self.sidebar_chat_dock.context_requested.connect(
            self.actions.recent_context_menu)
        self.sidebar_chat_dock.hide()
        side.addWidget(self.sidebar_chat_dock, 1)
        side.addSpacing(12)
        self.sidebar_recents_rail = icon_button(
            "recents", "Recent chats", theme_color("text_muted"), 17)
        self.sidebar_recents_rail.setFixedHeight(37)
        self.sidebar_recents_rail.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_recents_rail.clicked.connect(self._show_recents_popup)
        self.sidebar_recents_rail.hide()
        self.sidebar_recents_badge = QLabel(self.sidebar_recents_rail)
        self.sidebar_recents_badge.setObjectName("railOverflowBadge")
        self.sidebar_recents_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sidebar_recents_badge.setFixedHeight(14)
        self.sidebar_recents_badge.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.sidebar_recents_badge.hide()
        self._recents_overflow = 0
        self._sync_recents_rail_label()
        self.sidebar_chat_dock.overflow_changed.connect(
            self._set_recents_overflow)
        side.addWidget(self.sidebar_recents_rail)
        side.addSpacing(4)
        side.addWidget(self.sidebar_new_chat_button)

    def _build_topbar(self, right_layout):
        self.topbar = QFrame()
        self.topbar.setObjectName("topbar")
        self.topbar.setFrameShape(QFrame.Shape.NoFrame)
        top = QHBoxLayout(self.topbar)
        top.setContentsMargins(0, 0, 0, 17)
        top.setSpacing(9)
        self.sidebar_toggle = icon_button("panel-left", "Collapse sidebar",
                                          theme_color("text_muted"), 17)
        self.sidebar_toggle.clicked.connect(self._toggle_sidebar)
        top.addWidget(self.sidebar_toggle)
        self.page_icon = theme_icon_label("home", 20, "text_muted", 1.5)
        self.page_icon.setFixedSize(22, 22)
        self.page_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_icon.hide()
        self.page_title = label("Agent", "pageTitle")
        self.page_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.page_title.setMinimumWidth(60)
        top.addWidget(self.page_title, 1)
        self.connection_combo = ChatSelector()
        self.connection_combo.setPlaceholderText("Select connection")
        self.connection_combo.setAccessibleName("Chat connection")
        self.connection_combo.setMinimumWidth(140)
        self.connection_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.connection_combo.setToolTip("Select a saved endpoint profile")
        self.connection_combo.currentIndexChanged.connect(self.actions.connection_selected)
        self.model_combo = ModelPicker()
        self.model_combo.setMinimumWidth(180)
        self.model_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.model_combo.setPlaceholderText("Select model")
        self.model_combo.setAccessibleName("Chat model")
        self.model_combo.setToolTip("Search models across all connections")
        self.model_combo.currentIndexChanged.connect(lambda _index: self.actions.model_selected(self.model_combo.currentText()))
        self.project_combo = ChatSelector()
        self._project_selector_history_actions = ProjectHistoryActions(
            self.project_combo.view(), lambda root: self.actions.remove_project(root),
            combo=self.project_combo)
        self.project_combo.setMinimumWidth(150)
        self.project_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.project_combo.setToolTip("Choose a local project root for this conversation")
        self.project_combo.currentIndexChanged.connect(self.actions.project_selected)
        self.usage_button = icon_button("chart",
                                        "Usage statistics", theme_color("text_muted"), 17)
        self.usage_button.setAccessibleName("Usage statistics")
        self.usage_button.clicked.connect(self.actions.open_usage)
        self.activity_button = icon_button("bell", "Notifications & activity",
                                           theme_color("text_muted"), 17)
        self.activity_button.setAccessibleName("Notifications & activity")
        self.activity_button.clicked.connect(self._open_activity)
        self.activity_unread_badge = QLabel(self.activity_button)
        self.activity_unread_badge.setObjectName("activityBadge")
        self.activity_unread_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.activity_unread_badge.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.activity_unread_badge.hide()
        self.actions.update_activity_indicator()
        self.options_button = icon_button("more", "Options menu",
                                          theme_color("text_muted"), 17)
        self.options_button.setAccessibleName("Options menu")
        self.options_menu = self._build_options_menu()
        self.options_button.setMenu(self.options_menu)
        top.addWidget(self.usage_button)
        top.addWidget(self.activity_button)
        top.addWidget(self.options_button)
        right_layout.addWidget(self.topbar)

    def _build_options_menu(self):
        menu = QMenu(self.options_button)
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        menu.setAccessibleName("Options menu")
        self.fullscreen_action = QAction("Full screen", menu)
        self.fullscreen_action.setCheckable(True)
        self.fullscreen_action.setShortcut(QKeySequence("F11"))
        self.fullscreen_action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.fullscreen_action.triggered.connect(self._toggle_fullscreen)
        menu.addAction(self.fullscreen_action)
        self._add_window_action(self.fullscreen_action)

        self.sidebar_action = QAction("Show sidebar", menu)
        self.sidebar_action.setCheckable(True)
        self.sidebar_action.setChecked(not getattr(self, "_sidebar_collapsed", False))
        self.sidebar_action.setShortcut(QKeySequence("Ctrl+B"))
        self.sidebar_action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.sidebar_action.triggered.connect(
            lambda checked=False: self._toggle_sidebar())
        menu.addAction(self.sidebar_action)
        self._add_window_action(self.sidebar_action)

        menu.addSeparator()
        appearance = menu.addAction("Appearance…")
        appearance.triggered.connect(
            lambda checked=False: self._open_settings_tab("Themes"))
        settings = menu.addAction("Settings…")
        settings.triggered.connect(
            lambda checked=False: self._open_settings_tab("General"))
        menu.addSeparator()
        about = menu.addAction("About Skynet")
        about.triggered.connect(lambda checked=False: self._show_about())
        menu.aboutToShow.connect(self._sync_options_menu_state)
        return menu

    def _add_window_action(self, action):
        parent = self.parent
        add_action = getattr(parent, "addAction", None)
        if callable(add_action):
            add_action(action)

    def _sync_options_menu_state(self):
        host = self.host
        action = getattr(self, "fullscreen_action", None)
        if action is not None:
            action.blockSignals(True)
            action.setChecked(bool(host.isFullScreen()))
            action.blockSignals(False)
        sidebar_action = getattr(self, "sidebar_action", None)
        if sidebar_action is not None:
            sidebar_action.blockSignals(True)
            sidebar_action.setChecked(
                not getattr(self, "_sidebar_collapsed", False))
            sidebar_action.blockSignals(False)

    def _toggle_fullscreen(self, checked=False):
        host = self.host
        if host.isFullScreen():
            if self._fullscreen_restore_maximized:
                host.showMaximized()
            else:
                host.showNormal()
            self._fullscreen_restore_maximized = False
        else:
            self._fullscreen_restore_maximized = bool(host.isMaximized())
            host.showFullScreen()
        self._sync_options_menu_state()

    def sync_fullscreen_state(self):
        self._sync_options_menu_state()

    def _build_status_bar(self):
        host = self.host
        status_bar = host.statusBar()
        status_bar.setSizeGripEnabled(False)
        self.status_activity = QLabel("")
        self.status_activity.setObjectName("statusActivity")
        self.status_activity.hide()
        self.status_connection = QLabel("No connection")
        self.status_model = QLabel("")
        self.status_theme = QLabel(f"{theme_label()} theme")
        status_bar.addPermanentWidget(self.status_activity)
        self.status_connection.hide()
        self.status_model.hide()
        self.status_theme.hide()

    def _toggle_sidebar(self):
        self._set_sidebar_collapsed(not getattr(self, "_sidebar_collapsed", False))

    def _sync_recents_rail_label(self):
        button = getattr(self, "sidebar_recents_rail", None)
        if button is None:
            return
        overflow = int(getattr(self, "_recents_overflow", 0) or 0)
        label = (
            f"Recent chats — {overflow} more in the full list"
            if overflow > 0 else "Recent chats"
        )
        button.setToolTip(label)
        button.setAccessibleName(label)

    def _position_recents_badge(self):
        badge = getattr(self, "sidebar_recents_badge", None)
        button = getattr(self, "sidebar_recents_rail", None)
        if badge is None or button is None or not badge.isVisible():
            return
        badge.adjustSize()
        badge.move(max(0, button.width() - badge.width() - 1), 1)

    def _set_recents_overflow(self, count):
        count = max(0, int(count or 0))
        self._recents_overflow = count
        badge = getattr(self, "sidebar_recents_badge", None)
        if badge is not None:
            if count > 0:
                badge.setText(f"+{count}")
                badge.show()
                badge.raise_()
                self._position_recents_badge()
            else:
                badge.hide()
        self._sync_recents_rail_label()

    def _show_recents_popup(self):
        host = self.host
        popup = getattr(self, "_recents_popup", None)
        if popup is not None and popup.isVisible():
            popup.close()
            return
        if popup is not None:
            popup.deleteLater()
        popup = QFrame(self.parent, Qt.WindowType.Popup)
        popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        shell = QVBoxLayout(popup)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        surface = QFrame(popup)
        surface.setObjectName("recentsPopup")
        surface.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        shell.addWidget(surface)
        layout = QVBoxLayout(surface)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(0)
        panel = RecentChatsPanel(collapsed=False)
        panel.setObjectName("railRecentsPanel")
        panel.list.setObjectName("recentChats")
        panel.chat_selected.connect(
            lambda chat_id: (popup.close(), self.actions.open_recent_chat(chat_id)))
        panel.remove_requested.connect(self.actions.remove_recent_chat)
        panel.pin_requested.connect(self.actions.set_recent_pinned)
        panel.clear_requested.connect(
            lambda: self.actions.clear_recents() and popup.close())
        panel.context_requested.connect(self.actions.recent_context_menu)
        layout.addWidget(panel)
        popup.setFixedWidth(310)
        popup.setMaximumHeight(max(240, int(host.height() * 0.6)))
        self._recents_popup = popup
        self.rail_recent_panel = panel

        def forget():
            if getattr(self, "_recents_popup", None) is popup:
                self._recents_popup = None
            if getattr(self, "rail_recent_panel", None) is panel:
                self.rail_recent_panel = None
        popup.destroyed.connect(lambda *_: forget())
        self.actions.render_sidebar_recent()
        popup.adjustSize()
        screen = host.screen().availableGeometry() if host.screen() else None
        anchor = self.sidebar_recents_rail.mapToGlobal(
            QPoint(self.sidebar.width() + 6, 0))
        y = anchor.y()
        if screen is not None:
            y = min(y, screen.bottom() - popup.height() - 8)
            y = max(screen.top() + 8, y)
        popup.move(anchor.x(), y)
        popup.show()
        panel.list.setFocus()

    def _set_sidebar_collapsed(self, collapsed, animate=True, save=True):
        host = self.host
        collapsed = bool(collapsed)
        popup = getattr(self, "_recents_popup", None)
        if collapsed and popup is not None and popup.isVisible():
            popup.close()
        if not collapsed and not getattr(self, "_sidebar_collapsed", False):
            current = self.workspace_splitter.sizes()[0]
            if current > 64:
                self._sidebar_full_width = current
        if not collapsed:
            target = max(236, int(getattr(self, "_sidebar_full_width", 236)))
        else:
            target = 64
        total = max(1, sum(self.workspace_splitter.sizes()))
        motion = getattr(host, "motion", None)
        reduced = not bool(getattr(
            getattr(motion, "resolved", None), "interface_enabled", False))
        will_animate = bool(
            animate and not reduced and hasattr(host, "workspace_splitter"))
        self._sidebar_animation = None
        self._sidebar_collapsed = collapsed
        sidebar_action = getattr(self, "sidebar_action", None)
        if sidebar_action is not None:
            sidebar_action.blockSignals(True)
            sidebar_action.setChecked(not collapsed)
            sidebar_action.blockSignals(False)
        self._sidebar_animating = bool(animate)
        self.brand_copy_widget.setVisible(not collapsed)
        self.workspace_label.hide()
        self.sidebar_recent_panel.setVisible(not collapsed)
        if hasattr(self, "_sidebar_expanded_space"):
            # An animated collapse keeps the spacer alive until the dock takes
            # over at finish(); otherwise the rail would have no expanding item
            # and its buttons would spread over the full sidebar height.
            self._sidebar_expanded_space.setVisible(not collapsed or will_animate)
        if hasattr(self, "sidebar_chat_dock"):
            # During a width animation the rail content stays hidden until the
            # sidebar reaches rail width, so the tile stack never floats in the
            # middle of a wide, half-collapsed sidebar.
            self.sidebar_chat_dock.set_collapsed(collapsed and not will_animate)
        # Keep the rail buttons square and centred in the 64px collapsed rail.
        # Leaving the expanded 18px margins in place squeezes them to 28px wide.
        spec = presentation_style_spec()
        side_margin = (spec.shell.collapsed_sidebar_margin
                       if collapsed else spec.shell.sidebar_margins[0])
        sidebar_layout = self.sidebar.layout()
        if sidebar_layout is not None:
            sidebar_layout.setContentsMargins(
                side_margin, spec.shell.sidebar_margins[1],
                side_margin, spec.shell.sidebar_margins[3])
        brain_mark = getattr(self, "brain_mark", None)
        if brain_mark is not None:
            # Keep the mark centered inside the collapsed rail: a fixed 42px
            # width overflows Layered's 12px collapsed margins (64 - 24 = 40),
            # pushing the logo off-center.
            mark_width = (
                min(42, max(1, target - 2 * side_margin))
                if collapsed else 36
            )
            brain_mark.setFixedWidth(mark_width)
        self.sidebar_new_chat_button.setText("" if collapsed else "New chat")
        self.sidebar_new_chat_button.setToolTip("New chat")
        self.sidebar_new_chat_button.setAccessibleName("New chat")
        # A collapsed new-chat button is an icon-only control: make it square
        # in the rail and use a slightly larger glyph to balance against the
        # nav icons. Restore the launch height when expanding so styled pill
        # radii never square off.
        rail_height = (
            max(1, target - 2 * side_margin) if collapsed else 42
        )
        if hasattr(self, "sidebar_recents_rail"):
            self.sidebar_recents_rail.setVisible(collapsed)
            if collapsed:
                self.sidebar_recents_rail.setFixedSize(
                    rail_height, rail_height)
            else:
                self.sidebar_recents_rail.setFixedSize(33, 37)
            self._position_recents_badge()
        chat_icon_size = 17 if collapsed else 15
        self.sidebar_new_chat_button.setMinimumHeight(rail_height)
        self.sidebar_new_chat_button.setMaximumHeight(
            rail_height if collapsed else 16777215)
        self.sidebar_new_chat_button.setIcon(icon(
            "message", theme_color("accent_text"), chat_icon_size))
        self.sidebar_new_chat_button.setIconSize(
            QSize(chat_icon_size, chat_icon_size))
        for name, button in self.nav_buttons.items():
            button.setText("" if collapsed else name)
            button.setToolTip(name if collapsed else "")
            button.setAccessibleName(name)
            button.setMinimumHeight(42 if collapsed else 40)
        self.sidebar.setProperty("collapsed", "true" if collapsed else "false")
        self.sidebar.style().unpolish(self.sidebar)
        self.sidebar.style().polish(self.sidebar)
        # Qt does not re-evaluate descendant selectors when a parent property
        # changes, so repolish the buttons that use the collapsed padding rule.
        for button in (self.sidebar_new_chat_button, *self.nav_buttons.values()):
            button.style().unpolish(button)
            button.style().polish(button)
            button.update()
        self.sidebar_toggle.setToolTip("Expand sidebar" if collapsed else "Collapse sidebar")
        self.sidebar_toggle.setAccessibleName(self.sidebar_toggle.toolTip())
        self.sidebar.setMinimumWidth(0)
        self.sidebar.setMaximumWidth(16777215)

        def finish():
            self._sidebar_animating = False
            self.sidebar.setMinimumWidth(64 if collapsed else 180)
            self.sidebar.setMaximumWidth(64 if collapsed else 400)
            self.workspace_splitter.setSizes([target, max(1, total - target)])
            if hasattr(self, "sidebar_chat_dock"):
                self.sidebar_chat_dock.set_collapsed(collapsed)
            if hasattr(self, "_sidebar_expanded_space"):
                self._sidebar_expanded_space.setVisible(not collapsed)
            self._position_recents_badge()
            if not collapsed:
                QTimer.singleShot(
                    0, self.sidebar_recent_panel.scroll_to_active)
            if save:
                if not collapsed:
                    host.settings["sidebar_width"] = target
                host.settings["sidebar_collapsed"] = collapsed
                self.actions.save_data()

        if will_animate:
            start = self.workspace_splitter.sizes()[0]

            def apply(value):
                amount = max(0, int(value))
                self.workspace_splitter.setSizes(
                    [amount, max(1, total - amount)])

            motion.animate_value(
                ("sidebar", id(self)), start, target, apply,
                duration=190, on_finished=finish)
        else:
            self.workspace_splitter.setSizes([target, max(1, total - target)])
            finish()

    def _sidebar_resized(self, _position, _index):
        host = self.host
        if getattr(self, "_sidebar_collapsed", False) or getattr(self, "_sidebar_animating", False):
            return
        host.settings["sidebar_width"] = self.workspace_splitter.sizes()[0]
        self._sidebar_save_timer.start()

    def _reset_sidebar_width(self):
        if getattr(self, "_sidebar_collapsed", False):
            self._set_sidebar_collapsed(False)
            return
        total = sum(self.workspace_splitter.sizes())
        self.workspace_splitter.setSizes([236, max(1, total - 236)])
        self._sidebar_resized(236, 1)

    def _build_pages(self):
        self.page_index = {}
        self.pages = {}
        self._page_builders = {
            "Dashboard": self.actions.make_dashboard_page,
            "Prompts": self.actions.make_prompts_page,
            "History": self.actions.make_chats_page,
            "Settings": self.actions.make_settings_hub,
            "Chat": self.actions.make_chat_page,
        }
        # Only the startup surfaces are built eagerly. Secondary pages are
        # constructed on first navigation to keep startup RSS and latency low.
        for name in ("Dashboard", "Chat"):
            self._ensure_page(name)
        page = self.pages[self.current_page]
        if isinstance(page, ConversationPage):
            page.enter()
        self._sync_chat_speech_page()

    def _sync_chat_speech_page(self):
        chat = getattr(self.host, "chat_page_feature", None)
        setter = getattr(chat, "set_speech_page_active", None)
        if callable(setter):
            setter(self.current_page == "Chat")
        if self.current_page != "Settings":
            settings = getattr(self.host, "settings_feature", None)
            cancel = getattr(
                settings, "cancel_speech_microphone_test", None)
            if callable(cancel):
                cancel()

    def _ensure_page(self, name):
        page = self.pages.get(name)
        if page is not None:
            return page
        builder = self._page_builders.get(name)
        if builder is None:
            raise KeyError(f"unknown page {name!r}")
        page = builder()
        self.pages[name] = page
        self.page_index[name] = self.stack.addWidget(page)
        return page

    def _navigate(self, name):
        host = self.host
        page = self._ensure_page(name)
        if name == "Dashboard":
            self.actions.render_dashboard_chats(force=True)
        if name == "Prompts":
            prompts_feature = getattr(host, "prompts_feature", None)
            render_prompts = getattr(prompts_feature, "_render_prompts", None)
            if callable(render_prompts):
                render_prompts()
        if name == "History":
            self.actions.render_chat_list(force=True)
        if name == "Agent":
            self._open_settings_tab("Agent")
            return
        if name == "Settings":
            self.actions.refresh_settings_visibility()
            if hasattr(host, "settings_tabs"):
                self.actions.settings_tab_changed(host.settings_tabs.currentIndex())
        if name == "Chat":
            host._chat_workspace_opened = True
        changing_page = name != self.current_page
        previous_page = self.pages[self.current_page]
        if changing_page and isinstance(previous_page, ConversationPage):
            previous_page.leave()
        self.current_page = name
        self._sync_chat_speech_page()
        chat_page = getattr(host, "chat_page_feature", None)
        refresh_glyph = getattr(chat_page, "refresh_mirror_glyph", None)
        if callable(refresh_glyph):
            refresh_glyph()
        if name == "Chat":
            self.actions.mark_recent_read(host.active_chat_id)
            if hasattr(host.chat_page_feature, "chat_activity"):
                # Resync the pinned response status after returning from
                # another page, where streaming updates are paused.
                self.actions.set_generation_active()
        chat = self.actions.active_chat() if name == "Chat" else None
        page_title = chat.get("title", "Chat") if chat else name
        self.page_title.setText(page_title)
        self.page_title.setToolTip(page_title)
        page_icons = {"Dashboard": "home", "Prompts": "notes",
                      "History": "history", "Agent": "agent",
                      "Settings": "settings", "Chat": "chat"}
        set_theme_icon(
            self.page_icon, page_icons.get(name, "home"), 18,
            "accent" if name == "Chat" else "text_faint", 1.5)
        self.stack.setCurrentIndex(self.page_index[name])
        page = self.pages[name]
        if changing_page and isinstance(page, ConversationPage):
            page.enter()
        if name in self.nav_buttons:
            self.nav_buttons[name].setChecked(True)
        else:
            self.nav_group.setExclusive(False)
            for button in self.nav_buttons.values():
                button.setChecked(False)
            self.nav_group.setExclusive(True)
        is_chat = name == "Chat"
        self.connection_combo.hide()
        self.model_combo.setVisible(is_chat)
        self.project_combo.setVisible(is_chat)
        if is_chat:
            self.actions.refresh_project_choices(self.actions.current_project_root())
            self.actions.update_models()
        elif name == "Agent":
            self.actions.refresh_agent_model_system_choices()
        self.actions.render_sidebar_recent()
        if is_chat:
            QTimer.singleShot(0, self.parent, self._refresh_visible_dirty_frames)

    def _open_settings_tab(self, tab_name):
        host = self.host
        profile = self.actions.settings_profile()
        aliases = {
            "Agent": "Agent",
            "Permissions": "Agent",
            "Appearance": "Themes",
            "Appearance & Accessibility": "Themes",
            "Accessibility": "Themes",
            "Theme": "Themes",
            "Motion": "Animations",
            "Animation": "Animations",
            "Data": "Privacy",
            "Data & Privacy": "Privacy",
        }
        provider_tab = {
            "Models": 0,
            "Connections": 1,
            "Provider": 1,
            "Optimization": 2,
            "Performance": 2,
        }.get(tab_name)
        if provider_tab is not None:
            tab_name = "Providers"
        tab_name = aliases.get(tab_name, tab_name)
        if tab_name == 'Agent' and is_opencode_agent_provider(profile):
            tab_name = 'General'

        self._navigate("Settings")
        if tab_name == 'Diagnostics':
            self.actions.refresh_diagnostics()
        for index in range(host.settings_tabs.count()):
            if host.settings_tabs.tabText(index) == tab_name:
                host.settings_tabs.setCurrentIndex(index)
                if provider_tab is not None:
                    hub = getattr(host.models_feature, 'provider_hub', None)
                    if hub is not None:
                        hub.refresh()
                        if hub.tabs.isTabVisible(provider_tab):
                            hub.tabs.setCurrentIndex(provider_tab)
                break

    def _open_activity(self):
        popup = getattr(self, '_activity_popup', None)
        if popup is not None and popup.isVisible():
            popup.close()
            return
        if popup is not None:
            popup.deleteLater()
        popup = ActivityPopup(self.parent, actions=self.actions)
        self._activity_popup = popup

        def forget(*_args):
            if getattr(self, '_activity_popup', None) is popup:
                self._activity_popup = None

        popup.destroyed.connect(forget)
        popup.refresh()
        place_popup(popup, self.activity_button)
        popup.show()
        popup.raise_()

    @property
    def sidebar_animation(self):
        return self._sidebar_animation

    @sidebar_animation.setter
    def sidebar_animation(self, value):
        self._sidebar_animation = value

    def copy_text(self, *args, **kwargs):
        """Public feature API for copy text."""
        return self._copy_text(*args, **kwargs)

    def refresh_visible_dirty_frames(self, *args, **kwargs):
        """Public feature API for refresh visible dirty frames."""
        return self._refresh_visible_dirty_frames(*args, **kwargs)

    def apply_appearance(self, *args, **kwargs):
        """Public feature API for apply appearance."""
        return self._apply_appearance(*args, **kwargs)

    def apply_font(self, *args, **kwargs):
        """Public feature API for apply font."""
        return self._apply_font(*args, **kwargs)

    def apply_theme(self, *args, **kwargs):
        """Public feature API for apply theme."""
        return self._apply_theme(*args, **kwargs)

    def apply_presentation_layout(self, style_id):
        """Adjust shell margins and spacing to match the active presentation style."""
        spec = presentation_style_spec(style_id)
        row = getattr(self, "_shell_row", None)
        side = getattr(self, "_sidebar_layout", None)
        workspace = getattr(self, "_workspace_layout", None)
        if row is not None:
            row.setContentsMargins(*spec.shell.row_margins)
        if side is not None:
            if getattr(self, "_sidebar_collapsed", False):
                # Theme and style changes must keep the collapsed rail's
                # margins, square icon controls, and button geometry intact.
                self._set_sidebar_collapsed(True, animate=False, save=False)
            else:
                side.setContentsMargins(*spec.shell.sidebar_margins)
            side.setSpacing(spec.shell.sidebar_spacing)
        if workspace is not None:
            left, top, right, bottom = spec.shell.workspace_margins
            host_width = self.host.width() if hasattr(self.host, "width") else 0
            if 0 < host_width < 1040:
                max_h = 28
                left = min(left, max_h)
                right = min(right, max_h)
            workspace.setContentsMargins(left, top, right, bottom)
            workspace.setSpacing(spec.shell.workspace_spacing)
        chat = getattr(self.host, "chat_page_feature", None)
        apply_chat = getattr(chat, "apply_presentation_layout", None)
        if callable(apply_chat):
            apply_chat()
        controller = getattr(self.host, "mirror_controller", None)
        if controller is not None:
            controller.apply_presentation_layout(style_id)

    def card_heading(self, *args, **kwargs):
        """Public feature API for card heading."""
        return self._card_heading(*args, **kwargs)

    def make_nav_tabs(self, *args, **kwargs):
        """Public feature API for make nav tabs."""
        return self._make_nav_tabs(*args, **kwargs)

    def page_container(self, *args, **kwargs):
        """Public feature API for page container."""
        return self._page_container(*args, **kwargs)

    def set_follow_system(self, *args, **kwargs):
        """Public feature API for set follow system."""
        return self._set_follow_system(*args, **kwargs)

    def show_about(self, *args, **kwargs):
        """Public feature API for show about."""
        return self._show_about(*args, **kwargs)

    show_toast = _show_toast
    toggle_fullscreen = _toggle_fullscreen
    apply_palette = _apply_palette
    restore_window_geometry = _restore_window_geometry
    build_shell = _build_shell
    build_pages = _build_pages
    update_window_title = _update_window_title
    navigate = _navigate
    open_settings_tab = _open_settings_tab

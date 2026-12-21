"""Skynet general settings and permission views."""


from PySide6.QtCore import QTime, QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from skynet.domain.injection import pick
from skynet.notifications import event_enabled
from skynet.platform.logging import set_log_level, set_retention
from skynet.ui.ports.host_adapters import (
    HostPersistence,
    HostSettingsActions,
    HostStatusSink,
    HostToastSink,
)
from skynet.ui.settings.animations_page import AnimationsSettingsPageMixin
from skynet.ui.settings.chat_page import ChatSettingsPageMixin
from skynet.ui.settings.data_page import SettingsDataPageMixin
from skynet.ui.settings.navigation import SETTINGS_TAB_ENTRIES
from skynet.ui.settings.speech_page import SpeechSettingsPageMixin
from skynet.ui.settings.state import SettingsState
from skynet.ui.shared.localization import available_languages
from skynet.ui.shared.theme import (
    PRESENTATION_STYLES,
    icon,
    presentation_style,
    presentation_style_label,
    set_presentation_style,
    theme_name,
    themes_for_category,
)
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.widgets.components import (
    ActivityIndicator,
    PresentationStyleCard,
    ThemeSwatch,
    label,
    scrollable,
    section_layout,
)
from skynet.ui.shared.widgets.selectors import Dropdown, compact_dropdown


class SettingsFeature(
    ChatSettingsPageMixin,
    SpeechSettingsPageMixin,
    AnimationsSettingsPageMixin,
    SettingsDataPageMixin,
):
    """Explicit settings feature; the window remains the shared host."""

    def __init__(
        self,
        host: SettingsState | None = None,
        *,
        settings=None,
        settings_service=None,
        persistence=None,
        toast=None,
        status=None,
        parent=None,
        actions=None,
        motion=None,
    ):
        self.host = host
        self.actions = actions or HostSettingsActions(host)
        self.settings = pick(settings, host, "settings", {})
        self.settings_service = pick(settings_service, host, "settings_service")
        self.persistence = persistence or HostPersistence(host)
        self.toast = toast or HostToastSink(host)
        self.status = status or HostStatusSink(host)
        self.parent = parent or host
        self.motion = motion if motion is not None else getattr(host, "motion", None)

    def _make_settings_hub(self):
        self.settings_tabs = QTabWidget()
        self.settings_tabs.setObjectName("navTabs")
        self._settings_tab_factories = {
            "General": self._make_settings_page,
            "Themes": self._make_themes_page,
            "Animations": self._make_animations_page,
            "Chat": self._make_chat_settings_page,
            "Speech": self._make_speech_page,
            "Agent": self.actions.make_agent_page,
            "Notifications": self._make_notifications_page,
            "Providers": self._make_providers_page,
            "Networking": self.actions.make_networking_page,
            "Privacy": self._make_data_page,
            "Diagnostics": self.actions.make_diagnostics_page,
        }
        self._settings_tab_built = {}
        self._settings_tab_building = False
        for title, icon_name in SETTINGS_TAB_ENTRIES:
            placeholder = QWidget()
            self.settings_tabs.addTab(
                placeholder, icon(icon_name, theme_color("text_muted"), 17), title)
            self._settings_tab_built[title] = False
        self.settings_tabs.currentChanged.connect(self._settings_tab_changed)
        self.settings_nav = self.actions.make_nav_tabs(
            self.settings_tabs, SETTINGS_TAB_ENTRIES, rail_width=190)
        self._ensure_settings_tab(0)
        page, layout = self.actions.page_container()
        layout.addWidget(self.settings_nav, 1)
        return page

    def _ensure_settings_tab(self, index):
        if not 0 <= index < self.settings_tabs.count():
            return
        title = self.settings_tabs.tabText(index)
        if self._settings_tab_built.get(title, False):
            return
        factory = self._settings_tab_factories.get(title)
        if factory is None:
            return
        was_current = self.settings_tabs.currentIndex() == index
        was_visible = self.settings_tabs.isTabVisible(index)
        self._settings_tab_building = True
        try:
            placeholder = self.settings_tabs.widget(index)
            tab_page = factory()
            icon_name = next(
                (icon_value for entry_title, icon_value in SETTINGS_TAB_ENTRIES
                 if entry_title == title), "settings")
            self.settings_tabs.removeTab(index)
            if placeholder is not None:
                placeholder.deleteLater()
            self.settings_tabs.insertTab(
                index, tab_page, icon(icon_name, theme_color("text_muted"), 17), title)
            self.settings_tabs.setTabVisible(index, was_visible)
            if title == "Agent":
                self.agent_settings_page = tab_page
            self._settings_tab_built[title] = True
            if was_current:
                self.settings_tabs.setCurrentIndex(index)
        finally:
            self._settings_tab_building = False

    def _settings_tab_changed(self, index):
        if getattr(self, "_settings_tab_building", False):
            return
        if not 0 <= index < self.settings_tabs.count():
            return
        title = self.settings_tabs.tabText(index)
        if not self._settings_tab_built.get(title, False):
            self._ensure_settings_tab(index)
            if not self._settings_tab_built.get(title, False):
                return
            title = self.settings_tabs.tabText(index)
        studio = getattr(self, "motion_studio", None)
        if studio is not None and title != "Animations":
            studio.stop()
        if title != "Speech":
            self.cancel_speech_microphone_test()
        if title == 'Diagnostics':
            self.actions.refresh_diagnostics()
        elif title == 'Chat':
            refresh = getattr(self, '_refresh_chat_memory_status', None)
            if callable(refresh):
                refresh()
        elif title == 'Privacy':
            refresh = getattr(self, '_refresh_history_storage_status', None)
            if callable(refresh):
                refresh()
        elif title == 'Providers':
            self.providers_page.refresh()
        elif title == 'Speech':
            for name in (
                    '_speech_refresh_devices',
                    '_speech_refresh_connections'):
                refresh = getattr(self, name, None)
                if callable(refresh):
                    refresh()

    def _make_providers_page(self):
        from skynet.ui.settings.providers_page import ProvidersPage
        self.providers_page = ProvidersPage(
            self.host.connections_feature, self.host.models_feature)
        return self.providers_page

    def _make_settings_page(self):
        page, page_layout = self.actions.page_container()
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        page_layout.addWidget(scrollable(content), 1)

        project = QFrame()
        project_card = section_layout(project)
        project_card.addLayout(self.actions.card_heading("folder", "Project workspace"))
        project_row = QHBoxLayout()
        self.default_project_display = QLineEdit(self.settings.get("default_project_root", "") or "No default project")
        self.default_project_display.setReadOnly(True)
        project_row.addWidget(self.default_project_display, 1)
        choose_project = QPushButton("Choose folder…")
        choose_project.clicked.connect(self.actions.choose_default_project)
        project_row.addWidget(choose_project)
        clear_project = QPushButton("Clear")
        clear_project.clicked.connect(self.actions.clear_default_project)
        project_row.addWidget(clear_project)
        project_card.addLayout(project_row)
        layout.addWidget(project)

        window_behavior = QFrame()
        behavior = section_layout(window_behavior)
        behavior.addLayout(self.actions.card_heading("panel-left", "Window behavior"))
        self.start_minimized_check = QCheckBox("Start minimized")
        self.start_minimized_check.setChecked(
            bool(self.settings.get("start_minimized", False)))
        self.start_minimized_check.toggled.connect(self._window_behavior_changed)
        behavior.addWidget(self.start_minimized_check)
        self.close_to_tray_check = QCheckBox(
            "Keep running in the tray when the window closes")
        self.close_to_tray_check.setChecked(
            bool(self.settings.get("close_to_tray", False)))
        self.close_to_tray_check.toggled.connect(self._window_behavior_changed)
        behavior.addWidget(self.close_to_tray_check)
        behavior.addWidget(label(
            "Hidden windows keep working. Quit from the tray to exit.",
            muted=True))
        self.keep_awake_check = QCheckBox(
            "Keep computer awake while agents are running")
        self.keep_awake_check.setChecked(
            bool(self.settings.get("keep_awake_while_running", True)))
        self.keep_awake_check.toggled.connect(self._window_behavior_changed)
        behavior.addWidget(self.keep_awake_check)
        behavior.addWidget(label(
            "Prevents sleep during active agent work, even with the lid closed. "
            "The screen may still lock or turn off, and the battery drains faster.",
            muted=True))
        language_row = QHBoxLayout()
        language_label = QLabel("Language")
        self.language_combo = compact_dropdown(Dropdown())
        self.language_combo.setAccessibleName("Language")
        for code, title in available_languages():
            self.language_combo.addItem(title, code)
        language_index = self.language_combo.findData(
            self.settings.get("language", ""))
        self.language_combo.setCurrentIndex(max(0, language_index))
        language_label.setBuddy(self.language_combo)
        self.language_combo.currentIndexChanged.connect(
            lambda: self._language_changed(self.language_combo.currentData()))
        language_row.addWidget(language_label)
        language_row.addWidget(self.language_combo)
        language_row.addStretch(1)
        behavior.addLayout(language_row)
        behavior.addWidget(label("Applies after restart.", muted=True))
        layout.addWidget(window_behavior)

        layout.addWidget(self._make_account_usage_card())

        appearance = QFrame()
        appearance_section = section_layout(appearance)
        appearance_section.addLayout(
            self.actions.card_heading("sun", "Appearance"))
        appearance_section.addWidget(label(
            "Independent of the selected palette.", muted=True))
        self.follow_system_check = QCheckBox("Follow system theme")
        self.follow_system_check.setChecked(
            bool(self.settings.get("appearance_follow_system", False)))
        self.follow_system_check.toggled.connect(self.actions.set_follow_system)
        appearance_section.addWidget(self.follow_system_check)
        font_row = QHBoxLayout()
        font_label = QLabel("Interface font")
        self.font_family_combo = compact_dropdown(Dropdown())
        self.font_family_combo.setAccessibleName("Interface font")
        self.font_family_combo.addItem("System default", "")
        for family in sorted(QFontDatabase.families()):
            self.font_family_combo.addItem(family, family)
        font_index = self.font_family_combo.findData(
            self.settings.get("font_family", ""))
        self.font_family_combo.setCurrentIndex(max(0, font_index))
        font_label.setBuddy(self.font_family_combo)
        self.font_family_combo.currentIndexChanged.connect(self._font_family_changed)
        font_row.addWidget(font_label)
        font_row.addWidget(self.font_family_combo)
        font_row.addStretch(1)
        appearance_section.addLayout(font_row)
        scale_row = QHBoxLayout()
        scale_label = QLabel('Text size')
        scale = compact_dropdown(Dropdown())
        scale.setAccessibleName('Text size')
        for title, value in [('100%', 100), ('115%', 115), ('130%', 130), ('150%', 150)]:
            scale.addItem(title, value)
        scale.setCurrentIndex(max(0, scale.findData(self.settings.get('text_scale', 100))))
        scale_label.setBuddy(scale)
        scale.currentIndexChanged.connect(
            lambda: self._set_accessibility('text_scale', scale.currentData()))
        scale_row.addWidget(scale_label)
        scale_row.addWidget(scale)
        scale_row.addStretch(1)
        appearance_section.addLayout(scale_row)
        layout.addWidget(appearance)

        help_card = QFrame()
        help_card.setProperty("last", True)
        help = section_layout(help_card)
        help_head = self.actions.card_heading("command", "About")
        about_button = QPushButton("About Skynet")
        about_button.setObjectName("quiet")
        about_button.clicked.connect(self.actions.show_about)
        help_head.addWidget(about_button)
        help.addLayout(help_head)
        layout.addWidget(help_card)
        layout.addStretch(1)
        return page

    def _make_themes_page(self):
        page, page_layout = self.actions.page_container()
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        page_layout.addWidget(scrollable(content), 1)

        presentation = QFrame()
        presentation_section = section_layout(presentation)
        presentation_section.addLayout(
            self.actions.card_heading("layers", "Presentation style"))
        self.presentation_style_buttons = {}
        self.presentation_style_group = QButtonGroup(self.parent)
        self.presentation_style_group.setExclusive(True)
        current_style = set_presentation_style(
            self.settings.get("presentation_style", presentation_style()))
        style_row = QHBoxLayout()
        style_row.setSpacing(10)
        for style in PRESENTATION_STYLES:
            btn = PresentationStyleCard(
                style.id, style.label, style.description)
            btn.setChecked(current_style == style.id)
            btn.setToolTip(f"{style.tagline} {style.description}")
            self.presentation_style_group.addButton(btn)
            self.presentation_style_buttons[style.id] = btn
            btn.clicked.connect(
                lambda checked=False, s=style.id: self._set_presentation_style(s))
            style_row.addWidget(btn, 1)
        presentation_section.addLayout(style_row)
        layout.addWidget(presentation)

        palette = QFrame()
        palette.setProperty("last", True)
        palette_section = section_layout(palette)
        palette_section.addLayout(
            self.actions.card_heading("star", "Palette"))
        self.theme_swatches = {}
        self.theme_group = QButtonGroup(self.parent)
        self.theme_group.setExclusive(True)
        current_theme = str(theme_name())
        for category, heading in (
            ("dark", "Dark"),
            ("light", "Light"),
            ("general", "Signature"),
        ):
            heading_row = QHBoxLayout()
            heading_row.setContentsMargins(2, 6, 2, 0)
            heading_row.addWidget(label(heading, "themeGroupTitle"))
            heading_row.addStretch(1)
            palette_section.addLayout(heading_row)
            grid = QGridLayout()
            grid.setHorizontalSpacing(10)
            grid.setVerticalSpacing(10)
            for index, (key, info) in enumerate(themes_for_category(category)):
                swatch = ThemeSwatch(key, info["label"], info["description"])
                swatch.setChecked(current_theme == key)
                swatch.setToolTip(f'{info["label"]} · {heading} theme')
                self.theme_group.addButton(swatch)
                self.theme_swatches[key] = swatch
                swatch.clicked.connect(
                    lambda checked=False, name=key: self.actions.apply_theme(name))
                grid.addWidget(swatch, index // 3, index % 3)
            for column in range(3):
                grid.setColumnStretch(column, 1)
            palette_section.addLayout(grid)
        layout.addWidget(palette)
        layout.addStretch(1)
        return page

    def _make_notification_events_card(self):
        events = QFrame()
        layout = section_layout(events)
        layout.addLayout(self.actions.card_heading("layers", "Event selection"))
        layout.addWidget(label(
            "Choose which events can notify. Master switches still apply.",
            muted=True))
        self.notification_event_checks = {}
        variants = (
            ("completed", "Response finished"),
            ("failed", "Request failed"),
            ("empty", "No response returned"),
            ("disconnected", "Connection lost"),
            ("stopped", "Stopped by you"),
            ("subagent_started", "Subagent started"),
            ("approval", "Action needs approval"),
            ("form", "Question needs an answer"),
        )
        for variant, title in variants:
            check = QCheckBox(title)
            check.setChecked(event_enabled(
                self.settings.get("notification_events"), variant))
            check.toggled.connect(
                lambda enabled, name=variant: self._notification_event_changed(
                    name, enabled))
            self.notification_event_checks[variant] = check
            layout.addWidget(check)
        return events

    def _make_notifications_page(self):
        page, page_layout = self.actions.page_container()
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        page_layout.addWidget(scrollable(content), 1)

        master = QFrame()
        master_layout = section_layout(master)
        master_layout.addLayout(self.actions.card_heading("bell", "Desktop notifications"))
        completion = QCheckBox("Completion notifications")
        completion.setToolTip("Notify when a response finishes.")
        completion.setChecked(bool(self.settings.get("desktop_notifications", True)))
        completion.toggled.connect(self.actions.set_completion_notifications)
        master_layout.addWidget(completion)
        input_requests = QCheckBox("Input request notifications")
        input_requests.setToolTip("Notify when the assistant needs input.")
        input_requests.setChecked(bool(self.settings.get("input_notifications", False)))
        input_requests.toggled.connect(self.actions.set_input_notifications)
        master_layout.addWidget(input_requests)
        sound = QCheckBox("Play a system sound")
        sound.setToolTip("Play a short system beep.")
        sound.setChecked(bool(self.settings.get("notification_sound", False)))
        sound.toggled.connect(self.actions.set_notification_sound)
        self.notification_sound_check = sound
        master_layout.addWidget(sound)
        notification_row = QHBoxLayout()
        notification_row.addStretch(1)
        test_notification = QPushButton("Send test notification")
        test_notification.clicked.connect(self.actions.send_test_notification)
        notification_row.addWidget(test_notification)
        master_layout.addLayout(notification_row)
        layout.addWidget(master)

        layout.addWidget(self._make_notification_events_card())

        quiet = QFrame()
        quiet.setProperty("last", True)
        quiet_layout = section_layout(quiet)
        quiet_layout.addLayout(self.actions.card_heading("clock", "Quiet hours"))
        self.quiet_hours_check = QCheckBox("Mute desktop notifications during quiet hours")
        quiet_settings = self.settings.get("notification_quiet_hours")
        if not isinstance(quiet_settings, dict):
            quiet_settings = {}
        self.quiet_hours_check.setChecked(bool(quiet_settings.get("enabled", False)))
        quiet_layout.addWidget(self.quiet_hours_check)
        quiet_row = QHBoxLayout()
        quiet_row.addWidget(label("From"))
        self.quiet_start = QTimeEdit()
        self.quiet_start.setDisplayFormat("HH:mm")
        self.quiet_start.setTime(QTime.fromString(
            str(quiet_settings.get("start", "22:00")), "HH:mm"))
        quiet_row.addWidget(self.quiet_start)
        quiet_row.addWidget(label("to"))
        self.quiet_end = QTimeEdit()
        self.quiet_end.setDisplayFormat("HH:mm")
        self.quiet_end.setTime(QTime.fromString(
            str(quiet_settings.get("end", "08:00")), "HH:mm"))
        quiet_row.addWidget(self.quiet_end)
        quiet_row.addStretch(1)
        quiet_layout.addLayout(quiet_row)
        quiet_layout.addWidget(label(
            "Uses local time. In-app cards still appear.", muted=True))
        self.quiet_hours_check.toggled.connect(self._quiet_hours_changed)
        self.quiet_start.timeChanged.connect(self._quiet_hours_changed)
        self.quiet_end.timeChanged.connect(self._quiet_hours_changed)
        quiet_enabled = self.quiet_hours_check.isChecked()
        self.quiet_start.setEnabled(quiet_enabled)
        self.quiet_end.setEnabled(quiet_enabled)
        layout.addWidget(quiet)
        layout.addStretch(1)
        return page

    def _set_presentation_style(self, style_id):
        normalized = set_presentation_style(style_id)
        self.settings_service.set("presentation_style", normalized, save="immediate")
        self.actions.apply_theme(theme_name())
        chat = getattr(self.host, "chat_page_feature", None)
        if chat is not None and getattr(chat, "chat_scroll", None) is not None:
            render = getattr(chat, "render_chat", None)
            if callable(render):
                render()
        self.status.show(
            f"Presentation updated to {presentation_style_label(normalized)}.")

    def _set_accessibility(self, key, value):
        host = self.host
        self.settings_service.set(key, value, save="none")
        app = QApplication.instance()
        app.setProperty('skynet_text_scale', self.settings.get('text_scale', 100) / 100)
        if self.motion is not None:
            reduced = not self.motion.resolved.interface_enabled
        else:
            reduced = bool(self.settings.get('reduced_motion', False))
        app.setProperty('skynet_reduced_motion', reduced)
        for indicator in host.findChildren(ActivityIndicator):
            if reduced:
                indicator.timer.stop()
            else:
                indicator.timer.start()
        self.actions.apply_appearance(save=False)
        # Accessibility settings may not change the stylesheet, so persist
        # them independently of the theme fast path.
        self.persistence.save()

    def _font_family_changed(self, family):
        self.actions.apply_font(str(family or ""), save=True)

    def _make_account_usage_card(self):
        usage_card_frame = QFrame()
        usage_card = section_layout(usage_card_frame)
        usage_card.addLayout(self.actions.card_heading("activity", "Account usage"))
        self.fetch_account_usage_check = QCheckBox(
            "Pull current account usage for the active connection")
        self.fetch_account_usage_check.setChecked(
            bool(self.settings.get("fetch_account_usage", False)))
        self.fetch_account_usage_check.toggled.connect(self._account_usage_changed)
        usage_card.addWidget(self.fetch_account_usage_check)
        usage_card.addWidget(label(
            "When supported by the active provider, shows the rolling, weekly, and "
            "monthly quota limits in the statistics dialog.",
            muted=True))
        return usage_card_frame

    def _account_usage_changed(self, checked):
        enabled = bool(checked)
        service = self.settings_service
        if service is not None:
            service.set("fetch_account_usage", enabled)
            return
        self.settings["fetch_account_usage"] = enabled
        self.persistence.save()

    def _window_behavior_changed(self, *_args):
        host = self.host
        self.settings_service.set(
            "start_minimized", bool(self.start_minimized_check.isChecked()), save="none")
        enabled = bool(self.close_to_tray_check.isChecked())
        self.settings_service.set("close_to_tray", enabled, save="none")
        self.settings_service.set(
            "keep_awake_while_running",
            bool(self.keep_awake_check.isChecked()), save="none")
        if enabled:
            if not self.actions.ensure_app_tray():
                self.status.show(
                    "System tray is unavailable; the window will close normally.", 6000)
        elif host.app_tray is not None:
            self.actions.hide_app_tray()
        self.persistence.save()

    def _language_changed(self, code):
        self.settings_service.set("language", str(code or ""), save="immediate")
        self.status.show("Language changes apply after restart.", 5000)

    def _notification_event_changed(self, variant, enabled):
        self.actions.set_notification_event(variant, bool(enabled))

    def _quiet_hours_changed(self, *_args):
        enabled = bool(self.quiet_hours_check.isChecked())
        self.quiet_start.setEnabled(enabled)
        self.quiet_end.setEnabled(enabled)
        self.actions.set_notification_quiet_hours({
            "enabled": enabled,
            "start": self.quiet_start.time().toString("HH:mm"),
            "end": self.quiet_end.time().toString("HH:mm"),
        })

    def _log_level_changed(self, value):
        level = str(value or "INFO")
        self.settings_service.set("log_level", level, save="immediate")
        set_log_level(level)

    def _log_retention_changed(self, *_args):
        max_mb = int(self.log_max_mb_spin.value())
        backups = int(self.log_backup_count_spin.value())
        self.settings_service.set("log_max_mb", max_mb, save="none")
        self.settings_service.set("log_backup_count", backups, save="none")
        set_retention(max_mb * 1024 * 1024, backups)
        self.actions.schedule_save(400)

    def _refresh_after_settings_apply(self):
        host = self.host
        host.chat_page_feature.thinking_check.setChecked(bool(self.settings.get("thinking", True)))
        self._apply_send_key()
        self.actions.apply_appearance()
        self.actions.apply_font(self.settings.get("font_family", ""), save=False)
        set_log_level(self.settings.get("log_level", "INFO"))
        set_retention(
            int(self.settings.get("log_max_mb", 5)) * 1024 * 1024,
            int(self.settings.get("log_backup_count", 3)),
        )
        self.actions.update_chat_status()
        QTimer.singleShot(0, self._reload_settings)

    def _reload_settings(self):
        host = self.host
        if host.closing:
            return
        old = host.shell_feature.pages.get("Settings")
        page = self._make_settings_hub()
        host.shell_feature.pages["Settings"] = page
        if old is not None:
            host.shell_feature.stack.removeWidget(old)
            for name in ("server_settings_button", "memory_summary_label",
                         "free_memory_button"):
                widget = getattr(getattr(host, "window", host), name, None)
                if widget is not None and widget is not old:
                    try:
                        if old.isAncestorOf(widget):
                            setattr(getattr(host, "window", host), name, None)
                    except (RuntimeError, AttributeError):
                        pass
            old.deleteLater()
        host.shell_feature.page_index["Settings"] = host.shell_feature.stack.addWidget(page)
        host.shell_feature.stack.setCurrentIndex(host.shell_feature.page_index["Settings"])
        self.actions.refresh_settings_visibility()
        self._apply_send_key()

    def apply_send_key(self, *args, **kwargs):
        """Public feature API for apply send key."""
        return self._apply_send_key(*args, **kwargs)

    @property
    def retired_settings_pages(self):
        return self._retired_settings_pages

    @retired_settings_pages.setter
    def retired_settings_pages(self, value):
        self._retired_settings_pages = value

    def send_shortcut_label(self, *args, **kwargs):
        """Public feature API for send shortcut label."""
        return self._send_shortcut_label(*args, **kwargs)

    def make_settings_hub(self, *args, **kwargs):
        """Public feature API for make settings hub."""
        return self._make_settings_hub(*args, **kwargs)

    def remember_thinking(self, *args, **kwargs):
        """Public feature API for remember thinking."""
        return self._remember_thinking(*args, **kwargs)

    def settings_tab_changed(self, *args, **kwargs):
        """Public feature API for settings tab changed."""
        return self._settings_tab_changed(*args, **kwargs)






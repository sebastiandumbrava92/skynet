"""Shell layout and theme helpers."""

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from skynet.platform.appearance import DEFAULT_THEME
from skynet.platform.perf import perf_span
from skynet.ui.shared.theme import (
    brain_icon,
    build_stylesheet,
    is_dark_theme,
    presentation_style,
    set_presentation_style,
    set_theme_name,
    set_ui_font_family,
    state_icon,
    system_theme_name,
    theme_label,
)
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.widgets.code_block import CodeBlock
from skynet.ui.shared.widgets.components import GlyphButton, card_heading
from skynet.ui.shared.widgets.dialogs import AboutDialog
from skynet.ui.shared.widgets.diff_widgets import DiffView
from skynet.ui.shared.widgets.markdown import MarkdownView
from skynet.ui.shared.widgets.output_widgets import OutputEventCard, ShellEventCard


class ShellChromeMixin:
    def _page_container(self, widget=None):
        widget = QWidget() if widget is None else widget
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(8, 12, 8, 18)
        layout.setSpacing(24)
        return widget, layout

    def _card_heading(self, icon_name, title):
        return card_heading(icon_name, title)

    def _make_nav_tabs(self, tabs, entries, rail_width=164):
        tabs.tabBar().hide()
        tabs.setDocumentMode(True)
        rail = QFrame()
        rail.setObjectName("navRail")
        rail.setFixedWidth(rail_width)
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(0, 2, 0, 2)
        rail_layout.setSpacing(3)
        group = QButtonGroup(self.parent)
        group.setExclusive(True)
        buttons = []
        for index, (title, icon_name) in enumerate(entries):
            button = QPushButton(title.replace("&", "&&"))
            button.setObjectName("railNav")
            button.setCheckable(True)
            button.setIcon(state_icon(
                icon_name, 17, theme_color("text_muted"), theme_color("accent")))
            button.setIconSize(QSize(17, 17))
            # Match the sidebar rail so descenders are not clipped when the
            # settings rail is tight on vertical space.
            button.setMinimumHeight(40)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAccessibleName(title)
            group.addButton(button)
            rail_layout.addWidget(button)
            button.clicked.connect(lambda checked=False, value=index: tabs.setCurrentIndex(value))
            buttons.append(button)
        rail_layout.addStretch(1)
        tabs.currentChanged.connect(
            lambda index: buttons[index].setChecked(True) if 0 <= index < len(buttons) else None)
        if buttons:
            buttons[0].setChecked(True)
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(24)
        row.addWidget(rail)
        row.addWidget(tabs, 1)
        container.setProperty("navShell", True)
        container.nav_buttons = buttons
        container.nav_entries = entries
        return container

    def _refresh_brain_icon(self):
        host = self.host
        icon_value = brain_icon(theme_color("accent"), 32)
        host.setWindowIcon(icon_value)
        app = QApplication.instance()
        if app is not None:
            app.setWindowIcon(icon_value)
        for mark in self._brain_marks():
            mark.refresh_theme()

    def _brain_marks(self):
        mark = getattr(self, "brain_mark", None)
        if mark is not None:
            yield mark
        page = getattr(self.host, "chat_page_feature", None)
        empty_mark = getattr(page, "empty_chat_mark", None)
        if empty_mark is not None:
            yield empty_mark
        dashboard = getattr(self.host, "dashboard_feature", None)
        dashboard_mark = getattr(dashboard, "dashboard_empty_mark", None)
        if dashboard_mark is not None:
            yield dashboard_mark

    def _propagate_brain(self, method, *args):
        controller = getattr(self.host, "mirror_controller", None)
        propagate = getattr(controller, method, None)
        if callable(propagate):
            propagate(*args)

    def set_brain_activity(self, rate, active=None):
        for mark in self._brain_marks():
            mark.set_activity_rate(rate, active=active)
        self._propagate_brain("set_brain_activity", rate, active)

    def finish_brain_activity(self):
        for mark in self._brain_marks():
            mark.finish_activity()
        self._propagate_brain("finish_brain_activity")

    def error_brain_activity(self):
        for mark in self._brain_marks():
            mark.error_activity()
        self._propagate_brain("error_brain_activity")

    def set_brain_state(self, state):
        """Compatibility bridge for terminal brain transitions."""
        normalized = str(state or "idle").strip().lower()
        if normalized == "done":
            self.finish_brain_activity()
        elif normalized == "error":
            self.error_brain_activity()

    def _sync_follow_system_check(self, checked):
        check = getattr(self.host, "follow_system_check", None)
        if check is not None:
            check.blockSignals(True)
            check.setChecked(bool(checked))
            check.blockSignals(False)

    def _apply_appearance(self, *, save=True):
        host = self.host
        set_presentation_style(host.settings.get("presentation_style", "capsule"))
        if host.settings.get("appearance_follow_system", False):
            self._apply_theme(system_theme_name(), manual=False, save=save)
        else:
            self._apply_theme(host.settings.get("appearance", DEFAULT_THEME), manual=False, save=save)

    def _set_follow_system(self, enabled):
        host = self.host
        host.settings_service.set(
            "appearance_follow_system", bool(enabled), save="none")
        self._sync_follow_system_check(bool(enabled))
        self._apply_appearance(save=False)
        self.actions.save_data()
        host.statusBar().showMessage(
            "Theme follows the system" if enabled else
            f"Theme updated to {theme_label(host.settings.get('appearance', DEFAULT_THEME))}",
            4000)

    def _system_color_scheme_changed(self, _scheme=None):
        if self.host.settings.get("appearance_follow_system", False):
            self._apply_appearance(save=False)

    def _apply_font(self, family, *, save=True):
        host = self.host
        family = set_ui_font_family(family)
        host.settings_service.set("font_family", family, save="none")
        app = QApplication.instance()
        if app is not None:
            sheet = build_stylesheet()
            app.setStyleSheet("")
            app.setStyleSheet(sheet)
        self._apply_palette()
        self._schedule_theme_content_refresh()
        controller = getattr(host, "mirror_controller", None)
        if controller is not None:
            controller.apply_theme()
        if save:
            self.actions.save_data()

    def _apply_theme(self, name, *, manual=True, save=True):
        host = self.host
        name = set_theme_name(name)
        if manual:
            host.settings_service.set("appearance", name, save="none")
            if host.settings.get("appearance_follow_system", False):
                host.settings_service.set(
                    "appearance_follow_system", False, save="none")
                self._sync_follow_system_check(False)
        app = QApplication.instance()
        if app is not None:
            set_presentation_style(
                host.settings.get("presentation_style", presentation_style()))
            self.host.shell_feature.apply_presentation_layout(presentation_style())
            with perf_span("theme.stylesheet.build", theme=name):
                sheet = build_stylesheet()
            if app.styleSheet() != sheet:
                with perf_span("theme.stylesheet.apply", theme=name):
                    # Qt's full-to-full stylesheet transition is dramatically
                    # slower than clearing the old sheet first, especially with
                    # many rich-text widgets. Keep the intermediate state
                    # invisible.
                    scroll_positions = [
                        (area, area.verticalScrollBar().value())
                        for area in host.findChildren(QScrollArea)
                        if area.verticalScrollBar().value() > 0
                    ]
                    host.setUpdatesEnabled(False)
                    try:
                        app.setStyleSheet("")
                        app.setStyleSheet(sheet)
                    finally:
                        host.setUpdatesEnabled(True)
                    host.update()
                    for child in host.findChildren(QWidget):
                        if child.isVisible():
                            child.update()
                    if scroll_positions:
                        def _restore_scrolls():
                            for area, value in scroll_positions:
                                try:
                                    bar = area.verticalScrollBar()
                                    if bar is not None:
                                        bar.setValue(value)
                                except RuntimeError:
                                    continue
                        _restore_scrolls()
                        QTimer.singleShot(0, self.parent, _restore_scrolls)
        # Always synchronise palette, swatch state, and generated glyphs. A
        # page or window can be built from a palette and then re-enter the same
        # theme name (for example after restoring a profile); skipping this
        # path leaves cached pixmaps colored by the previous palette.
        with perf_span("theme.palette", theme=name):
            self._apply_palette()
        shadow = getattr(host.chat_page_feature, "composer_shadow", None)
        if shadow is not None:
            dark = is_dark_theme(name)
            style = presentation_style()
            if style == "layered":
                shadow.setEnabled(True)
                shadow.setBlurRadius(52)
                shadow.setOffset(0, 14)
                shadow.setColor(QColor(0, 0, 0, 72 if dark else 40))
            elif style == "capsule":
                shadow.setEnabled(False)
            else:
                shadow.setEnabled(True)
                shadow.setBlurRadius(32)
                shadow.setOffset(0, 8)
                shadow.setColor(QColor(0, 0, 0, 42 if dark else 24))
        for key, swatch in getattr(host.settings_feature, "theme_swatches", {}).items():
            swatch.setChecked(key == name)
        with perf_span("theme.assets", theme=name):
            self._refresh_theme_assets()
        # Qt repolishes the widget tree as part of the stylesheet swap. Existing
        # message widgets update their embedded colors after the shell has
        # repainted, and offscreen frames are deferred.
        self._schedule_theme_content_refresh()
        if save:
            self.actions.save_data()
        if manual:
            host.statusBar().showMessage(
                f"Theme updated to {theme_label(name)}", 4000)

    def _schedule_theme_content_refresh(self):
        host = self.host
        if not hasattr(host.chat_page_feature, "chat_scroll_layout"):
            return
        host.chat_page_feature.theme_content_token = getattr(host.chat_page_feature, "_theme_content_token", 0) + 1
        token = host.chat_page_feature.theme_content_token
        self._refresh_theme_content(token)

    @staticmethod
    def _refresh_frame_theme(frame):
        try:
            # Frameless glyphs are painted from theme ink, so rebuild their
            # icon after a stylesheet swap the same way prose and cards are.
            for glyph in frame.findChildren(GlyphButton):
                glyph.refresh_theme()
            for view in frame.findChildren(MarkdownView):
                view.apply_theme()
            for block in frame.findChildren(CodeBlock):
                block.apply_theme()
            for view in frame.findChildren(DiffView):
                view.apply_theme()
            for card in frame.findChildren(ShellEventCard):
                card.apply_theme()
            for card in frame.findChildren(OutputEventCard):
                card.apply_theme()
        except RuntimeError:
            return

    def _refresh_theme_content(self, token):
        host = self.host
        if token != getattr(host.chat_page_feature, "_theme_content_token", 0):
            return
        dirty = getattr(host.chat_page_feature, "_theme_dirty_frames", None)
        if dirty is None:
            dirty = host.chat_page_feature.theme_dirty_frames = set()
        bar = host.chat_page_feature.chat_scroll.verticalScrollBar()
        state = {
            "anchor": self.actions.capture_chat_scroll_anchor(),
            "value": bar.value(),
            "follow": host.chat_page_feature.scroll_following(),
            "user_revision": host.chat_page_feature.scroll_user_revision(),
        }
        frames = list(getattr(host.chat_page_feature, "_message_frames", {}).values())
        live_views = getattr(host, "live_views", None)
        if live_views is not None:
            frames.extend(live_views.cards())
        frames = list({id(frame): frame for frame in frames}.values())
        visible = []
        for frame in frames:
            try:
                if frame.isVisible() and not frame.visibleRegion().isEmpty():
                    visible.append(frame)
            except RuntimeError:
                continue
        for frame in visible:
            self._refresh_frame_theme(frame)
            dirty.discard(frame)
        visible_ids = {id(frame) for frame in visible}
        for frame in frames:
            if id(frame) not in visible_ids:
                dirty.add(frame)
        self.actions.update_jump_bottom_button()
        if (state["user_revision"]
                == host.chat_page_feature.scroll_user_revision()
                and (state["anchor"] is not None or state["follow"])):
            self.actions.schedule_scroll_to_bottom(
                False, state["value"], state["follow"], state["anchor"])

    def _refresh_visible_dirty_frames(self):
        """Re-theme offscreen cards lazily when they enter the viewport."""
        host = self.host
        dirty = getattr(host.chat_page_feature, "_theme_dirty_frames", None)
        if not dirty:
            return
        for frame in list(dirty):
            try:
                if frame.isVisible() and not frame.visibleRegion().isEmpty():
                    self._refresh_frame_theme(frame)
                    dirty.discard(frame)
            except RuntimeError:
                dirty.discard(frame)

    def _show_about(self):
        dialog = AboutDialog(self.parent)
        dialog.exec()
        dialog.deleteLater()

    def _copy_text(self, text, note='Copied to clipboard.'):
        QApplication.clipboard().setText(text)
        self._show_toast(note)

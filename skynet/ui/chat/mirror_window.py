"""Mirror window widget."""

from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.chat.adapters import (
    HostPaginationSurface,
)
from skynet.ui.chat.mirror_actions import MirrorChatPageActions
from skynet.ui.chat.mirror_adapters import (
    MirrorComposerSurface,
    MirrorConversationSearchSurface,
    MirrorMessageViewSurface,
    _chat_record,
)
from skynet.ui.chat.mirror_bindings import MirrorViewBinding
from skynet.ui.chat.mirror_host import MirrorHost
from skynet.ui.shared.theme import (
    color,
    icon,
    presentation_style,
    presentation_style_spec,
    theme_name,
    theme_palette,
)
from skynet.ui.shared.widgets.code_block import CodeBlock
from skynet.ui.shared.widgets.components import (
    GlyphButton,
    Toast,
    refresh_theme_icons,
)
from skynet.ui.shared.widgets.diff_widgets import DiffView
from skynet.ui.shared.widgets.markdown import MarkdownView
from skynet.ui.shared.widgets.output_widgets import (
    OutputEventCard,
    ShellEventCard,
)
from skynet.ui.shared.window_chrome import install_window_chrome


class MirrorWindow(QDialog):
    """Top-level view of one conversation, independent of main's selection."""

    closed = Signal(str)

    def __init__(self, window, chat_id, controller):
        super().__init__(window)
        self._window = window
        self.chat_id = str(chat_id)
        self.controller = controller
        self._last_geometry = None
        self._updating_header = False
        self.setObjectName("mirrorWindow")
        self.setWindowTitle("Mirror — Skynet")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setModal(False)
        self.resize(1180, 820)
        self.setMinimumSize(720, 520)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)

        self.host = MirrorHost(window, self.chat_id, self)
        library_drafts = controller.drafts_for(self.chat_id)
        if library_drafts:
            self.host.drafts.update(deepcopy(library_drafts.get("drafts", {})))
            self.host.context_drafts.update(
                deepcopy(library_drafts.get("context_drafts", {})))

        spec = presentation_style_spec(presentation_style())
        self._window_layout = QVBoxLayout(self)
        self._window_layout.setContentsMargins(0, 0, 0, 0)
        self._window_layout.setSpacing(0)
        self.window_chrome = install_window_chrome(self)
        # Match the main window's outer surface so the active presentation
        # style (canvas, gradient, or sidebar) paints behind the workspace.
        self.app_shell = QFrame(self)
        self.app_shell.setObjectName("appShell")
        self.app_shell.setFrameShape(QFrame.Shape.NoFrame)
        self.app_shell.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground, True)
        self._outer_layout = QVBoxLayout(self.app_shell)
        self._outer_layout.setSpacing(0)
        self._window_layout.addWidget(self.app_shell)
        self.surface = QWidget(self.app_shell)
        self.surface.setObjectName("workspaceSurface")
        self.surface.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._surface_layout = QVBoxLayout(self.surface)
        self._outer_layout.addWidget(self.surface)

        header_frame = QFrame(self.surface)
        header_frame.setObjectName("topbar")
        header_frame.setFrameShape(QFrame.Shape.NoFrame)
        self.header_frame = header_frame
        header = QHBoxLayout(header_frame)
        header.setContentsMargins(0, 0, 0, 17)
        header.setSpacing(9)
        self.title = QLabel("Mirror")
        self.title.setObjectName("pageTitle")
        self.title.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.title.setMinimumWidth(60)
        header.addWidget(self.title, 1)
        self.meta = QLabel("Synced")
        self.meta.setObjectName("mirrorMeta")
        self.meta.setToolTip("This window stays in sync with the conversation.")
        header.addWidget(self.meta)
        self._surface_layout.addWidget(header_frame)
        self._presentation_style_id = spec.id
        self._apply_surface_layout(spec)

        from skynet.ui.chat.feature import ChatPageFeature
        self.actions = MirrorChatPageActions(self.host)
        self.host.shell_feature.bind_actions(self.actions)
        self.view = ChatPageFeature(
            self.host,
            parent=self,
            actions=self.actions,
            search_surface=MirrorConversationSearchSurface(self.host),
            pagination_surface=HostPaginationSurface(self.host),
            composer_surface=MirrorComposerSurface(self.host),
            message_surface=MirrorMessageViewSurface(self.host),
            settings=window.settings,
            settings_service=window.settings_service,
            connections=window.connections,
            chats=window.chats,
            requests=window.requests,
            queue=window.queue,
            recents=window.recents,
            drafts=self.host.drafts,
            context_drafts=self.host.context_drafts,
            event_expansion=self.host.event_expansion,
            request_for_chat=self.host.request_for_chat,
            active_chat=self.host.active_chat,
            chat_context=self.host.chat_context,
            selected_profile=self.host.selected_profile,
            current_project_root=self.host.current_project_root,
            save=self.host.save,
            show_toast=self.host.show_toast,
            motion=getattr(window, "motion", None),
            start_worker=lambda worker: window.pool.start(worker),
        )
        self.host.chat_page_feature = self.view
        self.host.refresh_controls()
        self.page = self.view.make_chat_page()
        self.model_combo = self.view.model_combo
        self.project_combo = self.view.project_combo
        self.model_combo.show()
        self.project_combo.show()
        self._surface_layout.addWidget(self.page, 1)
        self.toast = Toast(self)

        self.binding = MirrorViewBinding(self.host, self.view)
        self.host.mirror_binding = self.binding
        self.view.composer.textChanged.connect(self._draft_changed)
        self.view.apply_chat_surface_settings()
        # Apply the active presentation style to the freshly built view; main
        # does this from the shell after building its pages.
        self.view.apply_presentation_layout()
        self._settings_service = getattr(window, "settings_service", None)
        if self._settings_service is not None:
            self._settings_service.changed.connect(
                self.view.chat_surface_setting_changed)
        self._register()
        self.refresh_header()
        self.host.update_generation_controls()
        self.view.composer.setPlainText(self.host.drafts.get(self.chat_id, ""))
        self.view.composer.moveCursor(self.view.composer.textCursor().MoveOperation.End)
        self.view._update_composer_meta()
        self.view.refresh_attachment_chips(
            active=bool(self.host.request_for_chat(self.chat_id)[0]))

    def _register(self):
        registry = getattr(self._window, "session_registry", None)
        if registry is None:
            return
        self._unsubscribe = registry.register_view(self.chat_id, self.binding)

    def _unregister(self):
        registry = getattr(self._window, "session_registry", None)
        if registry is not None:
            registry.unregister_view(self.binding)

    def _draft_changed(self):
        key = self.chat_id
        self.host.drafts[key] = self.view.composer.toPlainText()
        page = self.view
        try:
            page._update_composer_meta()
            self.host.update_generation_controls()
        except (AttributeError, RuntimeError):
            pass

    def resizeEvent(self, event):
        super().resizeEvent(event)
        toast = getattr(self, "toast", None)
        if toast is not None and toast.isVisible():
            toast._reposition()

    def eventFilter(self, watched, event):
        page = getattr(self, "view", None)
        if page is not None:
            area = getattr(page, "chat_area", None)
            if (area is not None and watched is area
                    and event.type() == QEvent.Type.Resize):
                sync_lane = getattr(page, "sync_chat_side_lane", None)
                if callable(sync_lane):
                    sync_lane()
                overlay = getattr(page, "subagent_overlay", None)
                if overlay is not None and overlay.isVisible():
                    self.host.resize_subagent_overlay()
                files_panel = getattr(page, "written_files_panel", None)
                if files_panel is not None and files_panel.isVisible():
                    self.host.resize_written_files_panel()
                minimap = getattr(page, "turn_minimap", None)
                if minimap is not None:
                    minimap.schedule_reposition()
                    refresh = getattr(
                        page, "_update_turn_minimap_viewport", None)
                    if callable(refresh):
                        refresh()
            scroll = getattr(page, "chat_scroll", None)
            if scroll is not None and watched in (
                    scroll, scroll.viewport(), scroll.verticalScrollBar()):
                if (watched is scroll.viewport()
                        and event.type() == QEvent.Type.Resize):
                    page.chat_viewport_resized()
                if event.type() == QEvent.Type.Wheel:
                    page.clear_turn_focus()
                    if (event.angleDelta().y() > 0
                            or event.pixelDelta().y() > 0):
                        page.pause_chat_follow()
                elif event.type() == QEvent.Type.KeyPress:
                    page.clear_turn_focus()
        return super().eventFilter(watched, event)

    def _apply_surface_layout(self, spec):
        row = spec.shell.row_margins
        self._outer_layout.setContentsMargins(*row)
        left, top, right, bottom = spec.shell.workspace_margins
        if 0 < self.width() < 1040:
            left = min(left, 28)
            right = min(right, 28)
        self._surface_layout.setContentsMargins(left, top, right, bottom)
        self._surface_layout.setSpacing(spec.shell.workspace_spacing)

    def apply_presentation_layout(self, style_id=None):
        spec = presentation_style_spec(style_id or presentation_style())
        style_changed = spec.id != getattr(
            self, "_presentation_style_id", spec.id)
        self._presentation_style_id = spec.id
        self._apply_surface_layout(spec)
        apply_chat = getattr(self.view, "apply_presentation_layout", None)
        if callable(apply_chat):
            apply_chat()
        if (style_changed
                and getattr(self.view, "rendered_chat_id", None) is not None):
            self.view.render_chat(force_bottom=False)
        self.surface.updateGeometry()
        self.page.updateGeometry()

    def refresh_header(self):
        chat = _chat_record(self.host, self.chat_id)
        self._updating_header = True
        try:
            title = str((chat or {}).get("title") or "New chat")
            self.title.setText(title)
            self.title.setToolTip(title)
            self.meta.setText("Synced")
            self.setWindowTitle(f"{title} — Mirror — Skynet")
        finally:
            self._updating_header = False

    def show_toast(self, text, *args, **kwargs):
        timeout = int(kwargs.get("timeout", args[0] if args else 5000) or 5000)
        self.toast.show_message(str(text), timeout=timeout)

    def refresh_visible_frames(self):
        for frame in getattr(self.view, "message_frames", {}).values():
            apply = getattr(frame, "apply_theme", None)
            if callable(apply):
                apply()

    @staticmethod
    def _refresh_frame_theme(frame):
        try:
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
            pass

    def apply_theme(self, *, force=False):
        self.setPalette(theme_palette(theme_name()))
        chrome = getattr(self, "window_chrome", None)
        if chrome is not None:
            chrome.refresh()
        self.host.reset_control_signatures()
        self.host.refresh_header()
        refresh_theme_icons(self)
        motion = getattr(self.host, "motion", None)
        refresh_motion = getattr(motion, "refresh_theme", None)
        if callable(refresh_motion):
            refresh_motion()
        for widget in (
                getattr(self.view, "inspect_button", None),
                getattr(self.view, "context_button", None),
                getattr(self.view, "send_button", None),
                getattr(self.view, "stop_button", None),
                getattr(self.view, "mic_button", None),
                getattr(self.view, "signal_bars", None),
                getattr(self.view, "empty_chat_mark", None)):
            refresh = getattr(widget, "refresh_theme", None)
            if callable(refresh):
                refresh()
        if hasattr(self.view, "thinking_check"):
            self.view.thinking_check.setStyleSheet("")
        if hasattr(self.view, "context_button"):
            self.view.context_button.setIcon(icon("plus", color("text_muted"), 14))
        if hasattr(self.view, "saved_prompts_button"):
            self.view.saved_prompts_button.setIcon(
                icon("notes", color("text_muted"), 14))
        if hasattr(self.view, "inspect_button"):
            self.view.inspect_button.setIcon(icon("layers", color("text"), 16))
        if hasattr(self.view, "stop_button"):
            self.view.stop_button.setIcon(icon("stop", color("danger"), 20))
        if hasattr(self.view, "chat_health"):
            self.view.chat_health.setIcon(icon("wifi", color("text_faint"), 14))
        queue_panel = getattr(self.view, "queue_panel", None)
        refresh = getattr(queue_panel, "refresh_theme", None)
        if callable(refresh):
            refresh()
        frames = list(getattr(self.view, "message_frames", {}).values())
        frames.extend(getattr(self.host.live_views, "cards", lambda: ())())
        seen = set()
        for frame in frames:
            if id(frame) in seen:
                continue
            seen.add(id(frame))
            self._refresh_frame_theme(frame)
        self.apply_presentation_layout(presentation_style())
        self.surface.update()
        self.page.update()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self, self.binding.catch_up)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and not self.isMinimized():
            QTimer.singleShot(0, self, self.binding.catch_up)

    def closeEvent(self, event):
        self._last_geometry = self.geometry()
        self.controller.remember_drafts(self.chat_id, self.host)
        try:
            self.view.stop_speech()
        except (AttributeError, RuntimeError):
            pass
        if self._settings_service is not None:
            try:
                self._settings_service.changed.disconnect(
                    self.view.chat_surface_setting_changed)
            except (RuntimeError, TypeError):
                pass
        self._unregister()
        self.controller.window_closed(self.chat_id, self)
        self.closed.emit(self.chat_id)
        super().closeEvent(event)
        # Break the reference cycles through this window so it can be
        # released promptly once Qt processes deleteLater().
        self.host.mirror_window = None
        self.host.mirror_binding = None
        self.binding.window = None
        self.view.parent = None
        self.deleteLater()

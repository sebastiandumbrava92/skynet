"""Chat page construction and conversation controls."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.settings import (
    DEFAULT_COMPOSER_CONTEXT_PLACEMENT,
    normalize_composer_context_placement,
)
from skynet.ui.chat.empty_mark import EmptyChatMark
from skynet.ui.chat.machines.scroll import ScrollState
from skynet.ui.chat.navigation import TurnMinimap
from skynet.ui.chat.pinned_header import PINNED_HEADER_REFRESH_MS
from skynet.ui.chat.queue_panel import QueueRunway
from skynet.ui.chat.selection import TranscriptMarginSelection
from skynet.ui.chat.subagent import SubagentOverlay
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import (
    icon,
    icon_button,
    is_dark_theme,
    presentation_style_spec,
)
from skynet.ui.shared.widgets.components import ActivityIndicator, SubmitButton, label, scrollable
from skynet.ui.shared.widgets.composer import Composer, ComposerShell
from skynet.ui.shared.widgets.dictate_button import DictateButton
from skynet.ui.shared.widgets.pinned_header import PinnedRowHeader
from skynet.ui.shared.widgets.scroll_fade import ScrollEdgeFade
from skynet.ui.shared.widgets.signal_bars import SignalBars
from skynet.ui.shared.widgets.written_files import WrittenFilesPanel


class ChatPageBuilderMixin:
    def _init_chat_state(self):
        """Create the transcript and scroll state owned by the chat page."""
        self._visible_message_counts = {}
        self._message_window_end = {}
        self._message_frames = {}
        self._search_chat_id = None
        self._search_message_indices = []
        self._deferred_render_queue = []
        self._deferred_render_token = 0
        self._deferred_render_timer = None
        self._older_load_timer = None
        self._older_autoload_timer = None
        self._older_autoload_armed = True
        self._older_pending = None
        self._older_load_token = 0
        self._older_loading_label = None
        self._older_messages_button = None
        self._scroll_state = ScrollState()
        self._chat_scroll_timer = None
        self._chat_scroll_settle_timer = None
        self._chat_scroll_verify_timer = None
        self._last_chat_scroll_anchor = None
        self._last_chat_scroll_chat_id = None
        self._rendered_chat_id = None
        self._rendered_chat_signature = None
        self._theme_content_token = 0
        self._theme_dirty_frames = set()
        self._scroll_tracking_suspended = False
        self._minimap_turns_cache = None
        self._minimap_focus_guard = False
        self._minimap_focus_token = 0
        self._pinned_row = None
        self._pinned_width = 0
        self._pinned_header_pending = False
        self._pinned_anchor = None
        self._pinned_anchor_key = None
        self._pinned_anchor_type = None
        self._pinned_anchor_misses = 0
        self.pinned_header = None
        self.pinned_header_shortcut = None
        self._pinned_refresh_timer = None
        self.welcome_selection = None
        self._scroll_positions = {}
        self._transcript_order = []
        self._composer_context_placement = None

    def _make_chat_page(self):
        page = QWidget()
        self._chat_page_widget = page
        page_layout = QGridLayout(page)
        page_layout.setContentsMargins(0, 2, 0, 8)
        page_layout.setSpacing(6)
        content = QWidget(page)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        page_layout.addWidget(content, 0, 0)
        self._make_selection_bar(layout, page)
        self._make_conversation_controls(layout)
        self._make_status_labels(layout, page)
        self._make_transcript_area(layout, page)
        self._make_activity_status(layout, page)
        self._make_composer(layout)
        self._make_mirror_glyph_overlay(page_layout, page)
        self._apply_composer_context_placement()
        self._update_composer_meta()
        self.sync_chat_side_lane()
        self._render_chat(force_bottom=True)
        return page

    def _make_mirror_glyph_overlay(self, page_layout, page):
        from skynet.ui.chat.mirror_glyph import MirrorGlyphOverlay
        self.mirror_glyph_overlay = MirrorGlyphOverlay(page)
        self.mirror_glyph = self.mirror_glyph_overlay.glyph
        self.mirror_glyph.clicked.connect(self._toggle_mirror_glyph)
        self.mirror_glyph_overlay.raise_()
        self.mirror_glyph_overlay.schedule_reposition()

    def _apply_presentation_layout(self):
        """Apply the active style's reading and composer metrics in place."""
        spec = presentation_style_spec()
        scroll_layout = getattr(self, "chat_scroll_layout", None)
        if scroll_layout is not None:
            scroll_layout.setContentsMargins(*spec.transcript.margins)
            scroll_layout.setSpacing(spec.transcript.spacing)
        content = getattr(self, "chat_scroll_content", None)
        if content is not None:
            content.setMaximumWidth(spec.transcript.max_width)
        metrics = spec.composer
        compose = getattr(self, "composer_shell", None)
        if compose is not None:
            compose.setMaximumWidth(metrics.max_width)
            layout = compose.layout()
            if layout is not None:
                layout.setContentsMargins(*metrics.margins)
                layout.setSpacing(metrics.spacing)
        context_layout = getattr(self, "composer_context_layout", None)
        if context_layout is not None:
            context_layout.setSpacing(min(8, metrics.spacing + 4))
        controls_layout = getattr(self, "composer_controls_layout", None)
        if controls_layout is not None:
            controls_layout.setSpacing(min(6, metrics.spacing + 2))
        header_layout = getattr(self, "attachment_header_layout", None)
        if header_layout is not None:
            header_layout.setSpacing(min(6, metrics.spacing + 2))
        activity_shell = getattr(self, "activity_shell", None)
        if activity_shell is not None:
            activity_shell.setMaximumWidth(metrics.max_width)
        activity_layout = getattr(self, "activity_layout", None)
        if activity_layout is not None:
            activity_layout.setContentsMargins(
                metrics.margins[0], 0, metrics.margins[2], 2)
        queue_panel = getattr(self, "queue_panel", None)
        apply_queue_metrics = getattr(queue_panel, "apply_presentation_metrics", None)
        if callable(apply_queue_metrics):
            apply_queue_metrics(metrics)
        composer = getattr(self, "composer", None)
        apply_metrics = getattr(composer, "apply_presentation_metrics", None)
        if callable(apply_metrics):
            apply_metrics(
                min_height=metrics.min_height, min_lines=metrics.min_lines)
        for name in ("context_button", "saved_prompts_button", "mic_button"):
            button = getattr(self, name, None)
            if button is not None:
                button.setFixedSize(metrics.action_size, metrics.action_size)
        mic = getattr(self, "mic_button", None)
        set_mic_icon_size = getattr(mic, "set_icon_size", None)
        if callable(set_mic_icon_size):
            set_mic_icon_size(metrics.action_icon_size)
        signal_bars = getattr(self, "signal_bars", None)
        set_signal_height = getattr(signal_bars, "set_preferred_height", None)
        if callable(set_signal_height):
            set_signal_height(20 if spec.id == "capsule" else 22)
        badge = getattr(self, "attachment_badge", None)
        if badge is not None:
            badge.move(max(10, metrics.action_size // 2 - 2), 0)
        send = getattr(self, "send_button", None)
        if send is not None:
            send.setFixedSize(metrics.action_size, metrics.action_size)
            send.setIconSize(
                QSize(metrics.action_icon_size, metrics.action_icon_size))
            send.refresh_theme()
        stop = getattr(self, "stop_button", None)
        if stop is not None:
            stop.setFixedSize(metrics.action_size, metrics.action_size)
            stop.setIconSize(QSize(metrics.stop_icon_size, metrics.stop_icon_size))
            stop.setIcon(icon("stop", theme_color("danger"), metrics.stop_icon_size))
        # A style change moves the reading column, so a visible pinned ghost
        # must re-fit and re-anchor to its row instead of staying at the old
        # indent and width.
        if getattr(self, "_pinned_row", None) is not None:
            self._pinned_width = 0
            self._schedule_pinned_header_update()
        self.sync_chat_side_lane()

    def sync_chat_side_lane(self):
        """Reserve the right-side lane shared by the minimap and Mirror button.

        The reading column, activity footer, queue, and composer are centered,
        but when the window contracts they must stop short of the right edge so
        the turn minimap and Mirror affordance both remain in the side lane.
        """
        from skynet.ui.chat.mirror_glyph import MIRROR_GLYPH_LANE_WIDTH
        page = getattr(self, "_chat_page_widget", None)
        if page is None:
            return
        try:
            width = page.width()
        except RuntimeError:
            return
        if width <= 0:
            return
        spec = presentation_style_spec()
        lane = MIRROR_GLYPH_LANE_WIDTH
        rows = (
            ("reading_layout", spec.transcript.max_width),
            ("activity_row_layout", spec.composer.max_width),
            ("queue_row_layout", spec.composer.max_width),
            ("compose_row_layout", spec.composer.max_width),
        )
        for name, max_width in rows:
            layout = getattr(self, name, None)
            if layout is None:
                continue
            right = max(0, min(lane, max_width + 2 * lane - width))
            margins = layout.contentsMargins()
            if margins.right() != right:
                layout.setContentsMargins(
                    margins.left(), margins.top(), right, margins.bottom())

    def _make_selection_bar(self, layout, page):
        host = self.host
        selection_frame = QFrame()
        selection_frame.setObjectName("toolbarGroup")
        self.selection_frame = selection_frame
        selection_row = QHBoxLayout(selection_frame)
        selection_row.setContentsMargins(4, 3, 4, 3)
        selection_row.setSpacing(5)
        self.selection_row = selection_row
        host.shell_feature.connection_combo.setParent(page)
        host.shell_feature.connection_combo.hide()
        host.shell_feature.model_combo.setAccessibleName("Model")
        host.shell_feature.project_combo.setAccessibleName("Project")
        host.shell_feature.model_combo.setMinimumWidth(150)
        host.shell_feature.project_combo.setMinimumWidth(150)
        self.model_combo = host.shell_feature.model_combo
        self.project_combo = host.shell_feature.project_combo
        self.model_combo.setProperty("composerContextRole", "model")
        self.project_combo.setProperty("composerContextRole", "project")
        selection_row.addWidget(self.model_combo, 1)
        combo_divider = QFrame(selection_frame)
        combo_divider.setObjectName("vDivider")
        combo_divider.setFixedHeight(20)
        self.combo_divider = combo_divider
        selection_row.addWidget(combo_divider)
        selection_row.addWidget(self.project_combo, 1)
        inspect_button = icon_button("layers", "Inspect", theme_color("text"), 16)
        self.inspect_button = inspect_button
        inspect_button.clicked.connect(lambda: self.actions.open_inspector())
        selection_row.addWidget(inspect_button)
        inspect_shortcut = QShortcut(QKeySequence("Ctrl+Shift+I"), self.parent)
        inspect_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        inspect_shortcut.activated.connect(self.actions.toggle_inspector)
        self.inspect_shortcut = inspect_shortcut
        layout.addWidget(selection_frame)

    def _make_status_labels(self, layout, page):
        # Retain status data for existing connection workflows without visible chrome.
        self.agent_context_note = QLabel(page)
        self.agent_context_note.hide()
        self.chat_health = QPushButton(page)
        self.chat_health.hide()
        self.chat_capabilities = QLabel(page)
        self.chat_capabilities.hide()
        self.chat_connection_error = label("", muted=True)
        self.chat_connection_error.setObjectName("connectionNotice")
        self.chat_connection_error.setTextFormat(Qt.TextFormat.PlainText)
        self.chat_connection_error.setWordWrap(True)
        self.chat_connection_error.hide()
        layout.addWidget(self.chat_connection_error)

    def _make_transcript_area(self, layout, page):
        spec = presentation_style_spec()
        self.chat_scroll_content = QWidget()
        self.chat_scroll_layout = QVBoxLayout(self.chat_scroll_content)
        self.chat_scroll_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.chat_scroll_layout.setContentsMargins(*spec.transcript.margins)
        self.chat_scroll_layout.setSpacing(spec.transcript.spacing)
        self.chat_scroll_content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.chat_scroll_layout.addStretch(1)
        self.chat_scroll_content.setMaximumWidth(spec.transcript.max_width)
        reading_area = QWidget()
        reading_layout = QHBoxLayout(reading_area)
        self.reading_layout = reading_layout
        reading_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        reading_layout.setContentsMargins(0, 0, 0, 0)
        reading_layout.addStretch(1)
        reading_layout.addWidget(self.chat_scroll_content, 100)
        reading_layout.addStretch(1)
        self.chat_scroll = scrollable(reading_area)
        self.chat_scroll_fade = ScrollEdgeFade(self.chat_scroll)
        self._margin_selection = TranscriptMarginSelection(
            self.chat_scroll_content, reading_area, self.chat_scroll_content,
            self.chat_scroll.viewport())
        self.chat_area = QWidget()
        chat_area_layout = QGridLayout(self.chat_area)
        chat_area_layout.setContentsMargins(0, 0, 0, 0)
        chat_area_layout.addWidget(self.chat_scroll, 0, 0)
        self.empty_chat_mark = EmptyChatMark(
            self.chat_area,
            motion=getattr(self, "motion", None),
            settings=getattr(self, "settings", None),
            settings_service=getattr(self, "settings_service", None),
        )
        self.empty_chat_mark.hide()
        chat_area_layout.addWidget(self.empty_chat_mark, 0, 0)
        self.jump_bottom_button = QPushButton("Latest reply")
        self.jump_bottom_button.setObjectName("jumpPill")
        self.jump_bottom_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.jump_bottom_button.clicked.connect(self._scroll_to_bottom)
        self.jump_bottom_button.hide()
        chat_area_layout.addWidget(self.jump_bottom_button, 0, 0, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
        self.jump_bottom_button.raise_()
        self.pinned_header = PinnedRowHeader(self.chat_area)
        self.pinned_header.set_scroll_area(self.chat_scroll)
        self.pinned_header.clicked.connect(self._collapse_pinned_header)
        self.pinned_header.hide()
        self._pinned_refresh_timer = QTimer(self.parent)
        self._pinned_refresh_timer.setInterval(PINNED_HEADER_REFRESH_MS)
        self._pinned_refresh_timer.timeout.connect(self._refresh_pinned_header)
        self.pinned_header_shortcut = QShortcut(
            QKeySequence(Qt.Key.Key_Escape), page)
        self.pinned_header_shortcut.setContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.pinned_header_shortcut.setEnabled(False)
        self.pinned_header_shortcut.activated.connect(
            self._collapse_pinned_header)
        self.chat_loading_overlay = ActivityIndicator(self.chat_area, show_timer=False)
        self.chat_loading_overlay.text = "Loading conversation…"
        self.chat_loading_overlay.set_motion(getattr(self, "motion", None))
        self.chat_loading_overlay.hide()
        chat_area_layout.addWidget(self.chat_loading_overlay, 0, 0, Qt.AlignmentFlag.AlignCenter)
        self.subagent_overlay = SubagentOverlay(
            self.chat_area, self.chat_scroll.verticalScrollBar(),
            settings=self.settings)
        self.subagent_overlay.interrupt_requested.connect(self.actions.interrupt_subagent)
        self.written_files_panel = WrittenFilesPanel(self.chat_area)
        self.written_files_panel.file_activated.connect(self.actions.open_chat_file_change)
        self.written_files_panel.view_requested.connect(self.actions.view_chat_file_change)
        self.written_files_panel.expansion_changed.connect(
            self.actions.remember_written_files_expansion)
        self.turn_minimap = TurnMinimap(
            self.chat_area, motion=getattr(self, "motion", None),
            style_id=self.settings.get(
                "chat_turn_minimap_style", "spine"))
        self.turn_minimap.set_scroll_bar(self.chat_scroll.verticalScrollBar())
        self.turn_minimap.set_column_widget(self.chat_scroll_content)
        self.turn_minimap.turn_activated.connect(self._jump_to_turn)
        self.turn_minimap.latest_activated.connect(self._scroll_to_bottom)
        self.turn_minimap.style_changed.connect(
            self._sync_turn_minimap_inset)
        self._sync_turn_minimap_inset()
        for key, step in (("Alt+Up", -1), ("Alt+Down", 1)):
            shortcut = QShortcut(QKeySequence(key), page)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(
                lambda step=step: self._jump_turn_relative(step))
        self.chat_area.installEventFilter(self.parent)
        self._scroll_state = ScrollState()
        self.chat_scroll.verticalScrollBar().valueChanged.connect(self._chat_scroll_changed)
        self.chat_scroll.verticalScrollBar().rangeChanged.connect(self._chat_range_changed)
        self._chat_scroll_timer = QTimer(self.parent)
        self._chat_scroll_timer.setSingleShot(True)
        self._chat_scroll_timer.timeout.connect(self._settle_chat_scroll)
        self._chat_scroll_settle_timer = QTimer(self.parent)
        self._chat_scroll_settle_timer.setSingleShot(True)
        self._chat_scroll_settle_timer.timeout.connect(self._settle_chat_scroll)
        self._chat_scroll_verify_timer = QTimer(self.parent)
        self._chat_scroll_verify_timer.setSingleShot(True)
        self._chat_scroll_verify_timer.timeout.connect(self._settle_chat_scroll)
        self.chat_scroll.verticalScrollBar().sliderPressed.connect(self._pause_chat_follow)
        self.chat_scroll.verticalScrollBar().sliderPressed.connect(self._clear_turn_focus)
        self.chat_scroll.verticalScrollBar().sliderReleased.connect(self._chat_scroll_released)
        for widget in (self.chat_scroll, self.chat_scroll.viewport(), self.chat_scroll.verticalScrollBar()):
            widget.installEventFilter(self.parent)
        layout.addWidget(self.chat_area, 1)

    def _sync_empty_chat_mark(self, *, empty=None):
        """Show the centered brain mark only when the transcript is empty."""
        mark = getattr(self, "empty_chat_mark", None)
        if mark is None:
            return
        chat = None
        if empty is None:
            chat = self.active_chat()
            empty = not chat or not chat.get("messages")
        if empty:
            chat_id = getattr(self.host, "active_chat_id", None)
            if chat_id is None and chat:
                chat_id = chat.get("id")
            request_for_chat = getattr(self, "request_for_chat", None)
            if chat_id is not None and callable(request_for_chat):
                try:
                    active_request_id, _request = request_for_chat(chat_id)
                except (AttributeError, KeyError, TypeError, ValueError):
                    active_request_id = None
                if active_request_id:
                    empty = False
        mark.setVisible(bool(empty))

    def _sync_turn_minimap_inset(self, *_args):
        """Keep the written-files rail clear of the active navigator width."""
        panel = getattr(self, "written_files_panel", None)
        minimap = getattr(self, "turn_minimap", None)
        if panel is None or minimap is None:
            return
        enabled = getattr(minimap, "surface_enabled", None)
        visible = bool(enabled()) if callable(enabled) else True
        panel.set_left_inset(minimap.reserved_width() if visible else 0)
        panel.reposition()

    def _make_activity_status(self, layout, page):
        # Keep the live response status outside the scroll area. Inside the
        # transcript it moves with every tool row and Markdown reflow, which
        # reads as a flickering indicator above the composer.
        metrics = presentation_style_spec().composer
        activity_shell = QWidget(page)
        activity_shell.setMaximumWidth(metrics.max_width)
        activity_layout = QHBoxLayout(activity_shell)
        activity_layout.setContentsMargins(
            metrics.margins[0], 0, metrics.margins[2], 2)
        self.activity_shell = activity_shell
        self.activity_layout = activity_layout
        self.chat_activity = ActivityIndicator(activity_shell)
        self.chat_activity.set_motion(getattr(self, "motion", None))
        self.chat_activity.hide()
        activity_layout.addWidget(self.chat_activity, 1)
        activity_row = QHBoxLayout()
        self.activity_row_layout = activity_row
        activity_row.addStretch(1)
        activity_row.addWidget(activity_shell, 100)
        activity_row.addStretch(1)
        layout.addLayout(activity_row)

    def _make_composer(self, layout):
        metrics = presentation_style_spec().composer
        compose = ComposerShell()
        compose.setObjectName("composerShell")
        composer_layout = QVBoxLayout(compose)
        composer_layout.setContentsMargins(*metrics.margins)
        composer_layout.setSpacing(metrics.spacing)
        self.composer_shell = compose
        self.composer = Composer(
            compose, min_height=metrics.min_height, min_lines=metrics.min_lines)
        self.composer.setObjectName("composer")
        self.composer.setPlaceholderText("Message…")
        self.composer.setAccessibleName("Message")
        self.composer.submitted.connect(self.actions.send_message)
        self.composer.queue_requested.connect(self.actions.queue_composer_message)
        self.composer.textChanged.connect(self._update_composer_meta)
        self.composer.textChanged.connect(self._sync_turn_minimap_draft)
        self.composer.focus_changed.connect(self._composer_focus_changed)
        self.composer.drop_state_changed.connect(self._composer_drop_state_changed)
        self.composer.files_dropped.connect(self._attach_dropped_files)
        compose.drop_state_changed.connect(self._composer_drop_state_changed)
        compose.files_dropped.connect(self._attach_dropped_files)
        self.composer_context_row = QWidget(compose)
        self.composer_context_row.setObjectName("composerContextRow")
        self.composer_context_layout = QHBoxLayout(self.composer_context_row)
        self.composer_context_layout.setContentsMargins(2, 0, 2, 0)
        self.composer_context_layout.setSpacing(min(8, metrics.spacing + 4))
        self.composer_context_row.hide()
        composer_layout.addWidget(self.composer_context_row)
        self.attachment_header = QWidget(compose)
        self.attachment_header.setObjectName("attachmentSummary")
        header_row = QHBoxLayout(self.attachment_header)
        header_row.setContentsMargins(2, 0, 2, 0)
        header_row.setSpacing(min(6, metrics.spacing + 2))
        self.attachment_header_layout = header_row
        self.attachment_header_icon = QLabel(self.attachment_header)
        self.attachment_header_icon.setFixedSize(12, 12)
        self.attachment_header_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header_row.addWidget(self.attachment_header_icon)
        self.attachment_summary_label = label("", "attachmentSummaryLabel")
        header_row.addWidget(self.attachment_summary_label, 1)
        self.attachment_clear_button = QPushButton("Clear all")
        self.attachment_clear_button.setObjectName("attachmentClear")
        self.attachment_clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.attachment_clear_button.setAccessibleName("Remove all attached files")
        self.attachment_clear_button.setToolTip("Remove all attached files")
        self.attachment_clear_button.clicked.connect(self.actions.clear_context_files)
        header_row.addWidget(self.attachment_clear_button)
        self.attachment_header.hide()
        composer_layout.addWidget(self.attachment_header)
        self.attachment_chips = QWidget(compose)
        self.attachment_chips_layout = QGridLayout(self.attachment_chips)
        self.attachment_chips_layout.setContentsMargins(0, 0, 0, 0)
        self.attachment_chips_layout.setSpacing(8)
        for column in range(3):
            self.attachment_chips_layout.setColumnStretch(column, 0)
        self.attachment_chips.setSizePolicy(
            QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        composer_layout.addWidget(
            self.attachment_chips, 0, Qt.AlignmentFlag.AlignLeft)
        self.queue_composer_button = QPushButton("Queue · Ctrl+Tab")
        self.queue_composer_button.setObjectName("quiet")
        self.queue_composer_button.setToolTip("Queue message · Ctrl+Tab")
        self.queue_composer_button.setAccessibleName("Queue message")
        self.queue_composer_button.clicked.connect(self.actions.queue_composer_message)
        self.queue_composer_button.hide()
        composer_layout.addWidget(self.composer)
        composer_controls = QHBoxLayout()
        composer_controls.setSpacing(min(6, metrics.spacing + 2))
        self.composer_controls_layout = composer_controls
        self.thinking_check = QCheckBox("Thinking", compose)
        self.thinking_check.setToolTip(
            "Ask the selected model to reason before answering. This changes the "
            "model request; any reasoning it returns is shown in the transcript.")
        self.thinking_check.setChecked(bool(self.settings.get("thinking", True)))
        self.thinking_check.hide()
        self.context_button = QPushButton(compose)
        self.context_button.setObjectName("iconButton")
        self.context_button.setFixedSize(metrics.action_size, metrics.action_size)
        self.context_button.setAccessibleName("Attach files")
        self.context_button.setIcon(icon("plus", theme_color("text_muted"), 14))
        self.context_button.setIconSize(QSize(14, 14))
        self.context_button.clicked.connect(self._choose_context_files)
        self.attachment_badge = QLabel(self.context_button)
        self.attachment_badge.setObjectName("attachmentBadge")
        self.attachment_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.attachment_badge.setFixedSize(18, 18)
        self.attachment_badge.move(max(10, metrics.action_size // 2 - 2), 0)
        self.attachment_badge.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.attachment_badge.hide()
        composer_controls.addWidget(self.context_button)
        self.saved_prompts_button = QPushButton(compose)
        self.saved_prompts_button.setObjectName("iconButton")
        self.saved_prompts_button.setFixedSize(metrics.action_size, metrics.action_size)
        self.saved_prompts_button.setAccessibleName("Prompts")
        self.saved_prompts_button.setToolTip("Prompts")
        self.saved_prompts_button.setIcon(icon("notes", theme_color("text_muted"), 14))
        self.saved_prompts_button.setIconSize(QSize(14, 14))
        self.saved_prompts_button.clicked.connect(self._toggle_saved_prompts)
        composer_controls.addWidget(self.saved_prompts_button)
        self.compact_button = QPushButton("Compact chat", compose)
        self.compact_button.setObjectName("quiet")
        self.compact_button.setToolTip(
            "Compact this conversation; OpenCode Local sessions compact on the server")
        self.compact_button.setEnabled(False)
        self.compact_button.clicked.connect(self.actions.compact_chat)
        self.compact_button.hide()
        self.compact_status = label("", muted=True)
        self.compact_status.hide()
        composer_controls.addWidget(self.compact_button)
        composer_controls.addWidget(self.compact_status)
        composer_controls.addWidget(self.thinking_check)
        composer_controls.addStretch(1)
        self.composer_tokens = label("", "eventMeta")
        self.composer_tokens.setToolTip("Rough estimate from message text; actual tokenization varies by model.")
        composer_controls.addWidget(self.composer_tokens)
        composer_controls.addWidget(self.queue_composer_button)
        self.mic_button = DictateButton(
            compose,
            icon_size=metrics.action_icon_size,
            motion=getattr(self, "motion", None),
        )
        self.mic_button.setFixedSize(metrics.action_size, metrics.action_size)
        self.mic_button.hide()
        composer_controls.addWidget(self.mic_button)
        self.send_button = SubmitButton(compose)
        self.send_button.setObjectName("primary")
        self.send_button.setIconSize(
            QSize(metrics.action_icon_size, metrics.action_icon_size))
        self.send_button.refresh_theme()
        self.send_button.clicked.connect(self._send_composer_from_button)
        composer_controls.addWidget(self.send_button)
        self.stop_button = QPushButton(compose)
        self.stop_button.setObjectName("stopControl")
        self.stop_button.setIcon(
            icon("stop", theme_color("danger"), metrics.stop_icon_size))
        self.stop_button.setIconSize(
            QSize(metrics.stop_icon_size, metrics.stop_icon_size))
        self.stop_button.clicked.connect(self.actions.stop_generation)
        self.stop_button.hide()
        composer_controls.addWidget(self.stop_button)
        composer_layout.addLayout(composer_controls)
        self.send_button.setFixedSize(metrics.action_size, metrics.action_size)
        self.send_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_button.setAccessibleName("Send message")
        self.send_button.setToolTip(f"Send message · {self.actions.send_shortcut_label()}")
        self.stop_button.setFixedSize(metrics.action_size, metrics.action_size)
        self.stop_button.setAccessibleName("Stop response")
        self.stop_button.setToolTip("Stop response")
        self.signal_bars = SignalBars(
            compose,
            motion=getattr(self, "motion", None),
            bar_height=20 if metrics.action_size < 32 else 22,
        )
        self.speech.level_changed.connect(self.signal_bars.set_level)
        self.speech.spectrum_changed.connect(self.signal_bars.set_spectrum)
        self.speech.state_changed.connect(self.signal_bars.set_state)
        self.signal_bars.set_state(self.speech.state)
        compose.set_center_overlay(self.signal_bars, composer_controls)
        self.speech_shortcut = QShortcut(QKeySequence("Ctrl+Shift+M"), self.composer)
        self.speech_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self.speech_shortcut.setEnabled(False)
        self.speech_shortcut.activated.connect(self._toggle_speech)
        self.speech.attach(self.composer, self.mic_button, self.speech_shortcut)
        self.composer_shadow = None
        self.queue_panel = QueueRunway(self.parent)
        self.queue_panel.remove_requested.connect(self._remove_queued_item)
        self.queue_panel.edit_requested.connect(self._edit_queued_item)
        self.queue_panel.move_requested.connect(self._move_queued_item)
        self.queue_panel.cancel_requested.connect(self.actions.cancel_inbox_message)
        self.queue_panel.resume_requested.connect(self._resume_queue)
        self.queue_panel.apply_presentation_metrics(metrics)
        queue_row = QHBoxLayout()
        self.queue_row_layout = queue_row
        queue_row.addStretch(1)
        queue_row.addWidget(self.queue_panel, 100)
        queue_row.addStretch(1)
        layout.addLayout(queue_row)
        compose_row = QHBoxLayout()
        self.compose_row_layout = compose_row
        compose_row.addStretch(1)
        compose_row.addWidget(compose, 100)
        compose_row.addStretch(1)
        layout.addLayout(compose_row)

    def _send_composer_from_button(self, _checked=False):
        """Send from the button with the same submit glow as Enter."""
        shell = getattr(self, "composer_shell", None)
        if shell is not None:
            shell.pulse_submit()
        self.actions.send_message()

    def _apply_composer_context_placement(self):
        """Move the model/project controls between the toolbar and composer."""
        placement = normalize_composer_context_placement(
            self.settings.get(
                "composer_context_placement",
                DEFAULT_COMPOSER_CONTEXT_PLACEMENT))
        if placement == self._composer_context_placement:
            return
        widgets = (
            getattr(self, "model_combo", None),
            getattr(self, "project_combo", None),
            getattr(self, "combo_divider", None),
            getattr(self, "inspect_button", None),
        )
        selection_frame = getattr(self, "selection_frame", None)
        selection_row = getattr(self, "selection_row", None)
        context_row = getattr(self, "composer_context_row", None)
        context_layout = getattr(self, "composer_context_layout", None)
        if (selection_frame is None or selection_row is None
                or context_row is None or context_layout is None
                or any(widget is None for widget in widgets)):
            return
        model_combo, project_combo, divider, inspect_button = widgets

        for combo in (model_combo, project_combo):
            if combo.view().isVisible():
                combo.hidePopup()
        for target in (selection_row, context_layout):
            for widget in widgets:
                target.removeWidget(widget)
        while context_layout.count():
            context_layout.takeAt(0)

        if placement == "composer":
            context_layout.addWidget(model_combo)
            context_layout.addWidget(project_combo)
            context_layout.addStretch(1)
            context_layout.addWidget(inspect_button)
            divider.hide()
            selection_frame.hide()
            context_row.show()
            set_compact = getattr(model_combo, "set_compact", None)
            if callable(set_compact):
                set_compact(True)
            set_show_chevron = getattr(model_combo, "set_show_chevron", None)
            if callable(set_show_chevron):
                set_show_chevron(False)
            set_show_chevron = getattr(project_combo, "set_show_chevron", None)
            if callable(set_show_chevron):
                set_show_chevron(False)
            model_combo.setMinimumWidth(0)
            model_combo.setMaximumWidth(300)
            project_combo.setMinimumWidth(130)
            project_combo.setMaximumWidth(200)
        else:
            selection_row.addWidget(model_combo, 1)
            selection_row.addWidget(divider)
            selection_row.addWidget(project_combo, 1)
            selection_row.addWidget(inspect_button)
            divider.show()
            context_row.hide()
            selection_frame.show()
            set_compact = getattr(model_combo, "set_compact", None)
            if callable(set_compact):
                set_compact(False)
            set_show_chevron = getattr(model_combo, "set_show_chevron", None)
            if callable(set_show_chevron):
                set_show_chevron(True)
            set_show_chevron = getattr(project_combo, "set_show_chevron", None)
            if callable(set_show_chevron):
                set_show_chevron(True)
            model_combo.setMinimumWidth(150)
            model_combo.setMaximumWidth(16777215)
            project_combo.setMinimumWidth(150)
            project_combo.setMaximumWidth(16777215)

        for combo in (model_combo, project_combo):
            combo.style().unpolish(combo)
            combo.style().polish(combo)
            combo.updateGeometry()

        self._composer_context_placement = placement
        for widget in (context_row, selection_frame, getattr(self, "composer_shell", None)):
            if widget is not None:
                widget.updateGeometry()

    def _make_composer_shadow(self, compose):
        compose.setMaximumWidth(presentation_style_spec().composer.max_width)
        self.composer_shadow = QGraphicsDropShadowEffect(compose)
        self.composer_shadow.setBlurRadius(18)
        self.composer_shadow.setOffset(0, 4)
        self.composer_shadow.setColor(
            QColor(0, 0, 0, 32 if is_dark_theme() else 18))
        compose.setGraphicsEffect(self.composer_shadow)

    def _make_conversation_controls(self, layout):
        self._visible_message_counts = {}
        self._message_window_end = {}
        self._message_frames = {}
        self._search_chat_id = None
        self._deferred_render_queue = []
        self._deferred_render_token = 0
        self._deferred_render_timer = QTimer(self.parent)
        self._deferred_render_timer.setSingleShot(True)
        self._deferred_render_timer.timeout.connect(self._render_deferred_batch)
        self._older_load_timer = QTimer(self.parent)
        self._older_load_timer.setSingleShot(True)
        self._older_load_timer.timeout.connect(self._load_older_batch)
        self._older_autoload_timer = QTimer(self.parent)
        self._older_autoload_timer.setSingleShot(True)
        self._older_autoload_timer.timeout.connect(
            self.pagination._autoload_older_messages)
        self._older_autoload_armed = True
        self._older_pending = None
        self._older_load_token = 0
        self._older_loading_label = None
        self._older_messages_button = None
        self.search_panel = QWidget()
        box = QVBoxLayout(self.search_panel)
        box.setContentsMargins(0, 0, 0, 4)
        box.setSpacing(5)
        row = QHBoxLayout()
        self.conversation_search = QLineEdit()
        self.conversation_search.setPlaceholderText('Find in this conversation…')
        self.conversation_search.setAccessibleName('Find in conversation')
        self.conversation_search.textChanged.connect(self._search_conversation)
        row.addWidget(self.conversation_search, 1)
        for title, callback in [('Previous', lambda: self._move_search(-1)),
                                ('Next', lambda: self._move_search(1)),
                                ('Close search', self._close_conversation_search)]:
            button = QPushButton(title)
            button.clicked.connect(callback)
            row.addWidget(button)
        box.addLayout(row)
        self.search_count = QLabel()
        self.search_count.setAccessibleName('Search results')
        box.addWidget(self.search_count)
        self.search_results = QListWidget()
        self.search_results.setAccessibleName('Matching messages; activate to jump')
        self.search_results.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.search_results.setMaximumHeight(135)
        self.search_results.setMinimumHeight(0)
        self.search_results.currentRowChanged.connect(self._jump_search_result)
        self.search_results.hide()
        box.addWidget(self.search_results)
        layout.addWidget(self.search_panel)
        self.search_panel.hide()


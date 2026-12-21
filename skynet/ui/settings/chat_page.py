"""Settings -> Chat: conversation panels, transcript output, and defaults."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from skynet.settings import (
    COMPOSER_CONTEXT_PLACEMENT_CHOICES,
    DEFAULT_COMPOSER_CONTEXT_PLACEMENT,
    TURN_MINIMAP_STYLE_CHOICES,
)
from skynet.ui.settings.controls import ChoiceChips, FeatureToggleRow
from skynet.ui.shared.widgets.components import label, scrollable, section_layout
from skynet.ui.shared.widgets.composer import Composer
from skynet.ui.shared.widgets.selectors import Dropdown, compact_dropdown


class ChatSettingsPageMixin:
    """Build and drive the Chat tab of Settings."""

    def _make_chat_settings_page(self):
        page, page_layout = self.actions.page_container()
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        page_layout.addWidget(scrollable(content), 1)
        layout.addWidget(self._make_composer_card())
        layout.addWidget(self._make_chat_surfaces_card())
        layout.addWidget(self._make_transcript_output_card())
        layout.addWidget(self._make_file_viewer_card())
        layout.addWidget(self._make_chat_memory_card())
        layout.addWidget(self._make_generation_card())
        layout.addStretch(1)
        return page

    # -- composer appearance ---------------------------------------------

    def _make_composer_card(self):
        composer = QFrame()
        card = section_layout(composer)
        card.addLayout(self.actions.card_heading("message", "Composer"))
        card.addWidget(label(
            "Where the model and project selectors appear.", muted=True))
        self.composer_placement_chips = ChoiceChips(
            COMPOSER_CONTEXT_PLACEMENT_CHOICES,
            current=self.settings.get(
                "composer_context_placement",
                DEFAULT_COMPOSER_CONTEXT_PLACEMENT))
        self.composer_placement_chips.changed.connect(
            self._composer_placement_changed)
        card.addWidget(self.composer_placement_chips)
        return composer

    def _composer_placement_changed(self, value):
        self.settings_service.set(
            "composer_context_placement", str(value or "toolbar"),
            save="immediate")

    # -- conversation panels ---------------------------------------------

    def _make_chat_surfaces_card(self):
        surfaces = QFrame()
        card = section_layout(surfaces)
        card.addLayout(self.actions.card_heading("layers", "Conversation panels"))
        card.addWidget(label(
            "Optional panels around the conversation.", muted=True))
        self.chat_written_files_row = FeatureToggleRow(
            "file", "Files changed",
            "Files the active turn creates or edits.",
            checked=bool(self.settings.get("chat_show_written_files", True)))
        self.chat_written_files_row.toggled.connect(
            self._chat_written_files_changed)
        card.addWidget(self.chat_written_files_row)
        self.chat_written_files_collapsed_row = FeatureToggleRow(
            "file", "Start collapsed",
            "Start as a count pill; per-chat choices win.",
            checked=bool(self.settings.get(
                "chat_written_files_start_collapsed", False)),
            nested=True)
        self.chat_written_files_collapsed_row.toggled.connect(
            self._chat_written_files_start_collapsed_changed)
        self.chat_written_files_collapsed_row.setEnabled(
            self.chat_written_files_row.isChecked())
        card.addWidget(self.chat_written_files_collapsed_row)
        self.chat_subagents_row = FeatureToggleRow(
            "agent", "Spawned subagents",
            "Live subagent cards and permission notices.",
            checked=bool(self.settings.get("chat_show_subagents", True)))
        self.chat_subagents_row.toggled.connect(self._chat_subagents_changed)
        card.addWidget(self.chat_subagents_row)
        self.chat_subagents_collapsed_row = FeatureToggleRow(
            "agent", "Start collapsed",
            "Start as a count pill; permission notices still appear.",
            checked=bool(self.settings.get(
                "chat_subagents_start_collapsed", False)),
            nested=True)
        self.chat_subagents_collapsed_row.toggled.connect(
            self._chat_subagents_start_collapsed_changed)
        self.chat_subagents_collapsed_row.setEnabled(
            self.chat_subagents_row.isChecked())
        card.addWidget(self.chat_subagents_collapsed_row)
        self.chat_minimap_row = FeatureToggleRow(
            "panel-left", "Turn navigator",
            "Prompt timeline for jumping between turns.",
            checked=bool(self.settings.get("chat_show_turn_minimap", True)))
        self.chat_minimap_row.toggled.connect(self._chat_minimap_changed)
        card.addWidget(self.chat_minimap_row)
        card.addWidget(label(
            "Navigator style", muted=True))
        self.chat_minimap_style_row = ChoiceChips(
            TURN_MINIMAP_STYLE_CHOICES,
            current=self.settings.get("chat_turn_minimap_style", "spine"))
        self.chat_minimap_style_row.changed.connect(
            self._chat_minimap_style_changed)
        card.addWidget(self.chat_minimap_style_row)
        return surfaces

    # -- transcript output ------------------------------------------------

    def _make_transcript_output_card(self):
        transcript = QFrame()
        card = section_layout(transcript)
        card.addLayout(self.actions.card_heading("thinking", "Transcript output"))
        card.addWidget(label(
            "Hidden output stays available as collapsed rows.", muted=True))
        self.hide_thinking_row = FeatureToggleRow(
            "thinking", "Hide thinking",
            "Collapse reasoning; expand rows or inspect the turn.",
            checked=bool(self.settings.get("chat_hide_thinking", True)))
        self.hide_thinking_row.toggled.connect(self._hide_thinking_changed)
        card.addWidget(self.hide_thinking_row)
        self.hide_tool_calls_row = FeatureToggleRow(
            "tool", "Hide tool calls",
            "Collapse non-shell tool activity; rows stay expandable.",
            checked=bool(self.settings.get("chat_hide_tool_calls", True)))
        self.hide_tool_calls_row.toggled.connect(
            self._hide_tool_calls_changed)
        card.addWidget(self.hide_tool_calls_row)
        self.hide_shell_commands_row = FeatureToggleRow(
            "command", "Hide shell commands",
            "Hide command cards; output stays in a collapsed row.",
            checked=bool(self.settings.get("chat_hide_shell_commands", True)))
        self.hide_shell_commands_row.toggled.connect(
            self._hide_shell_commands_changed)
        card.addWidget(self.hide_shell_commands_row)
        self.hide_turn_summary_row = FeatureToggleRow(
            "layers", "Hide turn summary",
            "Collapse the per-turn summary; expand to inspect it.",
            checked=bool(self.settings.get("chat_hide_turn_summary", True)))
        self.hide_turn_summary_row.toggled.connect(
            self._hide_turn_summary_changed)
        card.addWidget(self.hide_turn_summary_row)
        self.truncate_prompts_row = FeatureToggleRow(
            "message", "Truncate long prompts",
            "Fold very long prompts into a preview; expand in place to read the full text.",
            checked=bool(self.settings.get("chat_truncate_prompts", True)))
        self.truncate_prompts_row.toggled.connect(
            self._truncate_prompts_changed)
        card.addWidget(self.truncate_prompts_row)
        self.collapse_work_row = FeatureToggleRow(
            "layers", "Collapse work",
            "Merge thinking and tool activity into one Working row.",
            checked=bool(self.settings.get("chat_collapse_work", False)))
        self.collapse_work_row.toggled.connect(self._collapse_work_changed)
        card.addWidget(self.collapse_work_row)
        self.summarize_actions_row = FeatureToggleRow(
            "tool", "Summarize actions",
            "Merge consecutive actions into one evolving line.",
            checked=bool(self.settings.get(
                "chat_summarize_actions", True)))
        self.summarize_actions_row.toggled.connect(
            self._summarize_actions_changed)
        card.addWidget(self.summarize_actions_row)
        self.summarize_include_thinking_row = FeatureToggleRow(
            "thinking", "Include thinking",
            "Fold reasoning into the summary line.",
            checked=bool(self.settings.get(
                "chat_summarize_include_thinking", True)),
            nested=True)
        self.summarize_include_thinking_row.toggled.connect(
            self._summarize_include_thinking_changed)
        self.summarize_include_thinking_row.setEnabled(
            self.summarize_actions_row.isChecked())
        card.addWidget(self.summarize_include_thinking_row)
        return transcript

    # -- chat memory ------------------------------------------------------

    def _make_chat_memory_card(self):
        memory = QFrame()
        card = section_layout(memory)
        card.addLayout(self.actions.card_heading("chart", "Chat memory"))
        card.addWidget(label(
            "Inactive chats reload from local history.", muted=True))

        transcript_row = QHBoxLayout()
        transcript_label = QLabel("Transcripts kept ready")
        self.chat_transcript_cache_combo = compact_dropdown(Dropdown())
        self.chat_transcript_cache_combo.setAccessibleName("Transcripts kept ready")
        for title, value in (
                ("Only the open chat", 1),
                ("Last two chats", 2),
                ("Last five chats", 5),
                ("Last eight chats", 8)):
            self.chat_transcript_cache_combo.addItem(title, value)
        current = self.settings.get("chat_transcript_cache_size", 2)
        self.chat_transcript_cache_combo.setCurrentIndex(
            max(0, self.chat_transcript_cache_combo.findData(current)))
        transcript_label.setBuddy(self.chat_transcript_cache_combo)
        self.chat_transcript_cache_combo.currentIndexChanged.connect(
            self._chat_transcript_cache_changed)
        transcript_row.addWidget(transcript_label)
        transcript_row.addWidget(self.chat_transcript_cache_combo)
        transcript_row.addStretch(1)
        card.addLayout(transcript_row)

        view_row = QHBoxLayout()
        view_label = QLabel("Rendered chats kept")
        self.chat_view_cache_combo = compact_dropdown(Dropdown())
        self.chat_view_cache_combo.setAccessibleName("Rendered chats kept")
        for title, value in (
                ("None", 0), ("One", 1), ("Two", 2), ("Three", 3)):
            self.chat_view_cache_combo.addItem(title, value)
        current = self.settings.get("chat_view_cache_size", 1)
        self.chat_view_cache_combo.setCurrentIndex(
            max(0, self.chat_view_cache_combo.findData(current)))
        view_label.setBuddy(self.chat_view_cache_combo)
        self.chat_view_cache_combo.currentIndexChanged.connect(
            self._chat_view_cache_changed)
        view_row.addWidget(view_label)
        view_row.addWidget(self.chat_view_cache_combo)
        view_row.addStretch(1)
        card.addLayout(view_row)
        card.addWidget(label(
            "Keeping views speeds revisits but retains widgets.", muted=True))

        initial_row = QHBoxLayout()
        initial_label = QLabel("Messages rendered at once")
        self.chat_initial_messages_combo = compact_dropdown(Dropdown())
        self.chat_initial_messages_combo.setAccessibleName("Messages rendered at once")
        for value in (6, 12, 24, 48):
            self.chat_initial_messages_combo.addItem(str(value), value)
        current = self.settings.get("chat_initial_messages", 12)
        self.chat_initial_messages_combo.setCurrentIndex(
            max(0, self.chat_initial_messages_combo.findData(current)))
        initial_label.setBuddy(self.chat_initial_messages_combo)
        self.chat_initial_messages_combo.currentIndexChanged.connect(
            self._chat_initial_messages_changed)
        initial_row.addWidget(initial_label)
        initial_row.addWidget(self.chat_initial_messages_combo)
        initial_row.addStretch(1)
        card.addLayout(initial_row)
        card.addWidget(label(
            "Applies on next open; older messages load on scroll.", muted=True))

        self.chat_release_hidden_row = FeatureToggleRow(
            "window", "Release chat caches when minimized",
            "Release inactive caches when minimized.",
            checked=bool(self.settings.get("chat_release_when_hidden", False)))
        self.chat_release_hidden_row.toggled.connect(
            self._chat_release_when_hidden_changed)
        card.addWidget(self.chat_release_hidden_row)

        self.chat_memory_status = label("", muted=True)
        self.chat_memory_status.setObjectName("chatMemoryStatus")
        self.chat_memory_status.setWordWrap(True)
        card.addWidget(self.chat_memory_status)
        status_row = QHBoxLayout()
        self.free_memory_button = QPushButton("Free memory now")
        self.free_memory_button.setObjectName("quiet")
        self.free_memory_button.clicked.connect(self._free_chat_memory)
        status_row.addWidget(self.free_memory_button)
        status_row.addStretch(1)
        card.addLayout(status_row)
        self._refresh_chat_memory_status()
        return memory

    # -- file viewer defaults ---------------------------------------------

    def _make_file_viewer_card(self):
        viewer = QFrame()
        card = section_layout(viewer)
        card.addLayout(self.actions.card_heading("file", "File Viewer"))
        card.addWidget(label(
            "Defaults for new tabs; existing tabs keep their own.", muted=True))

        self.file_viewer_restore_row = FeatureToggleRow(
            "history", "Reopen previous tabs",
            "Restore the last tab set after restart.",
            checked=bool(self.settings.get("file_viewer_restore_tabs", True)))
        self.file_viewer_restore_row.toggled.connect(
            self._file_viewer_restore_changed)
        card.addWidget(self.file_viewer_restore_row)

        self.file_viewer_wrap_row = FeatureToggleRow(
            "edit", "Wrap lines by default",
            "Start new tabs with soft wrapping.",
            checked=bool(self.settings.get("file_viewer_wrap", False)))
        self.file_viewer_wrap_row.toggled.connect(
            self._file_viewer_wrap_changed)
        card.addWidget(self.file_viewer_wrap_row)

        font_row = QHBoxLayout()
        font_label = QLabel("Default font size")
        self.file_viewer_font_combo = compact_dropdown(Dropdown())
        self.file_viewer_font_combo.setAccessibleName("File Viewer font size")
        for value in (8, 9, 10, 11, 12, 13, 14, 16, 18):
            self.file_viewer_font_combo.addItem(str(value), value)
        current = self.settings.get("file_viewer_font_size", 10)
        self.file_viewer_font_combo.setCurrentIndex(
            max(0, self.file_viewer_font_combo.findData(current)))
        font_label.setBuddy(self.file_viewer_font_combo)
        self.file_viewer_font_combo.currentIndexChanged.connect(
            self._file_viewer_font_changed)
        font_row.addWidget(font_label)
        font_row.addWidget(self.file_viewer_font_combo)
        font_row.addStretch(1)
        card.addLayout(font_row)

        recent_row = QHBoxLayout()
        recent_label = QLabel("Recent files remembered")
        self.file_viewer_recent_combo = compact_dropdown(Dropdown())
        self.file_viewer_recent_combo.setAccessibleName(
            "File Viewer recent file limit")
        for value in (5, 10, 15, 20):
            self.file_viewer_recent_combo.addItem(f"{value} files", value)
        current = self.settings.get("file_viewer_recent_limit", 10)
        self.file_viewer_recent_combo.setCurrentIndex(
            max(0, self.file_viewer_recent_combo.findData(current)))
        recent_label.setBuddy(self.file_viewer_recent_combo)
        self.file_viewer_recent_combo.currentIndexChanged.connect(
            self._file_viewer_recent_changed)
        recent_row.addWidget(recent_label)
        recent_row.addWidget(self.file_viewer_recent_combo)
        recent_row.addStretch(1)
        card.addLayout(recent_row)

        memory_row = QHBoxLayout()
        memory_label = QLabel("Content kept in memory")
        self.file_viewer_memory_combo = compact_dropdown(Dropdown())
        self.file_viewer_memory_combo.setAccessibleName(
            "File Viewer memory budget")
        for value in (16, 32, 64, 128, 256):
            self.file_viewer_memory_combo.addItem(f"{value} MiB", value)
        current = self.settings.get("file_viewer_memory_limit", 32)
        self.file_viewer_memory_combo.setCurrentIndex(
            max(0, self.file_viewer_memory_combo.findData(current)))
        memory_label.setBuddy(self.file_viewer_memory_combo)
        self.file_viewer_memory_combo.currentIndexChanged.connect(
            self._file_viewer_memory_changed)
        memory_row.addWidget(memory_label)
        memory_row.addWidget(self.file_viewer_memory_combo)
        memory_row.addStretch(1)
        card.addLayout(memory_row)
        card.addWidget(label(
            "Least-recently-used tabs reload when selected.", muted=True))
        return viewer

    def _file_viewer_restore_changed(self, enabled):
        self.settings_service.set(
            "file_viewer_restore_tabs", bool(enabled), save="immediate")

    def _file_viewer_wrap_changed(self, enabled):
        self.settings_service.set(
            "file_viewer_wrap", bool(enabled), save="immediate")

    def _file_viewer_font_changed(self):
        value = self.file_viewer_font_combo.currentData()
        self.settings_service.set(
            "file_viewer_font_size", int(value), save="immediate")

    def _file_viewer_recent_changed(self):
        value = self.file_viewer_recent_combo.currentData()
        self.settings_service.set(
            "file_viewer_recent_limit", int(value), save="immediate")

    def _file_viewer_memory_changed(self):
        value = self.file_viewer_memory_combo.currentData()
        self.settings_service.set(
            "file_viewer_memory_limit", int(value), save="immediate")

    # -- response defaults ------------------------------------------------

    def _make_generation_card(self):
        generation = QFrame()
        generation.setProperty("last", True)
        gen = section_layout(generation)
        gen.addLayout(self.actions.card_heading("sliders", "Response defaults"))
        gen.addWidget(label(
            "Defaults for new messages; chats can override.", muted=True))
        self.thinking_row = FeatureToggleRow(
            "thinking", "Enable thinking",
            "Ask compatible models to reason before answering.",
            checked=bool(self.settings.get("thinking", True)))
        self.thinking_row.toggled.connect(self._settings_changed)
        self.settings_thinking = self.thinking_row.check
        gen.addWidget(self.thinking_row)

        slider_row = QHBoxLayout()
        slider_row.addWidget(label("Temperature"))
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, 200)
        slider.setValue(round(float(self.settings.get("temperature", 0.7)) * 100))
        slider.valueChanged.connect(self._temperature_changed)
        slider_row.addWidget(slider, 1)
        self.temperature_label = label(f"{slider.value() / 100:.2f}")
        slider_row.addWidget(self.temperature_label)
        gen.addLayout(slider_row)
        self.temperature_hint = label(
            self._temperature_description(slider.value()), muted=True)
        gen.addWidget(self.temperature_hint)

        send_row = QHBoxLayout()
        send_label = QLabel("Send with")
        self.send_key_combo = self._make_send_key_combo()
        send_label.setBuddy(self.send_key_combo)
        send_row.addWidget(send_label)
        send_row.addWidget(self.send_key_combo)
        send_row.addStretch(1)
        gen.addLayout(send_row)
        gen.addWidget(label(
            "Shift+Enter always inserts a newline.", muted=True))
        return generation

    def _make_send_key_combo(self):
        combo = compact_dropdown(Dropdown())
        combo.setAccessibleName("Send shortcut")
        combo.addItem("Enter", "enter")
        combo.addItem("Ctrl+Enter", "ctrl+enter")
        combo.setCurrentIndex(
            max(0, combo.findData(self.settings.get("send_key", "enter"))))
        combo.currentIndexChanged.connect(
            lambda: self._send_key_changed(combo.currentData()))
        return combo

    # -- navigation -------------------------------------------------------

    # -- chat setting handlers -------------------------------------------

    def _remember_thinking(self, enabled, *, save=True):
        self.settings_service.set(
            "thinking", bool(enabled), save="immediate" if save else "none")

    def _settings_changed(self, enabled):
        host = self.host
        self._remember_thinking(enabled)
        host.chat_page_feature.thinking_check.setChecked(bool(enabled))

    def _chat_written_files_changed(self, enabled):
        self.settings_service.set(
            "chat_show_written_files", bool(enabled), save="immediate")
        self.chat_written_files_collapsed_row.setEnabled(bool(enabled))

    def _chat_written_files_start_collapsed_changed(self, enabled):
        self.settings_service.set(
            "chat_written_files_start_collapsed", bool(enabled),
            save="immediate")

    def _chat_subagents_changed(self, enabled):
        self.settings_service.set(
            "chat_show_subagents", bool(enabled), save="immediate")
        self.chat_subagents_collapsed_row.setEnabled(bool(enabled))

    def _chat_subagents_start_collapsed_changed(self, enabled):
        self.settings_service.set(
            "chat_subagents_start_collapsed", bool(enabled), save="immediate")

    def _chat_minimap_changed(self, enabled):
        self.settings_service.set(
            "chat_show_turn_minimap", bool(enabled), save="immediate")

    def _chat_minimap_style_changed(self, style_id):
        self.settings_service.set(
            "chat_turn_minimap_style", str(style_id or "spine"),
            save="immediate")

    def _chat_transcript_cache_changed(self):
        value = self.chat_transcript_cache_combo.currentData()
        self.settings_service.set(
            "chat_transcript_cache_size", int(value), save="immediate")
        page = getattr(self.host, "chat_page_feature", None)
        trim = getattr(page, "schedule_transcript_trim", None)
        if callable(trim):
            trim()
        self._refresh_chat_memory_status()

    def _chat_view_cache_changed(self):
        value = self.chat_view_cache_combo.currentData()
        self.settings_service.set(
            "chat_view_cache_size", int(value), save="immediate")
        page = getattr(self.host, "chat_page_feature", None)
        trim = getattr(page, "trim_view_cache", None)
        if callable(trim):
            trim()
        self._refresh_chat_memory_status()

    def _chat_initial_messages_changed(self):
        value = self.chat_initial_messages_combo.currentData()
        self.settings_service.set(
            "chat_initial_messages", int(value), save="immediate")

    def _chat_release_when_hidden_changed(self, enabled):
        self.settings_service.set(
            "chat_release_when_hidden", bool(enabled), save="immediate")

    @staticmethod
    def _memory_mb(value):
        if not isinstance(value, (int, float)):
            return "Unavailable"
        return f"{value / 1_000_000:.0f} MB"

    def _refresh_chat_memory_status(self):
        status = getattr(self, "chat_memory_status", None)
        if status is None:
            return
        page = getattr(self.host, "chat_page_feature", None)
        memory = page.memory_status() if page is not None else {}
        status.setText(
            f"Using {self._memory_mb(memory.get('rss'))}"
            f" · {memory.get('loaded_transcripts', 0)} transcripts"
            f" · {memory.get('cached_views', 0)} cached views")

    def _free_chat_memory(self):
        page = getattr(self.host, "chat_page_feature", None)
        release = getattr(page, "release_inactive_memory", None)
        if not callable(release):
            return
        self.free_memory_button.setEnabled(False)
        try:
            result = release(include_views=True)
        finally:
            self.free_memory_button.setEnabled(True)
        self._refresh_chat_memory_status()
        self.toast.show(
            f"Released {result.released_transcripts} transcripts and "
            f"{result.released_views} cached views.", timeout=5000)

    def _hide_thinking_changed(self, enabled):
        self.settings_service.set(
            "chat_hide_thinking", bool(enabled), save="immediate")

    def _hide_tool_calls_changed(self, enabled):
        self.settings_service.set(
            "chat_hide_tool_calls", bool(enabled), save="immediate")

    def _hide_shell_commands_changed(self, enabled):
        self.settings_service.set(
            "chat_hide_shell_commands", bool(enabled), save="immediate")

    def _hide_turn_summary_changed(self, enabled):
        self.settings_service.set(
            "chat_hide_turn_summary", bool(enabled), save="immediate")

    def _truncate_prompts_changed(self, enabled):
        self.settings_service.set(
            "chat_truncate_prompts", bool(enabled), save="immediate")

    def _collapse_work_changed(self, enabled):
        self.settings_service.set(
            "chat_collapse_work", bool(enabled), save="immediate")

    def _summarize_actions_changed(self, enabled):
        self.settings_service.set(
            "chat_summarize_actions", bool(enabled), save="immediate")
        self.summarize_include_thinking_row.setEnabled(bool(enabled))

    def _summarize_include_thinking_changed(self, enabled):
        self.settings_service.set(
            "chat_summarize_include_thinking", bool(enabled), save="immediate")

    def _temperature_changed(self, value):
        self.settings_service.set(
            "temperature", value / 100, save="debounced", delay_ms=400)
        self.temperature_label.setText(f"{value / 100:.2f}")
        self.temperature_hint.setText(self._temperature_description(value))

    @staticmethod
    def _temperature_description(value):
        value = float(value) / 100.0
        if value < 0.35:
            return "Precise and consistent."
        if value < 0.85:
            return "Balanced variety."
        if value < 1.35:
            return "More expressive."
        return "Maximum variation."

    def _send_shortcut_label(self):
        if self.settings.get("send_key", "enter") == "ctrl+enter":
            return "Ctrl+Enter"
        return "Enter"

    def _apply_send_key(self):
        host = self.host
        mode = self.settings.get("send_key", "enter")
        for editor in host.findChildren(Composer):
            editor.send_key = mode
        if hasattr(host.chat_page_feature, "send_button"):
            host.chat_page_feature.send_button.setToolTip(
                f"Send message · {self._send_shortcut_label()}")

    def _send_key_changed(self, value):
        self.settings_service.set(
            "send_key", str(value or "enter"), save="immediate")
        self._apply_send_key()

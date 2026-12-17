"""Public surface properties and forwarding methods for ChatPageFeature."""


class ChatPagePublicApiMixin:
    """Expose the public chat-page API consumed by the window and sibling features."""

    def render_chat(self, *args, **kwargs):
        """Public feature API for render chat."""
        return self._render_chat(*args, **kwargs)

    def refresh_queue(self, *args, **kwargs):
        """Public feature API for refresh queue."""
        return self._refresh_queue(*args, **kwargs)

    def reveal_message(self, *args, **kwargs):
        """Public feature API for opening a chat at one message."""
        return self._reveal_message(*args, **kwargs)

    def load_chat(self, *args, **kwargs):
        """Public feature API for load chat."""
        return self._load_chat(*args, **kwargs)

    def stop_speech(self, *args, **kwargs):
        """Public feature API for releasing dictation before shutdown."""
        self.speech.shutdown()

    def chat_surface_setting_changed(self, *args, **kwargs):
        """Public feature API for chat surface setting changed."""
        return self._chat_surface_setting_changed(*args, **kwargs)

    def refresh_mirror_glyph(self, *args, **kwargs):
        """Public feature API for refreshing the Mirror affordance."""
        return self._refresh_mirror_glyph(*args, **kwargs)

    def apply_chat_surface_settings(self, *args, **kwargs):
        """Public feature API for apply chat surface settings."""
        return self._apply_chat_surface_settings(*args, **kwargs)

    def apply_presentation_layout(self, *args, **kwargs):
        """Public feature API for applying presentation reading metrics."""
        return self._apply_presentation_layout(*args, **kwargs)

    def chat_viewport_resized(self, *args, **kwargs):
        """Public feature API for chat viewport resized."""
        return self._chat_viewport_resized(*args, **kwargs)

    def clear_turn_focus(self, *args, **kwargs):
        """Public feature API for clear turn focus."""
        return self._clear_turn_focus(*args, **kwargs)

    def pause_chat_follow(self, *args, **kwargs):
        """Public feature API for pause chat follow."""
        return self._pause_chat_follow(*args, **kwargs)

    def reset_conversation_search(self, *args, **kwargs):
        """Public feature API for reset conversation search."""
        return self._reset_conversation_search(*args, **kwargs)

    def drop_all_chat_views(self, *args, **kwargs):
        """Public feature API for drop all chat views."""
        return self._drop_all_chat_views(*args, **kwargs)

    def new_chat(self, *args, **kwargs):
        """Public feature API for new chat."""
        return self._new_chat(*args, **kwargs)

    @property
    def scroll_positions(self):
        return self._scroll_positions

    @scroll_positions.setter
    def scroll_positions(self, value):
        self._scroll_positions = value

    @property
    def theme_content_token(self):
        return self._theme_content_token

    @theme_content_token.setter
    def theme_content_token(self, value):
        self._theme_content_token = value

    @property
    def theme_dirty_frames(self):
        return self._theme_dirty_frames

    @theme_dirty_frames.setter
    def theme_dirty_frames(self, value):
        self._theme_dirty_frames = value

    @property
    def minimap_turns_cache(self):
        return self._minimap_turns_cache

    @minimap_turns_cache.setter
    def minimap_turns_cache(self, value):
        self._minimap_turns_cache = value

    @property
    def drop_chat_view(self):
        return self._drop_chat_view

    @drop_chat_view.setter
    def drop_chat_view(self, value):
        self._drop_chat_view = value

    def capture_chat_scroll_anchor(self, *args, **kwargs):
        """Public feature API for capture chat scroll anchor."""
        return self._capture_chat_scroll_anchor(*args, **kwargs)

    def clear_context_files(self, *args, **kwargs):
        """Public feature API for clear context files."""
        return self._clear_context_files(*args, **kwargs)

    def deferred_callables(self, *args, **kwargs):
        """Public feature API for deferred callables."""
        return self._deferred_callables(*args, **kwargs)

    @property
    def deferred_render_queue(self):
        return self._deferred_render_queue

    @deferred_render_queue.setter
    def deferred_render_queue(self, value):
        self._deferred_render_queue = value

    def enqueue_deferred(self, *args, **kwargs):
        """Public feature API for enqueue deferred."""
        return self._enqueue_deferred(*args, **kwargs)

    def initial_message_count(self, *args, **kwargs):
        """Public feature API for initial message count."""
        return self._initial_message_count(*args, **kwargs)

    def message_card(self, *args, **kwargs):
        """Public feature API for message card."""
        return self._message_card(*args, **kwargs)

    def message_context_menu(self, *args, **kwargs):
        """Public feature API for message context menu."""
        return self._message_context_menu(*args, **kwargs)

    def message_execution_steps(self, *args, **kwargs):
        """Public feature API for message execution steps."""
        return self._message_execution_steps(*args, **kwargs)

    @property
    def message_frames(self):
        return self._message_frames

    @message_frames.setter
    def message_frames(self, value):
        self._message_frames = value

    def message_time_text(self, *args, **kwargs):
        """Public feature API for message time text."""
        return self._message_time_text(*args, **kwargs)

    def message_tool_events(self, *args, **kwargs):
        """Public feature API for message tool events."""
        return self._message_tool_events(*args, **kwargs)

    @property
    def message_window_end(self):
        return self._message_window_end

    @message_window_end.setter
    def message_window_end(self, value):
        self._message_window_end = value

    def minimap_focus_guard(self, *args, **kwargs):
        """Public feature API for minimap focus guard."""
        return self._minimap_focus_guard(*args, **kwargs)

    def older_autoload_armed(self, *args, **kwargs):
        """Public feature API for older autoload armed."""
        return self._older_autoload_armed(*args, **kwargs)

    def older_autoload_timer(self, *args, **kwargs):
        """Public feature API for older autoload timer."""
        return self._older_autoload_timer(*args, **kwargs)

    @property
    def older_load_timer(self):
        return self._older_load_timer

    @older_load_timer.setter
    def older_load_timer(self, value):
        self._older_load_timer = value

    @property
    def older_load_token(self):
        return self._older_load_token

    @older_load_token.setter
    def older_load_token(self, value):
        self._older_load_token = value

    @property
    def older_loading_label(self):
        return self._older_loading_label

    @older_loading_label.setter
    def older_loading_label(self, value):
        self._older_loading_label = value

    @property
    def older_messages_button(self):
        return self._older_messages_button

    @older_messages_button.setter
    def older_messages_button(self, value):
        self._older_messages_button = value

    @property
    def older_pending(self):
        return self._older_pending

    @older_pending.setter
    def older_pending(self, value):
        self._older_pending = value

    def on_trace_row_toggled(self, *args, **kwargs):
        """Public feature API for a trace row expansion toggle."""
        return self._on_trace_row_toggled(*args, **kwargs)

    def on_turn_summary_toggled(self, *args, **kwargs):
        """Public feature API for a turn-summary expansion toggle."""
        return self._on_turn_summary_toggled(*args, **kwargs)

    def on_prompt_toggled(self, *args, **kwargs):
        """Public feature API for a long-prompt expansion toggle."""
        return self._on_prompt_toggled(*args, **kwargs)

    def trace_content_changed(self, *args, **kwargs):
        """Public feature API for a live execution-trace update."""
        return self._note_trace_content_changed(*args, **kwargs)

    def remember_event_expansion(self, *args, **kwargs):
        """Public feature API for remember event expansion."""
        return self._remember_event_expansion(*args, **kwargs)

    def schedule_scroll_to_bottom(self, *args, **kwargs):
        """Public feature API for schedule scroll to bottom."""
        return self._schedule_scroll_to_bottom(*args, **kwargs)

    @property
    def search_chat_id(self):
        return self._search_chat_id

    @search_chat_id.setter
    def search_chat_id(self, value):
        self._search_chat_id = value

    @property
    def search_message_indices(self):
        return self._search_message_indices

    @search_message_indices.setter
    def search_message_indices(self, value):
        self._search_message_indices = value

    def set_scroll_follow(self, *args, **kwargs):
        """Public feature API for set scroll follow."""
        return self._set_scroll_follow(*args, **kwargs)

    def show_subagent_transcript(self, *args, **kwargs):
        """Public feature API for show subagent transcript."""
        return self._show_subagent_transcript(*args, **kwargs)

    def update_jump_bottom_button(self, *args, **kwargs):
        """Public feature API for update jump bottom button."""
        return self._update_jump_bottom_button(*args, **kwargs)

    def view_attached_files(self, *args, **kwargs):
        """Public feature API for view attached files."""
        return self._view_attached_files(*args, **kwargs)

    @property
    def visible_message_counts(self):
        return self._visible_message_counts

    @visible_message_counts.setter
    def visible_message_counts(self, value):
        self._visible_message_counts = value

    def choose_context_files(self, *args, **kwargs):
        """Public feature API for choose context files."""
        return self._choose_context_files(*args, **kwargs)

    def make_chat_page(self, *args, **kwargs):
        """Public feature API for make chat page."""
        return self._make_chat_page(*args, **kwargs)

    def note_turn_minimap_activity(self, *args, **kwargs):
        """Public feature API for note turn minimap activity."""
        return self._note_turn_minimap_activity(*args, **kwargs)

    def open_current_chat(self, *args, **kwargs):
        """Public feature API for open current chat."""
        return self._open_current_chat(*args, **kwargs)

    def open_recent_chat(self, *args, **kwargs):
        """Public feature API for open recent chat."""
        return self._open_recent_chat(*args, **kwargs)

    def refresh_attachment_chips(self, *args, **kwargs):
        """Public feature API for refresh attachment chips."""
        return self._refresh_attachment_chips(*args, **kwargs)

    def sync_turn_minimap(self, *args, **kwargs):
        """Public feature API for sync turn minimap."""
        return self._sync_turn_minimap(*args, **kwargs)

    def insert_prompt(self, *args, **kwargs):
        """Public feature API for inserting a prompt into the composer."""
        return self._insert_prompt(*args, **kwargs)

    def start_prompt(self, *args, **kwargs):
        """Public feature API for starting a new chat with a prompt."""
        return self._start_prompt(*args, **kwargs)

    def submit_prompt(self, *args, **kwargs):
        """Public feature API for submitting a prompt immediately."""
        return self._submit_prompt(*args, **kwargs)

    @property
    def rendered_chat_id(self):
        return self._rendered_chat_id

    @rendered_chat_id.setter
    def rendered_chat_id(self, value):
        self._rendered_chat_id = value

    def mark_scroll_unread(self, *args, **kwargs):
        """Public feature API for mark scroll unread."""
        return self._mark_scroll_unread(*args, **kwargs)








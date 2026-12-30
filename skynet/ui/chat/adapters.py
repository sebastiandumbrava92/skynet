"""Narrow surfaces that expose chat-page state to its child views.

The child views own a slice of behaviour (search, pagination) but the widgets
and shared scroll/render state live on the composed chat page. These adapters
are the only place that maps that state onto the small surface each child view
declares, keeping the views independent of `SkynetWindow` attribute names.
"""

from __future__ import annotations


def _chat_page(host):
    """Resolve the chat-page owner from a window or a chat state adapter."""
    return getattr(host, "chat_page_feature", host)


class HostConversationSearchSurface:
    """Search widgets and transcript state used by the search view."""

    def __init__(self, host):
        self._host = host

    @property
    def frames(self):
        return self._host.chat_page_feature.message_frames

    @property
    def input(self):
        return self._host.chat_page_feature.conversation_search

    @property
    def results(self):
        return self._host.chat_page_feature.search_results

    @property
    def count(self):
        return self._host.chat_page_feature.search_count

    @property
    def panel(self):
        return self._host.chat_page_feature.search_panel

    @property
    def composer(self):
        return self._host.chat_page_feature.composer

    @property
    def minimap(self):
        return getattr(_chat_page(self._host), "turn_minimap", None)

    @property
    def scroll(self):
        return self._host.chat_page_feature.chat_scroll

    @property
    def window_end(self):
        return self._host.chat_page_feature.message_window_end

    @property
    def visible_counts(self):
        return self._host.chat_page_feature.visible_message_counts

    @property
    def initial_visible_messages(self):
        return self._host.chat_page_feature.initial_message_count()

    @property
    def indices(self):
        return self._host.chat_page_feature.search_message_indices

    @indices.setter
    def indices(self, value):
        self._host.chat_page_feature.search_message_indices = value

    @property
    def search_chat_id(self):
        return self._host.chat_page_feature.search_chat_id

    @search_chat_id.setter
    def search_chat_id(self, value):
        self._host.chat_page_feature.search_chat_id = value

    @property
    def scroll_revision(self):
        return self._host.chat_page_feature.scroll_render_revision()

    @property
    def active_chat_id(self):
        return self._host.active_chat_id

    @property
    def qt_context(self):
        return self._host

    def navigate_chat(self):
        self._host.shell_feature.navigate("Chat")

    def render_chat(self):
        self._host.chat_page_feature.render_chat()

    def set_follow_output(self, value):
        self._host.chat_page_feature.set_scroll_follow(value)

    def discard_deferred_frame(self, frame):
        self._host.chat_page_feature.deferred_render_queue = [
            item for item in self._host.chat_page_feature.deferred_render_queue if item[1] is not frame]

    def ensure_frame_visible(self, frame):
        self._host.chat_page_feature.chat_scroll.ensureWidgetVisible(frame, 0, 20)


class HostChatPageActions:
    """Cross-feature actions the chat page invokes, without window attribute names."""

    def __init__(self, host):
        self._host = host

    def navigate(self, page):
        self._host.shell_feature.navigate(page)

    def _mirror_controller(self):
        host = self._host
        controller = getattr(host, "mirror_controller", None)
        if controller is not None:
            return controller
        window = getattr(host, "window", None)
        return getattr(window, "mirror_controller", None)

    def mirror_state(self, chat_id):
        controller = self._mirror_controller()
        if controller is None:
            return (False, False)
        if not controller.can_open(chat_id):
            return (False, False)
        return (True, controller.has_mirror(chat_id))

    def toggle_mirror(self, chat_id):
        controller = self._mirror_controller()
        if controller is None:
            return False
        return controller.toggle_for_chat(chat_id)

    def dismiss_request_notifications(self, request_id):
        notifier = getattr(self._host, "notifier", None)
        close = getattr(notifier, "close_for_request", None)
        if callable(close):
            close(request_id, "approval")

    def sync_subagent_overlay(self):
        self._host.chat_runtime_feature.sync_subagent_overlay()

    def sync_written_files_feed(self):
        self._host.chat_runtime_feature.sync_written_files_feed()

    def update_window_title(self):
        self._host.shell_feature.update_window_title()

    def inspector_chat_changed(self):
        callback = getattr(self._host.product_feature.inspector, "inspector_chat_changed", None)
        if callable(callback):
            callback()

    def default_chat_model(self):
        return self._host.workspace_feature.default_chat_model()

    def preset_chat_model(self, connection_id, model):
        self._host.workspace_feature.preset_chat_model(connection_id, model)

    def refresh_connection_choices(self, select=None, save=True):
        self._host.workspace_feature.refresh_connection_choices(select=select, save=save)

    def set_selected_connection(self, connection_id):
        self._host.workspace_feature.set_selected_connection(connection_id)

    def set_model_picker_selection(self, connection_id, model):
        self._host.product_feature.set_model_picker_selection(connection_id, model)

    def sync_agent_to_model(self, connection_id, model):
        self._host.agent_feature.sync_agent_to_model(connection_id, model)

    def cancel_inbox_message(self, message):
        self._host.chat_runtime_feature.cancel_inbox_message(message)

    def dispatch_queued(self, chat_id):
        self._host.chat_runtime_feature.dispatch_queued(chat_id)

    def send_message(self, *args, **kwargs):
        self._host.chat_runtime_feature.send_message(*args, **kwargs)

    def queue_composer_message(self):
        self._host.chat_runtime_feature.queue_composer_message()

    def stop_generation(self):
        self._host.chat_runtime_feature.stop_generation()

    def compact_chat(self):
        self._host.chat_runtime_feature.compact_chat()

    def send_shortcut_label(self):
        return self._host.settings_feature.send_shortcut_label()

    def clear_context_files(self):
        self._host.chat_page_feature.clear_context_files()

    def open_inspector(self, tab='Activity', **kwargs):
        self._host.product_feature.open_inspector(tab, **kwargs)

    def open_inspector_for_chat(self, chat_id, tab='Activity', **kwargs):
        self._host.product_feature.open_inspector(tab=tab, chat_id=chat_id, **kwargs)

    def toggle_inspector(self):
        self._host.product_feature.toggle_inspector()

    def open_settings_tab(self, tab):
        self._host.shell_feature.open_settings_tab(tab)

    def follow_current_session(self):
        handler = self._host.product_feature.follow_current_session
        try:
            handler(chat_id=self._host.active_chat_id)
        except TypeError:
            handler()

    def open_chat_file_change(self, path):
        self._host.chat_runtime_feature.open_chat_file_change(path)

    def view_chat_file_change(self, path, event_id=''):
        return self._host.product_feature.open_file_viewer(
            path, event_id=event_id, chat_id=self._host.active_chat_id)

    def remember_written_files_expansion(self, expanded):
        self._host.chat_runtime_feature.remember_written_files_expansion(expanded)

    def interrupt_subagent(self, session_id):
        self._host.chat_runtime_feature.interrupt_subagent(session_id)

    def capture_form_drafts(self):
        self._host.product_feature.capture_form_drafts()

    def refresh_visible_dirty_frames(self):
        self._host.shell_feature.refresh_visible_dirty_frames()

    def request_text(self, request, key='content'):
        return self._host.chat_runtime_feature.request_text(request, key)

    def set_generation_active(self, active=None):
        self._host.chat_runtime_feature.set_generation_active(active)

    def context_action(self, *args, **kwargs):
        return self._host.product_feature.context_action(*args, **kwargs)

    def copy_text(self, text, note='Copied to clipboard.'):
        self._host.shell_feature.copy_text(text, note)

    def copy_chat_markdown(self, chat_id):
        self._host.history_feature.copy_chat_markdown(chat_id)

    def retry_response(self, chat_id, message_index):
        self._host.chat_runtime_feature.retry_response(chat_id, message_index)


class HostMessageViewSurface:
    """Card construction widgets and the actions a rendered card can invoke."""

    def __init__(self, host):
        self._host = host

    @property
    def chat_scroll_content(self):
        return self._host.chat_page_feature.chat_scroll_content

    @property
    def live_views(self):
        return self._host.live_views

    @property
    def model_combo(self):
        return self._host.shell_feature.model_combo

    def message_time_text(self, created):
        return self._host.chat_page_feature.message_time_text(created)

    def refresh_response_activity(self, request):
        self._host.chat_runtime_feature.refresh_response_activity(request)

    def copy_text(self, text, message):
        self._host.shell_feature.copy_text(text, message)

    def message_context_menu(self, target, chat_id, message_index, position):
        self._host.chat_page_feature.message_context_menu(
            target, chat_id, message_index, position)

    def cancel_inbox_message(self, message):
        self._host.chat_runtime_feature.cancel_inbox_message(message)

    def view_attached_files(self, files):
        self._host.chat_page_feature.view_attached_files(files)

    def message_execution_steps(self, message):
        return self._host.chat_page_feature.message_execution_steps(message)

    def message_tool_events(self, message, steps=None):
        return self._host.chat_page_feature.message_tool_events(message, steps)

    def on_trace_row_toggled(self, chat_id, key, expanded, trace, scope=None):
        self._host.chat_page_feature.on_trace_row_toggled(
            chat_id, key, expanded, trace, scope)

    def on_turn_summary_toggled(self, chat_id, expanded, widget=None):
        self._host.chat_page_feature.on_turn_summary_toggled(
            chat_id, expanded, widget)

    def on_prompt_toggled(self, expanded, widget=None):
        self._host.chat_page_feature.on_prompt_toggled(expanded, widget)

    def remember_event_expansion(self, chat_id, key, expanded, scope=None):
        self._host.chat_page_feature.remember_event_expansion(
            chat_id, key, expanded, scope)

    def trace_content_changed(self):
        self._host.chat_page_feature.trace_content_changed()

    def show_subagent_transcript(self, session_id):
        self._host.chat_page_feature.show_subagent_transcript(session_id)

    def open_chat(self, chat_id):
        opener = getattr(self._host.chat_page_feature, "open_recent_chat", None)
        if callable(opener):
            opener(chat_id)
            return True
        host = getattr(self._host, "_window", self._host)
        opener = getattr(getattr(host, "chat_page_feature", None), "open_recent_chat", None)
        if callable(opener):
            opener(chat_id)
            return True
        return False

    def open_file_viewer(self, path, event_id=''):
        return self._host.product_feature.open_file_viewer(
            path, event_id=event_id, chat_id=self._host.active_chat_id)

    def resolve_inline_approval(self, request_id, call_id, allowed):
        self._host.chat_runtime_feature.resolve_inline_approval(request_id, call_id, allowed)

    def always_allow_inline(self, request_id, call_id):
        self._host.chat_runtime_feature.always_allow_inline(request_id, call_id)

    def open_settings_tab(self, tab):
        self._host.shell_feature.open_settings_tab(tab)

    def follow_current_session(self):
        handler = self._host.product_feature.follow_current_session
        try:
            handler(chat_id=self._host.active_chat_id)
        except TypeError:
            handler()

    def submit_form(self, request_id, form_id, answer):
        self._host.product_feature.submit_form(request_id, form_id, answer)

    def dismiss_form(self, request_id, form_id):
        self._host.product_feature.dismiss_form(request_id, form_id)

    def focus_form(self, request_id):
        cards = self._host.live_views.get(request_id, "form_cards", {})
        card = next(iter(cards.values()), None)
        if card is None:
            self._host.shell_feature.show_toast(
                "The answer form is no longer available.", timeout=5000)
            return False
        try:
            self._host.chat_page_feature.chat_scroll.ensureWidgetVisible(card, 0, 20)
            card.focus_first()
            return True
        except RuntimeError:
            self._host.shell_feature.show_toast(
                "The answer form is no longer available.", timeout=5000)
            return False

    def last_context_tokens(self, chat):
        return self._host.chat_runtime_feature.last_context_tokens(chat)

    def saved_context_values(self, chat, used):
        return self._host.dashboard_feature.saved_context_values(chat, used)

    def apply_context_tracker(self, tracker, values):
        self._host.chat_runtime_feature.apply_context_tracker(tracker, values)


class HostComposerSurface:
    """Composer widgets and the cross-feature actions the composer invokes."""

    def __init__(self, host):
        self._host = host

    @property
    def widget(self):
        return self._host

    @property
    def active_chat_id(self):
        return self._host.active_chat_id

    @property
    def attachment_chips(self):
        return self._host.chat_page_feature.attachment_chips

    @property
    def attachment_chips_layout(self):
        return self._host.chat_page_feature.attachment_chips_layout

    @property
    def attachment_header(self):
        return self._host.chat_page_feature.attachment_header

    @property
    def attachment_header_icon(self):
        return self._host.chat_page_feature.attachment_header_icon

    @property
    def attachment_summary_label(self):
        return self._host.chat_page_feature.attachment_summary_label

    @property
    def attachment_clear_button(self):
        return self._host.chat_page_feature.attachment_clear_button

    @property
    def attachment_badge(self):
        return getattr(self._host.chat_page_feature, "attachment_badge", None)

    @property
    def composer(self):
        return self._host.chat_page_feature.composer

    @property
    def composer_tokens(self):
        return self._host.chat_page_feature.composer_tokens

    @property
    def send_button(self):
        return self._host.chat_page_feature.send_button

    @property
    def queue_composer_button(self):
        return self._host.chat_page_feature.queue_composer_button

    @property
    def composer_shell(self):
        return self._host.chat_page_feature.composer_shell

    @property
    def context_button(self):
        return self._host.chat_page_feature.context_button

    @property
    def saved_prompts_button(self):
        return self._host.chat_page_feature.saved_prompts_button

    @property
    def saved_prompts_popup(self):
        return self._host.saved_prompts_popup

    @saved_prompts_popup.setter
    def saved_prompts_popup(self, value):
        self._host._saved_prompts_popup = value

    @property
    def saved_prompts_scroll(self):
        return self._host.saved_prompts_scroll

    @saved_prompts_scroll.setter
    def saved_prompts_scroll(self, value):
        self._host._saved_prompts_scroll = value

    @property
    def saved_prompts_body(self):
        return self._host.saved_prompts_body

    @saved_prompts_body.setter
    def saved_prompts_body(self, value):
        self._host._saved_prompts_body = value

    @property
    def saved_prompt_entry(self):
        return self._host.saved_prompt_entry

    @saved_prompt_entry.setter
    def saved_prompt_entry(self, value):
        self._host._saved_prompt_entry = value

    def font(self):
        return self._host.font()

    def screen(self):
        return self._host.screen()

    def attachment_context_menu(self, value, chat_id):
        return self._host.product_feature.attachment_context_menu(value, chat_id)

    def install_context_menu(self, widget, factory):
        self._host.product_feature.install_context_menu(widget, factory)

    def update_chat_status(self):
        self._host.product_feature.update_chat_status()

    def new_chat(self):
        self._host.product_feature.new_chat()

    def stop_dictation(self):
        speech = getattr(self._host.chat_page_feature, "speech", None)
        if speech is not None:
            speech.stop(final=False)

    def stop_generation(self):
        self._host.chat_runtime_feature.stop_generation()

    def copy_text(self, text, message):
        self._host.shell_feature.copy_text(text, message)

    def dashboard_submit_prompt(self, chat_id, text, delivery):
        return self._host.chat_runtime_feature.dashboard_submit_prompt(chat_id, text, delivery)

    def send_message(self):
        self._host.chat_runtime_feature.send_message()


class HostPaginationSurface:
    """Older-message window, timers, and transcript layout for pagination."""

    def __init__(self, host):
        self._host = host

    @property
    def layout(self):
        return self._host.chat_page_feature.chat_scroll_layout

    @property
    def frames(self):
        return self._host.chat_page_feature.message_frames

    @property
    def scroll(self):
        return self._host.chat_page_feature.chat_scroll

    @property
    def window_end(self):
        return self._host.chat_page_feature.message_window_end

    @property
    def visible_counts(self):
        return self._host.chat_page_feature.visible_message_counts

    @property
    def initial_visible_messages(self):
        return self._host.chat_page_feature.initial_message_count()

    @property
    def active_chat_id(self):
        return self._host.active_chat_id

    @property
    def current_page(self):
        return self._host.shell_feature.current_page

    @property
    def follow_output(self):
        return self._host.chat_page_feature.scroll_following()

    @follow_output.setter
    def follow_output(self, value):
        self._host.chat_page_feature.set_scroll_follow(value)

    @property
    def autoload_timer(self):
        return getattr(_chat_page(self._host), "_older_autoload_timer", None)

    @property
    def autoload_armed(self):
        return getattr(_chat_page(self._host), "_older_autoload_armed", True)

    @autoload_armed.setter
    def autoload_armed(self, value):
        _chat_page(self._host)._older_autoload_armed = value

    @property
    def older_pending(self):
        return self._host.chat_page_feature.older_pending

    @older_pending.setter
    def older_pending(self, value):
        self._host.chat_page_feature.older_pending = value

    @property
    def older_load_token(self):
        return self._host.chat_page_feature.older_load_token

    @older_load_token.setter
    def older_load_token(self, value):
        self._host.chat_page_feature.older_load_token = value

    @property
    def older_load_timer(self):
        return self._host.chat_page_feature.older_load_timer

    @property
    def loading_label(self):
        return self._host.chat_page_feature.older_loading_label

    @loading_label.setter
    def loading_label(self, value):
        self._host.chat_page_feature.older_loading_label = value

    @property
    def older_button(self):
        return self._host.chat_page_feature.older_messages_button

    @older_button.setter
    def older_button(self, value):
        self._host.chat_page_feature.older_messages_button = value

    def capture_scroll_anchor(self):
        return self._host.chat_page_feature.capture_chat_scroll_anchor()

    def schedule_scroll_to_bottom(self, force=False, value=None,
                                  follow_output=None, anchor=None):
        self._host.chat_page_feature.schedule_scroll_to_bottom(
            force, value, follow_output, anchor)

    def message_card(self, message, *, chat_id, message_index, defer_content):
        return self._host.chat_page_feature.message_card(
            message, chat_id=chat_id, message_index=message_index,
            defer_content=defer_content)

    def deferred_callables(self, frame, index):
        return _chat_page(self._host)._deferred_callables(frame, index)

    def enqueue_deferred(self, items):
        self._host.chat_page_feature.enqueue_deferred(items)

    def update_jump_bottom_button(self):
        self._host.chat_page_feature.update_jump_bottom_button()

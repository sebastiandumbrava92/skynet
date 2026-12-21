"""Cross-feature action adapters injected into UI features."""

from __future__ import annotations

from skynet.ui.shared.widgets.scroll_repaint import scroll_repaint_batch


class HostSettingsActions:
    """Cross-feature actions the Settings coordinator invokes."""

    def __init__(self, host):
        self._host = host

    def page_container(self, widget=None):
        return self._host.shell_feature.page_container(widget)

    def card_heading(self, icon_name, title):
        return self._host.shell_feature.card_heading(icon_name, title)

    def use_prompt(self, text, mode="insert"):
        """Open Chat and deliver a prompt without replacing an existing draft."""
        self._host.shell_feature.navigate("Chat")
        if mode == "new":
            self._host.chat_page_feature.start_prompt(text)
        elif mode == "send":
            self._host.chat_page_feature.submit_prompt(text)
        else:
            self._host.chat_page_feature.insert_prompt(text)

    def make_nav_tabs(self, tabs, entries, rail_width=164):
        return self._host.shell_feature.make_nav_tabs(tabs, entries, rail_width=rail_width)

    def make_agent_page(self):
        return self._host.agent_feature.make_agent_page()

    def make_networking_page(self):
        return self._host.connections_feature.make_networking_page()

    def make_diagnostics_page(self):
        return self._host.product_feature.make_diagnostics_page()

    def refresh_diagnostics(self):
        self._host.product_feature.refresh_diagnostics()

    def render_models(self, force=False):
        self._host.models_feature.render_models(force=force)

    def render_connection_cards(self, force=False):
        self._host.connections_feature.render_connection_cards(force=force)

    def choose_default_project(self):
        self._host.workspace_feature.choose_default_project()

    def clear_default_project(self):
        self._host.workspace_feature.clear_default_project()

    def show_about(self):
        self._host.shell_feature.show_about()

    def prepare_local_speech_model(
        self,
        model,
        *,
        on_status=None,
        on_progress=None,
        on_done=None,
        on_cancelled=None,
    ):
        return self._host.chat_page_feature.prepare_local_speech_model(
            model,
            on_status=on_status,
            on_progress=on_progress,
            on_done=on_done,
            on_cancelled=on_cancelled,
        )

    def cancel_local_speech_model(self):
        return self._host.chat_page_feature.cancel_local_speech_model()

    def delete_local_speech_model(self, model, *, on_done=None):
        return self._host.chat_page_feature.delete_local_speech_model(
            model, on_done=on_done)

    def set_follow_system(self, enabled):
        self._host.shell_feature.set_follow_system(enabled)

    def apply_theme(self, name):
        self._host.shell_feature.apply_theme(name)

    def apply_appearance(self, save=True):
        self._host.shell_feature.apply_appearance(save=save)

    def apply_font(self, family, save=True):
        self._host.shell_feature.apply_font(family, save=save)

    def set_completion_notifications(self, enabled):
        self._host.product_feature.set_completion_notifications(enabled)

    def set_input_notifications(self, enabled):
        self._host.product_feature.set_input_notifications(enabled)

    def set_notification_sound(self, enabled):
        self._host.product_feature.set_notification_sound(enabled)

    def send_test_notification(self):
        self._host.product_feature.send_test_notification()

    def set_notification_event(self, variant, enabled):
        self._host.product_feature.set_notification_event(variant, enabled)

    def set_notification_quiet_hours(self, values):
        self._host.product_feature.set_notification_quiet_hours(values)

    def ensure_app_tray(self):
        return self._host._ensure_app_tray()

    def hide_app_tray(self):
        tray = self._host.app_tray
        if tray is not None:
            tray.hide()

    def schedule_save(self, delay_ms=500):
        self._host.product_feature.schedule_save(delay_ms)

    def update_chat_status(self):
        self._host.product_feature.update_chat_status()

    def refresh_settings_visibility(self):
        self._host.product_feature.refresh_settings_visibility()

    def show_toast(self, text, *args, **kwargs):
        self._host.shell_feature.show_toast(text, *args, **kwargs)

    def save_data(self):
        self._host.product_feature.save_data()

    def render_chat_list(self, force=False):
        self._host.product_feature.render_chat_list(force=force)

    def render_dashboard_chats(self, force=False):
        self._host.product_feature.render_dashboard_chats(force=force)

    def render_sidebar_recent(self):
        self._host.recents_feature.render_sidebar_recent()

    def navigate(self, page):
        self._host.shell_feature.navigate(page)

    def refresh_connection_choices(self, select=None, save=True):
        self._host.workspace_feature.refresh_connection_choices(select=select, save=save)

    def purge_deleted_chats(self, chat_ids):
        """Drop runtime state that belongs to deleted conversations."""
        return self._host.history_feature.purge_deleted_chats(chat_ids)


class HostProductActions:
    """Cross-feature actions the Product coordinator invokes."""

    def __init__(self, host):
        self._host = host

    def navigate(self, page):
        self._host.shell_feature.navigate(page)

    def show_toast(self, text, *args, **kwargs):
        self._host.shell_feature.show_toast(text, *args, **kwargs)

    def copy_text(self, text, note='Copied to clipboard.'):
        self._host.shell_feature.copy_text(text, note)

    def copy_chat_markdown(self, chat_id):
        self._host.history_feature.copy_chat_markdown(chat_id)

    def load_chat(self, chat_id, *, position=None, force_bottom=False):
        self._host.chat_page_feature.load_chat(
            chat_id, position=position, force_bottom=force_bottom)

    def load_chat_at_bottom(self, chat_id):
        self._host.chat_page_feature.load_chat(chat_id, position="bottom")

    def reveal_message(self, chat_id, message_index):
        self._host.chat_page_feature.reveal_message(chat_id, message_index)

    def render_chat(self, force_bottom=False):
        self._host.chat_page_feature.render_chat(force_bottom=force_bottom)

    def render_sidebar_recent(self):
        self._host.recents_feature.render_sidebar_recent()

    def refresh_response_activity(self, request):
        self._host.chat_runtime_feature.refresh_response_activity(request)

    def refresh_project_choices(self, root):
        self._host.workspace_feature.refresh_project_choices(root)

    def refresh_attachment_chips(self, active=False):
        self._host.chat_page_feature.refresh_attachment_chips(active)

    def default_chat_model(self):
        return self._host.workspace_feature.default_chat_model()

    def preset_chat_model(self, connection_id, model, save=True):
        self._host.workspace_feature.preset_chat_model(connection_id, model, save=save)

    def remember_project_root(self, root):
        self._host.workspace_feature.remember_project_root(root)

    def select_model(self, connection_id, model):
        self._host.models_feature.select_model(connection_id, model)

    def detect_model_system(self, profile, model):
        self._host.agent_feature.detect_model_system(profile, model)

    def configure_model(self, profile, model):
        self._host.models_feature.configure_model(profile, model)

    def set_default_chat_model(self, profile_id, model, remember=True):
        self._host.workspace_feature.set_default_chat_model(
            profile_id, model, remember=remember)

    def edit_connection(self, profile):
        self._host.connections_feature.edit_connection(profile)

    def remove_connection(self, profile_id):
        self._host.connections_feature.remove_connection(profile_id)

    def test_connection(self, profile_id, quiet=False):
        self._host.connections_feature.test_connection(profile_id, quiet=quiet)

    def mark_connection_available(self, profile_id):
        self._host.connections_feature.mark_connection_available(profile_id)

    def select_settings_connection(self, profile_id):
        self._host.connections_feature.select_settings_connection(profile_id)

    def set_recent_pinned(self, chat_id, pinned):
        self._host.recents_feature.set_recent_pinned(chat_id, pinned)

    def remove_recent_chat(self, chat_id):
        self._host.recents_feature.remove_recent_chat(chat_id)

    def dismiss_dashboard_chat(self, chat_id):
        self._host.dashboard_feature.dismiss_dashboard_chat(chat_id)

    def delete_chats(self, ids):
        self._host.history_feature.delete_chats(ids)

    def rename_chat(self, chat_id):
        self._host.history_feature.rename_chat(chat_id)

    def export_chat(self, chat_id):
        self._host.history_feature.export_chat(chat_id)

    def duplicate_system_prompt(self, prompt_id):
        self._host.agent_feature.duplicate_system_prompt(prompt_id)

    def render_system_prompt_manager(self, prompt_id=None):
        self._host.agent_feature.render_system_prompt_manager(prompt_id)

    def page_container(self, widget=None):
        return self._host.shell_feature.page_container(widget)

    def view_attached_files(self, files):
        self._host.chat_page_feature.view_attached_files(files)

    def filter_chats(self, text):
        self._host.history_feature.filter_chats(text)

    def open_settings_tab(self, tab):
        self._host.shell_feature.open_settings_tab(tab)

    def models_page_visible(self):
        return self._host.models_feature.models_page_visible()

    def render_models(self, force=False):
        self._host.models_feature.render_models(force=force)

    def set_selected_connection(self, connection_id):
        self._host.workspace_feature.set_selected_connection(connection_id)

    def request_text(self, request, key='content'):
        return self._host.chat_runtime_feature.request_text(request, key)



class HostPageActions(HostProductActions):
    """Cross-feature actions the page features invoke."""

    def card_heading(self, icon_name, title):
        return self._host.shell_feature.card_heading(icon_name, title)

    def install_context_menu(self, widget, factory):
        self._host.product_feature.install_context_menu(widget, factory)

    def schedule_save(self, delay_ms=500):
        self._host.product_feature.schedule_save(delay_ms)

    def default_chat_model_changed(self, *args):
        self._host.workspace_feature.default_chat_model_changed(*args)

    def refresh_default_chat_models(self):
        self._host.workspace_feature.refresh_default_chat_models()

    def refresh_agent_model_system_choices(self, selected_key=None):
        self._host.agent_feature.refresh_agent_model_system_choices(selected_key)

    def model_system_key(self, connection_id, model):
        return self._host.workspace_feature.model_system_key(connection_id, model)

    def model_context_menu(self, profile_id, model):
        return self._host.product_feature.model_context_menu(profile_id, model)

    def sync_agent_to_model(self, connection_id, model):
        self._host.agent_feature.sync_agent_to_model(connection_id, model)

    def request_for_chat(self, chat_id):
        return self._host.workspace_feature.request_for_chat(chat_id)

    def new_chat(self):
        self._host.product_feature.new_chat()

    def refresh_connection_choices(self, select=None, save=True):
        self._host.workspace_feature.refresh_connection_choices(select=select, save=save)

    def set_model_picker_selection(self, connection_id, model):
        self._host.product_feature.set_model_picker_selection(connection_id, model)

    def model_selected(self, model):
        self._host.product_feature.model_selected(model)

    def update_models(self):
        self._host.product_feature.update_models()

    def refresh_settings_visibility(self):
        self._host.product_feature.refresh_settings_visibility()

    def blank_default_chat_model(self):
        self._host.workspace_feature.blank_default_chat_model()

    def connection_context_menu(self, profile_id):
        return self._host.product_feature.connection_context_menu(profile_id)

    def update_chat_status(self):
        self._host.product_feature.update_chat_status()

    def record_activity(self, kind, title, chat_id="", model="", variant=""):
        self._host.dashboard_feature.record_activity(
            kind, title, chat_id=chat_id, model=model, variant=variant)

    def chat_job_status(self, chat_id):
        return self._host.dashboard_feature.chat_job_status(chat_id)

    def history_scope_matches(self, chat):
        return self._host.product_feature.history_scope_matches(chat)

    def history_facets_active(self):
        return self._host.product_feature.history_facets_active()

    def estimate_chat_context(self, chat, fast=False):
        return self._host.workspace_feature.estimate_chat_context(chat, fast=fast)

    def chat_context(self, chat):
        return self._host.workspace_feature.chat_context(chat)

    def conversation_list_menu(self, widget, position, source=''):
        return self._host.product_feature.conversation_list_menu(widget, position, source)

    def forget_default_project(self, root=None):
        self._host.workspace_feature.forget_default_project(root)

    def forget_written_files_chat(self, chat_id):
        self._host.chat_runtime_feature.forget_written_files_chat(chat_id)

    def restore_default_project(self, root):
        self._host.workspace_feature.restore_default_project(root)

    def update_window_title(self):
        self._host.shell_feature.update_window_title()

    def sync_written_files_feed(self):
        self._host.chat_runtime_feature.sync_written_files_feed()

    def render_chat_list(self, force=False):
        self._host.product_feature.render_chat_list(force=force)

    def render_dashboard_chats(self, force=False):
        self._host.product_feature.render_dashboard_chats(force=force)

    def render_connection_cards(self, force=False):
        self._host.connections_feature.render_connection_cards(force=force)

    def agent_model_system_selected(self):
        self._host.agent_feature.agent_model_system_selected()

    def refresh_optimization_connections(self):
        self._host.models_feature.refresh_optimization_connections()

    def history_metadata(self, chat):
        return self._host.product_feature.history_metadata(chat)

    def dashboard_submit_prompt(self, chat_id, message, delivery):
        return self._host.chat_runtime_feature.dashboard_submit_prompt(chat_id, message, delivery)

    def active_chat(self):
        return self._host.workspace_feature.active_chat()

    def current_project_root(self):
        return self._host.workspace_feature.current_project_root()

    def open_inspector_for_chat(self, chat_id, tab='Activity', **kwargs):
        self._host.product_feature.inspector._open_inspector(tab=tab, chat_id=chat_id, **kwargs)

    def state_file_context_menu(self, position):
        return self._host.product_feature.state_file_context_menu(position)

    def system_prompt_context_menu(self, position):
        return self._host.product_feature.system_prompt_context_menu(position)

    def model_default_disabled(self, profile_id, model):
        return self._host.workspace_feature.model_default_disabled(profile_id, model)

    def model_detail_sections(self, info):
        return self._host.models_feature.model_detail_sections(info)

    def model_detail_text(self, value):
        return self._host.models_feature.model_detail_text(value)

    def save_data(self):
        self._host.product_feature.save_data()

    def open_file_viewer(self, path, *, event_id='', chat_id=None):
        return self._host.product_feature.open_file_viewer(
            path, event_id=event_id, chat_id=chat_id)

    def refresh_file_viewer(self, chat_id, paths=None):
        viewer = getattr(self._host.product_feature, "file_viewer", None)
        refresh = getattr(viewer, "refresh_open_tabs", None)
        if callable(refresh):
            refresh(chat_id, paths=paths)

    def open_inspector(self, tab='Activity', **kwargs):
        self._host.product_feature.inspector._open_inspector(tab, **kwargs)

    def open_current_chat(self):
        self._host.chat_page_feature.open_current_chat()

    def update_activity_indicator(self):
        self._host.dashboard_feature.update_activity_indicator()

    def mark_activity_read(self):
        self._host.dashboard_feature.mark_activity_read()

    def settings_profile(self):
        return self._host.product_feature.settings_profile()

    def update_jump_bottom_button(self):
        self._host.chat_page_feature.update_jump_bottom_button()

    def connections_page_visible(self):
        return self._host.connections_feature.connections_page_visible()

    def mark_recent_read(self, chat_id):
        self._host.recents_feature.mark_recent_read(chat_id)

    def refresh_diagnostics(self):
        self._host.product_feature.refresh_diagnostics()

    def capture_chat_scroll_anchor(self):
        return self._host.chat_page_feature.capture_chat_scroll_anchor()

    def schedule_scroll_to_bottom(self, force=False, restore_value=None,
                                  follow_output=None, anchor=None):
        self._host.chat_page_feature.schedule_scroll_to_bottom(
            force, restore_value, follow_output, anchor)

    def remove_project(self, root):
        self._host.history_feature.remove_project(root)

    def settings_tab_changed(self, index):
        self._host.settings_feature.settings_tab_changed(index)

    def set_generation_active(self, active=None):
        self._host.chat_runtime_feature.set_generation_active(active)

    def open_recent_chat(self, chat_id):
        self._host.chat_page_feature.open_recent_chat(chat_id)

    def clear_recents(self):
        self._host.recents_feature.clear_recents()

    def history_search_haystack(self, chat):
        return self._host.history_feature.history_search_haystack(chat)

    def recent_context_menu(self, chat_id, position):
        return self._host.recents_feature.recent_context_menu(chat_id, position)

    def recents_collapsed_changed(self, collapsed):
        self._host.recents_feature.recents_collapsed_changed(collapsed)

    def connection_selected(self, index):
        self._host.workspace_feature.connection_selected(index)

    def project_selected(self, index):
        self._host.workspace_feature.project_selected(index)

    def open_usage(self):
        self._host.usage_feature.open_usage()

    def make_dashboard_page(self):
        return self._host.dashboard_feature.make_dashboard_page()

    def make_prompts_page(self):
        return self._host.prompts_feature.make_prompts_page()

    def use_prompt(self, text, mode="insert"):
        """Open Chat and deliver a library prompt in the requested mode."""
        self._host.shell_feature.navigate("Chat")
        if mode == "new":
            self._host.chat_page_feature.start_prompt(text)
        elif mode == "send":
            self._host.chat_page_feature.submit_prompt(text)
        else:
            self._host.chat_page_feature.insert_prompt(text)

    def make_chats_page(self):
        return self._host.history_feature.make_chats_page()

    def make_settings_hub(self):
        return self._host.settings_feature.make_settings_hub()

    def make_chat_page(self):
        return self._host.chat_page_feature.make_chat_page()

    def check_chat_connection(self):
        self._host.dashboard_feature.check_chat_connection()

    def follow_current_session(self):
        self._host.product_feature.follow_current_session()

    def compact_chat(self):
        self._host.chat_runtime_feature.compact_chat()

    def choose_context_files(self):
        self._host.chat_page_feature.choose_context_files()

    def clear_context_files(self):
        self._host.chat_page_feature.clear_context_files()

    def record_diagnostic(self, *args):
        self._host.product_feature.record_diagnostic(*args)

    def context_action(self, *args, **kwargs):
        return self._host.product_feature.context_action(*args, **kwargs)

    def inspector_request_turns(self, chat_id):
        return self._host.product_feature.inspector._inspector_request_turns(chat_id)

    def inspector_preview_snapshot(self, chat_id=None):
        return self._host.product_feature.inspector._inspector_preview_snapshot(chat_id=chat_id)

    def inspector_request_context(self, chat_id, message_index=None):
        return self._host.product_feature.inspector._inspector_request_context(
            chat_id, message_index=message_index)

    def server_context_system_messages(self, snapshot):
        return self._host.product_feature.inspector._server_context_system_messages(snapshot)

    def redact(self, value):
        return self._host.product_feature.redact(value)

    def response_activity(self, request):
        return self._host.chat_runtime_feature.response_activity(request)

    def last_context_tokens(self, chat):
        return self._host.chat_runtime_feature.last_context_tokens(chat)

    def attach_current_session(self):
        self._host.product_feature.attach_current_session()

    def projected_tool(self, part, root):
        return self._host.product_feature.projected_tool(part, root)


class HostRuntimeActions(HostPageActions):
    """Chat-page actions the runtime mixins invoke."""

    def set_brain_activity(self, rate, active=None):
        """Feed aggregate output tokens/second and active-run presence."""
        shell = getattr(self._host, "shell_feature", None)
        setter = getattr(shell, "set_brain_activity", None)
        if callable(setter):
            setter(rate, active=active)

    def finish_brain_activity(self):
        """Play the brain mark's completion wave."""
        shell = getattr(self._host, "shell_feature", None)
        setter = getattr(shell, "finish_brain_activity", None)
        if callable(setter):
            setter()

    def error_brain_activity(self):
        """Play the brain mark's failure flash."""
        shell = getattr(self._host, "shell_feature", None)
        setter = getattr(shell, "error_brain_activity", None)
        if callable(setter):
            setter()

    def set_brain_state(self, state):
        """Compatibility bridge for terminal brain transitions."""
        normalized = str(state or "idle").strip().lower()
        if normalized == "done":
            self.finish_brain_activity()
        elif normalized == "error":
            self.error_brain_activity()

    def scroll_repaint_batch(self, widget):
        """Batch a synchronous widget mutation as one scroll repaint.

        Exposed here so the chat layer's stream flush can hold one repaint
        batch per view without importing the UI layer that owns the helper.
        """
        return scroll_repaint_batch(widget)

    def sync_turn_minimap(self):
        self._host.chat_page_feature.sync_turn_minimap()

    def note_turn_minimap_activity(self, request):
        self._host.chat_page_feature.note_turn_minimap_activity(request)

    def send_shortcut_label(self):
        return self._host.settings_feature.send_shortcut_label()

    def message_card(self, *args, **kwargs):
        return self._host.chat_page_feature.message_card(*args, **kwargs)

    def attention(self, request_id):
        card = self._host.live_views.get(request_id, "card")
        reveal = getattr(self._host.chat_page_feature, "reveal", None)
        if card is not None and reveal is not None:
            reveal.attention(card, request_id)

    def remember_thinking(self, enabled, save=True):
        self._host.settings_feature.remember_thinking(enabled, save=save)

    def allowed_tools_for_project(self, root):
        return self._host.workspace_feature.allowed_tools_for_project(root)

    def normalize_project_root(self, root):
        return self._host.workspace_feature.normalize_project_root(root)

    def add_approval_rule(self, project, tool):
        self._host.agent_feature.add_approval_rule(project, tool)

"""View-bound mirror actions."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from PySide6.QtWidgets import (
    QFileDialog,
)

from skynet.ui.chat.adapters import (
    HostChatPageActions,
)


class MirrorChatPageActions(HostChatPageActions):
    """View-bound actions: never mutate main's shell/selection or target main."""

    @property
    def host(self):
        return self._host

    def navigate(self, _page):
        self._host.focus()

    def update_window_title(self):
        self._host.mirror_window.refresh_header()

    def open_mirror(self):
        self._host.focus()

    def mirror_state(self, _chat_id=None):
        return (False, False)

    def toggle_mirror(self, _chat_id=None):
        return False

    def sync_subagent_overlay(self):
        self._host.sync_subagent_overlay()

    def sync_written_files_feed(self):
        self._host.sync_written_files_feed()

    def inspector_chat_changed(self):
        callback = getattr(
            getattr(self._host.product_feature, "inspector", None),
            "inspector_chat_changed", None)
        if callable(callback):
            callback()

    def default_chat_model(self):
        connection_id, model = self._host.chat_context(
            self._host.active_chat() or {})
        if connection_id or model:
            return connection_id, model
        return self._host._window.workspace_feature.default_chat_model()

    def refresh_connection_choices(self, select=None, save=True):
        self._host.refresh_controls()

    def preset_chat_model(self, connection_id, model, save=True):
        self._host.refresh_controls()

    def set_selected_connection(self, connection_id):
        self._host.refresh_controls()

    def set_model_picker_selection(self, connection_id, model):
        self._host.refresh_controls()

    def sync_agent_to_model(self, connection_id, model):
        return None

    def connection_selected(self, _index):
        host = self._host
        connection_id = host.shell_feature.connection_combo.currentData()
        if not connection_id:
            return
        profile = next(
            (item for item in host.connections
             if item.get("id") == connection_id), None)
        model = (profile.get("selected_model")
                 or profile.get("default_model")
                 or profile.get("chat_default_model") or "") if profile else ""
        if model:
            host.chat_runtime_feature.set_chat_model(
                host.chat_id, str(connection_id), str(model))

    def model_selected(self, model):
        host = self._host
        combo = host.shell_feature.model_combo
        entry = combo.currentData()
        chat = host.active_chat() or {}
        connection_id = (
            entry.get("connection_id") if isinstance(entry, dict)
            else chat.get("connection_id", ""))
        model = str(model or "").strip()
        if not model:
            return
        if isinstance(entry, dict):
            choice = {"connection_id": entry.get("connection_id"),
                      "model": model}
            recent = [choice] + [
                item for item in host.settings.get("recent_model_choices", [])
                if item != choice]
            host.settings["recent_model_choices"] = recent[:8]
            combo.recent_choices = recent[:8]
        if connection_id:
            host.chat_runtime_feature.set_chat_model(
                host.chat_id, str(connection_id), model)

    def project_selected(self, index):
        host = self._host
        combo = host.shell_feature.project_combo
        if index < 0:
            return
        root = combo.itemData(index)
        if root == "__choose_project__":
            start = host.current_project_root() or str(Path.home())
            root = QFileDialog.getExistingDirectory(
                host.mirror_window, "Choose project root", start)
            if not root:
                host.refresh_controls()
                return
        host.chat_runtime_feature.set_chat_project(host.chat_id, str(root or ""))

    def remove_project(self, root):
        window = self._host._window
        handler = getattr(window.workspace_feature, "remove_project", None)
        if callable(handler):
            handler(root)
        self._host.refresh_controls()

    def send_message(self, *args, **kwargs):
        host = self._host
        page = host.chat_page_feature
        speech = getattr(page, "speech", None)
        if speech is not None:
            speech.stop(final=False)
        text = page.composer.toPlainText()
        files = deepcopy(host.context_drafts.get(host.chat_id, []))
        options = {"thinking": page.thinking_check.isChecked()}
        return host.chat_runtime_feature.send_prompt_for_chat(
            host.chat_id, text, attachments=files, send_options=options,
            delivery="steer", source_view=host)

    def queue_composer_message(self):
        host = self._host
        page = host.chat_page_feature
        speech = getattr(page, "speech", None)
        if speech is not None:
            speech.stop(final=False)
        text = page.composer.toPlainText()
        files = deepcopy(host.context_drafts.get(host.chat_id, []))
        options = {"thinking": page.thinking_check.isChecked()}
        return host.chat_runtime_feature.send_prompt_for_chat(
            host.chat_id, text, attachments=files, send_options=options,
            delivery="queue", source_view=host)

    def stop_generation(self):
        return self._host.chat_runtime_feature.stop_chat(self._host.chat_id)

    def compact_chat(self):
        return self._host.chat_runtime_feature.compact_chat_for_chat(
            self._host.chat_id)

    def send_shortcut_label(self):
        return self._host._window.settings_feature.send_shortcut_label()

    def open_inspector(self, tab="Activity", **kwargs):
        kwargs.setdefault("chat_id", self._host.chat_id)
        return self._host.product_feature.open_inspector(tab, **kwargs)

    def open_inspector_for_chat(self, chat_id, tab="Activity", **kwargs):
        return self._host.product_feature.open_inspector(
            tab=tab, chat_id=chat_id, **kwargs)

    def toggle_inspector(self):
        inspector = getattr(self._host.product_feature, "inspector", None)
        window = getattr(inspector, "window", None)
        if (window is not None and window.isVisible()
                and not window.isMinimized()):
            window.hide()
            return
        last_tab = getattr(inspector, "_last_tab", None)
        tab = last_tab() if callable(last_tab) else "Activity"
        return self._host.product_feature.open_inspector(
            tab=tab, chat_id=self._host.chat_id)

    def open_settings_tab(self, tab):
        window = self._host._window
        window.shell_feature.open_settings_tab(tab)
        window.raise_()
        window.activateWindow()

    def follow_current_session(self):
        handler = getattr(
            self._host.product_feature, "follow_current_session", None)
        if callable(handler):
            try:
                handler(chat_id=self._host.chat_id)
            except TypeError:
                handler()

    def open_chat_file_change(self, path):
        return self._host.product_feature.open_file_viewer(
            path, chat_id=self._host.chat_id)

    def view_chat_file_change(self, path, event_id=""):
        return self._host.product_feature.open_file_viewer(
            path, event_id=event_id, chat_id=self._host.chat_id)

    def remember_written_files_expansion(self, expanded):
        preferences = self._host.settings.get("written_files_panels")
        if not isinstance(preferences, dict):
            preferences = {}
            self._host.settings["written_files_panels"] = preferences
        preferences[self._host.chat_id] = bool(expanded)
        self._host.save()

    def interrupt_subagent(self, session_id):
        return self._host.chat_runtime_feature.interrupt_subagent(session_id)

    def capture_form_drafts(self):
        host = self._host
        for request_id, request in host.requests.items():
            forms = request.get("forms")
            if not isinstance(forms, dict) or not forms:
                continue
            cards = host.live_views.get(request_id, "form_cards", {})
            for form_id, card in cards.items():
                form = forms.get(form_id)
                if not isinstance(form, dict):
                    continue
                try:
                    draft = {
                        field["key"]: card._value(field)
                        for field, _, _ in card.rows
                    }
                except (RuntimeError, AttributeError):
                    continue
                form["_draft"] = draft
        return True

    def refresh_visible_dirty_frames(self):
        self._host.mirror_window.refresh_visible_frames()

    def request_text(self, request, key="content"):
        return self._host.chat_runtime_feature.request_text(request, key)

    def set_generation_active(self, active=None):
        self._host.update_generation_controls()

    def copy_text(self, text, note="Copied to clipboard."):
        self._host.shell_feature.copy_text(text, note)

    def copy_chat_markdown(self, chat_id):
        return self._host.history_feature.copy_chat_markdown(chat_id)

    def retry_response(self, chat_id, message_index):
        return self._host.chat_runtime_feature.retry_response(chat_id, message_index)

    def clear_context_files(self):
        return self._host.chat_page_feature.clear_context_files()

"""Per-mirror host adapter over shared services."""

from __future__ import annotations

from PySide6.QtGui import QGuiApplication

from skynet.chat import build_generation_view
from skynet.platform.constants import (
    SIDE_RAIL_INSET,
    SUBAGENT_RAIL_WIDTH,
    TURN_MINIMAP_GUTTER,
    TURN_MINIMAP_LEFT,
    TURN_MINIMAP_WIDTH,
    WRITTEN_FILES_OVERLAY_WIDTH,
    WRITTEN_FILES_RAIL_WIDTH,
)
from skynet.tools import WrittenFilesModel
from skynet.ui.chat.mirror_adapters import MirrorShellAdapter, _chat_record
from skynet.ui.chat.mirror_controls import refresh_mirror_controls
from skynet.ui.shared.live_views import LiveViewRegistry

# Widest the centered transcript column grows; side rails measure against it.
READING_COLUMN_WIDTH = 800


class MirrorHost:
    """Per-Mirror adapter over shared services with view-local presentation."""

    is_mirror = True

    def __init__(self, window, chat_id, mirror_window):
        self._window = window
        self.chat_id = str(chat_id)
        self.mirror_window = mirror_window
        self.is_mirror = True
        self.chat_page_feature = None
        self.live_views = LiveViewRegistry()
        self.drafts = {}
        self.context_drafts = {}
        self.event_expansion = {}
        self.written_files_model = None
        self._pending_project_root = ""
        self._saved_prompts_popup = None
        self._saved_prompts_scroll = None
        self._saved_prompts_body = None
        self._saved_prompt_entry = None
        self.shell_feature = MirrorShellAdapter(self)
        self.mirror_binding = None
        self.model_combo_signature = None
        self.project_choices_signature = None

    @property
    def window(self):
        return self._window

    @property
    def active_chat_id(self):
        return self.chat_id

    @active_chat_id.setter
    def active_chat_id(self, _value):
        # A Mirror never switches conversations; writes to the selection are
        # local no-ops from inherited main-page paths.
        return

    @property
    def chat_workspace_opened(self):
        return True

    @property
    def chats(self):
        return self._window.chats

    @property
    def connections(self):
        return self._window.connections

    @property
    def requests(self):
        return self._window.requests

    @property
    def workers(self):
        return self._window.workers

    @property
    def queue(self):
        return self._window.queue

    @property
    def recents(self):
        return self._window.recents

    @property
    def settings(self):
        return self._window.settings

    @property
    def settings_service(self):
        return self._window.settings_service

    @property
    def settings_feature(self):
        return self._window.settings_feature

    @property
    def motion(self):
        return getattr(self._window, "motion", None)

    @property
    def pool(self):
        return self._window.pool

    @property
    def closing(self):
        return getattr(self._window, "closing", False)

    @property
    def session_chat_ids(self):
        return self._window.session_chat_ids

    @property
    def chat_runtime_feature(self):
        return self._window.chat_runtime_feature

    @property
    def product_feature(self):
        return self._window.product_feature

    @property
    def agent_feature(self):
        return self._window.agent_feature

    @property
    def history_feature(self):
        return self._window.history_feature

    @property
    def dashboard_feature(self):
        return self._window.dashboard_feature

    @property
    def workspace_feature(self):
        return self._window.workspace_feature

    @property
    def subagent_follows(self):
        return getattr(self._window, "subagent_follows", {})

    @property
    def subagent_followers(self):
        return getattr(self._window, "subagent_followers", {})

    @property
    def opencode_compactions(self):
        return getattr(self._window, "opencode_compactions", {})

    @property
    def conversations(self):
        return self._window.conversations

    @property
    def session_registry(self):
        return getattr(self._window, "session_registry", None)

    @property
    def mirror_controller(self):
        return getattr(self._window, "mirror_controller", None)

    @property
    def recents_feature(self):
        return getattr(self._window, "recents_feature", None)

    @property
    def chat_scroll(self):
        page = self.chat_page_feature
        return getattr(page, "chat_scroll", None)

    @property
    def composer(self):
        page = self.chat_page_feature
        return getattr(page, "composer", None)

    @property
    def jump_bottom_button(self):
        page = self.chat_page_feature
        return getattr(page, "jump_bottom_button", None)

    @property
    def queue_panel(self):
        page = self.chat_page_feature
        return getattr(page, "queue_panel", None)

    @property
    def turn_minimap(self):
        page = self.chat_page_feature
        return getattr(page, "turn_minimap", None)

    @property
    def pending_project_root(self):
        chat = self.active_chat()
        if chat and chat.get("project_root"):
            return chat.get("project_root", "")
        return self._pending_project_root

    @pending_project_root.setter
    def pending_project_root(self, value):
        self._pending_project_root = str(value or "")

    @property
    def saved_prompts_popup(self):
        return self._saved_prompts_popup

    @saved_prompts_popup.setter
    def saved_prompts_popup(self, value):
        self._saved_prompts_popup = value

    @property
    def saved_prompts_scroll(self):
        return self._saved_prompts_scroll

    @saved_prompts_scroll.setter
    def saved_prompts_scroll(self, value):
        self._saved_prompts_scroll = value

    @property
    def saved_prompts_body(self):
        return self._saved_prompts_body

    @saved_prompts_body.setter
    def saved_prompts_body(self, value):
        self._saved_prompts_body = value

    @property
    def saved_prompt_entry(self):
        return self._saved_prompt_entry

    @saved_prompt_entry.setter
    def saved_prompt_entry(self, value):
        self._saved_prompt_entry = value

    def active_chat(self):
        return _chat_record(self, self.chat_id)

    def request_for_chat(self, chat_id):
        return self._window.workspace_feature.request_for_chat(chat_id)

    def chat_context(self, chat):
        return self._window.workspace_feature.chat_context(chat)

    def selected_profile(self):
        chat = self.active_chat()
        if chat:
            connection_id, _model = self._window.workspace_feature.chat_context(chat)
            profile = next(
                (item for item in self.connections
                 if item.get("id") == connection_id), None)
            if profile is not None:
                return profile
        return self._window.workspace_feature.selected_profile()

    def current_project_root(self):
        chat = self.active_chat()
        if chat and chat.get("project_root"):
            return chat.get("project_root", "")
        return self._window.settings.get("default_project_root", "")

    def save(self):
        save = getattr(self._window.product_feature, "save", None)
        if callable(save):
            save()

    def show_toast(self, text, *args, **kwargs):
        self.mirror_window.show_toast(text, *args, **kwargs)

    def font(self):
        return self.mirror_window.font()

    def screen(self):
        return self.mirror_window.screen() or (
            QGuiApplication.primaryScreen()
            if QGuiApplication.instance() is not None else None)

    def focus(self):
        self.mirror_window.showNormal()
        self.mirror_window.raise_()
        self.mirror_window.activateWindow()

    def on_prompt_submitted(self, context_key):
        page = self.chat_page_feature
        key = context_key if context_key is not None else self.chat_id
        if page is not None:
            speech = getattr(page, "speech", None)
            if speech is not None:
                speech.stop(final=False)
            composer = getattr(page, "composer", None)
            if composer is not None:
                composer.blockSignals(True)
                try:
                    composer.clear()
                finally:
                    composer.blockSignals(False)
            try:
                page._refresh_attachment_chips(
                    active=bool(self.request_for_chat(self.chat_id)[0]))
                page._update_composer_meta()
            except (AttributeError, RuntimeError):
                pass
        self.drafts[key] = ""
        self.context_drafts.pop(key, None)

    def sync_subagent_overlay(self):
        page = self.chat_page_feature
        overlay = getattr(page, "subagent_overlay", None) if page is not None else None
        if overlay is None:
            return
        overlay.clear()
        chat = self.active_chat() or {}
        states = {}
        sources = [chat.get("subagents") or {}]
        _rid, request = self.request_for_chat(self.chat_id)
        sources.append((request or {}).get("subagents") or {})
        sources.append((self.subagent_follows or {}).get(self.chat_id) or {})
        for source in sources:
            if not isinstance(source, dict):
                continue
            for session_id, state in source.items():
                if isinstance(session_id, str) and isinstance(state, dict):
                    states[session_id] = state
        for state in states.values():
            overlay.upsert_child(state)
        self.resize_subagent_overlay()

    def _rail_minimap_width(self):
        if not self.settings.get("chat_show_turn_minimap", True):
            return 0
        page = self.chat_page_feature
        navigator = getattr(page, "turn_minimap", None)
        enabled = getattr(navigator, "surface_enabled", None)
        if callable(enabled) and not enabled():
            return 0
        reserved = getattr(navigator, "reserved_width", None)
        if callable(reserved):
            return reserved()
        return TURN_MINIMAP_LEFT + TURN_MINIMAP_WIDTH + TURN_MINIMAP_GUTTER

    def _rail_has_room(self, side):
        page = self.chat_page_feature
        area = getattr(page, "chat_area", None)
        width = area.width() if area is not None else self.mirror_window.width()
        minimap = self._rail_minimap_width() or TURN_MINIMAP_GUTTER
        scroll_area = getattr(page, "chat_scroll", None)
        scroll_bar = getattr(scroll_area, "verticalScrollBar", None)
        try:
            scrollbar = scroll_bar().width() if callable(scroll_bar) else 0
        except RuntimeError:
            scrollbar = 0
        right_side = minimap + side + SIDE_RAIL_INSET + scrollbar
        return width >= READING_COLUMN_WIDTH + 2 * right_side

    def _written_files_has_room(self):
        page = self.chat_page_feature
        overlay = getattr(page, "subagent_overlay", None)
        overlay_open = bool(
            overlay is not None and overlay.isVisible()
            and getattr(overlay, "stack_header", None) is not None
            and overlay.stack_header.isVisible())
        side = (WRITTEN_FILES_OVERLAY_WIDTH if overlay_open
                else WRITTEN_FILES_RAIL_WIDTH)
        return self._rail_has_room(side)

    def resize_subagent_overlay(self):
        page = self.chat_page_feature
        overlay = getattr(page, "subagent_overlay", None)
        if overlay is None:
            return
        overlay.set_rail_room(self._rail_has_room(SUBAGENT_RAIL_WIDTH))
        overlay.reposition()

    def resize_written_files_panel(self):
        page = self.chat_page_feature
        panel = getattr(page, "written_files_panel", None)
        if panel is None:
            return
        model = self.written_files_model
        if model is not None and model.chat_id == self.chat_id:
            preferences = self.settings.get("written_files_panels")
            preferences = preferences if isinstance(preferences, dict) else {}
            if self.chat_id not in preferences:
                panel.set_expanded(
                    bool(model.entries())
                    and self._written_files_has_room()
                    and not self.settings.get(
                        "chat_written_files_start_collapsed", False))
        panel.reposition()

    def sync_written_files_feed(self):
        page = self.chat_page_feature
        panel = getattr(page, "written_files_panel", None) if page is not None else None
        if panel is None:
            return
        chat = self.active_chat()
        if chat is None:
            panel.set_entries([])
            panel.set_expanded(False)
            panel.hide()
            return
        _rid, request = self.request_for_chat(self.chat_id)
        if request is not None and request.get("chat_id") != chat.get("id"):
            request = None
        model = WrittenFilesModel()
        model.reset(chat, request)
        self.written_files_model = model
        entries = model.entries()
        panel.set_entries(entries)
        preferences = self.settings.get("written_files_panels")
        preferences = preferences if isinstance(preferences, dict) else {}
        choice = preferences.get(self.chat_id)
        if choice is True:
            expanded = True
        elif choice is False:
            expanded = False
        else:
            expanded = bool(entries) and self._written_files_has_room() \
                and not self.settings.get("chat_written_files_start_collapsed", False)
        panel.set_entries(entries)
        if not self.settings.get("chat_show_written_files", True):
            panel.set_expanded(False)
            panel.hide()
            return
        panel.set_expanded(expanded)
        panel.reposition()

    def refresh_response_activity(self, request, request_id=None):
        """Refresh the activity indicator for a running turn in this view."""
        page = self.chat_page_feature
        if page is None or request is None:
            return
        runtime = self.chat_runtime_feature
        activity = getattr(page, "chat_activity", None)
        if activity is not None:
            try:
                started = request.get("started_at")
                if (isinstance(started, (int, float))
                        and not isinstance(started, bool)):
                    activity.started = started
                activity.setText(runtime._response_activity(request))
                activity.show()
            except (AttributeError, RuntimeError):
                pass
        tracker = (self.live_views.get(request_id, "context_tracker")
                   if request_id else None)
        if tracker is not None:
            try:
                runtime._apply_context_tracker(
                    tracker, runtime._context_usage_values(request))
            except (AttributeError, RuntimeError):
                pass

    def update_generation_controls(self):
        page = self.chat_page_feature
        if page is None:
            return
        chat = self.active_chat()
        _rid, request = self.request_for_chat(self.chat_id)
        try:
            runtime = self.chat_runtime_feature
            view = build_generation_view(
                request,
                chat=chat,
                queue_has=bool(self.queue.has(self.chat_id)),
                profile=self.selected_profile(),
                shortcut=self._window.settings_feature.send_shortcut_label(),
                request_count=len(self.requests),
                request_models=(
                    item.get("model", "model")
                    for item in self.requests.values()),
                activity_text=(
                    runtime._response_activity(request)
                    if request is not None else ""),
                activity_started=(
                    request.get("started_at")
                    if request is not None else None),
            )
        except Exception:  # noqa: BLE001 - mirror controls are best-effort
            return
        page.send_button.setVisible(True)
        page.send_button.set_busy(view.active)
        page.send_button.setAccessibleName(view.send_accessible_name)
        page.send_button.setToolTip(view.send_tooltip)
        page.composer.queue_shortcut_enabled = view.queue_shortcut_enabled
        queue_button = getattr(page, "queue_composer_button", None)
        if queue_button is not None:
            queue_button.setVisible(
                bool(view.queue_button_visible
                     and page.composer.toPlainText().strip()))
        page.stop_button.setVisible(view.stop_visible)
        page.stop_button.setEnabled(view.stop_enabled)
        page.stop_button.setText(view.stop_label)
        page.stop_button.setToolTip(view.stop_tooltip)
        page.stop_button.setAccessibleName(view.stop_accessible_name)
        page.composer.setEnabled(view.composer_enabled)
        page.composer.setPlaceholderText(view.composer_placeholder)
        self.shell_feature.connection_combo.setEnabled(view.controls_enabled)
        self.shell_feature.model_combo.setEnabled(view.controls_enabled)
        self.shell_feature.project_combo.setEnabled(view.controls_enabled)
        page.thinking_check.setEnabled(view.controls_enabled)
        page.compact_button.setEnabled(view.compact_enabled)
        page.compact_button.setText(view.compact_text)
        page.compact_button.setVisible(view.compact_enabled or view.compacting)
        page.compact_status.setText(view.compact_status_text)
        page.compact_status.setVisible(view.compact_status_visible)
        activity = getattr(page, "chat_activity", None)
        if activity is not None:
            if view.activity_visible:
                if view.activity_started is not None:
                    activity.started = view.activity_started
                activity.setText(view.activity_text)
                activity.show()
            else:
                activity.hide()

    def reset_control_signatures(self) -> None:
        self.model_combo_signature = None
        self.project_choices_signature = None

    def refresh_controls(self):
        """Populate the view's actual chat controls exactly like main."""
        refresh_mirror_controls(self)

    def refresh_header(self):
        self.mirror_window.refresh_header()
        self.refresh_controls()

    def update_mirror_glyph(self):
        self.mirror_window.controller.refresh_glyph()

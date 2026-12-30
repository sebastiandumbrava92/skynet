"""Mirror view adapters and shared mirror helpers."""

from __future__ import annotations

from copy import deepcopy

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
)

from skynet.ui.chat.adapters import (
    HostComposerSurface,
    HostConversationSearchSurface,
    HostMessageViewSurface,
)
from skynet.ui.shared.widgets.model_picker import ModelPicker
from skynet.ui.shared.widgets.selectors import (
    ProjectHistoryActions,
)
from skynet.ui.shared.widgets.workspace import ChatSelector


def _chat_record(host, chat_id):
    return next(
        (chat for chat in host.chats
         if isinstance(chat, dict) and str(chat.get("id")) == str(chat_id)),
        None,
    )


class MirrorShellAdapter:
    """Compact view chrome exposing the small shell surface chat views use."""

    def __init__(self, host):
        self.host = host
        self.current_page = "Chat"
        self._actions = None
        self.connection_combo = ChatSelector()
        self.connection_combo.setPlaceholderText("Select connection")
        self.connection_combo.setAccessibleName("Chat connection")
        self.connection_combo.setMinimumWidth(140)
        self.connection_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.connection_combo.setToolTip("Select a saved endpoint profile")
        self.connection_combo.hide()
        self.model_combo = ModelPicker()
        self.model_combo.setMinimumWidth(180)
        self.model_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.model_combo.setPlaceholderText("Select model")
        self.model_combo.setAccessibleName("Chat model")
        self.model_combo.setToolTip("Search models across all connections")
        self.project_combo = ChatSelector()
        self._project_selector_history_actions = ProjectHistoryActions(
            self.project_combo.view(), self._remove_project,
            combo=self.project_combo)
        self.project_combo.setMinimumWidth(150)
        self.project_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.project_combo.setToolTip(
            "Choose a local project root for this conversation")
        self.page_title = QLabel()
        self.page_title.hide()

    def bind_actions(self, actions):
        if self._actions is not None:
            return
        self._actions = actions
        self.connection_combo.currentIndexChanged.connect(
            actions.connection_selected)
        self.model_combo.currentIndexChanged.connect(
            lambda _index: actions.model_selected(
                self.model_combo.currentText()))
        self.project_combo.currentIndexChanged.connect(actions.project_selected)

    def _remove_project(self, root):
        actions = self._actions
        handler = getattr(actions, "remove_project", None)
        if callable(handler):
            handler(root)

    def navigate(self, _page):
        self.host.focus()

    def update_window_title(self):
        self.host.mirror_window.refresh_header()

    def show_toast(self, text, *args, **kwargs):
        timeout = int(kwargs.get("timeout", args[0] if args else 5000) or 5000)
        self.host.mirror_window.show_toast(text, timeout=timeout)

    def copy_text(self, text, _note="Copied to clipboard."):
        app = QGuiApplication.instance()
        if app is not None:
            app.clipboard().setText(str(text or ""))
        self.host.mirror_window.show_toast("Copied to clipboard.", timeout=1800)

    def open_settings_tab(self, tab):
        window = self.host._window
        shell = getattr(window, "shell_feature", None)
        if shell is not None:
            shell.open_settings_tab(tab)
            window.raise_()
            window.activateWindow()

    def refresh_visible_dirty_frames(self):
        self.host.mirror_window.refresh_visible_frames()


class MirrorConversationSearchSurface(HostConversationSearchSurface):
    @property
    def qt_context(self):
        return self._host.mirror_window


class MirrorMessageViewSurface(HostMessageViewSurface):
    def open_chat(self, chat_id):
        window = getattr(self._host, "_window", None)
        opener = getattr(getattr(window, "chat_page_feature", None),
                         "open_recent_chat", None)
        if callable(opener):
            opener(chat_id)
            return True
        return False

    def refresh_response_activity(self, request):
        runtime = self._host.chat_runtime_feature
        request_id = getattr(request, "request_id", None)
        tracker = self._host.live_views.get(request_id, "context_tracker")
        if tracker is None:
            return
        try:
            values = runtime._context_usage_values(request)
            runtime._apply_context_tracker(tracker, values)
        except (RuntimeError, AttributeError):
            pass

    def follow_current_session(self):
        product = self._host.product_feature
        handler = getattr(product, "follow_current_session", None)
        if callable(handler):
            handler(chat_id=self._host.chat_id)

    def focus_form(self, request_id):
        cards = self._host.live_views.get(request_id, "form_cards", {})
        card = next(iter(cards.values()), None)
        if card is None:
            self._host.show_toast("The answer form is no longer available.", timeout=5000)
            return False
        try:
            self._host.chat_page_feature.chat_scroll.ensureWidgetVisible(card, 0, 20)
            card.focus_first()
            return True
        except RuntimeError:
            self._host.show_toast("The answer form is no longer available.", timeout=5000)
            return False


class MirrorComposerSurface(HostComposerSurface):
    @property
    def widget(self):
        # Popups and dialogs need a real QWidget parent; MirrorHost is a plain
        # adapter object.
        return self._host.mirror_window

    def new_chat(self):
        return None

    def update_chat_status(self):
        host = self._host
        host.update_generation_controls()
        page = host.chat_page_feature
        if page is None:
            return
        active = bool(host.request_for_chat(host.chat_id)[0])
        try:
            page.refresh_attachment_chips(active=active)
            page._update_composer_meta()
            count = len(host.context_drafts.get(host.chat_id, []))
            page.context_button.setAccessibleName(
                f"Attach files ({count} attached)" if count else "Attach files")
            page.context_button.setToolTip(
                "Attach text files to your next message")
        except (AttributeError, RuntimeError):
            pass

    def stop_generation(self):
        self._host.chat_runtime_feature.stop_chat(self._host.chat_id)

    def stop_dictation(self):
        speech = getattr(self._host.chat_page_feature, "speech", None)
        if speech is not None:
            speech.stop(final=False)

    def send_message(self):
        self.stop_dictation()
        self._host.actions.send_message()

    def dashboard_submit_prompt(self, chat_id, text, delivery):
        host = self._host
        self.stop_dictation()
        files = deepcopy(host.context_drafts.get(chat_id, []))
        return bool(host.chat_runtime_feature.send_prompt_for_chat(
            chat_id, text, attachments=files,
            send_options={"thinking": host.chat_page_feature.thinking_check.isChecked()},
            delivery=delivery, source_view=host))

    def attachment_context_menu(self, value, chat_id):
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self._host.mirror_window)
        product = self._host.product_feature

        def copy_path():
            self._host.shell_feature.copy_text(value.get("path", ""))

        def copy_contents():
            self._host.shell_feature.copy_text(value.get("content", ""))

        def remove():
            host = self._host
            host.context_drafts[chat_id] = [
                item for item in host.context_drafts.get(chat_id, [])
                if item.get("path") != value.get("path")]
            page = host.chat_page_feature
            try:
                page._refresh_attachment_chips(
                    active=bool(host.request_for_chat(chat_id)[0]))
                page._update_composer_meta()
            except (AttributeError, RuntimeError):
                pass

        menu.addAction("Preview attachment", lambda: product.actions.view_attached_files([value]))
        menu.addAction("Copy file path", copy_path)
        menu.addAction("Copy file contents", copy_contents)
        menu.addSeparator()
        menu.addAction("Remove attachment", remove)
        return menu

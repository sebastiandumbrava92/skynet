"""Shared adapters that expose small slices of `SkynetWindow`.

Features consume the protocols from `domain.contracts`; these adapters are the
only place that reaches into the concrete window for generic app services.
"""

from __future__ import annotations


class HostPersistence:
    def __init__(self, host):
        self._host = host

    def save(self):
        product = getattr(self._host, "product_feature", None)
        if product is not None:
            product.save()
        else:
            self._host.workspace_feature.save()


class HostGenerationSurface:
    """Adapt generation cleanup and card updates to the composed UI."""

    def __init__(self, host):
        self._host = host

    def active_chat_id(self):
        return getattr(self._host, "active_chat_id", None)

    def closing(self):
        return self._host.closing

    def dismiss_prompts(self, request_id):
        toast = getattr(self._host, "toast", None)
        if toast is None:
            return
        for key in ("approval_request_id", "form_request_id"):
            if getattr(toast, key, None) == request_id:
                toast.hide()
                setattr(toast, key, None)

    def dismiss_notifications(self, request_id):
        notifier = getattr(self._host, "notifier", None)
        close = getattr(notifier, "close_for_request", None)
        if callable(close):
            close(request_id)

    def discard_stream(self, request_id):
        # Streaming replaces the set after a flush; resolve the current one.
        self._host.dirty_stream_ids.discard(request_id)

    def release_request(self, request_id):
        views = getattr(self._host, "live_views", None)
        card = views.get(request_id, "card") if views is not None else None
        motion = getattr(self._host, "motion", None)
        release_prefix = getattr(motion, "release_prefix", None)
        if callable(release_prefix):
            release_prefix(f"thinking:{request_id}:")
        settle = getattr(motion, "settle", None)
        if card is not None and callable(settle):
            settle(card, request_id)
        else:
            release = getattr(motion, "release", None)
            if callable(release):
                release(request_id)
        if views is not None:
            views.pop(request_id)

    def sync_written_files(self):
        self._host.chat_runtime_feature.sync_written_files_feed()

    def finalize_card(self, request_id, chat, message):
        return self._host.chat_runtime_feature.finalize_live_card(request_id, chat, message)

    def replace_card(self, request_id, chat, message):
        return self._host.chat_runtime_feature.replace_live_card(request_id, chat, message)

    def finish_view(self, request_id, chat, message, queued_after_assistant):
        runtime = self._host.chat_runtime_feature
        if self._host.active_chat_id == chat["id"]:
            replaced = False
            if not queued_after_assistant:
                replaced = runtime.finalize_live_card(request_id, chat, message)
                if not replaced:
                    replaced = runtime.replace_live_card(request_id, chat, message)
            if not replaced:
                runtime.render_chat()
        runtime._notify_views_turn_finished(
            chat.get("id"), request_id, chat, message,
            queued_after_assistant=queued_after_assistant)

    def render_chat(self):
        self._host.chat_page_feature.render_chat()

    def inspector_changed(self):
        self._host.product_feature.inspector_activity_changed()


class HostToastSink:
    def __init__(self, host):
        self._host = host

    def show(self, text, *, action_text="", callback=None, timeout=5000):
        show = getattr(self._host.shell_feature, "_show_toast", None)
        if callable(show):
            show(text, action_text, callback, timeout=timeout)
            return
        status = getattr(self._host, "statusBar", None)
        if callable(status):
            status().showMessage(text, timeout)


class HostStatusSink:
    def __init__(self, host):
        self._host = host

    def show(self, text, timeout=5000):
        status = getattr(self._host, "statusBar", None)
        if callable(status):
            status().showMessage(text, timeout)


class HostPageState:
    def __init__(self, host):
        self._host = host

    def current_page(self):
        return getattr(self._host.shell_feature, "current_page", "")

    def active_chat_id(self):
        return getattr(self._host, "active_chat_id", "")


class HostAgentStatus:
    def __init__(self, host):
        self._host = host

    def job_status(self, chat_id):
        status = getattr(self._host.dashboard_feature, "_chat_job_status", None)
        return status(chat_id) if callable(status) else ""

    def request(self, chat_id):
        lookup = getattr(self._host.workspace_feature, "_request_for_chat", None)
        return lookup(chat_id) if callable(lookup) else (None, None)


class HostConversationMenu:
    def __init__(self, host):
        self._host = host

    def menu(self, chat_id, source):
        build = getattr(self._host.product_feature, "_conversation_menu", None)
        return build(chat_id, source) if callable(build) else None


class HostSessionChats:
    """Chats opened or messaged during this session, as shown on Dashboard."""

    def __init__(self, host):
        self._host = host

    def ids(self):
        ids = getattr(self._host, "session_chat_ids", None)
        return set(ids) if ids is not None else set()


class HostRecentsPanels:
    def __init__(self, host):
        self._host = host

    def panels(self):
        shell = getattr(self._host, "shell_feature", self._host)
        return [
            getattr(shell, "sidebar_recent_panel", None),
            getattr(shell, "sidebar_chat_dock", None),
            getattr(shell, "rail_recent_panel", None),
        ]


class HostChatActions:
    """The chat-surface operations Inspector needs without owning the page."""

    def __init__(self, host):
        self._host = host

    def composer_text(self):
        return self._host.chat_page_feature.composer.toPlainText()

    def add_to_composer(self, text):
        text = str(text or '').strip()
        if not text:
            return
        self._host.shell_feature.navigate("Chat")
        speech = getattr(self._host.chat_page_feature, "speech", None)
        if speech is not None:
            speech.stop(final=False)
        composer = self._host.chat_page_feature.composer
        existing = composer.toPlainText()
        if existing.strip():
            separator = "\n\n" if not existing.endswith("\n") else "\n"
            composer.setPlainText(existing.rstrip() + separator + text)
        else:
            composer.setPlainText(text)
        composer.setFocus()

    def model_text(self):
        return self._host.shell_feature.model_combo.currentText()

    def draft(self, chat_id):
        return self._host.drafts.get(chat_id, "")

    def context_drafts(self, chat_id):
        return self._host.context_drafts.get(chat_id, [])

    def messages_for_request(self, chat):
        return self._host.chat_runtime_feature.messages_for_request(chat)

    def load_chat(self, chat_id, mark_recent=True, *, position=None,
                  force_bottom=False):
        self._host.chat_page_feature.load_chat(
            chat_id, mark_recent=mark_recent, position=position,
            force_bottom=force_bottom)

    def reveal_message(self, chat_id, message_index):
        self._host.chat_page_feature.reveal_message(chat_id, message_index)

    def sync_subagent(self):
        sync = getattr(self._host.chat_runtime_feature, "_sync_subagent_overlay", None)
        if callable(sync):
            sync()

    def show_subagent(self, session_id):
        show = getattr(self._host.chat_page_feature, "_show_subagent_transcript", None)
        if callable(show):
            show(session_id)
        else:
            self._host.shell_feature.show_toast("Subagent transcript is not available.")

    def open_file_viewer(self, path, event_id="", chat_id=None):
        return self._host.product_feature.open_file_viewer(
            path, event_id=event_id, chat_id=chat_id)


class HostFormSurface(HostPageState):
    """Keep live form widgets and toast ownership at the UI boundary."""

    def mark_prompt(self, request_id):
        self._host.toast.form_request_id = request_id

    def dismiss_prompt(self, request_id):
        toast = getattr(self._host, "toast", None)
        if toast and getattr(toast, "form_request_id", None) == request_id:
            toast.hide()
            toast.form_request_id = None

    def show_error(self, request_id, form_id, error):
        card = self._host.live_views.get(request_id, "form_cards", {}).get(form_id)
        if card is None:
            return False
        try:
            card.show_error(error)
            return True
        except RuntimeError:
            return False

    def drafts(self, request_id, form_ids):
        drafts = {}
        for form_id, card in self._host.live_views.get(request_id, "form_cards", {}).items():
            if form_id not in form_ids:
                continue
            try:
                drafts[form_id] = {field["key"]: card._value(field)
                                   for field, _, _ in card.rows}
            except RuntimeError:
                pass  # A refresh may have deleted the Qt card.
        return drafts


class HostSessionRuntime:
    """Resolve the session runtime lazily when it is not supplied directly."""

    def __init__(self, host):
        self._host = host

    def connect_session_worker(self, worker, finished, stopped):
        self._host.chat_runtime_feature.connect_session_worker(worker, finished, stopped)

    def activate_session(self):
        self._host.chat_runtime_feature.activate_session()

    def finish_session(self, request_id):
        self._host.chat_runtime_feature.finish_session(request_id)

    def stop_session(self, request_id):
        self._host.chat_runtime_feature.stop_session(request_id)

from skynet.ui.ports.host_actions import (
    HostPageActions as HostPageActions,
)
from skynet.ui.ports.host_actions import (
    HostProductActions as HostProductActions,
)
from skynet.ui.ports.host_actions import (
    HostRuntimeActions as HostRuntimeActions,
)
from skynet.ui.ports.host_actions import (
    HostSettingsActions as HostSettingsActions,
)

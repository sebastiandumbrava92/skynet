"""Chat generation controls, compaction, and live message cards."""

import json
import time
import uuid
from copy import deepcopy

from skynet.chat.generation_view import build_generation_view
from skynet.chat.lifecycle import StopRequested
from skynet.domain import Message
from skynet.domain.chat_data import (
    user_message_content,
)
from skynet.providers import APIWorker, OpenCodeCompactWorker
from skynet.settings import is_opencode_agent_provider


class ChatGenerationMixin:
    def _set_generation_active(self, active=None):
        host = self.host
        _request_id, request = self.request_for_chat(host.active_chat_id)
        if active is not False:
            sync_brain = getattr(self, "_sync_brain_activity", None)
            if callable(sync_brain):
                sync_brain()
        view = build_generation_view(
            request,
            chat=self.active_chat(),
            queue_has=self.queue.has(host.active_chat_id),
            profile=self.selected_profile(),
            shortcut=self.actions.send_shortcut_label(),
            request_count=len(self.requests),
            request_models=(
                item.get("model", "model") for item in self.requests.values()),
            activity_text=(self._response_activity(request)
                           if request is not None else ""),
            activity_started=(request.get("started_at")
                              if request is not None else None),
        )
        self._apply_generation_view(view)

    def _apply_generation_view(self, view):
        host = self.host
        page = host.chat_page_feature
        page.send_button.setVisible(True)
        page.send_button.set_busy(view.active)
        page.send_button.setAccessibleName(view.send_accessible_name)
        page.send_button.setToolTip(view.send_tooltip)
        page.composer.queue_shortcut_enabled = view.queue_shortcut_enabled
        queue_composer_button = getattr(page, "queue_composer_button", None)
        if queue_composer_button is not None:
            queue_composer_button.setVisible(
                bool(view.queue_button_visible
                     and page.composer.toPlainText().strip()))
        self.refresh_queue()
        page.stop_button.setVisible(view.stop_visible)
        page.stop_button.setEnabled(view.stop_enabled)
        page.stop_button.setText(view.stop_label)
        page.stop_button.setToolTip(view.stop_tooltip)
        page.stop_button.setAccessibleName(view.stop_accessible_name)
        history_list = getattr(host.history_feature, "history_list", None)
        if history_list is not None:
            history_list.setEnabled(True)
        dashboard_list = getattr(host.dashboard_feature, "dashboard_chat_list", None)
        if dashboard_list is not None:
            dashboard_list.setEnabled(True)
        page.composer.setEnabled(view.composer_enabled)
        page.composer.setPlaceholderText(view.composer_placeholder)
        host.shell_feature.connection_combo.setEnabled(view.controls_enabled)
        host.shell_feature.model_combo.setEnabled(view.controls_enabled)
        host.shell_feature.project_combo.setEnabled(view.controls_enabled)
        page.thinking_check.setEnabled(view.controls_enabled)
        page.compact_button.setEnabled(view.compact_enabled)
        page.compact_button.setText(view.compact_text)
        page.compact_button.setVisible(view.compact_enabled or view.compacting)
        page.compact_status.setText(view.compact_status_text)
        page.compact_status.setVisible(view.compact_status_visible)
        for button in host.shell_feature.nav_buttons.values():
            button.setEnabled(True)
        status_activity = getattr(host.shell_feature, "status_activity", None)
        if status_activity is not None:
            status_activity.setText(view.status_activity_text)
            status_activity.setToolTip(view.status_activity_tooltip)
            status_activity.setVisible(view.status_activity_visible)
        activity = getattr(page, "chat_activity", None)
        if activity is not None:
            if view.activity_visible:
                if view.activity_started is not None:
                    activity.started = view.activity_started
                activity.setText(view.activity_text)
                activity.show()
            else:
                activity.hide()
        self.actions.update_chat_status()

    def _stop_generation(self):
        host = self.host
        request_id, _ = self.request_for_chat(host.active_chat_id)
        worker = self.workers.get(request_id) if request_id else None
        if not worker:
            return
        host.chat_page_feature.stop_button.setEnabled(False)
        host.chat_page_feature.stop_button.setToolTip("Stopping…")
        self._turn_event(request_id, StopRequested())
        worker.cancel()

    def _compact_chat_for_chat(self, chat_id):
        return self._compact_chat(chat_id=chat_id, explicit=True)

    def _compact_chat(self, chat_id=None, *, explicit=False):
        """Compact one chat using the provider-appropriate mechanism.

        Local providers receive a fresh summary request. OpenCode Local sends a
        durable server-side compaction request and keeps the same session.
        """
        host = self.host
        if chat_id is None:
            chat = self.active_chat()
        else:
            chat = next(
                (item for item in self.chats
                 if isinstance(item, dict)
                 and str(item.get("id")) == str(chat_id)), None)
        if not chat or not chat.get("id"):
            return False
        profile, model, connection_id = self._chat_target(chat)
        if profile is None and not connection_id:
            profile = self.selected_profile()
            if not explicit:
                entry = getattr(
                    getattr(host, "shell_feature", None), "model_combo", None)
                if entry is not None and hasattr(entry, "currentText"):
                    model = entry.currentText().strip()
        if not profile:
            self.show_status("Add a connection before compacting this chat.", 7000)
            self.actions.open_settings_tab("Connections")
            return False
        if is_opencode_agent_provider(profile):
            return self._compact_opencode_session(chat, profile)
        if self.request_for_chat(chat["id"])[0]:
            self.show_status(
                "Wait for the current response to finish before compacting.", 6000)
            return False
        if not chat.get("messages"):
            self.show_status("This chat has no messages to compact.", 5000)
            return False
        model = (model or profile.get("selected_model")
                 or profile.get("default_model") or "").strip()
        if not model:
            self.show_status("Choose a model before compacting this chat.", 7000)
            return False
        instruction = (
            "Create a compact continuation summary of the conversation. Preserve the user's goals, "
            "important facts, decisions, constraints, names, paths, code details, and unresolved work. "
            "Keep instructions and project context that a new assistant needs. Do not answer the user "
            "or add new recommendations. Return only the summary, concise but complete."
        )
        messages = [{"role": "system", "content": instruction}]
        for item in chat.get("messages", []):
            text = user_message_content(item) if item.get("role") == "user" else item.get("content", "")
            if item.get("protocol_messages"):
                text += "\nTool-call history (reference data):\n" + json.dumps(item["protocol_messages"], ensure_ascii=False)
            if text.strip():
                messages.append({"role": item.get("role", "assistant"), "content": text})
        request_id = str(uuid.uuid4())
        page = getattr(host, "chat_page_feature", None)
        thinking = (
            bool(self.settings.get("thinking", True))
            if explicit or page is None
            else page.thinking_check.isChecked()
        )
        worker = APIWorker(
            profile, "chat", request_id, model, messages,
            thinking, float(self.settings.get("temperature", 0.7)),
            request_timeout=int(self.settings.get("request_timeout", 180)),
            proxy_url=str(self.settings.get("proxy_url", "")),
        )
        worker.signals.content.connect(self._on_content)
        worker.signals.thinking.connect(self._on_thinking)
        worker.signals.step.connect(self._on_request_step)
        worker.signals.metrics.connect(self._on_metrics)
        worker.signals.request_context.connect(self._on_request_context)
        worker.signals.finished.connect(self._on_chat_finished)
        worker.signals.stopped.connect(self._on_chat_stopped)
        worker.signals.failed.connect(self._on_chat_failed)
        self.workers[request_id] = worker
        self.requests[request_id] = {
            "kind": "compact", "chat_id": chat["id"], "content": "", "thinking": "",
            "execution_steps": [], "started_at": time.monotonic(),
            "connection_id": profile["id"], "connection_name": profile["name"], "model": model,
            "provider": profile.get("provider", ""),
        }
        self.notify_work_changed()
        record_activity = host.dashboard_feature.record_activity
        if callable(record_activity):
            record_activity("started", "Compacting conversation", chat["id"], model)
        if host.active_chat_id == chat["id"]:
            self._append_live_assistant(request_id)
        self._notify_views_turn_started(chat["id"], request_id)
        self._publish_session(
            chat["id"], "turn_started", request_id=request_id,
            kind="compact")
        self._set_generation_active(True)
        self.render_dashboard()
        self.show_status("Compacting chat into a new conversation…")
        host.pool.start(worker)
        return True

    @staticmethod
    def _find_session_compaction_message(chat, compaction_id):
        messages = chat.get("messages") if isinstance(chat, dict) else None
        if not isinstance(messages, list):
            return None
        for message in reversed(messages):
            if not isinstance(message, dict) or message.get("role") != "compaction":
                continue
            if not compaction_id:
                if message.get("status") == "running":
                    return message
                continue
            if (message.get("compaction_id") == compaction_id
                    or message.get("server_message_id") == compaction_id):
                return message
        return None

    def _on_session_compaction(self, request_id, event):  # noqa: C901 - event state fan-out
        """Show OpenCode's automatic context compaction in the transcript."""
        host = self.host
        request = self.requests.get(request_id)
        chat_id = request.get("chat_id") if request is not None else None
        if not chat_id:
            return
        chat = next(
            (item for item in self.chats
             if isinstance(item, dict) and str(item.get("id")) == str(chat_id)),
            None)
        if chat is None:
            return
        event = event if isinstance(event, dict) else {}
        compaction_id = str(event.get("id") or "")
        state = str(event.get("state") or "running").lower()
        if state not in ("running", "completed", "failed"):
            state = "completed"
        summary = event.get("summary")
        summary = summary if isinstance(summary, str) else ""
        reason = str(event.get("reason") or "")
        error = str(event.get("error") or "")
        model = event.get("model")
        model = model if isinstance(model, str) else ""
        aborted = bool(event.get("aborted"))
        finished = event.get("finished")
        message = self._find_session_compaction_message(chat, compaction_id)
        if (message is not None and state == "running"
                and message.get("status") in ("completed", "failed")):
            # A late/duplicate running delta must not reopen a compaction that
            # already finished locally (mirrors the session-merge precedence).
            return
        created = message is None
        previous_status = None if created else message.get("status")
        if created:
            message = {
                "role": "compaction",
                "content": summary,
                "created": time.time(),
                "model": str(model
                             or (request or {}).get("model", "")),
                "connection_id": str((request or {}).get("connection_id", "")),
                "connection_name": str((request or {}).get("connection_name", "")),
                "status": state,
            }
            if compaction_id:
                message["compaction_id"] = compaction_id
                if compaction_id.startswith("msg_"):
                    message["server_message_id"] = compaction_id
            if reason:
                message["reason"] = reason
            if isinstance(finished, (int, float)) and not isinstance(finished, bool):
                message["completed"] = float(finished)
            if error:
                message["error"] = error
            if aborted:
                message["aborted"] = True
            self.conversations.append_message(chat["id"], message)
        else:
            fields = {}
            if message.get("content") != summary:
                fields["content"] = summary
            if message.get("status") != state:
                fields["status"] = state
            if reason and message.get("reason") != reason:
                fields["reason"] = reason
            if error and message.get("error") != error:
                fields["error"] = error
            if aborted and not message.get("aborted"):
                fields["aborted"] = True
            if (state != "running"
                    and isinstance(finished, (int, float))
                    and not isinstance(finished, bool)):
                fields["completed"] = float(finished)
            if fields:
                self.conversations.update_message(chat["id"], message, **fields)
        # Streaming deltas only extend the summary; keep the notice stable
        # until a terminal state so a long compaction does not rebuild the
        # transcript on every token.
        render = created or previous_status != state or state != "running"
        if render:
            self._publish_session(
                chat["id"], "compaction_changed", message=message)
            if str(getattr(host, "active_chat_id", "")) == str(chat["id"]):
                callback = getattr(self, "render_chat", None)
                if callable(callback):
                    callback()
            self.save()
        if state == "running":
            if created:
                self.show_status("Compacting context…", 5000)
        elif state == "completed":
            text = ("Context compacted automatically."
                    if reason.strip().lower() in ("auto", "automatic")
                    else "Context compacted.")
            self.show_status(text, 6000)
        elif aborted:
            self.show_status("Context compaction cancelled.", 6000)
        else:
            text = (f"Context compaction failed: {error}"
                    if error else "Context compaction failed.")
            self.show_status(text, 8000)
            self.show_toast(text, timeout=8000)

    def _compact_opencode_session(self, chat, profile):
        """Request server-side compaction without creating a local chat."""
        host = self.host
        session_id = str(chat.get("opencode_session_id") or "")
        if not session_id:
            self.show_status(
                "Open or start an OpenCode session before compacting it.", 6000)
            return False
        compactions = host.opencode_compactions
        if not isinstance(compactions, dict):
            compactions = {}
            host.opencode_compactions = compactions
        pending = next(
            (item for item in compactions.values()
             if item.get("chat_id") == chat.get("id")
             and item.get("state") in ("queued", "running")),
            None,
        )
        if pending is not None:
            self.show_status(
                "OpenCode compaction is already pending for this chat.", 5000)
            return False

        request_id = f"msg_compact_{uuid.uuid4().hex}"
        worker = OpenCodeCompactWorker(
            profile, request_id, session_id,
            proxy_url=str(self.settings.get("proxy_url", "")))
        worker.signals.phase.connect(self._on_opencode_compaction_phase)
        worker.signals.finished.connect(self._on_opencode_compaction_finished)
        worker.signals.failed.connect(self._on_opencode_compaction_failed)
        worker.signals.stopped.connect(self._on_opencode_compaction_stopped)
        compactions[request_id] = {
            "chat_id": chat.get("id"),
            "session_id": session_id,
            "state": "queued",
            "started": time.monotonic(),
            "finished": None,
            "error": "",
        }
        self.workers[request_id] = worker
        self.notify_work_changed()
        page = getattr(host, "chat_page_feature", None)
        if page is not None and chat.get("id") == getattr(host, "active_chat_id", None):
            page.compact_button.setEnabled(False)
            page.compact_button.setText("Compacting…")
            page.compact_status.setText("Compaction queued…")
            page.compact_status.show()
        record_activity = host.dashboard_feature.record_activity
        if callable(record_activity):
            record_activity(
                "started", "Compacting OpenCode session", chat.get("id", ""),
                chat.get("model", ""))
        self.show_status("OpenCode compaction requested…", 5000)
        host.pool.start(worker)
        return True

    def _opencode_compaction(self, request_id):
        compactions = self.host.opencode_compactions
        if not isinstance(compactions, dict):
            return None
        return compactions.get(request_id)

    def _on_opencode_compaction_phase(self, request_id, text):
        state = self._opencode_compaction(request_id)
        if state is None:
            return
        state["state"] = "running"
        page = getattr(self.host, "chat_page_feature", None)
        if page is not None and state.get("chat_id") == getattr(self.host, "active_chat_id", None):
            page.compact_status.setText(str(text or "Compacting context…"))
            page.compact_status.show()
        self.show_status(str(text or "Compacting context…"), 5000)

    def _finish_opencode_compaction(
            self, request_id, activity_title="OpenCode session compacted"):
        host = self.host
        state = self._opencode_compaction(request_id)
        if isinstance(state, dict):
            state["finished"] = time.monotonic()
            compactions = host.opencode_compactions
            if isinstance(compactions, dict):
                compactions.pop(request_id, None)
            record_activity = host.dashboard_feature.record_activity
            if callable(record_activity):
                record_activity(
                    "finished", activity_title,
                    state.get("chat_id", ""), "")
        self.workers.pop(request_id, None)
        page = getattr(host, "chat_page_feature", None)
        if page is not None:
            page.compact_status.hide()
        self._set_generation_active()
        self.render_dashboard()
        self.notify_work_changed()

    def _on_opencode_compaction_finished(self, request_id):
        self._finish_opencode_compaction(request_id)
        self.show_status("OpenCode session compacted.", 5000)

    def _on_opencode_compaction_failed(self, request_id, error):
        state = self._opencode_compaction(request_id)
        if isinstance(state, dict):
            state["error"] = str(error or "")
        self._finish_opencode_compaction(
            request_id, "OpenCode compaction failed")
        message = str(error or "OpenCode compaction failed.")
        self.show_status(f"Compaction failed: {message}", 8000)
        self.show_toast(f"Compaction failed: {message}", timeout=8000)

    def _on_opencode_compaction_stopped(self, request_id):
        self._finish_opencode_compaction(
            request_id, "OpenCode compaction stopped")
        self.show_status("OpenCode compaction stopped.", 5000)

    def _fail_compaction(self, request_id, error, request=None):
        host = self.host
        if request is None:
            request = self.requests.pop(request_id, None)
        else:
            self.requests.pop(request_id, None)
        self.workers.pop(request_id, None)
        if request is not None and host.active_chat_id == request.get("chat_id"):
            self.render_chat()
        self.render_dashboard()
        self.show_toast("Compaction failed: " + str(error), timeout=8000)

    def _complete_compaction(self, request_id, request=None, stopped=False):
        host = self.host
        if request is None:
            request = self.requests.pop(request_id, None)
        else:
            self.requests.pop(request_id, None)
        self.workers.pop(request_id, None)
        if not request:
            return
        summary = self._request_text(request).strip()
        source = next((chat for chat in self.chats if chat["id"] == request["chat_id"]), None)
        if not source or not summary:
            message = ("Compaction stopped; the source chat is unchanged."
                       if stopped else
                       "Compaction returned no summary; the source chat is unchanged.")
            self.show_status(message, 7000)
            if host.active_chat_id == request.get("chat_id"):
                self.render_chat()
            self.render_dashboard()
            return
        iteration = int(source.get("compact_iteration", 0)) + 1
        origin_title = source.get("compact_origin_title") or source.get("title", "New chat")
        compacted = {
            "id": str(uuid.uuid4()),
            "title": f"Compacted ({iteration}) — {origin_title}",
            "updated": time.time(),
            "messages": [Message.from_dict({
                "role": "assistant", "content": summary,
                "model": request["model"],
                "connection_name": request["connection_name"],
                "created": time.time(),
            }).to_dict()],
            "favorite": False,
            "archived": False,
            "connection_id": request["connection_id"],
            "connection_name": request["connection_name"],
            "model": request["model"],
            "project_root": source.get("project_root", ""),
            "compact_iteration": iteration,
            "compact_origin_title": origin_title,
            "compact_root_chat_id": source.get("compact_root_chat_id") or source["id"],
            "compacted_from_chat_id": source["id"],
        }
        if request.get('request_context'):
            compacted['last_request_context'] = deepcopy(request['request_context'])
            compacted['messages'][0]['request_context'] = deepcopy(request['request_context'])
        metrics = dict(request.get("metrics", {}))
        if request.get("started_at") is not None:
            metrics["elapsed_seconds"] = max(0, time.monotonic() - request["started_at"])
        first_token = request.get("first_token_seconds")
        if (isinstance(first_token, (int, float))
                and not isinstance(first_token, bool)
                and "first_token_seconds" not in metrics):
            metrics["first_token_seconds"] = round(max(0.0, first_token), 3)
        if metrics:
            compacted["messages"][0]["metrics"] = metrics
        if stopped:
            compacted["messages"][0]["status"] = "stopped"
        self.conversations.add(compacted)
        host.session_chat_ids.add(compacted["id"])
        self.recents.mark_active(compacted["id"])
        self.save()
        self.render_chat_list()
        self.render_dashboard()
        if host.active_chat_id == source["id"] and host.shell_feature.current_page == "Chat":
            self.load_chat(compacted["id"])
        elif host.active_chat_id == source["id"]:
            self.render_chat()
        if stopped:
            self.show_status(
                "Compaction stopped · partial summary saved in a new chat", 5000)
        else:
            self.show_status(f"Created {compacted['title']}", 5000)

    def _append_live_assistant(self, request_id, force_bottom=True):
        """Add the pending user/live cards without rebuilding a loaded chat.

        A full ``_render_chat`` recreates every visible message frame. Submitting
        a prompt in a long, already-rendered conversation only needs two new
        cards, so use the append path and fall back to a full render when the
        reader is looking at a different window of history.
        """
        host = self.host
        request = self.requests.get(request_id)
        if not request:
            return
        chat = next((item for item in self.chats
                     if item.get("id") == request.get("chat_id")), None)
        if not chat or host.active_chat_id != chat.get("id"):
            return
        if self._can_append_live(chat):
            messages = chat.get("messages", [])
            last_index = len(messages) - 1
            if last_index >= 0 and last_index not in host.chat_page_feature.message_frames:
                self._append_message_frame(chat, last_index)
            live_message = {
                "role": "assistant", "content": self._request_text(request),
                "thinking": self._request_text(request, "thinking"), "model": request.get("model", ""),
                "connection_name": request.get("connection_name", ""),
                "tool_events": request.get("tool_events", []),
                "execution_steps": request.get("execution_steps", []),
            }
            card = self.actions.message_card(live_message, live_id=request_id)
            host.live_views.set(request_id, "card", card)
            host.chat_page_feature.chat_scroll_layout.addWidget(card)
            self.actions.schedule_scroll_to_bottom(force_bottom)
            self.actions.sync_turn_minimap()
            return
        self.render_chat(force_bottom=force_bottom)

    def _finalize_live_card(self, request_id, chat, message):
        """Reuse the live card's rendered content when a turn completes."""
        host = self.host
        if message.get("status") or message.get("form_results"):
            return False
        if (host.active_chat_id != chat.get("id")
                or host.chat_page_feature.rendered_chat_id != chat.get("id")):
            return False
        card = host.live_views.get(request_id, "card")
        if card is None:
            return False
        messages = chat.get("messages", [])
        if not messages:
            return False
        index = next((position for position, item in enumerate(messages)
                      if item is message), len(messages) - 1)
        if host.chat_page_feature.message_frames and max(host.chat_page_feature.message_frames) < index - 1:
            return False
        follow = bool(host.chat_page_feature.scroll_following())
        bar = host.chat_page_feature.chat_scroll.verticalScrollBar()
        anchor = None if follow else self.actions.capture_chat_scroll_anchor()
        value = bar.value()
        try:
            finalized = host.chat_page_feature.message_view.finalize_live_card(
                card, message, chat["id"], index)
        except (AttributeError, KeyError, RuntimeError, TypeError, ValueError):
            return False
        if not finalized:
            return False
        host.chat_page_feature.message_frames[index] = card
        if chat["id"] in host.chat_page_feature.message_window_end:
            host.chat_page_feature.message_window_end[chat["id"]] = len(messages)
        self.actions.schedule_scroll_to_bottom(False, value, follow, anchor)
        self.actions.update_jump_bottom_button()
        self.actions.sync_turn_minimap()
        return True

    def _replace_live_card(self, request_id, chat, message):
        """Replace one finished live card without rebuilding the transcript."""
        host = self.host
        if host.active_chat_id != chat.get("id") or host.chat_page_feature.rendered_chat_id != chat.get("id"):
            return False
        card = host.live_views.get(request_id, "card")
        if card is None:
            return False
        messages = chat.get("messages", [])
        if not messages:
            return False
        index = next((position for position, item in enumerate(messages)
                      if item is message), len(messages) - 1)
        if host.chat_page_feature.message_frames and max(host.chat_page_feature.message_frames) < index - 1:
            return False
        follow = bool(host.chat_page_feature.scroll_following())
        bar = host.chat_page_feature.chat_scroll.verticalScrollBar()
        anchor = None if follow else self.actions.capture_chat_scroll_anchor()
        value = bar.value()
        # Build the static card before removing the live one. Markdown and
        # trace rendering can take hundreds of milliseconds on large turns;
        # doing it first keeps the old card on screen instead of blanking.
        frame = self.actions.message_card(
            message, chat_id=chat["id"], message_index=index, defer_content=False)
        try:
            host.chat_page_feature.chat_scroll_layout.removeWidget(card)
            card.hide()
            card.deleteLater()
        except RuntimeError:
            pass
        host.chat_page_feature.message_frames[index] = frame
        insert_at = host.chat_page_feature.chat_scroll_layout.count()
        for position in range(host.chat_page_feature.chat_scroll_layout.count()):
            widget = host.chat_page_feature.chat_scroll_layout.itemAt(position).widget()
            scroll_index = (widget.property("scrollMessageIndex")
                            if widget is not None else None)
            if scroll_index is not None and scroll_index > index:
                insert_at = position
                break
        host.chat_page_feature.chat_scroll_layout.insertWidget(insert_at, frame)
        if chat["id"] in host.chat_page_feature.message_window_end:
            host.chat_page_feature.message_window_end[chat["id"]] = len(messages)
        self.actions.schedule_scroll_to_bottom(False, value, follow, anchor)
        self.actions.update_jump_bottom_button()
        self.actions.sync_turn_minimap()
        return True

    def _can_append_live(self, chat):
        host = self.host
        if (host.chat_page_feature.rendered_chat_id != chat.get("id")
                or host.active_chat_id != chat.get("id")
                or not host.chat_page_feature.message_frames):
            return False
        messages = chat.get("messages", [])
        if not messages:
            return False
        # Every earlier message must already have a live widget. If the reader
        # is looking at a windowed history, take the full-render path.
        return max(host.chat_page_feature.message_frames) >= len(messages) - 2

    def _append_message_frame(self, chat, index):
        host = self.host
        message = chat["messages"][index]
        frame = self.actions.message_card(
            message, chat_id=chat["id"], message_index=index, defer_content=False)
        host.chat_page_feature.message_frames[index] = frame
        host.chat_page_feature.chat_scroll_layout.addWidget(frame)
        # Absence means "all messages rendered". Only advance an explicit
        # window end so a later assistant message does not look truncated.
        if chat["id"] in host.chat_page_feature.message_window_end:
            host.chat_page_feature.message_window_end[chat["id"]] = len(chat["messages"])
        return frame


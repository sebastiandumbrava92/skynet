"""Chat submission and OpenCode inbox handling."""

import time
import uuid
from copy import deepcopy
from urllib.parse import urlsplit

from PySide6.QtCore import Qt

from skynet.chat.command_router import CommandOutcome
from skynet.chat.inbox import (
    is_pending_queue_message as inbox_is_pending_queue_message,
)
from skynet.domain import Message
from skynet.domain.chat_data import (
    user_message_content,
)
from skynet.providers import APIWorker, OpenCodeAgentWorker, OpenCodeInboxCancelWorker
from skynet.settings import is_opencode_agent_provider


class ChatSubmissionMixin:
    def _stop_dictation(self):
        speech = getattr(
            getattr(self.host, "chat_page_feature", None), "speech", None)
        if speech is not None:
            speech.stop(final=False)

    def _chat_target(self, chat):
        """Resolve the provider stored on a conversation, if one is recorded."""
        connection_id, model = self.chat_context(chat) if chat else ("", "")
        if not connection_id:
            return None, model, ""
        profile = next((p for p in self.connections
                        if p["id"] == connection_id), None)
        return profile, model, connection_id

    def _send_target(self, queued, text=None):
        host = self.host
        text = (queued["text"] if queued else
                text if text is not None else
                host.chat_page_feature.composer.toPlainText()).strip()
        if not text:
            return None
        context_key = queued["chat_id"] if queued else host.active_chat_id
        chat = (next((c for c in self.chats if c["id"] == context_key), None)
                if queued else self.active_chat())
        if queued:
            connection_id = queued["connection_id"]
            model = queued["model"]
            profile = next((p for p in self.connections
                            if p["id"] == connection_id), None)
        else:
            # An open conversation owns its provider. The pickers are global,
            # so resolving a send from them lets work started with another
            # provider silently re-target this conversation.
            profile, model, connection_id = self._chat_target(chat)
            if connection_id and profile is None:
                self.show_status(
                    "This conversation’s connection is unavailable. "
                    "Choose another connection to continue.", 7000)
                return None
            if profile is None:
                entry = host.shell_feature.model_combo.currentData()
                connection_id = (entry.get("connection_id")
                                 if isinstance(entry, dict)
                                 else (self.selected_profile() or {}).get("id"))
                profile = next((p for p in self.connections
                                if p["id"] == connection_id), None)
                model = host.shell_feature.model_combo.currentText().strip()
            elif not model:
                entry = host.shell_feature.model_combo.currentData()
                if (isinstance(entry, dict)
                        and entry.get("connection_id") == profile["id"]):
                    model = host.shell_feature.model_combo.currentText().strip()
                model = (model or profile.get("selected_model")
                         or profile.get("default_model") or "").strip()
        if not profile:
            self.show_status("Add a connection before sending a message.", 7000)
            self.actions.open_settings_tab("Connections")
            return None
        if not model:
            self.show_status("Choose a model first. Add models in Settings → Providers → Models.", 7000)
            return None
        attached_files = deepcopy(queued["files"] if queued else self.context_drafts.get(context_key, []))
        if not host.active_chat_id and not queued:
            host.active_chat_id = str(uuid.uuid4())
            self.conversations.create(
                host.active_chat_id, title="New chat", updated=time.time(),
                messages=[], favorite=False, archived=False,
                project_root=host.pending_project_root)
            host.session_chat_ids.add(host.active_chat_id)
            self.recents.mark_active(host.active_chat_id)
            chat = self.active_chat()
        if not chat:
            return None
        return {
            "text": text, "profile": profile, "model": model,
            "context_key": context_key, "attached_files": attached_files,
            "chat": chat,
        }

    def _apply_send_connection(self, chat, profile, model, queued, *, update_shell=True):
        host = self.host
        previous_connection = chat.get("connection_id")
        previous_model = chat.get("model")
        if previous_connection != profile["id"]:
            self._cancel_subagent_follows(chat["id"])
        self.conversations.set_model(
            chat["id"], profile["id"], model, profile["name"])
        if previous_connection != profile["id"] or previous_model != model:
            self._publish_session(
                chat["id"], "chat_metadata_changed",
                connection_id=profile["id"], connection_name=profile["name"],
                model=model)
        if (update_shell and host.active_chat_id == chat["id"]
                and (queued
                     or host.shell_feature.connection_combo.currentData() != profile["id"]
                     or host.selected_connection_id != profile["id"])):
            self.actions.set_selected_connection(profile["id"])
            host.shell_feature.connection_combo.blockSignals(True)
            host.shell_feature.connection_combo.setCurrentIndex(host.shell_feature.connection_combo.findData(profile["id"]))
            host.shell_feature.connection_combo.blockSignals(False)
            host.shell_feature.model_combo.blockSignals(True)
            self.actions.set_model_picker_selection(profile["id"], model)
            host.shell_feature.model_combo.blockSignals(False)
            host.model_combo_profile_id = profile["id"]
            self.actions.sync_agent_to_model(profile["id"], model)

    def _notify_view_prompt_cleared(self, source_view, context_key):
        if source_view is None:
            return
        handler = getattr(source_view, "on_prompt_submitted", None)
        if callable(handler):
            handler(context_key)

    def _thinking_option(self, send_options):
        if isinstance(send_options, dict) and "thinking" in send_options:
            return bool(send_options.get("thinking"))
        if send_options is not None:
            return bool(self.settings.get("thinking", True))
        return self.host.chat_page_feature.thinking_check.isChecked()

    def _route_submission(self, chat, context_key, text, attached_files, profile,
                          model, queued, delivery, *, send_options=None,
                          view_payload=False, source_view=None, origin=None):
        host = self.host
        effective_origin = deepcopy(origin) if isinstance(origin, dict) else None
        if effective_origin is None and isinstance(queued, dict) and isinstance(queued.get("origin"), dict):
            effective_origin = deepcopy(queued["origin"])
        if not (view_payload and getattr(source_view, "is_mirror", False)):
            self.recents.mark_active(chat['id'])
        _active_request_id, active_request = self.request_for_chat(chat['id'])
        thinking = (queued.get("thinking") if isinstance(queued, dict)
                    and "thinking" in queued else
                    self._thinking_option(send_options))
        if (active_request and not queued
                and is_opencode_agent_provider(profile)
                and chat.get('opencode_session_id')):
            source = 'composer' if not view_payload else 'view'
            self._submit_opencode_inbox(chat, profile, text, attached_files,
                                        delivery or 'steer', source=source)
            if view_payload:
                self._notify_view_prompt_cleared(source_view, context_key)
            return True, None
        if not queued and (self.request_for_chat(chat["id"])[0] or self.queue.has(chat["id"])):
            queued_item = {
                "chat_id": chat["id"], "text": text, "files": attached_files,
                "connection_id": profile["id"], "model": model,
                "project_root": chat.get("project_root", ""),
                "thinking": thinking,
                "queued_at": time.monotonic()}
            if effective_origin:
                queued_item["origin"] = deepcopy(effective_origin)
            self.queue.enqueue(chat["id"], queued_item)
            if view_payload:
                self._notify_view_prompt_cleared(source_view, context_key)
            else:
                self.context_drafts.pop(context_key, None)
                self._stop_dictation()
                host.chat_page_feature.composer.clear()
                self.drafts[context_key] = ""
            self.refresh_queue()
            self._publish_session(chat["id"], "queue_changed")
            self.actions.update_chat_status()
            self.save()
            self.render_dashboard()
            return True, None
        self._apply_send_connection(
            chat, profile, model, queued, update_shell=not view_payload)
        if (not chat["messages"]
                and str(chat.get("title") or "").strip() in ("", "New chat")):
            title = text.splitlines()[0][:64]
            self.conversations.rename(chat["id"], title)
            self._publish_session(
                chat["id"], "chat_metadata_changed", title=title)
            if host.shell_feature.current_page == "Chat" and host.active_chat_id == chat["id"]:
                host.shell_feature.page_title.setText(title)
                host.shell_feature.page_title.setToolTip(title)
            self.actions.update_window_title()
        reused_message = next((message for message in chat.get('messages', [])
                               if queued and queued.get('reuse_message_id')
                               and message.get('local_message_id') == queued['reuse_message_id']), None)
        appended = False
        if reused_message:
            user_message = reused_message
            for key in ('inbox_delivery', 'inbox_status', 'inbox_error',
                        'inbox_id', 'inbox_submission_id', 'inbox_session_id',
                        'inbox_original_text', 'local_message_id'):
                user_message.pop(key, None)
            user_message.pop('inbox_error', None)
        else:
            message_data = {
                "role": "user", "content": text, "connection_id": profile["id"],
                "connection_name": profile["name"], "model": model,
                "created": time.time(),
            }
            if effective_origin:
                message_data["origin"] = deepcopy(effective_origin)
            user_message = Message.from_dict(message_data).to_dict()
            self.conversations.append_message(chat["id"], user_message)
            appended = True
        if attached_files:
            user_message["context_files"] = attached_files
        if not queued:
            if view_payload:
                self._notify_view_prompt_cleared(source_view, context_key)
            else:
                self.context_drafts.pop(context_key, None)
        if context_key is None and not view_payload:
            self.drafts[None] = ''
            self.settings.setdefault('project_drafts', {})[chat.get('project_root', '')] = {'text': '', 'files': []}
        self.conversations.touch(chat["id"], last_user_submission=True)
        if not view_payload:
            self.actions.remember_thinking(thinking, save=False)
        self.save()
        self.render_chat_list()
        self.render_dashboard()
        if not queued and not view_payload:
            self._stop_dictation()
            host.chat_page_feature.composer.clear()
        if appended:
            self._publish_session(
                chat["id"], "message_added",
                message=user_message,
                index=max(0, len(chat.get("messages", ())) - 1))
        return False, user_message

    def _start_submission_worker(self, chat, profile, model, user_message, queued,
                                 *, send_options=None, view_payload=False):
        host = self.host
        request_id = str(uuid.uuid4())
        thinking = (queued.get("thinking") if isinstance(queued, dict)
                    and "thinking" in queued else
                    self._thinking_option(send_options))
        if is_opencode_agent_provider(profile):
            prompt = user_message_content(user_message)
            worker = OpenCodeAgentWorker(
                profile, request_id, model, prompt,
                chat.get("project_root", ""), chat.get("opencode_session_id", ""),
                proxy_url=str(self.settings.get("proxy_url", "")))
        else:
            messages = self._messages_for_request(chat)
            tool_policy = dict(self.settings.get("agent_tool_policy", {}))
            tool_policy["allowed_tools"] = self.actions.allowed_tools_for_project(chat.get("project_root", ""))
            bridge = getattr(self, "orchestration_bridge", None)
            app_origin = None
            if bridge is not None:
                app_origin = {
                    "kind": "agent",
                    "chat_id": str(chat.get("id") or ""),
                    "request_id": request_id,
                }
            worker = APIWorker(profile, "chat", request_id, model, messages,
                               thinking, float(self.settings.get("temperature", 0.7)),
                               project_root=chat.get("project_root", ""),
                               tools_enabled=bool(self.settings.get("project_tools_enabled", True)),
                               tool_policy=tool_policy,
                               request_timeout=int(self.settings.get("request_timeout", 180)),
                               proxy_url=str(self.settings.get("proxy_url", "")),
                               app_tools=bridge, app_origin=app_origin)
        worker.signals.form_requested.connect(self.form_requested)
        worker.signals.form_updated.connect(self.form_updated)
        worker.signals.phase.connect(self.request_phase)
        worker.signals.compaction_event.connect(self._on_session_compaction)
        worker.signals.step.connect(self._on_request_step)
        worker.signals.session_ready.connect(self._on_opencode_session)
        worker.signals.inbox_event.connect(self._on_opencode_inbox_event)
        worker.signals.inbox_snapshot.connect(self._on_opencode_inbox_snapshot)
        worker.signals.content.connect(self._on_content)
        worker.signals.thinking.connect(self._on_thinking)
        worker.signals.tool_activity.connect(self._on_tool_activity)
        worker.signals.tool_event.connect(self._on_tool_event)
        worker.signals.subagent_event.connect(self._on_subagent_event)
        worker.signals.approval_requested.connect(self._on_tool_approval_requested)
        worker.signals.protocol_update.connect(self._on_protocol_update)
        worker.signals.request_context.connect(self._on_request_context)
        worker.signals.metrics.connect(self._on_metrics)
        worker.signals.finished.connect(self._on_chat_finished)
        worker.signals.stopped.connect(self._on_chat_stopped)
        worker.signals.failed.connect(self._on_chat_failed)
        self.workers[request_id] = worker
        started_at = time.monotonic()
        request_record = {
            "kind": "chat", "chat_id": chat["id"], "content": "", "thinking": "",
            "execution_steps": [], "started_at": started_at,
            "connection_id": profile["id"], "connection_name": profile["name"], "model": model,
            "provider": profile.get("provider", ""),
        }
        queued_at = queued.get("queued_at") if isinstance(queued, dict) else None
        if isinstance(queued_at, (int, float)) and not isinstance(queued_at, bool):
            request_record["queue_wait_seconds"] = max(
                0.0, started_at - float(queued_at))
        if is_opencode_agent_provider(profile):
            seeded = self._last_context_tokens(chat)
            if seeded is not None:
                request_record["context_seed_tokens"] = seeded
                request_record["metrics"] = {"context_tokens": seeded}
        self.requests[request_id] = request_record
        self.notify_work_changed()
        if is_opencode_agent_provider(profile):
            self._on_request_context(request_id, {
                'source': 'server_managed', 'request_id': request_id,
                'provider': profile.get('provider', ''), 'model': model,
                'system_messages': None,
            })
        if host.active_chat_id == chat["id"]:
            self._append_live_assistant(request_id, force_bottom=not bool(queued))
        self._notify_views_turn_started(
            chat["id"], request_id, force_bottom=not bool(queued))
        self._publish_session(
            chat["id"], "turn_started", request_id=request_id,
            queued=bool(queued))
        self._set_generation_active(True)
        self.render_dashboard()
        self.actions.record_diagnostic('Request started', {
            'model': model, 'chat': chat['id'], 'connection_id': profile['id'],
            'connection': profile['name'], 'provider': profile.get('provider', ''),
            'endpoint': (urlsplit(profile.get('url', '')).hostname or '') + urlsplit(profile.get('url', '')).path})
        self.show_status(f"Generating with {model}…")
        host.pool.start(worker)
        return request_id

    def _send_message(self, checked=False, queued=None, delivery=None):
        if queued is None:
            # A user submit (button, Enter, or queue shortcut) always ends
            # dictation before any draft is inspected, cleared, or sent.
            # Internal queued dispatches (queued is not None) must leave an
            # unrelated live dictation session alone.
            self._stop_dictation()
        text_override = None
        if queued is None:
            command = self._run_composer_command()
            if command.outcome is CommandOutcome.ERROR:
                return False
            if command.outcome is CommandOutcome.HANDLED:
                if command.accepted and command.clear_draft:
                    self._clear_command_draft()
                return command.accepted
            if command.outcome is CommandOutcome.LITERAL:
                text_override = command.text
        target = self._send_target(queued, text=text_override)
        if target is None:
            return None
        handled, user_message = self._route_submission(
            target["chat"], target["context_key"], target["text"],
            target["attached_files"], target["profile"], target["model"],
            queued, delivery)
        if handled:
            return user_message if user_message is not None else True
        self._start_submission_worker(
            target["chat"], target["profile"], target["model"],
            user_message, queued)
        return True

    def _send_message_for_chat(self, chat_id, text, *, attachments=None,
                               send_options=None, delivery="steer",
                               source_view=None, origin=None):
        """Submit a view-owned prompt to one explicit conversation."""
        text = str(text or "").strip()
        if not text:
            return False
        chat = next(
            (item for item in self.chats
             if isinstance(item, dict) and str(item.get("id")) == str(chat_id)),
            None)
        if chat is None:
            return False
        connection_id, model = self.chat_context(chat)
        profile = next(
            (item for item in self.connections
             if item.get("id") == connection_id), None)
        if connection_id and profile is None:
            self.show_status(
                "This conversation’s connection is unavailable. "
                "Choose another connection to continue.", 7000)
            return False
        if profile is None:
            profile = self.selected_profile()
            entry = getattr(
                getattr(self.host, "shell_feature", None),
                "model_combo", None)
            configured = (send_options or {}).get("model") if isinstance(
                send_options, dict) else ""
            if configured:
                model = str(configured)
            elif entry is not None and hasattr(entry, "currentText"):
                candidate = entry.currentText().strip()
                if candidate:
                    model = candidate
        if profile is None:
            self.show_status("Add a connection before sending a message.", 7000)
            self.actions.open_settings_tab("Connections")
            return False
        if not model:
            model = (profile.get("selected_model")
                     or profile.get("default_model") or "").strip()
        if not model:
            self.show_status(
                "Choose a model first. Add models in Settings → Providers → Models.",
                7000)
            return False
        options = dict(send_options or {})
        files = deepcopy(attachments if attachments is not None else [])
        target = {
            "text": text, "profile": profile, "model": model,
            "context_key": chat["id"], "attached_files": files,
            "chat": chat,
        }
        handled, user_message = self._route_submission(
            target["chat"], target["context_key"], target["text"],
            target["attached_files"], target["profile"], target["model"],
            None, delivery, send_options=options,
            view_payload=True, source_view=source_view, origin=origin)
        if handled:
            return user_message if user_message is not None else True
        self._start_submission_worker(
            target["chat"], target["profile"], target["model"],
            user_message, None, send_options=options, view_payload=True)
        return True

    def _run_composer_command(self):
        host = self.host
        draft = host.chat_page_feature.composer.toPlainText()
        chat = self.active_chat()
        profile, model, connection_id = self._chat_target(chat)
        if profile is None and not connection_id:
            profile = self.selected_profile()
            model = host.shell_feature.model_combo.currentText().strip()
        else:
            model = model.strip()
        chat_id = chat.get("id") if isinstance(chat, dict) else host.active_chat_id
        has_attachments = bool(self.context_drafts.get(chat_id, []))
        busy = bool(self.request_for_chat(chat_id)[0]) if chat_id else False
        return self.command_router.handle(
            draft,
            chat=chat,
            profile=profile,
            model=model,
            has_attachments=has_attachments,
            busy=busy,
        )

    def _clear_command_draft(self):
        host = self.host
        self._stop_dictation()
        host.chat_page_feature.composer.clear()
        self.drafts[host.active_chat_id] = ""
        self.save()

    def _queue_composer_message(self):
        host = self.host
        _request_id, request = self.request_for_chat(host.active_chat_id)
        if not request or request.get('kind') not in ('chat', 'watch'):
            return
        self._send_message(delivery='queue')

    def _clear_dashboard_prompt(self, chat_id):
        host = self.host
        host.dashboard_inline_drafts.pop(chat_id, None)
        for row in range(host.dashboard_feature.dashboard_chat_list.count()):
            item = host.dashboard_feature.dashboard_chat_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == chat_id:
                card = host.dashboard_feature.dashboard_chat_list.itemWidget(item)
                if card is not None:
                    card.composer.clear()
                break

    def _dashboard_submit_prompt(self, chat_id, text, delivery='steer'):
        chat = next((item for item in self.chats if item['id'] == chat_id), None)
        text = str(text).strip()
        if not chat or not text:
            return False
        connection_id, model = self.chat_context(chat)
        profile = (next((item for item in self.connections if item['id'] == connection_id), None)
                   if connection_id else self.selected_profile())
        if not profile:
            self.show_status('This conversation’s connection is unavailable. Your draft was kept.', 5000)
            return False
        model = model or profile.get('selected_model') or profile.get('default_model', '')
        if not model:
            self.show_status('Choose a model for this conversation before sending. Your draft was kept.', 5000)
            return False
        files = deepcopy(self.context_drafts.get(chat_id, []))
        _, active_request = self.request_for_chat(chat_id)
        if active_request and is_opencode_agent_provider(profile) and chat.get('opencode_session_id'):
            accepted = self._submit_opencode_inbox(
                chat, profile, text, files, 'queue' if delivery == 'queue' else 'steer', source='dashboard')
            if accepted:
                self.recents.mark_active(chat_id)
                self.save()
                self.render_dashboard()
                self._clear_dashboard_prompt(chat_id)
            return bool(accepted)
        item = {'chat_id': chat_id, 'text': text, 'files': files,
                'connection_id': profile['id'], 'model': model,
                'project_root': chat.get('project_root', ''),
                'thinking': bool(self.settings.get('thinking', True)),
                'queued_at': time.monotonic()}
        if active_request or self.queue.has(chat_id):
            self.recents.mark_active(chat_id)
            self.queue.enqueue(chat_id, item)
            self.context_drafts.pop(chat_id, None)
            self._clear_dashboard_prompt(chat_id)
            self.save()
            self.refresh_queue()
            self.render_dashboard()
            return True
        accepted = self._send_message(queued=item)
        if accepted:
            self.context_drafts.pop(chat_id, None)
            self._clear_dashboard_prompt(chat_id)
        return bool(accepted)

    def _submit_opencode_inbox(self, chat, profile, text, files, delivery, source='composer'):
        return self.inbox.submit(chat, profile, text, files, delivery, source=source)

    def _cancel_inbox_message(self, message):
        """Cancel a queued OpenCode inbox item.

        A queued input can be cancelled while its admission request is still in
        flight (no server ID yet) and after admission, while the turn is live.
        """
        host = self.host
        if not isinstance(message, dict):
            return False
        if (not inbox_is_pending_queue_message(message)
                and message.get('inbox_status') != 'cancelled'):
            self.show_toast('That queued message is no longer cancellable.')
            return False
        session_id = message.get('inbox_session_id')
        item_id = message.get('inbox_id')
        submission_id = message.get('inbox_submission_id')
        chat = next((item for item in self.chats
                     if session_id and item.get('opencode_session_id') == session_id), None)
        # Admission has not returned a server item yet. Cancel the submission
        # itself so it never reaches OpenCode.
        if not item_id and submission_id:
            submissions = self.inbox.submission_workers
            worker = submissions.pop(submission_id, None)
            if worker is not None and hasattr(worker, 'cancel'):
                worker.cancel()
                self._mark_inbox_cancelled(chat, message)
                return True
        if item_id and session_id:
            request_id, _request = (self.request_for_chat(chat['id'])
                                   if chat is not None else (None, None))
            worker = (self.workers.get(request_id)
                      if request_id else None)
            if worker is not None and hasattr(worker, 'cancel_inbox_item'):
                worker.cancel_inbox_item(str(item_id))
                self._mark_inbox_cancelled(chat, message)
                return True
            connection_id = (chat or {}).get('connection_id')
            profile = next((item for item in self.connections
                            if item.get('id') == connection_id), None)
            pool = getattr(host, 'pool', None)
            if profile is not None and pool is not None:
                cancel_worker = OpenCodeInboxCancelWorker(
                    profile,
                    session_id,
                    str(item_id),
                    proxy_url=str(self.settings.get('proxy_url', '')),
                )
                workers = host.inbox_cancel_workers
                if workers is None:
                    workers = {}
                    host.inbox_cancel_workers = workers
                workers[str(item_id)] = cancel_worker

                def cancelled(_request_id, event, target_id=str(item_id),
                              source=chat, value=message):
                    workers.pop(target_id, None)
                    self._apply_opencode_inbox_event(source, value, event)

                def cancel_failed(_request_id, error, target_id=str(item_id),
                                  source=chat, value=message):
                    workers.pop(target_id, None)
                    self._apply_opencode_inbox_event(source, value, {
                        'type': 'session.inbox.cancel_failed',
                        'data': {'inboxID': target_id, 'sessionID': session_id,
                                 'error': error},
                    })
                    show = self.show_toast
                    if show is not None:
                        show(f'Could not cancel queued message: {error}')

                cancel_worker.signals.inbox_event.connect(cancelled)
                cancel_worker.signals.failed.connect(cancel_failed)
                pool.start(cancel_worker)
                self._mark_inbox_cancelled(chat, message)
                return True
        self.show_toast('That queued message is no longer controllable.')
        return False

    def _mark_inbox_cancelled(self, chat, message):
        """Reflect a locally cancelled submission before the server replies."""
        host = self.host
        if chat is not None:
            self.conversations.update_message(
                chat['id'], message, inbox_status='cancelled',
                remove=('inbox_error',))
        else:
            message['inbox_status'] = 'cancelled'
            message.pop('inbox_error', None)
        save = self.save
        if save is not None:
            save()
        if chat is not None and getattr(host, 'active_chat_id', None) == chat.get('id'):
            render = getattr(self, 'render_chat', None)
            if callable(render):
                render()
            refresh = getattr(self, 'refresh_queue', None)
            if callable(refresh):
                refresh()
        render_dashboard = getattr(self, 'render_dashboard', None)
        if callable(render_dashboard):
            render_dashboard()

    def _on_opencode_inbox_event(self, request_id, event):
        return self.inbox.on_event(request_id, event)


    def _on_opencode_inbox_snapshot(self, request_id, items):
        return self.inbox.on_snapshot(request_id, items)


    def _apply_opencode_inbox_event(self, chat, message, event):
        return self.inbox.apply_event(chat, message, event)


"""Product persistence, draft restoration, and project transitions."""

import time
from copy import deepcopy

from PySide6.QtCore import QTimer

from skynet.platform.files import (
    context_files_metadata,
    restore_context_files,
)
from skynet.settings import normalize_recovery_requests


class ProductStateMixin:
    def _schedule_save(self, delay_ms=500):
        """Coalesce frequent editor/spin-box edits into one snapshot write."""
        host = self.host
        timer = host.deferred_save_timer
        if timer is None:
            timer = QTimer(self.parent)
            timer.setSingleShot(True)
            timer.timeout.connect(self._save_data)
            host._deferred_save_timer = timer
        timer.start(max(0, int(delay_ms)))

    def _prepare_save(self):
        """Refresh drafts, queues, and recovery data before the snapshot copy."""
        host = self.host
        if (self.queue is not None) and host.product_ready:
            for chat in self.chats:
                stored = chat.get('queued_messages')
                if not self.queue.has(chat['id']):
                    if not stored:
                        continue
                    queued = []
                else:
                    queued = deepcopy(list(self.queue.items(chat['id'])))
                # A missing queue and an empty queue are the same state. Avoid
                # dirtying (and therefore loading) every unopened transcript on
                # startup just to write an empty list.
                if stored != queued and (stored or queued):
                    self.conversations.set_queued_messages(chat['id'], queued)
        page = getattr(host, "chat_page_feature", None)
        composer = getattr(page, "composer", None)
        if composer is not None and host.product_ready:
            valid_ids = {chat['id'] for chat in self.chats}
            drafts = {str(key or '__new__'): value for key, value in self.drafts.items()
                      if value and (key is None or key in valid_ids)}
            key = host.active_chat_id or '__new__'
            if composer.toPlainText():
                drafts[key] = composer.toPlainText()
            else:
                drafts.pop(key, None)
            self.settings['chat_drafts'] = drafts
            self.settings['context_drafts'] = {
                str(k or '__new__'): context_files_metadata(v)
                for k, v in self.context_drafts.items()
                if v and (k is None or k in valid_ids)}
            self.settings['last_chat_id'] = host.active_chat_id or ''
            if host.active_chat_id and self.current_project_root():
                current = self.active_chat() or {}
                preferences = self.settings.get('project_preferences')
                if not isinstance(preferences, dict):
                    preferences = {}
                    self.settings['project_preferences'] = preferences
                preference = preferences.get(self.current_project_root())
                if not isinstance(preference, dict):
                    preference = {}
                    preferences[self.current_project_root()] = preference
                preference.update(last_chat_id=host.active_chat_id, connection_id=current.get('connection_id', host.selected_connection_id), model=current.get('model', host.shell_feature.model_combo.currentText()))
            self.settings['last_project_root'] = self.current_project_root()
            inflight = {}
            for rid, request in self.requests.items():
                if request.get('kind') not in ('chat', 'watch'):
                    continue
                item = {key: deepcopy(request.get(key)) for key in (
                    'chat_id', 'tool_events', 'execution_steps',
                    'connection_id', 'connection_name', 'model', 'metrics')}
                item['content'] = self.actions.request_text(request)
                item['thinking'] = self.actions.request_text(request, 'thinking')
                inflight[rid] = item
            # Recovery data lives in recovery.json, not config.json, and is
            # bounded before it is copied to the writer.
            host._recovery_snapshot = normalize_recovery_requests(inflight)
            if host.active_chat_id is None:
                self.settings.setdefault('project_drafts', {})[self.current_project_root()] = {
                    'text': host.chat_page_feature.composer.toPlainText(),
                    'files': context_files_metadata(self.context_drafts.get(None, []))}
            if not self.settings.get('save_history', True):
                self.settings['chat_drafts'] = {}
                self.settings['context_drafts'] = {}
                self.settings['project_drafts'] = {}
                host._recovery_snapshot = {}

    def _save_data(self):
        """Ask the workspace to prepare and submit the canonical snapshot."""
        self.persist_snapshot()

    def _restore_product_state(self):
        host = self.host
        for chat in self.chats:
            queue = chat.get('queued_messages', [])
            if isinstance(queue, list):
                self.queue.replace(chat['id'], [deepcopy(item) for item in queue if
                    isinstance(item, dict) and isinstance(item.get('text'), str) and
                    item.get('chat_id') == chat['id'] and isinstance(item.get('files'), list) and
                    isinstance(item.get('connection_id'), str) and isinstance(item.get('model'), str)
                    and isinstance(item.get('thinking'), bool)])
        recovered = self.settings.get('inflight_requests', {})
        for request in recovered.values() if isinstance(recovered, dict) else []:
            if not isinstance(request, dict):
                continue
            chat = next((c for c in self.chats if c['id'] == request.get('chat_id')), None)
            if chat is None:
                continue
            message = {key: deepcopy(request.get(key)) for key in (
                'content', 'thinking', 'connection_id', 'connection_name', 'model',
                'execution_steps')}
            message['content'] = message.get('content') or ''
            message['thinking'] = message.get('thinking') or ''
            message.update(role='assistant', status='disconnected', created=time.time(),
                           error='The client closed before completion. Follow the OpenCode session to reconnect without resending.'
                           if chat.get('opencode_session_id') else 'The client closed before completion. Partial output was recovered.')
            for event in request.get('tool_events') or []:
                if not isinstance(event, dict):
                    continue
                event = deepcopy(event)
                if event.get('state') in ('running', 'streaming', 'awaiting_approval'):
                    event['state'] = 'disconnected'
                message.setdefault('tool_events', []).append(event)
            for step in message.get('execution_steps') or []:
                if not isinstance(step, dict):
                    continue
                if step.get('finished') is None:
                    step['finished'] = time.time()
                for event in step.get('events') or []:
                    if isinstance(event, dict) and event.get('state') in (
                            'running', 'streaming', 'awaiting_approval'):
                        event['state'] = 'disconnected'
            self.conversations.append_message(chat['id'], message)
            self._record_diagnostic('Partial response recovered', {'chat': chat['id']})
        self.settings['inflight_requests'] = {}
        host._recovery_snapshot = {}
        self.drafts.clear()
        self.drafts.update({None if k == '__new__' else k: v for k, v in self.settings.get('chat_drafts', {}).items()
                            if isinstance(v, str)})
        raw_context = self.settings.get('context_drafts', {})
        # Conversations are resumed explicitly; Recents persists in settings.
        host.active_chat_id = None
        host._chat_workspace_opened = False
        host.pending_project_root = (self.settings.get('last_project_root')
                                     or host.pending_project_root)
        self.context_drafts.clear()
        for key, files in raw_context.items() if isinstance(raw_context, dict) else ():
            if not isinstance(files, list):
                continue
            draft_key = None if key == '__new__' else key
            chat = next((c for c in self.chats if c['id'] == draft_key), None)
            root = ((chat or {}).get('project_root')
                    or host.pending_project_root)
            restored, warnings = restore_context_files(root, files)
            if restored:
                self.context_drafts[draft_key] = restored
            if warnings:
                self._record_diagnostic(
                    'Attachment draft restored with warnings',
                    {'chat': draft_key or 'new', 'warnings': warnings})
        host.chat_page_feature.composer.setPlainText(self.drafts.get(None, ''))
        self.actions.refresh_project_choices(host.pending_project_root)
        connection_id, model = self.actions.default_chat_model()
        profile = next((p for p in self.connections
                        if p.get("id") == connection_id), None)
        if profile is not None and model:
            # Seed the per-connection preference so an older saved default
            # survives switching connections after this upgrade.
            profile["chat_default_model"] = model
        self.actions.preset_chat_model(connection_id, model, save=False)
        self.actions.navigate('Dashboard')
        self.actions.refresh_attachment_chips(False)
        host._product_ready = True
        # Startup opens only the main window. Secondary windows such as File
        # Viewer stay closed until the reader explicitly reopens them; their
        # saved state is still persisted for the next explicit open.
        if recovered:
            self._save_data()

    def _new_chat(self):
        host = self.host
        root = self.current_project_root()
        if host.active_chat_id is None and hasattr(host.chat_page_feature, 'composer'):
            self.settings.setdefault('project_drafts', {})[root] = {
                'text': host.chat_page_feature.composer.toPlainText(),
                'files': context_files_metadata(self.context_drafts.get(None, []))}
        ready = host._product_ready
        host._product_ready = False
        try:
            self.host.chat_page_feature.new_chat()
        finally:
            host._product_ready = ready
        if root:
            host.pending_project_root = root
            self.actions.refresh_project_choices(root)
        self._save_data()

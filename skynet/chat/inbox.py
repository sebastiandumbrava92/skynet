"""Steering and OpenCode inbox delivery.

This controller owns inbox admission, local fallback, delivery-state updates,
and the steering split. State, view actions, and persistence are injected.
"""

import time
import uuid
from copy import deepcopy

from skynet.domain import Message
from skynet.domain.chat_data import (
    compact_message_for_storage,
    user_message_content,
)
from skynet.domain.status import TOOL_ACTIVE_STATES, InboxStatus
from skynet.providers import OpenCodeInboxWorker

# A queued inbox message is still waiting to become part of the transcript.
# While in one of these states it belongs in the queue surface, not between the
# active user turn and the assistant's work.
PENDING_QUEUE_STATUSES = frozenset({
    InboxStatus.SUBMITTING,
    InboxStatus.WAITING,
})


def is_queue_message(message):
    """Return whether ``message`` is an OpenCode queued (not steering) input."""
    return (_message_value(message, 'role', 'user') == 'user'
            and _message_value(message, 'inbox_delivery') == 'queue')


def is_pending_queue_message(message):
    """Return whether a queued input has not been delivered to OpenCode yet."""
    return (is_queue_message(message)
            and _message_value(message, 'inbox_status') in PENDING_QUEUE_STATUSES)


def is_cancelled_queue_message(message):
    """Return whether a queued input was cancelled before delivery."""
    return (is_queue_message(message)
            and _message_value(message, 'inbox_status') == 'cancelled')


def _message_value(message, key, default=None):
    """Read one field from a message dict or a domain record."""
    if isinstance(message, dict):
        return message.get(key, default)
    value = getattr(message, key, None)
    if value is not None:
        return value
    extra = getattr(message, 'extra', None)
    if isinstance(extra, dict):
        return extra.get(key, default)
    return default


class InboxController:
    """Manage one application's OpenCode inbox without a window dependency."""

    def __init__(
        self, *, chats, requests, conversations, settings, queue, context_drafts,
        request_for_chat, active_chat_id, request_text, clear_request_text,
        close_timeline_step, save, clear_composer, render_chat, refresh_queue,
        render_chat_list, render_dashboard, start_worker, show_status,
        dispatch_queued_later, cancel_message, submission_workers=None,
        event_cache=None, worker_factory=None,
    ):
        self.chats = chats
        self.requests = requests
        self.conversations = conversations
        self.settings = settings
        self.queue = queue
        self.context_drafts = context_drafts
        self.request_for_chat = request_for_chat
        self.active_chat_id = active_chat_id
        self.request_text = request_text
        self.clear_request_text = clear_request_text
        self.close_timeline_step = close_timeline_step
        self.save = save
        self.clear_composer = clear_composer
        self.render_chat = render_chat
        self.refresh_queue = refresh_queue
        self.render_chat_list = render_chat_list
        self.render_dashboard = render_dashboard
        self.start_worker = start_worker
        self.show_status = show_status
        self.dispatch_queued_later = dispatch_queued_later
        self.cancel_message = cancel_message
        self.submission_workers = submission_workers if submission_workers is not None else {}
        self.event_cache = event_cache if event_cache is not None else {}
        self.worker_factory = worker_factory if worker_factory is not None else OpenCodeInboxWorker

    def submit(self, chat, profile, text, files, delivery, source='composer'):
        session_id = chat.get('opencode_session_id')
        if not session_id:
            self.show_status('OpenCode session is not ready for steering.', 5000)
            return
        message = {
            'role': 'user', 'content': text, 'connection_id': profile['id'],
            'connection_name': profile.get('name', 'OpenCode Local'),
            'model': chat.get('model', ''), 'created': time.time(),
            'inbox_delivery': delivery, 'inbox_status': 'submitting',
            'inbox_submission_id': str(uuid.uuid4()), 'inbox_session_id': session_id,
            'inbox_original_text': text, 'local_message_id': str(uuid.uuid4()),
        }
        if files:
            message['context_files'] = deepcopy(files)
        if delivery == 'steer':
            _, request = self.request_for_chat(chat['id'])
            if request:
                self.split_response_at_steering(chat, request)
        self.conversations.append_message(chat['id'], message)
        self.conversations.update(chat['id'], updated=message['created'])
        self.context_drafts.pop(chat['id'], None)
        if source == 'composer' and self.active_chat_id() == chat['id']:
            self.clear_composer()
        self.save()
        if self.active_chat_id() == chat['id']:
            self.render_chat()
            self.refresh_queue()
        self.render_chat_list()
        self.render_dashboard()
        proxy_url = str(self.settings.get('proxy_url', '') or '')
        worker_kwargs = {'files': []}
        if proxy_url:
            worker_kwargs['proxy_url'] = proxy_url
        worker = self.worker_factory(
            profile, message['inbox_submission_id'], session_id,
            user_message_content(message), delivery, **worker_kwargs)
        worker.signals.inbox_admitted.connect(self.on_admitted)
        worker.signals.failed.connect(self.on_failed)
        self.submission_workers[message['inbox_submission_id']] = worker
        self.start_worker(worker)
        return True

    def split_response_at_steering(self, chat, request):
        """Keep output already shown before a newly submitted steering message."""
        active_states = TOOL_ACTIVE_STATES
        completed_events = [deepcopy(event) for event in request.get('tool_events', [])
                            if event.get('state') not in active_states]
        previous_steps = []
        continuing_steps = []
        for step in request.get('execution_steps', []):
            previous = deepcopy(step)
            if step.get('kind') == 'tools':
                previous['events'] = [deepcopy(event) for event in step.get('events', [])
                                      if event.get('state') not in active_states]
                continuing = deepcopy(step)
                continuing['events'] = [deepcopy(event) for event in step.get('events', [])
                                        if event.get('state') in active_states]
                if continuing['events']:
                    continuing_steps.append(continuing)
                if not previous['events']:
                    continue
            previous_steps.append(previous)
        if not (self.request_text(request) or self.request_text(request, 'thinking')
                or completed_events or previous_steps):
            return
        self.close_timeline_step(previous_steps)
        segment = {
            'role': 'assistant', 'content': self.request_text(request),
            'thinking': self.request_text(request, 'thinking'),
            'connection_id': request.get('connection_id', ''),
            'connection_name': request.get('connection_name', ''),
            'model': request.get('model', ''), 'created': time.time(),
        }
        if previous_steps:
            segment['execution_steps'] = previous_steps
        if completed_events:
            segment['tool_events'] = completed_events
        compact_message_for_storage(segment)
        self.conversations.append_message(
            chat['id'], Message.from_dict(segment).to_dict())
        self.clear_request_text(request, 'content')
        self.clear_request_text(request, 'thinking')
        request['execution_steps'] = continuing_steps
        request['tool_events'] = [event for event in request.get('tool_events', [])
                                  if event.get('state') in active_states]
        # The output above is now part of the transcript. If the turn ends
        # before producing anything else, finalization must not add an empty
        # assistant message below the steering prompt.
        request['steering_saved'] = True

    def find_message(self, submission_id):
        for chat in self.chats:
            for message in chat.get('messages', []):
                if message.get('inbox_submission_id') == submission_id:
                    return chat, message
        return None, None

    def on_admitted(self, submission_id, result):
        chat, message = self.find_message(submission_id)
        if not chat or not message:
            self.submission_workers.pop(submission_id, None)
            return
        payload = result.get('data') if isinstance(result, dict) else None
        payload = payload if isinstance(payload, dict) else result if isinstance(result, dict) else {}
        item_id = payload.get('id') or payload.get('messageID')
        if not item_id:
            self.on_failed(
                submission_id, 'OpenCode accepted the request but returned no inbox item ID.')
            return
        cancelled = message.get('inbox_status') == 'cancelled'
        fields = {
            'inbox_id': str(item_id),
            'server_message_id': str(item_id),
        }
        if not cancelled and message.get('inbox_status') != 'delivered':
            fields['inbox_status'] = 'waiting'
        self.conversations.update_message(chat['id'], message, **fields)
        self.save()
        if self.active_chat_id() == chat['id']:
            self.render_chat()
            self.refresh_queue()
        self.render_dashboard()
        cached = self.event_cache.pop(str(item_id), None)
        if cached:
            self.apply_event(chat, message, cached)
        self.submission_workers.pop(submission_id, None)
        if cancelled:
            # The user cancelled while the admission request was in flight. The
            # item now exists on the server, so remove it there as well.
            cancel = self.cancel_message
            if cancel is not None:
                cancel(message)

    def on_failed(self, submission_id, error):
        chat, message = self.find_message(submission_id)
        if not chat or not message:
            self.submission_workers.pop(submission_id, None)
            return
        if message.get('inbox_status') in ('cancelled', 'delivered'):
            self.submission_workers.pop(submission_id, None)
            return
        lower_error = str(error).lower()
        unsupported_delivery = ('http 400' in lower_error and 'delivery' in lower_error
                               and any(term in lower_error for term in
                                       ('unknown', 'unexpected', 'unsupported', 'invalid field', 'not allowed')))
        if unsupported_delivery:
            self.conversations.update_message(
                chat['id'], message, inbox_status='local_queue',
                inbox_error='OpenCode inbox delivery is unavailable; queued locally.')
            item = {
                'chat_id': chat['id'], 'text': message.get('inbox_original_text', message.get('content', '')),
                'files': deepcopy(message.get('context_files', [])),
                'connection_id': message.get('connection_id', chat.get('connection_id', '')),
                'model': message.get('model', chat.get('model', '')),
                'project_root': chat.get('project_root', ''),
                'thinking': bool(self.settings.get('thinking', True)),
                'reuse_message_id': message.get('local_message_id'),
                'queued_at': time.monotonic(),
            }
            self.queue.enqueue(chat['id'], item)
            self.refresh_queue()
            if not self.request_for_chat(chat['id'])[0]:
                self.dispatch_queued_later(chat['id'])
        else:
            self.conversations.update_message(
                chat['id'], message, inbox_status='failed',
                inbox_error=str(error))
        self.save()
        if self.active_chat_id() == chat['id']:
            self.render_chat()
            self.refresh_queue()
        self.render_dashboard()
        self.submission_workers.pop(submission_id, None)

    def on_event(self, request_id, event):
        if not isinstance(event, dict):
            return
        data = event.get('data', event.get('properties'))
        data = data if isinstance(data, dict) else {}
        nested = data.get('item') or data.get('inbox')
        if isinstance(nested, dict):
            data = dict(data, **nested)
        session_id = data.get('sessionID') or data.get('sessionId')
        request = self.requests.get(request_id) or {}
        chat = next((item for item in self.chats
                     if item['id'] == request.get('chat_id')), None)
        if chat is None and session_id:
            chat = next((item for item in self.chats
                         if item.get('opencode_session_id') == session_id), None)
        if not chat:
            return
        if session_id and session_id != chat.get('opencode_session_id'):
            return
        item_id = data.get('inboxID') or data.get('messageID') or data.get('id')
        if not item_id:
            return
        message = next((item for item in chat.get('messages', [])
                        if str(item.get('inbox_id') or item.get('server_message_id') or '')
                        == str(item_id)), None)
        if message is None:
            cache = self.event_cache
            if len(cache) >= 256 and str(item_id) not in cache:
                cache.pop(next(iter(cache)))
            cache[str(item_id)] = event
            return
        self.apply_event(chat, message, event)

    def on_snapshot(self, request_id, items):
        request = self.requests.get(request_id) or {}
        chat = next((item for item in self.chats
                     if item['id'] == request.get('chat_id')), None)
        if not chat:
            return
        pending = {str(item.get('id')): item for item in items
                   if isinstance(item, dict) and item.get('id')}
        changed = False
        for message in chat.get('messages', []):
            item_id = str(message.get('inbox_id') or message.get('server_message_id') or '')
            item = pending.get(item_id)
            if (not item or message.get('role') != 'user'
                    or message.get('inbox_status') in ('delivered', 'cancelled')):
                continue
            fields = {'inbox_id': item_id, 'inbox_status': 'waiting'}
            if item.get('delivery') in ('steer', 'queue'):
                fields['inbox_delivery'] = item['delivery']
            self.conversations.update_message(chat['id'], message, **fields)
            changed = True
        if changed:
            self.save()
            if self.active_chat_id() == chat['id']:
                self.render_chat()
                self.refresh_queue()
            self.render_dashboard()

    def split_response_before_message(self, chat, request, message):
        """Keep prior output above a newly delivered queued prompt."""
        messages = chat.get("messages", [])
        index = next((position for position, item in enumerate(messages)
                      if item is message), None)
        if index is None:
            return False
        messages.pop(index)
        previous_count = len(messages)
        self.split_response_at_steering(chat, request)
        segment = None
        if len(messages) > previous_count:
            segment = messages.pop()
        insert_at = index
        if segment is not None:
            messages.insert(insert_at, segment)
            insert_at += 1
        messages.insert(insert_at, message)
        self.conversations.replace_messages(chat["id"], messages)
        return segment is not None

    def remove_queued_message(self, chat, message):
        """Remove a queued prompt that will never enter the transcript."""
        messages = chat.get('messages', [])
        index = next((position for position, item in enumerate(messages)
                      if item is message), None)
        if index is None:
            return False
        self.conversations.pop_message_at(chat['id'], index)
        return True

    def apply_event(self, chat, message, event):
        event_type = event.get('type')
        previous_status = message.get('inbox_status')
        status = {
            'session.inbox.enqueued': 'waiting',
            'session.inbox.delivered': 'delivered',
            'session.inbox.cancelled': 'cancelled',
        }.get(event_type)
        data = event.get('data', event.get('properties'))
        data = data if isinstance(data, dict) else {}
        nested = data.get('item') or data.get('inbox')
        if isinstance(nested, dict):
            data = dict(data, **nested)
        if previous_status == 'delivered':
            return
        if (
            previous_status == 'cancelled'
            and event_type not in (
                'session.inbox.delivered',
                'session.inbox.cancelled',
                'session.inbox.cancel_failed',
            )
        ):
            return
        if event_type == 'session.inbox.cancelled' and is_queue_message(message):
            # A queued prompt was cancelled before it became a turn, so it must
            # leave both the queue and the transcript. Keeping the optimistic
            # record until this confirmation lets a failed cancellation restore
            # the prompt in the queue.
            self.remove_queued_message(chat, message)
            self.save()
            if self.active_chat_id() == chat['id']:
                self.render_chat()
                self.refresh_queue()
            self.render_dashboard()
            return
        if (event_type == 'session.inbox.delivered'
                and previous_status not in ('delivered', 'cancelled')
                and message.get('inbox_delivery') == 'queue'):
            # A queued prompt becomes the next turn when the server delivers it.
            # Preserve the previous turn's streamed output above the prompt so
            # the queued message cannot end up under its own response.
            _request_id, request = self.request_for_chat(chat['id'])
            if request:
                self.split_response_before_message(chat, request, message)
            self.conversations.update_message(
                chat['id'], message, remove=('inbox_delivery',))
        if event_type == 'session.inbox.delivery.changed':
            delivery = data.get('delivery')
            if delivery in ('steer', 'queue'):
                self.conversations.update_message(
                    chat['id'], message, inbox_delivery=delivery)
                status = 'waiting'
        if event_type == 'session.inbox.cancel_failed':
            # The optimistic local removal failed; put the item back in the queue.
            self.conversations.update_message(
                chat['id'], message, inbox_status='waiting',
                inbox_error=(
                    data.get('error') or 'Could not cancel the queued message.'))
            status = 'waiting'
        if status:
            self.conversations.update_message(
                chat['id'], message, inbox_status=status)
            self.save()
            if self.active_chat_id() == chat['id']:
                self.render_chat()
                self.refresh_queue()
            self.render_dashboard()

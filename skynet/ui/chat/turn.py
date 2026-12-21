"""Chat turn navigation and minimap helpers."""

from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import QPoint, QTimer

from skynet.chat import is_cancelled_queue_message, is_pending_queue_message
from skynet.domain.chat_data import thinking_for_message

# Keep the minimap to the newest disk page for paged transcripts. Asking for a
# wider window materializes every page of shorter conversations on first open.
MINIMAP_PAGED_MESSAGES = 32


class ChatTurnMixin:
    @staticmethod
    def _turn_prompt(message):
        content = message.get('content') if isinstance(message, dict) else ''
        if isinstance(content, list):
            content = ' '.join(part for part in content if isinstance(part, str))
        return str(content or '').strip()

    @staticmethod
    def _turn_content_length(message):
        content = message.get('content') if isinstance(message, dict) else ''
        if isinstance(content, list):
            return sum(len(part) for part in content if isinstance(part, str))
        return len(str(content or ''))

    @staticmethod
    def _turn_tool_count(message):
        steps = message.get('execution_steps') if isinstance(message, dict) else None
        count = 0
        if isinstance(steps, list):
            for step in steps:
                if not isinstance(step, dict) or step.get('kind') != 'tools':
                    continue
                events = step.get('events')
                if isinstance(events, list):
                    count += len(events)
        if count:
            return count
        events = message.get('tool_events') if isinstance(message, dict) else None
        return len(events) if isinstance(events, list) else 0

    @staticmethod
    def _turn_elapsed(message):
        metrics = message.get('metrics') if isinstance(message, dict) else None
        value = metrics.get('elapsed_seconds') if isinstance(metrics, dict) else None
        if (isinstance(value, (int, float)) and not isinstance(value, bool)
                and value >= 0):
            return float(value)
        return 0.0

    @classmethod
    def _merge_turn_message(cls, turn, message):
        status = message.get('status')
        if message.get('error') or status == 'failed':
            turn['status'] = 'failed'
        elif status == 'stopped' and turn['status'] != 'failed':
            turn['status'] = 'stopped'
        if not turn['model']:
            turn['model'] = str(message.get('model') or '')
        tools = cls._turn_tool_count(message)
        content = cls._turn_content_length(message)
        thinking = len(thinking_for_message(message))
        turn['tools'] += tools
        turn['reply_chars'] += content
        turn['weight'] += content + thinking + 80 * tools
        turn['elapsed'] += cls._turn_elapsed(message)

    def _turn_rows(self, messages, running, base_index=0):
        """Build minimap rows from transcript messages.

        ``base_index`` is the transcript ordinal of the first supplied
        message. Paged transcripts pass a trailing window as a plain list, so
        without the offset every vertex would be addressed relative to the
        window instead of the conversation.

        Pending queued prompts are not part of the rendered transcript yet, so
        they must not become click targets or claim the live response. Once a
        queued prompt is delivered it is included like any other user turn.
        """
        turns = []
        current = None
        for local_index, message in enumerate(messages or ()):
            if not isinstance(message, dict):
                continue
            index = base_index + local_index
            if (is_pending_queue_message(message)
                    or is_cancelled_queue_message(message)):
                continue
            role = message.get('role')
            if role == 'user':
                inbox_status = message.get('inbox_status')
                current = {
                    'index': index,
                    'prompt': self._turn_prompt(message),
                    'time': self._message_time_text(message.get('created')),
                    'status': 'failed' if inbox_status == 'failed' else '',
                    'running': False,
                    'tools': 0,
                    'attachments': bool(message.get('context_files')),
                    'model': str(message.get('model') or ''),
                    'reply_chars': 0,
                    'weight': 0,
                    'elapsed': 0.0,
                }
                turns.append(current)
                continue
            if role == 'assistant' and current is not None:
                self._merge_turn_message(current, message)
        if running and turns:
            # Pending queue entries were skipped above, so the last row is the
            # rendered prompt that owns the live response.
            turns[-1]['running'] = True
        return turns

    @staticmethod
    def _turn_cache_signature(messages):
        """Capture state that changes minimap rows but not the chat signature."""
        return tuple(
            (index, message.get('inbox_delivery'),
             message.get('inbox_status'), message.get('inbox_error'))
            for index, message in enumerate(messages or ())
            if (isinstance(message, dict)
                and message.get('role') == 'user'
                and any(key in message for key in (
                    'inbox_delivery', 'inbox_status', 'inbox_error'))))

    def _sync_turn_minimap_draft(self, *_args):
        minimap = getattr(self.host, 'turn_minimap', None)
        if minimap is None:
            return
        minimap.set_draft_active(bool(self.host.composer.toPlainText().strip()))

    def _note_turn_minimap_activity(self, request):
        host = self.host
        if not isinstance(request, Mapping) or request.get('chat_id') != host.active_chat_id:
            return
        minimap = getattr(self, 'turn_minimap', None)
        if minimap is None:
            return
        content = self.actions.request_text(request)
        thinking = self.actions.request_text(request, 'thinking')
        tools = request.get('tool_events') or []
        if not (content or thinking or tools):
            return
        size = len(content) + len(thinking) + 80 * len(tools)
        minimap.note_response_activity(size)

    def _sync_turn_minimap(self):
        minimap = getattr(self, 'turn_minimap', None)
        if minimap is None:
            return
        chat = self.active_chat()
        messages = (chat or {}).get('messages', [])
        window_start = 0
        window = getattr(messages, "window", None)
        if callable(window):
            total = len(messages)
            window_start = max(0, total - MINIMAP_PAGED_MESSAGES)
            messages = window(window_start, total)
        _request_id, request = (
            self.request_for_chat(chat['id']) if chat else (None, None))
        running = bool(request and request.get('kind') in ('chat', 'watch'))
        minimap.set_chat_id(chat['id'] if chat else None)
        minimap.set_draft_active(bool(self.composer.toPlainText().strip()))
        cache = getattr(self, '_minimap_turns_cache', None)
        if cache is None:
            cache = {}
            self._minimap_turns_cache = cache
        turns = None
        cache_key = None
        if chat:
            cache_key = (
                self._chat_view_signature(chat), running,
                len(self.queue.items(chat['id'])),
                self._turn_cache_signature(messages), window_start,
            )
            cached = cache.get(chat['id'])
            if cached is not None and cached[0] == cache_key:
                turns = cached[1]
        if turns is None:
            turns = self._turn_rows(messages, running, base_index=window_start)
            if chat:
                cache[chat['id']] = (cache_key, turns)
                while len(cache) > 32:
                    cache.pop(next(iter(cache)))
        minimap.set_turns(turns)
        self._refresh_turn_minimap_geometry()
        # Frame geometry is only final after the layout pass; refresh once the
        # event loop has caught up so the strip and viewport marker are accurate.
        QTimer.singleShot(0, self.parent, self._refresh_turn_minimap_geometry)

    def _refresh_turn_minimap_geometry(self):
        minimap = getattr(self, 'turn_minimap', None)
        if minimap is None:
            return
        minimap.reposition()
        self._update_turn_minimap_viewport()

    def _visible_message_range(self):
        viewport = self.chat_scroll.viewport()
        bottom = viewport.height()
        first = None
        last = None
        for index, widget in self._message_frames.items():
            try:
                top = widget.mapTo(viewport, QPoint(0, 0)).y()
                height = widget.height()
            except RuntimeError:
                continue
            if top + height <= 0 or top >= bottom:
                continue
            first = index if first is None else min(first, index)
            last = index if last is None else max(last, index)
        return first, last


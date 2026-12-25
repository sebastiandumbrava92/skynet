"""Active conversation cards and attention states for the dashboard.

The dashboard's conversation list answers "what did I work on?".  This widget
answers the operator questions: what is running, what needs me, and what just
finished.  It intentionally reads the same request/queue/subagent state used by
the chat runtime so the two surfaces cannot drift apart.
"""

import time
from collections.abc import Mapping

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from skynet.domain.chat_data import (
    model_context_limit,
)
from skynet.domain.status import SUBAGENT_ACTIVE_STATUSES as _ACTIVE_SUBAGENT
from skynet.settings import is_opencode_agent_provider
from skynet.ui.shared.widgets.activity import _relative_text
from skynet.ui.shared.widgets.components import badge, label

_SUBAGENT_LABELS = {
    'starting': 'starting',
    'running': 'running',
    'waiting_for_approval': 'needs approval',
    'completed': 'done',
    'failed': 'failed',
    'cancelled': 'cancelled',
    'interrupted': 'interrupted',
    'server_maybe_running': 'on server',
    'unavailable': 'unavailable',
}


from skynet.ui.shared.widgets.dashboard_card_widgets import (
    ActiveConversationCard,
    AttentionCard,
    _elapsed_text,
    _project_name,
)


class DashboardCards(QWidget):
    """Dashboard attention, live conversations, and session counts."""

    def __init__(self, host, parent=None, *, actions=None):
        super().__init__(parent)
        self.host, self.actions = host, actions
        self._lanes = {}
        self._attention = {}
        self._last_lanes = ()
        self._last_chat_titles = {}
        self._last_columns = 0
        self.setObjectName('dashboardLiveCards')
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.refresh)
        self._build()

    # -- construction -------------------------------------------------
    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        self.header_title = label('Active conversations', 'dashboardLiveTitle')
        header.addWidget(self.header_title)
        self.count_badge = badge('0')
        self.count_badge.setObjectName('sessionCount')
        header.addWidget(self.count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch(1)
        layout.addLayout(header)

        self.attention_frame = QFrame()
        self.attention_frame.setObjectName('dashboardAttention')
        attention = QVBoxLayout(self.attention_frame)
        attention.setContentsMargins(0, 0, 0, 0)
        attention.setSpacing(6)
        attention_head = QHBoxLayout()
        attention_head.setSpacing(7)
        attention_head.addWidget(label('NEEDS YOU', 'dashboardAttentionHeading'))
        self.attention_count = badge('0', 'warn')
        attention_head.addWidget(self.attention_count, 0, Qt.AlignmentFlag.AlignVCenter)
        attention_head.addStretch(1)
        attention.addLayout(attention_head)
        self.attention_rows = QVBoxLayout()
        self.attention_rows.setSpacing(6)
        attention.addLayout(self.attention_rows)
        self.attention_frame.hide()
        layout.addWidget(self.attention_frame)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(14)
        main = QWidget()
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(8)
        self.lanes_host = QWidget()
        self.lane_grid = QGridLayout(self.lanes_host)
        self.lane_grid.setContentsMargins(0, 0, 0, 0)
        self.lane_grid.setHorizontalSpacing(10)
        self.lane_grid.setVerticalSpacing(10)
        main_layout.addWidget(self.lanes_host)
        self.lanes_empty = label('No active conversations.', 'dashboardLiveEmpty')
        self.lanes_empty.hide()
        main_layout.addWidget(self.lanes_empty)
        main_layout.addStretch(1)
        body.addWidget(main, 1)
        layout.addLayout(body)

    # -- data ---------------------------------------------------------
    def _lane_columns(self):
        available = self.width() - 20
        return 2 if available >= 560 else 1

    def _collect_lanes(self):
        host = self.host
        queue = getattr(host, 'queue', None)
        chat_by_id = {chat.get('id'): chat for chat in getattr(host, 'chats', [])
                      if isinstance(chat, dict)}
        ids = {request.get('chat_id') for request in getattr(host, 'requests', {}).values()
               if isinstance(request, Mapping)}
        if queue is not None:
            ids.update(chat_id for chat_id, items in getattr(queue, 'queues', {}).items()
                       if items)
        now = time.monotonic()
        lanes = []
        for chat_id in ids:
            chat = chat_by_id.get(chat_id)
            if not chat or chat.get('archived'):
                continue
            request_id, request = self.actions.request_for_chat(chat_id)
            queue_count = len(queue.items(chat_id)) if queue is not None else 0
            if request is None and not queue_count:
                continue
            lanes.append(self._active_lane(
                host, chat, request, request_id, queue_count, now))
        lanes.extend(self._failure_lanes(chat_by_id, set(ids)))
        priority = {'attention': 0, 'running': 1, 'queued': 2}
        lanes.sort(key=lambda lane: (
            priority.get(lane['state'], 3),
            -(lane['elapsed'] or 0),
            lane['title'].lower()))
        return lanes, chat_by_id

    def _active_lane(self, host, chat, request, request_id, queue_count, now):
        chat_id = chat.get('id')
        forms = bool(request and request.get('forms'))
        approval = bool(request and request.get('awaiting_approval'))
        if forms or approval:
            state = 'attention'
            state_label = 'Needs answer' if forms else 'Needs approval'
            attention_title = ('Question needs an answer' if forms
                               else 'Action needs approval')
            attention_variant = 'form' if forms else 'approval'
        elif request is not None:
            kind = request.get('kind')
            state = 'running'
            state_label = ('Following' if kind == 'watch'
                           else 'Compacting' if kind == 'compact' else 'Running')
            attention_title = ''
            attention_variant = ''
        else:
            state = 'queued'
            state_label = 'Queued'
            attention_title = ''
            attention_variant = ''
        started = request.get('started_at') if request else None
        elapsed = (max(0, now - started)
                   if isinstance(started, (int, float))
                   and not isinstance(started, bool) else None)
        model = str((request or {}).get('model') or chat.get('model')
                    or chat.get('connection_name') or '')
        project = _project_name(chat)
        meta_parts = [part for part in (model, project, _elapsed_text(elapsed)) if part]
        if request is not None:
            activity = ('Following live session' if request.get('kind') == 'watch'
                        else self.actions.response_activity(request))
        else:
            activity = (f"{queue_count} message{'s' if queue_count != 1 else ''} queued")
        values = host.chat_runtime_feature.context_usage_values(request) if request else None
        if values is not None:
            context_text, context_percent = f'Context {values[0]}', values[1]
        else:
            context_text, context_percent = self._context(host, chat, request)
        subagents = self._subagents(host, chat, request)
        connection_id, _model = self.actions.chat_context(chat)
        profile = next((item for item in host.connections
                        if item.get('id') == connection_id), {})
        opencode = bool(request and chat.get('opencode_session_id')
                        and is_opencode_agent_provider(profile))
        delivery = ('steer' if opencode else 'queue' if request else 'prompt')
        status = self.actions.chat_job_status(chat_id) or state_label
        return {
            'id': chat_id,
            'title': str(chat.get('title') or 'New chat'),
            'request_id': request_id,
            'request': request,
            'state': state,
            'state_label': state_label,
            'attention_title': attention_title,
            'attention_variant': attention_variant,
            'elapsed': elapsed,
            'meta': '  ·  '.join(meta_parts),
            'activity': activity,
            'context_text': context_text,
            'context_percent': context_percent,
            'subagents': subagents,
            'queue_count': queue_count,
            'delivery': delivery,
            'tooltip': f"{status}\n{chat.get('title') or 'New chat'}"
                       + (f"\n{activity}" if activity else ''),
        }

    def _failure_lanes(self, chat_by_id, active_ids):
        # A failed run is no longer in host.requests, but it still needs a
        # human. Surface recent failures alongside live blockers without
        # duplicating a chat that has already been restarted.
        lanes = []
        seen_failures = set()
        for event in self._events():
            if event.get('kind') != 'finished':
                continue
            if event.get('variant') not in ('failed', 'disconnected'):
                continue
            chat_id = str(event.get('chat_id') or '')
            if (not chat_id or chat_id in active_ids or chat_id in seen_failures):
                continue
            chat = chat_by_id.get(chat_id)
            if not chat or chat.get('archived'):
                continue
            created = event.get('created')
            if not isinstance(created, (int, float)) or isinstance(created, bool):
                continue
            age = max(0, time.time() - created)
            if age > 15 * 60:
                continue
            seen_failures.add(chat_id)
            lanes.append(self._failure_lane(event, chat, age, created))
            if len(seen_failures) >= 3:
                break
        return lanes

    def _failure_lane(self, event, chat, age, created):
        model = str(event.get('model') or chat.get('model')
                    or chat.get('connection_name') or '')
        meta_parts = [part for part in (model, _relative_text(created)) if part]
        return {
            'id': str(event.get('chat_id') or ''),
            'title': str(chat.get('title') or 'New chat'),
            'request_id': None,
            'request': None,
            'state': 'attention',
            'state_label': 'Failed',
            'attention_title': str(event.get('title') or 'Request failed'),
            'attention_variant': 'failure',
            'elapsed': age,
            'meta': '  ·  '.join(meta_parts),
            'activity': 'Open the conversation to review the error.',
            'context_text': '',
            'context_percent': None,
            'subagents': [],
            'queue_count': 0,
            'delivery': 'prompt',
            'tooltip': f"{event.get('title') or 'Request failed'}\n"
                       f"{chat.get('title') or 'New chat'}",
        }

    def _context(self, host, chat, request):
        tokens = None
        if request is not None:
            metrics = request.get('metrics')
            if isinstance(metrics, dict):
                value = metrics.get('context_tokens')
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    tokens = value
        if tokens is None:
            tokens = self.actions.last_context_tokens(chat)
        if tokens is None:
            return '', None
        connection_id, model = self.actions.chat_context(chat)
        profile = next((item for item in host.connections
                        if item.get('id') == connection_id), None)
        limit = model_context_limit(profile, model)
        if limit:
            percent = max(0, min(100, round(tokens / max(1, limit) * 100)))
            return f'Context {tokens:,} tokens {percent}%', percent
        return f'Context {tokens:,} tokens', None

    @staticmethod
    def _subagents(host, chat, request):
        states = {}
        sources = (
            (request or {}).get('subagents') or {},
            (getattr(host, 'subagent_follows', {}) or {}).get(chat.get('id')) or {},
            chat.get('subagents') or {},
        )
        for source in sources:
            if not isinstance(source, dict):
                continue
            for session_id, state in source.items():
                if isinstance(session_id, str) and isinstance(state, dict):
                    states[session_id] = state
        rows = []
        for state in states.values():
            title = str(state.get('title') or 'Subagent').splitlines()[0]
            agent = str(state.get('agent') or 'agent')
            status = str(state.get('status') or 'running')
            started = state.get('started')
            finished = state.get('finished')
            seconds = None
            if isinstance(started, (int, float)) and not isinstance(started, bool):
                end = finished if (isinstance(finished, (int, float))
                                   and not isinstance(finished, bool)) else time.time()
                seconds = max(0, end - started)
            rows.append({
                'title': title[:48] + ('…' if len(title) > 48 else ''),
                'agent': agent,
                'state': _SUBAGENT_LABELS.get(status, status.replace('_', ' ')),
                'status': status,
                'elapsed': _elapsed_text(seconds),
            })
        rows.sort(key=lambda row: (row['status'] not in _ACTIVE_SUBAGENT,
                                   -(len(row['title']))))
        return rows

    def _events(self):
        events = self.host.activity_events
        if not isinstance(events, list):
            return []
        return [event for event in events[:12] if isinstance(event, dict)]

    # -- sync ---------------------------------------------------------
    def refresh(self, force=False):
        lanes, chat_titles = self._collect_lanes()
        self._last_lanes = lanes
        self._last_chat_titles = chat_titles
        should_show = bool(lanes)
        # Track explicit visibility rather than effective visibility. While the
        # dashboard is off-screen ``isVisible()`` is already False, so comparing
        # against it skips hiding the widget and its stale cards reappear when
        # the page is shown again. Always reconcile children for the same
        # reason: a finished lane must be removed even if the page is hidden.
        self.setVisible(should_show)
        self._sync_header(lanes)
        self._sync_attention(lanes)
        self._sync_lanes(lanes)
        if should_show and self.isVisible():
            if not self._timer.isActive():
                self._timer.start()
        elif self._timer.isActive():
            self._timer.stop()

    def _sync_header(self, lanes):
        self.count_badge.setText(str(len(lanes)))
        self.header_title.setText('Active conversations' if lanes else 'Recently completed')

    def _open_chat_at_bottom(self, chat_id):
        loader = getattr(self.actions, 'load_chat_at_bottom', None)
        if callable(loader):
            loader(chat_id)
        else:
            self.actions.load_chat(chat_id)

    def _sync_attention(self, lanes):
        blocking = {lane['id']: lane for lane in lanes
                    if lane['state'] == 'attention'}
        for chat_id in list(self._attention):
            if chat_id not in blocking:
                card = self._attention.pop(chat_id)
                self.attention_rows.removeWidget(card)
                card.hide()
                card.deleteLater()
        for chat_id, lane in blocking.items():
            card = self._attention.get(chat_id)
            if card is None:
                card = AttentionCard()
                card.review_requested.connect(self._open_chat_at_bottom)
                card.stop_requested.connect(self.host.dashboard_feature.stop_dashboard_chat)
                self._attention[chat_id] = card
            card.update_item(lane)
            if card.parentWidget() is None:
                self.attention_rows.addWidget(card)
        self.attention_count.setText(str(len(blocking)))
        self.attention_frame.setVisible(bool(blocking))

    def _sync_lanes(self, lanes):
        # Blocking lanes already have a row in the attention queue above. Keep
        # that row as the single representation so the board does not show the
        # same agent twice.
        grid_lanes = [lane for lane in lanes if lane['state'] != 'attention']
        wanted = {lane['id']: lane for lane in grid_lanes}
        for chat_id in list(self._lanes):
            if chat_id not in wanted:
                card = self._lanes.pop(chat_id)
                card.hide()
                card.deleteLater()
        while self.lane_grid.count():
            self.lane_grid.takeAt(0)
        columns = self._lane_columns()
        self._last_columns = columns
        for index, lane in enumerate(grid_lanes):
            card = self._lanes.get(lane['id'])
            if card is None:
                card = ActiveConversationCard()
                card.open_requested.connect(self._open_chat_at_bottom)
                card.stop_requested.connect(self.host.dashboard_feature.stop_dashboard_chat)
                card.steer_requested.connect(self._steer)
                card.composer.setPlainText(self._drafts().get(lane['id'], ''))
                card.composer.textChanged.connect(
                    lambda cid=lane['id'], editor=card.composer:
                        self._drafts().__setitem__(cid, editor.toPlainText()))
                self._lanes[lane['id']] = card
            card.update_lane(lane)
            if lane['request_id'] is not None:
                self.host.live_views.set(
                    lane['request_id'], 'dashboard_active_context_tracker',
                    (card.context_label, card.context_meter, card.context_row))
            self.lane_grid.addWidget(card, index // columns, index % columns)
        for column in range(columns):
            self.lane_grid.setColumnStretch(column, 1)
        self.lanes_host.setVisible(bool(grid_lanes))
        self.lanes_empty.setText(
            'Everything in flight is waiting on you.' if lanes and not grid_lanes
            else 'No agents are flying right now.')
        self.lanes_empty.setVisible(not grid_lanes)

    def _drafts(self):
        drafts = self.host.dashboard_card_drafts
        if not isinstance(drafts, dict):
            drafts = self.host._dashboard_card_drafts = {}
        return drafts

    def _steer(self, chat_id, text, delivery):
        accepted = self.actions.dashboard_submit_prompt(chat_id, text, delivery)
        if accepted:
            self._drafts().pop(chat_id, None)
            card = self._lanes.get(chat_id)
            if card is not None:
                card.composer.blockSignals(True)
                card.composer.clear()
                card.composer.blockSignals(False)
                card.set_editor_open(False)
        self.refresh()

    def apply_theme(self):
        for card in self._lanes.values():
            card.apply_theme()
        for card in self._attention.values():
            card.apply_theme()
        self.refresh(force=True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self._last_lanes:
            return
        columns = self._lane_columns()
        if columns != self._last_columns:
            self._sync_lanes(self._last_lanes)

    def showEvent(self, event):
        super().showEvent(event)
        if self._last_lanes and not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

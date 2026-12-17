"""Follow background subagent sessions after their parent turn goes idle."""

from __future__ import annotations

import queue
import time

from skynet.providers.opencode.agent_worker import OpenCodeAgentWorker
from skynet.providers.opencode.client import OpenCodeClient, OpenCodeServiceError
from skynet.providers.opencode.common import (
    SUBAGENT_FOLLOW_REFRESH,
    SUBAGENT_FOLLOW_TIMEOUT,
    SUBAGENT_TERMINAL_STATUSES,
)


class SubagentFollowWorker(OpenCodeAgentWorker):
    """Keep following child sessions that outlive their parent request.

    OpenCode can leave a background subagent running after the parent turn is
    idle. ``OpenCodeAgentWorker`` closes its event stream at that point, so the
    overlay would otherwise freeze at its last known state. This worker opens
    its own event stream, forwards only the tracked children's events as
    ``subagent_event`` payloads (keyed by ``chat_id``), and stops once every
    child is terminal.
    """

    def __init__(self, profile, chat_id, parent_session_id, children,
                 follower_id="", project_root="", proxy_url=""):
        super().__init__(profile, chat_id, "", "", project_root, parent_session_id,
                         observe_only=True, proxy_url=proxy_url)
        self.chat_id = chat_id
        self.follower_id = follower_id or chat_id
        self._child_ids = []
        for item in children or []:
            if not isinstance(item, dict):
                continue
            child_id = item.get('id')
            if not isinstance(child_id, str) or not child_id:
                continue
            child = self._new_subagent(child_id, emit=False)
            child['proven'] = True
            status = item.get('status')
            child['status'] = status if isinstance(status, str) and status else 'running'
            for key in ('title', 'agent', 'model'):
                value = item.get(key)
                if isinstance(value, str) and value:
                    child[key] = value
            started = item.get('started')
            if isinstance(started, (int, float)) and not isinstance(started, bool):
                child['started'] = started
            self._child_ids.append(child_id)

    def run(self):
        try:
            if not self._child_ids or self._stop_event.is_set():
                return
            self._client = OpenCodeClient(
                self.profile.get("url") or "",
                self.profile.get("api_key") or "",
                proxy_url=self.proxy_url,
            )
            self._start_stream()
            self._refresh_children()
            for child in self._subagent_children.values():
                if child.get('status') not in SUBAGENT_TERMINAL_STATUSES:
                    self._emit_subagent(child, 'updated')
            for payload in self._prelude:
                self._dispatch_child_payload(payload)
            self._prelude.clear()
            deadline = time.monotonic() + SUBAGENT_FOLLOW_TIMEOUT
            next_refresh = time.monotonic() + SUBAGENT_FOLLOW_REFRESH
            while not self._stop_event.is_set():
                try:
                    kind, payload = self._queue.get(timeout=0.2)
                except queue.Empty:
                    kind, payload = None, None
                if kind == 'error':
                    raise payload
                if kind == 'eof':
                    break
                if payload is not None:
                    self._dispatch_child_payload(payload)
                if time.monotonic() >= next_refresh:
                    self._refresh_children()
                    next_refresh = time.monotonic() + SUBAGENT_FOLLOW_REFRESH
                if self._all_children_terminal():
                    break
                if time.monotonic() >= deadline:
                    break
        except Exception:  # noqa: S110,BLE001 - intentional best-effort
            # Following is best-effort; the terminal state below records the loss.
            pass
        finally:
            if not self._stop_event.is_set():
                for child in self._subagent_children.values():
                    if child.get('status') not in SUBAGENT_TERMINAL_STATUSES:
                        self._set_child_status(child, 'unavailable')
            if self._client is not None:
                self._client.close_stream()
            self.signals.finished.emit(self.follower_id)

    def _dispatch_child_payload(self, payload):
        if not isinstance(payload, dict):
            return
        event_type = payload.get('type')
        data = payload.get('data', payload.get('properties'))
        data = data if isinstance(data, dict) else {}
        form = data.get('form') if isinstance(data.get('form'), dict) else {}
        session_id = data.get('sessionID') or form.get('sessionID')
        child = self._subagent_children.get(session_id)
        if child is None:
            return
        self._handle_child_event(child, event_type, data, form)

    def _all_children_terminal(self):
        return all(
            self._subagent_children.get(child_id, {}).get('status')
            in SUBAGENT_TERMINAL_STATUSES for child_id in self._child_ids)

    def _refresh_children(self):
        for child_id in list(self._child_ids):
            child = self._subagent_children.get(child_id)
            if child is None or child.get('status') in SUBAGENT_TERMINAL_STATUSES:
                continue
            try:
                info = self._client.get_session(child_id) or {}
            except OpenCodeServiceError as exc:
                if 'HTTP 404' in str(exc):
                    self._set_child_status(child, 'unavailable')
                continue
            if not isinstance(info, dict):
                continue
            outcome = str(info.get('outcome') or '').strip().lower()
            timing = info.get('time') if isinstance(info.get('time'), dict) else {}
            busy = timing.get('busy', 0)
            idle = timing.get('idle', 0)
            if outcome not in ('succeeded', 'failed', 'interrupted'):
                continue
            if busy and not (idle and idle >= busy):
                continue
            status = {'succeeded': 'completed', 'failed': 'failed',
                      'interrupted': 'cancelled'}[outcome]
            self._set_child_status(child, status)

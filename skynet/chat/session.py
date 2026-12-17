"""Chat-scoped sessions, explicit commands, and revisioned view events.

A conversation owns one session. Main and Mirror are independent subscribers
that send commands carrying an explicit chat ID; presentation state never lives
here. Provider callbacks are marshalled on the Qt event-loop thread and publish
ordered events after mutating canonical state.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class SessionEvent:
    """One ordered conversation change delivered to every bound view."""

    chat_id: str
    revision: int
    kind: str
    payload: Mapping[str, Any] = field(default_factory=dict)


class ChatSession:
    """Live coordination and event stream for one conversation."""

    def __init__(self, registry: ChatSessionRegistry, chat_id: str):
        self._registry = registry
        self.chat_id = str(chat_id)
        self._revision = 0
        self._subscribers: list[Callable[[SessionEvent], None]] = []

    @property
    def revision(self) -> int:
        return self._revision

    def subscribe(self, callback: Callable[[SessionEvent], None]) -> Callable[[], None]:
        """Subscribe to ordered conversation events; returns an unsubscribe."""
        self._subscribers.append(callback)

        def unsubscribe() -> None:
            try:
                self._subscribers.remove(callback)
            except ValueError:
                pass

        return unsubscribe

    def snapshot(self) -> dict[str, Any]:
        """Return a detached conversation snapshot with the current revision."""
        chat = self._registry.chat_record(self.chat_id)
        snapshot: dict[str, Any]
        if isinstance(chat, dict):
            try:
                snapshot = deepcopy(chat)
            except Exception:  # noqa: BLE001 - lazy/paged values may not copy
                snapshot = dict(chat)
        else:
            snapshot = {}
        snapshot.setdefault("id", self.chat_id)
        snapshot["revision"] = self._revision
        active = self._registry.active_request_ids(self.chat_id)
        if active:
            snapshot["active_request_ids"] = active
        return snapshot

    def publish(self, kind: str, payload: Mapping[str, Any] | None = None,
                *, render: bool = True) -> SessionEvent:
        """Increment the revision, notify subscribers and bound views."""
        self._revision += 1
        event = SessionEvent(
            chat_id=self.chat_id,
            revision=self._revision,
            kind=str(kind),
            payload=dict(payload or {}),
        )
        for callback in tuple(self._subscribers):
            try:
                callback(event)
            except Exception:  # noqa: BLE001,S110 - one view must not break others
                pass
        if render:
            self._registry._notify_views(event)
        return event

    # -- explicit conversation commands ----------------------------------
    def send_prompt(self, text, attachments=None, send_options=None,
                    *, delivery="steer", source_view=None):
        return self._registry.command(
            "send_prompt_for_chat", self.chat_id, text, attachments,
            send_options, delivery=delivery, source_view=source_view)

    def stop(self):
        return self._registry.command("stop_chat", self.chat_id)

    def compact(self):
        return self._registry.command("compact_chat_for_chat", self.chat_id)

    def approve(self, request_id, call_id, allowed):
        return self._registry.command(
            "resolve_inline_approval", request_id, call_id, bool(allowed))

    def always_allow(self, request_id, call_id):
        return self._registry.command(
            "always_allow_inline", request_id, call_id)

    def set_model(self, connection_id, model):
        return self._registry.command(
            "set_chat_model", self.chat_id, connection_id, model)

    def set_project(self, project_root):
        return self._registry.command(
            "set_chat_project", self.chat_id, project_root)

    def retry(self, message_index, expected_revision=None):
        if (expected_revision is not None
                and int(expected_revision) != self._revision):
            return False
        return self._registry.command(
            "retry_response", self.chat_id, message_index)

    def publish_message_added(self, message, index=None):
        return self.publish("message_added", {
            "message": message, "index": index})

    def publish_metadata(self, **changes):
        return self.publish("chat_metadata_changed", changes)


class ChatSessionRegistry:
    """Own sessions keyed by chat ID and bind independent views to them."""

    def __init__(self, *, chats=None, requests=None, queue=None,
                 conversations=None):
        self.chats = chats if chats is not None else []
        self.requests = requests if requests is not None else {}
        self.queue = queue
        self.conversations = conversations
        self._sessions: dict[str, ChatSession] = {}
        self._views: dict[str, list[object]] = {}
        self._runtime = None

    def set_runtime(self, runtime) -> None:
        self._runtime = runtime

    def command(self, name: str, *args, **kwargs):
        runtime = self._runtime
        method = getattr(runtime, name, None) if runtime is not None else None
        if not callable(method):
            return False
        return method(*args, **kwargs)

    def chat_record(self, chat_id: str):
        chat_id = str(chat_id)
        if self.conversations is not None:
            find = getattr(self.conversations, "find", None)
            if callable(find):
                chat = find(chat_id)
                if chat is not None:
                    return chat
        return next(
            (chat for chat in self.chats
             if isinstance(chat, dict) and str(chat.get("id")) == chat_id),
            None)

    def active_request_ids(self, chat_id: str) -> list[str]:
        chat_id = str(chat_id)
        values = []
        try:
            items = self.requests.items()
        except AttributeError:
            items = ()
        for request_id, request in items:
            getter = getattr(request, "get", None)
            if callable(getter) and str(getter("chat_id") or "") == chat_id:
                values.append(str(request_id))
        return values

    def session(self, chat_id: str) -> ChatSession:
        chat_id = str(chat_id)
        session = self._sessions.get(chat_id)
        if session is None:
            session = ChatSession(self, chat_id)
            self._sessions[chat_id] = session
        return session

    def get(self, chat_id: str) -> ChatSession | None:
        return self._sessions.get(str(chat_id))

    def publish(self, chat_id: str, kind: str,
                payload: Mapping[str, Any] | None = None, *,
                render: bool = True) -> SessionEvent:
        return self.session(chat_id).publish(kind, payload, render=render)

    def revision(self, chat_id: str) -> int:
        session = self._sessions.get(str(chat_id))
        return session.revision if session is not None else 0

    def snapshot(self, chat_id: str) -> dict[str, Any]:
        return self.session(chat_id).snapshot()

    def register_view(self, chat_id: str, view: object) -> Callable[[], None]:
        chat_id = str(chat_id)
        views = self._views.setdefault(chat_id, [])
        if not any(existing is view for existing in views):
            views.append(view)

        def unregister() -> None:
            self.unregister_view(view)

        return unregister

    def unregister_view(self, view: object) -> None:
        for chat_id, views in list(self._views.items()):
            remaining = [item for item in views if item is not view]
            if remaining:
                self._views[chat_id] = remaining
            else:
                self._views.pop(chat_id, None)

    def views_for(self, chat_id: str) -> tuple[object, ...]:
        return tuple(self._views.get(str(chat_id), ()))

    def all_views(self) -> tuple[object, ...]:
        seen: list[object] = []
        for views in self._views.values():
            for view in views:
                if not any(existing is view for existing in seen):
                    seen.append(view)
        return tuple(seen)

    def view_count(self, chat_id: str) -> int:
        return len(self._views.get(str(chat_id), ()))

    def bound_chat_ids(self) -> set[str]:
        return set(self._views)

    def _notify_views(self, event: SessionEvent) -> None:
        handler_name = "on_session_event"
        for view in tuple(self._views.get(event.chat_id, ())):
            try:
                handler = getattr(view, handler_name, None)
                if callable(handler):
                    handler(event)
                else:
                    handler = getattr(view, "on_chat_event", None)
                    if callable(handler):
                        handler(event)
            except Exception:  # noqa: BLE001,S110 - one view must not break others
                pass

    def notify_views(self, chat_id: str, method: str, *args, **kwargs) -> int:
        """Invoke an optional per-view hook; returns the touched view count."""
        touched = 0
        for view in tuple(self._views.get(str(chat_id), ())):
            handler = getattr(view, method, None)
            if not callable(handler):
                continue
            try:
                result = handler(*args, **kwargs)
            except Exception:  # noqa: BLE001,S112 - best-effort fan-out
                continue
            if result is not False:
                touched += 1
        return touched

    def remove_chat(self, chat_id: str) -> None:
        chat_id = str(chat_id)
        session = self._sessions.get(chat_id)
        if session is not None:
            session.publish("chat_deleted", {"chat_id": chat_id})
        self._sessions.pop(chat_id, None)
        self._views.pop(chat_id, None)

    def clear(self) -> None:
        self._sessions.clear()
        self._views.clear()

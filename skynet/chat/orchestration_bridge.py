"""Thread-safe bridge between provider workers and the GUI-thread stage.

Agent tools execute in provider worker threads while all conversation state
lives on the GUI thread. This module marshals calls onto the GUI thread through
a queued Qt signal and returns small detached results. Blocking waits poll the
thread-safe bridge in the calling worker thread, so the window never freezes.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QObject, Qt, QThread, Signal

from skynet.chat.orchestration import (
    Stage,
    WaitCancelledError,
)

_MUTATING_METHODS = frozenset({
    "create_chat", "send_message", "stop_chat", "open_chat",
    "rename_chat", "set_project", "set_model", "set_favorite",
    "set_archived", "update_chat", "delete_chat", "delete_chats",
    "compact_chat", "resolve_approval", "resolve_form",
})


@dataclass(eq=False)
class _Job:
    method: str
    params: dict
    future: Future


class OrchestrationBridge(QObject):
    """GUI-thread owner of the Stage with a callable worker-side facade."""

    dispatch_requested = Signal(object)

    def __init__(self, stage: Stage, parent=None):
        super().__init__(parent)
        self.stage = stage
        self._closed = False
        self._pending: set[_Job] = set()
        self._lock = threading.Lock()
        self._change_condition = threading.Condition()
        self._change_version = 0
        self.dispatch_requested.connect(
            self._dispatch, Qt.ConnectionType.QueuedConnection)

    def is_main_thread(self) -> bool:
        return QThread.currentThread() == self.thread()

    def change_version(self) -> int:
        with self._change_condition:
            return self._change_version

    def notify_change(self) -> None:
        """Wake worker waits when conversation state may have changed."""
        with self._change_condition:
            self._change_version += 1
            self._change_condition.notify_all()

    def wait_for_change(self, version: int, timeout: float,
                        stop_event: threading.Event | None = None) -> None:
        if stop_event is not None:
            stop_event.wait(timeout)
            return
        with self._change_condition:
            if self._change_version == version:
                self._change_condition.wait(timeout)

    def _dispatch(self, job: _Job) -> None:
        with self._lock:
            self._pending.discard(job)
            closed = self._closed
        if closed:
            if not job.future.done():
                job.future.set_exception(RuntimeError("Skynet is closing."))
            return
        try:
            method = getattr(self.stage, job.method)
            value = method(**job.params)
        except Exception as exc:  # noqa: BLE001 - deliver worker-facing failures
            if not job.future.done():
                job.future.set_exception(exc)
        else:
            if not job.future.done():
                job.future.set_result(value)
        if job.method in _MUTATING_METHODS:
            self.notify_change()

    def call(self, method: str, params: dict | None = None):
        """Run one Stage method on the GUI thread and return its result."""
        values = dict(params or {})
        with self._lock:
            if self._closed:
                raise RuntimeError("Skynet is closing.")
        if self.is_main_thread():
            result = getattr(self.stage, method)(**values)
            if method in _MUTATING_METHODS:
                self.notify_change()
            return result
        job = _Job(method, values, Future())
        with self._lock:
            if self._closed:
                raise RuntimeError("Skynet is closing.")
            self._pending.add(job)
        self.dispatch_requested.emit(job)
        return job.future.result()

    def close(self) -> None:
        """Reject in-flight calls so closing cannot strand worker threads."""
        with self._lock:
            self._closed = True
            pending = tuple(self._pending)
            self._pending.clear()
        for job in pending:
            if not job.future.done():
                job.future.set_exception(RuntimeError("Skynet is closing."))

    def client(self, origin: dict | None = None,
               stop_event: threading.Event | None = None) -> OrchestrationClient:
        return OrchestrationClient(self, origin=origin, stop_event=stop_event)


class OrchestrationClient:
    """Worker-thread facing stage client used by tools and Python callers."""

    def __init__(self, bridge: OrchestrationBridge, origin: dict | None = None,
                 stop_event: threading.Event | None = None):
        self.bridge = bridge
        self.origin = dict(origin or {})
        self.stop_event = stop_event

    def _call(self, method: str, **params):
        return self.bridge.call(method, params)

    def _origin(self, origin: dict | None = None) -> dict:
        value = dict(self.origin)
        if origin:
            value.update(origin)
        return value

    def with_origin(self, origin: dict | None = None) -> OrchestrationClient:
        return OrchestrationClient(
            self.bridge, origin=origin, stop_event=self.stop_event)

    def list_chats(self, query: str = "", status: str = "", limit: int = 20,
                   *, label: str = "", parent_chat_id: str = "",
                   root_chat_id: str = "", offset: int = 0,
                   favorite: bool | None = None,
                   archived: bool | None = None,
                   project_root: str = "", model: str = "",
                   connection_id: str = "", idempotency_key: str = ""):
        return self._call(
            "list_chats", query=query, status=status, limit=limit,
            label=label, parent_chat_id=parent_chat_id,
            root_chat_id=root_chat_id, offset=offset,
            favorite=favorite, archived=archived,
            project_root=project_root, model=model,
            connection_id=connection_id, idempotency_key=idempotency_key)

    def get_defaults(self):
        return self._call("get_defaults")

    def list_connections(self):
        return self._call("list_connections")

    def list_models(self, connection_id: str = "",
                    include_metadata: bool = False):
        return self._call(
            "list_models", connection_id=str(connection_id or ""),
            include_metadata=bool(include_metadata))

    def read_chat(self, chat_id: str, tail: int = 20,
                  after_revision: str = ""):
        return self._call(
            "read_chat", chat_id=str(chat_id), tail=tail,
            after_revision=str(after_revision or ""))

    def result(self, chat_id: str):
        return self._call("result_chat", chat_id=str(chat_id))

    def tree(self, chat_id: str):
        return self._call("tree", chat_id=str(chat_id))

    def open_chat(self, chat_id: str):
        return self._call("open_chat", chat_id=str(chat_id))

    def create_chat(self, *, title: str = "", project: str = "", prompt: str = "",
                    open: bool = False, label: str = "",
                    idempotency_key: str = "", connection_id: str = "",
                    model: str = "", origin: dict | None = None,
                    files=None, parent_chat_id: str = ""):
        return self._call(
            "create_chat", title=title, project=project, prompt=prompt,
            open=bool(open), label=label, idempotency_key=idempotency_key,
            connection_id=connection_id, model=model,
            origin=self._origin(origin),
            files=list(files or []) if not isinstance(files, str) else [files],
            parent_chat_id=str(parent_chat_id or ""))

    def chat(self, chat_id: str, title: str = "") -> ChatHandle:
        return ChatHandle(self, str(chat_id), title=title)

    def spawn(self, **kwargs) -> ChatHandle:
        result = self.create_chat(**kwargs)
        return ChatHandle(
            self, str(result.get("chat_id") or ""),
            title=str(result.get("title") or ""),
            deduplicated=bool(result.get("deduplicated")),
            prompted=bool(result.get("prompted")))

    def spawn_many(self, specs) -> list[ChatHandle]:
        handles = []
        for spec in list(specs or ()):
            values = dict(spec) if isinstance(spec, dict) else {}
            handles.append(self.spawn(**values))
        return handles

    def send_message(self, chat_id: str, text: str, delivery: str = "steer",
                     *, files=None, origin: dict | None = None):
        raw_files = []
        if isinstance(files, str):
            raw_files = [files]
        elif isinstance(files, (list, tuple)):
            raw_files = list(files)
        return self._call(
            "send_message", chat_id=str(chat_id), text=str(text),
            files=raw_files, delivery=delivery,
            origin=self._origin(origin))

    def stop_chat(self, chat_id: str, *, origin: dict | None = None):
        return self._call(
            "stop_chat", chat_id=str(chat_id), origin=self._origin(origin))

    def ask(
        self,
        chat_id: str,
        text: str,
        *,
        delivery: str = "steer",
        files=None,
        timeout_seconds: float = 120,
        until: str = "terminal",
        stop_event=None,
    ) -> dict:
        self.send_message(chat_id, text, delivery=delivery, files=files)
        waited = self.wait(
            [str(chat_id)],
            timeout_seconds=timeout_seconds,
            until=until,
            stop_event=stop_event,
        )
        result = self.result(chat_id)
        result["timed_out"] = bool(waited.get("timed_out"))
        return result

    def rename_chat(self, chat_id: str, title: str):
        return self._call(
            "rename_chat", chat_id=str(chat_id), title=str(title or ""))

    def set_project(self, chat_id: str, project_root: str):
        return self._call(
            "set_project", chat_id=str(chat_id),
            project_root=str(project_root or ""))

    set_project_root = set_project
    set_chat_project = set_project

    def set_model(self, chat_id: str, model: str, connection_id: str = ""):
        return self._call(
            "set_model", chat_id=str(chat_id), model=str(model or ""),
            connection_id=str(connection_id or ""))

    set_chat_model = set_model

    def set_favorite(self, chat_id: str, favorite: bool = True):
        return self._call(
            "set_favorite", chat_id=str(chat_id), favorite=favorite)

    def set_archived(self, chat_id: str, archived: bool = True):
        return self._call(
            "set_archived", chat_id=str(chat_id), archived=archived)

    def update_chat(self, chat_id: str, **fields):
        return self._call(
            "update_chat", chat_id=str(chat_id), **dict(fields))

    def delete_chat(self, chat_id: str):
        return self._call("delete_chat", chat_id=str(chat_id))

    def delete_chats(self, chat_ids):
        if isinstance(chat_ids, str) or hasattr(chat_ids, "chat_id"):
            values = [chat_ids]
        else:
            values = list(chat_ids or ())
        resolved = [
            str(getattr(value, "chat_id", value) or "")
            for value in values
        ]
        return self._call(
            "delete_chats", chat_ids=[value for value in resolved if value])

    def compact_chat(self, chat_id: str):
        return self._call("compact_chat", chat_id=str(chat_id))

    def resolve_approval(self, chat_id: str, call_id: str = "",
                         allowed: bool = True, always: bool = False):
        return self._call(
            "resolve_approval", chat_id=str(chat_id),
            call_id=str(call_id or ""), allowed=bool(allowed),
            always=bool(always))

    def resolve_form(self, chat_id: str, form_id: str = "",
                     answer: Any = None, *, dismiss: bool = False):
        return self._call(
            "resolve_form", chat_id=str(chat_id), form_id=str(form_id or ""),
            answer=answer, dismiss=bool(dismiss))

    def export_chat(self, chat_id: str, format: str = "markdown"):
        return self._call(
            "export_chat", chat_id=str(chat_id), format=str(format or "markdown"))

    @staticmethod
    def _chat_ids(chat_ids) -> list[str]:
        if isinstance(chat_ids, str) or hasattr(chat_ids, "chat_id"):
            raw_ids = [chat_ids]
        else:
            raw_ids = list(chat_ids or [])
        ids: list[str] = []
        for value in raw_ids:
            if hasattr(value, "chat_id"):
                chat_id = str(value.chat_id or "")
            else:
                chat_id = str(value or "")
            if chat_id and chat_id not in ids:
                ids.append(chat_id)
        return ids

    @staticmethod
    def _row_complete(row: dict, until: str) -> bool:
        if until == "terminal":
            if "terminal" in row:
                return bool(row.get("terminal"))
            if row.get("state") == "waiting":
                return False
            return bool(row.get("settled"))
        return bool(row.get("settled"))

    def wait(self, chat_ids, mode: str = "all", timeout_seconds: int = 120,
             until: str = "settled", *, stop_event=None) -> dict:
        if self.bridge.is_main_thread():
            raise RuntimeError(
                "Blocking waits must run off the GUI thread; use Stage.statuses on the GUI thread.")
        stop_event = self.stop_event if stop_event is None else stop_event
        ids = self._chat_ids(chat_ids)
        if not ids:
            raise ValueError("At least one chat_id is required.")
        mode = str(mode or "all").strip().lower()
        if mode not in ("all", "any"):
            raise ValueError("mode must be all or any.")
        until = str(until or "settled").strip().lower()
        if until not in ("settled", "terminal"):
            raise ValueError("until must be settled or terminal.")
        try:
            timeout = float(timeout_seconds)
        except (TypeError, ValueError):
            timeout = 120.0
        timeout = max(0.0, timeout)
        deadline = time.monotonic() + timeout
        while True:
            version = self.bridge.change_version()
            payload = self._call("statuses", chat_ids=ids)
            results = list(payload.get("results") or [])
            by_id = {
                str(row.get("chat_id") or ""): row
                for row in results if isinstance(row, dict)
            }
            settled = [
                chat_id for chat_id in ids
                if self._row_complete(by_id.get(chat_id, {}), until)
            ]
            complete = (len(settled) >= len(ids) if mode == "all" else bool(settled))
            if complete:
                return {
                    "results": results,
                    "settled_chat_ids": settled,
                    "blocked_chat_ids": [
                        chat_id for chat_id in ids
                        if by_id.get(chat_id, {}).get("blocked")
                        or by_id.get(chat_id, {}).get("state") == "waiting"
                    ],
                    "until": until,
                    "timed_out": False,
                }
            if stop_event is not None and stop_event.is_set():
                raise WaitCancelledError(
                    "Wait cancelled because the orchestrating turn was stopped.")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return {
                    "results": results,
                    "settled_chat_ids": settled,
                    "blocked_chat_ids": [
                        chat_id for chat_id in ids
                        if by_id.get(chat_id, {}).get("blocked")
                        or by_id.get(chat_id, {}).get("state") == "waiting"
                    ],
                    "until": until,
                    "timed_out": True,
                }
            delay = min(0.2, remaining)
            self.bridge.wait_for_change(version, delay, stop_event)


class ChatHandle:
    """Convenience handle for one conversation owned by an orchestration client."""

    def __init__(self, client: OrchestrationClient, chat_id: str,
                 title: str = "", *, deduplicated: bool = False,
                 prompted: bool = False):
        self.client = client
        self.chat_id = str(chat_id)
        self.title = title
        self.deduplicated = bool(deduplicated)
        self.prompted = bool(prompted)

    def status(self) -> dict:
        payload = self.client._call("statuses", chat_ids=[self.chat_id])
        rows = list(payload.get("results") or [])
        return rows[0] if rows else {}

    def read(self, tail: int = 20, after_revision: str = "") -> dict:
        return self.client.read_chat(
            self.chat_id, tail=tail, after_revision=after_revision)

    def result(self) -> dict:
        return self.client.result(self.chat_id)

    def send(self, text: str, *, delivery: str = "steer", files=None) -> dict:
        return self.client.send_message(
            self.chat_id, text, delivery=delivery, files=files)

    def ask(
        self,
        text: str,
        *,
        delivery: str = "steer",
        files=None,
        timeout_seconds: float = 120,
        until: str = "terminal",
        stop_event=None,
    ) -> dict:
        return self.client.ask(
            self.chat_id, text, delivery=delivery, files=files,
            timeout_seconds=timeout_seconds, until=until,
            stop_event=stop_event)

    def wait(self, mode: str = "all", timeout_seconds: int = 120,
             until: str = "settled", *, stop_event=None) -> dict:
        return self.client.wait(
            [self.chat_id], mode=mode, timeout_seconds=timeout_seconds,
            until=until, stop_event=stop_event)

    def stop(self) -> dict:
        return self.client.stop_chat(self.chat_id)

    def open(self) -> dict:
        return self.client.open_chat(self.chat_id)

    def rename(self, title: str) -> dict:
        result = self.client.rename_chat(self.chat_id, title)
        if isinstance(result, dict) and result.get("title"):
            self.title = str(result["title"])
        return result

    def set_project(self, project_root: str) -> dict:
        return self.client.set_project(self.chat_id, project_root)

    set_project_root = set_project

    def set_model(self, model: str, connection_id: str = "") -> dict:
        return self.client.set_model(self.chat_id, model, connection_id)

    def set_favorite(self, favorite: bool = True) -> dict:
        return self.client.set_favorite(self.chat_id, favorite)

    def set_archived(self, archived: bool = True) -> dict:
        return self.client.set_archived(self.chat_id, archived)

    def update(self, **fields) -> dict:
        result = self.client.update_chat(self.chat_id, **fields)
        if isinstance(result, dict) and result.get("title"):
            self.title = str(result["title"])
        return result

    def delete(self) -> dict:
        return self.client.delete_chat(self.chat_id)

    def compact(self) -> dict:
        return self.client.compact_chat(self.chat_id)

    def export(self, format: str = "markdown") -> dict:
        return self.client.export_chat(self.chat_id, format)

    def resolve_approval(self, call_id: str = "", allowed: bool = True,
                         always: bool = False) -> dict:
        return self.client.resolve_approval(
            self.chat_id, call_id, allowed=allowed, always=always)

    def resolve_form(self, form_id: str = "", answer: dict | None = None,
                     *, dismiss: bool = False) -> dict:
        return self.client.resolve_form(
            self.chat_id, form_id, answer, dismiss=dismiss)

    def spawn(self, **kwargs) -> ChatHandle:
        origin = {"chat_id": self.chat_id}
        values = dict(kwargs)
        nested = values.pop("origin", None)
        if isinstance(nested, dict):
            origin.update(nested)
        result = self.client.create_chat(origin=origin, **values)
        return ChatHandle(
            self.client, str(result.get("chat_id") or ""),
            title=str(result.get("title") or ""),
            deduplicated=bool(result.get("deduplicated")),
            prompted=bool(result.get("prompted")))

    def parent(self) -> ChatHandle | None:
        parent_id = str(self.status().get("parent_chat_id") or "")
        if not parent_id:
            return None
        return ChatHandle(self.client, parent_id)

    def children(self, limit: int = 50) -> list[ChatHandle]:
        payload = self.client.list_chats(
            parent_chat_id=self.chat_id, limit=limit)
        return [
            ChatHandle(
                self.client, str(row.get("chat_id") or ""),
                title=str(row.get("title") or ""))
            for row in payload.get("chats") or ()
        ]


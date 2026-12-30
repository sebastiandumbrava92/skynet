"""Thread-safe bridge between provider workers and the GUI-thread stage.

Agent tools execute in provider worker threads while all conversation state
lives on the GUI thread. This module marshals calls onto the GUI thread through
a queued Qt signal and returns small detached results. Blocking waits poll the
thread-safe bridge in the calling worker thread, so the window never freezes.
"""

from __future__ import annotations

import copy
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass

from PySide6.QtCore import QObject, Qt, QThread, Signal

from skynet.chat.orchestration import (
    ORCHESTRATION_TOOL_NAMES,
    ORCHESTRATION_TOOL_SCHEMAS,
    Stage,
)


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
        self.dispatch_requested.connect(
            self._dispatch, Qt.ConnectionType.QueuedConnection)

    def is_main_thread(self) -> bool:
        return QThread.currentThread() == self.thread()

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

    def call(self, method: str, params: dict | None = None):
        """Run one Stage method on the GUI thread and return its result."""
        values = dict(params or {})
        with self._lock:
            if self._closed:
                raise RuntimeError("Skynet is closing.")
        if self.is_main_thread():
            return getattr(self.stage, method)(**values)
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

    def provider(self, origin: dict | None = None,
                 stop_event: threading.Event | None = None) -> OrchestrationToolProvider:
        return OrchestrationToolProvider(self, origin=origin, stop_event=stop_event)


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

    def list_chats(self, query: str = "", status: str = "", limit: int = 20):
        return self._call("list_chats", query=query, status=status, limit=limit)

    def read_chat(self, chat_id: str, tail: int = 20):
        return self._call("read_chat", chat_id=str(chat_id), tail=tail)

    def open_chat(self, chat_id: str):
        return self._call("open_chat", chat_id=str(chat_id))

    def create_chat(self, *, title: str = "", project: str = "", prompt: str = "",
                    open: bool = False, origin: dict | None = None):
        return self._call(
            "create_chat", title=title, project=project, prompt=prompt,
            open=bool(open), origin=self._origin(origin))

    def send_message(self, chat_id: str, text: str, delivery: str = "steer",
                     *, origin: dict | None = None):
        return self._call(
            "send_message", chat_id=str(chat_id), text=str(text),
            delivery=delivery, origin=self._origin(origin))

    def stop_chat(self, chat_id: str, *, origin: dict | None = None):
        return self._call(
            "stop_chat", chat_id=str(chat_id), origin=self._origin(origin))

    def wait(self, chat_ids, mode: str = "all", timeout_seconds: int = 120) -> dict:
        if self.bridge.is_main_thread():
            raise RuntimeError(
                "Blocking waits must run off the GUI thread; use Stage.statuses on the GUI thread.")
        ids: list[str] = []
        raw_ids = [chat_ids] if isinstance(chat_ids, str) else list(chat_ids or [])
        for value in raw_ids:
            chat_id = str(value or "")
            if chat_id and chat_id not in ids:
                ids.append(chat_id)
        if not ids:
            raise ValueError("At least one chat_id is required.")
        mode = str(mode or "all").strip().lower()
        if mode not in ("all", "any"):
            raise ValueError("mode must be all or any.")
        try:
            timeout = float(timeout_seconds)
        except (TypeError, ValueError):
            timeout = 120.0
        timeout = max(0.0, timeout)
        deadline = time.monotonic() + timeout
        while True:
            payload = self._call("statuses", chat_ids=ids)
            results = list(payload.get("results") or [])
            settled = [row["chat_id"] for row in results if row.get("settled")]
            complete = (len(settled) >= len(ids) if mode == "all" else bool(settled))
            if complete:
                return {
                    "results": results,
                    "settled_chat_ids": settled,
                    "timed_out": False,
                }
            if self.stop_event is not None and self.stop_event.is_set():
                raise InterruptedError(
                    "Wait cancelled because the orchestrating turn was stopped.")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return {
                    "results": results,
                    "settled_chat_ids": settled,
                    "timed_out": True,
                }
            delay = min(0.2, remaining)
            if self.stop_event is not None:
                self.stop_event.wait(delay)
            else:
                time.sleep(delay)


class OrchestrationToolProvider:
    """One worker turn's view of the orchestration stage as model tools."""

    def __init__(self, bridge: OrchestrationBridge, origin: dict | None = None,
                 stop_event: threading.Event | None = None):
        self.bridge = bridge
        self.origin = dict(origin or {})
        self.stop_event = stop_event
        self.client = OrchestrationClient(
            bridge, origin=self.origin, stop_event=stop_event)

    def definitions(self) -> list[dict]:
        return copy.deepcopy(ORCHESTRATION_TOOL_SCHEMAS)

    @staticmethod
    def handles(name: str) -> bool:
        return name in ORCHESTRATION_TOOL_NAMES

    def execute(self, name: str, arguments: dict, call_id: str = ""):
        args = dict(arguments or {})
        origin = dict(self.origin)
        if call_id:
            origin["call_id"] = str(call_id)
        if name == "skynet_list_chats":
            return self.client.list_chats(
                query=args.get("query", ""),
                status=args.get("status", ""),
                limit=args.get("limit", 20),
            )
        if name == "skynet_read_chat":
            return self.client.read_chat(
                args.get("chat_id", ""), tail=args.get("tail", 20))
        if name == "skynet_open_chat":
            return self.client.open_chat(args.get("chat_id", ""))
        if name == "skynet_create_chat":
            return self.client.create_chat(
                title=args.get("title", ""),
                project=args.get("project", ""),
                prompt=args.get("prompt", ""),
                open=bool(args.get("open", False)),
                origin=origin,
            )
        if name == "skynet_send_message":
            return self.client.send_message(
                args.get("chat_id", ""),
                args.get("text", ""),
                args.get("delivery", "steer"),
                origin=origin,
            )
        if name == "skynet_wait":
            return self.client.wait(
                args.get("chat_ids", []),
                mode=args.get("mode", "all"),
                timeout_seconds=args.get("timeout_seconds", 120),
            )
        if name == "skynet_stop_chat":
            return self.client.stop_chat(args.get("chat_id", ""), origin=origin)
        raise ValueError(f"Unknown Skynet tool: {name}")

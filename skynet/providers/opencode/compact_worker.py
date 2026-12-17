"""Background admission and observation for OpenCode session compaction."""

from __future__ import annotations

import queue
import threading
import time

from PySide6.QtCore import QRunnable

from skynet.platform.tasks import spawn
from skynet.providers.opencode.client import OpenCodeClient, OpenCodeServiceError
from skynet.providers.signals import WorkerSignals


class OpenCodeCompactWorker(QRunnable):
    """Request one server-side compaction and wait for its terminal event.

    OpenCode acknowledges ``POST /api/session/{id}/compact`` before the summary
    is written. The observable completion signal is the session event stream:
    ``session.compaction.ended`` (success) or ``session.compaction.failed``.
    """

    CONNECT_TIMEOUT = 15.0
    COMPACTION_TIMEOUT = 15 * 60.0

    def __init__(self, profile, request_id, session_id, proxy_url=""):
        super().__init__()
        self.profile = dict(profile)
        self.request_id = str(request_id)
        self.session_id = str(session_id)
        self.proxy_url = str(proxy_url or "")
        self.signals = WorkerSignals()
        self._stop_event = threading.Event()
        self._client = None
        self._stream_thread = None
        self._events: queue.Queue = queue.Queue()

    @property
    def cancelled(self):
        return self._stop_event.is_set()

    def cancel(self):
        self._stop_event.set()
        client = self._client
        if client is not None:
            client.cancel()

    def run(self):
        try:
            if self.cancelled:
                self.signals.stopped.emit(self.request_id)
                return
            if not self.session_id:
                raise OpenCodeServiceError("Open a session before compacting it.")
            self._client = OpenCodeClient(
                self.profile.get("url", ""), self.profile.get("api_key", ""),
                proxy_url=self.proxy_url)
            self._start_stream()
            if not self._wait_connected():
                raise OpenCodeServiceError(
                    "OpenCode event stream did not become ready. Check the server and try again.")
            if self.cancelled:
                self.signals.stopped.emit(self.request_id)
                return
            self._client.compact_session(self.session_id, self.request_id)
            self.signals.phase.emit(self.request_id, "Compaction queued")
            result, error = self._wait_terminal()
            if result == "cancelled":
                self.signals.stopped.emit(self.request_id)
            elif result == "failed":
                self.signals.failed.emit(
                    self.request_id, error or "OpenCode compaction failed.")
            else:
                self.signals.finished.emit(self.request_id)
        except Exception as exc:  # noqa: BLE001 - boundary: surface failure without crashing
            if self.cancelled:
                self.signals.stopped.emit(self.request_id)
            else:
                self.signals.failed.emit(self.request_id, str(exc))
        finally:
            self._stop_event.set()
            if self._client is not None:
                self._client.close_stream()
            thread = self._stream_thread
            if thread is not None and thread.is_alive():
                thread.join(timeout=1.0)
            self._client = None

    def _start_stream(self):
        self._stream_thread = spawn(
            self._stream_loop, name="skynet-opencode-compact")

    def _stream_loop(self):
        try:
            for event in self._client.events():
                if self._stop_event.is_set():
                    break
                self._events.put(("event", event))
        except Exception as exc:  # noqa: BLE001 - boundary: surface failure without crashing
            if not self._stop_event.is_set():
                self._events.put(("error", exc))
        finally:
            self._events.put(("eof", None))

    def _wait_connected(self):
        deadline = time.monotonic() + self.CONNECT_TIMEOUT
        while time.monotonic() < deadline and not self.cancelled:
            try:
                kind, payload = self._events.get(timeout=0.1)
            except queue.Empty:
                continue
            if kind == "error":
                raise payload
            if kind == "eof":
                raise OpenCodeServiceError(
                    "OpenCode closed the event stream before compaction started.")
            if (kind == "event" and isinstance(payload, dict)
                    and payload.get("type") == "server.connected"):
                return True
        return False

    def _wait_terminal(self):
        deadline = time.monotonic() + self.COMPACTION_TIMEOUT
        while time.monotonic() < deadline:
            if self.cancelled:
                return "cancelled", ""
            try:
                kind, payload = self._events.get(timeout=0.2)
            except queue.Empty:
                continue
            if kind == "error":
                raise payload
            if kind == "eof":
                raise OpenCodeServiceError(
                    "OpenCode disconnected while waiting for compaction.")
            if not isinstance(payload, dict):
                continue
            event_type = payload.get("type")
            data = payload.get("data", payload.get("properties"))
            data = data if isinstance(data, dict) else {}
            session_id = data.get("sessionID") or data.get("sessionId")
            if session_id and session_id != self.session_id:
                continue
            if event_type == "session.compaction.started":
                self.signals.phase.emit(self.request_id, "Compacting context")
            elif event_type == "session.compaction.ended":
                return "finished", ""
            elif event_type == "session.compaction.failed":
                return "failed", self._error_text(data)
        raise OpenCodeServiceError(
            "Compaction is still running; the server may finish it in the background.")

    @staticmethod
    def _error_text(data):
        error = data.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error.get("name") or error)
        if error:
            return str(error)
        return "OpenCode compaction failed."

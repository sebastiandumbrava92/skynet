"""Shared live speech worker lifecycle and transport helpers."""

from __future__ import annotations

import logging
import time
import uuid
from queue import Queue
from threading import Event, Lock
from typing import Any, Literal

from PySide6.QtCore import QObject, QRunnable, Signal

from skynet.domain.speech import (
    GOOGLE_LIVE_MAX_RECONNECTS,
    SpeechRequest,
    log_speech_event,
)
from skynet.platform.redaction import redact_text
from skynet.version import __version__

from .errors import SpeechError, _friendly_error

log = logging.getLogger(__name__)


class StreamingSpeechSignals(QObject):
    partial = Signal(str, str)
    transcribed = Signal(str, str)
    failed = Signal(str, str)
    status = Signal(str, str)
    finished = Signal(str)


GoogleLiveSignals = StreamingSpeechSignals
OpenAILiveSignals = StreamingSpeechSignals


def streaming_speech_available() -> bool:
    """Return whether the optional WebSocket client is available."""
    try:
        from websockets.sync.client import connect  # noqa: F401
    except ImportError:  # boundary: optional dependency probe
        return False
    return True


def _websocket_origin(parsed, *, provider_label: str) -> tuple[str, bool]:
    host = parsed.hostname
    if parsed.scheme not in ("http", "https") or not host:
        raise SpeechError(f"The {provider_label} live transcription endpoint is invalid.")
    local = (
        host in ("localhost", "127.0.0.1", "::1")
        or host.endswith(".localhost"))
    if parsed.scheme == "http" and not local:
        raise SpeechError(
            f"{provider_label} live transcription requires HTTPS.")
    scheme = "wss" if parsed.scheme == "https" else "ws"
    host_text = f"[{host}]" if ":" in host else host
    port = f":{parsed.port}" if parsed.port else ""
    return f"{scheme}://{host_text}{port}", local



def _websocket_connect(url: str, request: SpeechRequest, timeout: float,
                       *, additional_headers=None):
    from websockets.sync.client import connect

    kwargs: dict[str, Any] = {
        "open_timeout": max(1.0, min(float(timeout or 10), 5.0)),
        "close_timeout": 2.0,
        "max_size": 8 * 1024 * 1024,
        "compression": None,
        "user_agent_header": f"Skynet/{__version__}",
    }
    if additional_headers:
        kwargs["additional_headers"] = additional_headers
    proxy: str | Literal[True] = request.proxy_url or True
    try:
        return connect(url, proxy=proxy, **kwargs)
    except TypeError as exc:
        if "proxy" not in str(exc):
            raise
        if isinstance(proxy, str):
            raise SpeechError(
                "The installed websockets package cannot use the configured "
                "proxy. Update websockets or clear the proxy setting."
            ) from exc
        return connect(url, **kwargs)



def _close_live_connection(worker, connection, label: str) -> None:
    with worker._connection_lock:
        if worker._connection is connection:
            worker._connection = None
    try:
        connection.close()
    except Exception:  # boundary: closing transport
        log.debug("Could not close %s live connection", label, exc_info=True)



class LiveSpeechWorkerBase(QRunnable):
    """Common queue, cancellation, and connection lifecycle for live workers."""

    _provider_key = ""
    _unavailable_message = ""
    _connect_error_message = ""
    _lost_error_message = ""
    _debug_failure_message = "Live transcription failed"
    _close_label = "live"

    def __init__(
        self,
        request: SpeechRequest,
        session_id: str = "",
        *,
        timeout: float | None = None,
    ):
        super().__init__()
        self.request = request
        self.session_id = session_id or uuid.uuid4().hex
        self.timeout = float(
            request.request_timeout if timeout is None else timeout)
        self.signals = StreamingSpeechSignals()
        self._audio: Queue[bytes] = Queue()
        self._finish_event = Event()
        self._cancel_event = Event()
        self._connection = None
        self._connection_lock = Lock()

    def send_audio(self, pcm: bytes) -> None:
        if self._cancel_event.is_set() or self._finish_event.is_set():
            return
        data = bytes(pcm or b"")
        if data:
            self._audio.put(data)

    def finish(self) -> None:
        self._finish_event.set()

    def cancel(self) -> None:
        self._cancel_event.set()
        self._finish_event.set()
        with self._connection_lock:
            connection = self._connection
        if connection is not None:
            _close_live_connection(self, connection, self._close_label)

    @property
    def cancelled(self) -> bool:
        return self._cancel_event.is_set()

    @property
    def finished_input(self) -> bool:
        return self._finish_event.is_set()

    def _emit_partial_cleaned(
            self, last_emitted: list[str], cleaned: str) -> None:
        if cleaned and (not last_emitted or cleaned != last_emitted[0]):
            if last_emitted:
                last_emitted[0] = cleaned
            else:
                last_emitted.append(cleaned)
            self.signals.partial.emit(self.session_id, cleaned)

    def _emit_partial_text(self, last_emitted: str, combined: str) -> str:
        if combined and combined != last_emitted:
            self.signals.partial.emit(self.session_id, combined)
            return combined
        return last_emitted

    def _error_secrets(self) -> tuple[str, ...]:
        return (self.request.api_key,)

    def _run_reconnecting_live(
        self,
        *,
        availability_check,
        url_factory,
        connect,
        state: dict[str, Any],
        run_session,
        final_text,
        reset_state=None,
        on_session_error=None,
    ) -> None:
        last_emitted: list[str] = []
        last_emitted_cell = last_emitted
        reconnects = 0
        finished_ok = False
        try:
            if self._cancel_event.is_set():
                return
            if not availability_check():
                raise SpeechError(self._unavailable_message)
            url = url_factory()
            while not self._cancel_event.is_set():
                try:
                    connect_started = time.monotonic()
                    connection = connect(
                        url, self.request, min(self.timeout or 10.0, 5.0))
                    log_speech_event(
                        "stream_connect",
                        started_at=connect_started,
                        provider=self._provider_key,
                        mode="live",
                    )
                except Exception as exc:  # boundary: live transport failure
                    if self._cancel_event.is_set():
                        return
                    if self._finish_event.is_set():
                        raise SpeechError(self._connect_error_message) from exc
                    reconnects += 1
                    if reconnects > GOOGLE_LIVE_MAX_RECONNECTS:
                        raise SpeechError(self._connect_error_message) from exc
                    if self._cancel_event.wait(min(2.0, 0.5 * reconnects)):
                        return
                    continue
                with self._connection_lock:
                    self._connection = connection
                if reset_state is not None:
                    reset_state(state)
                action = "stop"
                reset_reconnects = False
                try:
                    action, reset_reconnects = run_session(
                        connection, state, last_emitted_cell)
                except SpeechError:
                    raise
                except Exception as exc:  # boundary: live transport failure
                    if self._cancel_event.is_set():
                        return
                    if self._finish_event.is_set():
                        finished_ok = True
                        break
                    reconnects += 1
                    if reconnects > GOOGLE_LIVE_MAX_RECONNECTS:
                        raise SpeechError(self._lost_error_message) from exc
                    if on_session_error is not None:
                        on_session_error(state)
                    if self._cancel_event.wait(min(2.0, 0.5 * reconnects)):
                        return
                    continue
                finally:
                    _close_live_connection(self, connection, self._close_label)
                # Reset the reconnect budget only after a session that actually
                # connected and returned normally, not merely on connect().
                reconnects = 0
                if action == "finished":
                    finished_ok = True
                    break
                if self._cancel_event.is_set():
                    return
                if action == "continue":
                    if reset_reconnects:
                        reconnects = 0
                    continue
                break
            if finished_ok:
                self._emit_final_transcript(state, final_text)
        except SpeechError as exc:
            self._emit_speech_error(exc)
        except Exception as exc:  # boundary: never crash the pool
            log.debug(self._debug_failure_message, exc_info=True)
            self._emit_unexpected_error(exc)
        finally:
            with self._connection_lock:
                self._connection = None
            self.signals.finished.emit(self.session_id)

    def _emit_final_transcript(self, state, final_text) -> None:
        if self._cancel_event.is_set():
            return
        text = final_text(state)
        self.signals.transcribed.emit(self.session_id, text)

    def _emit_speech_error(self, exc: SpeechError) -> None:
        if not self._cancel_event.is_set():
            self.signals.failed.emit(self.session_id, str(exc))

    def _emit_unexpected_error(self, exc: Exception) -> None:
        if self._cancel_event.is_set():
            return
        self.signals.failed.emit(
            self.session_id,
            redact_text(
                _friendly_error(exc),
                secrets=self._error_secrets(),
            ),
        )

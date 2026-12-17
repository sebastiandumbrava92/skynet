"""Speech workers and Qt signals."""

from __future__ import annotations

import logging
import time
import uuid
from threading import Event, Lock

from PySide6.QtCore import QObject, QRunnable, Signal

from skynet.domain.speech import (
    MAX_AUDIO_BYTES,
    SpeechRequest,
    clean_transcript,
    log_speech_event,
    meaningful_transcript,
    speech_diagnostics_enabled,
    wav_duration,
)
from skynet.platform.redaction import redact_text

from .batch import transcribe
from .errors import SpeechError, WhisperPrepareCancelled, _friendly_error
from .local_models import delete_local_model, prepare_local_model

log = logging.getLogger(__name__)


def _abort_connection(connection) -> None:
    abort = getattr(connection, "abort", None)
    if not callable(abort):
        return
    try:
        abort()
    except Exception:  # boundary: best-effort transport abort
        log.debug("Could not abort speech connection", exc_info=True)


class SpeechSignals(QObject):
    partial = Signal(str, str)
    transcribed = Signal(str, str)
    failed = Signal(str, str)
    status = Signal(str, str)
    progress = Signal(str, int)
    finished = Signal(str)


class WhisperPrepareSignals(QObject):
    status = Signal(str)
    progress = Signal(int)
    ready = Signal(str)
    failed = Signal(str)
    cancelled = Signal()
    finished = Signal()


class WhisperDeleteSignals(QObject):
    done = Signal(bool, str)
    finished = Signal()


class WhisperDeleteWorker(QRunnable):
    """Delete one cached local Whisper model off the GUI thread."""

    def __init__(self, model: str):
        super().__init__()
        self.model = str(model or "base")
        self.signals = WhisperDeleteSignals()

    def run(self) -> None:
        try:
            ok, message = delete_local_model(self.model)
        except Exception:  # boundary: filesystem or cache failure
            log.debug("Whisper deletion failed", exc_info=True)
            ok, message = False, "The Whisper model could not be deleted."
        try:
            self.signals.done.emit(ok, message)
        finally:
            self.signals.finished.emit()


class WhisperPrepareWorker(QRunnable):
    """Prepare (and, on first use, download) one local Whisper model."""

    def __init__(self, model: str):
        super().__init__()
        self.model = str(model or "base")
        self.signals = WhisperPrepareSignals()
        self._cancel_event = Event()

    def cancel(self) -> None:
        """Interrupt an in-progress Hugging Face model download."""
        self._cancel_event.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def run(self) -> None:
        try:
            if self._cancel_event.is_set():
                raise WhisperPrepareCancelled()
            prepare_local_model(
                self.model,
                status=lambda message: self.signals.status.emit(message),
                progress=lambda value: self.signals.progress.emit(
                    max(0, min(100, int(value)))),
                cancel_event=self._cancel_event,
            )
            if self._cancel_event.is_set():
                raise WhisperPrepareCancelled()
            self.signals.ready.emit(self.model)
        except WhisperPrepareCancelled:
            self.signals.cancelled.emit()
        except SpeechError as exc:
            if self._cancel_event.is_set():
                self.signals.cancelled.emit()
            else:
                self.signals.failed.emit(str(exc))
        except Exception:  # boundary: optional model runtime
            if self._cancel_event.is_set():
                self.signals.cancelled.emit()
                return
            log.debug("Whisper preparation failed", exc_info=True)
            self.signals.failed.emit(
                redact_text(
                    "Whisper preparation failed. Check the network and disk space.",
                    secrets=()))
        finally:
            self.signals.finished.emit()


class SpeechWorker(QRunnable):
    """Transcribe one in-memory WAV request off the GUI thread."""

    def __init__(
        self,
        request: SpeechRequest,
        audio: bytes,
        request_id: str = "",
        *,
        timeout: float | None = None,
        final: bool = True,
        context: str = "",
    ):
        super().__init__()
        self.request = request
        self.audio = bytes(audio or b"")
        self.request_id = request_id or uuid.uuid4().hex
        self.timeout = float(request.request_timeout if timeout is None else timeout)
        self.final = bool(final)
        self.context = str(context or "")
        self.signals = SpeechSignals()
        self._cancelled = Event()
        self._connections: list[object] = []
        self._connections_lock = Lock()

    def cancel(self) -> None:
        self._cancelled.set()
        with self._connections_lock:
            connections = list(self._connections)
        for connection in connections:
            _abort_connection(connection)

    def _track_connection(self, connection) -> None:
        with self._connections_lock:
            self._connections.append(connection)
            cancelled = self._cancelled.is_set()
        if cancelled:
            _abort_connection(connection)

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def run(self) -> None:
        started_at = time.monotonic()
        partial_logged = False
        try:
            if self._cancelled.is_set():
                return
            if not self.audio:
                raise SpeechError("No audio was captured.")
            if len(self.audio) > MAX_AUDIO_BYTES:
                raise SpeechError("The utterance is too long for the speech provider.")
            def report_progress(value):
                if not self._cancelled.is_set():
                    self.signals.progress.emit(
                        self.request_id, max(0, min(100, int(value))))

            def report_partial(value):
                nonlocal partial_logged
                if self._cancelled.is_set() or not value:
                    return
                cleaned = clean_transcript(
                    value, remove_fillers=self.request.dynamic_correct)
                if cleaned and meaningful_transcript(
                        cleaned, remove_fillers=self.request.dynamic_correct):
                    if not partial_logged:
                        partial_logged = True
                        log_speech_event(
                            "first_partial",
                            started_at=started_at,
                            provider=self.request.provider,
                            kind="final" if self.final else "live",
                        )
                    self.signals.partial.emit(self.request_id, cleaned)

            text = transcribe(
                self.request,
                self.audio,
                timeout=self.timeout,
                status=lambda message: self.signals.status.emit(
                    self.request_id, message),
                progress=report_progress,
                on_connection=self._track_connection,
                on_partial=report_partial,
                cancel_event=self._cancelled,
                final=self.final,
                context=self.context,
            )
            text = clean_transcript(
                text, remove_fillers=self.request.dynamic_correct)
            if speech_diagnostics_enabled():
                log_speech_event(
                    "request_result",
                    started_at=started_at,
                    provider=self.request.provider,
                    kind="final" if self.final else "live",
                    audio_seconds=wav_duration(self.audio),
                    has_text=bool(text),
                )
            if not meaningful_transcript(
                    text, remove_fillers=self.request.dynamic_correct):
                # Silence and Whisper-style timestamp placeholders are not
                # errors; an empty result simply leaves the composer alone.
                if not self._cancelled.is_set():
                    self.signals.transcribed.emit(self.request_id, "")
                return
            if not self._cancelled.is_set():
                self.signals.transcribed.emit(self.request_id, text)
        except SpeechError as exc:
            log_speech_event(
                "request_failed",
                started_at=started_at,
                provider=self.request.provider,
                kind="final" if self.final else "live",
            )
            if not self._cancelled.is_set():
                self.signals.failed.emit(self.request_id, str(exc))
        except Exception as exc:  # boundary: never crash the pool
            log.debug("Speech request failed", exc_info=True)
            log_speech_event(
                "request_failed",
                started_at=started_at,
                provider=self.request.provider,
                kind="final" if self.final else "live",
            )
            if not self._cancelled.is_set():
                self.signals.failed.emit(
                    self.request_id,
                    redact_text(
                        _friendly_error(exc),
                        secrets=(self.request.api_key,),
                    ),
                )
        finally:
            with self._connections_lock:
                self._connections.clear()
            self.signals.finished.emit(self.request_id)


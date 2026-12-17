"""Local streaming Whisper worker."""

from __future__ import annotations

import logging
import time
from queue import Empty
from threading import Event

from skynet.domain.speech import (
    LOCAL_LIVE_DECODE_INTERVAL_SECONDS,
    LOCAL_LIVE_MIN_AUDIO_SECONDS,
    LOCAL_LIVE_WINDOW_SECONDS,
    SAMPLE_RATE,
    SAMPLE_WIDTH,
    SpeechRequest,
    bounded_dictation_context,
    pcm_to_wav,
)
from skynet.platform.redaction import redact_text

from .batch import _transcribe_local
from .errors import SpeechError, _friendly_error
from .live_base import LiveSpeechWorkerBase

log = logging.getLogger(__name__)


class LocalStreamingSpeechWorker(LiveSpeechWorkerBase):
    """VAD-segmented incremental local Whisper decoding over captured PCM."""

    def __init__(
        self,
        request: SpeechRequest,
        session_id: str = "",
        *,
        timeout: float | None = None,
    ):
        super().__init__(request, session_id, timeout=timeout)
        self._pause_event = Event()
        self._speech_active = True

    def set_speech_active(self, active: bool) -> None:
        self._speech_active = bool(active)
        if self._speech_active:
            self._pause_event.clear()
        else:
            self._pause_event.set()

    def _decode(self, pcm: bytes | bytearray, finalized: list[str],
                *, final: bool) -> str:
        if not pcm:
            return ""
        context = bounded_dictation_context(" ".join(finalized))
        return _transcribe_local(
            self.request,
            pcm_to_wav(bytes(pcm)),
            cancel_event=self._cancel_event,
            final=final,
            context=context,
        )

    def run(self) -> None:
        finalized: list[str] = []
        current = bytearray()
        last_decode = 0.0
        last_decoded_size = -1
        last_emitted = ""
        min_bytes = int(
            LOCAL_LIVE_MIN_AUDIO_SECONDS * SAMPLE_RATE * SAMPLE_WIDTH)
        window_bytes = int(
            LOCAL_LIVE_WINDOW_SECONDS * SAMPLE_RATE * SAMPLE_WIDTH)
        try:
            if self._cancel_event.is_set():
                return
            while not self._cancel_event.is_set():
                try:
                    chunk = self._audio.get(timeout=0.05)
                except Empty:
                    chunk = None
                if chunk is not None:
                    current.extend(chunk)
                    while True:
                        try:
                            current.extend(self._audio.get_nowait())
                        except Empty:
                            break
                now = time.monotonic()
                if self._finish_event.is_set():
                    while True:
                        try:
                            current.extend(self._audio.get_nowait())
                        except Empty:
                            break
                    if current:
                        text = self._decode(current, finalized, final=True)
                        if text:
                            finalized.append(text)
                        current.clear()
                    break
                if self._pause_event.is_set():
                    self._pause_event.clear()
                    if len(current) >= min_bytes:
                        text = self._decode(current, finalized, final=True)
                        if text:
                            finalized.append(text)
                        combined = " ".join(
                            part for part in finalized if part).strip()
                        last_emitted = self._emit_partial_text(
                            last_emitted, combined)
                    current.clear()
                    last_decode = now
                    last_decoded_size = -1
                    continue
                if (len(current) >= min_bytes
                        and len(current) != last_decoded_size
                        and now - last_decode
                        >= LOCAL_LIVE_DECODE_INTERVAL_SECONDS):
                    window = bytes(current[-window_bytes:])
                    preview = self._decode(window, finalized, final=False)
                    last_decoded_size = len(current)
                    combined = " ".join(
                        part for part in [*finalized, preview]
                        if part).strip()
                    last_emitted = self._emit_partial_text(
                        last_emitted, combined)
                    last_decode = now
            if not self._cancel_event.is_set():
                text = " ".join(
                    part for part in finalized if part).strip()
                self.signals.transcribed.emit(self.session_id, text)
        except SpeechError as exc:
            if not self._cancel_event.is_set():
                self.signals.failed.emit(self.session_id, str(exc))
        except Exception as exc:  # boundary: never crash the pool
            log.debug("Local streaming transcription failed", exc_info=True)
            if not self._cancel_event.is_set():
                self.signals.failed.emit(
                    self.session_id,
                    redact_text(
                        _friendly_error(exc),
                        secrets=(),
                    ),
                )
        finally:
            self.signals.finished.emit(self.session_id)

"""Composer dictation state machine and live segment replacement."""

from __future__ import annotations

import time as _time

from PySide6.QtCore import QObject, QTimer, Signal

from skynet.domain.speech import (
    LIVE_PARTIAL_DURATION_FACTOR,
    LIVE_PARTIAL_LATENCY_CAP_SECONDS,
    LIVE_PARTIAL_LATENCY_FACTOR,
    LIVE_PARTIAL_MAX_INTERVAL_SECONDS,
    LIVE_PARTIAL_MIN_INTERVAL_SECONDS,
    LIVE_PARTIAL_SLOWDOWN_AUDIO_SECONDS,
    MAX_SEGMENT_SECONDS,
    OPENAI_REALTIME_TURN_COMMIT_SECONDS,
    STABLE_PREFIX_AUDIO_SECONDS,
    STABLE_PREFIX_PAUSE_SECONDS,
    STOP_REUSE_AGE_SECONDS,
    STREAMING_FINALIZE_TIMEOUT_SECONDS,
    SUPERSEDE_AGE_SECONDS,
    SpeechRequest,
    log_speech_event,
    resolve_speech_request,
    wav_is_silent,
    wav_pcm_bytes,
    wav_tail_is_ignorable,
)
from skynet.providers import (
    GoogleLiveSpeechWorker,
    LocalStreamingSpeechWorker,
    OpenAILiveSpeechWorker,
    SpeechError,
    SpeechWorker,
    google_live_available,
    hold_local_model,
    local_model_loaded,
    openai_live_available,
    release_local_model,
)
from skynet.ui.chat.dictated_text import LiveDictatedRange
from skynet.ui.chat.speech_dispatch import SnapshotDispatcher
from skynet.ui.chat.speech_model_actions import LocalModelActions
from skynet.ui.shared.audio_capture import AudioCapture
from skynet.ui.shared.widgets.dictate_button import (
    DICTATE_STATE_ACCESSIBLE_NAMES,
    DICTATE_STATE_FINALIZING,
    DICTATE_STATE_IDLE,
    DICTATE_STATE_LISTENING,
    DICTATE_STATE_STARTING,
    DICTATE_STATE_TOOLTIPS,
)


class SpeechController(QObject):
    """Own one dictation session and the composer's dictated text range.

    The controller is deliberately inert while ``speech_enabled`` is false: it
    creates no capture device and starts no worker. The capture factory is
    injectable so tests can exercise text replacement without a microphone.
    """

    state_changed = Signal(str)
    level_changed = Signal(float)
    spectrum_changed = Signal(object)

    def __init__(
        self,
        *,
        settings,
        settings_service=None,
        connections=None,
        start_worker=None,
        show_toast=None,
        parent=None,
        capture_factory=AudioCapture,
        local_model_ready=None,
    ):
        super().__init__(parent)
        self.settings = settings if settings is not None else {}
        self.settings_service = settings_service
        self.connections = connections if connections is not None else []
        self.start_worker = start_worker
        self.show_toast = show_toast or (lambda *args, **kwargs: None)
        self.capture_factory = capture_factory
        self.local_model_ready = local_model_ready
        self._composer = None
        self._button = None
        self._shortcut = None
        self._capture = None
        self._text = LiveDictatedRange()
        self._model_actions = LocalModelActions(self)
        self._dispatch_state = SnapshotDispatcher(self)
        self._last_status = ""
        self._last_progress = -1
        self._request: SpeechRequest | None = None
        self._state = DICTATE_STATE_IDLE
        self._recording = False
        self._finalizing = False
        self._token = 0
        self._page_active = True
        self._held_local_model = ""
        self._speech_active = False
        self._stable_commit_pending = False
        self._deadline_timer = QTimer(self)
        self._deadline_timer.setSingleShot(True)
        self._deadline_timer.timeout.connect(self._deadline_expired)
        self._stable_commit_timer = QTimer(self)
        self._stable_commit_timer.setSingleShot(True)
        self._stable_commit_timer.timeout.connect(
            self._try_commit_stable_prefix)
        self._live_timer = QTimer(self)
        self._live_timer.setSingleShot(True)
        self._live_timer.timeout.connect(self._dispatch_pending_live)
        self._live_commit_timer = QTimer(self)
        self._live_commit_timer.setSingleShot(True)
        self._live_commit_timer.timeout.connect(self._commit_streaming_turn)
        self._session_started_at = 0.0
        self._pending_live_since = 0.0
        self._stop_requested_at = 0.0
        self._streaming_worker = None
        self._streaming_session_id = ""
        self._streaming_final_audio = b""
        self._streaming_pcm_bytes = 0
        self._final_pass_worker = None
        self._final_pass_request_id = ""

    # -- public surface --------------------------------------------------

    @property
    def enabled(self) -> bool:
        return bool(self.settings.get("speech_enabled", False))

    @property
    def state(self) -> str:
        return self._state

    @property
    def recording(self) -> bool:
        return self._recording

    @property
    def finalizing(self) -> bool:
        return self._finalizing

    def attach(self, composer, button, shortcut=None) -> None:
        self._composer = composer
        self._text.attach(composer)
        self._button = button
        self._shortcut = shortcut
        if button is not None:
            button.clicked.connect(self.toggle)
            button.setCheckable(False)
        self.sync_enabled()

    def sync_enabled(self) -> None:
        enabled = self.enabled
        if not enabled:
            if self._model_actions.start_prepare_worker is not None:
                self._cancel_start_preparation(announce=False)
            if self._recording or self._finalizing or self._capture is not None:
                self.stop(final=False)
        if self._button is not None:
            self._button.setVisible(enabled)
        self._sync_shortcut()
        if not enabled or self._state == DICTATE_STATE_IDLE:
            self._set_state(DICTATE_STATE_IDLE, force=True)

    def _sync_shortcut(self) -> None:
        if self._shortcut is not None:
            self._shortcut.setEnabled(self.enabled and self._page_active)

    def set_page_active(self, active: bool) -> None:
        """Gate dictation to the Chat page and end any session when leaving."""
        active = bool(active)
        self._page_active = active
        if not active:
            if self._model_actions.start_prepare_worker is not None:
                self._cancel_start_preparation(announce=False)
            if self._recording or self._finalizing or self._capture is not None:
                self.stop(final=False)
        self._sync_shortcut()

    def toggle(self) -> None:
        if not self.enabled or not self._page_active:
            return
        if self._state == DICTATE_STATE_IDLE:
            self.start()
        elif self._state == DICTATE_STATE_STARTING:
            self._cancel_start_preparation()
        elif self._state == DICTATE_STATE_LISTENING:
            self.stop(final=True)
        # Finalizing stays non-interactive.

    def start(self) -> bool:
        if not self.enabled or not self._page_active or self._state != DICTATE_STATE_IDLE:
            return False
        request, reason = resolve_speech_request(self.settings, self.connections)
        if request is None:
            self._toast(reason)
            self._set_state(DICTATE_STATE_IDLE, force=True)
            return False
        if self._composer is None or self._button is None:
            return False
        if self.start_worker is None:
            self._toast("Speech input is unavailable in this build.")
            self._set_state(DICTATE_STATE_IDLE, force=True)
            return False
        if request.provider == "local" and not self._local_model_is_ready(
                request.local_model):
            if self._model_actions.prepare_worker is not None:
                self._toast(
                    "Whisper model preparation is already running in Settings.")
                return False
            return self._prepare_before_start(request)
        return self._start_capture(request)

    def _local_model_is_ready(self, model) -> bool:
        checker = self.local_model_ready or local_model_loaded
        try:
            return bool(checker(str(model or "base")))
        except Exception:  # noqa: BLE001 - boundary: optional model probe
            return False

    def _prepare_before_start(self, request: SpeechRequest) -> bool:
        return self._model_actions.prepare_before_start(request)

    def _reset_session_state(self) -> None:
        self._recording = False
        self._finalizing = False
        self._dispatch_state.in_flight = False
        self._dispatch_state.pending_live = b""
        self._dispatch_state.pending_final_audio = b""
        self._dispatch_state.segment_rollover_pending = False
        self._dispatch_state.last_dispatched_wav = b""
        self._dispatch_state.dispatched_size = 0
        self._dispatch_state.dispatched_at = 0.0
        self._dispatch_state.last_live_dispatch_at = 0.0
        self._dispatch_state.last_live_latency = 0.0
        self._dispatch_state.live_started_at = 0.0
        self._session_started_at = 0.0
        self._pending_live_since = 0.0
        self._stop_requested_at = 0.0
        self._dispatch_state.sequence = 0
        self._dispatch_state.active_sequence = 0
        self._last_status = ""
        self._last_progress = -1
        self._text.reset_session()
        self._speech_active = False
        self._stable_commit_pending = False
        self._dispatch_state.deadline_request_id = ""
        self._deadline_timer.stop()
        self._stable_commit_timer.stop()
        self._live_timer.stop()
        self._live_commit_timer.stop()
        self._streaming_worker = None
        self._streaming_session_id = ""
        self._streaming_final_audio = b""
        self._streaming_pcm_bytes = 0
        self._final_pass_worker = None
        self._final_pass_request_id = ""

    def _cancel_start_preparation(self, *, announce: bool = True) -> bool:
        return self._model_actions.cancel_start_preparation(announce=announce)

    def _start_capture(self, request: SpeechRequest) -> bool:
        if not self.enabled or not self._page_active:
            self._set_state(DICTATE_STATE_IDLE, force=True)
            return False
        if self._composer is None or self._button is None:
            self._set_state(DICTATE_STATE_IDLE, force=True)
            return False
        if self.start_worker is None:
            self._toast("Speech input is unavailable in this build.")
            self._set_state(DICTATE_STATE_IDLE, force=True)
            return False
        if request.streams_audio and not request.local_live:
            available = (
                google_live_available() if request.google_live
                else openai_live_available())
            if not available:
                request = request.standard_model_request()
                log_speech_event(
                    "mode_fallback", provider=request.provider,
                    reason="missing-websockets")
        preferred = str(self.settings.get("speech_input_device", "") or "")
        try:
            capture = self.capture_factory(self, preferred_device_id=preferred)
        except TypeError:
            capture = self.capture_factory(self)
        capture.chunk_ready.connect(self._handle_chunk)
        capture.failed.connect(self._capture_failed)
        level_signal = getattr(capture, "level_changed", None)
        if level_signal is not None:
            level_signal.connect(self._handle_level)
        spectrum_signal = getattr(capture, "spectrum_changed", None)
        if spectrum_signal is not None:
            spectrum_signal.connect(self._handle_spectrum)
        speech_state_signal = getattr(capture, "speech_state_changed", None)
        if speech_state_signal is not None:
            speech_state_signal.connect(self._handle_speech_state)
        pcm_signal = getattr(capture, "pcm_ready", None)
        if pcm_signal is not None and request.streams_audio:
            pcm_signal.connect(self._handle_pcm_chunk)
        self._capture = capture
        self._request = request
        self._reset_session_state()
        self._token += 1
        if request.streams_audio:
            self._create_streaming_worker(request)
        self._set_state(DICTATE_STATE_STARTING, force=True)
        self._button.update()
        try:
            started = capture.start()
        except Exception:  # noqa: BLE001 - boundary: device backend failure
            started = False
            self._toast("The microphone could not be opened.")
        if not started:
            if self._streaming_worker is not None:
                self._streaming_worker.cancel()
                self._streaming_worker = None
                self._streaming_session_id = ""
            self._capture = None
            self._request = None
            try:
                capture.deleteLater()
            except RuntimeError:
                pass
            self._set_state(DICTATE_STATE_IDLE)
            return False
        self._recording = True
        if request.provider == "local":
            try:
                self._held_local_model = hold_local_model(
                    request.local_model)
            except SpeechError as exc:
                self._toast(str(exc))
                self.stop(final=False)
                return False
        self._begin_segment()
        if self._streaming_worker is not None:
            try:
                self.start_worker(self._streaming_worker)
            except Exception:  # noqa: BLE001 - boundary: pool may be shutting down
                self.stop(final=False)
                self._toast("Live transcription could not start.")
                return False
        self._session_started_at = _time.monotonic()
        self._stop_requested_at = 0.0
        log_speech_event(
            "session_start",
            provider=request.provider,
            mode="live" if request.streams_audio else "snapshot",
            local_streaming=bool(request.local_live),
        )
        self._set_state(DICTATE_STATE_LISTENING)
        return True

    def stop(self, *, final: bool = True) -> None:
        if not self._recording and not self._finalizing:
            if self._state == DICTATE_STATE_STARTING:
                self._cancel_start_preparation(announce=False)
            return
        was_recording = self._recording
        if not self._stop_requested_at:
            self._stop_requested_at = _time.monotonic()
        log_speech_event(
            "stop_requested",
            final=bool(final),
            was_recording=bool(was_recording),
        )
        self._recording = False
        self._dispatch_state.pending_live = b""
        self._pending_live_since = 0.0
        self._speech_active = False
        self._stable_commit_pending = False
        self._stable_commit_timer.stop()
        self._live_timer.stop()
        self._live_commit_timer.stop()
        capture, self._capture = self._capture, None
        final_audio = b""
        if capture is not None:
            final_audio = capture.stop()
            capture.deleteLater()
        if not final:
            self._finish()
            return
        meaningful_final = bool(final_audio) and not wav_is_silent(final_audio)
        if self._streaming_worker is not None:
            self._streaming_final_audio = bytes(final_audio or b"")
            pcm = wav_pcm_bytes(self._streaming_final_audio)
            if len(pcm) > self._streaming_pcm_bytes:
                try:
                    self._streaming_worker.send_audio(
                        pcm[self._streaming_pcm_bytes:])
                    self._streaming_pcm_bytes = len(pcm)
                except Exception:  # noqa: BLE001,S110 - best-effort final tail
                    pass
            if (was_recording and self._streaming_worker is not None
                    and (meaningful_final
                         or self._text.current_segment_text.strip())):
                self._finalizing = True
                self._set_state(DICTATE_STATE_FINALIZING)
                self._streaming_worker.finish()
                self._dispatch_state.deadline_request_id = self._streaming_session_id
                timeout = STREAMING_FINALIZE_TIMEOUT_SECONDS + 1.5
                if (self._request is not None
                        and self._request.provider == "local"):
                    timeout = max(timeout, self._request.request_timeout + 1.5)
                self._deadline_timer.start(max(1, round(timeout * 1000)))
                return
            self._finish()
            return
        if was_recording and meaningful_final:
            self._finalizing = True
            self._set_state(DICTATE_STATE_FINALIZING)
            if self._dispatch_state.in_flight:
                if self._dispatch_state.segment_rollover_pending:
                    # The in-flight request closes the previous 30-second
                    # segment. Let it land before transcribing this segment.
                    self._dispatch_state.pending_final_audio = final_audio
                    return
                has_new_audio = (
                    len(final_audio) > self._dispatch_state.dispatched_size
                    and not wav_tail_is_ignorable(
                        final_audio, self._dispatch_state.dispatched_size)
                )
                in_flight_age = _time.monotonic() - self._dispatch_state.dispatched_at
                if (has_new_audio
                        or in_flight_age > STOP_REUSE_AGE_SECONDS):
                    # Supersede a live request that is either missing new
                    # audio or old/stalled enough to threaten Stop latency.
                    self._retire_active_worker(reason="stop")
                    if not self._dispatch(final_audio, final=True):
                        self._finish()
                return
            if not self._dispatch(final_audio, final=True):
                self._finish()
            return
        if self._dispatch_state.in_flight:
            self._finalizing = True
            self._set_state(DICTATE_STATE_FINALIZING)
            return
        self._finish()

    def prepare_local_model(
        self,
        model,
        *,
        on_status=None,
        on_progress=None,
        on_done=None,
        on_cancelled=None,
    ) -> bool:
        """Prepare a local Whisper model in the app worker pool."""
        return self._model_actions.prepare_local_model(
            model,
            on_status=on_status,
            on_progress=on_progress,
            on_done=on_done,
            on_cancelled=on_cancelled,
        )

    def cancel_local_model(self) -> bool:
        """Interrupt an active local Whisper model preparation/download."""
        return self._model_actions.cancel_local_model()

    def delete_local_model(self, model, *, on_done=None) -> bool:
        """Delete one cached local Whisper model in the app worker pool."""
        return self._model_actions.delete_local_model(model, on_done=on_done)

    def shutdown(self) -> None:
        self._deadline_timer.stop()
        self._stable_commit_timer.stop()
        workers = list(self._dispatch_state.retired_workers.values())
        if self._dispatch_state.worker is not None:
            workers.append(self._dispatch_state.worker)
        if self._streaming_worker is not None:
            workers.append(self._streaming_worker)
        if self._final_pass_worker is not None:
            workers.append(self._final_pass_worker)
        for worker in workers:
            cancel = getattr(worker, "cancel", None)
            if not callable(cancel):
                continue
            try:
                cancel()
            except Exception:  # noqa: BLE001,S110 - best-effort shutdown
                pass
        for prepare_worker in (
                self._model_actions.prepare_worker, self._model_actions.start_prepare_worker):
            if prepare_worker is None:
                continue
            try:
                prepare_worker.cancel()
            except Exception:  # noqa: BLE001,S110 - best-effort shutdown
                pass
        self.stop(final=False)
        self._model_actions.pending_request = None
        if self._state == DICTATE_STATE_STARTING:
            self._set_state(DICTATE_STATE_IDLE, force=True)

    # -- capture and worker events ---------------------------------------

    def _handle_level(self, value: float) -> None:
        if not self._recording:
            return
        try:
            level = float(value)
        except (TypeError, ValueError):
            return
        self.level_changed.emit(max(0.0, min(1.0, level)))

    def _handle_spectrum(self, value) -> None:
        if not self._recording:
            return
        try:
            bands = tuple(
                max(0.0, min(1.0, float(band))) for band in (value or ()))
        except (TypeError, ValueError):
            return
        self.spectrum_changed.emit(bands)

    def _create_streaming_worker(self, request: SpeechRequest):
        self._dispatch_state.sequence += 1
        self._dispatch_state.active_sequence = self._dispatch_state.sequence
        session_id = f"{self._token}-{self._dispatch_state.sequence}"
        worker_class: type[
            GoogleLiveSpeechWorker
            | OpenAILiveSpeechWorker
            | LocalStreamingSpeechWorker
        ]
        if request.google_live:
            worker_class = GoogleLiveSpeechWorker
        elif request.openai_live:
            worker_class = OpenAILiveSpeechWorker
        else:
            worker_class = LocalStreamingSpeechWorker
        worker = worker_class(
            request, session_id, timeout=request.request_timeout)
        worker.signals.partial.connect(self._handle_streaming_partial)
        worker.signals.transcribed.connect(
            self._handle_streaming_transcribed)
        worker.signals.failed.connect(self._handle_streaming_failed)
        worker.signals.status.connect(self._handle_streaming_status)
        worker.signals.finished.connect(self._handle_streaming_finished)
        self._streaming_worker = worker
        self._streaming_session_id = session_id
        return worker

    def _rollover_streaming_segment(self, pending_pcm: bytes = b"") -> bool:
        """Commit text and start a fresh bounded streaming audio segment."""
        if (not self._recording or self._request is None
                or self._streaming_worker is None):
            return False
        capture = self._capture
        old_worker = self._streaming_worker
        self._commit_segment()
        self._streaming_worker = None
        self._streaming_session_id = ""
        cancel = getattr(old_worker, "cancel", None)
        if callable(cancel):
            try:
                cancel()
            except Exception:  # noqa: BLE001,S110 - best-effort cleanup
                pass
        self._streaming_pcm_bytes = 0
        self._streaming_final_audio = b""
        if capture is not None:
            reset = getattr(capture, "reset_buffer", None)
            if callable(reset):
                reset()
        worker = self._create_streaming_worker(self._request)
        data = bytes(pending_pcm or b"")
        if data and capture is not None:
            prime = getattr(capture, "prime_buffer", None)
            if callable(prime):
                prime(data)
        if self.start_worker is None:
            self._streaming_worker = None
            self._streaming_session_id = ""
            self.stop(final=False)
            return False
        try:
            self.start_worker(worker)
        except Exception:  # noqa: BLE001 - boundary: pool may be shutting down
            self._streaming_worker = None
            self._streaming_session_id = ""
            self._toast("Live transcription could not continue.")
            self.stop(final=False)
            return False
        if data:
            try:
                worker.send_audio(data)
            except Exception:  # noqa: BLE001,S110 - best-effort segment audio
                pass
            self._streaming_pcm_bytes = len(data)
        return True

    def _handle_pcm_chunk(self, data) -> None:
        worker = self._streaming_worker
        if worker is None or not (self._recording or self._finalizing):
            return
        if data:
            chunk = bytes(data)
            if self._recording and self._streaming_worker is not None:
                capture = self._capture
                try:
                    duration = float(getattr(capture, "duration", 0.0) or 0.0)
                except (TypeError, ValueError):
                    duration = 0.0
                if duration >= MAX_SEGMENT_SECONDS:
                    self._rollover_streaming_segment(chunk)
                    return
            self._streaming_pcm_bytes += len(chunk)
            worker.send_audio(chunk)

    def _handle_chunk(self, wav: bytes) -> None:
        if not self._recording or self._request is None or not wav:
            return
        if self._streaming_worker is not None:
            capture = self._capture
            try:
                duration = float(getattr(capture, "duration", 0.0) or 0.0)
            except (TypeError, ValueError):
                duration = 0.0
            if duration >= MAX_SEGMENT_SECONDS:
                self._rollover_streaming_segment()
            return
        capture = self._capture
        if self._dispatch_state.in_flight:
            if (capture is not None
                    and capture.duration >= MAX_SEGMENT_SECONDS
                    and not self._dispatch_state.segment_rollover_pending):
                self._dispatch_state.pending_live = b""
                self._retire_active_worker(reason="rollover")
                self._dispatch_segment_boundary(
                    self._latest_capture_wav(wav))
                return
            # Coalesce live chunks so the newest snapshot runs as soon as the
            # active request finishes instead of waiting for another timer tick.
            if not self._pending_live_since:
                self._pending_live_since = _time.monotonic()
            self._dispatch_state.pending_live = wav
            if (self._request is not None
                    and self._dispatch_state.dispatched_at
                    and _time.monotonic() - self._dispatch_state.dispatched_at
                    >= SUPERSEDE_AGE_SECONDS
                    and not self._dispatch_state.segment_rollover_pending):
                self._retire_active_worker(reason="age")
                self._dispatch_state.pending_live = b""
                self._dispatch_pending(self._latest_capture_wav(wav))
            return
        if wav == self._dispatch_state.last_dispatched_wav:
            return
        if capture is not None and capture.duration >= MAX_SEGMENT_SECONDS:
            self._dispatch_segment_boundary(wav)
            return
        self._queue_live_snapshot(wav)

    def _live_dispatch_delay(self) -> float:
        if not self._dispatch_state.last_live_dispatch_at:
            return 0.0
        duration = 0.0
        capture = self._capture
        if capture is not None:
            try:
                duration = float(getattr(capture, "duration", 0.0) or 0.0)
            except (TypeError, ValueError):
                duration = 0.0
        interval = 0.0
        if duration >= LIVE_PARTIAL_SLOWDOWN_AUDIO_SECONDS:
            interval = min(
                LIVE_PARTIAL_MAX_INTERVAL_SECONDS,
                max(LIVE_PARTIAL_MIN_INTERVAL_SECONDS,
                    duration * LIVE_PARTIAL_DURATION_FACTOR))
        if self._dispatch_state.last_live_latency > 0:
            interval = max(
                interval,
                min(LIVE_PARTIAL_LATENCY_CAP_SECONDS,
                    self._dispatch_state.last_live_latency * LIVE_PARTIAL_LATENCY_FACTOR))
        if interval <= 0:
            return 0.0
        elapsed = max(0.0, _time.monotonic() - self._dispatch_state.last_live_dispatch_at)
        return max(0.0, interval - elapsed)

    def _queue_live_snapshot(self, wav: bytes) -> None:
        if self._dispatch_state.in_flight:
            if not self._pending_live_since:
                self._pending_live_since = _time.monotonic()
            self._dispatch_state.pending_live = wav
            return
        latest = self._latest_capture_wav(wav)
        self._dispatch_state.pending_live = latest
        if not self._pending_live_since:
            self._pending_live_since = _time.monotonic()
        delay = self._live_dispatch_delay()
        if delay > 0:
            self._live_timer.start(max(1, round(delay * 1000)))
            return
        self._dispatch_pending_live()

    def _dispatch_pending_live(self) -> None:
        self._live_timer.stop()
        if (not self._recording or self._request is None
                or self._dispatch_state.in_flight):
            return
        pending, self._dispatch_state.pending_live = self._dispatch_state.pending_live, b""
        if not pending:
            return
        capture = self._capture
        if capture is not None and capture.duration >= MAX_SEGMENT_SECONDS:
            self._dispatch_segment_boundary(
                self._latest_capture_wav(pending))
            return
        self._dispatch(pending, final=False)

    def _handle_speech_state(self, active: bool) -> None:
        if not self._recording:
            return
        self._speech_active = bool(active)
        if active:
            self._stable_commit_timer.stop()
            self._stable_commit_pending = False
            self._live_commit_timer.stop()
            if self._streaming_worker is not None:
                set_active = getattr(
                    self._streaming_worker, "set_speech_active", None)
                if callable(set_active):
                    set_active(True)
            return
        if self._streaming_worker is not None:
            commit = getattr(self._streaming_worker, "commit_audio", None)
            if callable(commit):
                self._live_commit_timer.start(max(
                    1, round(OPENAI_REALTIME_TURN_COMMIT_SECONDS * 1000)))
            else:
                set_active = getattr(
                    self._streaming_worker, "set_speech_active", None)
                if callable(set_active):
                    set_active(bool(active))
            return
        if not self._recorded_audio_duration_is_commit_eligible():
            return
        if not self._stable_commit_timer.isActive():
            self._stable_commit_timer.start(
                max(1, round(STABLE_PREFIX_PAUSE_SECONDS * 1000)))

    def _commit_streaming_turn(self) -> None:
        self._live_commit_timer.stop()
        worker = self._streaming_worker
        if worker is None or not self._recording:
            return
        commit = getattr(worker, "commit_audio", None)
        if callable(commit):
            try:
                commit()
            except Exception:  # noqa: BLE001,S110 - best-effort streaming
                pass

    def _recorded_audio_duration_is_commit_eligible(self) -> bool:
        capture = self._capture
        if capture is None:
            return False
        try:
            duration = float(getattr(capture, "duration", 0.0))
        except (TypeError, ValueError):
            return False
        return duration >= STABLE_PREFIX_AUDIO_SECONDS

    def _try_commit_stable_prefix(self) -> None:
        self._stable_commit_timer.stop()
        if (not self._recording or self._speech_active
                or not self._recorded_audio_duration_is_commit_eligible()):
            return
        if self._dispatch_state.in_flight:
            self._stable_commit_pending = True
            return
        self._commit_stable_prefix_now()

    def _commit_stable_prefix_now(self) -> None:
        if not self._recording:
            return
        if not self._text.current_segment_text.strip():
            self._stable_commit_pending = False
            return
        capture = self._capture
        if capture is not None:
            reset = getattr(capture, "reset_buffer", None)
            if callable(reset):
                reset()
        self._dispatch_state.pending_live = b""
        self._dispatch_state.last_dispatched_wav = b""
        self._dispatch_state.dispatched_size = 0
        self._commit_segment()
        self._stable_commit_pending = False

    def _latest_capture_wav(self, fallback: bytes) -> bytes:
        capture = self._capture
        snapshot = getattr(capture, "snapshot", None)
        if callable(snapshot):
            try:
                data = snapshot()
            except Exception:  # noqa: BLE001 - boundary: capture backend
                data = b""
            if data:
                return bytes(data)
        return bytes(fallback or b"")

    def _dispatch_segment_boundary(self, wav: bytes) -> bool:
        capture = self._capture
        if not self._dispatch(wav, final=True):
            return False
        self._dispatch_state.segment_rollover_pending = True
        self._dispatch_state.pending_live = b""
        self._dispatch_state.last_dispatched_wav = b""
        self._dispatch_state.dispatched_size = 0
        if capture is not None:
            reset = getattr(capture, "reset_buffer", None)
            if callable(reset):
                reset()
        return True

    def _dispatch_pending(self, pending: bytes) -> bool:
        capture = self._capture
        if capture is not None and capture.duration >= MAX_SEGMENT_SECONDS:
            return self._dispatch_segment_boundary(
                self._latest_capture_wav(pending))
        return self._dispatch(pending, final=False)

    def _capture_failed(self, message: str) -> None:
        self._toast(message)
        if self._recording or self._finalizing:
            self.stop(final=False)
        elif self._state == DICTATE_STATE_STARTING:
            self._set_state(DICTATE_STATE_IDLE)

    def _dispatch(self, wav: bytes, *, final: bool = False) -> bool:
        return self._dispatch_state.dispatch(wav, final=final)

    def _retire_active_worker(self, *, reason: str = "superseded") -> None:
        self._dispatch_state.retire_active_worker(reason=reason)

    def _deadline_expired(self) -> None:
        request_id = self._dispatch_state.deadline_request_id
        if not request_id or not self._matches(request_id):
            return
        if (self._streaming_worker is not None
                and request_id == self._streaming_session_id):
            self._deadline_timer.stop()
            self._dispatch_state.deadline_request_id = ""
            self._streaming_worker.cancel()
            if self._finalizing or self._recording:
                self._finish()
            self._publish_status(
                "Live transcription did not respond in time; continuing.")
            return
        if (self._final_pass_worker is not None
                and request_id == self._final_pass_request_id):
            self._deadline_timer.stop()
            self._dispatch_state.deadline_request_id = ""
            worker = self._final_pass_worker
            self._final_pass_worker = None
            self._final_pass_request_id = ""
            cancel = getattr(worker, "cancel", None)
            if callable(cancel):
                try:
                    cancel()
                except Exception:  # noqa: BLE001,S110 - best-effort cleanup
                    pass
            if self._finalizing or self._recording:
                self._finish()
            self._publish_status(
                "Final transcription did not respond in time; continuing.")
            return
        if not self._dispatch_state.in_flight:
            return
        worker = self._dispatch_state.worker
        is_final = bool(getattr(worker, "final", False))
        if is_final:
            self._failed(request_id, "The speech provider did not respond in time.")
            return
        self._retire_active_worker(reason="timeout")
        if not self._recording or self._request is None:
            if self._finalizing:
                self._finish()
            return
        pending, self._dispatch_state.pending_live = self._dispatch_state.pending_live, b""
        previous = self._dispatch_state.last_dispatched_wav
        latest = self._latest_capture_wav(pending or previous)
        has_new_audio = bool(pending) or (
            latest and latest != previous
            and not wav_tail_is_ignorable(latest, len(previous))
        )
        if has_new_audio:
            self._dispatch_pending(latest)
        self._publish_status("Speech update timed out; continuing.")

    def _matches(self, request_id: str) -> bool:
        return self._dispatch_state.matches(request_id)

    def _publish_status(self, message, timeout: int = 8000) -> None:
        message = str(message or "").strip()
        if not message or message == self._last_status:
            return
        self._last_status = message
        if self._button is not None:
            self._button.setToolTip(message)
        self._toast(message, timeout=timeout)

    def _status(self, request_id: str, message: str) -> None:
        if (not (self._recording or self._finalizing)
                or not self._matches(request_id)):
            return
        self._publish_status(message)

    def _progress(self, request_id: str, value) -> None:
        if (not (self._recording or self._finalizing)
                or not self._matches(request_id)):
            return
        try:
            percent = max(0, min(100, int(value)))
        except (TypeError, ValueError):
            return
        if percent <= 0 or percent >= 100:
            return
        if self._last_progress >= 0 and percent - self._last_progress < 10:
            return
        self._last_progress = percent
        model = (
            self._request.local_model
            if self._request is not None else "base")
        self._publish_status(f"Downloading Whisper '{model}'… {percent}%")

    def _partial(self, request_id: str, text: str) -> None:
        if (not (self._recording or self._finalizing)
                or not self._matches(request_id)):
            return
        text = str(text or "")
        if text:
            self._replace_segment(text)

    def _handle_streaming_partial(self, session_id: str, text: str) -> None:
        if (session_id != self._streaming_session_id
                or not (self._recording or self._finalizing)):
            return
        text = str(text or "")
        if text:
            self._replace_segment(text)

    def _clear_streaming_session(self) -> None:
        worker, self._streaming_worker = self._streaming_worker, None
        self._streaming_session_id = ""
        if worker is not None:
            cancel = getattr(worker, "cancel", None)
            if callable(cancel):
                try:
                    cancel()
                except Exception:  # noqa: BLE001,S110 - best-effort cleanup
                    pass

    def _should_run_final_pass(self, audio: bytes) -> bool:
        if self._request is None:
            return False
        if not (self._request.final_pass and self._request.streams_audio):
            return False
        if self._request.provider == "local":
            return False
        return bool(audio) and not wav_is_silent(audio)

    def _dispatch_standard_pass(
            self, audio: bytes, *, status: str = "") -> bool:
        if self._request is None or self.start_worker is None or not audio:
            return False
        standard = self._request.standard_model_request()
        self._dispatch_state.sequence += 1
        self._dispatch_state.active_sequence = self._dispatch_state.sequence
        request_id = f"{self._token}-{self._dispatch_state.sequence}"
        worker = SpeechWorker(
            standard,
            audio,
            request_id,
            timeout=standard.request_timeout,
            final=True,
            context=self._text.dictation_context,
        )
        worker.signals.partial.connect(self._handle_standard_pass_partial)
        worker.signals.transcribed.connect(
            self._handle_standard_pass_transcribed)
        worker.signals.failed.connect(self._handle_standard_pass_failed)
        worker.signals.finished.connect(self._handle_standard_pass_finished)
        self._final_pass_worker = worker
        self._final_pass_request_id = request_id
        self._dispatch_state.deadline_request_id = request_id
        timeout = max(
            STREAMING_FINALIZE_TIMEOUT_SECONDS,
            float(standard.request_timeout or 30.0))
        self._deadline_timer.start(max(1, round(timeout * 1000)))
        if status:
            self._publish_status(status)
        try:
            self.start_worker(worker)
        except Exception:  # noqa: BLE001 - boundary: pool may be shutting down
            self._final_pass_worker = None
            self._final_pass_request_id = ""
            self._deadline_timer.stop()
            self._dispatch_state.deadline_request_id = ""
            return False
        return True

    def _handle_standard_pass_partial(self, request_id: str, text: str) -> None:
        if (request_id != self._final_pass_request_id
                or not (self._recording or self._finalizing)):
            return
        text = str(text or "")
        if text:
            self._replace_segment(text)

    def _handle_standard_pass_transcribed(
            self, request_id: str, text: str) -> None:
        if request_id != self._final_pass_request_id:
            return
        self._deadline_timer.stop()
        self._dispatch_state.deadline_request_id = ""
        text = str(text or "")
        if text:
            self._replace_segment(text)
        if self._finalizing or self._recording:
            self._finish()

    def _handle_standard_pass_failed(
            self, request_id: str, message: str) -> None:
        if request_id != self._final_pass_request_id:
            return
        self._deadline_timer.stop()
        self._dispatch_state.deadline_request_id = ""
        self._toast(str(message or "Final transcription failed."), timeout=6500)
        if self._finalizing or self._recording:
            self._finish()

    def _handle_standard_pass_finished(self, request_id: str) -> None:
        if request_id != self._final_pass_request_id:
            return
        if self._finalizing or self._recording:
            self._deadline_timer.stop()
            self._dispatch_state.deadline_request_id = ""
            self._finish()

    def _handle_streaming_transcribed(
            self, session_id: str, text: str) -> None:
        if session_id != self._streaming_session_id:
            return
        self._deadline_timer.stop()
        self._dispatch_state.deadline_request_id = ""
        text = str(text or "")
        if text:
            self._replace_segment(text)
        if self._finalizing:
            audio = self._streaming_final_audio
            self._clear_streaming_session()
            if self._should_run_final_pass(audio) and self._dispatch_standard_pass(
                    audio, status="Running final accuracy pass…"):
                return
            self._finish()

    def _handle_streaming_failed(
            self, session_id: str, message: str) -> None:
        if session_id != self._streaming_session_id:
            return
        log_speech_event(
            "stream_failed",
            started_at=self._session_started_at or None,
            provider=self._request.provider if self._request is not None else None,
        )
        self._deadline_timer.stop()
        self._dispatch_state.deadline_request_id = ""
        self._stable_commit_timer.stop()
        self._live_timer.stop()
        self._live_commit_timer.stop()
        self._clear_streaming_session()
        audio = self._streaming_final_audio
        if self._recording:
            capture, self._capture = self._capture, None
            if capture is not None:
                try:
                    audio = capture.stop()
                except Exception:  # noqa: BLE001 - boundary: device cleanup
                    audio = b""
                try:
                    capture.deleteLater()
                except RuntimeError:
                    pass
            self._recording = False
        self._streaming_final_audio = bytes(audio or b"")
        fail_message = str(message or "Live transcription failed.")
        if audio and not wav_is_silent(audio):
            self._finalizing = True
            self._set_state(DICTATE_STATE_FINALIZING)
            if self._dispatch_standard_pass(
                    audio,
                    status="Live transcription interrupted; using standard transcription…"):
                return
        self._toast(fail_message, timeout=6500)
        self._finish()

    def _handle_streaming_status(self, session_id: str, message: str) -> None:
        if session_id != self._streaming_session_id:
            return
        if self._recording or self._finalizing:
            self._publish_status(message)

    def _handle_streaming_finished(self, session_id: str) -> None:
        if session_id != self._streaming_session_id:
            return
        if self._finalizing:
            self._deadline_timer.stop()
            self._dispatch_state.deadline_request_id = ""
            self._finish()
        elif self._recording:
            self.stop(final=False)

    def _record_live_latency(self) -> None:
        self._dispatch_state.record_live_latency()

    def _transcribed(self, request_id: str, text: str) -> None:
        if not (self._recording or self._finalizing) or not self._matches(request_id):
            return
        worker = self._dispatch_state.worker
        log_speech_event(
            "result",
            started_at=self._dispatch_state.dispatched_at or None,
            provider=self._request.provider if self._request is not None else None,
            kind="final" if bool(getattr(worker, "final", False)) else "live",
            has_text=bool(text),
        )
        self._record_live_latency()
        self._deadline_timer.stop()
        self._dispatch_state.deadline_request_id = ""
        self._dispatch_state.in_flight = False
        self._dispatch_state.worker = None
        if text:
            self._replace_segment(text)
        if self._dispatch_state.segment_rollover_pending:
            self._dispatch_state.segment_rollover_pending = False
            self._commit_segment()
        if self._finalizing:
            pending_final, self._dispatch_state.pending_final_audio = (
                self._dispatch_state.pending_final_audio, b"")
            if pending_final:
                if not self._dispatch(pending_final, final=True):
                    self._finish()
                return
            self._finish()
            return
        pending, self._dispatch_state.pending_live = self._dispatch_state.pending_live, b""
        if self._stable_commit_pending:
            if (not self._recording or self._speech_active
                    or not self._recorded_audio_duration_is_commit_eligible()):
                self._stable_commit_pending = False
            elif pending and self._recording:
                self._queue_live_snapshot(pending)
                return
            else:
                self._commit_stable_prefix_now()
                return
        if pending and self._recording:
            # Read the capture at completion time so a slow request does not
            # wait for the next timer tick and resend a stale snapshot.
            self._queue_live_snapshot(pending)

    def _failed(self, request_id: str, message: str) -> None:
        if not (self._recording or self._finalizing) or not self._matches(request_id):
            return
        worker = self._dispatch_state.worker
        is_final = bool(getattr(worker, "final", False))
        log_speech_event(
            "request_failed",
            started_at=self._dispatch_state.dispatched_at or None,
            provider=self._request.provider if self._request is not None else None,
            kind="final" if is_final else "live",
        )
        self._record_live_latency()
        self._deadline_timer.stop()
        self._dispatch_state.deadline_request_id = ""
        self._dispatch_state.in_flight = False
        self._dispatch_state.worker = None
        pending, self._dispatch_state.pending_live = self._dispatch_state.pending_live, b""
        rollover = self._dispatch_state.segment_rollover_pending
        if rollover:
            self._dispatch_state.segment_rollover_pending = False
            self._commit_segment()
        # A failed live update is only an intermediate snapshot. The session
        # keeps listening and the next snapshot or final pass can still
        # succeed, so do not surface a transient provider error that would
        # contradict the working transcript. Terminal failures still toast.
        if is_final or self._finalizing:
            self._toast(message, timeout=6500)
        if self._finalizing:
            pending_final, self._dispatch_state.pending_final_audio = (
                self._dispatch_state.pending_final_audio, b"")
            if pending_final:
                if not self._dispatch(pending_final, final=True):
                    self._finish()
                return
            self._finish()
            return
        if rollover and pending and self._recording:
            self._queue_live_snapshot(pending)

    def _finished(self, request_id: str) -> None:
        self._dispatch_state.retired_workers.pop(request_id, None)
        if (not (self._recording or self._finalizing)
                or not self._matches(request_id) or not self._dispatch_state.in_flight):
            return
        self._record_live_latency()
        # A cancelled or otherwise silent worker must not leave the button in
        # the finalizing state forever.
        self._deadline_timer.stop()
        self._dispatch_state.deadline_request_id = ""
        self._dispatch_state.in_flight = False
        self._dispatch_state.worker = None
        pending, self._dispatch_state.pending_live = self._dispatch_state.pending_live, b""
        rollover = self._dispatch_state.segment_rollover_pending
        if rollover:
            self._dispatch_state.segment_rollover_pending = False
            self._commit_segment()
        if self._finalizing:
            pending_final, self._dispatch_state.pending_final_audio = (
                self._dispatch_state.pending_final_audio, b"")
            if pending_final:
                if not self._dispatch(pending_final, final=True):
                    self._finish()
                return
            self._finish()
            return
        if pending and self._recording:
            self._queue_live_snapshot(pending)

    # -- text insertion --------------------------------------------------

    def _begin_segment(self) -> None:
        self._text.begin_segment()

    def _commit_segment(self) -> None:
        self._text.commit_segment()

    @staticmethod
    def _qt_text_units(text: str) -> int:
        return LiveDictatedRange.qt_text_units(text)

    @staticmethod
    def _common_prefix_length(old: str, new: str) -> int:
        return LiveDictatedRange.common_prefix_length(old, new)

    @staticmethod
    def _common_suffix_length(old: str, new: str, prefix: int) -> int:
        return LiveDictatedRange.common_suffix_length(old, new, prefix)

    def _dictation_format(self):
        return self._text.dictation_format()

    def _clear_live_formatting(self) -> None:
        self._text.clear_live_formatting()

    def _replace_segment(self, text: str) -> None:
        self._text.replace_segment(text)

    # -- visual state ----------------------------------------------------

    def _set_state(self, state: str, *, force: bool = False) -> None:
        if state not in DICTATE_STATE_TOOLTIPS:
            state = DICTATE_STATE_IDLE
        changed = state != self._state
        if not changed and not force:
            return
        self._state = state
        self._apply_button_state()
        if changed:
            self.state_changed.emit(state)
            if state in (DICTATE_STATE_IDLE, DICTATE_STATE_FINALIZING):
                self.level_changed.emit(0.0)
                self.spectrum_changed.emit(())

    def _apply_button_state(self) -> None:
        button = self._button
        if button is None:
            return
        setter = getattr(button, "set_state", None)
        if callable(setter):
            setter(self._state)
            return
        # Generic QPushButton fallback for tests and alternate hosts.
        button.setCheckable(False)
        button.setChecked(False)
        button.setEnabled(self._state != DICTATE_STATE_FINALIZING)
        button.setProperty("dictateState", self._state)
        style = button.style()
        if style is not None:
            style.unpolish(button)
            style.polish(button)
        button.setToolTip(
            DICTATE_STATE_TOOLTIPS.get(self._state, DICTATE_STATE_TOOLTIPS[DICTATE_STATE_IDLE]))
        button.setAccessibleName(
            DICTATE_STATE_ACCESSIBLE_NAMES.get(
                self._state, DICTATE_STATE_ACCESSIBLE_NAMES[DICTATE_STATE_IDLE]))

    def _finish(self) -> None:
        log_speech_event(
            "session_end",
            started_at=self._session_started_at or None,
            requests=self._dispatch_state.sequence,
            outcome="finalized" if self._finalizing else "stopped",
        )
        if self._stop_requested_at:
            log_speech_event(
                "stop_complete",
                started_at=self._stop_requested_at,
                outcome="finalized" if self._finalizing else "stopped",
            )
        if self._dispatch_state.worker is not None:
            self._retire_active_worker(reason="shutdown")
        streaming_worker, self._streaming_worker = (
            self._streaming_worker, None)
        self._streaming_session_id = ""
        if streaming_worker is not None:
            cancel = getattr(streaming_worker, "cancel", None)
            if callable(cancel):
                try:
                    cancel()
                except Exception:  # noqa: BLE001,S110 - best-effort cleanup
                    pass
        final_worker, self._final_pass_worker = self._final_pass_worker, None
        self._final_pass_request_id = ""
        if final_worker is not None:
            cancel = getattr(final_worker, "cancel", None)
            if callable(cancel):
                try:
                    cancel()
                except Exception:  # noqa: BLE001,S110 - best-effort cleanup
                    pass
        self._streaming_final_audio = b""
        self._streaming_pcm_bytes = 0
        self._session_started_at = 0.0
        self._pending_live_since = 0.0
        self._stop_requested_at = 0.0
        self._deadline_timer.stop()
        self._stable_commit_timer.stop()
        self._live_timer.stop()
        self._live_commit_timer.stop()
        self._dispatch_state.deadline_request_id = ""
        self._clear_live_formatting()
        self._text.reset()
        held_model, self._held_local_model = self._held_local_model, ""
        if held_model:
            release_local_model(held_model)
        self._recording = False
        self._finalizing = False
        self._dispatch_state.in_flight = False
        self._dispatch_state.pending_live = b""
        self._dispatch_state.pending_final_audio = b""
        self._dispatch_state.segment_rollover_pending = False
        self._dispatch_state.worker = None
        self._request = None
        self._model_actions.pending_request = None
        self._speech_active = False
        self._stable_commit_pending = False
        self._set_state(DICTATE_STATE_IDLE)

    def _toast(self, message: str, timeout: int = 5000) -> None:
        if not message:
            return
        try:
            self.show_toast(message, timeout=timeout)
        except TypeError:
            self.show_toast(message)

    def _now(self) -> float:
        return _time.monotonic()

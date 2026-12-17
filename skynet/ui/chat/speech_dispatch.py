"""Snapshot request dispatch, worker retirement, and deadline state."""

from __future__ import annotations

from typing import Any

from skynet.domain.speech import (
    LIVE_REQUEST_TIMEOUT,
    log_speech_event,
    speech_diagnostics_enabled,
    wav_duration,
)
from skynet.providers import SpeechWorker


class SnapshotDispatcher:
    """Own snapshot dispatch state and the request-id matching contract."""

    def __init__(self, controller) -> None:
        self._controller = controller
        self.worker: Any = None
        self.retired_workers: dict[str, object] = {}
        self.in_flight = False
        self.sequence = 0
        self.active_sequence = 0
        self.pending_live = b""
        self.pending_final_audio = b""
        self.segment_rollover_pending = False
        self.last_dispatched_wav = b""
        self.dispatched_size = 0
        self.dispatched_at = 0.0
        self.deadline_request_id = ""
        self.last_live_dispatch_at = 0.0
        self.last_live_latency = 0.0
        self.live_started_at = 0.0

    def matches(self, request_id: str) -> bool:
        try:
            token, sequence = str(request_id).split("-", 1)
            return (int(token) == self._controller._token
                    and int(sequence) == self.active_sequence)
        except (AttributeError, TypeError, ValueError):
            return False

    def dispatch(self, wav: bytes, *, final: bool = False) -> bool:
        controller = self._controller
        if controller._request is None or controller.start_worker is None or not wav:
            return False
        self.sequence += 1
        request_id = f"{controller._token}-{self.sequence}"
        self.active_sequence = self.sequence
        self.in_flight = True
        dispatched_at = controller._now()
        dispatch_age_ms = (
            max(0.0, dispatched_at - controller._pending_live_since) * 1000.0
            if controller._pending_live_since else 0.0
        )
        controller._pending_live_since = 0.0
        self.dispatched_size = len(wav)
        self.dispatched_at = dispatched_at
        self.last_dispatched_wav = bytes(wav)
        if speech_diagnostics_enabled():
            log_speech_event(
                "dispatch",
                provider=controller._request.provider,
                kind="final" if final else "live",
                audio_seconds=wav_duration(wav),
                wav_bytes=len(wav),
                dispatch_age_ms=dispatch_age_ms,
            )
        timeout = controller._request.request_timeout
        if not final:
            timeout = min(timeout, LIVE_REQUEST_TIMEOUT)
            started_at = controller._now()
            self.last_live_dispatch_at = started_at
            self.live_started_at = started_at
        worker = SpeechWorker(
            controller._request,
            wav,
            request_id,
            timeout=timeout,
            final=final,
            context=controller._text.dictation_context,
        )
        worker.signals.partial.connect(controller._partial)
        worker.signals.transcribed.connect(controller._transcribed)
        worker.signals.failed.connect(controller._failed)
        worker.signals.status.connect(controller._status)
        worker.signals.progress.connect(controller._progress)
        worker.signals.finished.connect(controller._finished)
        self.worker = worker
        self.deadline_request_id = request_id
        controller._deadline_timer.start(max(1, round(timeout * 1000)))
        try:
            controller.start_worker(worker)
        except Exception:  # noqa: BLE001 - boundary: pool may be shutting down
            self.worker = None
            self.in_flight = False
            controller._deadline_timer.stop()
            controller._toast("Speech input could not start.")
            return False
        return True

    def retire_active_worker(self, *, reason: str = "superseded") -> None:
        controller = self._controller
        worker, self.worker = self.worker, None
        self.live_started_at = 0.0
        controller._deadline_timer.stop()
        self.deadline_request_id = ""
        self.in_flight = False
        self.active_sequence = 0
        if worker is None:
            return
        log_speech_event(
            "cancel",
            started_at=self.dispatched_at or None,
            reason=reason,
        )
        cancel = getattr(worker, "cancel", None)
        if callable(cancel):
            try:
                cancel()
            except Exception:  # noqa: BLE001,S110 - best-effort cancellation
                pass
        request_id = str(getattr(worker, "request_id", "") or "")
        if request_id:
            # Keep the wrapper alive until its queued signals drain; sequence
            # matching discards the stale transcript, failure, and finish.
            self.retired_workers[request_id] = worker

    def record_live_latency(self) -> None:
        controller = self._controller
        if (self.live_started_at and self.worker is not None
                and not bool(getattr(self.worker, "final", False))):
            self.last_live_latency = max(
                0.0, controller._now() - self.live_started_at)
        self.live_started_at = 0.0

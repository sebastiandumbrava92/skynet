"""Local Whisper model preparation and deletion actions for dictation."""

from __future__ import annotations

from typing import Any

from skynet.providers import WhisperDeleteWorker, WhisperPrepareWorker
from skynet.ui.shared.widgets.dictate_button import (
    DICTATE_STATE_IDLE,
    DICTATE_STATE_STARTING,
)


class LocalModelActions:
    """Own background local-model workers and their lifecycle callbacks."""

    def __init__(self, controller) -> None:
        self._controller = controller
        self.prepare_worker: Any = None
        self.start_prepare_worker: Any = None
        self.delete_worker: Any = None
        self.pending_request: Any = None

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
        controller = self._controller
        if controller.start_worker is None:
            if on_done is not None:
                on_done(False, "Speech workers are unavailable in this build.")
            return False
        if self.prepare_worker is not None or self.start_prepare_worker is not None:
            return False
        worker = WhisperPrepareWorker(str(model or "base"))
        if on_status is not None:
            worker.signals.status.connect(on_status)
        if on_progress is not None:
            worker.signals.progress.connect(on_progress)
        if on_cancelled is not None:
            worker.signals.cancelled.connect(on_cancelled)
        if on_done is not None:
            worker.signals.ready.connect(
                lambda name: on_done(True, f"Whisper '{name}' is ready."))
            worker.signals.failed.connect(
                lambda message: on_done(False, message))
            if on_cancelled is None:
                worker.signals.cancelled.connect(
                    lambda: on_done(False, "Whisper download cancelled."))

        def cleanup():
            if self.prepare_worker is worker:
                self.prepare_worker = None
        worker.signals.finished.connect(cleanup)
        self.prepare_worker = worker
        try:
            controller.start_worker(worker)
        except Exception:  # noqa: BLE001 - boundary: pool may be shutting down
            self.prepare_worker = None
            if on_done is not None:
                on_done(False, "Whisper preparation could not start.")
            return False
        return True

    def cancel_local_model(self) -> bool:
        """Interrupt an active local Whisper model preparation/download."""
        worker = self.prepare_worker
        if worker is None:
            return False
        cancel = getattr(worker, "cancel", None)
        if not callable(cancel):
            return False
        try:
            cancel()
        except Exception:  # noqa: BLE001 - best-effort cancellation
            return False
        return True

    def delete_local_model(self, model, *, on_done=None) -> bool:
        """Delete one cached local Whisper model in the app worker pool."""
        controller = self._controller
        if controller.start_worker is None:
            if on_done is not None:
                on_done(False, "Speech workers are unavailable in this build.")
            return False
        if self.delete_worker is not None:
            return False
        worker = WhisperDeleteWorker(str(model or "base"))
        if on_done is not None:
            worker.signals.done.connect(on_done)

        def cleanup():
            if self.delete_worker is worker:
                self.delete_worker = None
        worker.signals.finished.connect(cleanup)
        self.delete_worker = worker
        try:
            controller.start_worker(worker)
        except Exception:  # noqa: BLE001 - boundary: pool may be shutting down
            self.delete_worker = None
            if on_done is not None:
                on_done(False, "Whisper deletion could not start.")
            return False
        return True

    def prepare_before_start(self, request) -> bool:
        controller = self._controller
        if self.start_prepare_worker is not None:
            controller._toast("Whisper preparation is still stopping. Try again.")
            return False
        if self.prepare_worker is not None:
            controller._toast(
                "Whisper model preparation is already running in Settings.")
            return False
        controller._reset_session_state()
        controller._request = request
        self.pending_request = request
        controller._token += 1
        controller._set_state(DICTATE_STATE_STARTING, force=True)
        if controller._button is not None:
            controller._button.update()
        worker = WhisperPrepareWorker(request.local_model)
        worker.signals.status.connect(self.start_prepare_status)
        worker.signals.progress.connect(self.start_prepare_progress)
        worker.signals.ready.connect(self.start_prepare_ready)
        worker.signals.failed.connect(self.start_prepare_failed)
        worker.signals.cancelled.connect(self.start_prepare_cancelled)

        def cleanup():
            if self.start_prepare_worker is worker:
                self.start_prepare_worker = None

        worker.signals.finished.connect(cleanup)
        self.start_prepare_worker = worker
        try:
            controller.start_worker(worker)
        except Exception:  # noqa: BLE001 - boundary: pool may be shutting down
            self.start_prepare_worker = None
            self.pending_request = None
            controller._request = None
            controller._toast("Whisper preparation could not start.")
            controller._set_state(DICTATE_STATE_IDLE, force=True)
            return False
        return True

    def cancel_start_preparation(self, *, announce: bool = True) -> bool:
        controller = self._controller
        worker = self.start_prepare_worker
        if worker is None or controller._state != DICTATE_STATE_STARTING:
            return False
        cancel = getattr(worker, "cancel", None)
        if callable(cancel):
            try:
                cancel()
            except Exception:  # noqa: BLE001,S110 - best-effort cancellation
                pass
        self.pending_request = None
        controller._request = None
        controller._set_state(DICTATE_STATE_IDLE, force=True)
        if announce:
            controller._toast("Whisper preparation cancelled.")
        return True

    def start_prepare_status(self, message) -> None:
        controller = self._controller
        if controller._state != DICTATE_STATE_STARTING:
            return
        controller._publish_status(message)

    def start_prepare_progress(self, value) -> None:
        controller = self._controller
        if controller._state != DICTATE_STATE_STARTING:
            return
        try:
            percent = max(0, min(100, int(value)))
        except (TypeError, ValueError):
            return
        if percent <= 0 or percent >= 100:
            return
        if controller._last_progress >= 0 and percent - controller._last_progress < 10:
            return
        controller._last_progress = percent
        model = (
            self.pending_request.local_model
            if self.pending_request is not None else "base")
        controller._publish_status(f"Downloading Whisper '{model}'… {percent}%")

    def start_prepare_ready(self, model) -> None:
        controller = self._controller
        if controller._state != DICTATE_STATE_STARTING:
            return
        request, self.pending_request = self.pending_request, None
        if request is None:
            controller._set_state(DICTATE_STATE_IDLE, force=True)
            return
        controller._start_capture(request)

    def start_prepare_failed(self, message) -> None:
        controller = self._controller
        if controller._state != DICTATE_STATE_STARTING:
            return
        self.pending_request = None
        controller._request = None
        controller._set_state(DICTATE_STATE_IDLE, force=True)
        controller._toast(str(message or "Whisper preparation failed."))

    def start_prepare_cancelled(self) -> None:
        controller = self._controller
        if controller._state != DICTATE_STATE_STARTING:
            return
        self.pending_request = None
        controller._request = None
        controller._set_state(DICTATE_STATE_IDLE, force=True)

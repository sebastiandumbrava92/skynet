"""Background read jobs and result delivery."""

import logging
import uuid

from PySide6.QtCore import QObject, QRunnable, Signal

log = logging.getLogger(__name__)


class JobSignals(QObject):
    ready = Signal(object)
    failed = Signal(str)
    done = Signal()


class ReadJob(QRunnable):
    """Run a bounded operation without blocking the GUI."""
    def __init__(self, operation, cleanup=None):
        super().__init__()
        self.operation = operation
        self.cleanup = cleanup
        self.signals = JobSignals()
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    @property
    def cancelled(self):
        return self._cancelled

    def run(self):
        if self.cancelled:
            self.signals.done.emit()
            return
        try:
            result = self.operation()
            if not self.cancelled:
                self.signals.ready.emit(result)
        except Exception as exc:  # noqa: BLE001 - boundary: surface failure without crashing
            if not self.cancelled:
                self.signals.failed.emit(str(exc))
        finally:
            if self.cleanup is not None:
                try:
                    self.cleanup()
                except Exception:
                    log.debug("Read job cleanup failed", exc_info=True)
            self.signals.done.emit()


class ProductReadMixin:
    def _run_read(self, operation, ready, error=None):
        host = self.host
        store = getattr(host, "store", None)
        release = getattr(store, "release_history_thread", None)
        cleanup = release if callable(release) else None
        job = ReadJob(operation, cleanup=cleanup)
        key = uuid.uuid4().hex
        host._read_jobs[key] = job
        report = error or (lambda message: self.show_toast(self._redact(message), timeout=8000))
        def delivered(payload):
            if host._closing:
                return
            try:
                ready(payload)
            except Exception as exc:  # noqa: BLE001 - boundary: surface failure without crashing
                self._record_diagnostic('View update failed', str(exc))
                report(self._redact(str(exc)))
        job.signals.ready.connect(delivered)
        job.signals.failed.connect(lambda message: report(self._redact(message)) if not host._closing else None)
        job.signals.done.connect(lambda: host._read_jobs.pop(key, None))
        pool = getattr(host, "read_pool", None) or host.pool
        pool.start(job)
        return job

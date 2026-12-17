"""Background history maintenance jobs for the Privacy settings page."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QRunnable, Signal

from skynet.storage import HistoryLimits, HistoryMaintenanceCancelled


class MaintenanceSignals(QObject):
    finished = Signal(int)
    failed = Signal(str)
    cancelled = Signal()


class HistoryMaintenanceJob(QRunnable):
    """Run compaction or search-index rebuild off the GUI thread."""

    def __init__(self, store, action, *, limits=None, scope="all"):
        super().__init__()
        self.store = store
        self.action = action
        self.limits = limits or HistoryLimits()
        self.scope = scope
        self.signals = MaintenanceSignals()
        self._cancel_event = threading.Event()

    def cancel(self):
        """Ask the worker to stop between committed batches."""
        self._cancel_event.set()

    def cancelled(self):
        return self._cancel_event.is_set()

    def run(self):
        try:
            if self.cancelled():
                raise HistoryMaintenanceCancelled()
            if self.action == "compact":
                result = self.store.compact_history(
                    self.limits, cancelled=self.cancelled)
            elif self.action == "search":
                result = self.store.rebuild_history_search(
                    self.scope, cancelled=self.cancelled)
            else:
                raise ValueError(f"unknown history maintenance action: {self.action}")
        except HistoryMaintenanceCancelled:
            self.signals.cancelled.emit()
            return
        except Exception as exc:  # noqa: BLE001 - surface failure to the UI
            self.signals.failed.emit(str(exc))
            return
        finally:
            release = getattr(self.store, "release_history_thread", None)
            if callable(release):
                release()
        if self.cancelled():
            self.signals.cancelled.emit()
            return
        self.signals.finished.emit(int(result))

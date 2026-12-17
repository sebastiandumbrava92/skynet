"""Application-owned task runner around one QThreadPool."""

from __future__ import annotations

from PySide6.QtCore import QThreadPool


class TaskRunner:
    """Track one pool so shutdown can clear and wait for its tasks.

    ``QThreadPool`` has no detach: clearing removes queued work but cannot stop
    a runnable that is already executing. Long-running jobs therefore need
    cooperative cancellation, and shutdown must wait for their owning worker to
    finish before closing shared resources.
    """

    def __init__(self, parent=None):
        self._pool = QThreadPool(parent)

    def start(self, task) -> None:
        self._pool.start(task)

    def active_threads(self) -> int:
        return self._pool.activeThreadCount()

    def clear(self) -> None:
        self._pool.clear()

    def wait(self, timeout_ms: int = 2000) -> bool:
        return self._pool.waitForDone(timeout_ms)

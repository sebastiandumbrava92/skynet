"""Application-owned task runner around one QThreadPool."""

from __future__ import annotations

import os

from PySide6.QtCore import QThreadPool

MIN_IO_THREADS = 16
MAX_IO_THREADS = 64


def io_pool_threads(cpu_count=None, *, minimum=MIN_IO_THREADS,
                    maximum=MAX_IO_THREADS) -> int:
    """Size a task pool for blocking I/O rather than CPU-bound work.

    Qt defaults a ``QThreadPool`` to ``QThread::idealThreadCount()``. That is
    right for CPU-bound runnables but too small here: provider streams, speech
    sockets, and subagent followers spend most of their lifetime blocked on
    network reads, and short UI reads share the same pool. On a typical
    four-core desktop the default of four lets a handful of long-lived chats
    starve queued reads and subagent followers.

    Scale gently with CPU count, keep a desktop floor, and cap the result so
    thread counts stay bounded on large machines.
    """
    if cpu_count is None:
        cpus = os.cpu_count() or 1
    else:
        cpus = int(cpu_count)
    cpus = max(1, cpus)
    floor = max(1, int(minimum))
    ceiling = max(floor, int(maximum))
    return max(floor, min(ceiling, cpus * 4))


class TaskRunner:
    """Track one pool so shutdown can clear and wait for its tasks.

    ``QThreadPool`` has no detach: clearing removes queued work but cannot stop
    a runnable that is already executing. Long-running jobs therefore need
    cooperative cancellation, and shutdown must wait for their owning worker to
    finish before closing shared resources.
    """

    def __init__(self, parent=None, *, max_threads=None):
        self._pool = QThreadPool(parent)
        if max_threads is not None:
            limit = int(max_threads)
            if limit > 0:
                self._pool.setMaxThreadCount(limit)

    @property
    def max_threads(self) -> int:
        return self._pool.maxThreadCount()

    def start(self, task, priority: int = 0) -> None:
        if priority:
            self._pool.start(task, int(priority))
        else:
            self._pool.start(task)

    def active_threads(self) -> int:
        return self._pool.activeThreadCount()

    def clear(self) -> None:
        self._pool.clear()

    def wait(self, timeout_ms: int = 2000) -> bool:
        return self._pool.waitForDone(timeout_ms)

"""Application task-pool sizing and configuration."""

import threading

from PySide6.QtCore import QRunnable

from skynet.app.task_runner import (
    MAX_IO_THREADS,
    MIN_IO_THREADS,
    TaskRunner,
    io_pool_threads,
)


def test_io_pool_threads_scales_for_blocking_work():
    assert io_pool_threads(1) == MIN_IO_THREADS
    assert io_pool_threads(4) == MIN_IO_THREADS
    assert io_pool_threads(8) == 32
    assert io_pool_threads(64) == MAX_IO_THREADS
    assert io_pool_threads(0) == MIN_IO_THREADS


def test_task_runner_applies_max_threads_and_runs_tasks(qapp):
    finished = threading.Event()

    class Task(QRunnable):
        def run(self):
            finished.set()

    runner = TaskRunner(max_threads=12)
    try:
        assert runner.max_threads == 12
        runner.start(Task(), priority=1)
        assert finished.wait(1.0)
    finally:
        runner.clear()
        assert runner.wait(1000)

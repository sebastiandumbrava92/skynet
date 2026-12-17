"""Tracked daemon threads for bounded side work.

Provider workers and UI side effects still need a handful of short-lived
threads. They all go through this module so shutdown can wait for them and the
raw ``threading.Thread`` constructor stays in one place.
"""

from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger(__name__)

_LOCK = threading.Lock()
_THREADS: set[threading.Thread] = set()


def _run(target, args, kwargs):
    try:
        target(*args, **kwargs)
    finally:
        with _LOCK:
            _THREADS.discard(threading.current_thread())


def spawn(target, *args, name="skynet-task", daemon=True, **kwargs):
    """Start one tracked daemon thread and return it."""
    thread = threading.Thread(target=_run, args=(target, args, kwargs),
                              name=name, daemon=daemon)
    with _LOCK:
        _THREADS.add(thread)
    thread.start()
    return thread


def shutdown(timeout: float = 2.0) -> bool:
    """Join tracked threads, returning false when any survive the deadline."""
    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        with _LOCK:
            alive = [thread for thread in _THREADS if thread.is_alive()]
        if not alive:
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            log.warning("Background threads still running at shutdown: %s",
                        ", ".join(thread.name for thread in alive))
            return False
        alive[0].join(min(remaining, 0.1))

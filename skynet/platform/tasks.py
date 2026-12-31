"""Tracked daemon threads for bounded side work.

Provider side effects, tool subprocess readers, and model download helpers all
go through this module so shutdown can wait for them and the raw
``threading.Thread`` constructor stays in one place. Long-lived service threads
whose owner has an explicit stop/flush/join contract can opt out of global
tracking.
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


def spawn(target, *args, name="skynet-task", daemon=True, track=True,
          **kwargs):
    """Start one thread and return it.

    Tracked threads (the default) are joined by :func:`shutdown`. Pass
    ``track=False`` for long-lived service threads whose owner has an explicit
    stop/flush/join contract, so global shutdown does not stall on them.
    """
    thread = threading.Thread(target=_run, args=(target, args, kwargs),
                              name=name, daemon=daemon)
    if track:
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

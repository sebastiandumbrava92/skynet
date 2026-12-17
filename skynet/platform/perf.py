"""Opt-in performance instrumentation.

Set ``SKYNET_PERF=1`` to emit timing spans on stderr. Only durations and
counts are recorded; message text, credentials, and attachment contents are
never included.
"""
import os
import sys
import time
from contextlib import contextmanager

ENABLED = os.environ.get("SKYNET_PERF", "").strip().lower() not in ("", "0", "false", "no")


@contextmanager
def perf_span(name, **fields):
    """Measure a block and log ``name duration_ms key=value`` when enabled."""
    if not ENABLED:
        yield None
        return
    started = time.perf_counter()
    record = dict(fields)
    try:
        yield record
    finally:
        record["duration_ms"] = round((time.perf_counter() - started) * 1000, 2)
        details = " ".join(f"{key}={value}" for key, value in record.items())
        print(f"skynet-perf {name} {details}", file=sys.stderr, flush=True)

"""Best-effort process memory readings and allocator trimming.

This module is Qt-free and intentionally limited to leaf operations. Linux
provides exact resident/peak/swap values through ``/proc/self/status``. Other
platforms return ``None`` for unsupported fields so callers can hide them
instead of failing.
"""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class MemoryStats:
    """One process memory snapshot, in bytes where available."""

    rss: int | None = None
    peak: int | None = None
    swap: int | None = None

    @property
    def available(self) -> bool:
        return self.rss is not None


def _read_proc_status() -> dict[str, int]:
    values: dict[str, int] = {}
    try:
        with open("/proc/self/status", encoding="ascii", errors="replace") as handle:
            for line in handle:
                key, _, rest = line.partition(":")
                if key in ("VmRSS", "VmHWM", "VmSwap"):
                    parts = rest.split()
                    if parts:
                        try:
                            values[key] = int(parts[0]) * 1024
                        except ValueError:
                            continue
    except OSError:
        return {}
    return values


def read_memory_stats() -> MemoryStats:
    """Return the current process memory snapshot.

    Only Linux is queried. Other platforms return an unavailable snapshot so
    the Settings UI can omit the numbers and still show cache counts.
    """
    if not sys.platform.startswith("linux"):
        return MemoryStats()
    values = _read_proc_status()
    if not values:
        return MemoryStats()
    return MemoryStats(
        rss=values.get("VmRSS"),
        peak=values.get("VmHWM"),
        swap=values.get("VmSwap"),
    )


def trim_allocator() -> bool:
    """Ask glibc to return free arena pages to the OS.

    Returns ``False`` when the platform or allocator does not expose
    ``malloc_trim``. This is safe to call only from explicit maintenance
    actions; it may briefly pause the calling thread.
    """
    if not sys.platform.startswith("linux"):
        return False
    for library in (None, "libc.so.6"):
        try:
            libc = ctypes.CDLL(library) if library else ctypes.CDLL(None)
            trim = libc.malloc_trim
        except (OSError, AttributeError):
            continue
        try:
            trim.argtypes = [ctypes.c_size_t]
            trim.restype = ctypes.c_int
            trim(0)
            return True
        except (OSError, TypeError):
            continue
    return False

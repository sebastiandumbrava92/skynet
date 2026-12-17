"""Stable, compact fingerprints for graph change detection.

Graph rebuilds are driven by signatures.  Those signatures must change when
anything the graph renders changes, but they must not depend on dictionary
insertion order or on object identity so repeated reads of the same data stay
stable.
"""

from __future__ import annotations

import zlib
from collections.abc import Mapping

_MAX_DEPTH = 12


def _stable_text(value, depth=0, seen=None):
    if depth > _MAX_DEPTH:
        return "…"
    if isinstance(value, (Mapping, list, tuple, set, frozenset)):
        if seen is None:
            seen = set()
        marker = id(value)
        if marker in seen:
            return "~"
        seen.add(marker)
        try:
            if isinstance(value, Mapping):
                items = sorted(
                    (_stable_text(key, depth + 1, seen),
                     _stable_text(item, depth + 1, seen))
                    for key, item in value.items()
                )
                return "{" + ",".join(
                    f"{key}:{item}" for key, item in items) + "}"
            if isinstance(value, (set, frozenset)):
                items = sorted(
                    _stable_text(item, depth + 1, seen) for item in value)
                return "{" + ",".join(items) + "}"
            return "[" + ",".join(
                _stable_text(item, depth + 1, seen) for item in value) + "]"
        finally:
            seen.discard(marker)
    if isinstance(value, bytes):
        return repr(value)
    return repr(value)


def value_digest(value) -> int:
    """Return a deterministic CRC32 of a JSON-like value."""
    return zlib.crc32(_stable_text(value).encode("utf-8", "replace"))

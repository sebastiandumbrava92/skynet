"""Cached, bounded transcript revisions for Inspector views.

Inspector Activity, Trace, and Graph all need change fingerprints for the same
message/event graph. Content strings are immutable in Python, so hashing them
once and caching by object identity removes repeated CRC work while still
detecting every in-place mutation of the surrounding dictionaries/lists.
"""

from __future__ import annotations

import zlib
from collections import OrderedDict
from collections.abc import Mapping

try:
    from skynet.graph.signature import value_digest as value_digest
except Exception:  # noqa: BLE001 - fallback when graphcore is unavailable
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
        return zlib.crc32(_stable_text(value).encode("utf-8", "replace"))


class _ObjectCache:
    __slots__ = ("_entries", "_limit")

    def __init__(self, limit):
        self._limit = max(1, int(limit))
        self._entries: OrderedDict = OrderedDict()

    def get(self, obj):
        key = id(obj)
        entry = self._entries.get(key)
        if entry is None or entry[0] is not obj:
            return None
        self._entries.move_to_end(key)
        return entry[1]

    def put(self, obj, value) -> None:
        key = id(obj)
        self._entries[key] = (obj, value)
        self._entries.move_to_end(key)
        while len(self._entries) > self._limit:
            self._entries.popitem(last=False)


_TEXT_CACHE = _ObjectCache(8192)
_VALUE_CACHE = _ObjectCache(4096)
_EVENT_CACHE = _ObjectCache(4096)
_MESSAGE_CACHE = _ObjectCache(2048)


_SCALAR_TYPES = (str, bytes, int, float, bool, type(None))


def _value_version(value, depth=0, seen=None):
    """Return a comparable structural version without building text."""
    if depth > 12:
        return ("depth",)
    if isinstance(value, _SCALAR_TYPES):
        return value
    if isinstance(value, Mapping):
        if len(value) <= 16:
            simple = []
            for key, item in value.items():
                if not isinstance(key, _SCALAR_TYPES) or not isinstance(
                        item, _SCALAR_TYPES):
                    break
                simple.append((key, item))
            else:
                return ("map", tuple(simple))
        if seen is None:
            seen = set()
        marker = id(value)
        if marker in seen:
            return ("cycle",)
        seen.add(marker)
        try:
            return (
                "map",
                tuple(
                    (_value_version(key, depth + 1, seen),
                     _value_version(item, depth + 1, seen))
                    for key, item in value.items()
                ),
            )
        finally:
            seen.discard(marker)
    if isinstance(value, (list, tuple)):
        if len(value) <= 16:
            simple = []
            for item in value:
                if not isinstance(item, _SCALAR_TYPES):
                    break
                simple.append(item)
            else:
                return ("seq", tuple(simple))
        if seen is None:
            seen = set()
        marker = id(value)
        if marker in seen:
            return ("cycle",)
        seen.add(marker)
        try:
            return (
                "seq",
                tuple(_value_version(item, depth + 1, seen)
                      for item in value),
            )
        finally:
            seen.discard(marker)
    if isinstance(value, (set, frozenset)):
        return ("set", tuple(sorted(repr(item) for item in value)))
    return repr(value)


def cached_value_digest(value) -> int:
    cached = _VALUE_CACHE.get(value)
    version = _value_version(value)
    if cached is not None and cached[0] == version:
        return cached[1]
    digest = value_digest(value)
    _VALUE_CACHE.put(value, (version, digest))
    return digest


def _text_crc(text: str) -> int:
    cached = _TEXT_CACHE.get(text)
    if cached is not None:
        return cached
    digest = zlib.crc32(text.encode("utf-8", "replace"))
    _TEXT_CACHE.put(text, digest)
    return digest


def scalar_key(value):
    """Return a stable, hashable scalar representation for revision tuples."""
    if isinstance(value, (str, int, float, bool, type(None))):
        return value
    return repr(value)


def content_signature(value) -> tuple[int, int]:
    """Return a compact, cached fingerprint for text or structured content."""
    if value is None:
        value = ""
    if isinstance(value, str):
        return len(value), _text_crc(value)
    return -1, value_digest(value)


def event_revision(event) -> tuple:
    """Return a compact revision tuple for one tool event."""
    if not isinstance(event, Mapping):
        return ()
    cached = _EVENT_CACHE.get(event)
    output = event.get("output")
    output = output if isinstance(output, str) else ""
    error = event.get("error")
    error = error if isinstance(error, str) else ""
    version = (
        str(event.get("id") or event.get("call_id") or ""),
        str(event.get("name") or ""),
        str(event.get("kind") or ""),
        str(event.get("state") or ""),
        scalar_key(event.get("started")),
        scalar_key(event.get("finished")),
        output,
        error,
        cached_value_digest(event.get("arguments")),
        cached_value_digest(event.get("metadata")),
    )
    if cached is not None and cached[0] == version:
        return cached[1]
    revision = (
        version[0],
        version[1],
        version[2],
        version[3],
        version[4],
        version[5],
        len(output),
        _text_crc(output),
        len(error),
        _text_crc(error),
        version[8],
        version[9],
    )
    _EVENT_CACHE.put(event, (version, revision))
    return revision


def steps_revision(steps) -> tuple:
    if not isinstance(steps, list):
        return ()
    revision = []
    for step in steps:
        if not isinstance(step, Mapping):
            continue
        text = step.get("text")
        text = text if isinstance(text, str) else ""
        events = step.get("events")
        revision.append((
            str(step.get("kind") or ""),
            len(text),
            _text_crc(text),
            scalar_key(step.get("started")),
            scalar_key(step.get("finished")),
            tuple(
                event_revision(event) for event in events or ()
                if isinstance(event, Mapping)
            ) if isinstance(events, list) else (),
        ))
    return tuple(revision)


def _message_entry(message) -> tuple[tuple, int]:
    if not isinstance(message, Mapping):
        empty: tuple = ()
        return empty, zlib.crc32(repr(empty).encode("utf-8", "replace"))
    cached = _MESSAGE_CACHE.get(message)
    content = message.get("content")
    thinking = message.get("thinking")
    metrics = message.get("metrics")
    metrics = metrics if isinstance(metrics, Mapping) else {}
    metric_values = tuple(
        metrics.get(key) for key in (
            "input_tokens",
            "prompt_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
            "context_limit",
        )
    )
    tool_events = message.get("tool_events")
    context_files = message.get("context_files")
    content_sig = content_signature(content)
    thinking_sig = content_signature(thinking)
    revision = (
        id(message),
        str(message.get("role") or ""),
        str(message.get("model") or ""),
        content_sig[0],
        content_sig[1],
        thinking_sig[0],
        thinking_sig[1],
        str(message.get("status") or ""),
        value_digest(metric_values),
        scalar_key(message.get("created")),
        scalar_key(message.get("updated")),
        steps_revision(message.get("execution_steps")),
        tuple(
            event_revision(event) for event in tool_events or ()
            if isinstance(event, Mapping)
        ) if isinstance(tool_events, list) else (),
        len(context_files) if isinstance(context_files, list) else 0,
        content_signature(message.get("error")),
    )
    if cached is not None and cached[0] == revision:
        return cached
    revision_crc = zlib.crc32(
        repr(revision).encode("utf-8", "replace"))
    entry = (revision, revision_crc)
    _MESSAGE_CACHE.put(message, entry)
    return entry


def message_revision(message) -> tuple:
    return _message_entry(message)[0]


def conversation_digest(messages) -> int:
    digest = zlib.crc32(b"")
    for index, message in enumerate(messages):
        _revision, revision_crc = _message_entry(message)
        digest = zlib.crc32(
            repr((index, revision_crc)).encode("utf-8", "replace"),
            digest,
        )
    return digest


def subagents_revision(subagents) -> tuple:
    if not isinstance(subagents, Mapping):
        return ()
    revision = []
    for session_id, state in subagents.items():
        if not isinstance(state, Mapping):
            continue
        content = state.get("content")
        content = content if isinstance(content, str) else ""
        revision.append((
            str(session_id),
            str(state.get("status") or ""),
            str(state.get("agent") or ""),
            str(state.get("title") or ""),
            str(state.get("parent_call_id") or ""),
            len(content),
            _text_crc(content),
            scalar_key(state.get("started")),
            scalar_key(state.get("finished")),
        ))
    return tuple(sorted(revision))

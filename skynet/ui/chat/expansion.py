"""Per-turn scoping for transcript row expansion state."""

from __future__ import annotations


def expansion_scope(live_id, message, message_index):
    """Return a stable scope for one live or saved assistant turn."""
    if live_id:
        return f"turn:{live_id}"
    request_id = message.get("request_id") if isinstance(message, dict) else None
    if isinstance(request_id, str) and request_id:
        return f"turn:{request_id}"
    if message_index is not None:
        return f"message:{message_index}"
    return ""


def scoped_key(scope, key):
    """Namespace one row key so equal row positions in other turns differ."""
    return f"{scope}|{key}" if scope else key


def keys_for_scope(stored_keys, scope):
    """Return the row keys that belong to ``scope``."""
    if not scope:
        return set(stored_keys)
    prefix = f"{scope}|"
    return {
        value[len(prefix):]
        for value in stored_keys
        if isinstance(value, str) and value.startswith(prefix)
    }

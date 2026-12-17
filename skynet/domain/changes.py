"""Shared rules for deciding whether a tool event changed a file.

The graph, the Files tab, and the written-files rail must agree on what counts
as a real file change.  Keeping the rule in the Qt-free domain layer lets every
projection use the same definition without importing a higher subsystem.
"""

from __future__ import annotations

NO_CHANGE_OPERATIONS = frozenset({"preview", "no changes"})


def is_successful_change(metadata, state) -> bool:
    """Return whether terminal event metadata describes a completed change."""
    metadata = metadata if isinstance(metadata, dict) else {}
    if state != "completed":
        return False
    if metadata.get("changed") is False:
        return False
    operation = metadata.get("operation")
    return not (
        isinstance(operation, str)
        and operation.strip().lower() in NO_CHANGE_OPERATIONS
    )

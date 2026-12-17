"""Shared formatting and icon rules for the inspector activity views."""

from __future__ import annotations

from skynet.ui.inspector.formatting import duration_text as _duration_text
from skynet.ui.inspector.output import strip_ansi

STATE_ICONS = {
    "completed": ("check", "success"),
    "failed": ("x", "danger"),
    "denied": ("x", "danger"),
    "cancelled": ("stop", "text_muted"),
    "disconnected": ("x", "danger"),
    "awaiting_approval": ("alert", "warning"),
    "running": ("clock", "info"),
    "background": ("clock", "info"),
    "unknown": ("alert", "text_muted"),
}

CATEGORY_ICONS = {
    "read": "file",
    "explore": "search",
    "change": "diff",
    "command": "terminal",
    "approval": "shield",
    "subagent": "agent",
    "tool": "tool",
}

SUBJECT_SUMMARY_LIMIT = 240
TOOLTIP_SUBJECT_LIMIT = 500


def _entry_subject_summary(entry, limit=SUBJECT_SUMMARY_LIMIT):
    """Return one bounded line for activity rows, headers, and tooltips.

    Shell commands can be entire scripts.  Feeding the raw subject to labels,
    wrapped tree rows, or tooltips makes them demand the height (or width) of
    the whole script, which breaks the Inspect layout.  The complete command
    stays available in the detail Preview, Metadata/JSON tabs, and copy actions.
    """
    subject = " ".join(str(getattr(entry, "subject", "") or "").split())
    try:
        limit = max(1, int(limit))
    except (TypeError, ValueError):
        limit = SUBJECT_SUMMARY_LIMIT
    if len(subject) <= limit:
        return subject
    return subject[:limit - 1].rstrip() + "…"


def _entry_tooltip(entry):
    parts = [
        f"{entry.label}: {_entry_subject_summary(entry, TOOLTIP_SUBJECT_LIMIT)}",
        f"State: {entry.state_label}",
    ]
    if entry.result:
        parts.append(entry.result)
    if entry.error:
        parts.append(f"Error: {entry.error}")
    if entry.output:
        parts.append(strip_ansi(entry.output)[:1200])
    return "\n".join(parts)


def _entry_display_result(entry):
    parts = []
    if entry.result:
        parts.append(entry.result)
    if entry.state not in ("completed", "unknown"):
        parts.append(entry.state_label)
    if entry.duration is not None:
        parts.append(_duration_text(entry.duration))
    if entry.truncated:
        parts.append("partial")
    return " · ".join(parts)

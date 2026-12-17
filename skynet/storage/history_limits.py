"""Validated limits applied when history rows are written."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

SEARCH_SCOPES = ("all", "text", "messages")
TRACE_DETAILS = ("compact", "budgeted")


def _choice(value, allowed, default):
    text = value.strip().casefold() if isinstance(value, str) else ""
    return text if text in allowed else default


def _integer(value, default, minimum=0, maximum=None):
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    number = max(minimum, number)
    if maximum is not None:
        number = min(maximum, number)
    return number


@dataclass(frozen=True)
class HistoryLimits:
    """How much detail to persist for one conversation row."""

    search_scope: str = "all"
    trace_detail: str = "compact"
    trace_budget_kb: int = 0
    tool_output_max_kb: int = 0
    keep_reasoning: bool = True
    keep_attachment_text: bool = True

    @classmethod
    def from_settings(cls, settings: Mapping | None) -> HistoryLimits:
        values = settings if isinstance(settings, Mapping) else {}
        return cls(
            search_scope=_choice(values.get("history_search_scope"), SEARCH_SCOPES, "all"),
            trace_detail=_choice(values.get("history_trace_detail"), TRACE_DETAILS, "compact"),
            trace_budget_kb=_integer(values.get("history_trace_budget_kb"), 0, 0, 4096),
            tool_output_max_kb=_integer(
                values.get("history_tool_output_max_kb"), 0, 0, 1024),
            keep_reasoning=values.get("history_keep_reasoning") is not False,
            keep_attachment_text=(
                values.get("history_keep_attachment_text") is not False),
        )

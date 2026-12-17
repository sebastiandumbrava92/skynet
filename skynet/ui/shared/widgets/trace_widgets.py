"""Compatibility facade for trace row and execution trace widgets."""

from __future__ import annotations

from skynet.ui.shared.widgets.trace_group_row import GroupStep as GroupStep
from skynet.ui.shared.widgets.trace_row_base import GROUP_BODY_INDENT as GROUP_BODY_INDENT
from skynet.ui.shared.widgets.trace_row_base import PinnedRowMixin as PinnedRowMixin
from skynet.ui.shared.widgets.trace_row_base import TextStep as TextStep
from skynet.ui.shared.widgets.trace_row_base import _duration_words as _duration_words
from skynet.ui.shared.widgets.trace_row_base import _failure_suffix as _failure_suffix
from skynet.ui.shared.widgets.trace_row_base import _finite_number as _finite_number
from skynet.ui.shared.widgets.trace_row_base import _format_duration as _format_duration
from skynet.ui.shared.widgets.trace_thinking_row import ThinkingStep as ThinkingStep
from skynet.ui.shared.widgets.trace_tool_row import ToolStep as ToolStep
from skynet.ui.shared.widgets.trace_view import ExecutionTrace as ExecutionTrace

__all__ = [
    "GROUP_BODY_INDENT",
    "ExecutionTrace",
    "GroupStep",
    "PinnedRowMixin",
    "TextStep",
    "ThinkingStep",
    "ToolStep",
]

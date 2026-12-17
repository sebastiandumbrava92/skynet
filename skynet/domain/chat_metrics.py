"""Usage metrics, completion dates, and conversation recency grouping."""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import datetime


def metrics_text(metrics, *, include_cost=False):
    metrics = metrics if isinstance(metrics, dict) else {}
    metrics = {key: value for key, value in metrics.items()
               if isinstance(value, (int, float)) and not isinstance(value, bool)
               and math.isfinite(value) and value >= 0}
    parts = []
    if isinstance(metrics.get('elapsed_seconds'), (int, float)):
        parts.append(f"{metrics['elapsed_seconds']:.1f}s elapsed")
    for key, title in (('input_tokens', 'input'), ('output_tokens', 'output')):
        if key in metrics:
            parts.append(f"{metrics[key]:,} {title} tokens")
    for key, title in (('cache_read_tokens', 'cached input'),
                       ('cache_write_tokens', 'cache write')):
        value = metrics.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
            parts.append(f"{value:,} {title} tokens")
    cost = metrics.get('cost_usd')
    if include_cost and isinstance(cost, (int, float)) and not isinstance(cost, bool):
        parts.append(f"${cost:.4f}")
    duration = metrics.get('generation_seconds', 0)
    if duration > 0 and metrics.get('output_tokens', 0):
        parts.append(f"{metrics['output_tokens'] / duration:.1f} tokens/s")
    return ' · '.join(parts)



def turn_summary_metrics_text(metrics, context_limit=None):
    """Show this turn's usage without repeating session context or cost."""
    metrics = metrics if isinstance(metrics, dict) else {}
    return metrics_text(metrics, include_cost=False)


def turn_completion_text(message):
    """Return an assistant turn's local completion date and time."""
    message = message if isinstance(message, Mapping) else {}
    timestamp = message.get('completed')
    if timestamp is None:
        timestamp = message.get('created')
    try:
        seconds = float(timestamp)
    except (TypeError, ValueError, OverflowError):
        return ''
    if not math.isfinite(seconds) or seconds <= 0:
        return ''
    try:
        value = datetime.fromtimestamp(seconds)
    except (OSError, OverflowError, ValueError):
        return ''
    return value.strftime('%b %d, %Y at %H:%M')



def conversation_group(timestamp, favorite=False):
    if favorite:
        return "Favorites"
    try:
        value = datetime.fromtimestamp(float(timestamp))
    except (TypeError, ValueError, OSError, OverflowError):
        return "Older"
    today = datetime.now().date()
    age = (today - value.date()).days
    if age <= 0:
        return "Today"
    if age == 1:
        return "Yesterday"
    if age < 7:
        return "Previous 7 days"
    return "Older"

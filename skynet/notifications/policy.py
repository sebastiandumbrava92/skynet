"""Pure notification policy: event identity, text, and focus gating.

This module deliberately has no Qt or filesystem dependencies.  Delivery is
owned by :mod:`skynet.ui.notifications`; keeping the policy pure makes the
privacy contract and the focus rules straightforward to test.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

NotificationKind = Literal["finished", "needs_input"]

_FINISHED_TITLES = {
    "completed": "Response finished",
    "failed": "Request failed",
    "empty": "No response returned",
    "stopped": "Stopped by you",
    "disconnected": "Connection lost",
}

_FINISHED_URGENCY = {
    "completed": "normal",
    "failed": "normal",
    "empty": "low",
    "stopped": "low",
    "disconnected": "normal",
}

_FINISHED_TIMEOUTS = {
    "completed": 6000,
    "failed": 8000,
    "empty": 5000,
    "stopped": 4000,
    "disconnected": 8000,
}

_NEEDS_INPUT_TITLES = {
    "approval": "Action needs approval",
    "form": "Question needs an answer",
}

FINISHED_VARIANTS = tuple(_FINISHED_TITLES)
NEEDS_INPUT_VARIANTS = tuple(_NEEDS_INPUT_TITLES)
SUBAGENT_VARIANTS = ("subagent_started",)
NOTIFICATION_EVENT_KEYS = (
    FINISHED_VARIANTS + NEEDS_INPUT_VARIANTS + SUBAGENT_VARIANTS)
ALL_NOTIFICATION_VARIANTS = NOTIFICATION_EVENT_KEYS
DEFAULT_NOTIFICATION_EVENTS = {
    variant: variant not in ("stopped", "subagent_started")
    for variant in ALL_NOTIFICATION_VARIANTS
}


def event_enabled(events, variant):
    """Return whether ``variant`` is enabled, honoring policy defaults."""
    default = DEFAULT_NOTIFICATION_EVENTS.get(variant, True)
    if not isinstance(events, dict):
        return default
    value = events.get(variant)
    return default if value is None else bool(value)


def _clock_minutes(text):
    try:
        hour_text, minute_text = str(text).split(":", 1)
        hour, minute = int(hour_text), int(minute_text)
    except (TypeError, ValueError):
        return None
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return hour * 60 + minute
    return None


def quiet_hours_active(timestamp, start, end, *, localtime=datetime.fromtimestamp):
    """Return whether a local-time quiet window contains ``timestamp``.

    A window whose start and end match, or whose bounds are malformed, is
    treated as inactive. Windows that cross midnight are supported.
    """
    start_minutes = _clock_minutes(start)
    end_minutes = _clock_minutes(end)
    if start_minutes is None or end_minutes is None or start_minutes == end_minutes:
        return False
    try:
        moment = localtime(float(timestamp))
    except (TypeError, ValueError, OSError, OverflowError):
        return False
    now = moment.hour * 60 + moment.minute
    if start_minutes < end_minutes:
        return start_minutes <= now < end_minutes
    return now >= start_minutes or now < end_minutes


@dataclass(frozen=True)
class NotificationEvent:
    """A single privacy-safe notification event.

    Only these fields reach the formatter.  Request content, thinking, tool
    output, file paths, and error text are intentionally absent.
    """

    kind: NotificationKind
    variant: str
    chat_id: str = ""
    request_id: str = ""
    model: str = ""
    scope: str = "request"
    created: float = 0.0
    title_text: str = ""
    body_text: str = ""

    @property
    def title(self) -> str:
        if self.kind == "finished":
            return _FINISHED_TITLES.get(self.variant, "")
        return _NEEDS_INPUT_TITLES.get(self.variant, "")

    @property
    def body(self) -> str:
        return str(self.body_text or self.model or "").strip()

    @property
    def urgency(self) -> str:
        if self.kind == "needs_input":
            return "critical" if self.variant == "approval" else "normal"
        return _FINISHED_URGENCY.get(self.variant, "normal")

    @property
    def timeout_ms(self) -> int:
        if self.kind == "needs_input":
            return 0
        return _FINISHED_TIMEOUTS.get(self.variant, 6000)

    @property
    def persistent(self) -> bool:
        return self.kind == "needs_input"

    @property
    def action_label(self) -> str:
        return "Review" if self.persistent else "Open"

    @property
    def deliverable(self) -> bool:
        return bool(self.title)


def _request_id(request) -> str:
    """Resolve the request key used to close a delivered notification."""
    value = getattr(request, "request_id", "")
    if not value and isinstance(request, Mapping):
        value = request.get("id") or request.get("request_id") or ""
    return str(value or "")


def completion_event(request, outcome=None, *, clock=0.0) -> NotificationEvent:
    """Build the completion event for a terminal request.

    ``outcome.kind`` distinguishes success from failure, an empty response,
    and a user stop.  A stopped request is intentionally silent by default;
    callers can still inspect the event and decide otherwise in the future.
    """

    variant = str(getattr(outcome, "kind", "") or "completed")
    if variant not in _FINISHED_TITLES:
        variant = "failed" if variant == "disconnected" else "completed"
    return NotificationEvent(
        kind="finished",
        variant=variant,
        chat_id=str((request or {}).get("chat_id", "") or ""),
        request_id=_request_id(request),
        model=str((request or {}).get("model", "") or ""),
        scope="request",
        created=clock,
    )


def needs_input_event(request, variant="form", *, clock=0.0) -> NotificationEvent:
    """Build an event for an approval or question that is blocking an agent.

    Only the same privacy-safe request fields used by :func:`completion_event`
    reach the event; question text and tool arguments never do.
    """

    variant = str(variant or "form")
    if variant not in _NEEDS_INPUT_TITLES:
        variant = "form"
    return NotificationEvent(
        kind="needs_input",
        variant=variant,
        chat_id=str((request or {}).get("chat_id", "") or ""),
        request_id=_request_id(request),
        model=str((request or {}).get("model", "") or ""),
        scope="request",
        created=clock,
    )


def suppression_reason(
    event: NotificationEvent,
    *,
    enabled,
    closing,
    window_active,
    page,
    active_chat_id,
    tray_available=True,
    event_enabled=True,
    quiet_hours=False,
    focused_chat_ids=None,
) -> str:
    """Return why an event must not be delivered, or an empty string.

    The focus rule mirrors the long-standing behavior: a response that arrives
    while the user is looking at that exact conversation does not need a
    second alert.  Everything else is delivered.
    """

    if not enabled:
        return "disabled"
    if closing:
        return "closing"
    if not event_enabled:
        return "event_disabled"
    if not event.deliverable:
        return "silent"
    if quiet_hours:
        return "quiet_hours"
    if (focused_chat_ids and event.chat_id
            and event.chat_id in focused_chat_ids):
        return "focused"
    if (window_active and page == "Chat"
            and event.chat_id and event.chat_id == active_chat_id):
        return "focused"
    if event.kind == "needs_input" and not tray_available:
        # The in-app toast remains the guaranteed channel for approvals.
        return "no_os_channel"
    return ""

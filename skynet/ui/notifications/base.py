"""Delivery contracts shared by the notification backends."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from skynet.notifications import NotificationEvent


@dataclass(frozen=True)
class DeliveryPlan:
    """Resolved presentation choices for one event."""

    title: str
    body: str = ""
    urgency: str = "normal"
    timeout_ms: int = 6000
    action_label: str = ""
    icon: str = "dialog-information"
    replace_key: str = ""
    persistent: bool = False
    hints: dict = field(default_factory=dict)

    @classmethod
    def from_event(cls, event: NotificationEvent) -> "DeliveryPlan":
        return cls(
            title=event.title,
            body=event.body,
            urgency=event.urgency,
            timeout_ms=event.timeout_ms,
            # Every desktop alert is clickable so a click can route back to the
            # turn that raised it; persistent alerts simply keep the same
            # action available until they are dismissed or answered.
            action_label=event.action_label,
            persistent=event.persistent,
            replace_key=(
                f"{event.chat_id}:{event.kind}:{event.variant}"
                if event.chat_id else ""),
        )


ActivateCallback = Callable[[], None]


class NotificationBackend(Protocol):
    """Interface implemented by every delivery channel."""

    name: str
    supports_actions: bool
    supports_replace: bool
    supports_close: bool

    def available(self) -> bool: ...

    def notify(
        self,
        event: NotificationEvent,
        plan: DeliveryPlan,
        on_activate: ActivateCallback | None = None,
    ) -> str: ...

    def close(self, handle: str) -> None: ...

    def close_all(self) -> None: ...

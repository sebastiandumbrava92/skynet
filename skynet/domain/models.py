"""Qt-free domain models and shape-preserving codecs.

These models type the storage, provider, and lifecycle boundaries. They keep
an ``extra`` mapping for unknown keys so on-disk and wire shapes stay
compatible with older profiles and forward-compatible callers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar, Self

from skynet.domain.codec import known_field_names, record_to_dict, split_known


class _RecordMixin:
    """Shared ``from_dict``/``to_dict`` behavior for domain records."""

    extra: dict
    _present: set[str] | None

    _CONVERTERS: ClassVar[dict[str, Any]] = {}
    _SERIALIZERS: ClassVar[dict[str, Any]] = {}

    @classmethod
    def from_dict(cls, data: dict | None = None) -> Self:
        values = data if isinstance(data, dict) else {}
        known, extra = split_known(values, known_field_names(cls))
        for name, converter in cls._CONVERTERS.items():
            if name not in known:
                continue
            value = known[name]
            if isinstance(value, list):
                known[name] = [
                    converter(item) if isinstance(item, dict) else item
                    for item in value
                ]
            elif isinstance(value, dict):
                known[name] = converter(value)
        constructor: Any = cls
        record: Self = constructor(**known)
        record._present = set(known)
        record.extra = extra
        return record

    def to_dict(self) -> dict:
        return record_to_dict(self, self._SERIALIZERS)


@dataclass
class ToolEvent(_RecordMixin):
    id: str = ""
    kind: str = ""
    name: str = ""
    arguments: Any = None
    metadata: Any = None
    output: Any = None
    state: str = ""
    started: Any = None
    finished: Any = None
    project_root: str = ""
    extra: dict = field(default_factory=dict, repr=False, compare=False, init=False)
    _present: set[str] | None = field(default=None, repr=False, compare=False, init=False)


@dataclass
class Message(_RecordMixin):
    role: str = ""
    content: str = ""
    created: float | None = None
    thinking: str = ""
    tool_events: list[ToolEvent] = field(default_factory=list)
    execution_steps: list[dict] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    inbox_status: str | None = None
    status: str = ""
    error: str = ""
    model: str = ""
    connection_id: str = ""
    connection_name: str = ""
    extra: dict = field(default_factory=dict, repr=False, compare=False, init=False)
    _present: set[str] | None = field(default=None, repr=False, compare=False, init=False)

    _CONVERTERS: ClassVar[dict[str, Any]] = {"tool_events": ToolEvent.from_dict}
    _SERIALIZERS: ClassVar[dict[str, Any]] = {
        "tool_events": lambda event: event.to_dict()
        if isinstance(event, ToolEvent) else event,
    }


@dataclass
class Chat(_RecordMixin):
    id: str = ""
    title: str = ""
    messages: list[Message] = field(default_factory=list)
    connection_id: str = ""
    model: str = ""
    project_root: str = ""
    extra: dict = field(default_factory=dict, repr=False, compare=False, init=False)
    _present: set[str] | None = field(default=None, repr=False, compare=False, init=False)

    _CONVERTERS: ClassVar[dict[str, Any]] = {"messages": Message.from_dict}
    _SERIALIZERS: ClassVar[dict[str, Any]] = {
        "messages": lambda message: message.to_dict()
        if isinstance(message, Message) else message,
    }


@dataclass
class Connection(_RecordMixin):
    id: str = ""
    name: str = ""
    provider: str = ""
    url: str = ""
    api_key: str = ""
    location: str = ""
    state: str = ""
    last_error: str = ""
    allow_insecure_http: bool = False
    selected_model: str = ""
    default_model: str = ""
    chat_default_model: str = ""
    extra: dict = field(default_factory=dict, repr=False, compare=False, init=False)
    _present: set[str] | None = field(default=None, repr=False, compare=False, init=False)


@dataclass
class RequestState(_RecordMixin):
    chat_id: str = ""
    content: str = ""
    thinking: str = ""
    model: str = ""
    connection_id: str = ""
    connection_name: str = ""
    kind: str = ""
    status: str = ""
    error: str = ""
    started_at: float | None = None
    awaiting_approval: bool = False
    tool_events: list[ToolEvent] = field(default_factory=list)
    execution_steps: list[dict] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    forms: dict = field(default_factory=dict)
    form_results: list = field(default_factory=list)
    extra: dict = field(default_factory=dict, repr=False, compare=False, init=False)
    _present: set[str] | None = field(default=None, repr=False, compare=False, init=False)

    _CONVERTERS: ClassVar[dict[str, Any]] = {"tool_events": ToolEvent.from_dict}
    _SERIALIZERS: ClassVar[dict[str, Any]] = {
        "tool_events": lambda event: event.to_dict()
        if isinstance(event, ToolEvent) else event,
    }

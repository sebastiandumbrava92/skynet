"""Canonical turn record with a mapping-compatible legacy surface."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, MutableMapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from skynet.domain import RequestState, ToolEvent

from .states import TurnKind, TurnOutcome, TurnPhase, parse_kind

_MISSING = object()


@dataclass
class TextBuffer:
    """Accumulate streamed text without quadratic ``str +=`` copies."""

    _parts: list[str] = field(default_factory=list)
    _value: str = ""
    _dirty: bool = False
    _length: int = 0

    @classmethod
    def from_value(cls, value) -> TextBuffer:
        text = value if isinstance(value, str) else ""
        return cls(_parts=[text] if text else [], _value=text, _length=len(text))

    @classmethod
    def from_request(cls, request: Mapping[str, Any], key: str) -> TextBuffer:
        parts = request.get(key + "_parts")
        value = request.get(key)
        value = value if isinstance(value, str) else ""
        if not isinstance(parts, list):
            return cls.from_value(value)
        text_parts = [part for part in parts if isinstance(part, str)]
        if not text_parts and value and not request.get(key + "_dirty", False):
            return cls.from_value(value)
        length = request.get(key + "_length")
        if not isinstance(length, int) or isinstance(length, bool) or length < 0:
            length = sum(len(part) for part in text_parts)
        return cls(
            _parts=text_parts,
            _value=value,
            _dirty=bool(request.get(key + "_dirty", not value)),
            _length=length,
        )

    @property
    def parts(self) -> tuple[str, ...]:
        return tuple(self._parts)

    @property
    def dirty(self) -> bool:
        return self._dirty

    def append(self, text) -> None:
        if not text:
            return
        if not self._parts and self._value and not self._dirty:
            self._parts.append(self._value)
        self._parts.append(str(text))
        self._length += len(self._parts[-1])
        self._dirty = True

    def clear(self) -> None:
        self._parts.clear()
        self._value = ""
        self._dirty = False
        self._length = 0

    def text(self) -> str:
        if self._dirty or (self._parts and not self._value):
            self._value = "".join(self._parts)
            self._dirty = False
        return self._value

    def __bool__(self) -> bool:
        return bool(self.text())

    def __len__(self) -> int:
        return self._length


@dataclass
class TurnRecord(MutableMapping[str, Any]):
    """The canonical in-flight state for one request.

    Content and thinking remain buffered so streaming stays linear. The record
    is the only mutable turn state. Mapping methods keep the remaining
    dictionary-shaped call sites working without a parallel untyped store.
    """

    request_id: str = ""
    chat_id: str = ""
    kind: TurnKind = TurnKind.CHAT
    phase: TurnPhase = TurnPhase.STARTING
    outcome: TurnOutcome | None = None
    error: str = ""
    connection_id: str = ""
    connection_name: str = ""
    model: str = ""
    provider: str = ""
    started_at: float = 0.0
    content: TextBuffer = field(default_factory=TextBuffer)
    thinking: TextBuffer = field(default_factory=TextBuffer)
    tool_events: list[dict] = field(default_factory=list)
    execution_steps: list[dict] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    forms: dict = field(default_factory=dict)
    form_results: list = field(default_factory=list)
    protocol_messages: list = field(default_factory=list)
    request_context: dict = field(default_factory=dict)
    subagents: dict = field(default_factory=dict)
    awaiting_approval: bool = False
    # A steering prompt saved the output produced before it as a transcript
    # segment. The request can therefore be legitimately empty at finalization.
    steering_saved: bool = False
    context_seed_tokens: int | None = None
    observed_stream_chars: int = 0
    phase_label: str = ""
    stream_rate_samples: list = field(default_factory=list)
    extra: dict = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_request(cls, request_id: str, request: Mapping[str, Any] | None) -> TurnRecord:
        if isinstance(request, TurnRecord):
            return request
        values = request if isinstance(request, Mapping) else {}
        content = TextBuffer.from_request(values, "content")
        thinking = TextBuffer.from_request(values, "thinking")
        tool_events = values.get("tool_events")
        tool_events = deepcopy(tool_events) if isinstance(tool_events, list) else []
        steps = values.get("execution_steps")
        steps = deepcopy(steps) if isinstance(steps, list) else []
        phase = TurnPhase.STREAMING if (
            content._length or thinking._length or tool_events
        ) else TurnPhase.STARTING
        try:
            outcome = TurnOutcome(str(values.get("status"))) if values.get("status") else None
        except ValueError:
            outcome = None
        if outcome is not None:
            phase = TurnPhase.TERMINAL
        seed = values.get("context_seed_tokens")
        if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
            seed = None
        observed = values.get("observed_stream_chars")
        if not isinstance(observed, int) or isinstance(observed, bool) or observed < 0:
            observed = 0
        started = values.get("started_at")
        if not isinstance(started, (int, float)) or isinstance(started, bool):
            started = 0.0
        return cls(
            request_id=str(request_id),
            chat_id=str(values.get("chat_id") or ""),
            kind=parse_kind(values.get("kind")),
            phase=phase,
            outcome=outcome,
            error=str(values.get("error") or ""),
            connection_id=str(values.get("connection_id") or ""),
            connection_name=str(values.get("connection_name") or ""),
            model=str(values.get("model") or ""),
            provider=str(values.get("provider") or ""),
            started_at=float(started),
            content=content,
            thinking=thinking,
            tool_events=tool_events,
            execution_steps=steps,
            metrics=deepcopy(values.get("metrics") or {}),
            forms=deepcopy(values.get("forms") or {}),
            form_results=deepcopy(values.get("form_results") or []),
            protocol_messages=deepcopy(values.get("protocol_messages") or []),
            request_context=deepcopy(values.get("request_context") or {}),
            subagents=deepcopy(values.get("subagents") or {}),
            awaiting_approval=bool(values.get("awaiting_approval", False)),
            steering_saved=bool(values.get("steering_saved", False)),
            context_seed_tokens=seed,
            observed_stream_chars=observed,
            phase_label=str(values.get("phase") or ""),
            stream_rate_samples=deepcopy(values.get("stream_rate_samples") or []),
            extra={**deepcopy(values.get("extra") or {}), **{
                key: deepcopy(value) for key, value in values.items()
                if key not in cls.__dataclass_fields__
                and cls._buffer(key) is None and key != "status"
            }},
        )

    @property
    def has_output(self) -> bool:
        return bool(self.content._length or self.thinking._length
                    or self.tool_events or self.steering_saved)

    @property
    def terminal(self) -> bool:
        return self.outcome is not None

    def text(self, key: str = "content") -> str:
        return (self.thinking if key == "thinking" else self.content).text()

    def append_text(self, key: str, text: str) -> None:
        (self.thinking if key == "thinking" else self.content).append(text)

    # -- mapping compatibility ------------------------------------------------
    # Live UI code still reads and writes request-shaped keys. The mapping lives
    # on the record itself so there is no second untyped source of truth.

    @staticmethod
    def _buffer(key: str) -> str | None:
        for name in ("content", "thinking"):
            if key in (name, f"{name}_parts", f"{name}_dirty", f"{name}_length"):
                return name
        return None

    def __getitem__(self, key: str):
        buffer_name = self._buffer(key)
        if buffer_name is not None:
            buffer = getattr(self, buffer_name)
            suffix = key[len(buffer_name):]
            if suffix == "_parts":
                # Live list so the streaming append path stays O(1); callers
                # that grow it must update content_length (see _append_request_text).
                return buffer._parts
            if suffix == "_dirty":
                return buffer.dirty
            if suffix == "_length":
                return len(buffer)
            return buffer.text()
        if key == "kind":
            return self.kind.value
        if key == "phase":
            return self.phase_label
        if key == "status":
            return self.outcome.value if self.outcome is not None else ""
        if key in self.__dataclass_fields__:
            return getattr(self, key)
        if key in self.extra:
            return self.extra[key]
        raise KeyError(key)

    def __setitem__(self, key: str, value) -> None:
        buffer_name = self._buffer(key)
        if buffer_name is not None:
            buffer = getattr(self, buffer_name)
            suffix = key[len(buffer_name):]
            if suffix == "_parts":
                parts = value if isinstance(value, list) else []
                buffer._parts = [str(part) for part in parts]
                buffer._length = sum(len(part) for part in buffer._parts)
                buffer._dirty = True
            elif suffix == "_dirty":
                buffer._dirty = bool(value)
            elif suffix == "_length":
                buffer._length = max(0, int(value or 0))
            else:
                text = value if isinstance(value, str) else ""
                buffer._parts = [text] if text else []
                buffer._value = text
                buffer._length = len(text)
                buffer._dirty = False
            return
        if key == "kind":
            self.kind = parse_kind(value)
            return
        if key == "phase":
            self.phase_label = str(value or "")
            return
        if key == "status":
            try:
                self.outcome = TurnOutcome(str(value)) if value else None
            except ValueError:
                self.outcome = None
            if self.outcome is not None:
                self.phase = TurnPhase.TERMINAL
            return
        if key in self.__dataclass_fields__:
            setattr(self, key, value)
            return
        self.extra[key] = value

    def __delitem__(self, key: str) -> None:
        buffer_name = self._buffer(key)
        if buffer_name is not None:
            buffer = getattr(self, buffer_name)
            suffix = key[len(buffer_name):]
            if suffix == "_parts":
                buffer._parts.clear()
                buffer._length = len(buffer._value)
            elif suffix == "_dirty":
                buffer._dirty = False
            elif suffix == "_length":
                buffer._length = len(buffer.text())
            else:
                buffer.clear()
            return
        if key in self.extra:
            del self.extra[key]
            return
        raise KeyError(key)

    def pop(self, key: str, default=_MISSING):
        try:
            value = self[key]
        except KeyError:
            if default is _MISSING:
                raise
            return default
        if key.endswith("_parts") and isinstance(value, list):
            value = list(value)
        del self[key]
        return value

    def __iter__(self) -> Iterator[str]:
        return iter(
            set(self.__dataclass_fields__) - {"extra"} | set(self.extra))

    def __len__(self) -> int:
        return len(self.__dataclass_fields__) - 1 + len(self.extra)

    def to_request_state(self) -> RequestState:
        return RequestState(
            chat_id=self.chat_id,
            content=self.text("content"),
            thinking=self.text("thinking"),
            model=self.model,
            connection_id=self.connection_id,
            connection_name=self.connection_name,
            kind=self.kind.value,
            status=self.outcome.value if self.outcome is not None else "",
            error=self.error,
            started_at=self.started_at or None,
            awaiting_approval=self.awaiting_approval,
            tool_events=[
                ToolEvent.from_dict(event) if isinstance(event, dict) else event
                for event in self.tool_events
            ],
            execution_steps=deepcopy(self.execution_steps),
            metrics=deepcopy(self.metrics),
            forms=deepcopy(self.forms),
            form_results=deepcopy(self.form_results),
        )

    @classmethod
    def from_request_state(cls, state: RequestState, request_id: str = "") -> TurnRecord:
        try:
            outcome = TurnOutcome(state.status) if state.status else None
        except ValueError:
            outcome = None
        phase = TurnPhase.TERMINAL if outcome is not None else TurnPhase.STREAMING
        return cls(
            request_id=str(request_id or state.chat_id),
            chat_id=state.chat_id,
            kind=parse_kind(state.kind),
            phase=phase,
            outcome=outcome,
            error=state.error,
            connection_id=state.connection_id,
            connection_name=state.connection_name,
            model=state.model,
            started_at=state.started_at or 0.0,
            content=TextBuffer.from_value(state.content),
            thinking=TextBuffer.from_value(state.thinking),
            tool_events=[
                event.to_dict() if isinstance(event, ToolEvent) else deepcopy(event)
                for event in state.tool_events
            ],
            execution_steps=deepcopy(state.execution_steps),
            metrics=deepcopy(state.metrics),
            forms=deepcopy(state.forms),
            form_results=deepcopy(state.form_results),
            awaiting_approval=state.awaiting_approval,
        )

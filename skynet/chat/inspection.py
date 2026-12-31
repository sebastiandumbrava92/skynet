"""Qt-free agent-activity inspection model.

The chat transcript is optimized for reading.  This module turns the same
stored tool events into a bounded, deterministic activity feed for the Inspect
window: one row per read, search, file change, command, approval, subagent, or
fallback tool call.

The model deliberately reads existing conversation data.  It does not persist a
second copy of tool output, and it does not depend on a live request object.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from dataclasses import dataclass, field

from skynet.tools import is_successful_change

ERROR_STATES = frozenset({"failed", "denied", "disconnected"})
ACTIVE_STATES = frozenset({"running", "streaming", "awaiting_approval", "background"})
SERVER_TASKS_KEY = "server-tasks"

CATEGORY_LABELS = {
    "read": "Read",
    "explore": "Explore",
    "change": "Change",
    "command": "Command",
    "approval": "Approval",
    "subagent": "Subagent",
    "tool": "Tool",
}

CATEGORY_KINDS = {
    "read": "read",
    "list": "explore",
    "search": "explore",
    "file_edit": "change",
    "shell": "command",
    "question": "approval",
    "subagent": "subagent",
}


def _text(value):
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _metadata(value):
    return dict(value) if isinstance(value, dict) else {}


def _output_text(value):
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    try:
        return json.dumps(value, ensure_ascii=False, indent=2)
    except (TypeError, ValueError):
        return _text(value)


def _event_error(event):
    output = _output_text(event.get("output"))
    if not output:
        return ""
    try:
        payload = json.loads(output)
    except (ValueError, TypeError):
        return output[:1600]
    if isinstance(payload, dict):
        for key in ("error", "message"):
            value = payload.get(key)
            if isinstance(value, str) and value:
                return value[:1600]
    return output[:1600]


def _event_path(event):
    metadata = _metadata(event.get("metadata"))
    for key in ("file", "path"):
        value = metadata.get(key)
        if isinstance(value, str) and value:
            return value
    arguments = _metadata(event.get("arguments"))
    for key in ("path", "filePath", "file"):
        value = arguments.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _event_command(event):
    metadata = _metadata(event.get("metadata"))
    value = metadata.get("command")
    if isinstance(value, str) and value:
        return value
    arguments = _metadata(event.get("arguments"))
    for key in ("command", "cmd"):
        value = arguments.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _event_query(event):
    metadata = _metadata(event.get("metadata"))
    for key in ("query", "pattern"):
        value = metadata.get(key)
        if isinstance(value, str) and value:
            return value
    arguments = _metadata(event.get("arguments"))
    for key in ("query", "pattern"):
        value = arguments.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _event_category(event):
    kind = _text(event.get("kind"))
    state = _text(event.get("state")).strip().lower()
    name = _text(event.get("name"))
    metadata = _metadata(event.get("metadata"))
    action = _text(metadata.get("action"))
    if state == "awaiting_approval":
        return "approval"
    if kind in CATEGORY_KINDS:
        return CATEGORY_KINDS[kind]
    if name in ("question", "ask_user"):
        return "approval"
    if "permission" in name.casefold() or "permission" in action.casefold():
        return "approval"
    return "tool"


def _event_target(event, category):
    if category == "command":
        return _event_command(event)
    if category in ("read", "change"):
        return _event_path(event)
    if category == "explore":
        return _event_query(event) or _event_path(event)
    if category == "subagent":
        metadata = _metadata(event.get("metadata"))
        return _text(metadata.get("title") or metadata.get("child_session_id")
                     or metadata.get("description"))
    if category == "approval":
        metadata = _metadata(event.get("metadata"))
        resources = metadata.get("resources")
        if isinstance(resources, list):
            resources = ", ".join(_text(item) for item in resources if _text(item))
        return _text(metadata.get("action") or resources or event.get("name"))
    return _text(event.get("name"))


def _event_result(event, category):
    metadata = _metadata(event.get("metadata"))
    if category == "read":
        parts = []
        if _number(metadata.get("bytes")) is not None:
            parts.append(f"{int(metadata['bytes']):,} B")
        if _number(metadata.get("lines")) is not None:
            parts.append(f"{int(metadata['lines']):,} lines")
        return " · ".join(parts)
    if category == "explore":
        for key, label in (("match_count", "matches"), ("file_count", "files")):
            value = _number(metadata.get(key))
            if value is not None:
                return f"{int(value):,} {label}"
        return ""
    if category == "change":
        additions = _number(metadata.get("additions"))
        deletions = _number(metadata.get("deletions"))
        parts = []
        if additions is not None:
            parts.append(f"+{int(additions)}")
        if deletions is not None:
            parts.append(f"-{int(deletions)}")
        return " ".join(parts)
    if category == "command":
        exit_code = _number(metadata.get("exit_code"))
        if exit_code is not None:
            return f"exit {int(exit_code)}"
        return ""
    if category == "subagent":
        status = metadata.get("child_status") or metadata.get("status")
        return _text(status).replace("_", " ").title()
    return ""


def _duration(started, finished):
    started = _number(started)
    finished = _number(finished)
    if started is None or finished is None:
        return None
    return max(0.0, finished - started)


def _time_value(value):
    number = _number(value)
    return float(number) if number is not None else None


def activity_from_event(event, *, turn_key, message_index=None, source="agent",
                        key_prefix=""):
    """Normalize one stored tool event into an :class:`ActivityEntry`."""
    if not isinstance(event, dict):
        return None
    category = _event_category(event)
    state = _text(event.get("state") or "unknown").strip().lower() or "unknown"
    if state == "streaming":
        state = "running"
    metadata = _metadata(event.get("metadata"))
    event_id = _text(event.get("id") or event.get("call_id"))
    if not event_id:
        event_id = f"{turn_key}:{len(metadata)}:{_text(event.get('name'))}:{_text(event.get('started'))}"
    key = f"{key_prefix}{turn_key}:{event_id}"
    output = _output_text(event.get("output"))
    target = _event_target(event, category)
    return ActivityEntry(
        key=key,
        event_id=event_id,
        turn_key=turn_key,
        message_index=message_index,
        started=_time_value(event.get("started")),
        finished=_time_value(event.get("finished")),
        category=category,
        kind=_text(event.get("kind")),
        name=_text(event.get("name") or category),
        state=state,
        target=target,
        result=_event_result(event, category),
        output=output,
        error=_event_error(event) if state in ERROR_STATES else "",
        metadata=metadata,
        source=source,
        truncated=bool(metadata.get("truncated")),
        background=state == "background" or bool(
            metadata.get("shell_id") or metadata.get("shellID")),
    )


@dataclass
class ActivityEntry:
    key: str
    event_id: str
    turn_key: str
    message_index: int | None
    started: float | None
    finished: float | None
    category: str
    kind: str
    name: str
    state: str
    target: str = ""
    result: str = ""
    output: str = ""
    error: str = ""
    metadata: dict = field(default_factory=dict)
    source: str = "agent"
    truncated: bool = False
    background: bool = False

    @property
    def label(self):
        return CATEGORY_LABELS.get(self.category, "Tool")

    @property
    def is_error(self):
        return self.state in ERROR_STATES or bool(self.error)

    @property
    def needs_attention(self):
        return self.state == "awaiting_approval"

    @property
    def duration(self):
        return _duration(self.started, self.finished)

    @property
    def state_label(self):
        return self.state.replace("_", " ").title()

    @property
    def time_text(self):
        if self.started is None:
            return ""
        return time.strftime("%H:%M:%S", time.localtime(self.started))

    @property
    def subject(self):
        return self.target or self.name or self.label

    def matches(self, query, include_output=False):
        query = _text(query).strip().casefold()
        if not query:
            return True
        values = [self.label, self.name, self.state, self.target, self.result,
                  self.error]
        if include_output:
            values.append(self.output)
        return any(query in _text(value).casefold() for value in values)


def is_changed_file(entry):
    """Whether an activity row is a real, completed file mutation.

    The Files changed rail and the Inspector's Files tab must agree on what a
    change is, otherwise clicking a rail card can land on a failed edit or a
    "no changes" preview that the rail deliberately hides.
    """
    if not isinstance(entry, ActivityEntry) or entry.category != "change":
        return False
    if str(entry.name or "").strip() == "patch":
        return False
    return is_successful_change(entry.metadata, entry.state)


@dataclass
class ActivityTurn:
    key: str
    index: int
    title: str
    model: str
    message_index: int | None = None
    user_index: int | None = None
    started: float | None = None
    finished: float | None = None
    status: str = ""
    entries: list[ActivityEntry] = field(default_factory=list)

    @property
    def duration(self):
        return _duration(self.started, self.finished)

    @property
    def error_count(self):
        return sum(1 for entry in self.entries if entry.is_error)

    @property
    def activity_count(self):
        return len(self.entries)


def current_turn(turns):
    """Return the live/latest real turn, ignoring the server-task pseudo-turn.

    Server shell tasks are useful context, but they are not the agent's
    conversation turn.  When a chat only has server tasks, fall back to that
    group so OpenCode-only sessions still have something to show.
    """
    turns = [turn for turn in turns or [] if isinstance(turn, ActivityTurn)]
    if not turns:
        return None
    for turn in reversed(turns):
        if turn.key != SERVER_TASKS_KEY:
            return turn
    return turns[-1]


@dataclass
class ActivitySummary:
    turns: int = 0
    tool_calls: int = 0
    commands: int = 0
    commands_failed: int = 0
    reads: int = 0
    unique_reads: int = 0
    changed_files: int = 0
    additions: int = 0
    deletions: int = 0
    errors: int = 0
    attention: int = 0
    elapsed: float | None = None

    @classmethod
    def from_turns(cls, turns):
        turns = [turn for turn in turns if isinstance(turn, ActivityTurn)]
        entries = [entry for turn in turns for entry in turn.entries]
        reads = [entry for entry in entries if entry.category == "read"]
        changes = [entry for entry in entries if is_changed_file(entry)]
        commands = [entry for entry in entries if entry.category == "command"]
        paths = {entry.target or _event_path({"metadata": entry.metadata})
                 for entry in changes}
        paths.discard("")
        read_paths = {entry.target for entry in reads if entry.target}
        durations = []
        for turn in turns:
            if turn.started is None:
                continue
            end = turn.finished
            if end is None and turn.status == "running":
                end = time.time()
            if end is not None:
                durations.append(max(0.0, end - turn.started))
        elapsed = sum(durations) if durations else None
        return cls(
            turns=len(turns),
            tool_calls=len(entries),
            commands=len(commands),
            commands_failed=sum(1 for entry in commands if entry.is_error),
            reads=len(reads),
            unique_reads=len(read_paths),
            changed_files=len(paths),
            additions=sum(int(_number(entry.metadata.get("additions")) or 0)
                          for entry in changes),
            deletions=sum(int(_number(entry.metadata.get("deletions")) or 0)
                          for entry in changes),
            errors=sum(1 for entry in entries if entry.is_error),
            attention=sum(1 for entry in entries if entry.needs_attention),
            elapsed=elapsed,
        )


def _message_content(message):
    content = message.get("content") if isinstance(message, dict) else ""
    return _text(content).strip()


def _prompt_excerpt(messages, assistant_index):
    for index in range(assistant_index - 1, -1, -1):
        message = messages[index] if 0 <= index < len(messages) else {}
        if message.get("role") != "user":
            continue
        text = _message_content(message).splitlines()
        excerpt = text[0].strip() if text else ""
        return excerpt[:120] + ("…" if len(excerpt) > 120 else "")
    return ""


def _turn_entries(events, *, turn_key, message_index):
    entries = []
    seen = set()
    for position, event in enumerate(events):
        if not isinstance(event, dict):
            continue
        entry = activity_from_event(
            event, turn_key=turn_key, message_index=message_index)
        if entry is None:
            continue
        identity = entry.event_id or f"row:{position}"
        if identity in seen:
            continue
        seen.add(identity)
        entries.append(entry)
    entries.sort(key=lambda entry: (entry.started is None, entry.started or 0.0,
                                    entry.key))
    return entries


def _events_for_message(message):
    """Return message tool events plus any unique events from execution steps."""
    events = [event for event in message.get("tool_events") or []
              if isinstance(event, dict)]
    seen = {_text(event.get("id") or event.get("call_id")) for event in events}
    steps = message.get("execution_steps")
    if isinstance(steps, list):
        for step in steps:
            if not isinstance(step, dict) or step.get("kind") != "tools":
                continue
            for event in step.get("events") or []:
                if not isinstance(event, dict):
                    continue
                identity = _text(event.get("id") or event.get("call_id"))
                if identity and identity in seen:
                    continue
                seen.add(identity)
                events.append(event)
    return events


def _message_turn(messages, assistant_index, ordinal):
    message = messages[assistant_index]
    turn_key = f"message:{assistant_index}"
    entries = _turn_entries(
        _events_for_message(message), turn_key=turn_key,
        message_index=assistant_index)
    started = [entry.started for entry in entries if entry.started is not None]
    finished = [entry.finished for entry in entries if entry.finished is not None]
    created = _time_value(message.get("created"))
    return ActivityTurn(
        key=turn_key,
        index=ordinal,
        title=_prompt_excerpt(messages, assistant_index) or "Agent turn",
        model=_text(message.get("model")),
        message_index=assistant_index,
        started=min(started) if started else created,
        finished=max(finished) if finished else None,
        status=_text(message.get("status") or ("failed" if message.get("error") else "completed")),
        entries=entries,
    )


def _live_turn(messages, request, request_id, ordinal):
    entries = _turn_entries(
        request.get("tool_events") or [], turn_key=f"live:{request_id}",
        message_index=None)
    started = [entry.started for entry in entries if entry.started is not None]
    finished = [entry.finished for entry in entries if entry.finished is not None]
    started_at = _time_value(request.get("started_at"))
    if started_at is not None and started_at > 1_000_000_000:
        # ``started_at`` is usually monotonic; only use it when it looks like
        # wall-clock data, otherwise the event timestamps are better.
        started.append(started_at)
    last_user = ""
    for message in reversed(messages):
        if isinstance(message, dict) and message.get("role") == "user":
            lines = _message_content(message).splitlines()
            last_user = lines[0][:120] if lines else ""
            break
    return ActivityTurn(
        key=f"live:{request_id}",
        index=ordinal,
        title=last_user or "Current turn",
        model=_text(request.get("model")),
        started=min(started) if started else None,
        finished=max(finished) if finished else None,
        status="running",
        entries=entries,
    )


def _server_task_entries(server_tasks, known_shell_ids):
    extras = []
    for task in server_tasks or []:
        if not isinstance(task, dict):
            continue
        task_id = _text(task.get("id"))
        if task_id and task_id in known_shell_ids:
            continue
        state = _text(task.get("status") or "unknown").lower()
        session_id = ""
        for key in ("sessionID", "sessionId", "session_id", "session"):
            value = task.get(key)
            if isinstance(value, str) and value:
                session_id = value
                break
        entry = ActivityEntry(
            key=f"server-task:{task_id or len(extras)}",
            event_id=task_id,
            turn_key=SERVER_TASKS_KEY,
            message_index=None,
            started=_time_value(task.get("started") or task.get("created")),
            finished=_time_value(task.get("finished")),
            category="command",
            kind="shell",
            name="shell",
            state=state,
            target=_text(task.get("command")),
            result="",
            output=_output_text(task.get("output")),
            metadata={
                "cwd": _text(task.get("cwd")),
                "server_task": True,
                "session_id": session_id,
                "cursor": _number(task.get("cursor")),
                "size": _number(task.get("size")),
            },
            source="server",
            truncated=bool(task.get("truncated")),
            background=state in ACTIVE_STATES,
        )
        extras.append(entry)
    extras.sort(key=lambda entry: (entry.started is None, entry.started or 0.0,
                                   entry.key))
    return extras


def _server_task_turn(extras, ordinal):
    if not extras:
        return None
    started = [entry.started for entry in extras if entry.started is not None]
    finished = [entry.finished for entry in extras if entry.finished is not None]
    return ActivityTurn(
        key=SERVER_TASKS_KEY, index=ordinal + 1, title="Server tasks",
        model="", started=min(started) if started else None,
        finished=max(finished) if finished else None,
        status="running" if any(entry.background for entry in extras) else "completed",
        entries=extras,
    )


def build_activity(chat, request=None, request_id=None, server_tasks=None, *,
                   completed_turns=None):
    """Build chronological activity turns for one chat.

    Existing assistant messages supply completed turns.  ``request`` supplies
    the in-flight turn.  Server shell tasks are appended only when they cannot be
    correlated with a stored shell event, so the dashboard does not duplicate
    commands that already appear in the transcript. ``completed_turns`` lets a
    caller reuse the already-built persisted turns when only the live request
    or server tasks changed.
    """
    chat = chat if isinstance(chat, dict) else {}
    messages = [message for message in chat.get("messages") or []
                if isinstance(message, dict)]
    turns = []
    if completed_turns is None:
        ordinal = 0
        for index, message in enumerate(messages):
            if message.get("role") != "assistant":
                continue
            ordinal += 1
            turn = _message_turn(messages, index, ordinal)
            if turn.entries:
                turns.append(turn)
    else:
        turns = list(completed_turns)
        ordinal = sum(
            1 for message in messages
            if message.get("role") == "assistant")
    active_id = request_id or ""
    if isinstance(request, Mapping) and request.get("tool_events"):
        ordinal += 1
        turns.append(_live_turn(messages, request, active_id or "active", ordinal))
    known_shell_ids = {
        _text(entry.metadata.get("shell_id") or entry.metadata.get("shellID"))
        for turn in turns for entry in turn.entries
        if entry.category == "command"
        and (entry.metadata.get("shell_id") or entry.metadata.get("shellID"))
    }
    extras = _server_task_entries(server_tasks, known_shell_ids)
    server_turn = _server_task_turn(extras, ordinal)
    if server_turn is not None:
        turns.append(server_turn)
    return turns


def activity_summary(turns):
    return ActivitySummary.from_turns(turns)

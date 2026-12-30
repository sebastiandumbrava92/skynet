"""Skynet conversation orchestration: state facade and model-facing tools.

The stage is deliberately a thin layer over the same conversation operations
the chat UI uses. It reads canonical conversation/request state and issues
commands through callbacks provided by the composition root, so orchestrated
work appears and streams in Skynet exactly like manual work.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

MAX_LIST_LIMIT = 50
MAX_READ_TAIL = 100
MAX_REPLY_CHARS = 4000
MAX_MESSAGE_CHARS = 12000
DEFAULT_MAX_DEPTH = 2
DEFAULT_MAX_CHILDREN_PER_TURN = 8

ORCHESTRATION_TOOL_NAMES = frozenset({
    "skynet_list_chats",
    "skynet_read_chat",
    "skynet_open_chat",
    "skynet_create_chat",
    "skynet_send_message",
    "skynet_wait",
    "skynet_stop_chat",
})


def _schema(name: str, description: str, properties: dict, required=()) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(required),
                "additionalProperties": False,
            },
        },
    }


def _text(description: str, limit: int = 4096) -> dict:
    return {"type": "string", "description": description, "maxLength": limit}


ORCHESTRATION_TOOL_SCHEMAS = [
    _schema(
        "skynet_list_chats",
        "List Skynet conversations with their live state (running, waiting for "
        "the user, or idle), outcome, and parent conversation. Use this to find "
        "a conversation before reading or opening it.",
        {
            "query": _text("Case-insensitive title/id filter; optional.", 500),
            "status": {
                "type": "string",
                "enum": ["running", "waiting", "idle"],
                "description": "Only return conversations in this state.",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_LIST_LIMIT,
                "description": "Maximum conversations to return; defaults to 20.",
            },
        },
    ),
    _schema(
        "skynet_read_chat",
        "Read the current state and recent transcript of one Skynet "
        "conversation. Prefer this over guessing what a child conversation "
        "produced. The result includes the latest reply and a bounded tail.",
        {
            "chat_id": _text("Conversation ID.", 200),
            "tail": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_READ_TAIL,
                "description": "Messages to return from the end; defaults to 20.",
            },
        },
        ["chat_id"],
    ),
    _schema(
        "skynet_open_chat",
        "Open a conversation in the Skynet window, exactly like selecting it in "
        "history. The user sees its transcript and live activity.",
        {"chat_id": _text("Conversation ID to open.", 200)},
        ["chat_id"],
    ),
    _schema(
        "skynet_create_chat",
        "Create a new conversation and optionally prompt it immediately. The "
        "new chat appears in Skynet's sidebar and inherits this conversation's "
        "model and project unless overridden. With prompt set, use skynet_wait "
        "before relying on its response.",
        {
            "title": _text("Optional conversation title.", 200),
            "project": _text("Optional project root for the new conversation.", 4096),
            "prompt": _text("Optional first prompt to send immediately.", 65536),
            "open": {
                "type": "boolean",
                "description": "Show the new conversation in the window; defaults to false.",
            },
        },
    ),
    _schema(
        "skynet_send_message",
        "Send a prompt to a conversation this orchestrating chat created. It "
        "uses the normal conversation queue/steering and approval flow. Use "
        "skynet_wait afterward to wait for the result.",
        {
            "chat_id": _text("Target conversation ID.", 200),
            "text": _text("Prompt text.", 65536),
            "delivery": {
                "type": "string",
                "enum": ["steer", "queue"],
                "description": "How to handle a running conversation; defaults to steer.",
            },
        },
        ["chat_id", "text"],
    ),
    _schema(
        "skynet_wait",
        "Wait until one or more conversations settle: finished, stopped, "
        "failed, or waiting for the user (approval or form). Returns each "
        "conversation's state, outcome, latest reply excerpt, and a timed_out "
        "flag. It does not poll the UI or block the window.",
        {
            "chat_ids": {
                "type": "array",
                "items": {"type": "string", "maxLength": 200},
                "minItems": 1,
                "maxItems": 20,
                "description": "Conversation IDs to wait for.",
            },
            "mode": {
                "type": "string",
                "enum": ["all", "any"],
                "description": "Wait for all listed chats or just the first settled one; defaults to all.",
            },
            "timeout_seconds": {
                "type": "integer",
                "minimum": 1,
                "maximum": 600,
                "description": "Maximum wait in seconds; defaults to 120.",
            },
        },
        ["chat_ids"],
    ),
    _schema(
        "skynet_stop_chat",
        "Stop the active response in a conversation created by this "
        "orchestrating chat.",
        {"chat_id": _text("Conversation ID to stop.", 200)},
        ["chat_id"],
    ),
]


def _clean_origin(origin: Mapping[str, Any] | None) -> dict[str, str]:
    if not isinstance(origin, Mapping):
        return {}
    cleaned = {}
    for key in ("chat_id", "request_id", "call_id"):
        value = origin.get(key)
        if isinstance(value, str) and value:
            cleaned[key] = value
    kind = origin.get("kind")
    if isinstance(kind, str) and kind:
        cleaned["kind"] = kind
    return cleaned


def _positive_int(value: Any, default: int, minimum: int = 1,
                  maximum: int | None = None) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    if number < minimum:
        return default
    if maximum is not None:
        number = min(number, maximum)
    return number


def _message_content(message: Mapping[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, list):
        return "".join(str(part) for part in content if isinstance(part, str))
    return content if isinstance(content, str) else ""


def _clip(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit].rstrip() + "\n[truncated]", True


def _pending_inbox_message(message: Mapping[str, Any]) -> bool:
    return (
        message.get("role") == "user"
        and message.get("inbox_status") in ("submitting", "waiting")
    )


class Stage:
    """Apply UI-equivalent conversation commands and read canonical state.

    All methods are expected to run on the application's GUI thread. Worker
    threads reach them through :class:`skynet.chat.orchestration_bridge`.
    """

    def __init__(
        self,
        *,
        chats,
        conversations,
        requests,
        queue,
        submit_prompt: Callable[..., bool],
        stop_chat: Callable[[str], bool],
        open_chat: Callable[[str], bool],
        defaults: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None = None,
        on_chat_created: Callable[[dict], None] | None = None,
        save: Callable[[], None] | None = None,
        policy: Callable[[], Mapping[str, Any]] | None = None,
        connections=(),
        clock: Callable[[], float] = time.time,
    ):
        self.chats = chats
        self.conversations = conversations
        self.requests = requests
        self.queue = queue
        self._submit_prompt = submit_prompt
        self._stop_chat = stop_chat
        self._open_chat = open_chat
        self._defaults = defaults
        self._on_chat_created = on_chat_created
        self._save = save
        self._policy = policy
        self.connections = connections if connections is not None else ()
        self._clock = clock

    # -- reads -----------------------------------------------------------

    def list_chats(self, query: str = "", status: str = "",
                   limit: int = 20) -> dict[str, Any]:
        limit = _positive_int(limit, 20, 1, MAX_LIST_LIMIT)
        status = str(status or "").strip().lower()
        if status not in ("", "running", "waiting", "idle"):
            raise ValueError("status must be running, waiting, or idle.")
        needle = str(query or "").strip().casefold()
        rows = []
        for chat in list(self.conversations.all()):
            if not isinstance(chat, dict):
                continue
            chat_id = str(chat.get("id") or "")
            title = str(chat.get("title") or "New chat")
            if needle and needle not in title.casefold() and needle not in chat_id.casefold():
                continue
            state, needs = self._live_state(chat_id)
            outcome = ""
            error = ""
            messages = chat.get("messages")
            if isinstance(messages, list) and getattr(messages, "loaded", True):
                result = self._status_result(chat)
                state, needs = result["state"], result["needs"]
                outcome, error = result["outcome"], result["error"]
            if status and state != status:
                continue
            rows.append((self._updated(chat), chat_id, {
                "chat_id": chat_id,
                "title": title,
                "state": state,
                "outcome": outcome,
                "error": error,
                "needs": needs,
                "parent_chat_id": str(chat.get("parent_chat_id") or ""),
                "depth": _positive_int(chat.get("orchestration_depth"), 0, 0),
                "updated": self._updated(chat),
            }))
        rows.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return {"chats": [row for _, _, row in rows[:limit]]}

    def read_chat(self, chat_id: str, tail: int = 20) -> dict[str, Any]:
        chat = self._require_chat(chat_id)
        tail = _positive_int(tail, 20, 1, MAX_READ_TAIL)
        result = self._status_result(chat)
        result["parent_chat_id"] = str(chat.get("parent_chat_id") or "")
        result["depth"] = _positive_int(chat.get("orchestration_depth"), 0, 0)
        messages = self._messages(chat)
        selected = messages[-tail:] if tail else []
        rendered = []
        for message in selected:
            if not isinstance(message, Mapping):
                continue
            content, truncated = _clip(_message_content(message), MAX_MESSAGE_CHARS)
            item: dict[str, Any] = {
                "role": str(message.get("role") or ""),
                "content": content,
            }
            if truncated:
                item["truncated"] = True
            created = message.get("created")
            if isinstance(created, (int, float)) and not isinstance(created, bool):
                item["created"] = created
            for key in ("status", "error"):
                value = message.get(key)
                if isinstance(value, str) and value:
                    item[key] = value
            origin = message.get("origin")
            if isinstance(origin, Mapping) and origin:
                item["origin"] = {key: str(value) for key, value in origin.items()
                                  if isinstance(value, str)}
            tools = [str(event.get("name")) for event in message.get("tool_events") or []
                     if isinstance(event, Mapping) and event.get("name")]
            if tools:
                item["tools"] = tools[:20]
            rendered.append(item)
        result["messages"] = rendered
        return result

    def statuses(self, chat_ids) -> dict[str, Any]:
        ids = chat_ids if isinstance(chat_ids, (list, tuple)) else [chat_ids]
        results = []
        seen = set()
        for raw in ids:
            chat_id = str(raw or "")
            if not chat_id or chat_id in seen:
                continue
            seen.add(chat_id)
            chat = self._chat_by_id(chat_id)
            if chat is None:
                results.append({
                    "chat_id": chat_id,
                    "title": "",
                    "state": "unknown",
                    "settled": True,
                    "outcome": "unknown",
                    "reply": "",
                    "error": "Chat not found.",
                    "needs": None,
                })
            else:
                results.append(self._status_result(chat))
        return {"results": results}

    # -- commands --------------------------------------------------------

    def open_chat(self, chat_id: str) -> dict[str, Any]:
        chat = self._require_chat(chat_id)
        opened = True
        if callable(self._open_chat):
            value = self._open_chat(chat["id"])
            opened = True if value is None else bool(value)
        return {"chat_id": chat["id"], "title": str(chat.get("title") or "New chat"),
                "opened": opened}

    def create_chat(self, *, title: str = "", project: str = "", prompt: str = "",
                    open: bool = False, connection_id: str = "", model: str = "",
                    origin: Mapping[str, Any] | None = None) -> dict[str, Any]:
        origin = _clean_origin(origin)
        parent = None
        parent_id = origin.get("chat_id")
        if parent_id:
            parent = self._chat_by_id(parent_id)
            if parent is None:
                raise ValueError("The parent conversation no longer exists.")
        depth = 0
        fields: dict[str, Any] = {}
        if parent is not None:
            depth = _positive_int(parent.get("orchestration_depth"), 0, 0) + 1
            if depth > self._max_depth():
                raise PermissionError(
                    "Orchestration depth limit reached; continue in an existing conversation.")
            if self._children_in_turn(origin) >= self._max_children():
                raise PermissionError(
                    "Too many child conversations created in this turn.")
            fields.update({
                "parent_chat_id": parent["id"],
                "parent_call_id": str(origin.get("call_id") or ""),
                "parent_request_id": str(origin.get("request_id") or ""),
                "orchestration_depth": depth,
            })
        defaults = {}
        if callable(self._defaults):
            value = self._defaults(origin)
            if isinstance(value, Mapping):
                defaults = dict(value)
        profile_id = str(connection_id or defaults.get("connection_id") or "")
        profile_name = str(defaults.get("connection_name") or "")
        if self.connections:
            profile = next((item for item in self.connections
                            if isinstance(item, Mapping)
                            and str(item.get("id") or "") == profile_id), None)
            if profile is not None:
                profile_name = str(profile.get("name") or profile_name)
            elif connection_id:
                raise ValueError("Unknown connection_id.")
        chosen_model = str(model or "")
        if not chosen_model and profile_id == str(defaults.get("connection_id") or ""):
            chosen_model = str(defaults.get("model") or "")
        if not chosen_model and self.connections:
            profile = next((item for item in self.connections
                            if isinstance(item, Mapping)
                            and str(item.get("id") or "") == profile_id), None)
            if profile is not None:
                chosen_model = str(profile.get("selected_model")
                                   or profile.get("default_model") or "")
        if prompt and (not profile_id or not chosen_model):
            raise ValueError("Choose a model and connection before prompting a new conversation.")
        root = str(project or defaults.get("project_root") or "")
        if root:
            try:
                root = str(Path(root).expanduser().resolve())
            except (OSError, ValueError):
                root = str(project or defaults.get("project_root") or "")
        now = self._clock()
        fields.update({
            "title": (str(title).strip()[:200] if str(title or "").strip()
                      else "New chat"),
            "messages": [],
            "created": now,
            "updated": now,
            "last_user_submission": now,
            "favorite": False,
            "archived": False,
            "project_root": root,
            "connection_id": profile_id,
            "connection_name": profile_name,
            "model": chosen_model,
        })
        chat = self.conversations.create(**fields)
        if callable(self._on_chat_created):
            self._on_chat_created(chat)
        if callable(self._save):
            self._save()
        if open:
            self.open_chat(chat["id"])
        prompted = False
        if str(prompt or "").strip():
            self.send_message(chat["id"], prompt, origin=origin)
            prompted = True
        current = self._chat_by_id(chat["id"]) or chat
        result = self._status_result(current)
        result["prompted"] = prompted
        return result

    def send_message(self, chat_id: str, text: str, *, files=None,
                     delivery: str = "steer",
                     origin: Mapping[str, Any] | None = None) -> dict[str, Any]:
        text = str(text or "").strip()
        if not text:
            raise ValueError("Message text cannot be empty.")
        delivery = str(delivery or "steer").strip().lower()
        if delivery not in ("steer", "queue"):
            raise ValueError("delivery must be steer or queue.")
        origin = _clean_origin(origin)
        chat = self._require_chat(chat_id)
        self._require_owned(chat, origin)
        accepted = self._submit_prompt(
            chat["id"], text, list(files or []), origin or None, delivery)
        if not accepted:
            raise RuntimeError(
                "The prompt was not accepted. Check that a model and connection are available.")
        current = self._chat_by_id(chat["id"]) or chat
        return self._status_result(current)

    def stop_chat(self, chat_id: str, *,
                  origin: Mapping[str, Any] | None = None) -> dict[str, Any]:
        chat = self._require_chat(chat_id)
        self._require_owned(chat, _clean_origin(origin))
        stopped = bool(self._stop_chat(chat["id"])) if callable(self._stop_chat) else False
        return {"chat_id": chat["id"], "stopped": stopped}

    # -- internals -------------------------------------------------------

    def _chat_by_id(self, chat_id: str) -> dict | None:
        finder = getattr(self.conversations, "find", None)
        if callable(finder):
            chat = finder(chat_id)
            if isinstance(chat, dict):
                return chat
        return next((item for item in self.conversations.all()
                     if isinstance(item, dict) and str(item.get("id")) == str(chat_id)),
                    None)

    def _require_chat(self, chat_id: str) -> dict:
        chat = self._chat_by_id(str(chat_id or ""))
        if chat is None:
            raise ValueError(f"Conversation not found: {chat_id}")
        return chat

    @staticmethod
    def _messages(chat: Mapping[str, Any]) -> list:
        try:
            messages = chat.get("messages")
            if isinstance(messages, list):
                return list(messages)
        except Exception:  # noqa: BLE001 - corrupt/paged payloads degrade to empty
            return []
        return []

    def _updated(self, chat: Mapping[str, Any]) -> float:
        value = chat.get("updated")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        created = chat.get("created")
        if isinstance(created, (int, float)) and not isinstance(created, bool):
            return float(created)
        return 0.0

    def _active_requests(self, chat_id: str) -> list[tuple[str, Mapping]]:
        try:
            items = self.requests.items()
        except AttributeError:
            items = ()
        active = []
        for request_id, request in items:
            if not isinstance(request, Mapping):
                continue
            if str(request.get("chat_id") or "") == str(chat_id):
                active.append((str(request_id), request))
        return active

    def _live_state(self, chat_id: str) -> tuple[str, str | None]:
        active = self._active_requests(chat_id)
        if active:
            needs = None
            for _request_id, request in active:
                if request.get("forms"):
                    needs = "form"
                    break
                if request.get("awaiting_approval"):
                    needs = "approval"
            return ("waiting", needs) if needs else ("running", None)
        has = getattr(self.queue, "has", None) if self.queue is not None else None
        if callable(has) and has(chat_id):
            return ("running", None)
        return ("idle", None)

    def _status_result(self, chat: Mapping[str, Any]) -> dict[str, Any]:
        chat_id = str(chat.get("id") or "")
        title = str(chat.get("title") or "New chat")
        state, needs = self._live_state(chat_id)
        base = {
            "chat_id": chat_id,
            "title": title,
            "state": state,
            "settled": state != "running",
            "outcome": "",
            "reply": "",
            "error": "",
            "needs": needs,
        }
        if state != "idle":
            return base
        messages = self._messages(chat)
        for message in reversed(messages):
            if not isinstance(message, Mapping):
                continue
            if _pending_inbox_message(message):
                base.update({"state": "running", "settled": False})
                return base
            if message.get("role") == "user":
                if message.get("inbox_status") == "cancelled":
                    continue
                break
        last_assistant = self._last_assistant(messages)
        if last_assistant is None:
            base["outcome"] = "idle"
            return base
        outcome = "completed"
        error = ""
        status = last_assistant.get("status")
        if last_assistant.get("error") or status == "failed":
            outcome = "failed"
            error = str(last_assistant.get("error") or "")
        elif status == "stopped":
            outcome = "stopped"
        elif status == "disconnected":
            outcome = "disconnected"
        elif status == "empty":
            outcome = "empty"
        reply, _ = _clip(_message_content(last_assistant).strip(), MAX_REPLY_CHARS)
        base.update({"outcome": outcome, "reply": reply, "error": error})
        return base

    @staticmethod
    def _last_assistant(messages: list) -> Mapping[str, Any] | None:
        for message in reversed(messages):
            if not isinstance(message, Mapping):
                continue
            role = message.get("role")
            if role == "assistant":
                return message
            if role == "user":
                if (message.get("inbox_delivery") == "queue"
                        and message.get("inbox_status") in
                        ("submitting", "waiting", "cancelled")):
                    continue
                return None
        return None

    def _max_depth(self) -> int:
        policy = self._policy() if callable(self._policy) else {}
        if not isinstance(policy, Mapping):
            policy = {}
        return _positive_int(policy.get("max_orchestration_depth"),
                             DEFAULT_MAX_DEPTH, 0, 8)

    def _max_children(self) -> int:
        policy = self._policy() if callable(self._policy) else {}
        if not isinstance(policy, Mapping):
            policy = {}
        return _positive_int(policy.get("max_children_per_turn"),
                             DEFAULT_MAX_CHILDREN_PER_TURN, 1, 32)

    def _children_in_turn(self, origin: Mapping[str, str]) -> int:
        parent_id = origin.get("chat_id")
        request_id = origin.get("request_id")
        if not parent_id or not request_id:
            return 0
        count = 0
        for chat in self.conversations.all():
            if not isinstance(chat, Mapping):
                continue
            if (str(chat.get("parent_chat_id") or "") == parent_id
                    and str(chat.get("parent_request_id") or "") == request_id):
                count += 1
        return count

    def _is_descendant(self, chat: Mapping[str, Any], ancestor_id: str) -> bool:
        current_id = str(chat.get("parent_chat_id") or "")
        seen = set()
        while current_id:
            if current_id == ancestor_id:
                return True
            if current_id in seen:
                return False
            seen.add(current_id)
            parent = self._chat_by_id(current_id)
            if parent is None:
                return False
            current_id = str(parent.get("parent_chat_id") or "")
        return False

    def _require_owned(self, chat: Mapping[str, Any], origin: Mapping[str, str]) -> None:
        owner_id = origin.get("chat_id")
        if not owner_id:
            return
        if str(chat.get("id") or "") == owner_id:
            raise PermissionError(
                "An orchestrating conversation cannot prompt itself; create or use a child chat.")
        if not self._is_descendant(chat, owner_id):
            raise PermissionError(
                "Only conversations created under this chat can be changed.")

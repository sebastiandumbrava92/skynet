"""Skynet conversation orchestration: direct Python control and state facade.

The stage is deliberately a thin layer over the same conversation operations
the chat UI uses. It reads canonical conversation/request state and issues
commands through callbacks provided by the composition root, so externally
controlled work appears and streams in Skynet exactly like manual work.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

MAX_LIST_LIMIT = 50
MAX_READ_TAIL = 100
MAX_REPLY_CHARS = 4000
MAX_MESSAGE_CHARS = 12000
DEFAULT_MAX_DEPTH = 2
DEFAULT_MAX_CHILDREN_PER_TURN = 8


class OrchestrationError(Exception):
    """Base error for orchestration calls with a stable machine code."""

    code = "orchestration_error"

    def __init__(self, message: str = "", *, code: str | None = None):
        super().__init__(message)
        if code is not None:
            self.code = code


class ChatNotFoundError(OrchestrationError, ValueError):
    code = "not_found"


class ChatNotOwnedError(OrchestrationError, PermissionError):
    code = "not_owned"


class SelfPromptError(OrchestrationError, PermissionError):
    code = "self_prompt"


class DepthLimitError(OrchestrationError, PermissionError):
    code = "depth_limit"


class ChildLimitError(OrchestrationError, PermissionError):
    code = "child_limit"


class ModelRequiredError(OrchestrationError, ValueError):
    code = "model_required"


class InvalidArgumentError(OrchestrationError, ValueError):
    code = "invalid_argument"


class PromptRejectedError(OrchestrationError, RuntimeError):
    code = "not_accepted"


class WaitCancelledError(OrchestrationError, InterruptedError):
    code = "cancelled"


class ChatBusyError(OrchestrationError, RuntimeError):
    code = "busy"


class FeatureUnavailableError(OrchestrationError, RuntimeError):
    code = "unavailable"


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


def _has_pending_inbox(messages: list) -> bool:
    for message in reversed(messages):
        if not isinstance(message, Mapping):
            continue
        if _pending_inbox_message(message):
            return True
        if message.get("role") == "user":
            if message.get("inbox_status") == "cancelled":
                continue
            break
    return False


def _revision(chat: Mapping[str, Any], messages: list, phase: str) -> str:
    updated = chat.get("updated")
    if isinstance(updated, (int, float)) and not isinstance(updated, bool):
        stamp = int(float(updated) * 1000)
    else:
        stamp = 0
    return f"{len(messages)}:{stamp}:{phase}"


def _revision_position(value: Any) -> int:
    head = str(value or "").split(":", 1)[0]
    try:
        return max(0, int(head))
    except (TypeError, ValueError):
        return 0


def _normalize_files(files) -> list[str]:
    if files is None:
        return []
    if isinstance(files, str):
        raw = [files]
    elif isinstance(files, (list, tuple)):
        raw = list(files)
    else:
        raise InvalidArgumentError("files must be a list of paths.")
    normalized: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise InvalidArgumentError("files must contain only paths.")
        value = item.strip()
        if not value:
            raise InvalidArgumentError("files cannot contain empty paths.")
        if len(value) > 4096:
            raise InvalidArgumentError("A file path is too long.")
        if value not in normalized:
            normalized.append(value)
    if len(normalized) > 20:
        raise InvalidArgumentError("files cannot contain more than 20 paths.")
    return normalized


def _plain(value: Any) -> Any:
    try:
        return deepcopy(value)
    except Exception:  # noqa: BLE001 - detached fallback for unusual payloads
        return {}


def _public_form(form: Mapping[str, Any]) -> dict[str, Any]:
    return {
        str(key): _plain(value)
        for key, value in form.items()
        if not str(key).startswith("_")
    }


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
        set_model: Callable[[str, str, str], bool] | None = None,
        set_project: Callable[[str, str], bool] | None = None,
        rename_chat: Callable[[str, str], bool] | None = None,
        delete_chat: Callable[[str], bool] | None = None,
        on_chat_updated: Callable[[str], None] | None = None,
        compact_chat: Callable[[str], bool] | None = None,
        resolve_approval: Callable[[str, str, bool, bool], bool] | None = None,
        resolve_form: Callable[[str, str, Any, bool], bool] | None = None,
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
        self._set_model = set_model
        self._set_project = set_project
        self._rename_chat = rename_chat
        self._delete_chat = delete_chat
        self._on_chat_updated = on_chat_updated
        self._compact_chat = compact_chat
        self._resolve_approval = resolve_approval
        self._resolve_form = resolve_form
        self.connections = connections if connections is not None else ()
        self._clock = clock

    # -- reads -----------------------------------------------------------

    def list_chats(self, query: str = "", status: str = "",
                   limit: int = 20, *,
                   label: str = "",
                   parent_chat_id: str = "",
                   root_chat_id: str = "",
                   offset: int = 0,
                   favorite: bool | None = None,
                   archived: bool | None = None,
                   project_root: str = "",
                   model: str = "",
                   connection_id: str = "",
                   idempotency_key: str = "") -> dict[str, Any]:
        limit = _positive_int(limit, 20, 1, MAX_LIST_LIMIT)
        offset = _positive_int(offset, 0, 0)
        status = str(status or "").strip().lower()
        if status not in ("", "running", "waiting", "idle"):
            raise InvalidArgumentError("status must be running, waiting, or idle.")
        if favorite is not None and not isinstance(favorite, bool):
            raise InvalidArgumentError("favorite must be a boolean or null.")
        if archived is not None and not isinstance(archived, bool):
            raise InvalidArgumentError("archived must be a boolean or null.")
        needle = str(query or "").strip().casefold()
        wanted_label = str(label or "").strip().casefold()
        wanted_parent = str(parent_chat_id or "").strip()
        root_filter = str(root_chat_id or "").strip()
        wanted_project = str(project_root or "").strip()
        wanted_model = str(model or "").strip()
        wanted_connection = str(connection_id or "").strip()
        wanted_key = str(idempotency_key or "").strip()
        rows = []
        for chat in list(self.conversations.all()):
            if not isinstance(chat, dict):
                continue
            chat_id = str(chat.get("id") or "")
            title = str(chat.get("title") or "New chat")
            row_label = str(chat.get("orchestration_label") or "")
            parent_id = str(chat.get("parent_chat_id") or "")
            details = self._chat_details(chat)
            if wanted_parent and parent_id != wanted_parent:
                continue
            if root_filter and chat_id != root_filter and not self._is_descendant(chat, root_filter):
                continue
            if wanted_label and wanted_label not in row_label.casefold():
                continue
            if favorite is not None and details["favorite"] != favorite:
                continue
            if archived is not None and details["archived"] != archived:
                continue
            if wanted_project and details["project_root"] != wanted_project:
                continue
            if wanted_model and details["model"] != wanted_model:
                continue
            if wanted_connection and details["connection_id"] != wanted_connection:
                continue
            if wanted_key and details["idempotency_key"] != wanted_key:
                continue
            if (needle and needle not in title.casefold()
                    and needle not in chat_id.casefold()
                    and needle not in row_label.casefold()):
                continue
            state, needs = self._live_state(chat_id)
            outcome = ""
            error = ""
            phase = ""
            terminal = None
            blocked = None
            waiting_for = needs
            revision = ""
            messages = chat.get("messages")
            if isinstance(messages, list) and getattr(messages, "loaded", True):
                result = self._status_result(chat)
                state, needs = result["state"], result["needs"]
                outcome, error = result["outcome"], result["error"]
                phase = result["phase"]
                terminal = result["terminal"]
                blocked = result["blocked"]
                waiting_for = result["waiting_for"]
                revision = result["revision"]
            if status and state != status:
                continue
            if not phase:
                phase = ("terminal" if state == "idle" else
                         "blocked" if state == "waiting" else "running")
                terminal = state == "idle"
                blocked = state == "waiting"
            rows.append((self._updated(chat), chat_id, {
                "chat_id": chat_id,
                "title": title,
                "exists": True,
                "state": state,
                "phase": phase,
                "terminal": terminal,
                "blocked": blocked,
                "waiting_for": waiting_for,
                "revision": revision,
                "outcome": outcome,
                "error": error,
                "needs": needs,
                "label": row_label,
                "parent_chat_id": parent_id,
                "depth": _positive_int(chat.get("orchestration_depth"), 0, 0),
                **details,
            }))
        rows.sort(key=lambda item: (item[0], item[1]), reverse=True)
        total = len(rows)
        page = [row for _, _, row in rows[offset:offset + limit]]
        return {
            "chats": page,
            "total": total,
            "offset": offset,
            "limit": limit,
            "has_more": offset + len(page) < total,
        }

    def read_chat(self, chat_id: str, tail: int = 20,
                  after_revision: str = "") -> dict[str, Any]:
        chat = self._require_chat(chat_id)
        tail = _positive_int(tail, 20, 1, MAX_READ_TAIL)
        result = self._status_result(chat)
        result["parent_chat_id"] = str(chat.get("parent_chat_id") or "")
        result["depth"] = _positive_int(chat.get("orchestration_depth"), 0, 0)
        result["label"] = str(chat.get("orchestration_label") or "")
        messages = self._messages(chat)
        total = len(messages)
        if str(after_revision or "").strip():
            start = min(_revision_position(after_revision), total)
            # Return the earliest unread window so a caller that lags behind
            # tail can keep advancing without silently skipping messages.
            selected = messages[start:start + tail] if tail else messages[start:]
            first_index = start
            end_index = start + len(selected)
        else:
            selected = messages[-tail:] if tail else []
            first_index = max(0, total - len(selected))
            end_index = total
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
        result["first_index"] = first_index
        result["has_more"] = end_index < total
        if end_index < total:
            revision = str(result.get("revision") or "")
            suffix = revision.split(":", 1)[1] if ":" in revision else ""
            result["next_revision"] = (
                f"{end_index}:{suffix}" if suffix else str(end_index))
        else:
            result["next_revision"] = result["revision"]
        result["total_messages"] = total
        return result

    def result_chat(self, chat_id: str) -> dict[str, Any]:
        chat = self._require_chat(chat_id)
        result = self._status_result(chat)
        result["parent_chat_id"] = str(chat.get("parent_chat_id") or "")
        result["depth"] = _positive_int(chat.get("orchestration_depth"), 0, 0)
        result["label"] = str(chat.get("orchestration_label") or "")
        messages = self._messages(chat)
        from skynet.chat.inspection import (
            activity_summary,
            build_activity,
            is_changed_file,
        )

        turns = build_activity(chat)
        summary = activity_summary(turns)
        entries = [entry for turn in turns for entry in turn.entries]
        changed_files: list[str] = []
        seen_paths: set[str] = set()
        for entry in entries:
            if not is_changed_file(entry):
                continue
            path = str(entry.target or "").strip()
            if path and path not in seen_paths:
                seen_paths.add(path)
                changed_files.append(path)
        commands = []
        for entry in entries:
            if entry.category != "command":
                continue
            metadata = entry.metadata if isinstance(entry.metadata, Mapping) else {}
            command: dict[str, Any] = {
                "command": entry.target,
                "state": entry.state,
            }
            if isinstance(metadata.get("exit_code"), int):
                command["exit_code"] = metadata["exit_code"]
            if entry.error:
                command["error"] = entry.error[:400]
            commands.append(command)
        last_assistant = self._last_assistant(messages)
        metrics = (last_assistant.get("metrics")
                   if isinstance(last_assistant, Mapping) else None)
        result.update({
            "summary": {
                "turns": summary.turns,
                "tool_calls": summary.tool_calls,
                "commands": summary.commands,
                "commands_failed": summary.commands_failed,
                "reads": summary.reads,
                "unique_reads": summary.unique_reads,
                "changed_files": summary.changed_files,
                "additions": summary.additions,
                "deletions": summary.deletions,
                "errors": summary.errors,
                "attention": summary.attention,
                "elapsed": summary.elapsed,
            },
            "changed_files": changed_files[:100],
            "commands": commands[-50:],
            "metrics": dict(metrics) if isinstance(metrics, Mapping) else {},
        })
        return result

    def tree(self, chat_id: str) -> dict[str, Any]:
        root = self._require_chat(chat_id)
        rows = []
        for chat in list(self.conversations.all()):
            if not isinstance(chat, dict):
                continue
            current_id = str(chat.get("id") or "")
            if not current_id:
                continue
            if current_id != root["id"] and not self._is_descendant(chat, root["id"]):
                continue
            row = self._status_result(chat)
            row.update({
                "label": str(chat.get("orchestration_label") or ""),
                "parent_chat_id": str(chat.get("parent_chat_id") or ""),
                "depth": _positive_int(chat.get("orchestration_depth"), 0, 0),
                "created": self._created(chat),
            })
            rows.append(row)
        rows.sort(key=lambda row: (row["depth"], row.get("created") or 0.0, row["chat_id"]))
        return {"root_chat_id": root["id"], "chats": rows}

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
                    "exists": False,
                    "state": "unknown",
                    "phase": "unknown",
                    "terminal": True,
                    "blocked": False,
                    "waiting_for": None,
                    "revision": "",
                    "settled": True,
                    "outcome": "unknown",
                    "reply": "",
                    "error": "Chat not found.",
                    "needs": None,
                    "label": "",
                    "parent_chat_id": "",
                    "depth": 0,
                    "model": "",
                    "connection_id": "",
                    "connection_name": "",
                    "project_root": "",
                    "favorite": False,
                    "archived": False,
                    "idempotency_key": "",
                    "created": 0.0,
                    "updated": 0.0,
                    "pending_approvals": [],
                    "pending_forms": [],
                    "queued_messages": [],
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

    def create_chat(self, *, title: str = "", project: str = "", prompt: str = "",  # noqa: C901
                    open: bool = False, connection_id: str = "", model: str = "",
                    label: str = "", idempotency_key: str = "",
                    origin: Mapping[str, Any] | None = None,
                    files=None, parent_chat_id: str = "") -> dict[str, Any]:
        origin = _clean_origin(origin)
        if parent_chat_id:
            requested_parent = str(parent_chat_id)
            owner_id = origin.get("chat_id")
            if owner_id and requested_parent != owner_id:
                requested = self._chat_by_id(requested_parent)
                if (requested is not None
                        and not self._is_descendant(requested, owner_id)):
                    raise ChatNotOwnedError(
                        "The parent conversation is outside the caller's ownership scope.")
            origin["chat_id"] = requested_parent
        normalized_files = _normalize_files(files)
        if normalized_files and not str(prompt or "").strip():
            raise InvalidArgumentError("files require a prompt.")
        parent = None
        parent_id = origin.get("chat_id")
        if parent_id:
            parent = self._chat_by_id(parent_id)
            if parent is None:
                raise ChatNotFoundError("The parent conversation no longer exists.")
        label_text = str(label or "").strip()[:80]
        key = str(idempotency_key or "").strip()[:200]
        if key:
            expected_parent = parent["id"] if parent is not None else ""
            existing = next(
                (item for item in self.conversations.all()
                 if isinstance(item, Mapping)
                 and str(item.get("orchestration_idempotency_key") or "") == key
                 and str(item.get("parent_chat_id") or "") == expected_parent),
                None,
            )
            if existing is not None:
                result = self._status_result(existing)
                result["prompted"] = any(
                    isinstance(message, Mapping) and message.get("role") == "user"
                    for message in self._messages(existing))
                result["deduplicated"] = True
                return result
        depth = 0
        fields: dict[str, Any] = {}
        if parent is not None:
            depth = _positive_int(parent.get("orchestration_depth"), 0, 0) + 1
            if depth > self._max_depth():
                raise DepthLimitError(
                    "Orchestration depth limit reached; continue in an existing conversation.")
            if self._children_in_turn(origin) >= self._max_children():
                raise ChildLimitError(
                    "Too many child conversations created in this turn.")
            fields.update({
                "parent_chat_id": parent["id"],
                "parent_call_id": str(origin.get("call_id") or ""),
                "parent_request_id": str(origin.get("request_id") or ""),
                "orchestration_depth": depth,
            })
        if label_text:
            fields["orchestration_label"] = label_text
        if key:
            fields["orchestration_idempotency_key"] = key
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
                raise InvalidArgumentError("Unknown connection_id.")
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
            raise ModelRequiredError(
                "Choose a model and connection before prompting a new conversation.")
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
            self.send_message(
                chat["id"], prompt, files=normalized_files, origin=origin)
            prompted = True
        current = self._chat_by_id(chat["id"]) or chat
        result = self._status_result(current)
        result["prompted"] = prompted
        result["deduplicated"] = False
        return result

    def send_message(self, chat_id: str, text: str, *, files=None,
                     delivery: str = "steer",
                     origin: Mapping[str, Any] | None = None) -> dict[str, Any]:
        text = str(text or "").strip()
        if not text:
            raise InvalidArgumentError("Message text cannot be empty.")
        delivery = str(delivery or "steer").strip().lower()
        if delivery not in ("steer", "queue"):
            raise InvalidArgumentError("delivery must be steer or queue.")
        origin = _clean_origin(origin)
        chat = self._require_chat(chat_id)
        self._require_owned(chat, origin)
        accepted = self._submit_prompt(
            chat["id"], text, _normalize_files(files), origin or None, delivery)
        if not accepted:
            raise PromptRejectedError(
                "The prompt was not accepted. Check that a model and connection are available.")
        current = self._chat_by_id(chat["id"]) or chat
        result = self._status_result(current)
        result["accepted"] = True
        result["delivery"] = delivery
        return result

    def stop_chat(self, chat_id: str, *,
                  origin: Mapping[str, Any] | None = None) -> dict[str, Any]:
        chat = self._require_chat(chat_id)
        self._require_owned(chat, _clean_origin(origin))
        stopped = bool(self._stop_chat(chat["id"])) if callable(self._stop_chat) else False
        return {"chat_id": chat["id"], "stopped": stopped}

    def get_defaults(self) -> dict[str, Any]:
        values: Mapping[str, Any] = {}
        if callable(self._defaults):
            value = self._defaults({})
            if isinstance(value, Mapping):
                values = value
        return {
            key: str(values.get(key) or "")
            for key in ("connection_id", "connection_name", "model", "project_root")
        }

    def list_connections(self) -> dict[str, Any]:
        rows = []
        for profile in self.connections or ():
            if not isinstance(profile, Mapping):
                continue
            rows.append({
                "connection_id": str(profile.get("id") or ""),
                "name": str(profile.get("name") or ""),
                "provider": str(profile.get("provider") or ""),
                "location": str(profile.get("location") or ""),
                "url": str(profile.get("url") or ""),
                "models": [
                    str(model) for model in profile.get("models") or []
                    if isinstance(model, str)
                ],
                "selected_model": str(profile.get("selected_model") or ""),
                "default_model": str(profile.get("default_model") or ""),
                "context_length": profile.get("context_length"),
            })
        return {"connections": rows, "defaults": self.get_defaults()}

    def list_models(self, connection_id: str = "",
                    include_metadata: bool = False) -> dict[str, Any]:
        connection_id = str(connection_id or "").strip()
        if connection_id:
            profile = next((
                item for item in self.connections or ()
                if isinstance(item, Mapping)
                and str(item.get("id") or "") == connection_id), None)
            if profile is None:
                raise InvalidArgumentError("Unknown connection_id.")
            payload: dict[str, Any] = {
                "connection_id": connection_id,
                "models": [
                    str(model) for model in profile.get("models") or []
                    if isinstance(model, str)
                ],
                "selected_model": str(profile.get("selected_model") or ""),
                "default_model": str(profile.get("default_model") or ""),
            }
            if include_metadata:
                payload["model_metadata"] = _plain(
                    profile.get("model_metadata") or {})
            return payload
        return {"connections": [
            {
                "connection_id": str(profile.get("id") or ""),
                "name": str(profile.get("name") or ""),
                "provider": str(profile.get("provider") or ""),
                "models": [
                    str(model) for model in profile.get("models") or []
                    if isinstance(model, str)
                ],
            }
            for profile in self.connections or ()
            if isinstance(profile, Mapping)
        ]}

    def rename_chat(self, chat_id: str, title: str) -> dict[str, Any]:
        title_text = str(title or "").strip()
        if not title_text:
            raise InvalidArgumentError("title cannot be empty.")
        if len(title_text) > 200:
            raise InvalidArgumentError("title cannot exceed 200 characters.")
        chat = self._require_chat(chat_id)
        if callable(self._rename_chat):
            changed = bool(self._rename_chat(chat["id"], title_text))
        else:
            changed = self.conversations.rename(chat["id"], title_text) is not None
            if changed:
                self._persist_update(chat["id"])
        if not changed:
            raise FeatureUnavailableError("Could not rename the conversation.")
        return self._status_result(self._require_chat(chat["id"]))

    def set_project(self, chat_id: str, project_root: str) -> dict[str, Any]:
        chat = self._require_chat(chat_id)
        root = str(project_root or "").strip()
        if root:
            try:
                root = str(Path(root).expanduser().resolve())
            except (OSError, ValueError) as exc:
                raise InvalidArgumentError("Invalid project root.") from exc
        if callable(self._set_project):
            changed = bool(self._set_project(chat["id"], root))
        else:
            changed = self.conversations.set_project(chat["id"], root) is not None
            if changed:
                self._persist_update(chat["id"])
        if not changed:
            raise FeatureUnavailableError("Could not update the project root.")
        return self._status_result(self._require_chat(chat["id"]))

    def set_model(self, chat_id: str, model: str,
                  connection_id: str = "") -> dict[str, Any]:
        model_text = str(model or "").strip()
        if not model_text:
            raise ModelRequiredError("model is required.")
        chat = self._require_chat(chat_id)
        connection = str(connection_id or chat.get("connection_id") or "").strip()
        if not connection:
            raise ModelRequiredError("connection_id is required.")
        profile_name = str(chat.get("connection_name") or "")
        if self.connections:
            profile = next((
                item for item in self.connections
                if isinstance(item, Mapping)
                and str(item.get("id") or "") == connection), None)
            if profile is None:
                raise InvalidArgumentError("Unknown connection_id.")
            profile_name = str(profile.get("name") or profile_name)
        if callable(self._set_model):
            changed = bool(self._set_model(chat["id"], connection, model_text))
        else:
            changed = self.conversations.set_model(
                chat["id"], connection, model_text, profile_name) is not None
            if changed:
                self._persist_update(chat["id"])
        if not changed:
            raise FeatureUnavailableError("Could not update the model.")
        return self._status_result(self._require_chat(chat["id"]))

    def set_favorite(self, chat_id: str, favorite: bool = True) -> dict[str, Any]:
        if not isinstance(favorite, bool):
            raise InvalidArgumentError("favorite must be a boolean.")
        chat = self._require_chat(chat_id)
        self.conversations.update(chat["id"], favorite=favorite)
        self._persist_update(chat["id"])
        return self._status_result(self._require_chat(chat["id"]))

    def set_archived(self, chat_id: str, archived: bool = True) -> dict[str, Any]:
        if not isinstance(archived, bool):
            raise InvalidArgumentError("archived must be a boolean.")
        chat = self._require_chat(chat_id)
        self.conversations.update(chat["id"], archived=archived)
        self._persist_update(chat["id"])
        return self._status_result(self._require_chat(chat["id"]))

    def update_chat(self, chat_id: str, **fields: Any) -> dict[str, Any]:
        allowed = {
            "title", "project_root", "model", "connection_id",
            "favorite", "archived",
        }
        unknown = sorted(set(fields) - allowed)
        if unknown:
            raise InvalidArgumentError(
                "Unsupported chat fields: " + ", ".join(unknown))
        chat = self._require_chat(chat_id)
        if not fields:
            return self._status_result(chat)

        # Validate every requested field before mutating so a malformed field
        # cannot leave a partially updated chat behind.
        title_text: str | None = None
        if "title" in fields:
            title_text = str(fields["title"] or "").strip()
            if not title_text:
                raise InvalidArgumentError("title cannot be empty.")
            if len(title_text) > 200:
                raise InvalidArgumentError(
                    "title cannot exceed 200 characters.")
        root_text: str | None = None
        if "project_root" in fields:
            raw_root = fields["project_root"]
            root_text = str(raw_root or "").strip()
            if root_text:
                try:
                    root_text = str(Path(root_text).expanduser().resolve())
                except (OSError, ValueError) as exc:
                    raise InvalidArgumentError("Invalid project root.") from exc
        if "favorite" in fields and not isinstance(fields["favorite"], bool):
            raise InvalidArgumentError("favorite must be a boolean.")
        if "archived" in fields and not isinstance(fields["archived"], bool):
            raise InvalidArgumentError("archived must be a boolean.")
        model_text: str | None = None
        connection_text: str | None = None
        if "model" in fields or "connection_id" in fields:
            model_text = str(
                fields.get("model") or chat.get("model") or "").strip()
            if not model_text:
                raise ModelRequiredError("model is required.")
            connection_text = str(
                fields.get("connection_id")
                or chat.get("connection_id") or "").strip()
            if not connection_text:
                raise ModelRequiredError("connection_id is required.")
            if self.connections:
                profile = next((
                    item for item in self.connections
                    if isinstance(item, Mapping)
                    and str(item.get("id") or "") == connection_text), None)
                if profile is None:
                    raise InvalidArgumentError("Unknown connection_id.")

        result: dict[str, Any] | None = None
        if title_text is not None:
            result = self.rename_chat(chat_id, title_text)
        if root_text is not None:
            result = self.set_project(chat_id, root_text)
        if model_text is not None and connection_text is not None:
            result = self.set_model(chat_id, model_text, connection_text)
        if "favorite" in fields:
            result = self.set_favorite(chat_id, fields["favorite"])
        if "archived" in fields:
            result = self.set_archived(chat_id, fields["archived"])
        return result if result is not None else self._status_result(
            self._require_chat(chat_id))

    def delete_chat(self, chat_id: str) -> dict[str, Any]:
        chat = self._require_chat(chat_id)
        if self._active_requests(chat["id"]):
            raise ChatBusyError(
                "Wait for generation to finish before deleting a conversation.")
        if callable(self._delete_chat):
            deleted = bool(self._delete_chat(chat["id"]))
        else:
            deleted = self.conversations.delete(chat["id"]) is not None
            if deleted:
                self._persist_update(None)
        if callable(self._on_chat_updated):
            self._on_chat_updated(chat["id"])
        return {"chat_id": chat["id"], "deleted": deleted}

    def delete_chats(self, chat_ids) -> dict[str, Any]:
        if isinstance(chat_ids, str):
            raw = [chat_ids]
        elif isinstance(chat_ids, (list, tuple, set)):
            raw = list(chat_ids)
        else:
            raise InvalidArgumentError("chat_ids must be a list of IDs.")
        ids: list[str] = []
        for value in raw:
            chat_id = str(value or "")
            if chat_id and chat_id not in ids:
                ids.append(chat_id)
        if not ids:
            raise InvalidArgumentError("At least one chat_id is required.")
        for chat_id in ids:
            chat = self._require_chat(chat_id)
            if self._active_requests(chat["id"]):
                raise ChatBusyError(
                    "Wait for generation to finish before deleting a conversation.")
        deleted = []
        failed = []
        for chat_id in ids:
            try:
                if self.delete_chat(chat_id).get("deleted"):
                    deleted.append(chat_id)
                else:
                    failed.append({
                        "chat_id": chat_id,
                        "error": "Conversation was not deleted.",
                    })
            except Exception as exc:  # noqa: BLE001 - keep going for bulk delete
                failed.append({"chat_id": chat_id, "error": str(exc)})
        return {
            "deleted_chat_ids": deleted,
            "count": len(deleted),
            "failed": failed,
        }

    def compact_chat(self, chat_id: str) -> dict[str, Any]:
        chat = self._require_chat(chat_id)
        if not callable(self._compact_chat):
            raise FeatureUnavailableError("Compaction is not available.")
        started = bool(self._compact_chat(chat["id"]))
        if not started:
            raise PromptRejectedError(
                "Compaction was not started. Check the model, connection, and active work.")
        result = self._status_result(self._require_chat(chat["id"]))
        result["started"] = True
        return result

    def resolve_approval(self, chat_id: str, call_id: str = "",
                         allowed: bool = True, always: bool = False) -> dict[str, Any]:
        chat = self._require_chat(chat_id)
        approvals = self._pending_approvals(chat["id"])
        if not approvals:
            raise InvalidArgumentError(
                "This conversation has no pending approval.")
        wanted = str(call_id or "").strip()
        if wanted:
            match = next((
                item for item in approvals if item["call_id"] == wanted), None)
            if match is None:
                raise InvalidArgumentError(
                    f"Pending approval not found: {wanted}")
        else:
            match = approvals[0]
        selected_call = str(match.get("call_id") or "")
        if not selected_call:
            raise InvalidArgumentError("The pending approval has no call_id.")
        if not callable(self._resolve_approval):
            raise FeatureUnavailableError("Approval resolution is not available.")
        allowed_value = True if always else bool(allowed)
        resolved = bool(self._resolve_approval(
            chat["id"], selected_call, allowed_value, bool(always)))
        if not resolved:
            raise FeatureUnavailableError("Could not resolve the approval.")
        return {
            "chat_id": chat["id"],
            "call_id": selected_call,
            "allowed": allowed_value,
            "always": bool(always),
            "resolved": True,
        }

    def resolve_form(self, chat_id: str, form_id: str = "",
                     answer: Any = None,
                     dismiss: bool = False) -> dict[str, Any]:
        chat = self._require_chat(chat_id)
        pending = self._pending_forms(chat["id"])
        if not pending:
            raise InvalidArgumentError(
                "This conversation has no pending form.")
        wanted = str(form_id or "").strip()
        if wanted:
            match = next((
                item for item in pending if item["form_id"] == wanted), None)
            if match is None:
                raise InvalidArgumentError(f"Pending form not found: {wanted}")
        else:
            match = pending[0]
        selected_form = str(match.get("form_id") or "")
        if not dismiss and answer is None:
            raise InvalidArgumentError(
                "answer is required unless dismiss is true.")
        if not callable(self._resolve_form):
            raise FeatureUnavailableError("Form resolution is not available.")
        resolved = bool(self._resolve_form(
            chat["id"], selected_form,
            None if dismiss else _plain(answer), bool(dismiss)))
        if not resolved:
            raise FeatureUnavailableError("Could not resolve the form.")
        return {
            "chat_id": chat["id"],
            "form_id": selected_form,
            "action": "dismiss" if dismiss else "submit",
            "resolved": True,
        }

    def export_chat(self, chat_id: str, format: str = "markdown") -> dict[str, Any]:
        chat = self._require_chat(chat_id)
        fmt = str(format or "markdown").strip().lower()
        if fmt in ("md", "markdown"):
            fmt = "markdown"
        elif fmt != "json":
            raise InvalidArgumentError("format must be markdown or json.")
        from skynet.chat.export import export_conversation

        secrets = tuple(
            str(profile.get("api_key") or "")
            for profile in self.connections or ()
            if isinstance(profile, Mapping)
            and isinstance(profile.get("api_key"), str)
            and profile.get("api_key")
        )
        content = export_conversation(chat, fmt, secrets=secrets)
        return {
            "chat_id": chat["id"],
            "title": str(chat.get("title") or "New chat"),
            "format": fmt,
            "content": content,
        }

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
            raise ChatNotFoundError(f"Conversation not found: {chat_id}")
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

    def _created(self, chat: Mapping[str, Any]) -> float:
        created = chat.get("created")
        if isinstance(created, (int, float)) and not isinstance(created, bool):
            return float(created)
        return self._updated(chat)

    def _chat_details(self, chat: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "model": str(chat.get("model") or ""),
            "connection_id": str(chat.get("connection_id") or ""),
            "connection_name": str(chat.get("connection_name") or ""),
            "project_root": str(chat.get("project_root") or ""),
            "favorite": bool(chat.get("favorite", False)),
            "archived": bool(chat.get("archived", False)),
            "idempotency_key": str(
                chat.get("orchestration_idempotency_key") or ""),
            "created": self._created(chat),
            "updated": self._updated(chat),
        }

    def _persist_update(self, chat_id: str | None) -> None:
        if callable(self._save):
            self._save()
        if chat_id and callable(self._on_chat_updated):
            self._on_chat_updated(chat_id)

    def _pending_approvals(self, chat_id: str) -> list[dict[str, Any]]:
        approvals = []
        for request_id, request in self._active_requests(chat_id):
            if not request.get("awaiting_approval"):
                continue
            found = False
            for event in request.get("tool_events") or ():
                if not isinstance(event, Mapping):
                    continue
                if event.get("state") not in ("awaiting_approval", "pending"):
                    continue
                found = True
                approvals.append({
                    "request_id": request_id,
                    "call_id": str(event.get("id") or ""),
                    "name": str(event.get("name") or ""),
                    "arguments": _plain(event.get("arguments") or {}),
                    "metadata": _plain(event.get("metadata") or {}),
                })
            if not found:
                approvals.append({
                    "request_id": request_id,
                    "call_id": "",
                    "name": "",
                    "arguments": {},
                    "metadata": {},
                })
        return approvals

    def _pending_forms(self, chat_id: str) -> list[dict[str, Any]]:
        forms = []
        for request_id, request in self._active_requests(chat_id):
            pending = request.get("forms")
            if not isinstance(pending, Mapping):
                continue
            for form_id, form in pending.items():
                if not isinstance(form, Mapping):
                    continue
                forms.append({
                    "request_id": request_id,
                    "form_id": str(form_id),
                    "form": _public_form(form),
                })
        return forms

    def _queued_messages(self, chat_id: str) -> list[dict[str, Any]]:
        items: Any = ()
        getter = getattr(self.queue, "items", None) if self.queue is not None else None
        if callable(getter):
            try:
                items = getter(chat_id)
            except Exception:  # noqa: BLE001 - corrupt queue degrades to empty
                items = ()
        queued = []
        for index, item in enumerate(items or ()):
            if not isinstance(item, Mapping):
                continue
            raw_files = item.get("files")
            try:
                files = _normalize_files(raw_files) if isinstance(
                    raw_files, (list, tuple)) else []
            except InvalidArgumentError:
                files = []
            queued.append({
                "index": index,
                "text": str(item.get("text") or ""),
                "files": files,
                "connection_id": str(item.get("connection_id") or ""),
                "model": str(item.get("model") or ""),
                "project_root": str(item.get("project_root") or ""),
            })
        return queued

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

    def _phase_for(self, chat_id: str, state: str, messages: list) -> str:
        if state == "idle":
            return "terminal"
        if state == "waiting":
            return "blocked"
        if state == "running":
            if self._active_requests(chat_id):
                return "running"
            has = getattr(self.queue, "has", None) if self.queue is not None else None
            queued = bool(callable(has) and has(chat_id))
            if queued or _has_pending_inbox(messages):
                return "queued"
            return "running"
        return "unknown"

    def _status_result(self, chat: Mapping[str, Any]) -> dict[str, Any]:
        chat_id = str(chat.get("id") or "")
        title = str(chat.get("title") or "New chat")
        state, needs = self._live_state(chat_id)
        messages = self._messages(chat)
        outcome = ""
        error = ""
        reply = ""
        if state == "idle" and _has_pending_inbox(messages):
            state, needs = "running", None
        if state == "idle":
            last_assistant = self._last_assistant(messages)
            if last_assistant is None:
                outcome = "idle"
            else:
                outcome = "completed"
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
                reply, _ = _clip(
                    _message_content(last_assistant).strip(), MAX_REPLY_CHARS)
        phase = self._phase_for(chat_id, state, messages)
        return {
            "chat_id": chat_id,
            "title": title,
            "exists": True,
            "state": state,
            "phase": phase,
            "terminal": phase in ("terminal", "unknown"),
            "blocked": phase == "blocked",
            "waiting_for": needs,
            "revision": _revision(chat, messages, phase),
            "settled": state != "running",
            "outcome": outcome,
            "reply": reply,
            "error": error,
            "needs": needs,
            "label": str(chat.get("orchestration_label") or ""),
            "parent_chat_id": str(chat.get("parent_chat_id") or ""),
            "depth": _positive_int(chat.get("orchestration_depth"), 0, 0),
            **self._chat_details(chat),
            "pending_approvals": self._pending_approvals(chat_id),
            "pending_forms": self._pending_forms(chat_id),
            "queued_messages": self._queued_messages(chat_id),
        }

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
            raise SelfPromptError(
                "An orchestrating conversation cannot prompt itself; create or use a child chat.")
        if not self._is_descendant(chat, owner_id):
            raise ChatNotOwnedError(
                "Only conversations created under this chat can be changed.")

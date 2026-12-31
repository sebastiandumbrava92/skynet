"""Python client for controlling a running Skynet application over local IPC."""

from __future__ import annotations

import os
import socket
import time
from pathlib import Path
from typing import Any, Self

from skynet.chat.orchestration import (
    ChatBusyError,
    ChatNotFoundError,
    ChatNotOwnedError,
    ChildLimitError,
    DepthLimitError,
    FeatureUnavailableError,
    InvalidArgumentError,
    ModelRequiredError,
    OrchestrationError,
    PromptRejectedError,
    SelfPromptError,
    WaitCancelledError,
)
from skynet.platform.control import (
    encode_control_message,
    read_control_message,
    read_tcp_control_endpoint,
    unix_control_endpoint,
    unix_sockets_supported,
)
from skynet.storage.paths import resolve_storage

_ERROR_TYPES = {
    "OrchestrationError": OrchestrationError,
    "ChatNotFoundError": ChatNotFoundError,
    "ChatNotOwnedError": ChatNotOwnedError,
    "SelfPromptError": SelfPromptError,
    "DepthLimitError": DepthLimitError,
    "ChildLimitError": ChildLimitError,
    "ModelRequiredError": ModelRequiredError,
    "InvalidArgumentError": InvalidArgumentError,
    "PromptRejectedError": PromptRejectedError,
    "WaitCancelledError": WaitCancelledError,
    "ChatBusyError": ChatBusyError,
    "FeatureUnavailableError": FeatureUnavailableError,
    "ValueError": ValueError,
    "TypeError": TypeError,
    "PermissionError": PermissionError,
    "RuntimeError": RuntimeError,
    "InterruptedError": InterruptedError,
}


class SkynetNotRunningError(ConnectionError):
    """No Skynet control endpoint is listening for this profile."""


def _raise_remote_error(error: Any) -> None:
    if not isinstance(error, dict):
        raise TypeError("Skynet control request failed.")
    message = str(error.get("message") or "Skynet control request failed.")
    name = error.get("type")
    cls = _ERROR_TYPES.get(name) if isinstance(name, str) else None
    if cls is None:
        raise RuntimeError(message)
    code = error.get("code")
    if issubclass(cls, OrchestrationError):
        if isinstance(code, str) and code:
            raise cls(message, code=code)
        raise cls(message)
    exc = cls(message)
    if isinstance(code, str) and code:
        try:
            exc.code = code  # type: ignore[attr-defined]
        except (AttributeError, TypeError):
            pass
    raise exc


class SkynetClient:
    """Control a running Skynet profile without exposing the operations to models.

    The client talks to the profile's local control socket, which the Skynet
    window owns and removes when it exits. By default the profile is resolved
    from ``SKYNET_HOME`` or the standard Skynet profile location; pass
    ``data_dir`` or ``home`` to target another profile.
    """

    def __init__(
        self,
        data_dir: os.PathLike[str] | str | None = None,
        *,
        home: os.PathLike[str] | str | None = None,
        endpoint: os.PathLike[str] | str | None = None,
        timeout: float = 30.0,
    ):
        if home is not None:
            self.home = Path(home).expanduser()
        elif data_dir is not None:
            self.home = resolve_storage(data_dir).home
        else:
            self.home = resolve_storage().home
        self._explicit_endpoint = Path(endpoint).expanduser() if endpoint else None
        self.timeout = float(timeout)

    @property
    def endpoint(self) -> Path:
        return (
            self._explicit_endpoint
            if self._explicit_endpoint is not None
            else unix_control_endpoint(self.home)
        )

    def _connect(self, timeout: float | None = None) -> tuple[socket.socket, str | None]:
        timeout = self.timeout if timeout is None else float(timeout)
        if self._explicit_endpoint is not None or unix_sockets_supported():
            path = self.endpoint
            if path.exists():
                if not hasattr(socket, "AF_UNIX"):
                    raise SkynetNotRunningError(
                        f"Skynet is not running for profile {self.home}.")
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.settimeout(timeout)
                try:
                    sock.connect(str(path))
                except OSError as exc:
                    sock.close()
                    raise SkynetNotRunningError(
                        f"Skynet is not running for profile {self.home}.") from exc
                return sock, None
        tcp = read_tcp_control_endpoint(self.home)
        if tcp is not None:
            try:
                sock = socket.create_connection(
                    (tcp["host"], tcp["port"]), timeout=timeout)
            except OSError as exc:
                raise SkynetNotRunningError(
                    f"Skynet is not running for profile {self.home}.") from exc
            return sock, tcp["token"]
        raise SkynetNotRunningError(
            f"Skynet is not running for profile {self.home}.")

    def _request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        payload: dict[str, Any] = {
            "method": method,
            "params": dict(params or {}),
        }
        sock, token = self._connect(timeout=timeout)
        if token is not None:
            payload["token"] = token
        try:
            sock.sendall(encode_control_message(payload))
            reader = sock.makefile("rb")
            try:
                response = read_control_message(reader)
            finally:
                reader.close()
        except TimeoutError as exc:
            raise TimeoutError(
                f"Skynet control request {method!r} timed out.") from exc
        except (TypeError, ValueError) as exc:
            raise RuntimeError(str(exc)) from exc
        finally:
            sock.close()
        if not isinstance(response, dict):
            raise TypeError("Skynet closed the control connection without a response.")
        if response.get("ok"):
            return response.get("result")
        _raise_remote_error(response.get("error"))

    def ping(self) -> dict[str, Any]:
        result = self._request("ping")
        return result if isinstance(result, dict) else {"ok": True}

    def list_chats(
        self,
        query: str = "",
        status: str = "",
        limit: int = 20,
        *,
        label: str = "",
        parent_chat_id: str = "",
        root_chat_id: str = "",
        offset: int = 0,
        favorite: bool | None = None,
        archived: bool | None = None,
        project_root: str = "",
        model: str = "",
        connection_id: str = "",
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        params = {
            "query": query,
            "status": status,
            "limit": limit,
            "label": label,
            "parent_chat_id": parent_chat_id,
            "root_chat_id": root_chat_id,
            "offset": offset,
            "favorite": favorite,
            "archived": archived,
            "project_root": project_root,
            "model": model,
            "connection_id": connection_id,
        }
        if idempotency_key:
            params["idempotency_key"] = idempotency_key
        return self._request("list_chats", params)

    def get_defaults(self) -> dict[str, Any]:
        return self._request("get_defaults")

    def list_connections(self) -> dict[str, Any]:
        return self._request("list_connections")

    def list_models(
        self,
        connection_id: str = "",
        include_metadata: bool = False,
    ) -> dict[str, Any]:
        return self._request(
            "list_models",
            {
                "connection_id": str(connection_id or ""),
                "include_metadata": bool(include_metadata),
            },
        )

    def read_chat(
        self,
        chat_id: str,
        tail: int = 20,
        after_revision: str = "",
    ) -> dict[str, Any]:
        return self._request(
            "read_chat",
            {
                "chat_id": str(chat_id),
                "tail": tail,
                "after_revision": str(after_revision or ""),
            },
        )

    def result(self, chat_id: str) -> dict[str, Any]:
        return self._request("result_chat", {"chat_id": str(chat_id)})

    def tree(self, chat_id: str) -> dict[str, Any]:
        return self._request("tree", {"chat_id": str(chat_id)})

    def statuses(self, chat_ids) -> dict[str, Any]:
        if isinstance(chat_ids, (str, bytes)) or hasattr(chat_ids, "chat_id"):
            raw = [chat_ids]
        else:
            raw = list(chat_ids or ())
        ids = []
        for value in raw:
            chat_id = str(getattr(value, "chat_id", value) or "")
            if chat_id and chat_id not in ids:
                ids.append(chat_id)
        return self._request("statuses", {"chat_ids": ids})

    def open_chat(self, chat_id: str) -> dict[str, Any]:
        return self._request("open_chat", {"chat_id": str(chat_id)})

    def create_chat(
        self,
        *,
        title: str = "",
        project: str = "",
        prompt: str = "",
        open: bool = False,
        label: str = "",
        idempotency_key: str = "",
        connection_id: str = "",
        model: str = "",
        origin: dict | None = None,
        files=None,
        parent_chat_id: str = "",
    ) -> dict[str, Any]:
        raw_files: list[Any]
        if files is None:
            raw_files = []
        elif isinstance(files, str):
            raw_files = [files]
        elif isinstance(files, (list, tuple)):
            raw_files = list(files)
        else:
            raise InvalidArgumentError("files must be a list of paths.")
        params: dict[str, Any] = {
            "title": title,
            "project": project,
            "prompt": prompt,
            "open": bool(open),
            "label": label,
            "idempotency_key": idempotency_key,
            "connection_id": connection_id,
            "model": model,
            "files": raw_files,
            "parent_chat_id": str(parent_chat_id or ""),
        }
        if origin:
            params["origin"] = dict(origin)
        return self._request("create_chat", params)

    def chat(self, chat_id: str, title: str = "") -> ChatHandle:
        return ChatHandle(self, str(chat_id), title=title)

    def spawn(self, **kwargs) -> ChatHandle:
        result = self.create_chat(**kwargs)
        return ChatHandle(
            self,
            str(result.get("chat_id") or ""),
            title=str(result.get("title") or ""),
            deduplicated=bool(result.get("deduplicated")),
            prompted=bool(result.get("prompted")),
        )

    def spawn_many(self, specs) -> list[ChatHandle]:
        handles = []
        for spec in list(specs or ()):
            values = dict(spec) if isinstance(spec, dict) else {}
            handles.append(self.spawn(**values))
        return handles

    def send_message(
        self,
        chat_id: str,
        text: str,
        delivery: str = "steer",
        *,
        files=None,
        origin: dict | None = None,
    ) -> dict[str, Any]:
        raw_files: list[Any]
        if files is None:
            raw_files = []
        elif isinstance(files, str):
            raw_files = [files]
        elif isinstance(files, (list, tuple)):
            raw_files = list(files)
        else:
            raise InvalidArgumentError("files must be a list of paths.")
        params: dict[str, Any] = {
            "chat_id": str(chat_id),
            "text": str(text),
            "files": raw_files,
            "delivery": delivery,
        }
        if origin:
            params["origin"] = dict(origin)
        return self._request("send_message", params)

    def stop_chat(self, chat_id: str, *, origin: dict | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"chat_id": str(chat_id)}
        if origin:
            params["origin"] = dict(origin)
        return self._request("stop_chat", params)

    def ask(
        self,
        chat_id: str,
        text: str,
        *,
        delivery: str = "steer",
        files=None,
        timeout_seconds: float = 120,
        until: str = "terminal",
        stop_event=None,
    ) -> dict[str, Any]:
        """Send a message, wait for the turn, and return the final result."""
        self.send_message(chat_id, text, delivery=delivery, files=files)
        waited = self.wait(
            [str(chat_id)],
            timeout_seconds=timeout_seconds,
            until=until,
            stop_event=stop_event,
        )
        result = self.result(chat_id)
        result["timed_out"] = bool(waited.get("timed_out"))
        return result

    def rename_chat(self, chat_id: str, title: str) -> dict[str, Any]:
        return self._request(
            "rename_chat", {"chat_id": str(chat_id), "title": str(title or "")})

    def set_project(self, chat_id: str, project_root: str) -> dict[str, Any]:
        return self._request(
            "set_project",
            {"chat_id": str(chat_id), "project_root": str(project_root or "")},
        )

    set_project_root = set_project
    set_chat_project = set_project

    def set_model(
        self,
        chat_id: str,
        model: str,
        connection_id: str = "",
    ) -> dict[str, Any]:
        return self._request(
            "set_model",
            {
                "chat_id": str(chat_id),
                "model": str(model or ""),
                "connection_id": str(connection_id or ""),
            },
        )

    set_chat_model = set_model

    def set_favorite(self, chat_id: str, favorite: bool = True) -> dict[str, Any]:
        if not isinstance(favorite, bool):
            raise InvalidArgumentError("favorite must be a boolean.")
        return self._request(
            "set_favorite",
            {"chat_id": str(chat_id), "favorite": favorite},
        )

    def set_archived(self, chat_id: str, archived: bool = True) -> dict[str, Any]:
        if not isinstance(archived, bool):
            raise InvalidArgumentError("archived must be a boolean.")
        return self._request(
            "set_archived",
            {"chat_id": str(chat_id), "archived": archived},
        )

    def update_chat(self, chat_id: str, **fields: Any) -> dict[str, Any]:
        params: dict[str, Any] = {"chat_id": str(chat_id)}
        params.update(fields)
        return self._request("update_chat", params)

    def delete_chat(self, chat_id: str) -> dict[str, Any]:
        return self._request("delete_chat", {"chat_id": str(chat_id)})

    def delete_chats(self, chat_ids) -> dict[str, Any]:
        if isinstance(chat_ids, (str, bytes)) or hasattr(chat_ids, "chat_id"):
            raw = [chat_ids]
        else:
            raw = list(chat_ids or ())
        values = [str(getattr(value, "chat_id", value) or "") for value in raw]
        return self._request(
            "delete_chats", {"chat_ids": [value for value in values if value]})

    def compact_chat(self, chat_id: str) -> dict[str, Any]:
        return self._request("compact_chat", {"chat_id": str(chat_id)})

    def resolve_approval(
        self,
        chat_id: str,
        call_id: str = "",
        allowed: bool = True,
        always: bool = False,
    ) -> dict[str, Any]:
        return self._request(
            "resolve_approval",
            {
                "chat_id": str(chat_id),
                "call_id": str(call_id or ""),
                "allowed": bool(allowed),
                "always": bool(always),
            },
        )

    def resolve_form(
        self,
        chat_id: str,
        form_id: str = "",
        answer: Any = None,
        *,
        dismiss: bool = False,
    ) -> dict[str, Any]:
        return self._request(
            "resolve_form",
            {
                "chat_id": str(chat_id),
                "form_id": str(form_id or ""),
                "answer": answer,
                "dismiss": bool(dismiss),
            },
        )

    def export_chat(
        self,
        chat_id: str,
        format: str = "markdown",
    ) -> dict[str, Any]:
        return self._request(
            "export_chat",
            {"chat_id": str(chat_id), "format": str(format or "markdown")},
        )

    def status(self, chat_id: str) -> dict[str, Any]:
        rows = list(self.statuses([str(chat_id)]).get("results") or ())
        return rows[0] if rows else {}

    @staticmethod
    def _row_complete(row: dict, until: str) -> bool:
        if until == "terminal":
            if "terminal" in row:
                return bool(row.get("terminal"))
            if row.get("state") == "waiting":
                return False
            return bool(row.get("settled"))
        return bool(row.get("settled"))

    def _poll_wait(
        self,
        ids: list[str],
        mode: str,
        timeout: float,
        until: str,
        stop_event=None,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while True:
            payload = self.statuses(ids)
            results = list(payload.get("results") or [])
            by_id = {
                str(row.get("chat_id") or ""): row
                for row in results if isinstance(row, dict)
            }
            settled = [
                chat_id for chat_id in ids
                if self._row_complete(by_id.get(chat_id, {}), until)
            ]
            complete = (
                len(settled) >= len(ids) if mode == "all" else bool(settled)
            )
            if complete or deadline - time.monotonic() <= 0:
                return {
                    "results": results,
                    "settled_chat_ids": settled,
                    "blocked_chat_ids": [
                        chat_id for chat_id in ids
                        if by_id.get(chat_id, {}).get("blocked")
                        or by_id.get(chat_id, {}).get("state") == "waiting"
                    ],
                    "until": until,
                    "timed_out": not complete,
                }
            if stop_event is not None and stop_event.is_set():
                raise WaitCancelledError(
                    "Wait cancelled because the caller stopped waiting.")
            remaining = deadline - time.monotonic()
            if stop_event is not None:
                stop_event.wait(min(0.2, remaining))
            else:
                time.sleep(min(0.2, remaining))

    def wait(
        self,
        chat_ids,
        mode: str = "all",
        timeout_seconds: int = 120,
        until: str = "settled",
        *,
        stop_event=None,
    ) -> dict[str, Any]:
        if isinstance(chat_ids, (str, bytes)) or hasattr(chat_ids, "chat_id"):
            raw_ids = [chat_ids]
        else:
            raw_ids = list(chat_ids or ())
        ids: list[str] = []
        for value in raw_ids:
            chat_id = str(getattr(value, "chat_id", value) or "")
            if chat_id and chat_id not in ids:
                ids.append(chat_id)
        if not ids:
            raise ValueError("At least one chat_id is required.")
        mode = str(mode or "all").strip().lower()
        if mode not in ("all", "any"):
            raise ValueError("mode must be all or any.")
        until = str(until or "settled").strip().lower()
        if until not in ("settled", "terminal"):
            raise ValueError("until must be settled or terminal.")
        try:
            timeout = float(timeout_seconds)
        except (TypeError, ValueError):
            timeout = 120.0
        timeout = max(0.0, timeout)
        if stop_event is None:
            try:
                return self._request(
                    "wait_chats",
                    {
                        "chat_ids": ids,
                        "mode": mode,
                        "timeout_seconds": timeout,
                        "until": until,
                    },
                    timeout=max(self.timeout, timeout + 5.0),
                )
            except InvalidArgumentError as exc:
                if "Unknown control method" not in str(exc):
                    raise
                return self._poll_wait(ids, mode, timeout, until, stop_event)
        # Cancellation is observed between bounded long-poll slices.
        deadline = time.monotonic() + timeout
        while True:
            if stop_event.is_set():
                raise WaitCancelledError(
                    "Wait cancelled because the caller stopped waiting.")
            remaining = max(0.0, deadline - time.monotonic())
            slice_timeout = min(remaining, 0.5)
            try:
                result = self._request(
                    "wait_chats",
                    {
                        "chat_ids": ids,
                        "mode": mode,
                        "timeout_seconds": slice_timeout,
                        "until": until,
                    },
                    timeout=max(self.timeout, slice_timeout + 5.0),
                )
            except InvalidArgumentError as exc:
                if "Unknown control method" not in str(exc):
                    raise
                return self._poll_wait(ids, mode, timeout, until, stop_event)
            if not result.get("timed_out"):
                return result
            if stop_event.is_set():
                raise WaitCancelledError(
                    "Wait cancelled because the caller stopped waiting.")
            if remaining <= 0:
                result["timed_out"] = True
                return result

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class ChatHandle:
    """Convenience handle for one conversation controlled over IPC."""

    def __init__(
        self,
        client: SkynetClient,
        chat_id: str,
        title: str = "",
        *,
        deduplicated: bool = False,
        prompted: bool = False,
    ):
        self.client = client
        self.chat_id = str(chat_id)
        self.title = title
        self.deduplicated = bool(deduplicated)
        self.prompted = bool(prompted)

    def status(self) -> dict:
        rows = list(self.client.statuses([self.chat_id]).get("results") or [])
        return rows[0] if rows else {}

    def read(self, tail: int = 20, after_revision: str = "") -> dict:
        return self.client.read_chat(
            self.chat_id, tail=tail, after_revision=after_revision)

    def result(self) -> dict:
        return self.client.result(self.chat_id)

    def send(self, text: str, *, delivery: str = "steer", files=None) -> dict:
        return self.client.send_message(
            self.chat_id, text, delivery=delivery, files=files)

    def ask(
        self,
        text: str,
        *,
        delivery: str = "steer",
        files=None,
        timeout_seconds: float = 120,
        until: str = "terminal",
        stop_event=None,
    ) -> dict:
        return self.client.ask(
            self.chat_id, text, delivery=delivery, files=files,
            timeout_seconds=timeout_seconds, until=until,
            stop_event=stop_event)

    def wait(
        self,
        mode: str = "all",
        timeout_seconds: int = 120,
        until: str = "settled",
        *,
        stop_event=None,
    ) -> dict:
        return self.client.wait(
            [self.chat_id],
            mode=mode,
            timeout_seconds=timeout_seconds,
            until=until,
            stop_event=stop_event,
        )

    def stop(self) -> dict:
        return self.client.stop_chat(self.chat_id)

    def open(self) -> dict:
        return self.client.open_chat(self.chat_id)

    def rename(self, title: str) -> dict:
        result = self.client.rename_chat(self.chat_id, title)
        if isinstance(result, dict) and result.get("title"):
            self.title = str(result["title"])
        return result

    def set_project(self, project_root: str) -> dict:
        return self.client.set_project(self.chat_id, project_root)

    set_project_root = set_project

    def set_model(self, model: str, connection_id: str = "") -> dict:
        return self.client.set_model(self.chat_id, model, connection_id)

    def set_favorite(self, favorite: bool = True) -> dict:
        return self.client.set_favorite(self.chat_id, favorite)

    def set_archived(self, archived: bool = True) -> dict:
        return self.client.set_archived(self.chat_id, archived)

    def update(self, **fields) -> dict:
        result = self.client.update_chat(self.chat_id, **fields)
        if isinstance(result, dict) and result.get("title"):
            self.title = str(result["title"])
        return result

    def delete(self) -> dict:
        return self.client.delete_chat(self.chat_id)

    def compact(self) -> dict:
        return self.client.compact_chat(self.chat_id)

    def export(self, format: str = "markdown") -> dict:
        return self.client.export_chat(self.chat_id, format)

    def resolve_approval(
        self,
        call_id: str = "",
        allowed: bool = True,
        always: bool = False,
    ) -> dict:
        return self.client.resolve_approval(
            self.chat_id, call_id, allowed=allowed, always=always)

    def resolve_form(
        self,
        form_id: str = "",
        answer: Any = None,
        *,
        dismiss: bool = False,
    ) -> dict:
        return self.client.resolve_form(
            self.chat_id, form_id, answer, dismiss=dismiss)

    def spawn(self, **kwargs) -> ChatHandle:
        origin = {"chat_id": self.chat_id}
        values = dict(kwargs)
        nested = values.pop("origin", None)
        if isinstance(nested, dict):
            origin.update(nested)
        result = self.client.create_chat(origin=origin, **values)
        return ChatHandle(
            self.client,
            str(result.get("chat_id") or ""),
            title=str(result.get("title") or ""),
            deduplicated=bool(result.get("deduplicated")),
            prompted=bool(result.get("prompted")),
        )

    def parent(self) -> ChatHandle | None:
        parent_id = str(self.status().get("parent_chat_id") or "")
        if not parent_id:
            return None
        return ChatHandle(self.client, parent_id)

    def children(self, limit: int = 50) -> list[ChatHandle]:
        payload = self.client.list_chats(
            parent_chat_id=self.chat_id, limit=limit)
        return [
            ChatHandle(
                self.client,
                str(row.get("chat_id") or ""),
                title=str(row.get("title") or ""),
            )
            for row in payload.get("chats") or ()
        ]


def connect(
    data_dir: os.PathLike[str] | str | None = None,
    **kwargs,
) -> SkynetClient:
    """Connect to a running profile and verify its control endpoint responds."""
    client = SkynetClient(data_dir, **kwargs)
    client.ping()
    return client


__all__ = [
    "ChatBusyError",
    "ChatHandle",
    "ChatNotFoundError",
    "ChatNotOwnedError",
    "ChildLimitError",
    "DepthLimitError",
    "FeatureUnavailableError",
    "InvalidArgumentError",
    "ModelRequiredError",
    "OrchestrationError",
    "PromptRejectedError",
    "SelfPromptError",
    "SkynetClient",
    "SkynetNotRunningError",
    "WaitCancelledError",
    "connect",
]

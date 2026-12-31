"""Local IPC server that exposes the Python control client to Skynet's stage."""

from __future__ import annotations

import contextlib
import hmac
import logging
import os
import secrets
import socketserver
import threading
import time
from pathlib import Path
from typing import Any

from skynet.chat.orchestration import InvalidArgumentError
from skynet.chat.orchestration_bridge import OrchestrationBridge
from skynet.platform.control import (
    encode_control_message,
    read_control_message,
    tcp_control_file,
    unix_control_endpoint,
    unix_sockets_supported,
    write_tcp_control_endpoint,
)
from skynet.version import __version__

log = logging.getLogger(__name__)

_ALLOWED_METHODS = frozenset({
    "list_chats",
    "read_chat",
    "result_chat",
    "tree",
    "statuses",
    "wait_chats",
    "open_chat",
    "create_chat",
    "send_message",
    "stop_chat",
    "get_defaults",
    "list_connections",
    "list_models",
    "rename_chat",
    "set_project",
    "set_model",
    "set_favorite",
    "set_archived",
    "update_chat",
    "delete_chat",
    "delete_chats",
    "compact_chat",
    "resolve_approval",
    "resolve_form",
    "export_chat",
})
_ORIGIN_METHODS = frozenset({"create_chat", "send_message", "stop_chat"})


def _error_payload(exc: BaseException) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": type(exc).__name__,
        "message": str(exc),
    }
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code:
        payload["code"] = code
    return payload


class _ControlHandler(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            request = read_control_message(self.rfile)
        except (TypeError, ValueError) as exc:
            self._send({"ok": False, "error": {
                "type": type(exc).__name__, "message": str(exc)}})
            return
        if request is None:
            return
        server = self.server
        token = getattr(server, "token", None)
        if token is not None:
            supplied = request.get("token")
            if (not isinstance(supplied, str)
                    or not hmac.compare_digest(supplied, token)):
                self._send({"ok": False, "error": {
                    "type": "PermissionError",
                    "message": "Invalid control endpoint token.",
                    "code": "unauthorized",
                }})
                return
        method = request.get("method")
        params = request.get("params")
        if not isinstance(method, str) or not method:
            self._send({"ok": False, "error": {
                "type": "ValueError",
                "message": "Control request method is required.",
            }})
            return
        if params is None:
            params = {}
        if not isinstance(params, dict):
            self._send({"ok": False, "error": {
                "type": "ValueError",
                "message": "Control request params must be a JSON object.",
            }})
            return
        try:
            result = server.owner.execute(method, params)
        except Exception as exc:  # noqa: BLE001 - boundary of worker thread
            self._send({"ok": False, "error": _error_payload(exc)})
        else:
            self._send({"ok": True, "result": result})

    def _send(self, payload: dict[str, Any]) -> None:
        try:
            encoded = encode_control_message(payload)
        except (TypeError, ValueError) as exc:
            encoded = encode_control_message({
                "ok": False,
                "error": {
                    "type": "TypeError",
                    "message": f"Control response is not serializable: {exc}",
                },
            })
        try:
            self.wfile.write(encoded)
            self.wfile.flush()
        except OSError:
            pass


class _ThreadingTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


if hasattr(socketserver, "UnixStreamServer"):
    class _ThreadingUnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        allow_reuse_address = True
        daemon_threads = True


class ControlServer:
    """Serve one profile's orchestration Stage over a local endpoint."""

    def __init__(self, bridge: OrchestrationBridge, home: os.PathLike[str] | str):
        self.bridge = bridge
        self.home = Path(home)
        self.endpoint = unix_control_endpoint(self.home)
        self._server: Any = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._closed = False

    def execute(self, method: str, params: dict[str, Any]) -> Any:
        if method == "ping":
            return {
                "name": "Skynet",
                "version": __version__,
                "api_version": 1,
            }
        if method not in _ALLOWED_METHODS:
            raise InvalidArgumentError(f"Unknown control method: {method}")
        values = dict(params)
        if method in _ORIGIN_METHODS:
            raw_origin = values.get("origin")
            origin = dict(raw_origin) if isinstance(raw_origin, dict) else {}
            origin.setdefault("kind", "python")
            values["origin"] = origin
        if method == "wait_chats":
            return self._wait_chats(values)
        return self.bridge.call(method, values)

    def _wait_chats(self, params: dict[str, Any]) -> dict[str, Any]:
        raw_ids = params.get("chat_ids")
        if isinstance(raw_ids, (str, bytes)):
            chat_ids = [raw_ids]
        elif isinstance(raw_ids, (list, tuple)):
            chat_ids = list(raw_ids)
        else:
            raise InvalidArgumentError("chat_ids must be a list of IDs.")
        client_factory = getattr(self.bridge, "client", None)
        if callable(client_factory):
            return client_factory().wait(
                chat_ids,
                mode=str(params.get("mode") or "all"),
                timeout_seconds=params.get("timeout_seconds", 120),
                until=str(params.get("until") or "settled"),
            )
        # Fallback for lightweight bridges (tests and alternate hosts).
        mode = str(params.get("mode") or "all").strip().lower()
        if mode not in ("all", "any"):
            raise InvalidArgumentError("mode must be all or any.")
        until = str(params.get("until") or "settled").strip().lower()
        if until not in ("settled", "terminal"):
            raise InvalidArgumentError("until must be settled or terminal.")
        try:
            timeout = float(params.get("timeout_seconds", 120))
        except (TypeError, ValueError):
            timeout = 120.0
        timeout = max(0.0, timeout)
        ids = [str(value or "") for value in chat_ids if str(value or "")]
        if not ids:
            raise InvalidArgumentError("At least one chat_id is required.")
        deadline = time.monotonic() + timeout
        while True:
            payload = self.bridge.call("statuses", {"chat_ids": ids})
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
                len(settled) >= len(ids) if mode == "all" else bool(settled))
            timed_out = False
            if not complete:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                else:
                    time.sleep(min(0.05, remaining))
                    continue
            return {
                "results": results,
                "settled_chat_ids": settled,
                "blocked_chat_ids": [
                    chat_id for chat_id in ids
                    if by_id.get(chat_id, {}).get("blocked")
                    or by_id.get(chat_id, {}).get("state") == "waiting"
                ],
                "until": until,
                "timed_out": timed_out,
            }

    @staticmethod
    def _row_complete(row: dict, until: str) -> bool:
        if until == "terminal":
            if "terminal" in row:
                return bool(row.get("terminal"))
            if row.get("state") == "waiting":
                return False
            return bool(row.get("settled"))
        return bool(row.get("settled"))

    def _serve(self, server) -> None:
        try:
            server.serve_forever(poll_interval=0.05)
        except Exception:
            if not self._closed:
                log.exception("Skynet control server stopped unexpectedly")

    def start(self) -> None:
        with self._lock:
            if self._server is not None or self._closed:
                return
            token = None
            server: Any
            if unix_sockets_supported():
                path = self.endpoint
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
                except OSError:
                    log.debug("Could not remove stale control socket %s", path)
                server = _ThreadingUnixServer(str(path), _ControlHandler)
                try:
                    os.chmod(path, 0o600)
                except OSError:
                    pass
            else:
                server = _ThreadingTCPServer(("127.0.0.1", 0), _ControlHandler)
                token = secrets.token_urlsafe(32)
                address = server.server_address
                write_tcp_control_endpoint(
                    self.home, int(address[1]), token)
            server.owner = self
            server.token = token
            thread = threading.Thread(
                target=self._serve,
                args=(server,),
                name="skynet-control",
                daemon=True,
            )
            try:
                thread.start()
            except Exception:
                with contextlib.suppress(Exception):
                    server.server_close()
                self._remove_endpoint_files()
                raise
            self._server = server
            self._thread = thread
            log.info(
                "Skynet control API listening for profile %s at %s",
                self.home,
                self.endpoint if unix_sockets_supported() else "127.0.0.1",
            )

    def stop(self) -> None:
        with self._lock:
            self._closed = True
            server = self._server
            thread = self._thread
            self._server = None
            self._thread = None
        if server is not None:
            with contextlib.suppress(Exception):
                server.shutdown()
            with contextlib.suppress(Exception):
                server.server_close()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._remove_endpoint_files()

    def _remove_endpoint_files(self) -> None:
        if unix_sockets_supported():
            path = unix_control_endpoint(self.home)
            try:
                path.unlink()
            except OSError:
                pass
        else:
            try:
                tcp_control_file(self.home).unlink()
            except OSError:
                pass

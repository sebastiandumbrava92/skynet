"""Qt-free framing and endpoint helpers for the local Skynet control API."""

from __future__ import annotations

import hashlib
import json
import os
import socket
import tempfile
from pathlib import Path
from typing import Any

CONTROL_SOCKET_FILENAME = "control.sock"
CONTROL_TCP_FILENAME = "control.json"
MAX_CONTROL_MESSAGE_BYTES = 32 * 1024 * 1024


def unix_sockets_supported() -> bool:
    return hasattr(socket, "AF_UNIX") and os.name != "nt"


def unix_control_endpoint(home: str | os.PathLike[str]) -> Path:
    """Return the Unix-domain socket path for one profile."""
    home_path = Path(home)
    path = home_path / CONTROL_SOCKET_FILENAME
    if len(os.fsencode(str(path))) <= 100:
        return path
    digest = hashlib.sha256(os.fsencode(str(home_path))).hexdigest()[:24]
    return Path(tempfile.gettempdir()) / f"skynet-{digest}.sock"


def tcp_control_file(home: str | os.PathLike[str]) -> Path:
    return Path(home) / CONTROL_TCP_FILENAME


def write_tcp_control_endpoint(
    home: str | os.PathLike[str], port: int, token: str
) -> Path:
    """Persist a loopback endpoint for platforms without Unix sockets."""
    path = tcp_control_file(home)
    payload = json.dumps(
        {"host": "127.0.0.1", "port": int(port), "token": str(token)},
        separators=(",", ":"),
    ).encode("utf-8")
    descriptor = os.open(
        path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600
    )
    try:
        os.write(descriptor, payload)
        try:
            os.fchmod(descriptor, 0o600)
        except (AttributeError, OSError):
            pass
    finally:
        os.close(descriptor)
    return path


def read_tcp_control_endpoint(home: str | os.PathLike[str]) -> dict[str, Any] | None:
    path = tcp_control_file(home)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    host = payload.get("host")
    port = payload.get("port")
    token = payload.get("token")
    if (not isinstance(host, str) or not host
            or not isinstance(port, int) or isinstance(port, bool)
            or not 0 < port <= 65535
            or not isinstance(token, str)):
        return None
    return {"host": host, "port": port, "token": token}


def encode_control_message(payload: dict[str, Any]) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode("utf-8")


def read_control_message(reader) -> dict[str, Any] | None:
    raw = reader.readline(MAX_CONTROL_MESSAGE_BYTES + 1)
    if not raw:
        return None
    if len(raw) > MAX_CONTROL_MESSAGE_BYTES:
        raise ValueError("Control request exceeds the maximum message size.")
    if not raw.endswith(b"\n"):
        raise ValueError("Control request is incomplete.")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("Control request is not valid JSON.") from exc
    if not isinstance(payload, dict):
        raise TypeError("Control request must be a JSON object.")
    return payload

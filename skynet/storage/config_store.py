"""Atomic, private JSON configuration storage.

Configuration is deliberately small: connections, settings, and the selected
connection. Conversation history lives in ``history.db`` and never appears in
this file.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from hashlib import sha256
from pathlib import Path

from skynet.domain import Connection
from skynet.settings import CONFIG_VERSION, normalize_config
from skynet.storage.paths import (
    LAYOUT_VERSION,
    StorageInfo,
    apply_private_fd,
    apply_private_mode,
)

log = logging.getLogger(__name__)


def _fsync_directory(path: Path) -> None:
    """Persist a directory entry where the platform supports it."""
    if os.name == "nt":
        return
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write_text(path: Path, text: str) -> None:
    """Write text through an exclusive private temp file and an atomic rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        apply_private_fd(fd)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        apply_private_mode(path, 0o600)
        _fsync_directory(path.parent)
    except Exception:  # boundary: best-effort
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, payload: dict) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    atomic_write_text(path, text)


class ConfigStore:
    """Read and write the private configuration file."""

    def __init__(self, storage: StorageInfo):
        self.storage = storage
        self.path = storage.config_path
        self.load_warning = ""
        self.load_failed = False
        self.existed = False
        self._last_digest = ""

    def load(self) -> dict:
        self.load_warning = ""
        self.load_failed = False
        self.existed = False
        try:
            text = self.path.read_text(encoding="utf-8")
            self.existed = True
        except FileNotFoundError:
            return self._clean(normalize_config({}))
        except UnicodeDecodeError:
            self._preserve_invalid_config()
            return self._clean(normalize_config({}))
        except OSError as exc:
            # Do not silently start with defaults: a later save would replace a
            # real configuration that may only be temporarily unreadable.
            self.load_failed = True
            self.load_warning = (
                "Settings could not be read. The existing configuration file "
                f"will not be overwritten until Skynet is restarted with access to it ({exc})."
            )
            return self._clean(normalize_config({}))

        try:
            data = json.loads(text)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._preserve_invalid_config()
            return self._clean(normalize_config({}))
        if not isinstance(data, dict):
            self._preserve_invalid_config()
            return self._clean(normalize_config({}))

        return self._clean(normalize_config(data))

    @staticmethod
    def _clean(data: dict) -> dict:
        # Config never owns conversations. Dropping the key also makes a
        # full-snapshot file from an older build safe to read.
        data.pop("chats", None)
        connections = data.get("connections")
        if isinstance(connections, list):
            data["connections"] = [
                Connection.from_dict(item).to_dict()
                if isinstance(item, dict) else item
                for item in connections
            ]
        return data

    def _preserve_invalid_config(self) -> bool:
        backup = self.path.with_name(f"config.invalid-{uuid.uuid4().hex[:8]}.json")
        try:
            with os.fdopen(
                os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
            ) as stream:
                stream.write(self.path.read_bytes())
            apply_private_mode(backup, 0o600)
            self.load_warning = (
                "Settings could not be read. The original file was preserved at "
                f"{backup}."
            )
            log.warning("Preserved invalid configuration at %s", backup)
            return True
        except OSError:
            self.load_warning = "Settings could not be read. Check the configuration file."
            self.load_failed = True
            log.warning("Could not preserve invalid configuration at %s", self.path)
            return False

    def save(self, data: dict) -> None:
        if self.load_failed:
            raise OSError(
                "Settings could not be read; refusing to overwrite the existing "
                "configuration file. Restart Skynet after fixing access to "
                f"{self.path}."
            )
        connections = data.get("connections")
        if not isinstance(connections, list):
            connections = []
        connections = [
            Connection.from_dict(item).to_dict()
            if isinstance(item, dict) else item
            for item in connections
        ]
        payload = {
            "version": CONFIG_VERSION,
            "layout_version": LAYOUT_VERSION,
            "connections": connections,
            "settings": data.get("settings")
            if isinstance(data.get("settings"), dict)
            else {},
            "selected_connection_id": data.get("selected_connection_id", ""),
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        digest = sha256(encoded.encode("utf-8")).hexdigest()
        if digest == self._last_digest and self.path.exists():
            return
        atomic_write_json(self.path, payload)
        self._last_digest = digest

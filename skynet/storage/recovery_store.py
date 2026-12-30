"""Bounded, private storage for in-flight response recovery data."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from skynet.domain import RequestState
from skynet.settings import normalize_recovery_requests
from skynet.storage.config_store import atomic_write_json
from skynet.storage.paths import StorageInfo, apply_private_mode

log = logging.getLogger(__name__)

MAX_RECOVERY_BYTES = 1024 * 1024


def _round_trip(items: dict) -> dict:
    """Normalize recovery payloads through the typed codec without reshaping."""

    return {
        key: RequestState.from_dict(value).to_dict()
        for key, value in items.items()
    }


class RecoveryStore:
    """Persist partial responses separately from ``config.json``."""

    def __init__(self, storage: StorageInfo):
        self.storage = storage
        self.path: Path = storage.home / "recovery.json"
        self._last_encoded = ""

    def load(self) -> dict:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, TypeError, ValueError) as exc:
            log.warning("Could not read recovery data at %s: %s", self.path, exc)
            return {}
        requests = payload.get("inflight_requests") if isinstance(payload, dict) else None
        return _round_trip(normalize_recovery_requests(requests))

    def save(self, requests) -> None:
        normalized = _round_trip(normalize_recovery_requests(requests))
        if not normalized:
            self.clear()
            return
        payload = {"inflight_requests": normalized}
        encoded = json.dumps(payload, ensure_ascii=False)
        if len(encoded.encode("utf-8")) > MAX_RECOVERY_BYTES:
            # Drop bulky trace detail first, then tighten text lengths. The
            # recovered assistant text remains useful without saving an
            # unbounded response.
            for item in normalized.values():
                item.pop("tool_events", None)
                item.pop("execution_steps", None)
            while normalized:
                encoded = json.dumps(payload, ensure_ascii=False)
                if len(encoded.encode("utf-8")) <= MAX_RECOVERY_BYTES:
                    break
                trimmed = False
                for item in normalized.values():
                    for key in ("content", "thinking"):
                        value = item.get(key)
                        if isinstance(value, str) and len(value) > 4096:
                            item[key] = value[:4096]
                            trimmed = True
                if not trimmed:
                    normalized.pop(next(iter(normalized)))
        if not normalized:
            self.clear()
            return
        if encoded == self._last_encoded and self.path.exists():
            return
        atomic_write_json(self.path, payload)
        apply_private_mode(self.path, 0o600)
        self._last_encoded = encoded

    def clear(self) -> None:
        self._last_encoded = ""
        try:
            self.path.unlink()
        except FileNotFoundError:
            return
        except OSError as exc:
            log.warning("Could not remove recovery data at %s: %s", self.path, exc)

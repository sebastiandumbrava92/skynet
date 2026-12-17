"""Build and validate settings/connection transfer payloads.

Exports contain only preference and content keys plus connection profiles.
Credentials are never included, and imports always discard any ``api_key`` that
a hand-edited file supplies.
"""

from __future__ import annotations

from copy import deepcopy

from skynet.settings.config import normalize_config
from skynet.settings.schema import (
    CONTENT,
    PREFERENCE,
    SETTING_SPECS,
    SettingsValidationError,
    coerce,
)

TRANSFER_VERSION = 1
TRANSFER_KIND = "skynet-settings"
# Security-critical execution policies must not be silently imported from
# shared settings files.
_NON_TRANSFERABLE_PREFERENCES = frozenset({
    "agent_tool_policy",
    "approval_allowlist",
})
_STRIPPED_EXPORT_PROFILE_KEYS = frozenset({
    "api_key",
    "ollama_server_environment",
    "last_error",
})
_STRIPPED_IMPORT_PROFILE_KEYS = frozenset({
    "api_key",
    "allow_insecure_http",
    "last_error",
    "ollama_server_environment",
})


class TransferError(ValueError):
    """Raised when a transfer payload is not a supported export."""


def export_payload(settings, connections):
    """Return a private-data-free snapshot of preferences, content, and profiles."""
    exported_settings = {}
    for key, entry in SETTING_SPECS.items():
        if (entry.lifecycle not in {PREFERENCE, CONTENT}
                or entry.secret
                or key in _NON_TRANSFERABLE_PREFERENCES):
            continue
        if isinstance(settings, dict) and key in settings:
            exported_settings[key] = deepcopy(settings[key])

    exported_connections = []
    for profile in connections if isinstance(connections, list) else ():
        if not isinstance(profile, dict):
            continue
        item = {
            key: deepcopy(value)
            for key, value in profile.items()
            if key not in _STRIPPED_EXPORT_PROFILE_KEYS
        }
        exported_connections.append(item)

    return {
        "version": TRANSFER_VERSION,
        "kind": TRANSFER_KIND,
        "settings": exported_settings,
        "connections": exported_connections,
    }


def import_payload(payload):
    """Validate an export and return ``(settings, connections)``.

    Only preference and content keys are considered. Connection profiles are
    normalized through ``core.config`` and never retain an API key or insecure
    HTTP override.
    """
    if not isinstance(payload, dict) or payload.get("kind") != TRANSFER_KIND:
        raise TransferError("Not a Skynet settings export.")
    if payload.get("version") != TRANSFER_VERSION:
        raise TransferError(f"Unsupported export version: {payload.get('version')!r}")

    raw_settings = payload.get("settings")
    if not isinstance(raw_settings, dict):
        raise TransferError("Export has no settings object.")
    raw_connections = payload.get("connections", [])
    if not isinstance(raw_connections, list):
        raise TransferError("Export connections must be a list.")

    filtered_settings = {
        key: value
        for key, value in raw_settings.items()
        if key in SETTING_SPECS
        and SETTING_SPECS[key].lifecycle in {PREFERENCE, CONTENT}
        and not SETTING_SPECS[key].secret
        and key not in _NON_TRANSFERABLE_PREFERENCES
    }
    profiles = []
    for profile in raw_connections:
        if not isinstance(profile, dict):
            continue
        profiles.append({
            key: value
            for key, value in profile.items()
            if key not in _STRIPPED_IMPORT_PROFILE_KEYS
        })

    normalized = normalize_config({
        "settings": filtered_settings,
        "connections": profiles,
    })
    imported_settings = {}
    for key in filtered_settings:
        if key not in normalized["settings"]:
            continue
        try:
            imported_settings[key] = deepcopy(coerce(key, normalized["settings"][key]))
        except SettingsValidationError as exc:
            raise TransferError(f"Invalid setting {key!r}: {exc}") from exc
    return imported_settings, normalized["connections"]

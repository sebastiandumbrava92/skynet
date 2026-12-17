"""Settings write ownership, validation, and change notification.

Preference and content settings are written through this service. Features
receive their settings mapping explicitly; these writes call :meth:`SettingsService.set` or
:meth:`SettingsService.update`.

Session/UI and derived state remain internal lifecycle state and are not
managed here; ``reset`` and ``export`` deliberately ignore those lanes.
"""

from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import QObject, Signal

from skynet.settings.schema import (
    CONTENT,
    PREFERENCE,
    SETTING_SPECS,
    SettingsValidationError,
    coerce,
    default_for,
)


class SettingsMapping(dict):
    """A dict that validates and notifies when writers bypass the service API."""

    def __init__(self, data=None):
        super().__init__(data or {})
        self._service = None

    def attach(self, service):
        self._service = service

    def __setitem__(self, key, value):
        if self._service is None:
            dict.__setitem__(self, key, value)
            return
        self._service.set(key, value, save="none")

    def setdefault(self, key, default=None):
        if key not in self:
            self[key] = default
        return self[key]

    def update(self, *args, **kwargs):
        for key, value in dict(*args, **kwargs).items():
            self[key] = value

    def __deepcopy__(self, memo):
        from copy import deepcopy
        return deepcopy(dict(self), memo)

SAVE_MODES = frozenset({"immediate", "debounced", "none"})
DEFAULT_DEBOUNCE_MS = 500


class SettingsService(QObject):
    """Own validated writes to one settings mapping."""

    changed = Signal(str, str)

    def __init__(self, settings, *, save=None, schedule=None, parent=None):
        super().__init__(parent)
        if not isinstance(settings, dict):
            raise TypeError("settings must be a dictionary")
        self._settings = settings
        self._save = save
        self._schedule = schedule

    def get(self, key, default=None):
        """Return the live value for ``key`` or a fresh registry default."""
        entry = SETTING_SPECS.get(key)
        if entry is None:
            raise KeyError(key)
        if key in self._settings:
            return self._settings[key]
        if default is not None:
            return default
        return default_for(key)

    def set(self, key, value, *, save="debounced", delay_ms=None):
        """Validate, clamp, store, and announce one setting."""
        entry = SETTING_SPECS[key]
        normalized = coerce(key, value)
        if entry.kind in {"list", "dict"}:
            normalized = deepcopy(normalized)
        if key in self._settings and self._settings[key] == normalized:
            return normalized
        dict.__setitem__(self._settings, key, normalized)
        self.changed.emit(entry.domain, key)
        self._request_save(save, delay_ms)
        return normalized

    def update(self, key, mutator, *, save="debounced", delay_ms=None):
        """Apply ``mutator`` to a copy of a list or dictionary setting."""
        value = deepcopy(self.get(key))
        if not isinstance(value, (dict, list)):
            raise SettingsValidationError(f"{key} is not a container")
        replacement = mutator(value)
        if replacement is not None:
            value = replacement
        return self.set(key, value, save=save, delay_ms=delay_ms)

    def apply(self, values, *, save="immediate"):
        """Validate and apply several preference/content keys with one save."""
        if not isinstance(values, dict):
            raise SettingsValidationError("settings import must be a dictionary")
        normalized = {}
        for key, value in values.items():
            entry = SETTING_SPECS.get(key)
            if (entry is None or entry.lifecycle not in {PREFERENCE, CONTENT}
                    or entry.secret):
                continue
            normalized[key] = coerce(key, value)
        changed = []
        for key, value in normalized.items():
            if key in self._settings and self._settings[key] == value:
                continue
            dict.__setitem__(self._settings, key, deepcopy(value) if isinstance(value, (dict, list)) else value)
            changed.append(key)
            self.changed.emit(SETTING_SPECS[key].domain, key)
        if changed:
            self._request_save(save)
        return changed

    def reset_preview(self, domain=None):
        """Return ``(key, current, default)`` for preferences that would change."""
        changes = []
        for key, entry in SETTING_SPECS.items():
            if entry.lifecycle != PREFERENCE:
                continue
            if domain is not None and entry.domain != domain:
                continue
            default = default_for(key)
            if key in self._settings and self._settings[key] != default:
                changes.append((key, deepcopy(self._settings[key]), default))
        return changes

    def reset(self, domain=None, *, save="debounced"):
        """Reset preference keys in ``domain`` (or all) to their defaults.

        Content is preserved, and session/UI or derived state is ignored. The
        returned list names the keys that changed.
        """
        changed = []
        for key, entry in SETTING_SPECS.items():
            if entry.lifecycle != PREFERENCE:
                continue
            if domain is not None and entry.domain != domain:
                continue
            value = default_for(key)
            if key in self._settings and self._settings[key] == value:
                continue
            dict.__setitem__(self._settings, key, value)
            changed.append(key)
            self.changed.emit(entry.domain, key)
        if changed:
            self._request_save(save)
        return changed

    def export(self, include="preferences"):
        """Return a deep-copied, non-secret settings snapshot.

        ``include`` accepts ``"preferences"``, ``"content"``, or ``"all"``.
        Session/UI and derived keys are never exported here.
        """
        if include == "preferences":
            lifecycles = {PREFERENCE}
        elif include == "content":
            lifecycles = {CONTENT}
        elif include == "all":
            lifecycles = {PREFERENCE, CONTENT}
        else:
            raise ValueError(f"unsupported export scope: {include}")
        return {
            key: deepcopy(self._settings[key])
            for key, entry in SETTING_SPECS.items()
            if entry.lifecycle in lifecycles
            and not entry.secret
            and key in self._settings
        }

    def _request_save(self, mode, delay_ms=None):
        if mode not in SAVE_MODES:
            raise ValueError(f"unsupported save mode: {mode}")
        if mode == "none":
            return
        if mode == "immediate":
            if self._save is not None:
                self._save()
            return
        if self._schedule is not None:
            self._schedule(DEFAULT_DEBOUNCE_MS if delay_ms is None else int(delay_ms))

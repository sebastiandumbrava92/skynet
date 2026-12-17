"""Public state-view surface shared by feature adapters and the window.

The window still owns live session state. These mixins keep the private
attribute names in one place and expose a stable public vocabulary to feature
code so call sites do not rely on ``getattr(host, "_...")``.
"""

from __future__ import annotations

from typing import Any

_FEATURES = (
    "workspace_feature",
    "product_feature",
    "shell_feature",
    "dashboard_feature",
    "chat_page_feature",
    "chat_runtime_feature",
    "history_feature",
    "recents_feature",
    "connections_feature",
    "models_feature",
    "agent_feature",
    "settings_feature",
    "prompts_feature",
    "usage_feature",
)

_STATE_FIELDS = (
    "closing",
    "written_files_model",
    "opencode_compactions",
    "activity_events",
    "connection_choices_signature",
    "project_choices_signature",
    "recovery_snapshot",
    "deferred_save_timer",
    "product_ready",
    "notified_chat_id",
    "dashboard_dismissed_at",
    "dashboard_dismissed_chats",
    "dashboard_inline_open",
    "dashboard_inline_drafts",
    "dashboard_card_drafts",
    "dashboard_dirty",
    "stream_rate_timer",
    "stream_render_timer",
    "dirty_stream_ids",
    "inbox_cancel_workers",
    "chat_workspace_opened",
    "saved_prompts_popup",
    "saved_prompts_scroll",
    "saved_prompts_body",
    "saved_prompt_entry",
    "model_combo_profile_id",
    "model_combo_signature",
    "app_tray",
    "drafts",
    "context_drafts",
)


class FeatureRefs:
    """Expose the composed feature objects through one public vocabulary."""

    __slots__ = ()

    _window: Any


def _feature_property(name: str) -> property:
    def getter(self):
        return getattr(self._window, name)

    return property(getter)


for _name in _FEATURES:
    setattr(FeatureRefs, _name, _feature_property(_name))


class WindowStateAliases:
    """Map legacy private window state to public property names."""

    __slots__ = ()

    def _state_target(self):
        return getattr(self, "_window", self)

    @property
    def window(self):
        return self._state_target()

    def _state_get(self, name: str, default=None):
        # Prefer a state adapter's existing explicit property, then the window.
        if hasattr(self, name):
            return getattr(self, name)
        return getattr(self._state_target(), name, default)

    def _state_set(self, name: str, value) -> None:
        if hasattr(type(self), name) or name in getattr(self, "__dict__", {}):
            setattr(self, name, value)
            return
        setattr(self._state_target(), name, value)


def _state_property(name: str) -> property:
    private = "_" + name

    def getter(self):
        return self._state_get(private)

    def setter(self, value):
        self._state_set(private, value)

    return property(getter, setter)


for _name in _STATE_FIELDS:
    setattr(WindowStateAliases, _name, _state_property(_name))

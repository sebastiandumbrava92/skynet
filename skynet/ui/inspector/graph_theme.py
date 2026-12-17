"""Adapt Skynet's theme module to the canvas token vocabulary."""

from __future__ import annotations

from skynet.ui.shared import theme as skynet_theme

_CANVAS_KEYS = {
    "map_bg": "canvas",
    "graph_dot": "border",
    # One elevation step above the canvas keeps cards distinct in light themes
    # where surface_alt can be the same value as the canvas.
    "node_bg": "surface",
    # graphcore asks for this separate hover token; without an explicit mapping
    # ``color()`` would fall back to the dark default palette and paint the card
    # black, which makes light-theme hover text unreadable. ``surface_raised``
    # is the palette's next elevation step in both modes.
    "node_bg_hover": "surface_raised",
    "node_border": "border",
    "node_border_hover": "border_strong",
    "graph_label_bg": "surface",
    "graph_label_border": "border",
}

# Graph accents start from a stable semantic hue and are pulled toward the
# active theme's matching palette token. A monochrome theme therefore gets
# muted, near-neutral accents, while a chromatic theme tints the graph with its
# own family instead of showing the same pastels everywhere.
_THEME_TINT = 0.55
# Status is a stronger signal than a node kind, so keep a little more of the
# original semantic hue when the theme token is neutral or very light.
_STATE_TINT = 0.45

# Dark themes use light pastels; light themes need darker variants so the same
# accents remain readable on the card fill and on edge labels.
_DARK_KIND_COLORS = {
    "prompt": "#9fb6c9",
    "assistant": "#a5bb87",
    "agent": "#9fb0c2",
    "action_group": "#b0a6c9",
    "diff": "#c9a0a0",
}
_LIGHT_KIND_COLORS = {
    "prompt": "#3d6178",
    "assistant": "#4f6b3b",
    "agent": "#445d73",
    "action_group": "#665a86",
    "diff": "#8a4b4b",
}

_DARK_TOOL_COLORS = {
    "read": "#9fb6c9",
    "search": "#93b7ac",
    "edit": "#c9a0a0",
    "shell": "#c3a578",
    "subagent": "#a89bc6",
    "question": "#a5bb87",
    "tool": "#b0a6c9",
}
_LIGHT_TOOL_COLORS = {
    "read": "#3d6178",
    "search": "#356b5c",
    "edit": "#8a4b4b",
    "shell": "#7a5a24",
    "subagent": "#665a86",
    "question": "#4f6b3b",
    "tool": "#5f5480",
}

_DARK_CATEGORY_COLORS = {
    "sequence": "#9fb6c9",
    "state": "#c3a578",
    "work": "#93b7ac",
    "other": "#a6a6a6",
}
_LIGHT_CATEGORY_COLORS = {
    "sequence": "#3d6178",
    "state": "#7a5a24",
    "work": "#356b5c",
    "other": "#5a5a5a",
}

# Status is orthogonal to the kind/tool palette: a failed Shell action should
# read as failed before it reads as a shell action. These hues stay legible on
# the card fill in both modes and mirror the pastel/saturated split used above.
_DARK_STATE_COLORS = {
    "failed": "#d99a9a",
    "denied": "#d99a9a",
    "disconnected": "#d99a9a",
    "cancelled": "#b9b1a0",
    "waiting": "#d6bd8a",
    "awaiting_approval": "#d6bd8a",
    "waiting_for_approval": "#d6bd8a",
    "running": "#8fb7ad",
    "streaming": "#8fb7ad",
    "starting": "#8fb7ad",
    "background": "#8fb7ad",
}
_LIGHT_STATE_COLORS = {
    "failed": "#a24b4b",
    "denied": "#a24b4b",
    "disconnected": "#a24b4b",
    "cancelled": "#6b6254",
    "waiting": "#7a5a24",
    "awaiting_approval": "#7a5a24",
    "waiting_for_approval": "#7a5a24",
    "running": "#356b5c",
    "streaming": "#356b5c",
    "starting": "#356b5c",
    "background": "#356b5c",
}
_STATE_ALIASES = {
    "error": "failed",
    "errored": "failed",
    "awaiting": "waiting",
    "waiting_for_input": "waiting",
    "pending": "waiting",
    "active": "running",
    "live": "running",
}

_KIND_TOKENS = {
    "prompt": "info",
    "assistant": "success",
    "agent": "accent_alt",
    "action_group": "accent",
    "diff": "warning",
}
_TOOL_TOKENS = {
    "read": "info",
    "search": "success",
    "edit": "danger",
    "shell": "warning",
    "subagent": "accent_alt",
    "question": "success",
    "tool": "accent",
}
_CATEGORY_TOKENS = {
    "sequence": "info",
    "state": "warning",
    "work": "success",
    "other": "text_muted",
}
_STATE_TOKENS = {
    "failed": "danger",
    "denied": "danger",
    "disconnected": "danger",
    "cancelled": "text_muted",
    "waiting": "warning",
    "awaiting_approval": "warning",
    "waiting_for_approval": "warning",
    "running": "info",
    "streaming": "info",
    "starting": "info",
    "background": "info",
}


def _channels(hex_color: str) -> tuple[int, int, int]:
    value = str(hex_color or "").lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        return (128, 128, 128)
    try:
        return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4))
    except ValueError:
        return (128, 128, 128)


def _mix(base: str, tint: str, amount: float) -> str:
    base_rgb = _channels(base)
    tint_rgb = _channels(tint)
    blended = tuple(
        round(start + (end - start) * amount)
        for start, end in zip(base_rgb, tint_rgb, strict=False)
    )
    return "#" + "".join(f"{channel:02x}" for channel in blended)


def _relative_luminance(hex_color: str) -> float:
    channels = [channel / 255.0 for channel in _channels(hex_color)]
    linear = [
        channel / 12.92 if channel <= 0.04045
        else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast_ratio(first: str, second: str) -> float:
    first_luminance = _relative_luminance(first)
    second_luminance = _relative_luminance(second)
    return (
        (max(first_luminance, second_luminance) + 0.05)
        / (min(first_luminance, second_luminance) + 0.05)
    )


def _contrast_safe(color: str, background: str, minimum: float = 3.0) -> str:
    """Keep blended accents readable on the active card surface."""
    if _contrast_ratio(color, background) >= minimum:
        return color
    target = "#ffffff" if _relative_luminance(background) < 0.5 else "#000000"
    for step in range(1, 21):
        candidate = _mix(color, target, step / 20.0)
        if _contrast_ratio(candidate, background) >= minimum:
            return candidate
    return target


class GraphTheme:
    """Small adapter that reads the active Skynet theme on every call."""

    def color(self, key: str) -> str:
        source = _CANVAS_KEYS.get(key, key)
        # Read the live palette directly instead of copying it on every paint
        # call. The graph asks for these tokens many times per card.
        values = skynet_theme.THEMES.get(skynet_theme.theme_name(), {})
        if source in values:
            return str(values[source])
        # Never fall through to Graphite for an unknown canvas token. A future
        # graphcore key should degrade to the active theme's muted text rather
        # than a hard-coded dark colour in a light theme.
        return str(
            values.get("text_muted")
            or values.get("text")
            or "#808080"
        )

    def is_dark(self) -> bool:
        return bool(skynet_theme.is_dark_theme())

    def _accent(self, base: str, token: str, amount: float = _THEME_TINT) -> str:
        tinted = _mix(base, self.color(token), amount)
        return _contrast_safe(tinted, self.color("node_bg"))

    def kind_color(self, kind: str) -> str:
        palette = _DARK_KIND_COLORS if self.is_dark() else _LIGHT_KIND_COLORS
        base = palette.get(str(kind))
        if base is None:
            return self.color("text_muted")
        return self._accent(base, _KIND_TOKENS.get(str(kind), "text_muted"))

    def tool_color(self, kind: str) -> str:
        palette = _DARK_TOOL_COLORS if self.is_dark() else _LIGHT_TOOL_COLORS
        base = palette.get(str(kind))
        if base is None:
            return self.color("text_muted")
        return self._accent(base, _TOOL_TOKENS.get(str(kind), "text_muted"))

    def category_color(self, category: str) -> str:
        palette = (
            _DARK_CATEGORY_COLORS
            if self.is_dark() else _LIGHT_CATEGORY_COLORS
        )
        base = palette.get(str(category))
        if base is None:
            return self.color("text_muted")
        return self._accent(
            base, _CATEGORY_TOKENS.get(str(category), "text_muted"))

    def state_color(self, state: str, default: str = "") -> str:
        """Return a semantic accent for a live/failed/waiting state.

        Unknown and neutral states fall back to ``default`` so completed cards
        keep their kind/tool identity.
        """
        key = str(state or "").strip().lower()
        key = _STATE_ALIASES.get(key, key)
        palette = (
            _DARK_STATE_COLORS if self.is_dark() else _LIGHT_STATE_COLORS
        )
        base = palette.get(key)
        if base is None:
            return default
        return self._accent(
            base, _STATE_TOKENS.get(key, "text_muted"), _STATE_TINT)

    def node_color(self, node) -> str:
        meta = getattr(node, "meta", None)
        meta = meta if isinstance(meta, dict) else {}
        kind = str(getattr(node, "kind", "") or "")
        if kind == "action_group":
            return self.tool_color(str(meta.get("group_kind") or "tool"))
        return self.kind_color(kind)

"""Card presentation for the Skynet chat action graph."""

from __future__ import annotations

from typing import ClassVar

from graphcore.ui.presenter import BasePresenter, CardContent
from skynet.graph.build import TOOL_ACCENTS, format_tokens
from skynet.graph.expansion import group_expanded

TOOL_TILES: ClassVar[dict[str, str]] = {
    "reasoning": "TH",
    "read": "READ",
    "search": "FIND",
    "edit": "EDIT",
    "shell": "SH",
    "subagent": "SUB",
    "question": "ASK",
    "tool": "TOOL",
}


def _first_line(value, limit: int = 84) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def _clock(value) -> str:
    from datetime import datetime

    try:
        timestamp = float(value or 0)
        if timestamp <= 0:
            return ""
        return datetime.fromtimestamp(timestamp).strftime("%H:%M:%S")
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def _short_model(value: str) -> str:
    text = str(value or "").strip()
    return text.rsplit("/", 1)[-1] if "/" in text else text


MAX_DETAIL_ROWS = 8
DETAIL_ROW_HEIGHT = 16.0
GROUP_BASE_HEIGHT = 92.0


def action_detail_rows(meta) -> tuple[str, ...]:
    """Return the member rows shown when an action group is zoomed open."""
    if not group_expanded(meta):
        return ()
    members = meta.get("members") or []
    rows = []
    for member in members[:MAX_DETAIL_ROWS]:
        if not isinstance(member, dict):
            continue
        rows.append(" · ".join(part for part in (
            str(member.get("name") or ""),
            str(member.get("target") or ""),
            str(member.get("state") or ""),
            str(member.get("duration") or ""),
        ) if part))
    remaining = max(0, len(members) - MAX_DETAIL_ROWS)
    if remaining:
        rows.append(f"+{remaining} more")
    return tuple(row for row in rows if row)


class ChatGraphPresenter(BasePresenter):
    """Card content for prompts, agent hubs, action groups, and diffs."""

    TOOL_TILES: ClassVar[dict[str, str]] = TOOL_TILES

    def __init__(self, theme=None):
        super().__init__()
        self.theme = theme

    def _kind_accent(self, kind: str, fallback: str) -> str:
        color = getattr(self.theme, "kind_color", None)
        return str(color(kind)) if callable(color) else fallback

    def _tool_accent(self, kind: str, fallback: str) -> str:
        color = getattr(self.theme, "tool_color", None)
        return str(color(kind)) if callable(color) else fallback

    def _status_color(self, meta) -> str:
        """Return a semantic outline colour for live, waiting, or failed cards."""
        state = str(
            (meta or {}).get("state") or (meta or {}).get("status") or "")
        color = getattr(self.theme, "state_color", None)
        if not callable(color):
            return ""
        return str(color(state, ""))

    def _state_accent(self, meta, fallback: str) -> str:
        """Prefer a semantic state accent for live and failing cards."""
        return self._status_color(meta) or fallback

    def size(self, node) -> tuple[float, float]:
        if node.kind == "action_group":
            meta = node.meta if isinstance(node.meta, dict) else {}
            rows = len(action_detail_rows(meta))
            if rows:
                return (
                    250.0,
                    GROUP_BASE_HEIGHT + rows * DETAIL_ROW_HEIGHT)
        return {
            "prompt": (230.0, 98.0),
            "assistant": (230.0, 98.0),
            "agent": (250.0, 108.0),
            "action_group": (210.0, 90.0),
            "diff": (210.0, 88.0),
        }.get(node.kind, (210.0, 90.0))

    def card(self, node, *, degree: int = 0, graph=None) -> CardContent:
        meta = node.meta if isinstance(node.meta, dict) else {}
        accent = str(meta.get("accent") or "")

        if node.kind == "prompt":
            footer = " · ".join(part for part in (
                str(meta.get("turn_label") or f"Turn {meta.get('turn', '?')}"),
                _clock(meta.get("created")),
            ) if part)
            return CardContent(
                title="You",
                subtitle=_first_line(meta.get("content")),
                footer=footer,
                tile="YOU",
                accent=self._kind_accent("prompt", accent or "#9fb6c9"),
                badge="prompt",
                title_size=12,
                subtitle_size=10,
                meta_size=9,
                initials_size=9,
            )

        if node.kind == "assistant":
            footer = " · ".join(part for part in (
                str(meta.get("turn_label") or f"Turn {meta.get('turn', '?')}"),
                _short_model(str(meta.get("model") or "")),
                _clock(meta.get("created")),
            ) if part)
            return CardContent(
                title="Assistant",
                subtitle=_first_line(meta.get("content")),
                footer=footer,
                tile="AI",
                accent=self._kind_accent("assistant", accent or "#a5bb87"),
                badge="assistant",
                title_size=12,
                subtitle_size=10,
                meta_size=9,
                initials_size=9,
            )

        if node.kind == "agent":
            turn_label = str(
                meta.get("turn_label") or f"Turn {meta.get('turn', '?')}")
            tokens = int(meta.get("context_tokens") or 0)
            actions = int(meta.get("actions") or 0)
            tools = int(meta.get("tools") or 0)
            status = str(meta.get("status") or "")
            footer_parts = [status] if status else []
            if tokens:
                footer_parts.append(f"ctx {format_tokens(tokens)}")
            footer_parts.append(f"{actions} actions")
            footer_parts.append(f"{tools} tools")
            return CardContent(
                title="Agent",
                subtitle=f"{turn_label} · "
                         f"{_short_model(str(meta.get('model') or ''))}",
                footer=" · ".join(footer_parts),
                tile="AG",
                accent=self._state_accent(
                    meta, self._kind_accent("agent", accent or "#9fb0c2")),
                status_color=self._status_color(meta),
                badge="agent",
                title_size=12,
                subtitle_size=10,
                meta_size=9,
                initials_size=9,
            )

        if node.kind == "action_group":
            kind = str(meta.get("group_kind") or "tool")
            count = int(meta.get("count") or 0)
            target = str(meta.get("target") or "")
            files = meta.get("files") or []
            subtitle = _first_line(target) if target else (
                f"{count} action{'s' if count != 1 else ''}"
            )
            members = meta.get("members") or []
            if meta.get("detail_preview") and not group_expanded(meta) and members:
                first = members[0] if isinstance(members[0], dict) else {}
                name = str(first.get("name") or "").strip()
                detail = _first_line(
                    first.get("target") or first.get("output") or "")
                if name and name.casefold() != str(
                        node.display_name or "").strip().casefold():
                    preview = " · ".join(part for part in (name, detail) if part)
                else:
                    preview = detail
                if preview:
                    subtitle = preview
            state = str(meta.get("state") or "")
            footer = " · ".join(part for part in (
                state,
                f"{count} action{'s' if count != 1 else ''}",
                (f"{len(files)} file{'s' if len(files) != 1 else ''}"
                 if files else ""),
            ) if part)
            return CardContent(
                title=node.display_name,
                subtitle=subtitle,
                footer=footer,
                tile=self.TOOL_TILES.get(kind, "TOOL"),
                accent=self._state_accent(
                    meta,
                    self._tool_accent(
                        kind, accent or TOOL_ACCENTS.get(kind, "#b0a6c9"))),
                status_color=self._status_color(meta),
                badge=kind,
                title_size=12,
                subtitle_size=10,
                meta_size=9,
                initials_size=8,
                details=action_detail_rows(meta),
            )

        if node.kind == "diff":
            additions = int(meta.get("additions") or 0)
            deletions = int(meta.get("deletions") or 0)
            delta = (
                f"+{additions} / -{deletions}"
                if additions or deletions else "modified"
            )
            version = int(meta.get("version") or 1)
            count = int(meta.get("version_count") or 1)
            expanded = bool(meta.get("stack_expanded"))
            if count > 1:
                stack = (
                    f"v{version} of {count} ▴" if expanded
                    else f"v{version} · {count} versions ▾"
                )
            else:
                stack = f"v{version}"
            return CardContent(
                title=node.display_name,
                subtitle=delta,
                footer=f"{stack} · {_clock(meta.get('created'))}",
                tile="DIFF",
                accent=self._kind_accent("diff", accent or "#c9a0a0"),
                badge="diff",
                title_size=11,
                subtitle_size=10,
                meta_size=9,
                initials_size=8,
            )

        return super().card(node, degree=degree, graph=graph)

    def matches(self, node, query: str) -> bool:
        matcher = getattr(node, "matches", None)
        if callable(matcher):
            return bool(matcher(query))
        return super().matches(node, query)

    def tooltip(self, node) -> str:
        meta = node.meta if isinstance(node.meta, dict) else {}
        turn_label = str(
            meta.get("turn_label") or f"Turn {meta.get('turn', '?')}")
        if node.kind == "assistant":
            return (
                f"Assistant · {turn_label}\n"
                f"Model: {meta.get('model') or 'unknown'}\n"
                f"{str(meta.get('content') or '')[:600]}"
            )
        if node.kind == "agent":
            return (
                f"Agent · {turn_label}\n"
                f"Model: {meta.get('model') or 'unknown'}\n"
                f"Context: {format_tokens(int(meta.get('context_tokens') or 0))} tokens\n"
                f"Actions: {meta.get('actions', 0)} · tools: {meta.get('tools', 0)}"
            )
        if node.kind == "action_group":
            members = meta.get("members") or []
            lines = [node.display_name]
            for member in members[:6]:
                lines.append(" · ".join(part for part in (
                    str(member.get("name") or ""),
                    str(member.get("target") or ""),
                    str(member.get("state") or ""),
                ) if part))
            if len(members) > 6:
                lines.append(f"+{len(members) - 6} more")
            return "\n".join(lines)
        if node.kind == "diff":
            return (
                f"{meta.get('path') or node.display_name}\n"
                f"+{meta.get('additions', 0)} / -{meta.get('deletions', 0)}\n"
                f"Version {meta.get('version', 1)} of {meta.get('version_count', 1)}\n"
                "Click to inspect · click the version footer, double-click, "
                "or right-click to expand or collapse the stack."
            )
        return str(
            meta.get("content") or meta.get("text") or node.display_name)[:700]

"""Build a graphcore timeline from Skynet chat data.

This module is Qt-free. It consumes the same ``chat`` and ``messages`` shapes
used by storage and the Inspect window, and returns a plain graphcore ``Graph``.
"""

from __future__ import annotations

from collections.abc import Mapping

from graphcore.model.graph import Graph

from .build_edges import _add_causal_edges, _connect_top_rail
from .build_events import (
    GROUP_LABELS as GROUP_LABELS,
)
from .build_events import (
    GROUP_ORDER as GROUP_ORDER,
)
from .build_events import (
    _assistant_state as _assistant_state,
)
from .build_events import (
    _duration as _duration,
)
from .build_events import (
    _file_paths as _file_paths,
)
from .build_events import (
    _format_time as _format_time,
)
from .build_events import (
    _group_state as _group_state,
)
from .build_events import (
    _message_events as _message_events,
)
from .build_events import (
    _message_events_for_message as _message_events_for_message,
)
from .build_events import (
    _provisional_message as _provisional_message,
)
from .build_events import (
    _reply_content as _reply_content,
)
from .build_events import (
    _same_text as _same_text,
)
from .build_events import (
    _steps_digest as _steps_digest,
)
from .build_events import (
    _text as _text,
)
from .build_events import (
    _thinking_steps as _thinking_steps,
)
from .build_events import (
    _tool_events as _tool_events,
)
from .build_events import (
    _turn_metadata as _turn_metadata,
)
from .build_events import (
    format_tokens as format_tokens,
)
from .build_events import (
    request_signature as request_signature,
)
from .build_events import (
    request_text as request_text,
)
from .build_nodes import (
    _add_diff_nodes as _add_diff_nodes,
)
from .build_nodes import (
    _add_segment_action_groups as _add_segment_action_groups,
)
from .build_nodes import (
    _attach_subagent_actions as _attach_subagent_actions,
)
from .build_nodes import (
    _build_segment_hubs as _build_segment_hubs,
)
from .build_nodes import (
    _project_events,
)
from .build_segments import (
    _collect_segments,
)
from .build_segments import (
    _collect_subagents as _collect_subagents,
)
from .layout import layout_conversation
from .profile import CHAT_PROFILE

TOOL_ACCENTS = {
    "read": "#9fb6c9",
    "search": "#93b7ac",
    "edit": "#c9a0a0",
    "shell": "#c3a578",
    "subagent": "#a89bc6",
    "question": "#a5bb87",
    "tool": "#b0a6c9",
}


def build_chat_graph(chat: dict, messages: list[dict], *,
                     name: str = "", request: Mapping | None = None,
                     message_offset: int = 0) -> Graph:
    """Return a milestone-hub graph for one Skynet conversation.

    ``message_offset`` lets a paged caller build a recent window while keeping
    absolute message indices, so graph activation still targets the real chat
    message rather than an index relative to the window.
    """
    chat = chat if isinstance(chat, dict) else {}
    messages = [message for message in messages if isinstance(message, dict)]
    request = request if isinstance(request, Mapping) else None
    provisional = _provisional_message(chat, request)
    if provisional is not None:
        messages = [*messages, provisional]
    project_root = str(chat.get("project_root") or "")
    title = str(chat.get("title") or name or "Conversation").strip()
    graph = Graph(
        name=title,
        description="Milestone hubs with action clouds and file-diff stacks.",
        profile=CHAT_PROFILE,
    )

    first_index = max(0, int(message_offset or 0))
    turn_prefix = "Recent turn" if first_index else "Turn"
    events, segment_replies, segment_assistant, segment_turn = _collect_segments(
        messages, chat, first_index
    )
    subagents, children_by_parent = _collect_subagents(chat, request)
    turn_meta = _turn_metadata(messages, chat)

    (
        prompts_by_turn,
        actions_by_segment,
        action_call_segments,
        action_call_sequences,
        action_call_message_index,
        diff_latest_by_segment,
    ) = _project_events(
        graph, chat, events, project_root, turn_prefix, children_by_parent
    )
    _attach_subagent_actions(
        subagents,
        actions_by_segment,
        segment_turn,
        segment_replies,
        action_call_segments,
        action_call_sequences,
        action_call_message_index,
    )
    segment_order, assistant_by_segment = _build_segment_hubs(
        graph,
        chat,
        turn_prefix,
        turn_meta,
        prompts_by_turn,
        actions_by_segment,
        segment_replies,
        segment_assistant,
        segment_turn,
        diff_latest_by_segment,
    )
    _connect_top_rail(
        graph, prompts_by_turn, segment_turn, segment_order, assistant_by_segment
    )
    _add_causal_edges(graph)

    layout_conversation(graph)
    return graph

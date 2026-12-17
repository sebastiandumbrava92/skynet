"""Graph node building for the chat action graph builder."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from graphcore.model.graph import Graph, stable_id
from skynet.domain.changes import is_successful_change
from skynet.graph.build_events import (
    GROUP_LABELS,
    GROUP_ORDER,
    _diff_from_event,
    _file_paths,
    _format_time,
    _group_state,
    _normalize_path,
    _text,
    _tool_kind,
    _tool_target,
)


def _add_diff_nodes(
    graph: Graph,
    chat: dict,
    event: dict,
    event_data: dict,
    files: list[str],
    call_id: str,
    turn_index: int,
    turn_prefix: str,
    segment_index: int,
    seq: int,
    diff_versions: Counter,
    diff_last: dict[str, str],
    diff_latest_by_segment: dict[int, dict[str, str]],
) -> None:
    """Create file-diff nodes and evolution edges for one successful edit event."""
    if str(event_data.get("name") or "") == "patch":
        # Multi-file patch paths are not projected by the Files tab yet.
        return
    if not is_successful_change(
            event_data.get("metadata"), event_data.get("state")):
        # A failed, denied, or no-op edit is an attempt, not a file
        # revision. The action group still records its terminal state.
        return
    diff_text, additions, deletions = _diff_from_event(event_data)
    diff_identity = call_id or f"{event.get('message_index')}:{seq}"
    for path in files:
        diff_versions[path] += 1
        version = diff_versions[path]
        diff_id = stable_id(
            "diff",
            f"{chat.get('id')}:{diff_identity}:{path}:{version}",
        )
        graph.add_node(
            "diff",
            Path(path).name or path,
            id=diff_id,
            address=path,
            role="File diff",
            source="Skynet history",
            notes=diff_text[:6000],
            meta={
                "kind": "diff",
                "path": path,
                "turn": turn_index,
                "turn_label": f"{turn_prefix} {turn_index}",
                "segment": segment_index,
                "sequence": seq,
                "version": version,
                "additions": additions,
                "deletions": deletions,
                "diff": diff_text[:6000],
                "duration": str(event.get("duration") or ""),
                "created": event.get("created"),
                "message_index": event.get("message_index"),
                "event_id": call_id,
            },
        )
        previous = diff_last.get(path)
        if previous:
            graph.add_edge(
                previous,
                diff_id,
                "evolves",
                meta={
                    "cross_turn": (
                        int(graph.nodes[previous].meta.get("turn") or 0)
                        != turn_index
                    )
                },
                edge_id=stable_id("edge", f"{previous}:evolves:{diff_id}"),
            )
        diff_latest_by_segment.setdefault(segment_index, {})[path] = diff_id
        diff_last[path] = diff_id


def _project_events(
    graph: Graph,
    chat: dict,
    events: list[dict],
    project_root: str,
    turn_prefix: str,
    children_by_parent: dict[str, list[str]],
) -> tuple[
    dict[int, str],
    dict[int, list[dict]],
    dict[str, int],
    dict[str, int],
    dict[str, object],
    dict[int, dict[str, str]],
]:
    """Project prompt, thinking, tool, and file-diff events onto the graph."""
    prompts_by_turn: dict[int, str] = {}
    actions_by_segment: dict[int, list[dict]] = {}
    action_call_segments: dict[str, int] = {}
    action_call_sequences: dict[str, int] = {}
    action_call_message_index: dict[str, object] = {}
    diff_versions: Counter = Counter()
    diff_last: dict[str, str] = {}
    diff_latest_by_segment: dict[int, dict[str, str]] = {}

    for event in events:
        kind = event["kind"]
        seq = int(event.get("sequence") or 0)
        turn_index = int(event.get("turn") or 0)
        segment_index = int(event.get("segment") or 0)

        if kind == "prompt":
            prompt_index = event.get("message_index")
            prompt_identity = (
                prompt_index if prompt_index is not None else seq)
            node = graph.add_node(
                "prompt",
                "You",
                id=stable_id(
                    "event", f"{chat.get('id')}:prompt:{prompt_identity}"),
                role="Prompt",
                source="Skynet history",
                notes=_text(event.get("text"))[:4000],
                last_seen=_format_time(event.get("created")),
                meta={
                    "kind": "prompt",
                    "turn": turn_index,
                    "turn_label": f"{turn_prefix} {turn_index}",
                    "segment": segment_index,
                    "sequence": seq,
                    "content": _text(event.get("text")),
                    "created": event.get("created"),
                    "message_index": event.get("message_index"),
                },
            )
            prompts_by_turn[turn_index] = node.id
            continue

        if kind == "thinking":
            actions_by_segment.setdefault(segment_index, []).append({
                "kind": "reasoning",
                "name": "Thinking",
                "target": "",
                "state": "complete",
                "duration": str(event.get("duration") or ""),
                "output": _text(event.get("text")),
                "files": [],
                "sequence": seq,
                "created": event.get("created"),
                "call_id": "",
                "event_id": "",
                "message_index": event.get("message_index"),
            })
            continue

        if kind != "tool":
            continue

        event_data = event.get("event")
        event_data = event_data if isinstance(event_data, dict) else {}
        tool_name = str(event_data.get("name") or event_data.get("kind") or "tool")
        tool_kind = _tool_kind(tool_name, str(event_data.get("kind") or ""))
        target = _tool_target(event_data)
        files = []
        for path in _file_paths(event_data):
            path = _normalize_path(path, project_root)
            if path and path not in files:
                files.append(path)
        call_id = str(event_data.get("id") or event_data.get("call_id") or "")
        if call_id:
            action_call_segments[call_id] = segment_index
            action_call_sequences[call_id] = seq
            action_call_message_index[call_id] = event.get("message_index")
        if tool_kind == "subagent" and call_id in children_by_parent:
            # Child sessions are projected from ``subagents`` below. Keeping
            # the spawn tool call as well would double-count the subagent and
            # make "Open subagent" target the parent call id instead of the
            # child session.
            continue
        actions_by_segment.setdefault(segment_index, []).append({
            "kind": tool_kind,
            "name": tool_name,
            "target": target,
            "state": str(event_data.get("state") or ""),
            "duration": str(event.get("duration") or ""),
            "output": _text(event_data.get("output")),
            "files": files,
            "sequence": seq,
            "created": event.get("created"),
            "call_id": call_id,
            "event_id": call_id,
            "message_index": event.get("message_index"),
        })
        if tool_kind == "edit" and files:
            _add_diff_nodes(
                graph, chat, event, event_data, files, call_id, turn_index,
                turn_prefix, segment_index, seq, diff_versions, diff_last,
                diff_latest_by_segment,
            )

    diffs_by_path: dict[str, list] = {}
    for node in graph.nodes.values():
        if node.kind == "diff" and node.meta.get("path"):
            diffs_by_path.setdefault(str(node.meta["path"]), []).append(node)
    for nodes in diffs_by_path.values():
        count = len(nodes)
        for node in nodes:
            node.meta["version_count"] = count
            node.meta["stack_expanded"] = False

    return (
        prompts_by_turn,
        actions_by_segment,
        action_call_segments,
        action_call_sequences,
        action_call_message_index,
        diff_latest_by_segment,
    )


def _attach_subagent_actions(
    subagents: dict[str, dict],
    actions_by_segment: dict[int, list[dict]],
    segment_turn: dict[int, int],
    segment_replies: dict[int, dict],
    action_call_segments: dict[str, int],
    action_call_sequences: dict[str, int],
    action_call_message_index: dict[str, object],
) -> None:
    """Attach subagent child sessions to their parent call's segment."""
    latest_segment = max(
        set(segment_turn) | set(segment_replies) | set(actions_by_segment),
        default=0,
    )
    for session_id, state in subagents.items():
        parent_call = str(state.get("parent_call_id") or "")
        child_segment = action_call_segments.get(parent_call)
        if child_segment is None:
            # Never attach an orphaned child to a guessed early turn. The
            # newest segment is the safest available context.
            child_segment = latest_segment
        child_sequence = action_call_sequences.get(parent_call)
        if child_sequence is None:
            child_sequence = max(
                (int(action.get("sequence") or 0)
                 for action in actions_by_segment.get(child_segment, [])),
                default=1,
            ) + 1
        actions_by_segment.setdefault(child_segment, []).append({
            "kind": "subagent",
            "name": str(state.get("title") or "Subagent"),
            "target": str(state.get("agent") or ""),
            "state": str(state.get("status") or ""),
            "duration": "",
            "output": _text(state.get("content")),
            "files": [],
            "sequence": child_sequence,
            "created": state.get("started"),
            "call_id": session_id,
            "event_id": parent_call or session_id,
            "message_index": action_call_message_index.get(parent_call),
        })


def _add_segment_action_groups(
    graph: Graph,
    chat: dict,
    agent_id: str,
    actions: list[dict],
    turn_number: int,
    turn_prefix: str,
    segment_index: int,
) -> None:
    """Group actions by kind and connect them to one segment's agent node."""
    by_kind: dict[str, list[dict]] = {}
    for action in actions:
        by_kind.setdefault(action["kind"], []).append(action)
    for kind in GROUP_ORDER:
        members = by_kind.get(kind)
        if not members:
            continue
        group_index = members[0].get("message_index")
        group_identity = (
            group_index if group_index is not None
            else f"{turn_number}:{segment_index}"
        )
        group_id = stable_id(
            "group",
            f"{chat.get('id')}:{group_identity}:{segment_index}:{kind}",
        )
        group_files = sorted({
            path for member in members for path in member.get("files", [])
        })
        group_state = _group_state(members)
        graph.add_node(
            "action_group",
            GROUP_LABELS.get(kind, kind.title()),
            id=group_id,
            status=group_state,
            role="Action group",
            source="Skynet history",
            tags=[f"{len(members)} actions"],
            meta={
                "kind": "action_group",
                "group_kind": kind,
                "turn": turn_number,
                "turn_label": f"{turn_prefix} {turn_number}",
                "segment": segment_index,
                "sequence": min(int(member["sequence"]) for member in members),
                "count": len(members),
                "target": str(members[0].get("target") or ""),
                "files": group_files,
                "event_id": str(members[0].get("event_id") or ""),
                "message_index": members[0].get("message_index"),
                "state": group_state,
                "members": [
                    {
                        "name": str(member.get("name") or ""),
                        "target": str(member.get("target") or ""),
                        "state": str(member.get("state") or ""),
                        "duration": str(member.get("duration") or ""),
                        "output": str(member.get("output") or "")[:500],
                        "sequence": int(member.get("sequence") or 0),
                        "event_id": str(member.get("event_id") or ""),
                        "call_id": str(member.get("call_id") or ""),
                        "message_index": member.get("message_index"),
                        "files": list(member.get("files") or []),
                    }
                    for member in members
                ],
            },
        )
        graph.add_edge(
            agent_id,
            group_id,
            "performs",
            edge_id=stable_id("edge", f"{agent_id}:performs:{group_id}"),
        )


def _build_segment_hubs(
    graph: Graph,
    chat: dict,
    turn_prefix: str,
    turn_meta: dict[int, dict],
    prompts_by_turn: dict[int, str],
    actions_by_segment: dict[int, list[dict]],
    segment_replies: dict[int, dict],
    segment_assistant: dict[int, dict],
    segment_turn: dict[int, int],
    diff_latest_by_segment: dict[int, dict[str, str]],
) -> tuple[list[int], dict[int, str]]:
    """Create assistant, agent, action-group, and current-diff edges per segment."""
    assistant_by_segment: dict[int, str] = {}
    segment_order = sorted(
        set(segment_replies) | set(actions_by_segment) | set(segment_turn))
    for segment_index in segment_order:
        actions = actions_by_segment.get(segment_index, [])
        reply = segment_replies.get(segment_index)
        turn_number = int((reply or {}).get("turn") or segment_turn.get(
            segment_index) or 1)
        if not actions and not reply:
            continue
        meta = turn_meta.get(turn_number, {})
        assistant_state = segment_assistant.get(segment_index) or {}
        prompt_id = prompts_by_turn.get(turn_number)
        prompt_node = graph.nodes.get(prompt_id) if prompt_id else None
        if prompt_node is not None:
            sequence = int(prompt_node.meta.get("sequence") or 0)
        elif actions:
            sequence = min(int(action["sequence"]) for action in actions)
        else:
            sequence = 1
        tools = sum(1 for action in actions if action["kind"] not in ("reasoning", "subagent"))
        file_count = len({path for action in actions for path in action.get("files", [])})
        model = str(
            (reply or {}).get("model")
            or assistant_state.get("model")
            or meta.get("model")
            or chat.get("model")
            or "")
        context_tokens = int(
            assistant_state.get("context_tokens")
            or meta.get("context_tokens") or 0)
        context_limit = int(
            assistant_state.get("context_limit")
            or meta.get("context_limit") or 0)
        status = str(
            assistant_state.get("status")
            or meta.get("status")
            or ("complete" if actions else "awaiting"))
        content = str((reply or {}).get("content") or "No visible reply")
        assistant_index = (reply or {}).get("message_index")
        if assistant_index is None:
            assistant_index = assistant_state.get("message_index")
        if assistant_index is None:
            assistant_index = next(
                (action.get("message_index") for action in actions
                 if isinstance(action.get("message_index"), int)),
                None,
            )
        identity = (
            assistant_index if assistant_index is not None
            else f"{turn_number}:{segment_index}"
        )
        assistant_id = stable_id(
            "assistant", f"{chat.get('id')}:message:{identity}")
        graph.add_node(
            "assistant",
            "Assistant",
            id=assistant_id,
            role="Assistant",
            source="Skynet history",
            notes=content[:6000],
            last_seen=_format_time((reply or {}).get("created")),
            meta={
                "kind": "assistant",
                "turn": turn_number,
                "turn_label": f"{turn_prefix} {turn_number}",
                "segment": segment_index,
                "sequence": sequence,
                "content": content,
                "model": model,
                "created": (
                    (reply or {}).get("created")
                    or assistant_state.get("created")),
                "message_index": assistant_index,
            },
        )
        assistant_by_segment[segment_index] = assistant_id
        agent_id = stable_id(
            "agent", f"{chat.get('id')}:message:{identity}")
        graph.add_node(
            "agent",
            "Agent",
            id=agent_id,
            address=model,
            status=status,
            role="Agent",
            source="Skynet history",
            meta={
                "kind": "agent",
                "turn": turn_number,
                "turn_label": f"{turn_prefix} {turn_number}",
                "segment": segment_index,
                "sequence": sequence,
                "model": model,
                "context_tokens": context_tokens,
                "context_limit": context_limit,
                "actions": len(actions),
                "tools": tools,
                "files": file_count,
                "status": status,
                "prompt": str(meta.get("prompt") or ""),
                "created": (
                    assistant_state.get("created") or meta.get("created")),
                "message_index": assistant_index,
            },
        )
        graph.add_edge(
            assistant_id,
            agent_id,
            "executes",
            edge_id=stable_id("edge", f"{assistant_id}:executes:{agent_id}"),
        )
        _add_segment_action_groups(
            graph, chat, agent_id, actions, turn_number, turn_prefix, segment_index,
        )
        for latest_diff in diff_latest_by_segment.get(
                segment_index, {}).values():
            graph.add_edge(
                agent_id,
                latest_diff,
                "current",
                edge_id=stable_id("edge", f"{agent_id}:current:{latest_diff}"),
            )
    return segment_order, assistant_by_segment

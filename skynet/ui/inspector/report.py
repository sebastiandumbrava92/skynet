"""Markdown and JSON report builders for an Inspect snapshot."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from dataclasses import asdict

from skynet.chat import activity_summary
from skynet.ui.inspector.formatting import duration_text as _duration_text
from skynet.ui.inspector.output import strip_ansi
from skynet.ui.inspector.snapshot import activity_snapshot

MAX_OUTPUT = 4000
MAX_PROMPT = 4000


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _integer(value):
    number = _number(value)
    return int(number) if number is not None and number >= 0 else None


def _clip(value, limit):
    text = str(value or "")
    if len(text) <= limit:
        return text
    return text[:limit] + "…"


def _entry_data(entry, redact):
    values = asdict(entry)
    values["label"] = entry.label
    values["subject"] = redact(entry.subject)
    values["result"] = redact(values.get("result") or "")
    values["error"] = redact(values.get("error") or "")
    values["output"] = redact(strip_ansi(
        _clip(values.get("output") or "", MAX_OUTPUT)))
    values["metadata"] = redact(values.get("metadata") or {})
    values["duration"] = entry.duration
    values["state_label"] = entry.state_label
    return values


def _context_rows(chat):
    rows = []
    messages = [message for message in chat.get("messages") or []
                if isinstance(message, dict)]
    ordinal = 0
    for message in messages:
        if message.get("role") != "assistant":
            continue
        # Match the Activity tab: number every assistant message, including
        # ones that recorded no usage metrics.
        ordinal += 1
        metrics = message.get("metrics")
        metrics = metrics if isinstance(metrics, dict) else {}
        context = _integer(metrics.get("context_tokens"))
        if context is None:
            context = _integer(message.get("context_estimate_tokens"))
        if context is None and not metrics:
            continue
        output = _integer(metrics.get("output_tokens"))
        generation = _number(metrics.get("generation_seconds"))
        rows.append({
            "turn": ordinal,
            "model": str(message.get("model") or ""),
            "context": context,
            "context_source": (
                "reported" if _integer(metrics.get("context_tokens")) is not None
                else "estimated" if context is not None else ""),
            "input": _integer(metrics.get("input_tokens")),
            "output": output,
            "cache_read": _integer(metrics.get("cache_read_tokens")),
            "cache_write": _integer(metrics.get("cache_write_tokens")),
            "cost_usd": _number(metrics.get("cost_usd")),
            "tokens_per_second": (
                output / generation if output and generation and generation > 0
                else None),
            "queue_wait_seconds": _number(metrics.get("queue_wait_seconds")),
            "first_token_seconds": _number(metrics.get("first_token_seconds")),
            "generation_seconds": generation,
        })
    return rows


def _subagent_rows(chat, request, subagent_follows=None):
    sources = [chat.get("subagents")]
    if isinstance(request, Mapping):
        sources.append(request.get("subagents"))
    if isinstance(subagent_follows, Mapping):
        sources.append(subagent_follows.get(str(chat.get("id") or "")))
    merged = {}
    for source in sources:
        if not isinstance(source, dict):
            continue
        for session_id, state in source.items():
            if isinstance(session_id, str) and isinstance(state, dict):
                merged[session_id] = state
    rows = []
    for session_id, state in merged.items():
        started = _number(state.get("started"))
        finished = _number(state.get("finished"))
        rows.append({
            "id": session_id,
            "title": str(state.get("title") or "Subagent"),
            "parent_call_id": str(state.get("parent_call_id") or ""),
            "agent": str(state.get("agent") or ""),
            "model": str(state.get("model") or ""),
            "status": str(state.get("status") or "unknown"),
            "started": started,
            "finished": finished,
            "duration": (
                max(0.0, finished - started)
                if started is not None and finished is not None else None),
            "error": str(state.get("error") or ""),
            "truncated": bool(state.get("truncated")),
        })
    rows.sort(key=lambda row: (row["started"] is None, row["started"] or 0.0))
    return rows


def _request_summary(snapshot, redact):
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    data = snapshot.get("data")
    data = data if isinstance(data, dict) else {}
    # Server-reported context nests the payload under ``data`` and may expose
    # either a message list or a bare system/system_prompt field.
    raw_messages = snapshot.get("system_messages")
    if not isinstance(raw_messages, list) or not raw_messages:
        raw_messages = data.get("system_messages") if data else None
    if not isinstance(raw_messages, list) or not raw_messages:
        raw_messages = data.get("messages") if data else None
    system_messages = []
    if isinstance(raw_messages, list):
        for message in raw_messages:
            if not isinstance(message, dict):
                continue
            role = str(message.get("role") or "system")
            if role not in ("system", "developer"):
                continue
            content = message.get("content")
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False, indent=2)
            system_messages.append({
                "role": role,
                "content": redact(_clip(content, MAX_PROMPT)),
            })
    if not system_messages and data:
        for key in ("system", "system_prompt"):
            value = data.get(key)
            if isinstance(value, str) and value:
                system_messages.append({
                    "role": "system",
                    "content": redact(_clip(value, MAX_PROMPT)),
                })
                break
            if (isinstance(value, list)
                    and all(isinstance(part, str) for part in value)):
                system_messages.extend({
                    "role": "system",
                    "content": redact(_clip(part, MAX_PROMPT)),
                } for part in value)
                break
    tools = snapshot.get("tools")
    if not isinstance(tools, list) and data:
        tools = data.get("tools")
    tool_names = []
    if isinstance(tools, list):
        for tool in tools:
            if isinstance(tool, dict):
                name = tool.get("name") or (
                    tool.get("function", {}).get("name")
                    if isinstance(tool.get("function"), dict) else "")
                if name:
                    tool_names.append(str(name))
    attached = snapshot.get("attached_files")
    return {
        "source": str(snapshot.get("source") or ""),
        "provider": str(snapshot.get("provider")
                        or (data.get("provider") if data else "") or ""),
        "model": str(snapshot.get("model")
                     or (data.get("model") if data else "") or ""),
        "system_messages": system_messages,
        "tools": tool_names,
        "attached_files": [str(value) for value in attached or []]
        if isinstance(attached, list) else [],
    }


def build_report_data(chat, request=None, request_id=None, snapshot=None,
                      redact=None, server_tasks=None, subagent_follows=None):
    """Build a JSON-serializable Inspect report."""
    chat = chat if isinstance(chat, dict) else {}
    request = request if isinstance(request, Mapping) else None
    redact = redact or (lambda value: value)
    turns = activity_snapshot(
        chat, request=request, request_id=request_id,
        server_tasks=server_tasks)
    summary = activity_summary(turns)
    return redact({
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "chat": {
            "id": str(chat.get("id") or ""),
            "title": str(chat.get("title") or "Chat"),
            "model": str(chat.get("model") or ""),
            "connection_id": str(chat.get("connection_id") or ""),
            "project_root": str(chat.get("project_root") or ""),
            "opencode_session_id": str(chat.get("opencode_session_id") or ""),
        },
        "summary": {
            "turns": summary.turns,
            "tool_calls": summary.tool_calls,
            "commands": summary.commands,
            "commands_failed": summary.commands_failed,
            "reads": summary.reads,
            "unique_reads": summary.unique_reads,
            "changed_files": summary.changed_files,
            "additions": summary.additions,
            "deletions": summary.deletions,
            "errors": summary.errors,
            "attention": summary.attention,
            "elapsed": summary.elapsed,
        },
        "turns": [{
            "index": turn.index,
            "title": turn.title,
            "model": turn.model,
            "status": turn.status,
            "message_index": turn.message_index,
            "started": turn.started,
            "finished": turn.finished,
            "duration": turn.duration,
            "entries": [_entry_data(entry, redact) for entry in turn.entries],
        } for turn in turns],
        "subagents": redact(_subagent_rows(
            chat, request, subagent_follows=subagent_follows)),
        "request": _request_summary(snapshot, redact),
        "context": _context_rows(chat),
    })


def _subagents_markdown(subagents):
    lines = []
    lines.extend(["## Subagents", ""])
    if not subagents:
        lines.append("No subagent sessions recorded.")
    else:
        for agent in subagents:
            parts = [agent["status"]]
            identity = " · ".join(filter(None, (agent["agent"], agent["model"])))
            if identity:
                parts.append(identity)
            duration = _duration_text(agent["duration"])
            if duration:
                parts.append(duration)
            if agent["parent_call_id"]:
                parts.append(f"parent call {agent['parent_call_id']}")
            lines.append(
                f"- **{agent['title']}** — " + " · ".join(parts))
            if agent["error"]:
                lines.append(f"  - Error: {agent['error']}")
    lines.append("")

    return lines


def build_markdown(chat, request=None, request_id=None, snapshot=None,
                   redact=None, server_tasks=None, subagent_follows=None):
    """Render an Inspect report as Markdown."""
    data = build_report_data(
        chat, request=request, request_id=request_id,
        snapshot=snapshot, redact=redact, server_tasks=server_tasks,
        subagent_follows=subagent_follows)
    header = data["chat"]
    summary = data["summary"]
    lines = [
        f"# Inspect report — {header['title']}",
        "",
        f"Generated: {data['generated_at']}",
    ]
    if header["model"]:
        lines.append(f"Model: {header['model']}")
    if header["project_root"]:
        lines.append(f"Project: {header['project_root']}")
    if header["opencode_session_id"]:
        lines.append(f"OpenCode session: {header['opencode_session_id']}")
    summary_row = (
        f"| {summary['turns']} | {summary['tool_calls']} | "
        f"{summary['commands']} | {summary['reads']} | "
        f"{summary['changed_files']} | {summary['errors']} | "
        f"{_duration_text(summary['elapsed']) or '—'} |"
    )
    lines.extend([
        "",
        "## Summary",
        "",
        "| Turns | Tool calls | Commands | Reads | Changed files | Errors | Elapsed |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        summary_row,
        "",
    ])
    if summary["commands_failed"]:
        lines.append(
            f"Failed commands: {summary['commands_failed']}")
    if summary["attention"]:
        lines.append(
            f"Waiting for approval: {summary['attention']}")
    if summary["commands_failed"] or summary["attention"]:
        lines.append("")

    lines.extend(["## Activity", ""])
    if not data["turns"]:
        lines.append("No recorded activity.")
        lines.append("")
    for turn in data["turns"]:
        state = f" · {turn['status']}" if turn["status"] else ""
        duration = _duration_text(turn["duration"])
        lines.append(
            f"### Turn {turn['index']} · {turn['title']}{state}"
            + (f" · {duration}" if duration else ""))
        lines.append("")
        if not turn["entries"]:
            lines.append("_No tool activity._")
            lines.append("")
            continue
        for entry in turn["entries"]:
            parts = [
                f"**{entry['label']} · {entry['subject']}**",
                entry["state_label"],
            ]
            if entry.get("duration") is not None:
                parts.append(_duration_text(entry["duration"]))
            if entry.get("result"):
                parts.append(entry["result"])
            lines.append("- " + " — ".join(filter(None, parts)))
            if entry.get("error"):
                lines.append(f"  - Error: {entry['error']}")
            if entry.get("output"):
                lines.extend([
                    "  - Output:",
                    "",
                    "    ```",
                    *("    " + line for line in entry["output"].splitlines()),
                    "    ```",
                ])
        lines.append("")

    lines.extend(_subagents_markdown(data["subagents"]))

    request_summary = data["request"]
    lines.extend(["## Request", ""])
    lines.append(f"- Source: {request_summary['source'] or 'unknown'}")
    if request_summary["provider"]:
        lines.append(f"- Provider: {request_summary['provider']}")
    if request_summary["model"]:
        lines.append(f"- Model: {request_summary['model']}")
    if request_summary["tools"]:
        lines.append(
            "- Tools: " + ", ".join(request_summary["tools"]))
    if request_summary["attached_files"]:
        lines.append(
            "- Attached files: " + ", ".join(request_summary["attached_files"]))
    for message in request_summary["system_messages"]:
        lines.extend([
            "",
            f"### {message['role'].title()} message",
            "",
            "```",
            message["content"],
            "```",
        ])
    lines.append("")

    lines.extend(["## Context", ""])
    if not data["context"]:
        lines.append("No context metrics recorded.")
    else:
        lines.extend([
            "| Turn | Context | Source | Input | Output | Cache | Cost | Speed |",
            "| ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |",
        ])
        for row in data["context"]:
            cache = sum(value for value in (
                row["cache_read"], row["cache_write"]) if value is not None)
            cost = (f"${row['cost_usd']:.4f}"
                    if row["cost_usd"] is not None else "")
            speed = (f"{row['tokens_per_second']:.1f} t/s"
                     if row["tokens_per_second"] is not None else "")
            lines.append(
                f"| {row['turn']} | {row['context'] or ''} | "
                f"{row['context_source']} | {row['input'] or ''} | "
                f"{row['output'] or ''} | {cache or ''} | {cost} | {speed} |")
    timing = [
        row for row in data["context"]
        if row.get("queue_wait_seconds") is not None
        or row.get("first_token_seconds") is not None
        or row.get("generation_seconds") is not None
    ]
    if timing:
        lines.extend([
            "",
            "## Timing",
            "",
            "| Turn | Queue | First token | Model |",
            "| ---: | ---: | ---: | ---: |",
        ])
        for row in timing:
            lines.append(
                f"| {row['turn']} | "
                f"{_duration_text(row.get('queue_wait_seconds')) or ''} | "
                f"{_duration_text(row.get('first_token_seconds')) or ''} | "
                f"{_duration_text(row.get('generation_seconds')) or ''} |")
    lines.append("")
    return "\n".join(lines)


def build_json(chat, request=None, request_id=None, snapshot=None,
               redact=None, server_tasks=None, subagent_follows=None):
    """Render an Inspect report as JSON."""
    return json.dumps(
        build_report_data(
            chat, request=request, request_id=request_id,
            snapshot=snapshot, redact=redact, server_tasks=server_tasks,
            subagent_follows=subagent_follows),
        ensure_ascii=False,
        indent=2,
        default=str,
    )

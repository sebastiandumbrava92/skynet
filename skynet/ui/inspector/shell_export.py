"""Format shell transcript turns for clipboard and script export."""

from __future__ import annotations

import shlex
from collections.abc import Mapping, Sequence

from skynet.ui.inspector.activity_format import _duration_text
from skynet.ui.inspector.shell_command_block import _normalize


def _entry_metadata(entry) -> Mapping:
    return entry.metadata if isinstance(entry.metadata, Mapping) else {}


def transcript_text(turns: Sequence) -> str:
    """Return a human-readable transcript of all shell turns."""
    lines = []
    for turn in turns:
        lines.append(f"# Turn {turn.index} · {turn.title}")
        for entry in turn.entries:
            lines.extend(["", f"$ {entry.subject}"])
            metadata = _entry_metadata(entry)
            meta = []
            if entry.time_text:
                meta.append(entry.time_text)
            if entry.duration is not None:
                meta.append(_duration_text(entry.duration))
            if metadata.get("cwd"):
                meta.append(str(metadata["cwd"]))
            if meta:
                lines.append("  " + " · ".join(meta))
            if entry.output:
                lines.extend(["", _normalize(entry.output).rstrip()])
            if entry.error:
                lines.extend(["", entry.error])
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def commands_text(turns: Sequence) -> str:
    """Return one command per line grouped by turn."""
    lines = []
    for turn in turns:
        lines.append(f"# Turn {turn.index} · {turn.title}")
        lines.extend(entry.subject for entry in turn.entries)
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def commands_script(turns: Sequence) -> str:
    """Return an executable POSIX shell script for all recorded commands."""
    lines = ["#!/bin/sh", "# Exported from Skynet Inspect → Shell", ""]
    last_cwd = None
    for turn in turns:
        lines.append(f"# Turn {turn.index} · {turn.title}")
        for entry in turn.entries:
            metadata = _entry_metadata(entry)
            cwd = str(metadata.get("cwd") or "")
            if cwd and cwd != last_cwd:
                lines.append(f"cd {shlex.quote(cwd)}")
                last_cwd = cwd
            lines.append(entry.subject)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"

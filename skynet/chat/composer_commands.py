"""Pure parsing and metadata for composer slash commands.

The Qt-free catalog is deliberately small and declarative so command handling
can be tested without constructing a window. Execution and provider-specific
policy live in :mod:`skynet.chat.command_router`.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CommandSpec:
    """One command accepted by the main Chat composer."""

    name: str
    usage: str
    summary: str


COMPACT_COMMAND = CommandSpec(
    name="compact",
    usage="/compact",
    summary="Compact this conversation or the current OpenCode session.",
)
HELP_COMMAND = CommandSpec(
    name="help",
    usage="/help",
    summary="List the available composer commands.",
)

COMMAND_SPECS = (COMPACT_COMMAND, HELP_COMMAND)
_COMMAND_BY_NAME = {spec.name: spec for spec in COMMAND_SPECS}


@dataclass(frozen=True, slots=True)
class ParsedCommand:
    """The result of one composer-command parse attempt.

    ``literal_text`` is set for the ``//command`` escape form. It is the text
    that should be sent as ordinary chat input, with one slash removed.
    """

    raw: str
    name: str = ""
    arguments: str = ""
    spec: CommandSpec | None = None
    literal_text: str = ""

    @property
    def is_command(self) -> bool:
        return bool(self.name)

    @property
    def is_literal(self) -> bool:
        return bool(self.literal_text)


def parse_composer_command(text) -> ParsedCommand:
    """Parse a full composer draft as a slash command, if possible.

    A command must occupy the entire draft and fit on one line. Multi-line
    drafts, prose that merely begins with a slash, and empty text are ordinary
    chat input.
    """
    raw = text if isinstance(text, str) else ""
    stripped = raw.strip()
    if (not stripped.startswith("/") or "\n" in stripped
            or "\r" in stripped):
        return ParsedCommand(raw=stripped)
    if stripped.startswith("//"):
        return ParsedCommand(raw=stripped, literal_text=stripped[1:])

    body = stripped[1:]
    parts = body.split(None, 1)
    name = parts[0].casefold() if parts else ""
    arguments = parts[1] if len(parts) > 1 else ""
    return ParsedCommand(
        raw=stripped,
        name=name,
        arguments=arguments,
        spec=_COMMAND_BY_NAME.get(name),
    )


def command_help_text() -> str:
    """Return a compact list of commands for status/toast presentation."""
    lines = ["Composer commands:"]
    for spec in COMMAND_SPECS:
        lines.append(f"  {spec.usage} — {spec.summary}")
    lines.append("  //text — send text beginning with a slash literally")
    return "\n".join(lines)

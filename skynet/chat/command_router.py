"""Composer command routing and provider-aware command policy.

The router owns command semantics; the surrounding chat runtime supplies the
side effects (local compaction, OpenCode compaction, status presentation).
Keeping this layer Qt-free makes the busy/attachment/provider rules directly
testable.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from skynet.chat.composer_commands import (
    ParsedCommand,
    command_help_text,
    parse_composer_command,
)
from skynet.settings import is_opencode_agent_provider


class CommandOutcome(StrEnum):
    NONE = "none"
    LITERAL = "literal"
    HANDLED = "handled"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class ComposerCommandResult:
    outcome: CommandOutcome = CommandOutcome.NONE
    accepted: bool = False
    text: str = ""
    message: str = ""
    clear_draft: bool = False


StatusCallback = Callable[[str, int], None]
CompactCallback = Callable[[dict, dict, str], bool]


class ComposerCommandRouter:
    """Resolve one composer draft into a command action or ordinary text."""

    def __init__(self, *, status: StatusCallback, show_help: Callable[[], None],
                 compact: CompactCallback):
        self._status = status
        self._show_help = show_help
        self._compact = compact

    def handle(
        self,
        text,
        *,
        chat=None,
        profile=None,
        model="",
        has_attachments=False,
        busy=False,
    ) -> ComposerCommandResult:
        parsed = parse_composer_command(text)
        if parsed.is_literal:
            return ComposerCommandResult(
                outcome=CommandOutcome.LITERAL, text=parsed.literal_text)
        if not parsed.is_command:
            if parsed.raw.startswith("/"):
                self._status("Type /help to see available composer commands.", 5000)
                return ComposerCommandResult(
                    outcome=CommandOutcome.ERROR,
                    message="Unknown composer command.")
            return ComposerCommandResult()

        spec = parsed.spec
        if spec is None:
            self._status(
                f"Unknown command /{parsed.name}. Type /help for available commands.",
                6000,
            )
            return ComposerCommandResult(
                outcome=CommandOutcome.ERROR,
                message=f"Unknown command /{parsed.name}.")

        if spec.name == "help":
            self._show_help()
            return ComposerCommandResult(
                outcome=CommandOutcome.HANDLED,
                accepted=True,
                clear_draft=True,
            )

        if spec.name == "compact":
            return self._compact_command(parsed, chat, profile, model,
                                         has_attachments, busy)

        self._status(f"Command /{parsed.name} is not wired.", 5000)
        return ComposerCommandResult(
            outcome=CommandOutcome.ERROR,
            message=f"Command /{parsed.name} is not wired.")

    def _compact_command(
        self,
        parsed: ParsedCommand,
        chat,
        profile,
        model,
        has_attachments,
        busy,
    ) -> ComposerCommandResult:
        if parsed.arguments.strip():
            self._status("Usage: /compact", 5000)
            return ComposerCommandResult(
                outcome=CommandOutcome.ERROR,
                message="/compact does not take arguments.")
        if has_attachments:
            self._status(
                "Remove attached files before running /compact.", 6000)
            return ComposerCommandResult(
                outcome=CommandOutcome.ERROR,
                message="Attachments must be removed before compaction.")
        if not isinstance(chat, dict) or not chat.get("id"):
            self._status("Open a chat before running /compact.", 6000)
            return ComposerCommandResult(
                outcome=CommandOutcome.ERROR,
                message="No active chat.")
        if not isinstance(profile, dict) or not profile.get("id"):
            self._status(
                "Choose a connection before running /compact.", 6000)
            return ComposerCommandResult(
                outcome=CommandOutcome.ERROR,
                message="No active connection.")

        if is_opencode_agent_provider(profile):
            if not chat.get("opencode_session_id"):
                self._status(
                    "Open or start an OpenCode session before compacting it.",
                    6000,
                )
                return ComposerCommandResult(
                    outcome=CommandOutcome.ERROR,
                    message="OpenCode session is not ready.")
        else:
            if not chat.get("messages"):
                self._status("This chat has no messages to compact.", 5000)
                return ComposerCommandResult(
                    outcome=CommandOutcome.ERROR,
                    message="Nothing to compact.")
            if busy:
                self._status(
                    "Wait for the current response to finish before compacting.",
                    6000,
                )
                return ComposerCommandResult(
                    outcome=CommandOutcome.ERROR,
                    message="The chat is busy.")

        accepted = bool(self._compact(chat, profile, str(model or "")))
        if not accepted:
            return ComposerCommandResult(
                outcome=CommandOutcome.ERROR,
                message="Compaction could not be started.")
        return ComposerCommandResult(
            outcome=CommandOutcome.HANDLED,
            accepted=True,
            clear_draft=True,
        )

    def help_text(self) -> str:
        return command_help_text()

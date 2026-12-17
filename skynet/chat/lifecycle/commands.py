"""Effects emitted by the turn reducer.

The reducer is pure; the executor performs these commands through narrow ports.
"""

from __future__ import annotations

from dataclasses import dataclass

from .record import TurnRecord
from .states import TurnOutcome


@dataclass(frozen=True, slots=True)
class FinalizeTurn:
    """Persist, surface, and clean up one terminal turn."""

    turn: TurnRecord
    outcome: TurnOutcome
    error: str = ""


TurnCommand = FinalizeTurn

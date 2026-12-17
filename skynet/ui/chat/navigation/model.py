"""Qt-free turn data normalized for the chat navigator."""

from __future__ import annotations

import math
from dataclasses import dataclass

MARKED_STATUSES = ('failed', 'stopped')


@dataclass(frozen=True, slots=True)
class TurnSnapshot:
    """One user prompt projected onto the navigator."""

    index: int
    prompt: str
    time: str
    status: str
    running: bool
    tools: int
    attachments: bool
    model: str
    reply_chars: int
    weight: float
    elapsed: float

    def as_dict(self) -> dict:
        """Compatibility projection for the visual reducer and diagnostics."""
        return {
            'index': self.index,
            'prompt': self.prompt,
            'time': self.time,
            'status': self.status,
            'running': self.running,
            'tools': self.tools,
            'attachments': self.attachments,
            'model': self.model,
            'reply_chars': self.reply_chars,
            'weight': self.weight,
            'elapsed': self.elapsed,
        }


@dataclass(frozen=True, slots=True)
class NavigationSnapshot:
    """The complete style-independent state needed to lay out a navigator."""

    turns: tuple[TurnSnapshot, ...]
    draft_visible: bool
    active_index: int | None
    focused_index: int | None
    search_turns: frozenset[int]
    search_active: int | None

    def turn(self, index):
        for turn in self.turns:
            if turn.index == index:
                return turn
        return None


def count(value):
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return 0


def seconds(value):
    if (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value >= 0):
        return float(value)
    return 0.0


def normalize_turns(turns):
    """Validate, normalize, and sort raw turn dictionaries."""
    clean = []
    for turn in turns or ():
        if isinstance(turn, TurnSnapshot):
            clean.append(turn)
            continue
        if not isinstance(turn, dict):
            continue
        index = turn.get('index')
        if not isinstance(index, int) or isinstance(index, bool) or index < 0:
            continue
        status = turn.get('status')
        if status not in MARKED_STATUSES:
            status = ''
        clean.append(TurnSnapshot(
            index=index,
            prompt=str(turn.get('prompt') or ''),
            time=str(turn.get('time') or ''),
            status=status,
            running=bool(turn.get('running')),
            tools=count(turn.get('tools')),
            attachments=bool(turn.get('attachments')),
            model=str(turn.get('model') or ''),
            reply_chars=count(turn.get('reply_chars')),
            weight=count(turn.get('weight') or turn.get('reply_chars')),
            elapsed=seconds(turn.get('elapsed')),
        ))
    clean.sort(key=lambda turn: turn.index)
    # Message indexes are the navigator's identity. Duplicate entries would
    # otherwise produce overlapping markers while lookups silently kept the
    # last value, so collapse them consistently.
    unique = {}
    for turn in clean:
        unique[turn.index] = turn
    return list(unique.values())

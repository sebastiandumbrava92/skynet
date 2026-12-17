"""Linear character-reveal scheduling shared by every motion surface.

A reveal is a stream of character cells that arrive over time. The live
transcript appends cells one delta at a time, the studio appends a whole sample
at once, and the card previews draw their copy in the same order. All three must
answer the same question for a given cell: *how far through its entrance is it
right now?*

Keeping that answer in one Qt-free object removes the previous per-renderer
timing math. It also makes streaming reveal the same ordered cadence as a
one-shot reveal instead of restarting at every delta boundary.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class RevealPacing:
    """Resolved per-glyph entrance duration and start-to-start cadence."""

    enter_ms: float
    stagger_ms: float
    span_ms: float


def plan_bulk(count: int, enter_ms: float, stagger_ms: float, *,
              max_span_ms: float = 700.0) -> RevealPacing:
    """Fit a whole entrance into a short, bounded left-to-right sweep.

    Long responses should still animate. Instead of dropping to a fade, the
    cadence compresses so the same flow covers more text in a short window.
    """
    count = max(1, int(count))
    enter = max(1.0, float(enter_ms))
    stagger = max(0.0, float(stagger_ms))
    ceiling = max(enter, float(max_span_ms))
    span = clamp(enter + max(0, count - 1) * stagger, enter, ceiling)
    if count > 1:
        stagger = max(0.0, (span - enter) / (count - 1))
    return RevealPacing(enter, stagger, span)


def plan_batch(count: int, enter_ms: float, stagger_ms: float,
               observed_cps: float, *, max_span_ms: float = 550.0,
               min_span_ms: float = 120.0) -> RevealPacing:
    """Pace one streamed batch against the model's observed output rate.

    A slow model gets the pack's normal cadence. A fast burst is stretched
    across a bounded window so the reader still sees a moving frontier rather
    than a line popping into place.
    """
    count = max(1, int(count))
    enter = max(1.0, float(enter_ms))
    base = max(0.0, float(stagger_ms))
    try:
        cps = float(observed_cps)
    except (TypeError, ValueError):
        cps = 120.0
    target_cps = clamp(cps, 40.0, 250.0)
    gap = clamp(1000.0 / target_cps, 0.5, base if base > 0.0 else 1000.0)
    ceiling = max(enter, float(max_span_ms))
    floor = min(ceiling, max(enter, float(min_span_ms)))
    span = clamp(enter + max(0, count - 1) * gap, floor, ceiling)
    if count > 1:
        gap = max(0.0, (span - enter) / (count - 1))
    return RevealPacing(enter, gap, span)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


@dataclass(slots=True)
class RevealClock:
    """Per-cell entrance times for one linear reveal.

    ``starts[i]`` is the moment cell ``i`` begins its entrance. Cells are always
    ordered: a later cell never starts before an earlier one. New batches join
    the end of the same clock so streaming text keeps one continuous cadence
    instead of restarting per chunk.
    """

    enter_ms: float = 120.0
    cadence_ms: float = 20.0
    starts: list[float] = field(default_factory=list)
    breaks: set[int] = field(default_factory=set)

    def __len__(self) -> int:
        return len(self.starts)

    def reset(self, *, enter_ms=None, cadence_ms=None):
        if enter_ms is not None:
            self.enter_ms = max(1.0, float(enter_ms))
        if cadence_ms is not None:
            self.cadence_ms = max(0.0, float(cadence_ms))
        self.starts.clear()
        self.breaks.clear()

    def append(
        self,
        count: int,
        *,
        now_ms: float = 0.0,
        enter_ms: float | None = None,
        cadence_ms: float | None = None,
        catchup: bool = True,
        breaks=None,
    ) -> int:
        """Schedule ``count`` new cells and return the first new index.

        New cells continue after the previous cell's start. ``breaks`` marks
        cells that begin a new visual line; their entrance waits for the last
        cell of the previous line to finish, so lines never animate in parallel.
        ``catchup`` keeps a fast stream from building an unbounded backlog: a
        cell that would have been waiting longer than its entrance time starts
        immediately (and is therefore already fully visible). Order is
        preserved either way.
        """
        if count <= 0:
            return len(self.starts)
        enter = max(1.0, float(
            self.enter_ms if enter_ms is None else enter_ms))
        cadence = max(0.0, float(
            self.cadence_ms if cadence_ms is None else cadence_ms))
        first = len(self.starts)
        relative = set(breaks or ())
        absolute = {first + index for index in relative if 0 <= index < count}
        if not self.starts:
            next_start = float(now_ms)
        elif first in absolute and self.starts[-1] + enter > float(now_ms):
            next_start = self.starts[-1] + enter
        elif self.starts[-1] + enter <= float(now_ms):
            # The previous batch has fully landed. Start this one now so a
            # slow stream still animates each chunk instead of popping it in.
            next_start = float(now_ms)
        else:
            next_start = self.starts[-1] + cadence
        floor = float(now_ms) - enter if catchup else float("-inf")
        for offset in range(count):
            index = first + offset
            if offset:
                previous = self.starts[-1]
                gap = enter if index in absolute else cadence
                next_start = previous + gap
            start = max(next_start, floor)
            self.starts.append(start)
            if index in absolute:
                self.breaks.add(index)
            next_start = start + cadence
        self._repair(first, cadence=cadence, enter=enter)
        return first

    def truncate(self, count: int):
        """Drop scheduled cells beyond ``count`` after a reflow shrinks text.

        The visible prefix keeps its original starts. Without this, the clock
        would keep scheduling removed cells and extend the reveal past the last
        character that can actually be painted.
        """
        count = max(0, min(int(count), len(self.starts)))
        del self.starts[count:]
        if self.breaks:
            self.breaks = {index for index in self.breaks if index < count}
        return count

    def _repair(self, start_index=0, cadence=None, enter=None):
        """Restore ordering and line-boundary gaps after scheduling changes."""
        enter = max(1.0, float(self.enter_ms if enter is None else enter))
        if cadence is None:
            cadence = max(0.0, float(self.cadence_ms))
        for index in range(max(1, start_index), len(self.starts)):
            gap = enter if index in self.breaks else max(0.0, cadence)
            minimum = self.starts[index - 1] + gap
            self.starts[index] = max(self.starts[index], minimum)

    def compress(self, now_ms: float, max_lead_ms: float):
        """Pull not-yet-started cells closer without changing their order.

        Called before extending a fast stream. If the queue has grown further
        ahead than the reader can perceive, the remaining cells are eased into a
        bounded window. Already-started cells are untouched.
        """
        first_future = bisect_right(self.starts, now_ms)
        if first_future == len(self.starts):
            return
        last = self.starts[-1]
        lead = last - float(now_ms)
        ceiling = max(1.0, float(max_lead_ms))
        if lead <= ceiling:
            return
        scale = ceiling / lead
        for index in range(first_future, len(self.starts)):
            self.starts[index] = now_ms + (self.starts[index] - now_ms) * scale
        # Compression may pack same-line starts closer, but it must not pull a
        # new line in front of the previous line's last character.
        self._repair(first_future, cadence=0.0)

    def progress(self, index: int, now_ms: float) -> float:
        if index < 0 or index >= len(self.starts):
            return 1.0
        enter = max(1.0, float(self.enter_ms))
        return clamp((float(now_ms) - self.starts[index]) / enter, 0.0, 1.0)

    def started_count(self, now_ms: float) -> int:
        """Return how many cells have begun entering."""
        return bisect_right(self.starts, now_ms)

    def finished(self, now_ms: float) -> bool:
        if not self.starts:
            return True
        return float(now_ms) >= self.starts[-1] + max(1.0, self.enter_ms)

    def duration_ms(self) -> float:
        if not self.starts:
            return 0.0
        return self.starts[-1] + max(1.0, self.enter_ms)

    def frontier(self, now_ms: float, cells) -> float:
        """Return the right edge of the newest entering cell, in cell units."""
        if not cells:
            return 0.0
        started = self.started_count(now_ms)
        if started <= 0:
            return 0.0
        index = min(started, len(cells)) - 1
        cell = cells[index]
        progress = self.progress(index, now_ms)
        try:
            return float(cell.left()) + float(cell.width()) * progress
        except (TypeError, ValueError):
            return float(index + progress)

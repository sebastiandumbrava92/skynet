"""Contracts shared by the turn navigator controller and minimap styles."""

from __future__ import annotations

import bisect
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from PySide6.QtGui import QPainter

from skynet.ui.chat.navigation.model import NavigationSnapshot, TurnSnapshot


@dataclass(frozen=True, slots=True)
class StyleSpec:
    id: str
    label: str
    description: str
    width: int
    accessible_name: str = 'Turn navigation'
    accessible_description: str = (
        'One marker per user prompt, newest at the bottom. Click a marker, use '
        'Alt+Up or Alt+Down, or open the context menu to jump to a turn.')


@dataclass(frozen=True, slots=True)
class HitTarget:
    kind: str
    index: int | None
    y: float


@dataclass(frozen=True, slots=True)
class StyleLayout:
    """Style-owned geometry consumed by the shared controller.

    ``hit_targets`` must be ordered top-to-bottom. Styles that thin dense
    markers expose only the markers they paint as turn hit targets, so clicks
    and hover stay aligned with what the user sees.
    """

    width: float
    turn_positions: tuple[tuple[int, float], ...]
    sampled_positions: tuple[tuple[int, float], ...]
    draft_y: float | None
    latest_y: float | None
    hit_targets: tuple[HitTarget, ...]
    turn_by_index: Mapping[int, TurnSnapshot]

    def y_for_index(self, index, fraction=0.0):
        if index is None or not self.turn_positions:
            return None
        position = bisect.bisect_left(
            self.turn_positions, index, key=lambda item: item[0])
        if position >= len(self.turn_positions):
            return self.turn_positions[-1][1]
        if self.turn_positions[position][0] != index:
            # The index falls before an existing vertex, so clamp to it.
            # Keep the early clamp for the first vertex as well, but never let
            # it short-circuit the fraction interpolation below: the first
            # turn's reply must still advance the viewport marker.
            return self.turn_positions[position][1]
        y = self.turn_positions[position][1]
        if position + 1 < len(self.turn_positions):
            next_y = self.turn_positions[position + 1][1]
        elif self.draft_y is not None:
            next_y = self.draft_y
        else:
            next_y = y
        fraction = max(0.0, min(1.0, float(fraction)))
        return y + (next_y - y) * fraction

    def nearest_turn(self, y, radius=None):
        targets = [
            (target.index, target.y)
            for target in self.hit_targets
            if target.kind == 'turn' and target.index is not None
        ]
        if not targets:
            targets = list(self.turn_positions)
        if not targets:
            return None
        position = bisect.bisect_left(
            targets, y, key=lambda item: item[1])
        best_index = None
        best_distance = None
        for candidate in (position - 1, position):
            if not 0 <= candidate < len(targets):
                continue
            index, dot_y = targets[candidate]
            distance = abs(dot_y - y)
            if best_distance is None or distance < best_distance:
                best_index, best_distance = index, distance
        if best_index is None:
            return None
        if radius is not None and best_distance > radius:
            return None
        return best_index

@dataclass(frozen=True, slots=True)
class NavigationFrame:
    """Style-independent transient values supplied to painting."""

    snapshot: NavigationSnapshot
    hover: Mapping[int, float]
    focus: Mapping[int, float]
    latest_hover: float
    draft_fill: float
    draft_visibility: float
    marker_span: tuple[float, float] | None
    marker_opacity: float
    spin_phase: int


class MinimapStyle(Protocol):
    spec: StyleSpec

    def set_turns(self, snapshot: NavigationSnapshot, *, previous_last,
                  ignore_running_transition: bool,
                  ignore_next_entrance: bool, now: float) -> None: ...

    def reset(self, now: float) -> None: ...

    def note_activity(self, characters: int, now: float) -> None: ...

    def advance(self, dt_ms: float, now: float) -> bool: ...

    def snap(self, now: float, *, reduced_motion: bool) -> None: ...

    def pending(self, now: float) -> bool: ...

    def requires_spin(self) -> bool: ...

    def draft_visible(self) -> bool: ...

    def layout(self, snapshot: NavigationSnapshot, width: float,
               height: float) -> StyleLayout: ...

    def paint(self, painter: QPainter, frame: NavigationFrame,
              layout: StyleLayout) -> None: ...

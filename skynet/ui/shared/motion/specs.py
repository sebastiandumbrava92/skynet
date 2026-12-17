"""Qt-free motion specifications and resolved policy values."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RevealSpec:
    """One reveal behavior used at a semantic slot."""

    kind: str = "fade"
    duration_ms: int = 160
    distance_px: int = 0
    easing: str = "out_cubic"
    max_chars: int | None = None
    fallback: str = "fade"


@dataclass(frozen=True, slots=True)
class MotionSpec:
    """A named motion pack."""

    id: str
    label: str
    enter: RevealSpec
    append: RevealSpec
    settle: RevealSpec
    thinking: str = "orbit"
    enter_ms: int = 140
    stagger_ms: int = 18
    easing: str = "out_cubic"
    bulk_span_ms: int = 700
    batch_span_ms: int = 550
    min_batch_span_ms: int = 120
    intensity: float = 1.0
    cost: str = "medium"          # light | medium | heavy
    description: str = ""


@dataclass(frozen=True, slots=True)
class ResolvedMotion:
    """The policy result consumed by the runtime.

    Text motion and interface motion are deliberately separate. Turning off
    incoming response text must not freeze the minimap, spinners, hover
    transitions, or the sidebar. Only reduced motion or the global motion level
    disables those surfaces as well.
    """

    spec: MotionSpec
    text_enabled: bool = True
    interface_enabled: bool = True
    intensity: float = 1.0
    intensity_level: str = "low"
    highlight: str = "none"
    highlight_color: str = "accent"
    highlight_strength: float = 1.0
    glyph_effect: str = "none"
    glyph_color: str = "accent"
    pace: float = 1.0
    stream: str = "match"
    max_chars: int | None = None
    enter_region_px: int | None = 2000
    fallback: str = "fade"

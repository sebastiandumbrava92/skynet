"""Static presentation-style profiles.

Presentation styles change structure, surface treatment, spacing, and density.
They deliberately do not carry typography or motion preferences: those remain
global so every style works with every font choice and animation setting.
"""

from __future__ import annotations

from dataclasses import dataclass

Margins = tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class ShellMetrics:
    """Spacing for the application shell and its primary columns."""

    row_margins: Margins
    sidebar_margins: Margins
    sidebar_spacing: int
    workspace_margins: Margins
    workspace_spacing: int
    collapsed_sidebar_margin: int


@dataclass(frozen=True, slots=True)
class TranscriptMetrics:
    """Spacing and width limits for the conversation reading column."""

    margins: Margins
    spacing: int
    max_width: int
    user_max_width: int
    user_margins: Margins
    assistant_margins: Margins


@dataclass(frozen=True, slots=True)
class ComposerMetrics:
    """Spacing, height, and control sizing for the message composer."""

    max_width: int
    margins: Margins
    spacing: int
    min_height: int
    min_lines: int
    action_size: int
    action_icon_size: int
    stop_icon_size: int


@dataclass(frozen=True, slots=True)
class PresentationStyle:
    """One static presentation identity."""

    id: str
    label: str
    description: str
    tagline: str
    based_on: str | None
    shell: ShellMetrics
    transcript: TranscriptMetrics
    composer: ComposerMetrics


CLASSIC = PresentationStyle(
    id="classic",
    label="Classic",
    description=(
        "Flat surfaces, balanced spacing."
    ),
    tagline="Everything in its place.",
    based_on=None,
    shell=ShellMetrics(
        row_margins=(0, 10, 10, 0),
        sidebar_margins=(18, 20, 18, 16),
        sidebar_spacing=6,
        workspace_margins=(28, 20, 28, 8),
        workspace_spacing=18,
        collapsed_sidebar_margin=11,
    ),
    transcript=TranscriptMetrics(
        margins=(18, 30, 18, 16),
        spacing=36,
        max_width=800,
        user_max_width=640,
        user_margins=(18, 12, 18, 10),
        assistant_margins=(0, 2, 0, 12),
    ),
    composer=ComposerMetrics(
        max_width=800,
        margins=(18, 8, 14, 10),
        spacing=6,
        min_height=58,
        min_lines=2,
        action_size=32,
        action_icon_size=16,
        stop_icon_size=20,
    ),
)

LAYERED = PresentationStyle(
    id="layered",
    label="Layered",
    description=(
        "Floating surfaces with generous depth."
    ),
    tagline="Everything has a plane.",
    based_on="classic",
    shell=ShellMetrics(
        row_margins=(16, 16, 16, 16),
        sidebar_margins=(18, 20, 18, 18),
        sidebar_spacing=10,
        workspace_margins=(40, 30, 40, 20),
        workspace_spacing=24,
        collapsed_sidebar_margin=12,
    ),
    transcript=TranscriptMetrics(
        margins=(24, 34, 24, 20),
        spacing=40,
        max_width=860,
        user_max_width=620,
        user_margins=(20, 13, 20, 11),
        assistant_margins=(0, 2, 0, 16),
    ),
    composer=ComposerMetrics(
        max_width=840,
        margins=(20, 10, 16, 12),
        spacing=6,
        min_height=58,
        min_lines=2,
        action_size=32,
        action_icon_size=16,
        stop_icon_size=20,
    ),
)

CAPSULE = PresentationStyle(
    id="capsule",
    label="Capsule",
    description=(
        "Floating form in a focused pill column."
    ),
    tagline="Everything has a purpose.",
    based_on="layered",
    shell=ShellMetrics(
        row_margins=(20, 20, 20, 20),
        sidebar_margins=(10, 12, 10, 12),
        sidebar_spacing=3,
        workspace_margins=(56, 20, 56, 14),
        workspace_spacing=12,
        collapsed_sidebar_margin=8,
    ),
    transcript=TranscriptMetrics(
        margins=(24, 24, 24, 14),
        spacing=26,
        max_width=680,
        user_max_width=520,
        user_margins=(18, 10, 18, 9),
        assistant_margins=(0, 2, 0, 10),
    ),
    composer=ComposerMetrics(
        max_width=600,
        margins=(16, 6, 16, 10),
        spacing=2,
        min_height=44,
        min_lines=1,
        action_size=28,
        action_icon_size=14,
        stop_icon_size=18,
    ),
)

PRESENTATION_STYLES: tuple[PresentationStyle, ...] = (
    CLASSIC,
    LAYERED,
    CAPSULE,
)

PRESENTATION_STYLE_IDS: frozenset[str] = frozenset(
    style.id for style in PRESENTATION_STYLES)

_STYLE_BY_ID = {style.id: style for style in PRESENTATION_STYLES}


def presentation_style_spec(style_id: str | None = None) -> PresentationStyle:
    """Return a style profile, defaulting to Capsule for unknown ids."""

    candidate = str(style_id or "").strip().lower()
    if candidate == "compact":
        candidate = "capsule"
    return _STYLE_BY_ID.get(candidate, CAPSULE)

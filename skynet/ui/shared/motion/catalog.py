"""Immutable built-in motion packs."""

from __future__ import annotations

from .specs import MotionSpec, RevealSpec

DEFAULT_MOTION_ID = "fade"


def _pack(motion_id, label, kind, *, enter_ms=180, stagger_ms=16, distance=0,
          easing="out_cubic", description="", cost="medium",
          bulk_span_ms=700, batch_span_ms=550, min_batch_span_ms=120):
    enter = RevealSpec(
        kind=kind, duration_ms=enter_ms, distance_px=distance, easing=easing)
    return MotionSpec(
        id=motion_id,
        label=label,
        enter=enter,
        append=RevealSpec(
            kind=kind, duration_ms=min(160, enter_ms), distance_px=distance,
            easing=easing),
        settle=RevealSpec(kind="fade", duration_ms=180),
        enter_ms=enter_ms,
        stagger_ms=stagger_ms,
        easing=easing,
        bulk_span_ms=bulk_span_ms,
        batch_span_ms=batch_span_ms,
        min_batch_span_ms=min_batch_span_ms,
        cost=cost,
        description=description,
    )


FADE = _pack(
    "fade", "Fade", "fade", enter_ms=160, stagger_ms=20, easing="in_out_sine",
    description="Quiet opacity reveal.", cost="light")
RISE = _pack(
    "rise", "Rise", "rise", enter_ms=180, stagger_ms=14, distance=10,
    description="Fades in, settling up.", cost="light")
DROP = _pack(
    "drop", "Drop", "drop", enter_ms=180, stagger_ms=14, distance=10,
    description="Fades in, settling down.", cost="light")
SLIDE = _pack(
    "slide", "Slide", "slide", enter_ms=180, stagger_ms=14, distance=14,
    description="Short glide from the side.", cost="light")
POP = _pack(
    "pop", "Pop", "pop", enter_ms=150, stagger_ms=12, easing="out_back",
    description="Brief scale while fading in.")
WIPE = _pack(
    "wipe", "Wipe", "wipe", enter_ms=220, stagger_ms=12, easing="out_quad",
    description="Moving edge reveal.")
SCANLINE = _pack(
    "scanline", "Scanline", "scanline", enter_ms=200, stagger_ms=10,
    description="Downward display refresh.")
TYPE = _pack(
    "type", "Type", "type", enter_ms=20, stagger_ms=18,
    bulk_span_ms=500, batch_span_ms=420, min_batch_span_ms=24,
    description="Characters appear like typing.")
DECODE = _pack(
    "decode", "Decode", "decode", enter_ms=220, stagger_ms=16,
    description="Scrambled glyphs settle.")
CONVERGE = _pack(
    "converge", "Converge", "converge", enter_ms=240, stagger_ms=10,
    description="Fragments drift together.")
UNSCRAMBLE = _pack(
    "unscramble", "Unscramble", "unscramble", enter_ms=240, stagger_ms=18,
    description="Resolve left to right.")
RIPPLE = _pack(
    "ripple", "Ripple", "ripple", enter_ms=240, stagger_ms=8, distance=6,
    easing="in_out_sine",
    description="Soft travelling wave.")
FOLD = _pack(
    "fold", "Fold", "fold", enter_ms=240, stagger_ms=12, distance=8,
    description="Glyphs unfold into place.")
BLOOM = _pack(
    "bloom", "Swell", "bloom", enter_ms=260, stagger_ms=10, easing="out_back",
    description="Vertical expand with overshoot.",
    cost="light")
INK = _pack(
    "ink", "Condense", "ink", enter_ms=240, stagger_ms=14,
    description="Compress from enlarged.", cost="heavy")
SNAP = _pack(
    "snap", "Snap", "rise", enter_ms=110, stagger_ms=6, distance=6,
    easing="out_quad",
    description="Quick, tight snap.", cost="light")
GLITCH = _pack(
    "glitch", "Glitch", "glitch", enter_ms=200, stagger_ms=8,
    description="Horizontal slices snap in.", cost="heavy")
VORTEX = _pack(
    "vortex", "Zoom", "vortex", enter_ms=220, stagger_ms=12,
    description="Scale up from small.", cost="heavy")

BUILTIN_MOTION_SPECS = (
    FADE, RISE, SLIDE, POP, WIPE, TYPE, DECODE,
    RIPPLE, SNAP, GLITCH, VORTEX,
)
MOTION_SPECS = {spec.id: spec for spec in BUILTIN_MOTION_SPECS}


def get_motion_spec(motion_id):
    """Return a registered pack, or the default for an unknown id."""
    return MOTION_SPECS.get(str(motion_id or ""), MOTION_SPECS[DEFAULT_MOTION_ID])

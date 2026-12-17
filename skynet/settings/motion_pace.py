"""Canonical response-motion pace and streaming modes."""

from __future__ import annotations

from enum import StrEnum


class MotionPace(StrEnum):
    CALM = "calm"
    BALANCED = "balanced"
    QUICK = "quick"


PACE_ORDER = (MotionPace.CALM, MotionPace.BALANCED, MotionPace.QUICK)
PACE_LABELS = {
    MotionPace.CALM.value: "Calm",
    MotionPace.BALANCED.value: "Balanced",
    MotionPace.QUICK.value: "Quick",
}
PACE_CHOICES = tuple(
    (PACE_LABELS[pace.value], pace.value) for pace in PACE_ORDER)
PACE_FACTORS = {
    MotionPace.CALM.value: 1.25,
    MotionPace.BALANCED.value: 1.0,
    MotionPace.QUICK.value: 0.8,
}
DEFAULT_PACE = MotionPace.BALANCED.value


class MotionStream(StrEnum):
    MATCH = "match"
    SOFT = "soft"
    OFF = "off"


STREAM_ORDER = (MotionStream.MATCH, MotionStream.SOFT, MotionStream.OFF)
STREAM_LABELS = {
    MotionStream.MATCH.value: "Match flow",
    MotionStream.SOFT.value: "Soft",
    MotionStream.OFF.value: "Off",
}
STREAM_CHOICES = tuple(
    (STREAM_LABELS[mode.value], mode.value) for mode in STREAM_ORDER)
DEFAULT_STREAM = MotionStream.MATCH.value


def normalize_pace(value) -> str:
    if isinstance(value, MotionPace):
        return value.value
    text = str(value or "").strip().lower()
    return text if text in PACE_FACTORS else DEFAULT_PACE


def pace_factor(value) -> float:
    return PACE_FACTORS[normalize_pace(value)]


def normalize_stream(value) -> str:
    if isinstance(value, MotionStream):
        return value.value
    text = str(value or "").strip().lower()
    return text if text in STREAM_LABELS else DEFAULT_STREAM

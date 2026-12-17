"""Canonical chat response motion intensity levels.

Kept outside the UI package so configuration normalization can migrate legacy
values without importing Qt or the motion runtime.
"""

from __future__ import annotations

from enum import StrEnum


class MotionIntensity(StrEnum):
    ULTRA_LOW = "ultra_low"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    ULTRA_HIGH = "ultra_high"
    MAX = "max"
    INSANE = "insane"


MOTION_INTENSITY_VISIBLE_ORDER = (
    MotionIntensity.ULTRA_LOW,
    MotionIntensity.LOW,
    MotionIntensity.MEDIUM,
    MotionIntensity.HIGH,
    MotionIntensity.ULTRA_HIGH,
    MotionIntensity.MAX,
)
MOTION_INTENSITY_LABELS = {
    MotionIntensity.ULTRA_LOW.value: "Ultra low",
    MotionIntensity.LOW.value: "Low",
    MotionIntensity.MEDIUM.value: "Medium",
    MotionIntensity.HIGH.value: "High",
    MotionIntensity.ULTRA_HIGH.value: "Ultra high",
    MotionIntensity.MAX.value: "Max",
    MotionIntensity.INSANE.value: "Insane",
}

# Continuous multiplier consumed by reveal handlers. Ultra Low preserves the
# old subtle feel, Low is the old normal, and Medium supersedes the old bold.
# Max is the previous Insanity ceiling; Insane is a hidden doubling beyond it.
MOTION_INTENSITY_FACTORS = {
    MotionIntensity.ULTRA_LOW.value: 0.55,
    MotionIntensity.LOW.value: 1.0,
    MotionIntensity.MEDIUM.value: 1.25,
    MotionIntensity.HIGH.value: 1.55,
    MotionIntensity.ULTRA_HIGH.value: 1.9,
    MotionIntensity.MAX.value: 4.0,
    MotionIntensity.INSANE.value: 8.0,
}

MOTION_INTENSITY_CHOICES = tuple(
    (MOTION_INTENSITY_LABELS[level.value], level.value)
    for level in MOTION_INTENSITY_VISIBLE_ORDER
)
INSANE_INTENSITY = MotionIntensity.INSANE.value
INSANE_CHOICE = (
    MOTION_INTENSITY_LABELS[INSANE_INTENSITY],
    INSANE_INTENSITY,
)
MOTION_INTENSITY_ALL_CHOICES = (*MOTION_INTENSITY_CHOICES, INSANE_CHOICE)

DEFAULT_MOTION_INTENSITY = MotionIntensity.ULTRA_LOW.value

LEGACY_MOTION_INTENSITIES = {
    "subtle": MotionIntensity.ULTRA_LOW.value,
    "normal": MotionIntensity.LOW.value,
    "bold": MotionIntensity.MEDIUM.value,
    # The old hidden Insanity tier is now the visible Max ceiling.
    "insanity": MotionIntensity.MAX.value,
}


def normalize_motion_intensity(value) -> str:
    """Normalize persisted, legacy, or malformed intensity values."""
    if isinstance(value, MotionIntensity):
        return value.value
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    text = LEGACY_MOTION_INTENSITIES.get(text, text)
    return text if text in MOTION_INTENSITY_FACTORS else DEFAULT_MOTION_INTENSITY


def motion_intensity_factor(value) -> float:
    return MOTION_INTENSITY_FACTORS[normalize_motion_intensity(value)]


def motion_intensity_label(value) -> str:
    return MOTION_INTENSITY_LABELS[normalize_motion_intensity(value)]

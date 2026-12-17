"""Presentation motion facade."""

from .catalog import (
    BUILTIN_MOTION_SPECS,
    DEFAULT_MOTION_ID,
    MOTION_SPECS,
    get_motion_spec,
)
from .policy import MOTION_SETTING_KEYS, resolve_motion
from .runtime import MotionDirector, NullMotionDirector
from .specs import MotionSpec, ResolvedMotion, RevealSpec
from .ticker import MotionTicker

__all__ = [
    "BUILTIN_MOTION_SPECS",
    "DEFAULT_MOTION_ID",
    "MOTION_SETTING_KEYS",
    "MOTION_SPECS",
    "MotionDirector",
    "MotionSpec",
    "MotionTicker",
    "NullMotionDirector",
    "ResolvedMotion",
    "RevealSpec",
    "get_motion_spec",
    "resolve_motion",
]

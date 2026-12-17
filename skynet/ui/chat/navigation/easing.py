"""Qt-free easing helpers shared by navigator animation code."""

from __future__ import annotations

FRAME_MS = 16.0


def frame_alpha(step: float, dt_ms: float = FRAME_MS) -> float:
    """Scale a per-frame easing step for the elapsed wall-clock interval.

    The original constants were tuned for a 16 ms tick. Converting them here
    keeps the feel at 60 fps while making the duration independent of timer
    jitter, dropped frames, or a different animation interval.
    """
    if dt_ms <= 0:
        return 0.0
    step = max(0.0, min(1.0, step))
    return 1.0 - (1.0 - step) ** (dt_ms / FRAME_MS)

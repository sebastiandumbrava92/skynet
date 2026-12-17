"""Qt-free reveal-token modes shared by the motion runtime."""

from __future__ import annotations

from enum import StrEnum


class RevealMode(StrEnum):
    IDLE = "idle"
    PENDING = "pending"
    ACTIVE = "active"
    LOOP_WAIT = "loop_wait"

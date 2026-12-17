"""Qt-free visual phase state for the Timeline minimap style.

The machine owns submit glow, waiting, live growth, settle, and completion.
Geometry, paint, hover/focus emphasis, and Qt timers remain controller
effects.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

from skynet.ui.chat.navigation.styles.spine_visual_constants import (
    DEFAULT_REPLY_REFERENCE as _DEFAULT_REPLY_REFERENCE,
)
from skynet.ui.chat.navigation.styles.spine_visual_constants import (
    ENTER_STEP as _ENTER_STEP,
)
from skynet.ui.chat.navigation.styles.spine_visual_constants import (
    GLOW_HOLD_SECONDS as _GLOW_HOLD_SECONDS,
)
from skynet.ui.chat.navigation.styles.spine_visual_constants import (
    GLOW_STEP as _GLOW_STEP,
)
from skynet.ui.chat.navigation.styles.spine_visual_constants import (
    LIFT_STEP as _LIFT_STEP,
)
from skynet.ui.chat.navigation.styles.spine_visual_constants import (
    LIVE_STEP as _LIVE_STEP,
)
from skynet.ui.chat.navigation.styles.spine_visual_constants import (
    frame_alpha as _frame_alpha,
)


class TurnVisualPhase(StrEnum):
    IDLE = "idle"
    SUBMITTED = "submitted"
    WAITING = "waiting"
    LIVE = "live"
    SETTLING = "settling"
    COMPLETE = "complete"


class TurnVisualEffectKind(StrEnum):
    START_ANIMATION = "start_animation"
    STOP_ANIMATION = "stop_animation"
    START_SPIN = "start_spin"
    STOP_SPIN = "stop_spin"
    REQUEST_PAINT = "request_paint"


@dataclass(frozen=True, slots=True)
class TurnVisualEffect:
    kind: TurnVisualEffectKind


@dataclass(frozen=True, slots=True)
class TurnVisualState:
    phase: TurnVisualPhase = TurnVisualPhase.IDLE
    running: bool = False
    live_started: bool = False
    live_progress: float = 0.0
    live_target: float = 0.0
    live_lift: float = 0.0
    reference: float | None = None
    reference_target: float | None = None
    settle_index: int | None = None
    settle_progress: float = 0.0
    settle_target: float = 0.0
    settle_blend: float = 0.0
    glow: float = 0.0
    glow_target: float = 0.0
    glow_deadline: float | None = None
    glow_release_pending: bool = False
    glow_index: int | None = None
    enter_index: int | None = None
    enter_progress: float = 1.0

    @property
    def draft_visible(self) -> bool:
        # Submitting a prompt immediately splits the draft slot into the prompt
        # vertex and a fresh draft leaf below it, so the leaf never disappears.
        return True


@dataclass(frozen=True, slots=True)
class TurnsChanged:
    turns: tuple[dict, ...]
    previous_last: int | None
    ignore_running_transition: bool = False
    ignore_next_entrance: bool = False
    now: float = 0.0


@dataclass(frozen=True, slots=True)
class OutputActivity:
    characters: int = 0
    now: float = 0.0


@dataclass(frozen=True, slots=True)
class AnimationTick:
    now: float = 0.0
    dt_ms: float = 16.0


@dataclass(frozen=True, slots=True)
class ResetVisual:
    pass


TurnVisualEvent = TurnsChanged | OutputActivity | AnimationTick | ResetVisual


@dataclass(frozen=True, slots=True)
class TurnVisualTransition:
    state: TurnVisualState
    effects: tuple[TurnVisualEffect, ...] = ()
    layout_changed: bool = False
    ignored: str = ""


def _effect(kind: TurnVisualEffectKind) -> TurnVisualEffect:
    return TurnVisualEffect(kind)


def _entry_effects(state: TurnVisualState) -> tuple[TurnVisualEffect, ...]:
    effects = [
        _effect(TurnVisualEffectKind.REQUEST_PAINT),
    ]
    if state.running:
        effects.append(_effect(TurnVisualEffectKind.START_SPIN))
    else:
        effects.append(_effect(TurnVisualEffectKind.STOP_SPIN))
    if _animation_pending(state):
        effects.append(_effect(TurnVisualEffectKind.START_ANIMATION))
    else:
        effects.append(_effect(TurnVisualEffectKind.STOP_ANIMATION))
    return tuple(effects)


def _completed_longest(turns: tuple[dict, ...], running: bool) -> float:
    longest = 0.0
    for order, turn in enumerate(turns):
        if running and order == len(turns) - 1:
            continue
        longest = max(longest, float(turn.get("weight")
                                      or turn.get("reply_chars") or 0))
    return longest if longest > 0 else _DEFAULT_REPLY_REFERENCE


def _reference_pending(state: TurnVisualState) -> bool:
    return (state.reference is not None
            and state.reference_target is not None
            and abs(state.reference_target - state.reference) > 0.5)


def _settle_done(state: TurnVisualState) -> bool:
    return (abs(state.settle_target - state.settle_progress) <= 0.5
            and state.settle_blend >= 0.99)


def _glow_hold_pending(state: TurnVisualState, now: float) -> bool:
    return (state.glow_target > 0
            and state.glow_deadline is not None
            and now < state.glow_deadline)


def _release_glow_if_due(state: TurnVisualState, now: float) -> TurnVisualState:
    if (state.glow_target > 0 and state.glow_deadline is not None
            and now >= state.glow_deadline):
        return replace(
            state, glow_release_pending=False, glow_target=0.0)
    return state


def _phase_for(state: TurnVisualState, now: float) -> TurnVisualPhase:
    if state.running:
        if state.live_started:
            return TurnVisualPhase.LIVE
        if _glow_hold_pending(state, now):
            return TurnVisualPhase.SUBMITTED
        return TurnVisualPhase.WAITING
    if state.settle_index is not None:
        return TurnVisualPhase.SETTLING
    if state.enter_index is not None or state.reference is not None:
        return TurnVisualPhase.COMPLETE
    return TurnVisualPhase.IDLE


def _animation_pending(state: TurnVisualState) -> bool:
    # A submitted turn lifts away from the draft slot before any output arrives.
    lifting = state.running or state.settle_index is not None
    return (abs(state.live_target - state.live_progress) > 1.0
            or (lifting and state.live_lift < 0.99)
            or abs(state.glow_target - state.glow) > 0.01
            or (state.glow_target > 0 and state.glow_deadline is not None)
            or _reference_pending(state)
            or (state.settle_index is not None and not _settle_done(state))
            or (state.enter_index is not None and state.enter_progress < 0.99))


def _apply_turn_change(state: TurnVisualState, event: TurnsChanged) -> TurnVisualState:
    turns = event.turns
    indices = {turn["index"] for turn in turns}
    running = bool(turns and turns[-1].get("running"))
    previous_last = event.previous_last
    now = event.now
    was_running = state.running
    state = replace(state, running=running)

    new_last = turns[-1]["index"] if turns else None
    enter_index = state.enter_index
    enter_progress = state.enter_progress
    if (not event.ignore_next_entrance and previous_last is not None
            and new_last is not None and new_last > previous_last):
        enter_index = new_last
        enter_progress = 0.0
    if enter_index not in indices:
        enter_index = None
    completed_longest = _completed_longest(turns, running)
    if running:
        start_new_live = (
            not was_running or previous_last != turns[-1]["index"])
        carry_settle = (
            start_new_live
            and state.settle_index is not None
            and previous_last == state.settle_index
            and state.settle_index in indices)
        if not carry_settle:
            state = replace(
                state,
                settle_index=None,
                settle_progress=0.0,
                settle_target=0.0,
                settle_blend=0.0,
                reference=completed_longest,
            )
        state = replace(state, reference_target=completed_longest)
        if start_new_live:
            state = replace(
                state,
                live_started=False,
                live_progress=0.0,
                live_target=0.0,
                live_lift=0.0,
                glow=0.0,
            )
            if event.ignore_running_transition:
                state = replace(
                    state,
                    glow_target=0.0,
                    glow_deadline=None,
                    glow_release_pending=False,
                    glow_index=None,
                )
            else:
                state = replace(
                    state,
                    glow_target=1.0,
                    glow_deadline=now + _GLOW_HOLD_SECONDS,
                    glow_release_pending=False,
                    glow_index=turns[-1]["index"],
                )
    else:
        final_longest = completed_longest
        if turns:
            final_longest = max(
                final_longest,
                float(turns[-1].get("weight")
                      or turns[-1].get("reply_chars") or 0))
        state = replace(state, reference_target=final_longest)
        if (was_running and turns and previous_last == turns[-1]["index"]):
            state = replace(
                state,
                settle_index=turns[-1]["index"],
                settle_progress=(
                    state.live_progress if state.live_started else 0.0),
                settle_target=float(
                    turns[-1].get("weight")
                    or turns[-1].get("reply_chars") or 0),
                settle_blend=0.0,
            )
        else:
            if state.settle_index not in indices:
                state = replace(state, settle_index=None)
            if state.settle_index is None and not _reference_pending(state):
                state = replace(state, reference=state.reference_target)
        state = replace(
            state,
            live_started=False,
            live_progress=0.0,
            live_target=0.0,
            glow_target=0.0,
            glow_release_pending=False,
        )
    state = replace(
        state,
        enter_index=enter_index,
        enter_progress=enter_progress,
    )
    return replace(state, phase=_phase_for(state, now))


def _apply_activity(state: TurnVisualState, event: OutputActivity) -> TurnVisualState:
    if not state.running:
        return state
    live_started = state.live_started
    live_progress = state.live_progress
    if not live_started:
        live_started = True
        live_progress = 0.0
    live_target = max(state.live_target, float(max(0, event.characters)))
    state = replace(
        state,
        live_started=live_started,
        live_progress=live_progress,
        live_target=live_target,
    )
    state = _release_glow_if_due(state, event.now)
    if state.glow_target > 0:
        state = replace(state, glow_release_pending=True)
    return replace(state, phase=_phase_for(state, event.now))


def _step_glow(state: TurnVisualState, alpha: float) -> TurnVisualState:
    if abs(state.glow_target - state.glow) > 0.01:
        glow = state.glow + (state.glow_target - state.glow) * alpha
    else:
        glow = state.glow_target
    return replace(state, glow=glow)


def _step_live(state: TurnVisualState, alpha: float,
               lift_alpha: float) -> tuple[TurnVisualState, bool]:
    changed = False
    live_progress = state.live_progress
    if abs(state.live_target - live_progress) > 1.0:
        live_progress += (state.live_target - live_progress) * alpha
        changed = True
    elif live_progress != state.live_target:
        live_progress = state.live_target
        changed = True
    live_lift = state.live_lift
    lifting = state.running or state.settle_index is not None
    if lifting and live_lift < 1.0:
        live_lift = min(1.0, live_lift + (1.0 - live_lift) * lift_alpha)
        if live_lift >= 0.99:
            live_lift = 1.0
        changed = True
    reference = state.reference
    reference_target = state.reference_target
    if (_reference_pending(state)
            and reference is not None and reference_target is not None):
        reference += (reference_target - reference) * alpha
        changed = True
    elif reference is not None and reference != reference_target:
        reference = reference_target
        changed = True
    return replace(
        state,
        live_progress=live_progress,
        live_lift=live_lift,
        reference=reference,
    ), changed


def _step_settle(state: TurnVisualState, alpha: float) -> tuple[TurnVisualState, bool]:
    if state.settle_index is None:
        return state, False
    changed = False
    progress = state.settle_progress
    if abs(state.settle_target - progress) > 0.5:
        progress += (state.settle_target - progress) * alpha
        changed = True
    else:
        progress = state.settle_target
        changed = True
    blend = state.settle_blend
    if blend < 1.0:
        blend = min(1.0, blend + (1.0 - blend) * alpha)
        changed = True
    settle_index: int | None = state.settle_index
    if abs(state.settle_target - progress) <= 0.5 and blend >= 0.99:
        progress = state.settle_target
        blend = 1.0
        settle_index = None
    return replace(
        state,
        settle_index=settle_index,
        settle_progress=progress,
        settle_blend=blend,
    ), changed


def _step_enter(state: TurnVisualState, alpha: float) -> TurnVisualState:
    if state.enter_index is None:
        return state
    progress = state.enter_progress
    if progress < 1.0:
        progress = min(1.0, progress + (1.0 - progress) * alpha)
    if progress >= 0.99:
        return replace(state, enter_index=None, enter_progress=1.0)
    return replace(state, enter_progress=progress)


def _apply_tick(state: TurnVisualState, event: AnimationTick) -> TurnVisualTransition:
    state = _release_glow_if_due(state, event.now)
    state = _step_glow(state, _frame_alpha(_GLOW_STEP, event.dt_ms))
    state, live_changed = _step_live(
        state,
        _frame_alpha(_LIVE_STEP, event.dt_ms),
        _frame_alpha(_LIFT_STEP, event.dt_ms),
    )
    state, settle_changed = _step_settle(
        state, _frame_alpha(_LIVE_STEP, event.dt_ms))
    state = _step_enter(state, _frame_alpha(_ENTER_STEP, event.dt_ms))
    state = replace(state, phase=_phase_for(state, event.now))
    return TurnVisualTransition(
        state,
        layout_changed=live_changed or settle_changed,
    )


def _snap(state: TurnVisualState, now: float) -> TurnVisualState:
    state = _release_glow_if_due(state, now)
    lifting = state.running or state.settle_index is not None
    state = replace(
        state,
        glow=state.glow_target,
        live_progress=state.live_target,
        live_lift=1.0 if lifting else state.live_lift,
    )
    if state.reference_target is not None:
        state = replace(state, reference=state.reference_target)
    if state.settle_index is not None:
        state = replace(
            state,
            settle_progress=state.settle_target,
            settle_blend=1.0,
            settle_index=None,
        )
    if state.enter_index is not None:
        state = replace(state, enter_progress=1.0, enter_index=None)
    return replace(state, phase=_phase_for(state, now))


def reduce_turn_visual(state: TurnVisualState,
                       event: TurnVisualEvent) -> TurnVisualTransition:
    """Advance minimap visual state without Qt or wall-clock access."""
    if isinstance(event, ResetVisual):
        next_state = TurnVisualState()
        return TurnVisualTransition(
            next_state,
            (
                _effect(TurnVisualEffectKind.STOP_ANIMATION),
                _effect(TurnVisualEffectKind.STOP_SPIN),
                _effect(TurnVisualEffectKind.REQUEST_PAINT),
            ),
        )
    if isinstance(event, TurnsChanged):
        next_state = _apply_turn_change(state, event)
        return TurnVisualTransition(
            next_state, _entry_effects(next_state))
    if isinstance(event, OutputActivity):
        if not state.running:
            return TurnVisualTransition(state, ignored="no live turn")
        next_state = _apply_activity(state, event)
        return TurnVisualTransition(
            next_state, _entry_effects(next_state))
    if isinstance(event, AnimationTick):
        return _apply_tick(state, event)
    return TurnVisualTransition(state, ignored="unknown visual event")


def snap_turn_visual(state: TurnVisualState, now: float) -> TurnVisualState:
    return _snap(state, now)


def animation_pending(state: TurnVisualState) -> bool:
    return _animation_pending(state)


def glow_hold_pending(state: TurnVisualState, now: float) -> bool:
    return _glow_hold_pending(state, now)

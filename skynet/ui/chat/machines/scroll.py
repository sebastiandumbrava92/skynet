"""Qt-free scroll intent state for the chat transcript.

The reducer owns follow, pause, restore, unread, and timer intent. The Qt
adapter measures the scrollbar, captures anchors, and executes effects; it must
not reinterpret these modes itself.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

VERIFY_DELAYS_MS = (60, 120, 180, 300)


class ScrollMode(StrEnum):
    FOLLOWING = "following"
    PAUSED = "paused"
    RESTORING = "restoring"
    SUSPENDED = "suspended"


class ScrollEffectKind(StrEnum):
    START_SCROLL_TIMER = "start_scroll_timer"
    START_SETTLE_TIMER = "start_settle_timer"
    START_VERIFY_TIMER = "start_verify_timer"
    CANCEL_TIMERS = "cancel_timers"
    SCROLL_TO_MAX = "scroll_to_max"
    UPDATE_PILL = "update_pill"
    UPDATE_MINIMAP = "update_minimap"
    CLEAR_FOCUS = "clear_focus"
    SCHEDULE_OLDER_AUTOLOAD = "schedule_older_autoload"


@dataclass(frozen=True, slots=True)
class ScrollEffect:
    kind: ScrollEffectKind
    delay_ms: int = 0


@dataclass(frozen=True, slots=True)
class ScrollAnchor:
    message_index: int
    top: int


@dataclass(frozen=True, slots=True)
class RestoreRequest:
    chat_id: str | None
    render_revision: int
    user_revision: int
    follow: bool
    value: int | None
    anchor: ScrollAnchor | None


@dataclass(frozen=True, slots=True)
class ScrollState:
    chat_id: str | None = None
    render_revision: int = 0
    user_revision: int = 0
    follow: bool = True
    unread: bool = False
    restore: RestoreRequest | None = None
    restore_pending: bool = False
    verify_attempt: int = 0
    last_value: int = 0
    suspended: bool = False

    @property
    def mode(self) -> ScrollMode:
        if self.suspended:
            return ScrollMode.SUSPENDED
        if self.restore_pending:
            return ScrollMode.RESTORING
        if self.follow:
            return ScrollMode.FOLLOWING
        return ScrollMode.PAUSED

    def restore_valid(self) -> bool:
        request = self.restore
        return bool(
            request is not None
            and request.chat_id == self.chat_id
            and request.render_revision == self.render_revision
            and request.user_revision == self.user_revision
        )

# -- events -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ChatChanged:
    chat_id: str | None
    follow: bool = True


@dataclass(frozen=True, slots=True)
class SetFollow:
    follow: bool


@dataclass(frozen=True, slots=True)
class SetUnread:
    unread: bool


@dataclass(frozen=True, slots=True)
class UserScrolled:
    value: int
    maximum: int
    moving_down: bool
    slider_down: bool
    anchor: ScrollAnchor | None = None


@dataclass(frozen=True, slots=True)
class ScheduleFollow:
    value: int | None = None
    anchor: ScrollAnchor | None = None
    force: bool = False


@dataclass(frozen=True, slots=True)
class ScheduleRestore:
    value: int | None
    anchor: ScrollAnchor | None = None


@dataclass(frozen=True, slots=True)
class JumpToBottom:
    value: int


@dataclass(frozen=True, slots=True)
class Pause:
    pass


@dataclass(frozen=True, slots=True)
class RenderStarted:
    force_bottom: bool = False


@dataclass(frozen=True, slots=True)
class RememberValue:
    value: int


@dataclass(frozen=True, slots=True)
class ViewportResized:
    value: int
    anchor: ScrollAnchor | None = None


@dataclass(frozen=True, slots=True)
class RangeChanged:
    minimum: int
    maximum: int


@dataclass(frozen=True, slots=True)
class RestartRestoreTimer:
    pass


@dataclass(frozen=True, slots=True)
class RestoreSettled:
    pass


@dataclass(frozen=True, slots=True)
class RestoreInvalidated:
    pass


@dataclass(frozen=True, slots=True)
class SetSuspended:
    suspended: bool


@dataclass(frozen=True, slots=True)
class OutputArrived:
    pass


ScrollEvent = (
    ChatChanged | SetFollow | SetUnread | UserScrolled | ScheduleFollow
    | ScheduleRestore | JumpToBottom | Pause | RenderStarted | RememberValue
    | ViewportResized | RangeChanged | RestartRestoreTimer | RestoreSettled
    | RestoreInvalidated | SetSuspended | OutputArrived
)


@dataclass(frozen=True, slots=True)
class ScrollTransition:
    state: ScrollState
    effects: tuple[ScrollEffect, ...] = ()
    ignored: str = ""


def follow_after_scroll(value: int, maximum: int, moving_down: bool,
                        slider_down: bool) -> bool:
    """Return whether a user scroll should resume following output."""
    distance = maximum - value
    return not slider_down and distance <= 24


def _effect(kind: ScrollEffectKind, delay_ms: int = 0) -> ScrollEffect:
    return ScrollEffect(kind, delay_ms)


def _restore_request(state: ScrollState, follow: bool,
                     value: int | None, anchor: ScrollAnchor | None
                     ) -> RestoreRequest:
    return RestoreRequest(
        chat_id=state.chat_id,
        render_revision=state.render_revision,
        user_revision=state.user_revision,
        follow=follow,
        value=value,
        anchor=anchor,
    )


def _start_restore_effects() -> tuple[ScrollEffect, ...]:
    return (
        _effect(ScrollEffectKind.START_SCROLL_TIMER),
        _effect(ScrollEffectKind.START_SETTLE_TIMER),
    )


def _reduce_session_event(state: ScrollState,
                         event: ScrollEvent) -> ScrollTransition:
    if isinstance(event, ChatChanged):
        next_state = replace(
            state,
            chat_id=event.chat_id,
            follow=bool(event.follow),
            unread=False,
            restore=None,
            restore_pending=False,
            verify_attempt=0,
            suspended=False,
        )
        return ScrollTransition(next_state, (
            _effect(ScrollEffectKind.CANCEL_TIMERS),
            _effect(ScrollEffectKind.UPDATE_PILL),
            _effect(ScrollEffectKind.UPDATE_MINIMAP),
        ))
    if isinstance(event, SetFollow):
        follow = bool(event.follow)
        next_state = replace(
            state,
            follow=follow,
            unread=False if follow else state.unread,
        )
        return ScrollTransition(next_state, (
            _effect(ScrollEffectKind.UPDATE_PILL),
        ))
    if isinstance(event, SetUnread):
        unread = bool(event.unread) and not state.follow
        return ScrollTransition(replace(state, unread=unread), (
            _effect(ScrollEffectKind.UPDATE_PILL),
        ))
    if isinstance(event, Pause):
        next_state = replace(
            state,
            follow=False,
            user_revision=state.user_revision + 1,
            restore=None,
            restore_pending=False,
            verify_attempt=0,
        )
        return ScrollTransition(next_state, (
            _effect(ScrollEffectKind.CANCEL_TIMERS),
            _effect(ScrollEffectKind.UPDATE_PILL),
        ))
    if isinstance(event, RenderStarted):
        next_state = replace(
            state,
            render_revision=state.render_revision + 1,
            follow=True if event.force_bottom else state.follow,
            unread=False if event.force_bottom else state.unread,
        )
        return ScrollTransition(next_state)
    if isinstance(event, RememberValue):
        return ScrollTransition(replace(state, last_value=event.value))
    if isinstance(event, SetSuspended):
        return ScrollTransition(
            replace(state, suspended=bool(event.suspended)))
    return ScrollTransition(state, ignored="unknown session event")


def _reduce_scroll_event(state: ScrollState,
                        event: ScrollEvent) -> ScrollTransition:
    if isinstance(event, UserScrolled):
        follow = follow_after_scroll(
            event.value, event.maximum, event.moving_down, event.slider_down)
        next_state = replace(
            state,
            last_value=event.value,
            user_revision=state.user_revision + 1,
            follow=follow,
            unread=False if follow else state.unread,
            restore=None,
            restore_pending=False,
            verify_attempt=0,
        )
        effects = [
            _effect(ScrollEffectKind.CANCEL_TIMERS),
            _effect(ScrollEffectKind.UPDATE_PILL),
            _effect(ScrollEffectKind.UPDATE_MINIMAP),
        ]
        if not follow:
            next_state = replace(
                next_state,
                restore=_restore_request(
                    next_state, False, event.value, event.anchor),
                restore_pending=True,
            )
            effects.extend(_start_restore_effects())
            effects.append(_effect(ScrollEffectKind.CLEAR_FOCUS))
            effects.append(_effect(ScrollEffectKind.SCHEDULE_OLDER_AUTOLOAD))
        return ScrollTransition(next_state, tuple(effects))
    if isinstance(event, ScheduleFollow):
        follow = bool(event.force or state.follow)
        if not follow:
            return ScrollTransition(state, ignored="follow was not requested")
        next_state = replace(
            state,
            follow=True,
            unread=False,
            restore=_restore_request(state, True, event.value, event.anchor),
            restore_pending=True,
            verify_attempt=0,
        )
        effects = list(_start_restore_effects())
        if event.force:
            effects.insert(0, _effect(ScrollEffectKind.SCROLL_TO_MAX))
            effects.append(_effect(ScrollEffectKind.UPDATE_PILL))
            effects.append(_effect(ScrollEffectKind.UPDATE_MINIMAP))
        return ScrollTransition(next_state, tuple(effects))
    if isinstance(event, ScheduleRestore):
        next_state = replace(
            state,
            follow=False,
            restore=_restore_request(
                state, False, event.value, event.anchor),
            restore_pending=True,
            verify_attempt=0,
        )
        return ScrollTransition(next_state, _start_restore_effects())
    if isinstance(event, JumpToBottom):
        next_state = replace(
            state,
            follow=True,
            unread=False,
            user_revision=state.user_revision + 1,
            restore=_restore_request(state, True, event.value, None),
            restore_pending=True,
            verify_attempt=0,
        )
        return ScrollTransition(next_state, (
            _effect(ScrollEffectKind.SCROLL_TO_MAX),
            *_start_restore_effects(),
            _effect(ScrollEffectKind.UPDATE_PILL),
            _effect(ScrollEffectKind.UPDATE_MINIMAP),
        ))
    if isinstance(event, ViewportResized):
        next_state = replace(
            state,
            restore=_restore_request(
                state, state.follow, event.value, event.anchor),
            restore_pending=True,
            verify_attempt=0,
        )
        return ScrollTransition(next_state, _start_restore_effects())
    return ScrollTransition(state, ignored="unknown scroll event")


def _reduce_range_event(state: ScrollState,
                        event: ScrollEvent) -> ScrollTransition:
    if isinstance(event, RestartRestoreTimer):
        if state.restore is None:
            return ScrollTransition(state, ignored="no restore request")
        return ScrollTransition(
            replace(state, restore_pending=True),
            (_effect(ScrollEffectKind.START_SCROLL_TIMER),),
        )
    if not isinstance(event, RangeChanged):
        return ScrollTransition(state, ignored="unknown range event")
    last_value = max(event.minimum, min(state.last_value, event.maximum))
    if state.restore is not None:
        if not state.restore_valid():
            if state.follow:
                next_state = replace(
                    state,
                    last_value=last_value,
                    restore=_restore_request(state, True, None, None),
                    restore_pending=True,
                    verify_attempt=0,
                )
                return ScrollTransition(next_state, (
                    *_start_restore_effects(),
                    _effect(ScrollEffectKind.UPDATE_PILL),
                    _effect(ScrollEffectKind.UPDATE_MINIMAP),
                ))
            next_state = replace(
                state,
                last_value=last_value,
                restore=None,
                restore_pending=False,
                verify_attempt=0,
            )
            return ScrollTransition(next_state, (
                _effect(ScrollEffectKind.CANCEL_TIMERS),
                _effect(ScrollEffectKind.UPDATE_PILL),
                _effect(ScrollEffectKind.UPDATE_MINIMAP),
            ))
        return ScrollTransition(
            replace(state, last_value=last_value, restore_pending=True),
            (
                _effect(ScrollEffectKind.START_SCROLL_TIMER),
                _effect(ScrollEffectKind.UPDATE_PILL),
                _effect(ScrollEffectKind.UPDATE_MINIMAP),
            ),
        )
    if state.follow:
        next_state = replace(
            state,
            last_value=last_value,
            restore=_restore_request(state, True, None, None),
            restore_pending=True,
        )
        return ScrollTransition(next_state, (
            *_start_restore_effects(),
            _effect(ScrollEffectKind.UPDATE_PILL),
            _effect(ScrollEffectKind.UPDATE_MINIMAP),
        ))
    return ScrollTransition(replace(state, last_value=last_value), (
        _effect(ScrollEffectKind.UPDATE_PILL),
        _effect(ScrollEffectKind.UPDATE_MINIMAP),
    ))


def _reduce_restore_event(state: ScrollState,
                          event: ScrollEvent) -> ScrollTransition:
    if isinstance(event, RestoreInvalidated):
        next_state = replace(
            state,
            restore=None,
            restore_pending=False,
            verify_attempt=0,
        )
        return ScrollTransition(next_state, (
            _effect(ScrollEffectKind.CANCEL_TIMERS),
            _effect(ScrollEffectKind.UPDATE_PILL),
            _effect(ScrollEffectKind.UPDATE_MINIMAP),
        ))
    if isinstance(event, OutputArrived):
        if state.follow or state.unread:
            return ScrollTransition(state)
        return ScrollTransition(replace(state, unread=True), (
            _effect(ScrollEffectKind.UPDATE_PILL),
        ))
    if not isinstance(event, RestoreSettled):
        return ScrollTransition(state, ignored="unknown restore event")
    request = state.restore
    if request is None:
        return ScrollTransition(state, ignored="no restore request")
    if not state.restore_valid():
        return ScrollTransition(
            replace(state, restore_pending=False),
            ignored="restore request is stale",
        )
    next_state = replace(
        state,
        follow=request.follow,
        restore_pending=False,
    )
    effects = [
        _effect(ScrollEffectKind.UPDATE_PILL),
        _effect(ScrollEffectKind.UPDATE_MINIMAP),
    ]
    if (not request.follow and request.anchor is not None
            and state.verify_attempt < len(VERIFY_DELAYS_MS)):
        delay = VERIFY_DELAYS_MS[state.verify_attempt]
        next_state = replace(
            next_state,
            verify_attempt=state.verify_attempt + 1,
            restore_pending=True,
        )
        effects.append(_effect(ScrollEffectKind.START_VERIFY_TIMER, delay))
    return ScrollTransition(next_state, tuple(effects))


def reduce_scroll(state: ScrollState, event: ScrollEvent) -> ScrollTransition:
    """Advance scroll intent without touching Qt or reading the clock."""
    if isinstance(event, (
            ChatChanged, SetFollow, SetUnread, Pause, RenderStarted,
            RememberValue, SetSuspended)):
        return _reduce_session_event(state, event)
    if isinstance(event, (
            UserScrolled, ScheduleFollow, ScheduleRestore, JumpToBottom,
            ViewportResized)):
        return _reduce_scroll_event(state, event)
    if isinstance(event, (RangeChanged, RestartRestoreTimer)):
        return _reduce_range_event(state, event)
    if isinstance(event, (
            RestoreSettled, RestoreInvalidated, OutputArrived)):
        return _reduce_restore_event(state, event)
    return ScrollTransition(state, ignored="unknown scroll event")

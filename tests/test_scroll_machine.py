"""Regression tests for chat scroll state machine edge cases."""

from skynet.ui.chat.machines.scroll import (
    RangeChanged,
    RenderStarted,
    ScheduleFollow,
    ScrollEffectKind,
    ScrollState,
    follow_after_scroll,
    reduce_scroll,
)


def test_follow_after_scroll_within_24px_dead_zone():
    # Within 24px of bottom without slider down should resume follow even if not moving_down.
    assert follow_after_scroll(value=980, maximum=1000, moving_down=False, slider_down=False) is True
    assert follow_after_scroll(value=976, maximum=1000, moving_down=False, slider_down=False) is True
    assert follow_after_scroll(value=975, maximum=1000, moving_down=False, slider_down=False) is False
    assert follow_after_scroll(value=980, maximum=1000, moving_down=False, slider_down=True) is False


def test_schedule_follow_force_scrolls_to_max_immediately():
    state = ScrollState(chat_id="c1", follow=False, last_value=200)
    transition = reduce_scroll(state, ScheduleFollow(force=True))
    assert transition.state.follow is True
    assert transition.state.restore_pending is True
    kinds = [effect.kind for effect in transition.effects]
    assert ScrollEffectKind.SCROLL_TO_MAX in kinds
    assert ScrollEffectKind.UPDATE_PILL in kinds


def test_range_changed_with_stale_restore_while_following_reschedules_follow():
    state = ScrollState(chat_id="c1", follow=False)
    t1 = reduce_scroll(state, ScheduleFollow(force=True))
    # A new render starts before the restore settles, invalidating render_revision.
    t2 = reduce_scroll(t1.state, RenderStarted(force_bottom=False))
    assert not t2.state.restore_valid()
    # RangeChanged should reschedule follow instead of dropping restore while follow=True.
    t3 = reduce_scroll(t2.state, RangeChanged(minimum=0, maximum=1200))
    assert t3.state.follow is True
    assert t3.state.restore is not None
    assert t3.state.restore_valid()
    assert t3.state.restore_pending is True
    kinds = [effect.kind for effect in t3.effects]
    assert ScrollEffectKind.START_SCROLL_TIMER in kinds

"""Turn reducer transitions and terminal outcome rules."""

from skynet.chat.lifecycle import (
    ApprovalRequested,
    ApprovalResolved,
    OutputReceived,
    Shutdown,
    StopRequested,
    TurnKind,
    TurnOutcome,
    TurnPhase,
    TurnRecord,
    WatchDetached,
    WorkerFailed,
    WorkerFinished,
    WorkerStopped,
    event_for_outcome,
)
from skynet.chat.lifecycle.reducer import reduce_turn


def _record(**fields):
    fields.setdefault("request_id", "r1")
    fields.setdefault("kind", TurnKind.CHAT)
    return TurnRecord(**fields)


def _record_with_output(**fields):
    record = _record(**fields)
    record.append_text("content", "hello")
    return record


def test_output_moves_starting_to_streaming():
    transition = reduce_turn(_record(), OutputReceived())

    assert transition.changed
    assert transition.record.phase is TurnPhase.STREAMING


def test_approval_round_trip():
    record = _record(phase=TurnPhase.STREAMING)
    awaiting = reduce_turn(record, ApprovalRequested())
    resolved = reduce_turn(awaiting.record, ApprovalResolved())

    assert awaiting.record.phase is TurnPhase.AWAITING_APPROVAL
    assert resolved.record.phase is TurnPhase.STREAMING


def test_stop_moves_to_finalizing_once():
    first = reduce_turn(_record(phase=TurnPhase.STREAMING), StopRequested())
    second = reduce_turn(first.record, StopRequested())

    assert first.record.phase is TurnPhase.FINALIZING
    assert not second.changed
    assert second.ignored


def test_finished_with_output_is_completed():
    transition = reduce_turn(_record_with_output(phase=TurnPhase.STREAMING), WorkerFinished())

    assert transition.terminal
    assert transition.record.outcome is TurnOutcome.COMPLETED
    assert transition.commands[0].outcome is TurnOutcome.COMPLETED


def test_finished_without_output_is_empty():
    transition = reduce_turn(_record(phase=TurnPhase.STREAMING), WorkerFinished())

    assert transition.record.outcome is TurnOutcome.EMPTY


def test_failed_and_stopped_carry_their_outcomes():
    failed = reduce_turn(_record(phase=TurnPhase.STREAMING), WorkerFailed("boom"))
    stopped = reduce_turn(_record(phase=TurnPhase.STREAMING), WorkerStopped())

    assert failed.record.outcome is TurnOutcome.FAILED
    assert failed.record.error == "boom"
    assert stopped.record.outcome is TurnOutcome.STOPPED


def test_watch_without_output_is_discarded():
    transition = reduce_turn(
        _record(kind=TurnKind.WATCH, phase=TurnPhase.STREAMING),
        WatchDetached(),
    )

    assert transition.record.outcome is TurnOutcome.DISCARDED


def test_shutdown_stops_a_turn():
    transition = reduce_turn(_record_with_output(phase=TurnPhase.STREAMING), Shutdown())

    assert transition.record.outcome is TurnOutcome.STOPPED


def test_terminal_turn_ignores_further_events():
    terminal = reduce_turn(
        _record_with_output(phase=TurnPhase.STREAMING), WorkerFinished()).record
    transition = reduce_turn(terminal, OutputReceived())

    assert not transition.changed
    assert "terminal" in transition.ignored


def test_event_for_outcome_maps_legacy_kinds():
    assert isinstance(event_for_outcome("stopped"), WorkerStopped)
    assert isinstance(event_for_outcome("failed"), WorkerFailed)
    assert isinstance(event_for_outcome("disconnected"), WatchDetached)
    assert isinstance(event_for_outcome("empty"), WorkerFinished)
    assert isinstance(event_for_outcome("completed"), WorkerFinished)

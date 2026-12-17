"""Transcript hiding, summarization, and work-collapse policy."""

from __future__ import annotations

import time

from skynet.domain.chat_data import (
    transcript_display_policy,
    transcript_display_steps,
)
from skynet.ui.chat.expansion import (
    expansion_scope,
    keys_for_scope,
    scoped_key,
)
from skynet.ui.chat.messages import ChatMessagesMixin
from skynet.ui.shared.widgets.trace_widgets import (
    GROUP_BODY_INDENT,
    ExecutionTrace,
    ThinkingStep,
)


def _settings(**overrides):
    values = {
        "chat_hide_thinking": False,
        "chat_hide_tool_calls": False,
        "chat_hide_shell_commands": False,
        "chat_summarize_actions": False,
        "chat_summarize_include_thinking": False,
        "chat_collapse_work": False,
    }
    values.update(overrides)
    return values


def _event(name, state="completed", *, started=0.0, finished=1.0, metadata=None):
    event = {
        "id": name,
        "name": name,
        "state": state,
        "started": started,
        "finished": finished,
    }
    if metadata is not None:
        event["metadata"] = metadata
    return event


def _thinking(text="plan", *, started=0.0, finished=1.0):
    return {
        "kind": "thinking",
        "text": text,
        "started": started,
        "finished": finished,
    }


def _tools(events, *, started=1.0, finished=2.0, tracked=True):
    return {
        "kind": "tools",
        "events": events,
        "started": started,
        "finished": finished,
        "approval_tracked": tracked,
    }


def _text(text="response", *, started=2.0, finished=2.1):
    return {
        "kind": "text",
        "text": text,
        "started": started,
        "finished": finished,
    }


def test_policy_defaults_and_overrides():
    policy = transcript_display_policy({})

    assert policy == {
        "hide_thinking": True,
        "hide_tool_calls": True,
        "hide_shell_commands": True,
        "collapse_work": False,
        "summarize_actions": True,
        "include_thinking": True,
        "hide_turn_summary": True,
        "truncate_prompts": True,
    }
    assert transcript_display_policy({
        "chat_collapse_work": True,
        "chat_summarize_actions": True,
        "chat_summarize_include_thinking": True,
    })["include_thinking"] is True


def test_summarize_without_thinking_keeps_thought_blocks_between_runs():
    steps = [
        _thinking(started=0.0, finished=1.0),
        _tools([_event("read_file", started=1.0, finished=1.5)],
               started=1.0, finished=1.5),
        _thinking("more", started=1.5, finished=2.0),
        _tools([_event("run_command", started=2.0, finished=3.0)],
               started=2.0, finished=3.0),
    ]

    rows = transcript_display_steps(
        steps, _settings(chat_summarize_actions=True))

    assert [row["kind"] for row in rows] == [
        "thinking", "aggregate", "thinking", "aggregate"]
    assert rows[1]["label"] == "Explored files"
    assert rows[3]["label"] == "Ran commands"


def test_summarize_includes_thinking_inside_one_evolving_label():
    steps = [
        _thinking(started=0.0, finished=1.0),
        _tools([
            _event("read_file", started=1.0, finished=1.5),
            _event("run_command", state="running",
                   started=1.5, finished=None),
        ], started=1.0, finished=None),
    ]

    rows = transcript_display_steps(steps, _settings(
        chat_summarize_actions=True,
        chat_summarize_include_thinking=True))

    assert len(rows) == 1
    assert rows[0]["kind"] == "aggregate"
    assert rows[0]["label"] == "Explored files, ran commands, finished thinking"
    assert rows[0]["running_label"] == (
        "Explored files, running commands, finished thinking")
    assert [child["kind"] for child in rows[0]["children"]] == [
        "thinking", "tools"]


def test_collapse_work_groups_text_boundaries_and_closes_with_hint():
    steps = [
        _thinking(started=0.0, finished=1.0),
        _tools([_event("read_file", started=1.0, finished=1.5)],
               started=1.0, finished=1.5),
        _text(started=2.0, finished=2.1),
        _tools([_event("write_file", started=2.5, finished=3.0)],
               started=2.5, finished=3.0),
    ]

    rows = transcript_display_steps(
        steps, _settings(chat_collapse_work=True), closed_at=3.8)

    assert [row["kind"] for row in rows] == ["work", "text", "work"]
    first, second = rows[0], rows[2]
    assert first["started"] == 0.0
    assert first["finished"] == 2.0
    assert second["started"] == 2.5
    assert second["finished"] == 3.8
    assert [child["kind"] for child in first["children"]] == [
        "thinking", "tools"]


def test_work_row_reports_failures_and_approval_wait():
    steps = [
        _thinking(started=0.0, finished=1.0),
        _tools([
            _event("run_command", state="failed", started=1.0, finished=2.0,
                   metadata={"approval_wait_seconds": 4.5}),
            _event("read_file", state="cancelled", started=2.0, finished=2.5),
        ], started=1.0, finished=2.5),
    ]

    work = transcript_display_steps(
        steps, _settings(chat_collapse_work=True))[0]

    assert work["failed"] == 1
    assert work["cancelled"] == 1
    assert work["approval_wait_seconds"] == 4.5
    assert work["detail"] == "read 1 file · ran 1 command · 1 thinking step"


def test_old_transcripts_omit_work_duration_without_approval_tracking():
    old = _tools([_event("read_file")], tracked=False)
    rows = transcript_display_steps(
        [_thinking(), old], _settings(chat_collapse_work=True))

    assert rows[0]["duration_available"] is False


def test_non_aggregateable_tools_stay_individual_rows():
    steps = [
        _tools([_event("read_file", started=0.0, finished=1.0)],
               started=0.0, finished=1.0),
        _tools([_event("subagent", started=1.0, finished=2.0)],
               started=1.0, finished=2.0),
    ]

    rows = transcript_display_steps(
        steps, _settings(chat_summarize_actions=True))

    assert [row["kind"] for row in rows] == ["aggregate", "tools"]


def test_hidden_generic_tools_join_the_surrounding_summary():
    steps = [
        _thinking(started=0.0, finished=1.0),
        _tools([_event("skill", started=1.0, finished=1.5)],
               started=1.0, finished=1.5),
    ]

    rows = transcript_display_steps(steps, _settings(
        chat_hide_tool_calls=True,
        chat_summarize_actions=True,
        chat_summarize_include_thinking=True))

    assert len(rows) == 1
    assert rows[0]["kind"] == "aggregate"
    assert rows[0]["label"] == "Used tools, finished thinking"
    assert [child["kind"] for child in rows[0]["children"]] == [
        "thinking", "tools"]


def test_hidden_generic_tools_lead_into_the_next_summary():
    steps = [
        _tools([_event("skill", started=0.0, finished=0.5)],
               started=0.0, finished=0.5),
        _thinking(started=0.5, finished=1.0),
    ]

    rows = transcript_display_steps(steps, _settings(
        chat_hide_tool_calls=True,
        chat_summarize_actions=True,
        chat_summarize_include_thinking=True))

    assert len(rows) == 1
    assert rows[0]["kind"] == "aggregate"
    assert rows[0]["label"] == "Used tools, finished thinking"
    assert [child["kind"] for child in rows[0]["children"]] == [
        "tools", "thinking"]


def test_active_generic_tool_stays_in_the_running_summary_label():
    steps = [
        _thinking(started=0.0, finished=1.0),
        _tools([_event("skill", state="running", started=1.0, finished=None)],
               started=1.0, finished=None),
    ]

    rows = transcript_display_steps(steps, _settings(
        chat_hide_tool_calls=True,
        chat_summarize_actions=True,
        chat_summarize_include_thinking=True))

    assert len(rows) == 1
    assert rows[0]["label"] == "Used tools, finished thinking"
    assert rows[0]["running_label"] == "Using tools, finished thinking"


def test_hidden_generic_tool_alone_keeps_an_expandable_summary():
    steps = [
        _tools([_event("skill", started=0.0, finished=0.5)],
               started=0.0, finished=0.5),
    ]

    rows = transcript_display_steps(steps, _settings(
        chat_hide_tool_calls=True,
        chat_summarize_actions=True))

    assert len(rows) == 1
    assert rows[0]["kind"] == "aggregate"
    assert rows[0]["label"] == "1 tool call"
    assert [child["kind"] for child in rows[0]["children"]] == ["tools"]


def test_visible_generic_tools_stay_individual_rows():
    steps = [
        _thinking(started=0.0, finished=1.0),
        _tools([_event("skill", started=1.0, finished=1.5)],
               started=1.0, finished=1.5),
    ]

    rows = transcript_display_steps(steps, _settings(
        chat_hide_tool_calls=False,
        chat_summarize_actions=True,
        chat_summarize_include_thinking=True))

    assert [row["kind"] for row in rows] == ["aggregate", "tools"]
    assert rows[0]["label"] == "Finished thinking"


def test_saved_message_uses_recorded_answer_start_for_work_duration():
    class _Messages(ChatMessagesMixin):
        settings = _settings(chat_collapse_work=True)

    steps = [
        _thinking(started=0.0, finished=1.0),
        _tools([_event("read_file", started=1.0, finished=2.0)],
               started=1.0, finished=2.0),
    ]
    message = {
        "content": "answer",
        "content_started_at": 3.25,
        "execution_steps": steps,
    }

    rows = _Messages()._visible_saved_steps(message, steps)

    assert rows[0]["kind"] == "work"
    assert rows[0]["finished"] == 3.25


def test_expansion_state_is_scoped_per_turn():
    assert expansion_scope("live-1", {}, 4) == "turn:live-1"
    assert expansion_scope(None, {"request_id": "saved-1"}, 4) == "turn:saved-1"
    assert expansion_scope(None, {}, 4) == "message:4"

    stored = {
        scoped_key("turn:one", "work:0"),
        scoped_key("turn:two", "work:0"),
    }

    assert keys_for_scope(stored, "turn:one") == {"work:0"}
    assert keys_for_scope(stored, "turn:two") == {"work:0"}
    assert keys_for_scope(stored, "turn:three") == set()


def test_thinking_step_reports_expansion_before_changing_height(qtbot):
    step = ThinkingStep("thought", {
        "kind": "thinking", "text": "plan", "started": 0.0, "finished": 1.0,
    })
    qtbot.addWidget(step)
    step.show()
    seen = []

    def observe(_key, _expanded):
        seen.append(step._body is not None and step._body.isVisible())

    step.expanded_changed.connect(observe)
    step.toggle.setChecked(True)

    assert seen == [False]
    assert step._body is not None and step._body.isVisible()


def test_thinking_step_updates_visible_body_text(qtbot):
    step = ThinkingStep("thought", {
        "kind": "thinking", "text": "plan", "started": 0.0, "finished": 1.0,
    }, expanded=True)
    qtbot.addWidget(step)
    step.show()
    assert step.body.toPlainText() == "plan"

    step.update_step({
        "kind": "thinking", "text": "plan with more detail",
        "started": 0.0, "finished": 1.0,
    }, live=False, expanded=True)

    assert step.body.toPlainText() == "plan with more detail"


def test_restored_expanded_thinking_row_keeps_saved_text(qtbot):
    trace = ExecutionTrace(expanded_keys={"step:0"})
    qtbot.addWidget(trace)
    trace.set_steps([{
        "kind": "thinking", "key": "step:0", "text": "saved reasoning",
        "started": 0.0, "finished": 1.0, "hidden": False,
    }], live=False)

    row = trace.rows[0][1]
    assert isinstance(row, ThinkingStep)
    assert row.toggle.isChecked()
    assert row.body.toPlainText() == "saved reasoning"


def test_thinking_step_jump_bottom_pill_scrolls_and_hides(qtbot):
    long_text = "\n".join(f"Reasoning line {i}" for i in range(60))
    step = ThinkingStep("thought", {
        "kind": "thinking", "text": long_text, "started": 0.0, "finished": 1.0,
    }, expanded=True)
    step.resize(500, 420)
    qtbot.addWidget(step)
    step.show()
    qtbot.waitUntil(lambda: step.body.verticalScrollBar().maximum() > 2)

    bar = step.body.verticalScrollBar()
    bar.setValue(0)
    qtbot.waitUntil(lambda: step._jump_bottom_button.isVisible())
    assert not step._jump_top_button.isVisible()

    step._jump_bottom_button.click()
    assert bar.value() == bar.maximum()
    assert not step._jump_bottom_button.isVisible()
    assert step._jump_top_button.isVisible()

    step.toggle.setChecked(False)
    assert not step._jump_top_button.isVisible()

    step.toggle.setChecked(True)
    assert step._jump_top_button.isVisible()

    step._jump_top_button.click()
    assert bar.value() == 0
    assert not step._jump_top_button.isVisible()
    assert step._jump_bottom_button.isVisible()


def test_thinking_step_jump_bottom_pill_hidden_for_short_text(qtbot):
    step = ThinkingStep("thought", {
        "kind": "thinking", "text": "short plan", "started": 0.0, "finished": 1.0,
    }, expanded=True)
    step.resize(500, 200)
    qtbot.addWidget(step)
    step.show()
    qtbot.waitUntil(lambda: step.body.isVisible())

    assert step.body.verticalScrollBar().maximum() == 0
    assert not step._jump_bottom_button.isVisible()
    assert not step._jump_top_button.isVisible()


def test_tool_step_refreshes_visible_shell_card_when_command_finishes(qtbot):
    from skynet.ui.shared.widgets.output_widgets import ShellEventCard
    from skynet.ui.shared.widgets.trace_widgets import ToolStep

    def shell(state, **metadata):
        return {
            "id": "shell-1",
            "kind": "shell",
            "name": "run_command",
            "state": state,
            "arguments": {"command": "sleep 10"},
            "metadata": {"command": "sleep 10", **metadata},
        }

    step = ToolStep("tools:0")
    qtbot.addWidget(step)
    step.show()
    step.update_step([shell("running")], "1 shell command", live=True)
    card = step._activity.rows["shell-1"]
    assert isinstance(card, ShellEventCard)

    step.update_step(
        [shell("completed", exit_code=0, output="done")],
        "1 shell command", live=False)

    assert step._activity.rows["shell-1"] is card
    assert card.state.text() == "Completed"
    assert card.exit_status.text() == "exit 0"


def test_execution_trace_renders_group_rows_and_preserves_expansion(qtbot):
    now = time.time()
    row = {
        "kind": "work",
        "key": "work:0",
        "first_index": 0,
        "started": now - 10,
        "finished": None,
        "active": True,
        "failed": 0,
        "cancelled": 0,
        "approval_wait_seconds": 2.0,
        "pending_since": now - 3,
        "duration_available": True,
        "detail": "read 1 file",
        "children": [
            {
                "kind": "aggregate",
                "key": "aggregate:0",
                "label": "Explored files",
                "running_label": "Exploring files",
                "active": True,
                "children": [],
            },
        ],
    }

    trace = ExecutionTrace()
    qtbot.addWidget(trace)
    trace.set_steps([row], live=True)

    widget = trace.rows[0][1]
    assert widget.toggle.text().startswith("Working · ")
    assert "waiting for approval" in widget.toggle.text()
    assert "waiting for approval" in widget.toggle.accessibleName()
    # The button reserves timer width; without left alignment Qt centers the
    # label inside it, which looks like an extra indent.
    assert "text-align: left" in widget.toggle.styleSheet()

    widget.toggle.setChecked(True)
    row["finished"] = now - 1
    row["active"] = False
    row["pending_since"] = None
    trace.set_steps([row], live=True)

    assert widget.toggle.isChecked()
    assert widget.toggle.text().startswith("Worked for ")
    assert not widget._timer.isActive()
    assert widget._body_trace is not None
    assert widget._body_trace.layout.contentsMargins().left() == GROUP_BODY_INDENT


def test_pending_approval_and_question_stay_visible_in_summarize_and_collapse():
    approval_ev = dict(
        _event("run_command", state="awaiting_approval", started=2.0,
               finished=None, metadata={"approval_requested_at": 2.0}),
        kind="shell")
    question_ev = dict(
        _event("ask_user", state="running", started=4.0, finished=None),
        kind="question")
    read_ev = dict(
        _event("read_file", started=1.5, finished=1.9), kind="read")
    steps = [
        _thinking(started=1.0, finished=1.5),
        _tools([read_ev], started=1.5, finished=1.9),
        _tools([approval_ev], started=2.0, finished=None),
        _tools([question_ev], started=4.0, finished=None),
    ]

    summarized = transcript_display_steps(
        steps, _settings(chat_summarize_actions=True))
    assert [row["kind"] for row in summarized] == [
        "thinking", "aggregate", "tools", "tools"]
    assert summarized[2]["events"][0]["state"] == "awaiting_approval"
    assert summarized[3]["events"][0]["kind"] == "question"

    collapsed = transcript_display_steps(
        steps, _settings(chat_collapse_work=True))
    assert [row["kind"] for row in collapsed] == ["work", "tools", "tools"]
    assert collapsed[0]["pending_since"] == 2.0
    assert collapsed[0]["finished"] is None
    assert collapsed[1]["events"][0]["state"] == "awaiting_approval"
    assert collapsed[2]["events"][0]["kind"] == "question"


def test_mixed_hidden_and_visible_tools_preserve_aggregate_order():
    steps = [_tools([
        dict(_event("read_file", started=1.0, finished=1.5), kind="read"),
        dict(_event("run_command", started=1.5, finished=2.0), kind="shell"),
    ], started=1.0, finished=2.0)]
    rows = transcript_display_steps(
        steps, _settings(chat_hide_tool_calls=True, chat_hide_shell_commands=False,
                         chat_summarize_actions=True))
    assert len(rows) == 1
    assert rows[0]["kind"] == "aggregate"
    assert rows[0]["label"] == "Explored files, ran commands"


def test_unclosed_step_before_text_closes_work_segment():
    steps = [
        {"kind": "thinking", "text": "hmm", "started": 1.0, "finished": None},
        {"kind": "text", "text": "done", "started": 5.0, "finished": 6.0},
    ]
    rows = transcript_display_steps(steps, _settings(chat_collapse_work=True))
    assert rows[0]["kind"] == "work"
    assert rows[0]["finished"] == 5.0
    assert rows[0]["active"] is False


def test_duration_words_handles_subsecond_and_singular_units():
    from skynet.ui.shared.widgets.trace_widgets import (
        _duration_words,
        _finite_number,
    )

    assert _duration_words(0.4) == ""
    assert _duration_words(61) == "1 minute 1 second"
    assert _duration_words(3660) == "1 hour 1 minute"
    assert _finite_number(float("nan")) is None
    assert _finite_number(float("inf")) is None


def test_aggregate_row_does_not_start_timer(qtbot):
    row = {
        "kind": "aggregate",
        "key": "aggregate:0",
        "label": "Explored files",
        "running_label": "Exploring files",
        "started": time.time() - 5,
        "finished": None,
        "active": True,
        "children": [],
    }
    trace = ExecutionTrace()
    qtbot.addWidget(trace)
    trace.set_steps([row], live=True)

    widget = trace.rows[0][1]
    assert not widget._timer.isActive()

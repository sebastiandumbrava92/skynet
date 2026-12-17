"""Repaint batching, summary intent, and tool-trace coalescing.

These fixtures mirror the real transcript scroll structure (a resizable
``QScrollArea`` whose widget is a reading-area wrapper around the content
widget) without requiring a full ``SkynetWindow``.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import (
    QApplication,
    QLayout,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from skynet.chat.finalization import ChatFinalizationMixin
from skynet.chat.stream import ChatStreamMixin
from skynet.ui.chat.message_view import MessageViewFeature
from skynet.ui.chat.messages import ChatMessagesMixin
from skynet.ui.shared.widgets.components import ElidedLabel
from skynet.ui.shared.widgets.event_widgets import GenericEventCard, ToolActivity
from skynet.ui.shared.widgets.scroll_repaint import (
    activate_ancestor_layouts,
    hold_scroll_repaint,
    release_scroll_repaint,
    scroll_ancestor,
    scroll_repaint_batch,
)
from skynet.ui.shared.widgets.tool_cards import FileEditCard, TurnSummary
from skynet.ui.shared.widgets.trace_widgets import GroupStep


class PaintCounter(QWidget):
    def __init__(self, parent=None, *, fixed_height=140):
        super().__init__(parent)
        self.paint_count = 0
        self.setMinimumHeight(fixed_height)
        self.setFixedHeight(fixed_height)

    def paintEvent(self, event):
        self.paint_count += 1
        super().paintEvent(event)


class _ToggleCard(QWidget):
    """Minimal card whose body visibility the tests toggle inside a batch."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.toggle = QPushButton("Details")
        self.toggle.setCheckable(True)
        self.body = PaintCounter(self)
        self.body.hide()
        self.toggle.toggled.connect(self.body.setVisible)
        layout.addWidget(self.toggle)
        layout.addWidget(self.body)


def _scroll_fixture(qtbot, *, filler_height=520):
    host = QWidget()
    host_layout = QVBoxLayout(host)
    host_layout.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea(host)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    reading = QWidget()
    reading_layout = QVBoxLayout(reading)
    reading_layout.setContentsMargins(0, 0, 0, 0)
    reading_layout.addStretch(1)
    content = QWidget()
    content_layout = QVBoxLayout(content)
    content_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    content_layout.setContentsMargins(12, 10, 12, 10)
    content_layout.setSpacing(10)
    content_layout.addStretch(1)
    reading_layout.addWidget(content, 100)
    reading_layout.addStretch(1)
    # The real transcript centres ``chat_scroll_content`` inside the
    # reading-area wrapper that is ``scroll.widget()``.
    scroll.setWidget(reading)
    host_layout.addWidget(scroll)
    host.resize(480, 320)
    qtbot.addWidget(host)
    host.show()
    qtbot.wait(20)
    return SimpleNamespace(
        host=host, scroll=scroll, reading=reading, content=content,
        content_layout=content_layout)


def _add_card(fixture, card, *, filler_height=520):
    # Insert below any stretch last: simply append; order above stretch is
    # controlled by inserting before the stretch item when present.
    layout = fixture.content_layout
    layout.insertWidget(max(0, layout.count() - 1), card)
    card.show()
    if filler_height:
        filler = QWidget()
        filler.setFixedHeight(filler_height)
        layout.insertWidget(max(0, layout.count() - 1), filler)
    layout.activate()
    fixture.scroll.viewport().repaint()
    for _ in range(3):
        QApplication.processEvents()
    return card


def _summary_message():
    return {
        "role": "assistant",
        "created": 1_764_528_060.0,
        "metrics": {"elapsed_seconds": 1.2},
        "tool_events": [
            {
                "id": "file-1", "kind": "file_edit", "state": "completed",
                "metadata": {
                    "file": "some/very/long/path/to/a/module.py",
                    "operation": "Edited", "additions": 3, "deletions": 1,
                },
            },
            {
                "id": "shell-1", "kind": "shell", "state": "completed",
                "metadata": {"command": "pytest -q tests/test_example.py",
                             "exit_code": 0},
            },
        ],
    }


# -- shared primitive ---------------------------------------------------------


def test_scroll_ancestor_resolves_scroll_area_and_self(qtbot):
    fixture = _scroll_fixture(qtbot)
    card = _add_card(fixture, _ToggleCard())

    assert scroll_ancestor(card) is fixture.scroll
    assert scroll_ancestor(fixture.scroll) is fixture.scroll
    assert scroll_ancestor(None) is None
    activate_ancestor_layouts(card)  # exercised; must not raise


def test_batch_suppresses_intermediate_paint_and_settles_range_synchronously(qtbot):
    fixture = _scroll_fixture(qtbot)
    card = _add_card(fixture, _ToggleCard())
    fixture.scroll.viewport().repaint()
    qtbot.wait(10)
    before_max = fixture.scroll.verticalScrollBar().maximum()
    before_paints = card.body.paint_count

    with scroll_repaint_batch(card):
        card.body.setVisible(True)
        # Updates are held on the scroll area: no paint may escape mid-batch.
        assert not fixture.scroll.updatesEnabled()
        assert card.body.paint_count == before_paints

    assert fixture.scroll.updatesEnabled()
    # The scrollbar range is final immediately, before any event-loop turn.
    after_max = fixture.scroll.verticalScrollBar().maximum()
    assert after_max > before_max


def test_nested_batch_does_not_reenable_or_repaint_under_outer_owner(qtbot):
    fixture = _scroll_fixture(qtbot)
    card = _add_card(fixture, _ToggleCard())
    card.body.setFixedHeight(160)
    reading_height = fixture.reading.height()
    before_max = fixture.scroll.verticalScrollBar().maximum()

    # Mirror ``_suspend_chat_repaint``: disable the scroll area itself.
    fixture.scroll.setUpdatesEnabled(False)
    try:
        paints = card.body.paint_count
        with scroll_repaint_batch(card):
            card.body.setVisible(True)
        assert not fixture.scroll.updatesEnabled()
        assert card.body.paint_count == paints
        assert fixture.reading.height() == reading_height
        assert fixture.scroll.verticalScrollBar().maximum() == before_max
    finally:
        fixture.scroll.setUpdatesEnabled(True)
    fixture.scroll.viewport().repaint()
    qtbot.wait(30)
    assert card.body.paint_count > paints


def test_batch_accepts_scroll_area_directly_and_none(qtbot):
    fixture = _scroll_fixture(qtbot)
    _add_card(fixture, _ToggleCard())

    with scroll_repaint_batch(None):
        pass
    with scroll_repaint_batch(fixture.scroll):
        assert not fixture.scroll.updatesEnabled()
    assert fixture.scroll.updatesEnabled()


def test_two_scroll_areas_batch_independently(qtbot):
    first = _scroll_fixture(qtbot)
    second = _scroll_fixture(qtbot)
    card_a = _add_card(first, _ToggleCard())
    card_b = _add_card(second, _ToggleCard())
    first_max = first.scroll.verticalScrollBar().maximum()
    second_host_height = second.reading.height()
    second_max = second.scroll.verticalScrollBar().maximum()

    with scroll_repaint_batch(card_a):
        card_a.body.setVisible(True)

    assert first.scroll.updatesEnabled()
    assert second.scroll.updatesEnabled()
    assert first.scroll.verticalScrollBar().maximum() > first_max
    assert second.reading.height() == second_host_height
    assert second.scroll.verticalScrollBar().maximum() == second_max
    assert not card_b.body.isVisible()


def test_batch_deleted_card_does_not_leave_updates_disabled(qtbot):
    fixture = _scroll_fixture(qtbot)
    card = _add_card(fixture, _ToggleCard())

    with scroll_repaint_batch(card):
        card.body.setVisible(True)
        card.deleteLater()
        QApplication.processEvents()

    assert fixture.scroll.updatesEnabled()


def test_batch_restores_updates_when_body_raises(qtbot):
    fixture = _scroll_fixture(qtbot)
    card = _add_card(fixture, _ToggleCard())

    with pytest.raises(ValueError, match="boom"), scroll_repaint_batch(card):
        raise ValueError("boom")

    assert fixture.scroll.updatesEnabled()


def test_hold_release_helpers_respect_outer_owner(qtbot):
    fixture = _scroll_fixture(qtbot)
    card = _add_card(fixture, _ToggleCard())

    hold = hold_scroll_repaint(card)
    assert not fixture.scroll.updatesEnabled()
    release_scroll_repaint(hold)
    assert fixture.scroll.updatesEnabled()

    fixture.scroll.setUpdatesEnabled(False)
    try:
        outer_hold = hold_scroll_repaint(card)
        release_scroll_repaint(outer_hold)
        assert not fixture.scroll.updatesEnabled()
    finally:
        fixture.scroll.setUpdatesEnabled(True)


# -- TurnSummary ---------------------------------------------------------------


def test_turn_summary_emits_before_height_then_batches(qtbot):
    fixture = _scroll_fixture(qtbot)
    summary = _add_card(fixture, TurnSummary(_summary_message(), hidden=True))
    seen = []
    summary.expansion_changed.connect(
        lambda expanded: seen.append((expanded, not summary._summary_body.isHidden())))
    before_max = fixture.scroll.verticalScrollBar().maximum()

    summary._reveal.setChecked(True)  # user-intent path (direct toggle)

    assert seen == [(True, False)]
    assert not summary._summary_body.isHidden()
    assert fixture.scroll.verticalScrollBar().maximum() > before_max
    assert fixture.scroll.updatesEnabled()


def test_turn_summary_inner_details_emits_before_showing_body(qtbot):
    summary = TurnSummary(_summary_message())
    qtbot.addWidget(summary)
    summary.show()
    seen = []
    summary.expansion_changed.connect(
        lambda expanded: seen.append((expanded, not summary.body.isHidden())))

    summary.toggle.setChecked(True)

    assert seen == [(True, False)]
    assert not summary.body.isHidden()
    assert summary.toggle.text() == "Hide details"


def test_turn_summary_programmatic_setters_do_not_emit_intent(qtbot):
    summary = TurnSummary(_summary_message(), hidden=True)
    qtbot.addWidget(summary)
    summary.show()
    seen = []
    summary.expansion_changed.connect(seen.append)

    summary.set_summary_expanded(True)
    assert not summary._summary_body.isHidden()
    summary.set_expanded(True)
    assert not summary.body.isHidden()
    assert seen == []


def test_turn_summary_rows_are_elided_with_full_text_retained(qtbot):
    summary = TurnSummary(_summary_message())
    rows = list(summary.body.findChildren(ElidedLabel))
    assert rows
    for row in rows:
        assert not row.hasHeightForWidth()
        assert row.objectName() == "eventPath"
    joined_tooltip = "\n".join(row.toolTip() for row in rows)
    joined_accessible = "\n".join(row.accessibleName() for row in rows)
    assert "some/very/long/path/to/a/module.py" in joined_tooltip
    assert "pytest -q tests/test_example.py" in joined_tooltip
    assert "some/very/long/path/to/a/module.py" in joined_accessible
    assert "pytest -q tests/test_example.py" in joined_accessible


def test_turn_summary_command_keeps_full_command_in_tooltip_and_accessibility(qtbot):
    command = "pytest -q " + " ".join(f"tests/test_case_{index}.py" for index in range(30))
    assert len(command) > 180
    message = {
        "role": "assistant",
        "tool_events": [{
            "id": "shell-1", "kind": "shell", "state": "completed",
            "metadata": {"command": command, "exit_code": 0},
        }],
    }
    summary = TurnSummary(message)
    qtbot.addWidget(summary)
    row = next(
        row for row in summary.body.findChildren(ElidedLabel)
        if row.toolTip() == command)
    assert row.accessibleName() == f"$ {command}  exit 0"
    assert not row.hasHeightForWidth()


# -- leaf cards ----------------------------------------------------------------


def _file_event(state, *, patch="@@ -1 +1 @@\n-old\n+new\n"):
    return {
        "id": "file-1", "kind": "file_edit", "name": "write_file",
        "state": state,
        "arguments": {"path": "module.py"},
        "metadata": {"file": "module.py", "patch": patch},
    }


def test_file_edit_approval_autoexpand_is_programmatic(qtbot):
    activity = ToolActivity(interactive=True)
    qtbot.addWidget(activity)
    activity.show()
    tool_intent = []
    activity.expanded_changed.connect(lambda key, expanded: tool_intent.append((key, expanded)))

    activity.set_events([_file_event("running")], live=True)
    card = activity.rows["file-1"]
    assert isinstance(card, FileEditCard)
    card_intent = []
    card.expansion_changed.connect(card_intent.append)

    activity.set_events([_file_event("awaiting_approval")], live=True)

    assert card.toggle.isChecked()
    assert not card.body.isHidden()
    assert not card.approval_bar.isHidden()
    assert card_intent == []
    assert tool_intent == []


def test_direct_file_approval_keeps_approval_bar_visible(qtbot):
    activity = ToolActivity(interactive=True)
    qtbot.addWidget(activity)
    activity.show()

    activity.set_events([_file_event("running")], live=True)
    card = activity.rows["file-1"]
    assert card.approval_bar.isHidden()

    assert activity.show_approval("file-1") is True

    assert card.toggle.isChecked()
    assert not card.body.isHidden()
    assert not card.approval_bar.isHidden()


def test_generic_card_approval_autoexpand_is_programmatic(qtbot):
    event = {
        "id": "tool-1", "kind": "tool", "name": "mystery_tool",
        "state": "awaiting_approval", "arguments": {"x": 1}, "metadata": {},
    }
    card = GenericEventCard(event, interactive=True)
    qtbot.addWidget(card)
    intent = []
    card.expansion_changed.connect(intent.append)

    card.update_event(event)

    assert card.toggle.isChecked()
    assert intent == []


def test_leaf_card_user_toggle_emits_intent(qtbot):
    card = FileEditCard(_file_event("completed"))
    qtbot.addWidget(card)
    intent = []
    card.expansion_changed.connect(intent.append)

    card.toggle.setChecked(True)

    assert intent == [True]
    assert not card.body.isHidden()


def test_group_step_approval_does_not_emit_row_intent(qtbot):
    row = {
        "kind": "work", "key": "work:0",
        "started": 100.0, "finished": None, "active": True,
        "children": [{
            "kind": "tools", "key": "step:0",
            "events": [_file_event("awaiting_approval")],
        }],
    }
    group = GroupStep("work:0", row, interactive=True)
    qtbot.addWidget(group)
    emissions = []
    group.expanded_changed.connect(lambda key, expanded: emissions.append((key, expanded)))

    shown = group.show_approval("file-1")

    assert shown is True
    assert group.toggle.isChecked()
    assert group._body_trace is not None and not group._body_trace.isHidden()
    assert emissions == []
    # Approval auto-expansion is not user intent: a later programmatic
    # expansion state update must still be able to update the row.
    assert group._user_toggled is False
    group.update_row(row, live=False, expanded=False)
    assert not group.toggle.isChecked()
    assert group._body_trace.isHidden()


def test_tool_activity_restoration_is_programmatic(qtbot):
    activity = ToolActivity(expanded_keys={"file-1"}, interactive=True)
    qtbot.addWidget(activity)
    intent = []
    activity.expanded_changed.connect(lambda key, expanded: intent.append((key, expanded)))

    activity.set_events([_file_event("completed")], live=True)
    card = activity.rows["file-1"]

    assert card.toggle.isChecked()
    assert intent == []


# -- summary scroll wiring ------------------------------------------------------


class _SummaryHost(ChatMessagesMixin):
    def __init__(self, scroll):
        self.parent = QObject()
        self.host = SimpleNamespace(chat_scroll=scroll)
        self.following = True
        self.pause_count = 0
        self.pinned_count = 0

    def scroll_following(self):
        return self.following

    def _pause_chat_follow(self):
        self.pause_count += 1
        self.following = False

    def _schedule_pinned_header_update(self):
        self.pinned_count += 1


def test_make_turn_summary_wires_surface_handler_when_present(qtbot):
    recorded = []

    class _Surface:
        def on_turn_summary_toggled(self, chat_id, expanded, widget=None):
            recorded.append((chat_id, expanded, widget))

    feature = MessageViewFeature(_Surface(), settings={})
    frame = QWidget()
    qtbot.addWidget(frame)
    summary = feature._make_turn_summary(
        _summary_message(), frame, chat_id="chat-9")

    summary.toggle.setChecked(True)
    assert recorded == [("chat-9", True, summary)]

    summary.set_expanded(False)  # programmatic: no further intent
    assert recorded == [("chat-9", True, summary)]


def test_on_turn_summary_toggled_pauses_follow_only_on_expand(qtbot):
    fixture = _scroll_fixture(qtbot)
    summary = _add_card(fixture, TurnSummary(_summary_message()))
    host = _SummaryHost(fixture.scroll)
    revealed = []
    host._reveal_transcript_widget = lambda widget: revealed.append(widget)

    host._on_turn_summary_toggled("chat-1", True, summary)
    assert host.pause_count == 1
    assert host.pinned_count == 1
    qtbot.wait(10)
    assert revealed == [summary]

    host._on_turn_summary_toggled("chat-1", False, summary)
    assert host.pause_count == 1
    assert host.pinned_count == 2
    qtbot.wait(10)
    assert revealed == [summary]


# -- stream coalescing ----------------------------------------------------------


class _FakeTrace:
    def __init__(self):
        self.calls = []
        self.raise_on_set = False

    def set_steps(self, steps, live=False):
        if self.raise_on_set:
            raise RuntimeError("deleted")
        self.calls.append(("set_steps", live))

    def refresh_live(self, steps):
        self.calls.append(("refresh_live",))

    def show_approval(self, call_id):
        self.calls.append(("show_approval", call_id))
        return True


class _FakeTimer:
    def __init__(self):
        self.stopped = False

    def stop(self):
        self.stopped = True

    def interval(self):
        return 40

    def isActive(self):
        return False

    def start(self):
        pass


class _FakeViews:
    def __init__(self, mapping):
        self._mapping = mapping

    def get(self, request_id, key):
        return self._mapping.get((request_id, key))


class _StreamHarness(ChatStreamMixin, ChatFinalizationMixin):
    def __init__(self, trace=None):
        self.trace = trace
        self.host = SimpleNamespace(
            dirty_stream_ids=set(),
            stream_render_timer=_FakeTimer(),
            active_chat_id="c1",
            live_views=_FakeViews({("r1", "trace_widget"): trace} if trace else {}),
            shell_feature=SimpleNamespace(current_page="Chat"),
            closing=False,
        )
        self.requests = {
            "r1": {"chat_id": "c1", "content": "", "execution_steps": [],
                   "tool_events": []},
        }
        self.follow_calls = []
        self.scroll_calls = 0
        self.notified = 0
        self.queued = []
        self.actions = SimpleNamespace(
            schedule_scroll_to_bottom=self._schedule_scroll,
            scroll_repaint_batch=scroll_repaint_batch,
            attention=lambda _rid: None,
        )
        self.workers = {}

    # collaborators replaced for isolation
    def _schedule_scroll(self):
        self.scroll_calls += 1

    def _timeline_view(self, request):
        return "", [{"kind": "tools", "events": request.get("tool_events", [])}]

    def _queue_stream_render(self, request_id):
        self.queued.append(request_id)
        self.host.dirty_stream_ids.add(request_id)

    def inspector_changed(self):
        self.notified += 1

    def _turn_event(self, *_args):
        return None

    def _refresh_response_activity(self, *_args):
        pass

    def _on_written_file_event(self, *_args):
        pass

    def render_dashboard(self):
        pass

    def notify_needs_input(self, *_args):
        pass

    def _follow_live_output(self, request):
        self.follow_calls.append(request.get("chat_id") if request else None)

    def _request_text(self, request, key="content"):
        value = request.get(key)
        return value if isinstance(value, str) else ""

    def _clear_request_text(self, request, key):
        request[key] = ""

    def show_toast(self, *args, **kwargs):
        self.calls_toast = getattr(self, "calls_toast", 0) + 1


def test_sync_trace_marks_dirty_without_rendering(qtbot):
    trace = _FakeTrace()
    harness = _StreamHarness(trace)
    request = harness.requests["r1"]

    harness._sync_trace(request, "r1")

    assert trace.calls == []
    assert request.get("trace_dirty") is True
    assert harness.queued == ["r1"]


def test_sync_trace_without_widget_does_not_mark_dirty(qtbot):
    harness = _StreamHarness(None)
    request = harness.requests["r1"]

    harness._sync_trace(request, "r1")

    assert not request.get("trace_dirty")
    assert harness.queued == []


def test_flush_set_steps_once_when_dirty_then_clears(qtbot):
    trace = _FakeTrace()
    harness = _StreamHarness(trace)
    request = harness.requests["r1"]
    harness._sync_trace(request, "r1")
    harness._sync_trace(request, "r1")

    harness._flush_stream_updates()

    assert trace.calls == [("set_steps", True)]
    assert not request.get("trace_dirty")
    assert harness.scroll_calls == 1


def test_flush_refreshes_live_when_not_dirty(qtbot):
    trace = _FakeTrace()
    harness = _StreamHarness(trace)
    harness.host.dirty_stream_ids = {"r1"}

    harness._flush_stream_updates()

    assert trace.calls == [("refresh_live",)]


def test_flush_clears_dirty_on_runtime_error(qtbot):
    trace = _FakeTrace()
    trace.raise_on_set = True
    harness = _StreamHarness(trace)
    request = harness.requests["r1"]
    request["trace_dirty"] = True
    harness.host.dirty_stream_ids = {"r1"}

    harness._flush_stream_updates()  # must not raise

    assert not request.get("trace_dirty")


def test_flush_clears_dirty_for_background_chat_without_rendering(qtbot):
    trace = _FakeTrace()
    harness = _StreamHarness(trace)
    harness.host.active_chat_id = "other-chat"
    request = harness.requests["r1"]
    request["trace_dirty"] = True
    harness.host.dirty_stream_ids = {"r1"}

    harness._flush_stream_updates()

    assert not request.get("trace_dirty")
    assert trace.calls == []
    assert harness.scroll_calls == 0


def test_immediate_sync_trace_renders_and_clears_dirty(qtbot):
    trace = _FakeTrace()
    harness = _StreamHarness(trace)
    request = harness.requests["r1"]
    request["trace_dirty"] = True

    harness._sync_trace(request, "r1", immediate=True)

    assert trace.calls == [("set_steps", True)]
    assert not request.get("trace_dirty")


def _tool_event(request_id="r1", state="running"):
    return {
        "id": "t1", "kind": "tool", "name": "mystery_tool", "state": state,
        "arguments": {}, "metadata": {},
    }


def test_nonapproval_tool_event_coalesces_and_defers_follow(qtbot):
    trace = _FakeTrace()
    harness = _StreamHarness(trace)

    harness._on_tool_event("r1", _tool_event(state="running"))
    harness._on_tool_event("r1", _tool_event(state="streaming"))

    assert trace.calls == []
    assert harness.follow_calls == []
    assert harness.requests["r1"].get("trace_dirty") is True

    harness._flush_stream_updates()

    assert trace.calls == [("set_steps", True)]
    assert harness.scroll_calls == 1


def test_approval_tool_event_syncs_immediately(qtbot):
    trace = _FakeTrace()
    harness = _StreamHarness(trace)

    harness._on_tool_event("r1", _tool_event(state="awaiting_approval"))

    assert trace.calls == [("set_steps", True)]
    assert not harness.requests["r1"].get("trace_dirty")
    assert harness.follow_calls == ["c1"]


def test_approval_callback_refreshes_before_show_approval(qtbot):
    trace = _FakeTrace()
    harness = _StreamHarness(trace)
    harness.workers = {"r1": SimpleNamespace(cancelled=False)}
    harness.host.isActiveWindow = lambda: True

    harness._on_tool_approval_requested("r1", {"id": "t1"})

    assert trace.calls == [("set_steps", True), ("show_approval", "t1")]


"""Pinned transcript headers keep long expanded blocks easy to collapse."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, QPoint, Qt, QTimer
from PySide6.QtWidgets import QPushButton, QScrollArea, QVBoxLayout, QWidget

from skynet.ui.chat.pinned import pinned_candidate
from skynet.ui.chat.pinned_header import PINNED_HEADER_INSET, ChatPinnedHeaderMixin
from skynet.ui.shared.theme import (
    build_stylesheet,
    presentation_style,
    presentation_style_spec,
    set_presentation_style,
)
from skynet.ui.shared.widgets.pinned_header import PinnedRowHeader
from skynet.ui.shared.widgets.trace_widgets import ExecutionTrace


def test_pinned_candidate_needs_a_hidden_header_and_a_visible_body():
    visible = [{"header_bottom": 12, "body_bottom": 400, "depth": 0}]
    passed = [{"header_bottom": -300, "body_bottom": 0, "depth": 0}]

    assert pinned_candidate(visible, 0) is None
    assert pinned_candidate(passed, 0) is None


def test_pinned_candidate_picks_the_body_crossing_the_top_edge():
    rows = [
        {"header_bottom": 10, "body_bottom": 500, "depth": 0},
        {"header_bottom": -60, "body_bottom": 180, "depth": 0},
    ]

    candidate = pinned_candidate(rows, 0)

    assert candidate is not None
    assert candidate.index == 1


def test_pinned_candidate_prefers_the_outermost_nested_row():
    rows = [
        {"header_bottom": -200, "body_bottom": 700, "depth": 0},
        {"header_bottom": -90, "body_bottom": 420, "depth": 1},
    ]

    candidate = pinned_candidate(rows, 0)

    assert candidate is not None
    assert candidate.index == 0


def test_pinned_candidate_ignores_malformed_coordinates():
    rows = [
        {"header_bottom": None, "body_bottom": 300, "depth": 0},
        {"header_bottom": True, "body_bottom": 300, "depth": 0},
        "not a row",
    ]

    assert pinned_candidate(rows, 0) is None


def test_pinned_candidate_lingers_over_both_edges_while_pinned():
    rows = [{"header_bottom": 1, "body_bottom": 1, "depth": 0}]

    assert pinned_candidate(rows, 0) is None
    assert pinned_candidate(rows, 0, linger=2) is not None


def _work_row(live=False):
    now = time.time()
    row = {
        "kind": "work",
        "key": "work:0",
        "started": now - 120,
        "finished": now - 60,
        "active": False,
        "failed": 0,
        "cancelled": 0,
        "duration_available": True,
        "children": [
            {
                "kind": "thinking",
                "text": f"reasoning step {index}",
                "started": now - 100,
                "finished": now - 99,
            }
            for index in range(30)
        ],
    }
    if live:
        row.update({"started": now - 12, "finished": None, "active": True})
    return row


def _build_group(qtbot, live=False, style=None, expanded=True, tail_height=0,
                 row=None):
    spec = presentation_style_spec(style)
    host = QWidget()
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea(host)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    content = QWidget()
    content.setMaximumWidth(spec.transcript.max_width)
    content_layout = QVBoxLayout(content)
    content_layout.setContentsMargins(*spec.transcript.margins)
    content_layout.setSpacing(spec.transcript.spacing)
    frame = QWidget()
    frame_layout = QVBoxLayout(frame)
    frame_layout.setContentsMargins(*spec.transcript.assistant_margins)
    expanded_keys = {"work:0"} if expanded else set()
    trace = ExecutionTrace(frame, expanded_keys=expanded_keys)
    trace.expansion_scope = "turn:test"
    trace.set_steps([row or _work_row(live=live)], live=live)
    frame_layout.addWidget(trace)
    frame_layout.addStretch(1)
    content_layout.addWidget(frame)
    if tail_height:
        filler = QWidget()
        filler.setMinimumHeight(int(tail_height))
        content_layout.addWidget(filler)
    content_layout.addStretch(1)
    scroll.setWidget(content)
    layout.addWidget(scroll)
    host.resize(720, 320)
    qtbot.addWidget(host)
    host.show()
    qtbot.wait(30)
    return SimpleNamespace(
        host=host, scroll=scroll, content=content, frame=frame, trace=trace)


class _LiveCards:
    def __init__(self, cards=()):
        self._cards = list(cards)

    def cards(self):
        return list(self._cards)


class _Harness(ChatPinnedHeaderMixin):
    def __init__(self, host, scroll, content, frame):
        self.chat_area = host
        self.chat_scroll = scroll
        self.chat_scroll_content = content
        self._message_frames = {0: frame}
        self.host = SimpleNamespace(live_views=_LiveCards())
        self.parent = QObject()
        self.motion = None
        self._pinned_row = None
        self._pinned_width = 0
        self._pinned_header_pending = False
        self.pinned_header = PinnedRowHeader(host)
        self.pinned_header.clicked.connect(self._collapse_pinned_header)
        self._pinned_refresh_timer = QTimer(self.parent)
        self._pinned_refresh_timer.setInterval(500)
        self._pinned_refresh_timer.timeout.connect(self._refresh_pinned_header)
        self.pinned_header_shortcut = None
        self.following = False
        self.paused = False

    def scroll_following(self):
        return self.following

    def _pause_chat_follow(self):
        self.paused = True


def _harness(fixture):
    return _Harness(
        fixture.host, fixture.scroll, fixture.content, fixture.frame)


def test_expanded_group_reports_extent_below_the_header(qtbot):
    fixture = _build_group(qtbot)
    trace = fixture.trace
    group = trace.rows[0][1]
    bar = fixture.scroll.verticalScrollBar()

    assert bar.maximum() > 200
    bar.setValue(200)
    qtbot.wait(10)

    extent = group.pinned_extent(fixture.scroll.viewport())

    assert extent is not None
    header_bottom, body_bottom = extent
    assert header_bottom < 0
    assert body_bottom > 0


def test_pinned_ghost_collapses_block_and_returns_to_its_header(qtbot):
    fixture = _build_group(qtbot)
    group = fixture.trace.rows[0][1]
    bar = fixture.scroll.verticalScrollBar()
    bar.setValue(240)
    qtbot.wait(10)
    harness = _harness(fixture)
    harness.following = True
    changes = []
    group.expanded_changed.connect(
        lambda key, expanded: changes.append((key, expanded)))

    harness._update_pinned_header()

    overlay = harness.pinned_header
    assert overlay.isVisible()
    assert overlay.text() == group.toggle.text()
    expected_x = group.toggle.mapTo(fixture.host, QPoint(0, 0)).x()
    expected_y = fixture.scroll.viewport().mapTo(
        fixture.host, QPoint(0, 0)).y()
    assert overlay.x() == expected_x
    assert overlay.y() == expected_y + PINNED_HEADER_INSET

    overlay.click()
    qtbot.wait(20)

    assert not group.toggle.isChecked()
    assert group._body_trace is not None
    assert not group._body_trace.isVisible()
    assert changes == [("work:0", False)]
    assert harness.paused is True
    assert not overlay.isVisible()
    top = group.mapTo(fixture.scroll.viewport(), QPoint(0, 0)).y()
    assert top >= 0


def test_pinned_rows_walk_expanded_tool_activity_mapping(qtbot):
    now = time.time()
    event = {
        "id": "read-1",
        "kind": "read",
        "name": "read_file",
        "state": "completed",
        "started": now - 2,
        "finished": now - 1,
        "arguments": {"path": "module.py"},
        "metadata": {"path": "module.py"},
    }
    row = {
        "kind": "aggregate",
        "key": "aggregate:0",
        "label": "Explored files",
        "children": [
            {"kind": "tools", "key": "step:0", "events": [event]},
            {
                "kind": "thinking",
                "text": "after the tool",
                "started": now - 1,
                "finished": now,
            },
        ],
    }
    trace = ExecutionTrace()
    qtbot.addWidget(trace)
    trace.set_steps([row])

    group = trace.rows[0][1]
    group.set_expanded(True, force=True)
    tool_step = group._body_trace.rows[0][1]
    tool_step.set_expanded(True, force=True)
    later = group._body_trace.rows[1][1]
    # Tool activity keeps a call_id mapping, not the group body's pair list.
    assert isinstance(tool_step.activity.rows, dict)

    rows = list(group.pinned_rows())
    found = ChatPinnedHeaderMixin._find_trace_row(
        group._body_trace, "step:1")

    assert rows[0] is group
    assert tool_step in rows
    assert found is later


def test_pinned_ghost_mirrors_label_and_clears_its_source(qtbot):
    source = QPushButton("Worked for 2m 14s")
    qtbot.addWidget(source)
    overlay = PinnedRowHeader()
    qtbot.addWidget(overlay)
    row = SimpleNamespace(toggle=source)

    overlay.show_row(row)
    overlay.reveal()
    qtbot.wait(10)

    assert overlay.isVisible()
    assert overlay.text() == "Worked for 2m 14s"
    assert overlay.row is row
    assert "Collapse" in overlay.accessibleName()

    overlay.clear_row()
    assert not overlay.isVisible()
    assert overlay.row is None


def test_pinned_ghost_tracks_live_label_changes(qtbot):
    fixture = _build_group(qtbot)
    group = fixture.trace.rows[0][1]
    fixture.scroll.verticalScrollBar().setValue(240)
    qtbot.wait(10)
    harness = _harness(fixture)
    harness._update_pinned_header()
    first = harness.pinned_header.text()

    now = time.time()
    group._row["started"] = now - 500
    group._row["finished"] = now - 400
    group._refresh_label()
    harness._refresh_pinned_header()

    assert harness.pinned_header.text() == group.toggle.text()
    assert harness.pinned_header.text() != first


def test_live_trace_updates_emit_content_changed(qtbot):
    trace = ExecutionTrace()
    qtbot.addWidget(trace)
    changes = []
    trace.content_changed.connect(lambda: changes.append(True))
    row = _work_row(live=True)

    trace.set_steps([row], live=True)
    assert changes

    changes.clear()
    row["started"] -= 30
    trace.refresh_live([row])
    assert changes


def test_pinned_ghost_tracks_a_running_trace_in_place(qtbot):
    fixture = _build_group(qtbot, live=True)
    group = fixture.trace.rows[0][1]
    fixture.scroll.verticalScrollBar().setValue(240)
    qtbot.wait(10)
    harness = _harness(fixture)
    fixture.trace.content_changed.connect(harness._note_trace_content_changed)
    harness._update_pinned_header()
    first = harness.pinned_header.text()
    assert first.startswith("Working")

    step = dict(group._row)
    step["started"] = time.time() - 95
    fixture.trace.refresh_live([step])
    qtbot.wait(20)

    assert harness.pinned_header.text() == group.toggle.text()
    assert harness.pinned_header.text() != first


@pytest.mark.parametrize("style", ["classic", "layered", "capsule"])
def test_pinned_ghost_finds_a_running_live_card(qtbot, style):
    fixture = _build_group(qtbot, live=True, style=style)
    group = fixture.trace.rows[0][1]
    fixture.scroll.verticalScrollBar().setValue(240)
    qtbot.wait(10)
    harness = _harness(fixture)
    # A live turn is not in _message_frames until it finishes.
    harness._message_frames = {}
    harness.host = SimpleNamespace(
        live_views=_LiveCards([fixture.frame]))
    fixture.trace.content_changed.connect(harness._note_trace_content_changed)

    harness._update_pinned_header()

    overlay = harness.pinned_header
    assert overlay.isVisible()
    assert overlay.text() == group.toggle.text()

    step = dict(group._row)
    step["started"] = time.time() - 95
    fixture.trace.refresh_live([step])
    qtbot.wait(20)
    assert overlay.text() == group.toggle.text()


def test_pinned_ghost_ignores_live_cards_from_outside_the_transcript(qtbot):
    fixture = _build_group(qtbot)
    harness = _harness(fixture)
    harness._message_frames = {}
    stray = QWidget()
    qtbot.addWidget(stray)
    harness.host = SimpleNamespace(live_views=_LiveCards([stray]))

    assert harness._pinned_frames() == []


@pytest.mark.parametrize("style", ["classic", "layered", "capsule"])
def test_pinned_ghost_aligns_with_the_column_in_every_style(qtbot, style):
    fixture = _build_group(qtbot, style=style)
    group = fixture.trace.rows[0][1]
    fixture.scroll.verticalScrollBar().setValue(240)
    qtbot.wait(10)
    harness = _harness(fixture)

    harness._update_pinned_header()

    overlay = harness.pinned_header
    assert overlay.isVisible()
    header = group.toggle.mapTo(fixture.host, QPoint(0, 0))
    top = fixture.scroll.viewport().mapTo(fixture.host, QPoint(0, 0)).y()
    assert overlay.x() == header.x()
    assert overlay.y() == top + PINNED_HEADER_INSET
    assert overlay.geometry().right() <= fixture.host.width()


@pytest.mark.parametrize("style", ["classic", "layered", "capsule"])
def test_pinned_ghost_tracks_expanded_tool_rows_in_every_style(qtbot, style):
    row = _work_row()
    row["children"].append({
        "kind": "tools",
        "key": "step:tool",
        "events": [{
            "id": "read-1",
            "kind": "read",
            "name": "read_file",
            "state": "completed",
            "started": time.time() - 2,
            "finished": time.time() - 1,
            "arguments": {"path": "module.py"},
            "metadata": {"path": "module.py"},
        }],
    })
    fixture = _build_group(qtbot, style=style, row=row)
    group = fixture.trace.rows[0][1]
    tool_step = next(
        widget for kind, widget in group._body_trace.rows if kind == "tools")
    tool_step.set_expanded(True, force=True)
    fixture.scroll.verticalScrollBar().setValue(240)
    qtbot.wait(10)
    harness = _harness(fixture)

    harness._update_pinned_header()

    assert harness.pinned_header.isVisible()
    assert harness.pinned_header.row is group


@pytest.mark.parametrize("style", ["classic", "layered", "capsule"])
def test_pinned_header_style_rule_exists_in_every_presentation(style):
    original = presentation_style()
    set_presentation_style(style)
    try:
        sheet = build_stylesheet("graphite")
    finally:
        set_presentation_style(original)

    assert "QPushButton#pinnedRowHeader" in sheet


@pytest.mark.parametrize("live", [False, True])
def test_pinned_ghost_remains_reachable_after_latest_reply_jump(qtbot, live):
    fixture = _build_group(
        qtbot, live=live, expanded=False, tail_height=600)
    group = fixture.trace.rows[0][1]
    harness = _harness(fixture)
    if live:
        harness._message_frames = {}
        harness.host = SimpleNamespace(
            live_views=_LiveCards([fixture.frame]))
    fixture.trace.expanded_changed.connect(
        lambda key, expanded: harness._note_row_toggled(
            None, key, expanded, fixture.trace, "turn:test"))

    group.toggle.setChecked(True)
    qtbot.wait(30)
    assert harness._pinned_anchor is group
    harness._update_pinned_header()
    assert not harness.pinned_header.isVisible()

    bar = fixture.scroll.verticalScrollBar()
    bar.setValue(bar.maximum())
    harness._schedule_pinned_header_update()
    qtbot.wait(20)

    overlay = harness.pinned_header
    assert overlay.isVisible()
    assert overlay.text() == group.toggle.text()
    # The whole block is now above the viewport: the anchor, not the body
    # crossing the top edge, is what keeps the ghost available.
    viewport = fixture.scroll.viewport()
    group_top = group.mapTo(viewport, QPoint(0, 0)).y()
    assert group_top + group.height() <= 0

    overlay.click()
    qtbot.wait(20)

    assert not group.toggle.isChecked()
    assert not overlay.isVisible()
    assert harness._pinned_anchor is None
    assert group.mapTo(viewport, QPoint(0, 0)).y() >= 0


def test_pinned_anchor_rebinds_after_live_row_replacement(qtbot):
    fixture = _build_group(
        qtbot, live=True, expanded=False, tail_height=600)
    harness = _harness(fixture)
    fixture.trace.expanded_changed.connect(
        lambda key, expanded: harness._note_row_toggled(
            None, key, expanded, fixture.trace, "turn:test"))
    group = fixture.trace.rows[0][1]
    group.toggle.setChecked(True)
    qtbot.wait(20)
    assert harness._pinned_anchor is group

    # A live trace update removes and recreates the expanded row widget while
    # keeping the same scope and key.
    fixture.trace.set_steps([], live=True)
    harness._schedule_pinned_header_update()
    qtbot.wait(10)
    assert harness._pinned_anchor_key == (None, "turn:test", "work:0")
    assert not harness.pinned_header.isVisible()

    fixture.trace.set_steps([_work_row(live=True)], live=True)
    qtbot.wait(20)
    replacement = fixture.trace.rows[0][1]
    assert replacement is not group
    assert replacement.toggle.isChecked()

    bar = fixture.scroll.verticalScrollBar()
    bar.setValue(bar.maximum())
    harness._schedule_pinned_header_update()
    qtbot.wait(20)

    overlay = harness.pinned_header
    assert overlay.isVisible()
    assert overlay.text() == replacement.toggle.text()
    assert harness._pinned_anchor is replacement


def test_pinned_anchor_rebinds_when_display_policy_rekeys_the_row(qtbot):
    fixture = _build_group(
        qtbot, live=True, expanded=False, tail_height=600)
    harness = _harness(fixture)
    fixture.trace.expanded_changed.connect(
        lambda key, expanded: harness._note_row_toggled(
            None, key, expanded, fixture.trace, "turn:test"))
    group = fixture.trace.rows[0][1]
    group.toggle.setChecked(True)
    qtbot.wait(20)
    assert harness._pinned_anchor_key == (None, "turn:test", "work:0")

    rekeyed = _work_row(live=True)
    rekeyed["key"] = "work:42"
    # Force a new row widget instead of the in-place reuse path.
    fixture.trace.set_steps(
        [{"kind": "text", "text": "interlude"}], live=True)
    qtbot.wait(10)
    fixture.trace.expanded_keys.add("work:42")
    fixture.trace.set_steps([rekeyed], live=True)
    qtbot.wait(20)
    replacement = fixture.trace.rows[0][1]
    assert replacement is not group
    assert replacement.key == "work:42"
    assert replacement.toggle.isChecked()

    bar = fixture.scroll.verticalScrollBar()
    bar.setValue(bar.maximum())
    harness._schedule_pinned_header_update()
    qtbot.wait(20)

    assert harness.pinned_header.isVisible()
    assert harness.pinned_header.text() == replacement.toggle.text()
    assert harness._pinned_anchor is replacement


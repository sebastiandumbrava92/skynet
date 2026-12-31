"""Targeted checks for hot-path update and copy optimizations."""

from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QWidget

from skynet.ui.shared.widgets import output_widgets
from skynet.ui.shared.widgets.event_helpers import event_card_signature
from skynet.ui.shared.widgets.event_widgets import ToolActivity
from skynet.ui.shared.widgets.history_delegate import HistoryItemDelegate
from skynet.ui.shared.widgets.output_widgets import OutputEventCard, ShellEventCard


def _event(event_id, state="completed", output="one\n"):
    return {
        "id": event_id,
        "kind": "shell",
        "name": "run_command",
        "state": state,
        "arguments": {"command": f"echo {event_id}"},
        "metadata": {"command": f"echo {event_id}", "output": output},
    }


def test_event_signature_tracks_changed_values_without_copying():
    event = _event("shell-1")
    signature = event_card_signature(event)
    assert signature == event_card_signature(event)

    event["metadata"]["output"] = "two\n"
    assert signature != event_card_signature(event)

    event["state"] = "running"
    assert signature != event_card_signature(event)


def test_tool_activity_skips_unchanged_event_cards(qtbot):
    activity = ToolActivity()
    qtbot.addWidget(activity)
    first = _event("shell-1")
    second = _event("shell-2")
    activity.set_events([first, second], live=True)

    calls = []
    for key, card in activity.rows.items():
        original = card.update_event

        def counted(event, *, row_key=key, update=original):
            calls.append(row_key)
            update(event)

        card.update_event = counted

    # Same event objects ride along in every streamed trace snapshot.
    activity.set_events([first, second], live=True)
    assert calls == []

    updated = _event("shell-2", output="two\n")
    activity.set_events([first, updated], live=True)
    assert calls == ["shell-2"]


def test_shell_card_strips_ansi_lazily_on_copy(qtbot, monkeypatch):
    stripped = []
    original = output_widgets.strip_ansi

    def counted(text):
        stripped.append(text)
        return original(text)

    monkeypatch.setattr(output_widgets, "strip_ansi", counted)
    card = ShellEventCard({
        "id": "shell-1",
        "kind": "shell",
        "name": "run_command",
        "state": "running",
        "arguments": {"command": "printf done"},
        "metadata": {"command": "printf done", "output": "\x1b[32mdone\x1b[0m\n"},
    })
    qtbot.addWidget(card)
    assert stripped == []

    card._copy_output_text()
    assert stripped == ["\x1b[32mdone\x1b[0m\n"]
    assert QApplication.clipboard().text() == "done\n"


def test_output_card_parses_json_copy_lazily(qtbot, monkeypatch):
    parsed = []
    original = output_widgets._search_text

    def counted(output):
        parsed.append(output)
        return original(output)

    monkeypatch.setattr(output_widgets, "_search_text", counted)
    card = OutputEventCard({
        "id": "search-1",
        "kind": "search",
        "name": "search_text",
        "state": "completed",
        "metadata": {"query": "needle"},
        "output": '{"matches": [{"path": "a.py", "line": 3, "text": "needle"}]}',
    }, "search")
    qtbot.addWidget(card)
    assert parsed == []

    card._copy_content()
    card._copy_content()
    assert len(parsed) == 1
    assert "a.py" in QApplication.clipboard().text()


def test_history_delegate_reuses_derived_font_metrics(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    delegate = HistoryItemDelegate(parent)
    base = QFont()
    first_font, first_metrics = delegate._styled_font(base, 14)
    second_font, second_metrics = delegate._styled_font(base, 14)
    assert first_font is second_font
    assert first_metrics is second_metrics

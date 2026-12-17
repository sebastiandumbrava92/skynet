"""Completed turns show their local completion date and time."""

from datetime import datetime

from skynet.ui.shared.widgets.tool_cards import TurnSummary


def test_turn_summary_includes_completion_date_and_time(qtbot):
    completed = 1_764_528_060.0
    expected = datetime.fromtimestamp(completed).strftime("%b %d, %Y at %H:%M")
    message = {
        "role": "assistant",
        "created": completed,
        "metrics": {"elapsed_seconds": 1.2},
    }

    summary = TurnSummary(message)
    qtbot.addWidget(summary)

    text = summary.meta.text()
    assert "1.2s elapsed" in text
    assert f"Completed {expected}" in text


def test_hidden_turn_summary_starts_collapsed_and_reveals_details(qtbot):
    message = {
        "role": "assistant",
        "created": 1_764_528_060.0,
        "metrics": {"elapsed_seconds": 1.2},
    }

    summary = TurnSummary(message, hidden=True)
    qtbot.addWidget(summary)

    assert summary._summary_body.isHidden()
    assert "1.2s elapsed" in summary.meta.text()

    summary._reveal.click()

    assert not summary._summary_body.isHidden()


def test_visible_turn_summary_is_not_wrapped(qtbot):
    summary = TurnSummary({"role": "assistant"})
    qtbot.addWidget(summary)

    assert summary._reveal is None
    assert summary._summary_body is None
    assert not summary.meta.isHidden()

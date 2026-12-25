"""Dashboard active conversation card compactness behavior."""

from skynet.ui.shared.widgets.dashboard_card_widgets import ActiveConversationCard


def _lane(**overrides):
    lane = {
        'id': 'c1',
        'title': 'Background work',
        'state': 'running',
        'state_label': 'Running',
        'meta': 'Local · skynet · 1m 24s',
        'tooltip': 'Running\nBackground work',
        'activity': 'Running',
        'context_text': 'Context 41,000 tokens 32%',
        'context_percent': 32,
        'subagents': [],
        'queue_count': 0,
        'delivery': 'queue',
        'request_id': 'r1',
    }
    lane.update(overrides)
    return lane


def test_duplicate_activity_line_is_hidden(qtbot):
    card = ActiveConversationCard()
    qtbot.addWidget(card)

    card.update_lane(_lane(activity='Running'))

    assert card.activity.isHidden()
    assert card.activity.text() == ''
    assert card.activity.toolTip() == ''
    assert card.accessibleName() == 'Background work · Running'


def test_state_ellipsis_activity_is_treated_as_duplicate(qtbot):
    card = ActiveConversationCard()
    qtbot.addWidget(card)

    card.update_lane(_lane(activity='Running…'))

    assert card.activity.isHidden()


def test_distinct_activity_remains_visible_and_transitions_cleanly(qtbot):
    card = ActiveConversationCard()
    qtbot.addWidget(card)

    card.update_lane(_lane(activity='Answering…'))

    assert not card.activity.isHidden()
    assert card.activity.text() == 'Answering…'
    assert card.activity.toolTip() == 'Answering…'
    assert card.accessibleName() == 'Background work · Running · Answering…'

    card.update_lane(_lane(activity='Running'))

    assert card.activity.isHidden()
    assert card.activity.text() == ''


def test_steer_button_highlights_while_prompt_editor_is_open(qtbot):
    card = ActiveConversationCard()
    qtbot.addWidget(card)
    card.update_lane(_lane(delivery='steer'))

    card.steer_button.click()

    assert not card.editor.isHidden()
    assert card.steer_button.property('active') is True

    card.steer_button.click()

    assert card.editor.isHidden()
    assert card.steer_button.property('active') is False


def test_set_editor_open_clears_steer_highlight(qtbot):
    card = ActiveConversationCard()
    qtbot.addWidget(card)
    card.update_lane(_lane(delivery='steer'))

    card.set_editor_open(True)
    assert card.steer_button.property('active') is True

    card.set_editor_open(False)
    assert card.editor.isHidden()
    assert card.steer_button.property('active') is False

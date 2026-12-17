"""Answer forms submit from their "Other" response fields."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest

from skynet.ui.shared.widgets.form_card import FormCard


def _multi_select_form():
    return {
        'id': 'form-1',
        'title': 'Question',
        'fields': [{
            'key': 'choices',
            'title': 'Choices',
            'type': 'multiselect',
            'options': ['One', 'Two'],
            'custom': True,
        }],
    }


def test_enter_in_the_other_textarea_submits_the_answer(qtbot):
    card = FormCard(_multi_select_form())
    qtbot.addWidget(card)
    card.show()
    other = card.custom_controls['choices'][1]
    submitted = []
    card.submitted.connect(lambda form_id, answer: submitted.append((form_id, answer)))

    other.setPlainText('Custom answer')
    QTest.keyClick(other, Qt.Key.Key_Return)

    assert submitted == [('form-1', {'choices': ['Custom answer']})]


def test_shift_enter_keeps_editing_the_other_textarea(qtbot):
    card = FormCard(_multi_select_form())
    qtbot.addWidget(card)
    card.show()
    other = card.custom_controls['choices'][1]
    submitted = []
    card.submitted.connect(lambda form_id, answer: submitted.append((form_id, answer)))

    other.setPlainText('First')
    other.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClick(other, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)

    assert submitted == []
    assert other.toPlainText() == 'First\n'


def _string_form(**overrides):
    form = {
        'id': 'form-3',
        'title': 'Question',
        'fields': [{
            'key': 'choice',
            'title': 'Choice',
            'type': 'string',
            'options': ['One', 'Two'],
        }],
    }
    form.update(overrides)
    return form


def test_submit_locks_controls_until_an_error_recovers_them(qtbot):
    card = FormCard(_string_form())
    qtbot.addWidget(card)
    card.show()
    submitted = []
    card.submitted.connect(lambda form_id, answer: submitted.append((form_id, answer)))

    QTest.mouseClick(card.submit_button, Qt.MouseButton.LeftButton)

    assert submitted == [('form-3', {'choice': 'One'})]
    assert not card.submit_button.isEnabled()
    assert not card.dismiss_button.isEnabled()
    assert card.submit_button.text() == 'Submitting…'

    card.show_error('Could not send the answer.')

    assert card.submit_button.isEnabled()
    assert card.dismiss_button.isEnabled()
    assert card.submit_button.text() == 'Submit'
    assert card.error.text() == 'Could not send the answer.'
    assert card.error.isVisibleTo(card)


def test_a_lost_acknowledgement_does_not_strand_the_form(qtbot):
    card = FormCard(_string_form())
    qtbot.addWidget(card)
    card.show()

    assert card._begin_action('Submitting…') is True
    assert not card.submit_button.isEnabled()

    card._action_timed_out()

    assert card.submit_button.isEnabled()
    assert card.dismiss_button.isEnabled()
    assert 'No response from the agent service' in card.error.text()


def test_a_form_restored_as_submitting_can_recover(qtbot):
    card = FormCard(_string_form(_submitting=True))
    qtbot.addWidget(card)
    card.show()

    assert not card.submit_button.isEnabled()
    assert card.submit_button.text() == 'Submitting…'

    card._action_timed_out()

    assert card.submit_button.isEnabled()
    assert card.submit_button.text() == 'Submit'


def test_malformed_form_fields_render_and_submit_safely(qtbot):
    card = FormCard({
        'id': 'form-bad',
        'title': 123,
        'fields': [
            {'key': 'n', 'title': 'Number', 'type': 'number',
             'minimum': 'not-a-number', 'maximum': None, 'default': ['bad']},
            {'key': 'm', 'title': 'Multi', 'type': 'multiselect',
             'options': 'not-a-list', 'default': 7},
            {'key': 's', 'title': 'Text', 'type': 'string',
             'options': [123, {'value': 4, 'label': None}],
             'when': [None, 'not-a-dict']},
        ],
    })
    qtbot.addWidget(card)
    card.show()
    submitted = []
    card.submitted.connect(lambda form_id, answer: submitted.append((form_id, answer)))

    QTest.mouseClick(card.submit_button, Qt.MouseButton.LeftButton)

    assert submitted == [('form-bad', {'n': 0.0, 'm': [], 's': '123'})]


def test_enter_in_the_single_line_other_answer_submits(qtbot):
    card = FormCard({
        'id': 'form-2',
        'title': 'Question',
        'fields': [{
            'key': 'choice',
            'title': 'Choice',
            'type': 'string',
            'options': ['One', 'Two'],
            'custom': True,
        }],
    })
    qtbot.addWidget(card)
    card.show()
    other = card.custom_controls['choice'][1]
    submitted = []
    card.submitted.connect(lambda form_id, answer: submitted.append((form_id, answer)))

    other.setText('Custom answer')
    QTest.keyClick(other, Qt.Key.Key_Return)

    assert submitted == [('form-2', {'choice': 'Custom answer'})]

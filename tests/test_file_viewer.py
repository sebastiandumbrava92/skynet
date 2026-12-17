"""File Viewer window and feature smoke tests."""

from __future__ import annotations

import difflib
import hashlib
import re
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QFont, QGuiApplication, QTextCursor
from PySide6.QtWidgets import QPlainTextEdit

from skynet.chat.file_revisions import FileRevision
from skynet.chat.subagent import ChatSubagentMixin
from skynet.ui.file_viewer.feature import FileViewerFeature
from skynet.ui.file_viewer.text_view import FileTextView
from skynet.ui.file_viewer.window import FileViewerWindow
from skynet.ui.ports.host_actions import HostRuntimeActions
from skynet.ui.ports.host_adapters import HostChatActions
from skynet.ui.shared.theme import THEMES, theme_colors
from skynet.ui.shared.widgets.diff_widgets import (
    DiffView,
    _diff_html,
    _split_html,
)


def _patch(before, after):
    return ''.join(difflib.unified_diff(
        before.splitlines(True), after.splitlines(True),
        fromfile='file.py', tofile='file.py'))


def _history(first, second, final):
    return [
        FileRevision(
            key='local:e1', path='file.py', event_id='e1', turn_index=1,
            operation='Edited', patch=_patch(first, second), source='local'),
        FileRevision(
            key='local:e2', path='file.py', event_id='e2', turn_index=2,
            operation='Edited', patch=_patch(second, final), source='local'),
        FileRevision(
            key='disk:file.py', path='file.py', operation='Current',
            source='disk'),
    ]


def _disk_history():
    return [
        FileRevision(
            key='disk:file.py', path='file.py', operation='Current',
            source='disk'),
    ]


def _channel_delta(first, second):
    def channels(value):
        text = value.lstrip('#')
        return tuple(int(text[index:index + 2], 16) for index in (0, 2, 4))
    return max(abs(a - b) for a, b in zip(
        channels(first), channels(second), strict=False))


def test_changed_line_tint_matches_diff_additions():
    # The full-file view only marks added lines, so its cue must match the
    # addition tint in the Changes pane rather than borrowing the accent hue.
    for name, palette in THEMES.items():
        assert palette['change_bg'] == palette['diff_add_bg'], name


def test_every_theme_has_visible_diff_tints():
    # Diff tints sit under syntax-highlighted code, so they are intentionally
    # subtle, but they still need to read as a change and stay distinct from
    # each other on every palette.
    minimum = 10
    for name, palette in THEMES.items():
        for key in ('diff_add_bg', 'diff_del_bg'):
            assert key in palette, name
            assert _channel_delta(
                palette['code_bg'], palette[key]) >= minimum, (name, key)
        assert _channel_delta(
            palette['diff_add_bg'],
            palette['diff_del_bg']) >= minimum, name


def test_every_theme_has_visible_word_diff_tints():
    for name, palette in THEMES.items():
        for row_key, word_key in (
                ('diff_add_bg', 'diff_add_word_bg'),
                ('diff_del_bg', 'diff_del_word_bg')):
            assert word_key in palette, (name, word_key)
            assert _channel_delta(
                palette[row_key], palette[word_key]) >= 12, (name, word_key)


def test_diff_syntax_colors_are_inline():
    patch = _patch('def f():\n    return 1\n', 'def f():\n    return 2\n')
    for render in (_diff_html, _split_html):
        html, _rows = render(patch, 'file.py', word_level=False)
        assert 'class="' not in html
        assert re.search(r'style="color:\s*#[0-9A-Fa-f]{6}', html), html


def test_word_diff_keeps_syntax_colors_and_visible_spans():
    patch = _patch('def f():\n    return 1\n', 'def f():\n    return 2\n')
    for render in (_diff_html, _split_html):
        html, _rows = render(patch, 'file.py', word_level=True)
        assert 'background:#' in html
        assert re.search(
            r'style="[^"]*color:#[^"]*background:#[^"]*border-radius:2px',
            html), html


def test_changed_line_highlight_uses_the_dedicated_tint(qtbot):
    view = FileTextView()
    qtbot.addWidget(view)
    view.set_plain_text('one\ntwo\n', [2])
    expected = theme_colors()['change_bg']
    selections = view.extraSelections()
    assert len(selections) == 1
    background = selections[0].format.background().color().name()
    assert background == expected


def test_file_text_applies_syntax_highlighting_and_guards_large_files(qtbot):
    view = FileTextView()
    qtbot.addWidget(view)
    view.set_path('file.py')
    view.set_plain_text('def foo():\n    return 1\n')

    cursor = view.document().find('def')
    assert cursor.hasSelection()
    cursor.setPosition(cursor.selectionStart() + 1)
    assert cursor.charFormat().fontWeight() == QFont.Weight.Bold

    view.set_plain_text('x' * (view._SYNTAX_LIMIT + 1))
    assert view._syntax_tokens == []


def test_file_text_overview_marks_search_lines_and_navigates(qtbot):
    view = FileTextView()
    qtbot.addWidget(view)
    view.resize(500, 220)
    view.show()
    view.set_plain_text('\n'.join(f'line {index}' for index in range(100)))
    view.set_changed_lines([10, 90])
    view.set_search('line 50')
    qtbot.wait(10)

    assert view._search_lines == {51}
    assert view._changed_lines == {10, 90}

    view.overview_press(view._overview_area.height() - 1)
    assert view.textCursor().blockNumber() + 1 == 100
    view.overview_press(0)
    assert view.textCursor().blockNumber() + 1 == 1


def test_truncated_file_falls_back_to_plain_text(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    tab = window.open_file(
        'file.py', history=_disk_history(), current_text='def foo():\n',
        current_truncated=True)
    assert tab.text._syntax_tokens == []


def test_window_opens_full_file_read_only_and_reuses_tabs(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    first = 'a\nb\n'
    second = 'a\nB\n'
    final = 'a\nB\nc\n'
    tab = window.open_file(
        'file.py', history=_history(first, second, final),
        current_text=final)

    assert window.tabs.count() == 1
    assert tab.text.isReadOnly()
    assert tab.text.toPlainText() == final
    assert tab._selected_index == 2

    tab._navigate(-2)
    assert tab._selected_index == 0
    assert tab.text.toPlainText() == second

    again = window.open_file(
        'file.py', history=_history(first, second, final),
        current_text=final, focus_event_id='e1')
    assert window.tabs.count() == 1
    assert again is tab
    assert again._selected_index == 0


@pytest.mark.slow
def test_selecting_a_revision_starts_changes_at_the_top(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = ''.join(f'line {index}\n' for index in range(400))
    second = ''.join(
        f'line {index} edited\n' if index % 2 else f'line {index}\n'
        for index in range(400))
    third = ''.join(
        f'line {index} revised\n' if index % 3 else f'line {index}\n'
        for index in range(400))
    history = [
        FileRevision(
            key='local:e1', path='file.py', event_id='e1', turn_index=1,
            operation='Edited', patch=_patch(first, second), source='local'),
        FileRevision(
            key='local:e2', path='file.py', event_id='e2', turn_index=2,
            operation='Edited', patch=_patch(second, third), source='local'),
        FileRevision(
            key='disk:file.py', path='file.py', operation='Current',
            source='disk'),
    ]
    tab = window.open_file('file.py', history=history, current_text=third)
    tab.set_mode('changes')
    qtbot.wait(10)

    tab.revisions.setCurrentRow(2)
    qtbot.wait(10)
    scroll = tab.diff_scroll.verticalScrollBar()
    assert scroll.maximum() > 0
    scroll.setValue(scroll.maximum())
    assert scroll.value() > 0

    tab.revisions.setCurrentRow(1)
    qtbot.wait(10)

    assert tab._selected_index == 1
    assert scroll.value() == 0


def test_selecting_a_revision_jumps_to_its_changed_line(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = ''.join(f'line {index}\n' for index in range(400))
    second = first.replace('line 220\n', 'changed 220\n')
    final = second.replace('line 350\n', 'changed 350\n')
    history = [
        FileRevision(
            key='local:e1', path='file.py', event_id='e1', turn_index=1,
            operation='Edited', patch=_patch(first, second), source='local'),
        FileRevision(
            key='local:e2', path='file.py', event_id='e2', turn_index=2,
            operation='Edited', patch=_patch(second, final), source='local'),
        FileRevision(
            key='disk:file.py', path='file.py', operation='Current',
            source='disk'),
    ]
    tab = window.open_file('file.py', history=history, current_text=final)
    qtbot.wait(10)

    assert tab.text.textCursor().blockNumber() + 1 == 1
    tab.revisions.setCurrentRow(2)
    qtbot.wait(10)

    assert tab._selected_index == 0
    assert tab.text.textCursor().blockNumber() + 1 == 221
    assert tab.text.verticalScrollBar().value() > 0

    tab.revisions.setCurrentRow(1)
    qtbot.wait(10)

    assert tab._selected_index == 1
    assert tab.text.textCursor().blockNumber() + 1 == 351


def test_clicking_the_selected_revision_again_jumps_back_to_its_changed_line(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = ''.join(f'line {index}\n' for index in range(400))
    second = first.replace('line 220\n', 'changed 220\n')
    final = second.replace('line 350\n', 'changed 350\n')
    history = [
        FileRevision(
            key='local:e1', path='file.py', event_id='e1', turn_index=1,
            operation='Edited', patch=_patch(first, second), source='local'),
        FileRevision(
            key='local:e2', path='file.py', event_id='e2', turn_index=2,
            operation='Edited', patch=_patch(second, final), source='local'),
        FileRevision(
            key='disk:file.py', path='file.py', operation='Current',
            source='disk'),
    ]
    tab = window.open_file('file.py', history=history, current_text=final)
    qtbot.wait(10)

    tab.revisions.setCurrentRow(2)
    qtbot.wait(10)
    assert tab._selected_index == 0
    assert tab.text.textCursor().blockNumber() + 1 == 221

    scroll = tab.text.verticalScrollBar()
    scroll.setValue(0)
    assert scroll.value() == 0

    rect = tab.revisions.visualItemRect(tab.revisions.item(2))
    qtbot.mouseClick(
        tab.revisions.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    qtbot.wait(10)

    assert tab._selected_index == 0
    assert tab.text.textCursor().blockNumber() + 1 == 221
    assert scroll.value() > 0


def test_changes_view_exposes_diff_layout_and_word_diff_controls(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = 'a\nb\n'
    second = 'a\nB\n'
    final = 'a\nB\nc\n'
    tab = window.open_file(
        'file.py', history=_history(first, second, final),
        current_text=final)
    tab.set_mode('changes')
    qtbot.wait(10)

    assert tab.diff_bar.isVisible()
    assert not tab.wrap_button.isVisible()
    assert not tab.highlight_button.isVisible()
    assert 'Find in changes' in tab.find_edit.placeholderText()
    assert not tab.side_by_side_button.isChecked()
    tab.side_by_side_button.click()
    assert tab._side_by_side
    assert tab.diff._side_by_side

    tab.word_diff_button.click()
    assert not tab._word_diff
    assert not tab.diff._word_level

    state = tab.save_state()
    assert state['side_by_side'] is True
    assert state['word_diff'] is False

    tab.set_mode('file')
    qtbot.wait(10)
    assert not tab.diff_bar.isVisible()
    assert tab.wrap_button.isVisible()
    assert tab.highlight_button.isVisible()
    assert tab.find_edit.placeholderText() == 'Find in file…'


def test_changes_view_navigates_between_hunks(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = ''.join(f'line {index}\n' for index in range(400))
    second = ''.join(
        f'line {index} edited\n' if index % 20 == 0 else f'line {index}\n'
        for index in range(400))
    history = [
        FileRevision(
            key='local:e1', path='file.py', event_id='e1', turn_index=1,
            operation='Edited', patch=_patch(first, second), source='local'),
        FileRevision(
            key='disk:file.py', path='file.py', operation='Current',
            source='disk'),
    ]
    tab = window.open_file(
        'file.py', history=history, current_text=second, focus_event_id='e1')
    qtbot.wait(10)
    tab.set_mode('changes')
    qtbot.wait(20)

    count = tab._diff_change_count
    assert count > 1
    assert tab.change_label.text() == f'Change 1 of {count}'
    assert not tab.prev_change_button.isEnabled()
    assert tab.next_change_button.isEnabled()

    scroll = tab.diff_scroll.verticalScrollBar()
    assert scroll.maximum() > 0
    first_value = scroll.value()
    tab.next_change_button.click()
    qtbot.wait(20)

    assert tab._diff_change_index == 1
    assert tab.change_label.text() == f'Change 2 of {count}'
    assert scroll.value() > first_value
    assert tab.prev_change_button.isEnabled()

    second_value = scroll.value()
    tab.prev_change_button.click()
    qtbot.wait(20)

    assert tab._diff_change_index == 0
    assert scroll.value() < second_value


def test_clicking_a_diff_line_jumps_to_that_line_in_the_file(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = ''.join(f'line {index}\n' for index in range(400))
    second = first.replace('line 220\n', 'changed 220\n')
    final = second.replace('line 350\n', 'changed 350\n')
    tab = window.open_file(
        'file.py', history=_history(first, second, final),
        current_text=final, focus_event_id='e2')
    qtbot.wait(10)

    tab.text.scroll_to_line(1)
    assert tab.text.textCursor().blockNumber() + 1 == 1
    tab.set_mode('changes')
    qtbot.wait(10)

    tab.diff.line_clicked.emit(351)
    qtbot.wait(10)

    assert tab._mode == 'file'
    assert tab.stack.currentWidget() is tab.text
    assert tab.text.textCursor().blockNumber() + 1 == 351
    assert tab.text.verticalScrollBar().value() > 0


def test_diff_line_links_emit_the_requested_file_line(qtbot):
    view = DiffView(expand=True, line_links=True)
    qtbot.addWidget(view)

    first = ''.join(f'line {index}\n' for index in range(400))
    second = first.replace('line 220\n', 'changed 220\n')
    view.set_diff(_patch(first, second), 'file.py')

    assert view.change_count == 1
    assert view.change_offset(0) is not None
    assert 'skynet-line:221' in view.document().toHtml()

    with qtbot.waitSignal(view.line_clicked) as signal:
        view.anchorClicked.emit(QUrl('skynet-line:221'))
    assert signal.args == [221]

    view.set_side_by_side(True)
    assert 'skynet-line:221' in view.document().toHtml()


def test_diff_navigation_uses_contiguous_change_blocks(qtbot):
    view = DiffView(expand=True)
    qtbot.addWidget(view)

    first = ''.join(f'line {index}\n' for index in range(40))
    second = first.replace('line 10\n', 'line ten\n')
    second = second.replace('line 12\n', 'line twelve\n')
    patch = _patch(first, second)

    assert sum(1 for line in patch.splitlines() if line.startswith('@@')) == 1
    view.set_diff(patch, 'file.py')
    assert view.change_count == 2


def test_file_context_menu_actions(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    text = 'alpha\nbeta alpha\n'
    tab = window.open_file(
        'file.py', history=_disk_history(), current_text=text)
    tab.text.scroll_to_line(2)
    qtbot.wait(10)
    position = tab.text.cursorRect().center()
    menu = tab._build_file_context_menu(position)
    actions = {action.text(): action for action in menu.actions()
               if action.text()}

    assert not actions['Copy selection'].isEnabled()
    actions['Copy line'].trigger()
    assert QGuiApplication.clipboard().text() == 'beta alpha'
    actions['Copy path:line'].trigger()
    assert QGuiApplication.clipboard().text() == 'file.py:2'

    cursor = tab.text.textCursor()
    line = tab.text.document().findBlockByNumber(1)
    cursor.setPosition(line.position())
    cursor.setPosition(line.position() + 4, QTextCursor.MoveMode.KeepAnchor)
    tab.text.setTextCursor(cursor)
    menu = tab._build_file_context_menu(position)
    actions = {action.text(): action for action in menu.actions()
               if action.text()}
    assert actions['Copy selection'].isEnabled()
    actions['Find selection'].trigger()
    assert tab.find_edit.text() == 'beta'

    opened = []
    tab.open_external_at.connect(
        lambda path, line_number: opened.append((path, line_number)))
    menu = tab._build_file_context_menu(position)
    actions = {action.text(): action for action in menu.actions()
               if action.text()}
    actions['Open externally at line'].trigger()
    assert opened == [('file.py', 2)]


def test_context_menu_chat_reference_actions(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    text = 'alpha\nbeta alpha\n'
    tab = window.open_file(
        'file.py', history=_disk_history(), current_text=text)
    tab.text.scroll_to_line(2)
    cursor = tab.text.textCursor()
    line = tab.text.document().findBlockByNumber(1)
    cursor.setPosition(line.position())
    cursor.setPosition(line.position() + 4, QTextCursor.MoveMode.KeepAnchor)
    tab.text.setTextCursor(cursor)
    position = tab.text.cursorRect().center()
    sent = []
    window.chat_text_requested.connect(sent.append)

    menu = tab._build_file_context_menu(position)
    actions = {action.text(): action for action in menu.actions()
               if action.text()}
    actions['Copy as Markdown'].trigger()
    clipboard = QGuiApplication.clipboard().text()
    assert 'file.py:2' in clipboard
    assert 'beta' in clipboard
    assert '```' in clipboard

    actions['Send path:line to chat'].trigger()
    assert sent == ['file.py:2']

    actions['Send selection to chat'].trigger()
    assert 'file.py:2' in sent[1]
    assert 'beta' in sent[1]


def test_context_menu_reveals_revision_in_chat(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = FileRevision(
        key='local:e1', path='file.py', event_id='e1', turn_index=1,
        message_index=7, operation='Edited',
        patch=_patch('a\nb\n', 'a\nB\n'), source='local')
    tab = window.open_file(
        'file.py', history=[first], current_text='a\nB\n',
        focus_event_id='e1')
    captured = []
    tab.reveal_in_chat_requested.connect(
        lambda path, index: captured.append((path, index)))
    position = tab.text.cursorRect().center()
    menu = tab._build_file_context_menu(position)
    actions = {action.text(): action for action in menu.actions()
               if action.text()}

    assert actions['Show revision in chat'].isEnabled()
    actions['Show revision in chat'].trigger()
    assert captured == [('file.py', 7)]


def test_more_context_expands_the_diff(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = ''.join(f'line {index}\n' for index in range(400))
    second = first.replace('line 220\n', 'changed 220\n')
    final = second.replace('line 350\n', 'changed 350\n')
    tab = window.open_file(
        'file.py', history=_history(first, second, final),
        current_text=final, focus_event_id='e2')
    tab.set_mode('changes')
    qtbot.wait(20)
    assert 'line 340' not in tab.diff.toPlainText()

    tab.more_context_button.click()
    qtbot.wait(20)
    assert tab._more_context
    assert 'line 340' in tab.diff.toPlainText()


def test_host_chat_actions_appends_to_composer(qtbot):
    composer = QPlainTextEdit()
    qtbot.addWidget(composer)
    navigated = []
    host = SimpleNamespace(
        shell_feature=SimpleNamespace(
            navigate=lambda page: navigated.append(page)),
        chat_page_feature=SimpleNamespace(composer=composer),
    )
    actions = HostChatActions(host)

    actions.add_to_composer('file.py:2')
    assert navigated == ['Chat']
    assert composer.toPlainText() == 'file.py:2'

    actions.add_to_composer('next reference')
    assert composer.toPlainText() == 'file.py:2\n\nnext reference'


def test_diff_context_menu_actions(qtbot, monkeypatch):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = ''.join(f'line {index}\n' for index in range(400))
    second = first.replace('line 220\n', 'changed 220\n')
    final = second.replace('line 350\n', 'changed 350\n')
    tab = window.open_file(
        'file.py', history=_history(first, second, final),
        current_text=final, focus_event_id='e2')
    tab.set_mode('changes')
    qtbot.wait(20)

    monkeypatch.setattr(
        tab.diff, 'anchorAt', lambda _position: 'skynet-line:351')
    position = tab.diff.viewport().rect().center()
    menu = tab._build_diff_context_menu(position)
    actions = {action.text(): action for action in menu.actions()
               if action.text()}

    assert actions['Copy path:line'].isEnabled()
    actions['Copy path:line'].trigger()
    assert QGuiApplication.clipboard().text() == 'file.py:351'

    opened = []
    tab.open_external_at.connect(
        lambda path, line_number: opened.append((path, line_number)))
    menu = tab._build_diff_context_menu(position)
    actions = {action.text(): action for action in menu.actions()
               if action.text()}
    actions['Open externally at line'].trigger()
    assert opened == [('file.py', 351)]


def test_tab_context_menu_actions_and_reopen(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    window.open_file(
        'a.py', history=_disk_history(), current_text='a\n')
    second = window.open_file(
        'b.py', history=_disk_history(), current_text='b\n')
    window.open_file('c.py', history=_disk_history(), current_text='c\n')
    index = window.tabs.indexOf(second)
    menu = window._build_tab_context_menu(index)
    actions = {action.text(): action for action in menu.actions()
               if action.text()}

    actions['Copy path'].trigger()
    assert QGuiApplication.clipboard().text() == 'b.py'

    actions['Close other tabs'].trigger()
    assert window.tabs.count() == 1
    assert window.tabs.currentWidget() is second
    assert len(window._closed_tabs) == 2

    with qtbot.waitSignal(window.reopen_requested) as signal:
        menu = window._build_tab_context_menu(-1)
        actions = {action.text(): action for action in menu.actions()
                   if action.text()}
        actions['Reopen closed tab'].trigger()

    assert signal.args[0] == 'a.py'
    assert signal.args[1] == 'a.py'


def test_compare_selected_revision_with_current_file(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = ''.join(f'line {index}\n' for index in range(400))
    second = first.replace('line 220\n', 'changed 220\n')
    final = second.replace('line 350\n', 'changed 350\n')
    tab = window.open_file(
        'file.py', history=_history(first, second, final),
        current_text=final, focus_event_id='e1')
    tab.set_mode('changes')
    qtbot.wait(20)

    current = tab.compare_dropdown.findData('current')
    assert current >= 0
    tab.compare_dropdown.setCurrentIndex(current)
    qtbot.wait(20)

    assert tab._compare_target == 'current'
    assert tab._compare_label == 'Current file on disk'
    assert tab._diff_change_count >= 1
    assert tab.status.text().startswith('vs Current file on disk')
    assert '+1' in tab.status.text()
    assert '−1' in tab.status.text()


def test_compare_two_revisions(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = ''.join(f'line {index}\n' for index in range(400))
    second = first.replace('line 220\n', 'changed 220\n')
    final = second.replace('line 350\n', 'changed 350\n')
    tab = window.open_file(
        'file.py', history=_history(first, second, final),
        current_text=final, focus_event_id='e1')
    tab.set_mode('changes')
    qtbot.wait(20)

    other = tab.compare_dropdown.findData(1)
    assert other >= 0
    tab.compare_dropdown.setCurrentIndex(other)
    qtbot.wait(20)

    assert tab._compare_target == 1
    assert tab._compare_label == tab.history[1].label
    assert tab._diff_change_count >= 1
    assert tab.status.text().startswith(f'vs {tab.history[1].label}')


def test_compare_to_current_explains_when_nothing_changed(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = 'a\nb\n'
    second = 'a\nB\n'
    final = 'a\nB\nc\n'
    tab = window.open_file(
        'file.py', history=_history(first, second, final),
        current_text=final, focus_event_id='e2')
    tab.set_mode('changes')
    qtbot.wait(20)

    current = tab.compare_dropdown.findData('current')
    assert current >= 0
    tab.compare_dropdown.setCurrentIndex(current)
    qtbot.wait(20)

    assert tab._compare_target == 'current'
    assert tab.diff.change_count == 0
    assert 'No textual differences' in tab.status.text()
    assert 'No textual differences' in tab.notice.text()


def test_drift_shows_compare_to_current_button(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = 'a\nb\n'
    second = 'a\nB\n'
    final = 'a\nB\nc\n'
    tab = window.open_file(
        'file.py', history=_history(first, second, final),
        current_text=final, focus_event_id='e1')
    tab.drift = True
    tab.set_mode('changes')
    qtbot.wait(20)

    assert tab.compare_current_button.isVisible()
    tab.compare_current_button.click()
    qtbot.wait(20)

    assert tab._compare_target == 'current'
    assert not tab.compare_current_button.isVisible()


def test_find_reports_match_count_and_navigates(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    text = 'alpha\nbeta alpha\nALPHA\nalphabet\n'
    tab = window.open_file(
        'file.py', history=_disk_history(), current_text=text)
    tab.find_edit.setText('alpha')
    qtbot.wait(150)

    assert tab.text.match_count == 4
    assert tab.find_status.text() == '1 of 4'
    assert tab.text.textCursor().selectedText().lower() == 'alpha'
    assert len(tab.text.extraSelections()) == 4

    tab.find_edit.returnPressed.emit()
    assert tab.text.current_match == 2
    assert tab.find_status.text() == '2 of 4'

    tab._find(True)
    assert tab.text.current_match == 1
    tab._find(True)
    assert tab.text.current_match == 4

    window._find_in_tab(False)
    assert tab.text.current_match == 1

    assert tab.find_clear_action.isVisible()
    tab.find_clear_action.trigger()
    assert tab.find_edit.text() == ''
    assert not tab.find_clear_action.isVisible()
    assert tab.text.match_count == 0
    assert tab.find_status.text() == ''


def test_find_options_support_case_words_and_regex(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    text = 'alpha\nbeta alpha\nALPHA\nalphabet\n'
    tab = window.open_file(
        'file.py', history=_disk_history(), current_text=text)
    tab.find_edit.setText('alpha')
    qtbot.wait(150)
    assert tab.text.match_count == 4

    tab.case_button.click()
    assert tab.text.match_count == 3
    tab.word_button.click()
    assert tab.text.match_count == 2

    tab.case_button.click()
    assert tab.text.match_count == 3
    tab.word_button.click()
    assert tab.text.match_count == 4

    tab.regex_button.click()
    assert tab.text.match_count == 4
    tab.find_edit.setText(r'alpha|beta')
    qtbot.wait(150)
    assert tab.text.match_count == 5

    tab.find_edit.setText('(')
    qtbot.wait(150)
    assert not tab.text.search_valid
    assert tab.text.match_count == 0
    assert tab.find_status.text() == 'Invalid regex'


def test_revision_meta_and_status_do_not_repeat_details(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = 'a\nb\n'
    second = 'a\nB\n'
    final = 'a\nB\nc\n'
    tab = window.open_file(
        'file.py', history=_history(first, second, final),
        current_text=final, focus_event_id='e1')
    qtbot.wait(10)

    assert tab.meta.text() == 'Reconstructed'
    assert 'e1' not in tab.meta.text()
    assert tab.meta.toolTip() == 'e1'

    status = tab.status.text()
    assert 'Reconstructed' not in status
    assert '2 lines' in status

    tab.set_mode('changes')
    status = tab.status.text()
    assert 'Reconstructed' not in status
    assert '1 change' in status
    assert '+1' in status
    assert '−1' in status


def test_find_query_survives_revision_switch(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = ''.join(f'line {index}\n' for index in range(400))
    second = first.replace('line 220\n', 'changed 220\n')
    final = second.replace('line 350\n', 'changed 350\n')
    tab = window.open_file(
        'file.py', history=_history(first, second, final),
        current_text=final, focus_event_id='e2')
    qtbot.wait(10)

    tab.find_edit.setText('changed')
    qtbot.wait(150)
    assert tab.text.match_count == 2
    assert tab.find_status.text() == '2 of 2'

    tab._navigate(-1)
    qtbot.wait(10)

    assert tab.find_edit.text() == 'changed'
    assert tab._selected_index == 0
    assert tab.text.match_count == 1
    assert tab.find_status.text() == '1 match'

    tab._find(False)
    assert tab.find_status.text() == '1 of 1'
    assert tab.text.textCursor().selectedText() == 'changed'


def test_file_viewer_shortcuts(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()
    window.activateWindow()

    first = ''.join(f'line {index}\n' for index in range(400))
    second = ''.join(
        f'line {index} edited\n' if index % 20 == 0 else f'line {index}\n'
        for index in range(400))
    history = [
        FileRevision(
            key='local:e1', path='file.py', event_id='e1', turn_index=1,
            operation='Edited', patch=_patch(first, second), source='local'),
        FileRevision(
            key='disk:file.py', path='file.py', operation='Current',
            source='disk'),
    ]
    tab = window.open_file(
        'file.py', history=history, current_text=second, focus_event_id='e1')
    qtbot.wait(20)

    tab.text.setFocus()
    qtbot.keyClick(
        window, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
    assert tab.text.textCursor().blockNumber() + 1 == 401
    qtbot.keyClick(
        window, Qt.Key.Key_Home, Qt.KeyboardModifier.ControlModifier)
    assert tab.text.textCursor().blockNumber() + 1 == 1

    tab.find_edit.setText('edited')
    qtbot.wait(150)
    tab.find_edit.setFocus()
    qtbot.keyClick(tab.find_edit, Qt.Key.Key_F3)
    assert tab.text.current_match == 2
    qtbot.keyClick(
        tab.find_edit, Qt.Key.Key_F3, Qt.KeyboardModifier.ShiftModifier)
    assert tab.text.current_match == 1

    qtbot.keyClick(
        window, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    assert tab._mode == 'changes'
    assert tab._diff_change_index == 1
    qtbot.keyClick(
        window, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
    assert tab._diff_change_index == 0

    before = tab.text.font_size
    qtbot.keyClick(
        window, Qt.Key.Key_Plus, Qt.KeyboardModifier.ControlModifier)
    assert tab.text.font_size == before + 1
    qtbot.keyClick(
        window, Qt.Key.Key_Minus, Qt.KeyboardModifier.ControlModifier)
    assert tab.text.font_size == before

    tab.find_edit.setFocus()
    qtbot.keyClick(tab.find_edit, Qt.Key.Key_Escape)
    assert tab.find_edit.text() == ''
    assert tab.find_status.text() == ''
    assert tab.text.match_count == 0


def test_focusing_a_revision_on_open_jumps_to_its_changed_line(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = ''.join(f'line {index}\n' for index in range(400))
    second = first.replace('line 220\n', 'changed 220\n')
    final = second.replace('line 350\n', 'changed 350\n')
    history = [
        FileRevision(
            key='local:e1', path='file.py', event_id='e1', turn_index=1,
            operation='Edited', patch=_patch(first, second), source='local'),
        FileRevision(
            key='local:e2', path='file.py', event_id='e2', turn_index=2,
            operation='Edited', patch=_patch(second, final), source='local'),
        FileRevision(
            key='disk:file.py', path='file.py', operation='Current',
            source='disk'),
    ]
    tab = window.open_file(
        'file.py', history=history, current_text=final, focus_event_id='e1')
    qtbot.wait(10)

    assert tab._selected_index == 0
    assert tab.text.textCursor().blockNumber() + 1 == 221
    assert tab.text.verticalScrollBar().value() > 0


def test_feature_opens_a_file_from_the_active_chat(qtbot, tmp_path):
    root = tmp_path
    (root / 'file.py').write_text('print(1)\n', encoding='utf-8')
    chat = {'id': 'c1', 'project_root': str(root), 'messages': []}
    toasts = []
    feature = FileViewerFeature(
        chats=[chat],
        request_for_chat=lambda _chat_id: (None, None),
        active_chat_id=lambda: 'c1',
        current_project_root=lambda: str(root),
        settings={},
        toast=lambda message, **kwargs: toasts.append(message),
    )
    try:
        window = feature.open_file('file.py')
        assert window is not None
        qtbot.addWidget(window)
        assert window.tabs.count() == 1
        tab = window.tabs.currentWidget()
        assert tab.text.toPlainText() == 'print(1)\n'
        assert toasts == []
    finally:
        feature.close()


def test_tab_reader_state_round_trips(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = ''.join(f'line {index}\n' for index in range(400))
    second = first.replace('line 220\n', 'changed 220\n')
    final = second.replace('line 350\n', 'changed 350\n')
    history = _history(first, second, final)
    tab = window.open_file(
        'file.py', history=history, current_text=final,
        focus_event_id='e1')
    tab.set_mode('changes')
    tab.find_edit.setText('changed 220')
    qtbot.wait(150)
    tab.text.verticalScrollBar().setValue(80)
    tab.diff_scroll.verticalScrollBar().setValue(25)
    state = tab.save_state()
    assert state['revision'] == history[0].key
    assert state['find_query'] == 'changed 220'

    restored_window = FileViewerWindow()
    qtbot.addWidget(restored_window)
    restored_window.resize(900, 600)
    restored_window.show()
    restored = restored_window.open_file(
        'file.py', history=history, current_text=final,
        focus_event_id=state['revision'])
    restored.restore_state(state)
    restored.restore_reader_state(state)
    qtbot.wait(20)

    assert restored._selected_index == 0
    assert restored._mode == 'changes'
    assert restored.find_edit.text() == 'changed 220'
    assert restored.text.verticalScrollBar().value() == state['text_scroll']
    assert restored.diff_scroll.verticalScrollBar().value() == state['diff_scroll']


def test_feature_restores_saved_tabs(qtbot, tmp_path):
    root = tmp_path
    (root / 'a.py').write_text(
        ''.join(f'line {index}\n' for index in range(80)), encoding='utf-8')
    (root / 'b.py').write_text('b\n', encoding='utf-8')
    chat = {'id': 'c1', 'project_root': str(root), 'messages': []}
    settings = {}

    def factory():
        return FileViewerFeature(
            chats=[chat],
            request_for_chat=lambda _chat_id: (None, None),
            active_chat_id=lambda: 'c1',
            current_project_root=lambda: str(root),
            settings=settings,
            toast=lambda message, **kwargs: None,
            save=lambda: None,
        )

    first = factory()
    try:
        window = first.open_file('a.py')
        qtbot.addWidget(window)
        tab_a = window.tabs.currentWidget()
        tab_a.set_mode('changes')
        tab_a.find_edit.setText('line')
        qtbot.wait(150)
        first.open_file('b.py')
        tab_b = window.tabs.currentWidget()
        tab_b.text.set_font_size(13)
        window.tabs.setCurrentWidget(tab_a)
        first._save_state()
        assert len(settings['file_viewer_tabs']) == 2
        assert settings['file_viewer_current'] == window.tabs.currentIndex()
    finally:
        first.close()

    second = factory()
    try:
        second.restore()
        qtbot.wait(20)
        window = second.window
        assert window is not None
        qtbot.addWidget(window)
        assert window.tabs.count() == 2
        tabs = {tab.path: tab for tab in window._tabs()}
        assert tabs['a.py']._mode == 'changes'
        assert tabs['a.py'].find_edit.text() == 'line'
        assert tabs['b.py'].text.font_size == 13
        assert window.tabs.currentWidget().path == 'a.py'
    finally:
        second.close()


def test_feature_restores_missing_file_as_unavailable_tab(qtbot, tmp_path):
    root = tmp_path
    missing = root / 'gone.py'
    missing.write_text('print(1)\n', encoding='utf-8')
    chat = {'id': 'c1', 'project_root': str(root), 'messages': []}
    settings = {}

    def factory():
        return FileViewerFeature(
            chats=[chat],
            request_for_chat=lambda _chat_id: (None, None),
            active_chat_id=lambda: 'c1',
            current_project_root=lambda: str(root),
            settings=settings,
            toast=lambda message, **kwargs: None,
            save=lambda: None,
        )

    first = factory()
    try:
        window = first.open_file('gone.py')
        qtbot.addWidget(window)
        first._save_state()
    finally:
        first.close()

    missing.unlink()
    second = factory()
    try:
        second.restore()
        qtbot.wait(20)
        window = second.window
        qtbot.addWidget(window)
        assert window.tabs.count() == 1
        tab = window.tabs.currentWidget()
        assert tab.error
        assert 'no longer available' in tab.status.text()
    finally:
        second.close()


def test_feature_tracks_recent_files(qtbot, tmp_path):
    root = tmp_path
    (root / 'a.py').write_text('a\n', encoding='utf-8')
    (root / 'b.py').write_text('b\n', encoding='utf-8')
    chat = {'id': 'c1', 'project_root': str(root), 'messages': []}
    settings = {}
    feature = FileViewerFeature(
        chats=[chat],
        request_for_chat=lambda _chat_id: (None, None),
        active_chat_id=lambda: 'c1',
        current_project_root=lambda: str(root),
        settings=settings,
        toast=lambda message, **kwargs: None,
        save=lambda: None,
    )
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        feature.open_file('b.py')
        recent = settings['file_viewer_recent']
        assert recent[0]['path'] == 'b.py'
        assert window.recent_button.isEnabled()

        target = next(item for item in recent if item['path'] == 'a.py')
        window._open_recent(target)
        qtbot.wait(10)
        assert window.tabs.currentWidget().path == 'a.py'
        assert window.tabs.count() == 2
    finally:
        feature.close()


def test_feature_forwards_chat_actions(qtbot, tmp_path):
    root = tmp_path
    path = root / 'a.py'
    path.write_text('a\n', encoding='utf-8')
    chat = {'id': 'c1', 'project_root': str(root), 'messages': []}
    sent = []
    revealed = []
    feature = FileViewerFeature(
        chats=[chat],
        request_for_chat=lambda _chat_id: (None, None),
        active_chat_id=lambda: 'c1',
        current_project_root=lambda: str(root),
        settings={},
        toast=lambda message, **kwargs: None,
        insert_chat_text=sent.append,
        reveal_message=lambda chat_id, index: revealed.append((chat_id, index)),
    )
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        window.chat_text_requested.emit('a.py:1')
        assert sent == ['a.py:1']
        feature._reveal_in_chat(str(path.resolve()), 4)
        assert revealed == [('c1', 4)]
    finally:
        feature.close()


def test_feature_reopens_a_closed_file(qtbot, tmp_path):
    root = tmp_path
    (root / 'a.py').write_text('a\n', encoding='utf-8')
    (root / 'b.py').write_text('b\n', encoding='utf-8')
    chat = {'id': 'c1', 'project_root': str(root), 'messages': []}
    feature = FileViewerFeature(
        chats=[chat],
        request_for_chat=lambda _chat_id: (None, None),
        active_chat_id=lambda: 'c1',
        current_project_root=lambda: str(root),
        settings={},
        toast=lambda message, **kwargs: None,
    )
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        feature.open_file('b.py')
        assert window.tabs.count() == 2
        window._close_tab(0)
        assert window.tabs.count() == 1
        window._reopen_closed_tab()
        qtbot.wait(10)
        assert window.tabs.count() == 2
        paths = {
            tab.absolute_path for tab in window._tabs()
        }
        assert str((root / 'a.py').resolve()) in paths
    finally:
        feature.close()


def test_feature_reports_drift_against_the_latest_stored_snapshot(qtbot, tmp_path):
    root = tmp_path
    (root / 'file.py').write_text('new\n', encoding='utf-8')
    chat = {'id': 'c1', 'project_root': str(root), 'messages': []}
    stored = [{
        'event_id': 'e1',
        'path': 'file.py',
        'created': 1.0,
        'operation': 'Edited',
        'before_text': 'base\n',
        'after_text': 'old\n',
        'after_sha': hashlib.sha256(b'old\n').hexdigest(),
    }]
    feature = FileViewerFeature(
        chats=[chat],
        request_for_chat=lambda _chat_id: (None, None),
        active_chat_id=lambda: 'c1',
        current_project_root=lambda: str(root),
        settings={},
        toast=lambda message, **kwargs: None,
        load_revisions=lambda _chat_id: stored,
    )
    try:
        window = feature.open_file('file.py')
        qtbot.addWidget(window)
        tab = window.tabs.currentWidget()
        assert tab.drift
        assert 'changed on disk' in tab.status.text()
        assert tab.history[1].source == 'stored'
    finally:
        feature.close()


def test_feature_refuses_unrecorded_external_files(qtbot, tmp_path):
    chat = {'id': 'c1', 'project_root': str(tmp_path), 'messages': []}
    toasts = []
    feature = FileViewerFeature(
        chats=[chat],
        request_for_chat=lambda _chat_id: (None, None),
        active_chat_id=lambda: 'c1',
        current_project_root=lambda: str(tmp_path),
        settings={},
        toast=lambda message, **kwargs: toasts.append(message),
    )
    outside = tmp_path.parent / f'{tmp_path.name}-outside.txt'
    outside.write_text('private\n', encoding='utf-8')
    try:
        assert feature.open_file(str(outside)) is None
        assert toasts == ['That file is outside the project.']
    finally:
        feature.close()


def test_refresh_file_preserves_revision_compare_and_active_tab(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    first = ''.join(f'line {index}\n' for index in range(400))
    second = first.replace('line 220\n', 'changed 220\n')
    final = second.replace('line 350\n', 'changed 350\n')
    history = _history(first, second, final)
    tab = window.open_file(
        'file.py', history=history, current_text=final, focus_event_id='e1')
    tab.set_mode('changes')
    qtbot.wait(10)
    current = tab.compare_dropdown.findData('current')
    assert current >= 0
    tab.compare_dropdown.setCurrentIndex(current)
    qtbot.wait(10)
    assert tab._compare_target == 'current'
    tab.text.verticalScrollBar().setValue(120)
    scroll = tab.text.verticalScrollBar().value()
    assert scroll == 120
    other = window.open_file(
        'other.py', history=_disk_history(), current_text='other\n')
    assert window.tabs.currentWidget() is other

    updated_text = final + 'new line\n'
    updated = history[:-1] + [
        FileRevision(
            key='stored:e3', path='file.py', event_id='e3', operation='Edited',
            timestamp=3.0, before_text=final, after_text=updated_text,
            source='stored'),
        history[-1],
    ]
    refreshed = window.refresh_file(
        'file.py', history=updated, current_text=updated_text)

    assert refreshed is tab
    assert window.tabs.currentWidget() is other
    assert any(revision.key == 'stored:e3' for revision in tab.history)
    assert tab._current_revision_key() == 'local:e1'
    assert tab._compare_target == 'current'
    assert tab.text.verticalScrollBar().value() == scroll


def test_feature_refreshes_open_tabs_after_agent_change(qtbot, tmp_path):
    root = tmp_path
    path = root / 'file.py'
    path.write_text('one\n', encoding='utf-8')
    chat = {'id': 'c1', 'project_root': str(root), 'messages': []}
    stored = []
    feature = FileViewerFeature(
        chats=[chat],
        request_for_chat=lambda _chat_id: (None, None),
        active_chat_id=lambda: 'c1',
        current_project_root=lambda: str(root),
        settings={},
        toast=lambda message, **kwargs: None,
        load_revisions=lambda _chat_id: list(stored),
    )
    try:
        window = feature.open_file('file.py')
        qtbot.addWidget(window)
        tab = window.tabs.currentWidget()
        assert tab.text.toPlainText() == 'one\n'
        before = tab.revisions.count()

        path.write_text('one\ntwo\n', encoding='utf-8')
        stored.append({
            'event_id': 'e1', 'path': 'file.py', 'created': 1.0,
            'operation': 'Edited', 'before_text': 'one\n',
            'after_text': 'one\ntwo\n',
            'after_sha': hashlib.sha256(b'one\ntwo\n').hexdigest(),
        })
        feature.refresh_open_tabs('c1', ['file.py'])
        qtbot.wait(300)

        assert tab.text.toPlainText() == 'one\ntwo\n'
        assert tab.revisions.count() > before
        assert any(revision.key == 'stored:e1' for revision in tab.history)
        assert tab._selected_index == len(tab.history) - 1
    finally:
        feature.close()


def test_feature_refresh_only_touches_changed_paths(qtbot, tmp_path):
    root = tmp_path
    (root / 'a.py').write_text('a\n', encoding='utf-8')
    (root / 'b.py').write_text('b\n', encoding='utf-8')
    chat = {'id': 'c1', 'project_root': str(root), 'messages': []}
    feature = FileViewerFeature(
        chats=[chat],
        request_for_chat=lambda _chat_id: (None, None),
        active_chat_id=lambda: 'c1',
        current_project_root=lambda: str(root),
        settings={},
        toast=lambda message, **kwargs: None,
    )
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        tab_a = window.tabs.currentWidget()
        feature.open_file('b.py')
        tab_b = window.tabs.currentWidget()

        (root / 'a.py').write_text('a2\n', encoding='utf-8')
        feature.refresh_open_tabs('c1', ['a.py'])
        qtbot.wait(300)

        assert tab_a.text.toPlainText() == 'a2\n'
        assert tab_b.text.toPlainText() == 'b\n'
        assert window.tabs.currentWidget() is tab_b
    finally:
        feature.close()


def test_runtime_actions_forward_file_viewer_refresh(qtbot):
    calls = []
    viewer = SimpleNamespace(
        refresh_open_tabs=lambda chat_id, paths=None: calls.append(
            (chat_id, paths)))
    host = SimpleNamespace(
        product_feature=SimpleNamespace(file_viewer=viewer))
    actions = HostRuntimeActions(host)

    actions.refresh_file_viewer('c1', ['file.py'])

    assert calls == [('c1', ['file.py'])]


def test_subagent_mixin_forwards_changed_file_to_file_viewer():
    class Runtime:
        def __init__(self):
            self.actions = SimpleNamespace(refresh_file_viewer=self._record)

        def _record(self, chat_id, paths=None):
            self.recorded = (chat_id, paths)

        _refresh_file_viewer = ChatSubagentMixin._refresh_file_viewer

    runtime = Runtime()
    runtime._refresh_file_viewer('c1', ['file.py'])
    assert runtime.recorded == ('c1', ['file.py'])

    runtime.actions = SimpleNamespace()
    runtime._refresh_file_viewer('c1')  # missing action is a no-op


def test_written_file_event_refreshes_file_viewer(qtbot):
    calls = []

    class Model:
        chat_id = 'c1'

        @staticmethod
        def apply(event, root):
            return {'path': event['path']}

        @staticmethod
        def entries():
            return []

    class Runtime:
        _on_written_file_event = ChatSubagentMixin._on_written_file_event
        _refresh_file_viewer = ChatSubagentMixin._refresh_file_viewer

        def __init__(self):
            self.host = SimpleNamespace(
                active_chat_id='c1', written_files_model=Model())
            self.actions = SimpleNamespace(
                refresh_file_viewer=lambda *args: calls.append(args))

        @staticmethod
        def active_chat():
            return {'id': 'c1', 'project_root': '/tmp'}

        @staticmethod
        def _present_written_files(entries, chat_id):
            pass

    runtime = Runtime()
    runtime._on_written_file_event(
        {'chat_id': 'c1'}, {'path': 'a.py', 'state': 'completed'})

    assert calls == [('c1', ['a.py'])]

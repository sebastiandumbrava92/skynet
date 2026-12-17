"""Diff and navigation tests for the File Viewer."""

from __future__ import annotations

import difflib

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication, QWheelEvent

from skynet.chat.file_revisions import FileRevision
from skynet.ui.file_viewer.text_view import FileTextView
from skynet.ui.file_viewer.window import FileViewerWindow


def _patch(before, after):
    return ''.join(difflib.unified_diff(
        before.splitlines(True), after.splitlines(True),
        fromfile='file.py', tofile='file.py'))


def _disk_history():
    return [
        FileRevision(
            key='disk:file.py', path='file.py', operation='Current',
            source='disk'),
    ]


def test_ctrl_wheel_zooms_the_file_text(qtbot):
    view = FileTextView()
    qtbot.addWidget(view)
    view.set_plain_text('one\ntwo\n')
    before = view.font_size
    event = QWheelEvent(
        QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.ControlModifier,
        Qt.ScrollPhase.NoScrollPhase, False)

    view.wheelEvent(event)

    assert view.font_size == before + 1


def test_ctrl_tab_cycles_between_tabs(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()
    window.activateWindow()
    for name in ('a.py', 'b.py', 'c.py'):
        window.open_file(
            name, history=_disk_history(), current_text='x\n')
    assert window.tabs.currentIndex() == 2
    window.tabs.currentWidget().text.setFocus()

    qtbot.keyClick(
        window.tabs.currentWidget().text, Qt.Key.Key_PageDown,
        Qt.KeyboardModifier.ControlModifier)
    assert window.tabs.currentIndex() == 0

    window.tabs.currentWidget().text.setFocus()
    qtbot.keyClick(
        window.tabs.currentWidget().text, Qt.Key.Key_PageUp,
        Qt.KeyboardModifier.ControlModifier)
    assert window.tabs.currentIndex() == 2

    window._cycle_tab(1)
    assert window.tabs.currentIndex() == 0


def test_tab_icons_mark_errors_and_drift(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    window.open_file(
        'bad.py', history=_disk_history(), current_text=None,
        error='missing')
    window.open_file(
        'ok.py', history=_disk_history(), current_text='x\n')
    window.open_file(
        'drift.py', history=_disk_history(), current_text='x\n',
        drift=True)

    assert not window.tabs.tabIcon(0).isNull()
    assert window.tabs.tabIcon(1).isNull()
    assert not window.tabs.tabIcon(2).isNull()


def test_ignore_whitespace_suppresses_spacing_only_changes(qtbot):
    first = 'a  b\n'
    second = 'a b\n'
    history = [
        FileRevision(
            key='stored:e1', path='file.py', event_id='e1', turn_index=1,
            operation='Edited', patch=_patch(first, second),
            before_text=first, after_text=second, source='stored'),
        FileRevision(
            key='disk:file.py', path='file.py', operation='Current',
            source='disk'),
    ]
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()
    tab = window.open_file(
        'file.py', history=history, current_text=second,
        focus_event_id='e1')
    tab.set_mode('changes')
    qtbot.wait(10)
    assert tab.change_count > 0

    tab.ignore_whitespace_button.click()
    qtbot.wait(10)

    assert tab.change_count == 0
    assert 'ignoring whitespace' in tab.notice.text()


def test_search_operates_on_the_changes_pane(qtbot):
    first = 'alpha\nbeta\n'
    second = 'alpha\nBETA\n'
    history = [
        FileRevision(
            key='local:e1', path='file.py', event_id='e1', turn_index=1,
            operation='Edited', patch=_patch(first, second), source='local'),
        FileRevision(
            key='disk:file.py', path='file.py', operation='Current',
            source='disk'),
    ]
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()
    tab = window.open_file(
        'file.py', history=history, current_text=second,
        focus_event_id='e1')
    tab.set_mode('changes')
    qtbot.wait(10)

    tab.case_button.setChecked(True)
    tab.find_edit.setText('BETA')
    qtbot.wait(150)

    assert tab.diff.match_count == 1
    assert tab.text.match_count == 0
    assert tab.find_status.text() == '1 of 1'

    tab.set_mode('file')
    qtbot.wait(10)
    assert tab.text.match_count == 1
    assert tab.find_status.text() == '1 match'

    tab.set_mode('changes')
    qtbot.wait(10)
    assert tab.diff.match_count == 1

    tab.find_clear_action.trigger()
    assert tab.diff.match_count == 0
    assert tab.text.match_count == 0
    assert tab.diff.extraSelections() == []


def test_tabs_menu_lists_and_switches_tabs(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()
    for name in ('a.py', 'b.py', 'c.py'):
        window.open_file(
            name, history=_disk_history(), current_text='x\n')

    assert window.tabs_button.isEnabled()
    menu = window._build_tabs_menu()
    actions = [action for action in menu.actions() if action.text()]

    assert [action.text() for action in actions] == ['a.py', 'b.py', 'c.py']
    assert actions[2].isChecked()
    actions[0].trigger()
    assert window.tabs.currentIndex() == 0

    window._close_tab(0)
    window._close_tab(0)
    window._close_tab(0)
    assert not window.tabs_button.isEnabled()


def test_diff_context_menu_copies_the_active_patch(qtbot):
    first = 'a\nb\n'
    second = 'a\nB\n'
    history = [
        FileRevision(
            key='local:e1', path='file.py', event_id='e1', turn_index=1,
            operation='Edited', patch=_patch(first, second), source='local'),
        FileRevision(
            key='disk:file.py', path='file.py', operation='Current',
            source='disk'),
    ]
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()
    tab = window.open_file(
        'file.py', history=history, current_text=second,
        focus_event_id='e1')
    tab.set_mode('changes')
    qtbot.wait(10)
    patch = tab.active_patch
    assert patch

    position = tab.diff.viewport().rect().center()
    menu = tab._build_diff_context_menu(position)
    actions = {
        action.text(): action for action in menu.actions() if action.text()
    }

    assert actions['Copy patch'].isEnabled()
    actions['Copy patch'].trigger()
    assert QGuiApplication.clipboard().text() == patch

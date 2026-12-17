"""Watcher and revision-cache tests for the File Viewer."""

from __future__ import annotations

import difflib

from PySide6.QtCore import Qt

import skynet.ui.file_viewer.tab as tab_module
from skynet.chat.file_revisions import FileRevision
from skynet.ui.file_viewer.feature import FileViewerFeature
from skynet.ui.file_viewer.window import FileViewerWindow


def _patch(before, after):
    return ''.join(difflib.unified_diff(
        before.splitlines(True), after.splitlines(True),
        fromfile='file.py', tofile='file.py'))


def _feature(tmp_path):
    chat = {'id': 'c1', 'project_root': str(tmp_path), 'messages': []}
    return FileViewerFeature(
        chats=[chat],
        request_for_chat=lambda _chat_id: (None, None),
        active_chat_id=lambda: 'c1',
        current_project_root=lambda: str(tmp_path),
        settings={},
        toast=lambda *args, **kwargs: None,
        save=lambda: None,
    )


def _standalone_feature(tmp_path, toasts=None):
    toasts = toasts if toasts is not None else []
    return FileViewerFeature(
        chats=[],
        request_for_chat=lambda _chat_id: (None, None),
        active_chat_id=lambda: '',
        current_project_root=lambda: '',
        settings={},
        toast=lambda message, **kwargs: toasts.append(message),
        save=lambda: None,
    )


def test_open_absolute_file_without_a_chat(qtbot, tmp_path):
    (tmp_path / 'a.py').write_text('print(1)\n', encoding='utf-8')
    toasts = []
    feature = _standalone_feature(tmp_path, toasts)
    try:
        window = feature.open_file(str(tmp_path / 'a.py'))
        qtbot.addWidget(window)
        tab = window.tabs.currentWidget()

        assert tab.text.toPlainText() == 'print(1)\n'
        assert tab.chat_id == ''
        assert toasts == []
    finally:
        feature.close()


def test_relative_path_without_a_project_is_rejected(qtbot, tmp_path):
    (tmp_path / 'a.py').write_text('print(1)\n', encoding='utf-8')
    toasts = []
    feature = _standalone_feature(tmp_path, toasts)
    try:
        assert feature.open_file('a.py') is None
        assert 'absolute path' in toasts[-1]
    finally:
        feature.close()


def test_standalone_file_reports_its_fallback_encoding(qtbot, tmp_path):
    (tmp_path / 'legacy.txt').write_bytes('café\n'.encode('cp1252'))
    feature = _standalone_feature(tmp_path)
    try:
        window = feature.open_file(str(tmp_path / 'legacy.txt'))
        qtbot.addWidget(window)
        tab = window.tabs.currentWidget()

        assert tab.text.toPlainText() == 'café\n'
        assert 'decoded as cp1252' in tab.status.text()
    finally:
        feature.close()


def test_stale_chat_id_falls_back_to_standalone_opening(qtbot, tmp_path):
    (tmp_path / 'a.py').write_text('print(1)\n', encoding='utf-8')
    feature = _standalone_feature(tmp_path)
    try:
        window = feature.open_file(
            str(tmp_path / 'a.py'), chat_id='deleted-chat')
        qtbot.addWidget(window)
        tab = window.tabs.currentWidget()

        assert tab.text.toPlainText() == 'print(1)\n'
        assert tab.chat_id == ''
    finally:
        feature.close()


def test_external_file_edit_refreshes_the_open_tab(qtbot, tmp_path):
    (tmp_path / 'a.py').write_text('one\n', encoding='utf-8')
    feature = _feature(tmp_path)
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        tab = window.tabs.currentWidget()
        path = (tmp_path / 'a.py').resolve()
        rail_item = tab.revisions.item(0)

        (tmp_path / 'a.py').write_text('two\n', encoding='utf-8')
        feature._on_watched_change(str(path))
        qtbot.wait(350)

        assert tab.text.toPlainText() == 'two\n'
        assert tab.revisions.item(0) is rail_item
    finally:
        feature.close()


def test_directory_change_refreshes_tabs_in_that_directory(qtbot, tmp_path):
    (tmp_path / 'a.py').write_text('one\n', encoding='utf-8')
    feature = _feature(tmp_path)
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        tab = window.tabs.currentWidget()

        (tmp_path / 'a.py').write_text('two\n', encoding='utf-8')
        feature._on_directory_changed(str(tmp_path.resolve()))
        qtbot.wait(350)

        assert tab.text.toPlainText() == 'two\n'
    finally:
        feature.close()


def test_closing_a_tab_stops_watching_but_keeps_reopen_mapping(qtbot, tmp_path):
    (tmp_path / 'a.py').write_text('one\n', encoding='utf-8')
    feature = _feature(tmp_path)
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        path = str((tmp_path / 'a.py').resolve())

        assert path in set(feature._watcher.files())
        window._close_tab(0)

        assert path not in set(feature._watcher.files())

        window._reopen_closed_tab()
        qtbot.wait(20)
        assert path in set(feature._watcher.files())
        assert window.tabs.currentWidget().chat_id == 'c1'
    finally:
        feature.close()


def test_reload_refreshes_in_place_without_stealing_focus(qtbot, tmp_path):
    (tmp_path / 'a.py').write_text('one\n', encoding='utf-8')
    feature = _feature(tmp_path)
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        tab = window.tabs.currentWidget()
        tab.find_edit.setText('one')
        qtbot.wait(150)
        tab.set_mode('changes')

        (tmp_path / 'a.py').write_text('one\ntwo\n', encoding='utf-8')
        calls = []
        window.raise_ = lambda: calls.append('raise')
        window.activateWindow = lambda: calls.append('activate')

        feature._reload(str((tmp_path / 'a.py').resolve()), 'a.py', '')
        qtbot.wait(10)

        assert calls == []
        assert tab.text.toPlainText() == 'one\ntwo\n'
        assert tab.find_edit.text() == 'one'
        assert tab._mode == 'changes'
    finally:
        feature.close()


def test_reopening_a_closed_tab_restores_the_reader_state(qtbot, tmp_path):
    text = ''.join(f'line {index}\n' for index in range(300))
    (tmp_path / 'a.py').write_text(text, encoding='utf-8')
    feature = _feature(tmp_path)
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        tab = window.tabs.currentWidget()
        tab.set_mode('changes')
        tab.find_edit.setText('line 42')
        qtbot.wait(150)
        tab.text.verticalScrollBar().setValue(40)

        window._close_tab(0)
        window._reopen_closed_tab()
        qtbot.wait(30)
        reopened = window.tabs.currentWidget()

        assert reopened is not tab
        assert reopened._mode == 'changes'
        assert reopened.find_edit.text() == 'line 42'
        assert reopened.text.verticalScrollBar().value() == 40
        assert reopened.chat_id == 'c1'
    finally:
        feature.close()


def test_append_only_refresh_keeps_existing_rail_rows(qtbot, tmp_path):
    (tmp_path / 'file.py').write_text('one\n', encoding='utf-8')
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()
    history = [
        FileRevision(
            key='disk:file.py', path='file.py', operation='Current',
            source='disk'),
    ]
    tab = window.open_file('file.py', history=history, current_text='one\n')
    disk_item = tab.revisions.item(0)

    appended = [
        FileRevision(
            key='local:e1', path='file.py', event_id='e1', turn_index=1,
            operation='Edited', patch=_patch('one\n', 'two\n'), source='local'),
        FileRevision(
            key='disk:file.py', path='file.py', operation='Current',
            source='disk'),
    ]
    tab.refresh_content('file.py', appended, 'two\n')

    assert tab.revisions.count() == 2
    assert tab.revisions.item(0) is disk_item
    assert disk_item.data(Qt.ItemDataRole.UserRole) == 1
    assert tab.revisions.item(1).data(Qt.ItemDataRole.UserRole) == 0
    assert tab.text.toPlainText() == 'two\n'


def test_revisiting_a_revision_reuses_the_resolved_text(qtbot, monkeypatch):
    first = 'a\nb\n'
    second = 'a\nB\n'
    final = 'a\nB\nc\n'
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
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()
    tab = window.open_file(
        'file.py', history=history, current_text=final, focus_event_id='e1')
    qtbot.wait(10)

    calls = []
    original = tab_module.resolve_revision

    def wrapped(*args, **kwargs):
        calls.append(args[1])
        return original(*args, **kwargs)

    monkeypatch.setattr(tab_module, 'resolve_revision', wrapped)
    tab._clear_render_cache()
    calls.clear()

    tab._navigate(1)
    tab._navigate(-1)
    tab._navigate(1)
    tab._navigate(-1)

    assert calls.count(0) == 1
    assert calls.count(1) == 1

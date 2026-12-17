"""Viewer preference tests for the File Viewer."""

from __future__ import annotations

from skynet.ui.file_viewer.feature import FileViewerFeature


def _feature(tmp_path, settings):
    (tmp_path / 'a.py').write_text('print(1)\n', encoding='utf-8')
    chat = {'id': 'c1', 'project_root': str(tmp_path), 'messages': []}
    return FileViewerFeature(
        chats=[chat],
        request_for_chat=lambda _chat_id: (None, None),
        active_chat_id=lambda: 'c1',
        current_project_root=lambda: str(tmp_path),
        settings=settings,
        toast=lambda *args, **kwargs: None,
        save=lambda: None,
    )


def test_new_tabs_use_configured_wrap_and_font_size(qtbot, tmp_path):
    settings = {
        'file_viewer_wrap': True,
        'file_viewer_font_size': 14,
    }
    feature = _feature(tmp_path, settings)
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        tab = window.tabs.currentWidget()

        assert tab._wrap is True
        assert tab.text.font_size == 14
    finally:
        feature.close()


def test_restore_can_be_disabled(qtbot, tmp_path):
    settings = {
        'file_viewer_restore_tabs': False,
        'file_viewer_tabs': [{
            'absolute_path': str((tmp_path / 'a.py').resolve()),
            'path': 'a.py',
            'chat_id': 'c1',
        }],
    }
    feature = _feature(tmp_path, settings)
    try:
        feature.restore()
        assert feature.window is None
    finally:
        feature.close()


def test_recent_limit_is_applied(tmp_path):
    settings = {'file_viewer_recent_limit': 5}
    feature = _feature(tmp_path, settings)
    try:
        for index in range(8):
            feature._remember_recent(
                str(tmp_path / f'{index}.py'), f'{index}.py', 'c1')

        assert len(settings['file_viewer_recent']) == 5
        assert settings['file_viewer_recent'][0]['path'] == '7.py'
    finally:
        feature.close()


def test_budget_releases_the_least_recently_used_tab(qtbot, tmp_path):
    (tmp_path / 'b.py').write_text('print(2)\n', encoding='utf-8')
    feature = _feature(tmp_path, {})
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        first = window.tabs.currentWidget()
        feature.open_file('b.py')
        second = window.tabs.currentWidget()

        released = window.release_for_budget(1)

        assert released == [first]
        assert first.released
        assert first.text.toPlainText() == ''
        assert not second.released
        assert window.tabs.currentWidget() is second
    finally:
        feature.close()


def test_activating_a_released_tab_reloads_its_content(qtbot, tmp_path):
    (tmp_path / 'b.py').write_text('print(2)\n', encoding='utf-8')
    feature = _feature(tmp_path, {})
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        first = window.tabs.currentWidget()
        feature.open_file('b.py')
        window.release_for_budget(1)
        assert first.released

        window.tabs.setCurrentWidget(first)
        qtbot.wait(20)

        assert not first.released
        assert first.text.toPlainText() == 'print(1)\n'
    finally:
        feature.close()


def test_memory_limit_defaults_to_32_mib(tmp_path):
    feature = _feature(tmp_path, {})
    try:
        assert feature._memory_limit() == 32 * 1024 * 1024
    finally:
        feature.close()


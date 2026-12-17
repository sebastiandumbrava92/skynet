"""Large-file choices for the File Viewer."""

from __future__ import annotations

import pytest

import skynet.ui.file_viewer.feature as feature_module
from skynet.platform.files import MAX_VIEW_BYTES
from skynet.ui.file_viewer.feature import FileViewerFeature


def _feature(tmp_path, confirm, monkeypatch=None, limit=None):
    if monkeypatch is not None and limit is not None:
        monkeypatch.setattr(feature_module, 'MAX_VIEW_BYTES', limit)
    chat = {'id': 'c1', 'project_root': str(tmp_path), 'messages': []}
    return FileViewerFeature(
        chats=[chat],
        request_for_chat=lambda _chat_id: (None, None),
        active_chat_id=lambda: 'c1',
        current_project_root=lambda: str(tmp_path),
        settings={},
        toast=lambda *args, **kwargs: None,
        save=lambda: None,
        confirm_large_file=confirm,
    )


def test_cancelling_a_large_file_does_not_open_a_tab(
        qtbot, tmp_path, monkeypatch):
    path = tmp_path / 'big.py'
    path.write_bytes(b'x' * 32)
    feature = _feature(
        tmp_path, lambda *_args: 'cancel', monkeypatch, limit=16)
    try:
        assert feature.open_file('big.py') is None
        assert feature.window is None
    finally:
        feature.close()


def test_opening_a_large_file_externally_does_not_open_a_tab(
        qtbot, tmp_path, monkeypatch):
    path = tmp_path / 'big.py'
    path.write_bytes(b'x' * 32)
    feature = _feature(
        tmp_path, lambda *_args: 'external', monkeypatch, limit=16)
    opened = []
    monkeypatch.setattr(
        feature, '_open_external', lambda value: opened.append(value))
    try:
        assert feature.open_file('big.py') is None
        assert opened == [str(path.resolve())]
        assert feature.window is None
    finally:
        feature.close()


@pytest.mark.slow
def test_opening_the_first_part_of_a_large_file_truncates_it(qtbot, tmp_path):
    path = tmp_path / 'big.py'
    path.write_bytes(b'x' * (MAX_VIEW_BYTES + 1))
    feature = _feature(tmp_path, lambda *_args: 'truncate')
    try:
        window = feature.open_file('big.py')
        qtbot.addWidget(window)
        tab = window.tabs.currentWidget()

        assert tab.current_truncated
        assert len(tab.current_text) == MAX_VIEW_BYTES
        assert 'showing the first 4 MiB' in tab.status.text()
    finally:
        feature.close()

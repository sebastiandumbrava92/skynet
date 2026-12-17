"""Performance guardrails for the File Viewer's first paint and mode switch."""

from __future__ import annotations

import time

import pytest

from skynet.chat.file_revisions import FileRevision
from skynet.ui.file_viewer.feature import FileViewerFeature
from skynet.ui.file_viewer.window import FileViewerWindow


class _IdleJob:
    def __init__(self):
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


def test_pending_first_paint_stays_under_budget(qtbot, tmp_path):
    (tmp_path / 'big.py').write_text(
        ''.join(f'line {index}\n' for index in range(200_000)),
        encoding='utf-8',
    )
    chat = {'id': 'c1', 'project_root': str(tmp_path), 'messages': []}
    feature = FileViewerFeature(
        chats=[chat],
        request_for_chat=lambda _chat_id: (None, None),
        active_chat_id=lambda: 'c1',
        current_project_root=lambda: str(tmp_path),
        settings={},
        toast=lambda *args, **kwargs: None,
        save=lambda: None,
        run_read=lambda operation, ready, error=None: _IdleJob(),
    )
    try:
        started = time.perf_counter()
        window = feature.open_file('big.py')
        elapsed = time.perf_counter() - started
        qtbot.addWidget(window)

        assert elapsed < 0.25, f'first paint took {elapsed:.3f}s'
        assert window.tabs.currentWidget().loading
    finally:
        feature.close()


@pytest.mark.slow
def test_file_changes_mode_switch_stays_under_budget(qtbot):
    window = FileViewerWindow()
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    text = ''.join(f'line {index}\n' for index in range(20_000))
    history = [
        FileRevision(
            key='disk:big.py', path='big.py', operation='Current',
            source='disk'),
    ]
    tab = window.open_file(
        'big.py', history=history, current_text=text)
    qtbot.wait(10)

    calls = []
    original_set_plain_text = tab.text.set_plain_text

    def spy(*args, **kwargs):
        calls.append(args)
        return original_set_plain_text(*args, **kwargs)

    tab.text.set_plain_text = spy

    started = time.perf_counter()
    tab.set_mode('changes')
    changes_elapsed = time.perf_counter() - started

    started = time.perf_counter()
    tab.set_mode('file')
    file_elapsed = time.perf_counter() - started

    assert calls == []
    assert changes_elapsed < 0.10, f'Changes switch took {changes_elapsed:.3f}s'
    assert file_elapsed < 0.10, f'File switch took {file_elapsed:.3f}s'

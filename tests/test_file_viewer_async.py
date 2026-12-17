"""Background loading and loading-state tests for the File Viewer."""

from __future__ import annotations

from types import MethodType

from skynet.ui.file_viewer.feature import FileViewerFeature


class _FakeJob:
    """A run_read job that the test completes explicitly."""

    def __init__(self, operation, ready, error):
        self.operation = operation
        self.ready = ready
        self.error = error
        self.cancelled = False

    def cancel(self):
        self.cancelled = True

    def complete(self):
        if not self.cancelled:
            self.ready(self.operation())

    def fail(self, message):
        if not self.cancelled:
            self.error(message)


def _feature(tmp_path, jobs):
    (tmp_path / 'a.py').write_text('print(1)\n', encoding='utf-8')
    (tmp_path / 'b.py').write_text('print(2)\n', encoding='utf-8')
    chat = {'id': 'c1', 'project_root': str(tmp_path), 'messages': []}

    def run_read(operation, ready, error=None):
        job = _FakeJob(operation, ready, error)
        jobs.append(job)
        return job

    return FileViewerFeature(
        chats=[chat],
        request_for_chat=lambda _chat_id: (None, None),
        active_chat_id=lambda: 'c1',
        current_project_root=lambda: str(tmp_path),
        settings={},
        toast=lambda *args, **kwargs: None,
        save=lambda: None,
        run_read=run_read,
    )


def test_open_shows_a_loading_tab_before_the_snapshot_arrives(qtbot, tmp_path):
    jobs = []
    feature = _feature(tmp_path, jobs)
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        tab = window.tabs.currentWidget()

        assert len(jobs) == 1
        assert tab.loading
        assert tab.text.toPlainText() == ''
        assert 'Loading' in tab.notice.text()
        assert window.isVisible()

        jobs[0].complete()
        qtbot.wait(10)

        assert not tab.loading
        assert tab.text.toPlainText() == 'print(1)\n'
        assert tab._selected_index == len(tab.history) - 1
        assert tab.history[-1].source == 'disk'
    finally:
        feature.close()


def test_superseded_load_does_not_replace_the_newer_request(qtbot, tmp_path):
    jobs = []
    feature = _feature(tmp_path, jobs)
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        tab = window.tabs.currentWidget()

        (tmp_path / 'a.py').write_text('print(2)\n', encoding='utf-8')
        feature.open_file('a.py')
        assert len(jobs) == 2

        jobs[0].complete()
        qtbot.wait(10)
        assert tab.loading
        assert tab.text.toPlainText() == ''

        jobs[1].complete()
        qtbot.wait(10)
        assert not tab.loading
        assert tab.text.toPlainText() == 'print(2)\n'
    finally:
        feature.close()


def test_background_failure_marks_the_tab_unavailable(qtbot, tmp_path):
    jobs = []
    feature = _feature(tmp_path, jobs)
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        tab = window.tabs.currentWidget()

        jobs[0].fail('the snapshot could not be built')
        qtbot.wait(10)

        assert not tab.loading
        assert 'snapshot could not be built' in tab.error
        assert 'snapshot could not be built' in tab.notice.text()
        assert 'snapshot could not be built' in tab.status.text()
    finally:
        feature.close()


def test_opening_another_file_does_not_render_the_first_tab(qtbot, tmp_path):
    jobs = []
    feature = _feature(tmp_path, jobs)
    try:
        window = feature.open_file('a.py')
        qtbot.addWidget(window)
        first = window.tabs.currentWidget()
        jobs[0].complete()
        qtbot.wait(10)

        calls = []

        def spy(self, *args, **kwargs):
            calls.append(args)

        first.text.set_plain_text = MethodType(spy, first.text)
        feature.open_file('b.py')
        qtbot.wait(10)

        assert calls == []
    finally:
        feature.close()


def test_closing_the_feature_cancels_pending_loads(qtbot, tmp_path):
    jobs = []
    feature = _feature(tmp_path, jobs)
    window = feature.open_file('a.py')
    qtbot.addWidget(window)
    tab = window.tabs.currentWidget()

    feature.close()

    assert jobs[0].cancelled
    assert tab.loading

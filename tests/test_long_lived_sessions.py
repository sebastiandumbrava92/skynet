"""Long-lived-session resource ownership and row-update guards."""

from __future__ import annotations

from types import SimpleNamespace

from skynet.ui.history.feature import HistoryFeature
from skynet.ui.product.reads import ProductReadMixin


class _Pool:
    def __init__(self):
        self.started = []

    def start(self, job):
        self.started.append(job)


class _Store:
    def __init__(self):
        self.released = 0

    def release_history_thread(self):
        self.released += 1


def _reader(host):
    class _Reader(ProductReadMixin):
        def __init__(self):
            self.host = host

        @staticmethod
        def _redact(value):
            return value

        @staticmethod
        def _record_diagnostic(*_args):
            return None

        @staticmethod
        def show_toast(*_args, **_kwargs):
            return None

    return _Reader()


def test_read_jobs_use_read_pool_and_release_history_connections(qapp):
    host = SimpleNamespace(
        _read_jobs={}, _closing=False, pool=_Pool(), read_pool=_Pool(),
        store=_Store())
    results = []
    reader = _reader(host)

    job = reader._run_read(lambda: 42, results.append)
    assert host.read_pool.started == [job]
    assert host.pool.started == []

    job.run()
    qapp.processEvents()
    assert results == [42]
    assert host.store.released == 1
    assert host._read_jobs == {}


def test_read_jobs_release_history_connections_after_failure(qapp):
    host = SimpleNamespace(
        _read_jobs={}, _closing=False, pool=_Pool(), read_pool=_Pool(),
        store=_Store())
    errors = []
    reader = _reader(host)
    job = reader._run_read(
        lambda: (_ for _ in ()).throw(ValueError("boom")),
        lambda _value: None,
        error=errors.append)
    job.run()
    qapp.processEvents()
    assert errors == ["boom"]
    assert host.store.released == 1
    assert host._read_jobs == {}


def test_history_row_update_skips_unchanged_rows():
    class _Item:
        def __init__(self):
            self.values = {}
            self.calls = []

        def data(self, role):
            return self.values.get(role)

        def setText(self, text):
            self.calls.append(("text", text))

        def setData(self, role, value):
            self.values[role] = value
            self.calls.append(("data", role, value))

        def setToolTip(self, text):
            self.calls.append(("tip", text))

    feature = object.__new__(HistoryFeature)
    feature.actions = SimpleNamespace(chat_job_status=lambda _chat_id: "")
    feature._history_metadata = lambda _chat: ("meta", "full meta")
    chat = {
        "id": "c1", "title": "Title", "preview": "hello",
        "updated": 1.0, "favorite": False,
    }
    item = _Item()

    feature._update_history_row(item, chat)
    first = len(item.calls)
    assert first > 0
    feature._update_history_row(item, chat)
    assert len(item.calls) == first

    chat["favorite"] = True
    feature._update_history_row(item, chat)
    assert len(item.calls) > first

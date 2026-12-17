"""History maintenance cancellation and close coordination."""

from __future__ import annotations

import threading
import time

import pytest

from skynet.storage import HistoryLimits, HistoryMaintenanceCancelled, HistoryStore
from skynet.storage.store import SkynetStore
from skynet.ui.settings.maintenance import HistoryMaintenanceJob


def _chat(chat_id):
    return {
        "id": chat_id,
        "title": chat_id,
        "connection_id": "p1",
        "model": "llama",
        "messages": [{"role": "user", "content": f"message for {chat_id}"}],
    }


def test_compact_all_cancels_between_batches(storage_info):
    history = HistoryStore(storage_info)
    try:
        history.sync([_chat(f"c{index}") for index in range(10)])
        checks = []

        def cancelled():
            checks.append(True)
            return len(checks) > 1

        with pytest.raises(HistoryMaintenanceCancelled):
            history.compact_all(HistoryLimits(), cancelled=cancelled)

        assert len(checks) >= 2
    finally:
        history.close()


def test_rebuild_search_index_cancels_between_batches(storage_info):
    history = HistoryStore(storage_info)
    try:
        history.sync([_chat(f"c{index}") for index in range(10)])
        checks = []

        def cancelled():
            checks.append(True)
            return len(checks) > 1

        with pytest.raises(HistoryMaintenanceCancelled):
            history.rebuild_search_index("all", cancelled=cancelled)

        assert len(checks) >= 2
    finally:
        history.close()


def test_cancelled_compaction_does_not_start_a_vacuum():
    class FakeHistory:
        def __init__(self):
            self.vacuumed = False

        def compact_all(self, _limits, *, cancelled=None):
            assert cancelled is not None and cancelled()
            return 0

        def vacuum(self):
            self.vacuumed = True

    store = object.__new__(SkynetStore)
    store._history = FakeHistory()

    assert store.compact_history(cancelled=lambda: True) == 0
    assert store._history.vacuumed is False


def test_maintenance_job_emits_cancelled(qapp):
    class FakeStore:
        def compact_history(self, _limits, *, cancelled=None):
            assert cancelled is not None and cancelled()
            raise HistoryMaintenanceCancelled()

    job = HistoryMaintenanceJob(FakeStore(), "compact")
    cancelled = []
    finished = []
    job.signals.cancelled.connect(lambda: cancelled.append(True))
    job.signals.finished.connect(finished.append)

    job.cancel()
    job.run()

    assert cancelled == [True]
    assert finished == []


def test_settings_maintenance_public_cancel():
    from skynet.ui.settings.feature import SettingsFeature

    class FakeJob:
        def __init__(self):
            self.cancelled = False

        def cancel(self):
            self.cancelled = True

    feature = object.__new__(SettingsFeature)
    assert feature.history_maintenance_active() is False
    assert feature.cancel_history_maintenance() is False

    job = FakeJob()
    feature._history_job = job
    assert feature.history_maintenance_active() is True
    assert feature.cancel_history_maintenance() is True
    assert job.cancelled is True


def test_window_close_waits_for_maintenance_cancellation(
        qtbot, profile_home, monkeypatch):
    from skynet.app import window as window_module
    from skynet.app.window import SkynetWindow

    # Keep the retry timer out of this direct close test.
    monkeypatch.setattr(window_module.QTimer, "singleShot", lambda *args: None)

    class FakeJob:
        def __init__(self):
            self.cancelled = False

        def cancel(self):
            self.cancelled = True

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    saves = []
    original_save = window.product_feature.save

    def record_save():
        saves.append(True)
        return original_save()

    window.product_feature.save = record_save
    job = FakeJob()
    window.settings_feature._history_job = job
    window._quit_requested = True

    assert window.close() is False
    assert job.cancelled is True
    assert window.isEnabled() is False
    assert saves == []

    window.settings_feature._history_job = None
    assert window.close() is True
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)

    assert saves == [True]
    assert window.pool.active_threads() == 0


@pytest.mark.parametrize("action", ["compact", "search"])
def test_window_close_cancels_a_running_maintenance_job(
        qtbot, profile_home, action):
    from skynet.app.window import SkynetWindow
    from skynet.ui.settings.data_page import _HistoryMaintenanceReceiver

    class BlockingStore:
        def __init__(self):
            self.started = threading.Event()

        def compact_history(self, _limits, *, cancelled=None):
            return self._wait(cancelled)

        def rebuild_history_search(self, _scope, *, cancelled=None):
            return self._wait(cancelled)

        def _wait(self, cancelled):
            self.started.set()
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                if cancelled is not None and cancelled():
                    raise HistoryMaintenanceCancelled()
                time.sleep(0.01)
            return 0

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    store = BlockingStore()
    job = HistoryMaintenanceJob(store, action)
    receiver = _HistoryMaintenanceReceiver(window.settings_feature, action)
    job.signals.finished.connect(receiver.finished)
    job.signals.failed.connect(receiver.failed)
    job.signals.cancelled.connect(receiver.cancelled)
    window.settings_feature._history_job = job
    window.settings_feature._history_receiver = receiver
    window.settings_feature._history_job_scope = "all"
    window.pool.start(job)
    qtbot.waitUntil(store.started.is_set, timeout=5000)

    window._quit_requested = True
    assert window.close() is False
    qtbot.waitUntil(
        lambda: not window.settings_feature.history_maintenance_active(),
        timeout=5000)
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_window_close_survives_a_maintenance_failure(qtbot, profile_home):
    from skynet.app.window import SkynetWindow
    from skynet.ui.settings.data_page import _HistoryMaintenanceReceiver

    class FailingStore:
        def __init__(self):
            self.started = threading.Event()

        def compact_history(self, _limits, *, cancelled=None):
            self.started.set()
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                if cancelled is not None and cancelled():
                    raise RuntimeError("maintenance failed during close")
                time.sleep(0.01)
            return 0

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    store = FailingStore()
    job = HistoryMaintenanceJob(store, "compact")
    receiver = _HistoryMaintenanceReceiver(window.settings_feature, "compact")
    job.signals.finished.connect(receiver.finished)
    job.signals.failed.connect(receiver.failed)
    job.signals.cancelled.connect(receiver.cancelled)
    window.settings_feature._history_job = job
    window.settings_feature._history_receiver = receiver
    window.pool.start(job)
    qtbot.waitUntil(store.started.is_set, timeout=5000)

    window._quit_requested = True
    assert window.close() is False
    qtbot.waitUntil(
        lambda: not window.settings_feature.history_maintenance_active(),
        timeout=5000)
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)

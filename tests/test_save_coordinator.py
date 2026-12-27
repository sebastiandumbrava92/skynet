"""Background saves coalesce, flush, and shut down cleanly."""

import gc
import threading

from skynet.app.save_coordinator import SaveCoordinator


class FakeStore:
    def __init__(self):
        self.snapshots = []
        self.closed = False
        self.gc_enabled_during_save = None
        self.thread_name = ""

    def save(self, snapshot):
        self.gc_enabled_during_save = gc.isenabled()
        self.thread_name = threading.current_thread().name
        self.snapshots.append(snapshot)

    def close(self):
        self.closed = True


def test_submit_flush_and_shutdown(qapp):
    store = FakeStore()
    coordinator = SaveCoordinator(store)
    try:
        coordinator.submit({"revision": 1})
        coordinator.submit({"revision": 2})

        assert coordinator.flush(timeout=2.0)
        assert store.snapshots[-1] == {"revision": 2}
        assert coordinator.shutdown(timeout=2.0)
        assert store.closed
    finally:
        coordinator.shutdown(timeout=1.0)


def test_writer_defers_cyclic_gc_to_the_gui_thread(qapp):
    store = FakeStore()
    coordinator = SaveCoordinator(store)
    try:
        assert gc.isenabled()
        coordinator.submit({"revision": 1})
        assert coordinator.flush(timeout=2.0)
        # The writer must not collect while the GUI thread may be tearing down
        # partially destroyed Qt wrappers.
        assert store.thread_name == "skynet-config-writer"
        assert store.gc_enabled_during_save is False
        assert gc.isenabled()
    finally:
        coordinator.shutdown(timeout=1.0)


def test_shutdown_flushes_a_pending_snapshot(qapp):
    store = FakeStore()
    coordinator = SaveCoordinator(store)
    try:
        coordinator.submit({"revision": 1})
        assert coordinator.shutdown(timeout=2.0)
        assert store.snapshots == [{"revision": 1}]
    finally:
        coordinator.shutdown(timeout=1.0)


def test_incomplete_secure_erase_emits_one_warning(qapp):
    class FailingStore(FakeStore):
        def save(self, snapshot):
            super().save(snapshot)
            return False

    store = FailingStore()
    coordinator = SaveCoordinator(store)
    warnings = []
    coordinator.warning.connect(warnings.append)
    try:
        coordinator.submit({"revision": 1})
        assert coordinator.flush(timeout=2.0)
        coordinator.submit({"revision": 2})
        assert coordinator.flush(timeout=2.0)
        qapp.processEvents()
        assert len(warnings) == 1
        assert "secure erasure" in warnings[0].lower()
    finally:
        coordinator.shutdown(timeout=1.0)

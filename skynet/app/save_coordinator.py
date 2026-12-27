"""Coalescing Qt signal wrapper for background profile saves."""

import gc
import logging
import threading
import time

from PySide6.QtCore import QObject, Signal

from skynet.platform.memory import trim_allocator
from skynet.platform.perf import perf_span

log = logging.getLogger(__name__)


def _save_without_cyclic_gc(store, snapshot):
    """Write one snapshot without letting this thread trigger a GC pass.

    Widgets are deleted on the GUI thread with ``deleteLater()``, after the
    main event loop releases the GIL. If this writer thread holds the GIL and
    an automatic cyclic collection starts while ``store.save`` allocates
    (``Connection.from_dict(...).to_dict()`` deep-copies profile extras), the
    collector can walk a PySide wrapper whose C++ object is only partly
    destroyed. Shiboken then dereferences invalid memory and the process
    segfaults in ``_PyObject_IS_GC``. Reference counting still frees the save
    graph, so defer cyclic collection to the GUI thread.
    """
    enabled = gc.isenabled()
    gc.disable()
    try:
        return store.save(snapshot)
    finally:
        if enabled:
            gc.enable()


class SaveCoordinator(QObject):
    """Serialize immutable snapshots on one coalescing background worker.

    The GUI thread only copies the data to persist and hands it over. A newer
    snapshot replaces an older pending one while a write is in progress, and
    the store keeps its existing atomic writes and private permissions.
    """

    failed = Signal(str)
    warning = Signal(str)

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        self._condition = threading.Condition()
        self._pending = None
        self._writing = False
        self._closing = False
        self._last_error = ""
        self._secure_warning_active = False
        store._save_coordinator = self
        self._thread = threading.Thread(
            target=self._run, name="skynet-config-writer", daemon=True
        )
        self._thread.start()

    def submit(self, snapshot):
        with self._condition:
            if self._closing:
                return
            if not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._run, name="skynet-config-writer", daemon=True
                )
                self._thread.start()
            self._pending = snapshot
            self._condition.notify()

    def _run(self):
        while True:
            with self._condition:
                while self._pending is None and not self._closing:
                    self._condition.wait()
                if self._pending is None and self._closing:
                    close = getattr(self.store, "close", None)
                    if callable(close):
                        close()
                    return
                snapshot = self._pending
                self._pending = None
                self._writing = True
            try:
                with perf_span("save.write"):
                    secure_erased = _save_without_cyclic_gc(self.store, snapshot)
                # Return freed serialization arenas to the OS. This runs on
                # the writer thread, never the GUI thread.
                trim_allocator()
                self._last_error = ""
                if secure_erased is False:
                    if not self._secure_warning_active:
                        self._secure_warning_active = True
                        self.warning.emit(
                            "Conversations were deleted, but secure erasure "
                            "could not finish. It remains pending and will be "
                            "retried.")
                else:
                    self._secure_warning_active = False
            except OSError as exc:
                self._last_error = str(exc)
                log.error("Could not save profile: %s", exc)
                self.failed.emit(f"Could not save settings: {exc}")
            except Exception as exc:  # boundary: best-effort
                self._last_error = str(exc)
                log.exception("Unexpected save failure")
                self.failed.emit(f"Could not save settings: {exc}")
            finally:
                with self._condition:
                    self._writing = False
                    self._condition.notify_all()

    def flush(self, timeout=5.0):
        """Wait until the newest submitted snapshot has been written."""
        deadline = time.monotonic() + max(0.0, float(timeout))
        with self._condition:
            while self._pending is not None or self._writing:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._condition.wait(remaining)
            return not self._last_error

    def shutdown(self, timeout=5.0):
        if not self.flush(timeout):
            return False
        with self._condition:
            self._closing = True
            self._condition.notify_all()
        self._thread.join(max(0.05, float(timeout)))
        if self._thread.is_alive():
            # Allow saving to resume if the caller aborts shutdown after a
            # join timeout.
            with self._condition:
                self._closing = False
            return False
        return True

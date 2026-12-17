"""Notification delivery service and backend selection.

The service owns one active backend, records a privacy-safe diagnostic for
every send, and moves down the fallback chain when a channel fails.  Policy
(which event to send, and when to suppress it) lives in
:mod:`skynet.notifications.policy`; backends only deliver.
"""

from PySide6.QtCore import QCoreApplication, QObject, QTimer
from PySide6.QtWidgets import QApplication

from skynet.notifications import NotificationEvent
from skynet.ui.notifications.base import ActivateCallback, DeliveryPlan
from skynet.ui.notifications.command_backend import CommandBackend
from skynet.ui.notifications.tray_backend import TrayBackend


class _NullBackend:
    name = "null"
    supports_actions = False
    supports_replace = False
    supports_close = False

    def available(self) -> bool:
        return True

    def notify(self, event, plan, on_activate=None) -> str:
        raise RuntimeError("no desktop notification channel is available")

    def close(self, handle: str) -> None:
        return

    def close_all(self) -> None:
        return


class NotificationService(QObject):
    """Select a notification backend and deliver events through it."""

    def __init__(self, host=None, record=None):
        parent = host if isinstance(host, QObject) else None
        super().__init__(parent)
        self.host = host
        self._record_callback = record or getattr(host, "record_diagnostic", None)
        self._candidates = [CommandBackend(self), TrayBackend(), _NullBackend()]
        self._index = 0
        self.backend = self._candidates[0]
        self._deliveries = {}
        # Request notifications are persistent for questions/approvals. Keep
        # the backend and handle so they can be closed when that input is
        # answered or the request reaches a terminal state.
        self._request_handles: dict[str, list[tuple[object, str, str]]] = {}
        self._handle_backends: dict[str, object] = {}
        # Completion alerts are intentionally ephemeral. Even when a daemon
        # keeps a history entry, close the notification once its display
        # window ends so nothing is left for the user to clear manually.
        self._expiry_timers: dict[str, QTimer] = {}
        for backend in self._candidates:
            settled = getattr(backend, "settled", None)
            if settled is not None:
                settled.connect(self._settled)
            failed = getattr(backend, "failed", None)
            if failed is not None:
                failed.connect(lambda handle, reason, source=backend:
                               self._backend_failed(source, handle, reason))
            superseded = getattr(backend, "superseded", None)
            if superseded is not None:
                superseded.connect(self._superseded)
        self._select_available()
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.close_all)
        self._record("Notification backend", self.status())

    @property
    def name(self) -> str:
        return self.backend.name

    def status(self) -> dict:
        return {
            "backend": self.backend.name,
            "candidates": [
                {"name": backend.name, "available": bool(backend.available())}
                for backend in self._candidates
            ],
        }

    def notify(
        self,
        event: NotificationEvent,
        on_activate: ActivateCallback | None = None,
    ) -> str:
        return self._deliver(event, on_activate, allow_fallback=True)

    def test(self) -> str:
        """Send a visible test notification and return the active backend name."""
        event = NotificationEvent(
            kind="finished", variant="completed", model="Test notification")
        handle = self.notify(event, on_activate=self._activate_host)
        settings = getattr(self.host, "settings", {}) or {}
        if handle and settings.get("notification_sound", False):
            QApplication.beep()
        return self.backend.name if handle else ""

    def _activate_host(self) -> None:
        product = getattr(self.host, "product_feature", None)
        open_chat = getattr(product, "_open_notified_chat", None)
        if callable(open_chat):
            open_chat()
            return
        if self.host is not None and hasattr(self.host, "activateWindow"):
            self.host.showNormal()
            self.host.raise_()
            self.host.activateWindow()

    def close(self, handle: str) -> None:
        backend = self._handle_backends.pop(handle, None)
        if backend is None:
            backend = self.backend
        self._deliveries.pop(handle, None)
        self._cancel_expiry(handle)
        self._forget_request_handle(handle)
        self._close_handle(backend, handle)

    def close_for_request(self, request_id: str, variant: str | None = None) -> None:
        """Close delivered notifications for one request.

        ``variant`` narrows the close to a needs-input kind, such as
        ``"approval"`` or ``"form"``. Omitting it closes every notification for
        the request, which is what terminal cleanup wants.
        """
        request_id = str(request_id or "")
        if not request_id:
            return
        entries = self._request_handles.pop(request_id, [])
        keep = []
        for backend, handle, entry_variant in entries:
            if variant is None or entry_variant == variant:
                self._close_handle(backend, handle)
            else:
                keep.append((backend, handle, entry_variant))
        if keep:
            self._request_handles[request_id] = keep

    def close_all(self) -> None:
        for timer in list(self._expiry_timers.values()):
            timer.stop()
            timer.deleteLater()
        self._expiry_timers.clear()
        for backend in self._candidates:
            try:
                backend.close_all()
            except Exception:  # noqa: S110,BLE001 - intentional best-effort
                pass
        self._deliveries.clear()
        self._request_handles.clear()
        self._handle_backends.clear()

    def _close_handle(self, backend, handle: str) -> None:
        self._deliveries.pop(handle, None)
        self._handle_backends.pop(handle, None)
        try:
            backend.close(handle)
        except Exception:  # noqa: S110,BLE001 - intentional best-effort
            pass

    def _forget_request_handle(self, handle: str) -> None:
        for request_id, entries in list(self._request_handles.items()):
            keep = [entry for entry in entries if entry[1] != handle]
            if keep:
                self._request_handles[request_id] = keep
            else:
                self._request_handles.pop(request_id, None)

    def _deliver(
        self,
        event: NotificationEvent,
        on_activate: ActivateCallback | None,
        *,
        allow_fallback: bool,
    ) -> str:
        if not event.deliverable:
            return ""
        plan = DeliveryPlan.from_event(event)
        backend = self.backend
        try:
            handle = backend.notify(event, plan, on_activate)
        except Exception as exc:  # noqa: BLE001 - boundary: surface failure without crashing
            reason = str(exc) or exc.__class__.__name__
            self._record("Notification failed", {
                "backend": self.backend.name,
                "kind": event.kind,
                "variant": event.variant,
                "reason": reason[:160],
            })
            if allow_fallback and self._advance_backend():
                return self._deliver(event, on_activate, allow_fallback=False)
            return ""
        if handle:
            self._handle_backends[handle] = backend
            request_id = str(getattr(event, "request_id", "") or "")
            # Only persistent input prompts are keyed for lifecycle closing.
            # Completion notices use the expiry timer below instead, so they
            # never accumulate by request in the OS notification history.
            if request_id and getattr(event, "persistent", False):
                self._request_handles.setdefault(request_id, []).append(
                    (backend, handle, event.variant))
            elif plan.timeout_ms > 0:
                self._arm_expiry(handle, plan.timeout_ms)
        if handle and getattr(backend, "failed", None) is not None:
            self._deliveries[handle] = (event, on_activate)
        self._record("Notification sent", {
            "backend": backend.name,
            "kind": event.kind,
            "variant": event.variant,
        })
        return handle

    def _settled(self, handle: str) -> None:
        """Forget a delivery the backend closed on its own."""
        backend = self._handle_backends.pop(handle, None)
        self._deliveries.pop(handle, None)
        self._cancel_expiry(handle)
        self._forget_request_handle(handle)
        close = getattr(backend, "close", None)
        if callable(close):
            try:
                close(handle)
            except Exception:  # noqa: S110,BLE001 - intentional best-effort
                pass

    def _superseded(self, handle: str) -> None:
        """Forget a delivery that a newer notification replaced in place.

        The replacement adopted the daemon id, so this handle must not ask the
        backend to close it; that would remove the alert the user can still
        click.
        """
        self._handle_backends.pop(handle, None)
        self._deliveries.pop(handle, None)
        self._cancel_expiry(handle)
        self._forget_request_handle(handle)

    def _arm_expiry(self, handle: str, timeout_ms: int) -> None:
        # Display time plus a small grace period so the daemon has already
        # closed the alert when we ask it to drop the history entry.
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda key=handle: self.close(key))
        self._expiry_timers[handle] = timer
        timer.start(max(1, int(timeout_ms)) + 250)

    def _cancel_expiry(self, handle: str) -> None:
        timer = self._expiry_timers.pop(handle, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()

    def _select_available(self) -> None:
        for index, backend in enumerate(self._candidates):
            try:
                if backend.available():
                    self._index = index
                    self.backend = backend
                    return
            except Exception:  # noqa: BLE001, S112 - boundary: surface failure without crashing
                continue
        self._index = len(self._candidates) - 1
        self.backend = self._candidates[-1]

    def _advance_backend(self) -> bool:
        for index in range(self._index + 1, len(self._candidates)):
            try:
                if self._candidates[index].available():
                    self._index = index
                    self.backend = self._candidates[index]
                    self._record("Notification backend", self.status())
                    return True
            except Exception:  # noqa: BLE001, S112 - boundary: surface failure without crashing
                continue
        return False

    def _backend_failed(self, backend, handle: str, reason: str) -> None:
        delivery = self._deliveries.pop(handle, None)
        self._handle_backends.pop(handle, None)
        self._cancel_expiry(handle)
        self._forget_request_handle(handle)
        self._record("Notification failed", {
            "backend": backend.name,
            "reason": str(reason or "")[:160],
        })
        if delivery is None:
            return
        if backend is self.backend and not self._advance_backend():
            return
        self._deliver(delivery[0], delivery[1], allow_fallback=False)

    def _record(self, event: str, detail=None) -> None:
        callback = self._record_callback
        if callable(callback):
            try:
                callback(event, detail or "")
            except Exception:  # noqa: S110,BLE001 - intentional best-effort
                pass

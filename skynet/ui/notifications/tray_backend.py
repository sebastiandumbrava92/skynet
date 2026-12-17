"""Last-resort delivery through the desktop system tray."""

from PySide6.QtWidgets import QSystemTrayIcon

from skynet.notifications import NotificationEvent
from skynet.ui.notifications.base import ActivateCallback, DeliveryPlan
from skynet.ui.shared.theme import brand_icon, color


class TrayBackend:
    """Show a balloon from a lazily created ``QSystemTrayIcon``.

    This is the historical Skynet behavior and remains useful on desktops
    without a notification daemon and on platforms other than Linux.
    """

    name = "tray"
    supports_actions = False
    supports_replace = False
    supports_close = True

    def __init__(self):
        self._tray: QSystemTrayIcon | None = None
        self._on_activate: ActivateCallback | None = None
        self._handle = ""

    def available(self) -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def notify(
        self,
        event: NotificationEvent,
        plan: DeliveryPlan,
        on_activate: ActivateCallback | None = None,
    ) -> str:
        tray = self._ensure_tray()
        if tray is None:
            raise RuntimeError("system tray is unavailable")
        self._on_activate = on_activate
        self._handle = f"tray:{event.chat_id}:{event.variant}"
        tray.showMessage(
            plan.title,
            plan.body,
            QSystemTrayIcon.MessageIcon.Information
            if plan.urgency != "critical" else QSystemTrayIcon.MessageIcon.Critical,
            0 if plan.timeout_ms == 0 else max(1000, int(plan.timeout_ms)),
        )
        return self._handle

    def close(self, handle: str) -> None:
        if handle == self._handle and self._tray is not None:
            self._tray.hide()

    def close_all(self) -> None:
        if self._tray is not None:
            self._tray.hide()
        self._handle = ""
        self._on_activate = None

    def _ensure_tray(self) -> QSystemTrayIcon | None:
        if self._tray is None:
            if not self.available():
                return None
            tray = QSystemTrayIcon(brand_icon("brain", color("accent"), 32))
            tray.setToolTip("Skynet")
            tray.messageClicked.connect(self._activate)
            tray.activated.connect(lambda *_: self._activate())
            self._tray = tray
        # ``close`` hides the tray after an ephemeral alert expires; re-show it
        # before the next balloon so only one notification icon is ever used.
        if not self._tray.isVisible():
            self._tray.show()
        return self._tray

    def _activate(self) -> None:
        callback = self._on_activate
        if callback is not None:
            callback()

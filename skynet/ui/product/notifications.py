"""Desktop notification delivery and preference actions."""

import shutil
import time

from PySide6.QtCore import QProcess, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QSystemTrayIcon,
)

from skynet.notifications import (
    completion_event,
    event_enabled,
    needs_input_event,
    quiet_hours_active,
    suppression_reason,
)
from skynet.ui.shared.theme import brand_icon, color
from skynet.ui.shared.window_activation import request_x11_activation


def _window_state_bits(state):
    """Normalize a Qt window-state flag or plain bit mask to an integer."""
    value = getattr(state, 'value', state)
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


class ProductNotificationMixin:
    def _notification_channel_available(self):
        """Whether an OS-level channel can deliver persistent input alerts."""
        host = self.host
        notifier = getattr(host, 'notifier', None)
        if notifier is not None:
            try:
                return getattr(notifier, 'name', '') != 'null'
            except Exception:  # noqa: BLE001 - boundary: surface failure without crashing
                return True
        return QSystemTrayIcon.isSystemTrayAvailable()

    def _notify_event(self, event, enabled):
        host = self.host
        settings = self.settings or {}
        quiet = settings.get('notification_quiet_hours')
        quiet_active = bool(
            isinstance(quiet, dict)
            and quiet.get('enabled')
            and quiet_hours_active(
                event.created, quiet.get('start'), quiet.get('end'))
        )
        # The in-app operations rail is independent of desktop notification
        # settings, so record the privacy-safe event before suppression.
        record = self.record_activity
        if callable(record):
            record("needs_input" if event.kind == "needs_input" else "finished",
                   event.title, event.chat_id, event.model, event.variant)
        controller = getattr(host, "mirror_controller", None)
        focused = set()
        if (controller is not None
                and hasattr(host, "isActiveWindow")
                and host.isActiveWindow()
                and getattr(host.shell_feature, "current_page", "") == "Chat"
                and getattr(host, "active_chat_id", None)):
            focused.add(host.active_chat_id)
        if controller is not None:
            focused.update(controller.notify_attendance())
        reason = suppression_reason(
            event,
            enabled=bool(enabled),
            closing=bool(host.closing),
            window_active=bool(host.isActiveWindow()) if hasattr(host, 'isActiveWindow') else False,
            page=getattr(host.shell_feature, 'current_page', ''),
            active_chat_id=getattr(host, 'active_chat_id', None),
            tray_available=self._notification_channel_available(),
            event_enabled=event_enabled(settings.get('notification_events'), event.variant),
            quiet_hours=quiet_active,
            focused_chat_ids=focused,
        )
        if reason:
            if reason not in ('disabled', 'event_disabled', 'quiet_hours'):
                self._record_diagnostic('Notification suppressed', {
                    'kind': event.kind, 'variant': event.variant, 'reason': reason})
            return False
        self._deliver_notification(event)
        return True

    def _deliver_notification(self, event):
        host = self.host
        if self.settings.get("notification_sound", False):
            QApplication.beep()
        host._notified_chat_id = event.chat_id

        def activate(event=event):
            self._open_notified_chat(event)

        notifier = getattr(host, 'notifier', None)
        if notifier is not None:
            notifier.notify(event, on_activate=activate)
            return
        # Compatibility path for hosts composed without the notification service.
        if not hasattr(host, '_tray'):
            host._tray = QSystemTrayIcon(brand_icon('brain', color('accent'), 32), self.parent)
            host._tray.setToolTip('Skynet')
            host._tray.messageClicked.connect(activate)
            host._tray.activated.connect(lambda *_: activate())
            host._tray.show()
        host._tray.showMessage(
            'Skynet', event.title, QSystemTrayIcon.MessageIcon.Information, event.timeout_ms)

    def _close_request_notifications(self, request_id, variant=None):
        notifier = getattr(self.host, 'notifier', None)
        close = getattr(notifier, 'close_for_request', None)
        if callable(close):
            close(request_id, variant)

    def _notify_completion(self, request, outcome=None):
        self._record_diagnostic('Request ended', {'model': request.get('model'), 'chat': request.get('chat_id')})
        event = completion_event(request, outcome, clock=time.time())
        settings = self.settings or {}
        self._notify_event(event, settings.get('desktop_notifications', True))

    def _notify_needs_input(self, request, variant='form'):
        """Notify the user that an agent is blocked on a question or approval."""
        event = needs_input_event(request, variant, clock=time.time())
        # A request can raise more than one question; replace its previous
        # persistent alert rather than stacking them in the notification area.
        self._close_request_notifications(event.request_id, variant)
        settings = self.settings or {}
        self._notify_event(event, settings.get('input_notifications', False))


    def _open_chat_at_bottom(self, chat_id):
        """Open a conversation on its latest activity, ignoring old scroll."""
        loader = getattr(self.actions, 'load_chat_at_bottom', None)
        if callable(loader):
            loader(chat_id)
            return
        load = getattr(self.actions, 'load_chat', None)
        if callable(load):
            load(chat_id)
            return
        self.load_chat(chat_id)

    def _open_notified_chat(self, event=None):
        host = self.host
        self._bring_window_forward(host)
        cid = event.chat_id if event is not None else getattr(
            host, 'notified_chat_id', '')
        if not cid:
            return
        self._open_chat_at_bottom(cid)
        request_id = event.request_id if event is not None else ""
        if request_id:
            index = self._response_index(cid, request_id)
            if index is not None:
                self.actions.reveal_message(cid, index)
        # Loading the chat rebuilds the transcript and can move keyboard focus,
        # so make a second activation request once routing is complete.
        self._bring_window_forward(host)

    def _bring_window_forward(self, host):
        """Restore and focus the application without changing its layout.

        The state adapter used by the product feature only exposes declared
        capabilities, so every primitive is probed. Clearing just the
        minimized bit keeps a maximized or fullscreen window at the size the
        user chose; ``showNormal()`` would unmaximize it.
        """
        try:
            state = host.windowState() if hasattr(host, 'windowState') else None
            if state is not None and hasattr(host, 'setWindowState'):
                minimized = Qt.WindowState.WindowMinimized.value
                bits = _window_state_bits(state)
                if bits & minimized:
                    host.setWindowState(Qt.WindowState(bits & ~minimized))
                show = getattr(host, 'show', None)
                if callable(show):
                    show()
                else:
                    host.showNormal()
            else:
                host.showNormal()
            host.raise_()
            host.activateWindow()
            handle = (
                host.windowHandle() if hasattr(host, 'windowHandle') else None)
            if handle is not None:
                handle.requestActivate()
            self._x11_activate_window(host)
        except RuntimeError:
            # The window was destroyed while the notification was open.
            return

    @staticmethod
    def _x11_activate_window(host):
        """Ask the X11 window manager to focus ``host`` on notification click."""
        if QGuiApplication.platformName() != 'xcb':
            return
        get_id = getattr(host, 'winId', None)
        if not callable(get_id):
            return
        try:
            win_id = int(get_id())
        except (TypeError, ValueError, RuntimeError):
            return
        if not win_id:
            return
        # A direct EWMH request needs no external helper and works even when
        # focus-stealing prevention ignores Qt's own activation request.
        if request_x11_activation(win_id):
            return
        wmctrl = shutil.which('wmctrl')
        if wmctrl:
            QProcess.startDetached(wmctrl, ['-i', '-a', hex(win_id)])
            return
        xdotool = shutil.which('xdotool')
        if xdotool:
            QProcess.startDetached(xdotool, ['windowactivate', str(win_id)])

    def _response_index(self, chat_id, request_id):
        """Find the saved assistant message that answered one request."""
        chat = next((item for item in self.chats if item.get('id') == chat_id), None)
        messages = chat.get('messages', []) if chat else []
        for index in range(len(messages) - 1, -1, -1):
            try:
                message = messages[index]
            except (IndexError, KeyError, RuntimeError, TypeError):
                continue
            if not isinstance(message, dict):
                continue
            if (message.get('role') == 'assistant'
                    and str(message.get('request_id') or '') == request_id):
                return index
        return None


    def _set_completion_notifications(self, enabled):
        self.settings_service.set(
            "desktop_notifications", bool(enabled), save="immediate")

    def _set_input_notifications(self, enabled):
        self.settings_service.set(
            "input_notifications", bool(enabled), save="immediate")

    def _set_notification_event(self, variant, enabled):

        def update(events):
            events[variant] = bool(enabled)

        self.settings_service.update(
            "notification_events", update, save="immediate")

    def _set_notification_quiet_hours(self, values):
        self.settings_service.set(
            "notification_quiet_hours", dict(values), save="immediate")

    def _set_notification_sound(self, enabled):
        self.settings_service.set(
            "notification_sound", bool(enabled), save="immediate")

    def _send_test_notification(self):
        host = self.host
        notifier = getattr(host, 'notifier', None)
        if notifier is None:
            self.show_toast('Desktop notifications are unavailable in this build.')
            return
        name = notifier.test()
        if not name or name == 'null':
            self.show_toast('No desktop notification channel is available. See Diagnostics.')
        else:
            self.show_toast(f'Test notification sent via {name}.')

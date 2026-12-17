"""Linux notification delivery through ``notify-send``.

``notify-send`` is a libnotify client for ``org.freedesktop.Notifications``.
Using it avoids the QtDBus marshalling gaps around unsigned integer arguments
while still going through the same session daemon that owns the desktop's
notification area.  If the command is missing or the daemon rejects it, the
service falls back to the tray backend.
"""

import os
import shutil
from dataclasses import dataclass

from PySide6.QtCore import QObject, QProcess, Signal

from skynet.notifications import NotificationEvent
from skynet.ui.notifications.base import ActivateCallback, DeliveryPlan


@dataclass
class _Invocation:
    """State for one in-flight ``notify-send`` process."""

    process: QProcess
    callback: ActivateCallback | None
    replace_key: str
    # ``notify-send -A`` keeps the process alive until the alert is clicked or
    # closed, so stdout has to be consumed while it runs. The first line is the
    # daemon id printed by ``-p``; later output is the selected action.
    output: str = ""
    closed: bool = False


class CommandBackend(QObject):
    """Deliver notifications with the ``notify-send`` command."""

    failed = Signal(str, str)
    settled = Signal(str)
    superseded = Signal(str)

    name = "command"
    supports_actions = True
    supports_replace = True
    supports_close = True

    def __init__(self, parent=None, program: str | None = None):
        super().__init__(parent)
        self.program = program or shutil.which("notify-send") or ""
        # ``notify-send -p`` prints the daemon id with stdio buffering, and the
        # pipe QProcess gives it is not a terminal, so the id is withheld until
        # the process exits. Line-buffer stdout when possible: the id is then
        # readable while the alert is still waiting for a click, which is what
        # replacement and closing need. An explicitly supplied program is left
        # alone so callers and tests control their own invocation.
        self._launcher = [self.program]
        if program is None and self.program:
            stdbuf = shutil.which("stdbuf")
            if stdbuf:
                self._launcher = [stdbuf, "-oL", self.program]
        self._processes: dict[str, _Invocation] = {}
        # Last notification id allocated for each replacement key.  Reusing it
        # keeps a chat from filling the OS notification area with one entry
        # per completed response.
        self._replace_ids: dict[str, str] = {}
        # The process that most recently claimed each replacement key. A
        # replaced process can exit after its successor has reported its id,
        # so only the current owner may update the replacement mapping.
        self._replace_handles: dict[str, str] = {}
        # Notification daemon id allocated for each delivery handle. Closing a
        # persistent input alert requires this id, not the short-lived
        # ``notify-send`` process.
        self._notification_ids: dict[str, str] = {}

    def available(self) -> bool:
        return bool(self.program) and bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS"))

    def notify(
        self,
        event: NotificationEvent,
        plan: DeliveryPlan,
        on_activate: ActivateCallback | None = None,
    ) -> str:
        if not self.available():
            raise RuntimeError("notify-send or the session bus is unavailable")

        replace_key = plan.replace_key if self.supports_replace else ""
        previous = self._replace_handles.get(replace_key) if replace_key else None
        if previous:
            entry = self._processes.get(previous)
            if entry is not None:
                self._read_stdout(entry.process)
        replaced = (self._replace_ids.get(replace_key) or "") if replace_key else ""
        if previous:
            if replaced:
                # A replaced notify-send process keeps waiting for an action on
                # the same daemon id, so a later click would invoke both its
                # stale callback and the current one. The new delivery adopts
                # the id, so retire the process before claiming the key.
                self._retire(previous)
            else:
                # The previous alert has not reported its daemon id yet, so the
                # new delivery cannot replace it. Terminating its process would
                # leave a visible alert that no process can answer, making a
                # click do nothing. Keep it alive and let its own callback run.
                self._detach(previous)
        arguments = self._arguments(plan, replaced)

        process = QProcess(self)
        handle = str(id(process))
        if replace_key:
            self._replace_handles[replace_key] = handle
        self._processes[handle] = _Invocation(process, on_activate, replace_key)
        process.finished.connect(lambda code, _status, proc=process: self._finished(proc, code))
        process.errorOccurred.connect(
            lambda error, proc=process: self._error(proc, error))
        process.readyReadStandardOutput.connect(
            lambda proc=process: self._read_stdout(proc))
        process.setProgram(self._launcher[0])
        process.setArguments([*self._launcher[1:], *arguments])
        process.start()
        return handle

    def _arguments(self, plan: DeliveryPlan, replaced: str = "") -> list[str]:
        """Build the libnotify invocation for one delivery plan."""
        arguments = [
            "-a", "Skynet",
            "-i", plan.icon or "dialog-information",
            "-u", plan.urgency,
            "-t", str(max(0, int(plan.timeout_ms))),
            # The transient hint asks the daemon to keep the alert out of the
            # notification centre/history while still showing it normally.
            "-h", "boolean:transient:true",
            "-p",
        ]
        if replaced:
            arguments.extend(["-r", replaced])
        if plan.persistent or plan.action_label:
            arguments.extend(["-A", f"default={plan.action_label or 'Open'}"])
        arguments.append(plan.title)
        if plan.body:
            arguments.append(plan.body)
        return arguments

    def _retire(self, handle: str) -> None:
        """Drop a process whose notification a newer delivery replaced.

        The daemon id is intentionally left in ``_replace_ids`` so the new
        process can adopt it with ``-r``. Only the service bookkeeping needs to
        forget this handle; closing it would also close the newer alert.
        """
        entry = self._processes.pop(handle, None)
        self._notification_ids.pop(handle, None)
        self._release_replace_key(handle)
        if entry is not None:
            entry.closed = True
            try:
                entry.process.terminate()
            except RuntimeError:
                pass
        self.superseded.emit(handle)

    def _detach(self, handle: str) -> None:
        """Keep an alert whose daemon id is unknown clickable.

        A newer delivery cannot replace a notification whose id has not been
        read yet. Leaving the old process running preserves the only listener
        for that visible alert; clearing its replacement key lets its own
        activation callback run even though the newer delivery now owns the
        key.
        """
        entry = self._processes.get(handle)
        if entry is not None:
            entry.replace_key = ""

    def close(self, handle: str) -> None:
        entry = self._processes.get(handle)
        if entry is not None:
            # The id may already be buffered even if the process is still
            # waiting for an action; capture it so the daemon can close the
            # alert instead of leaving it on screen.
            self._read_stdout(entry.process)
        notification_id = self._notification_ids.pop(handle, "")
        self._release_replace_key(handle)
        self._forget_replace_id(notification_id)
        if notification_id and notification_id not in self._notification_ids.values():
            self._close_notification(notification_id)
        if entry is not None:
            entry.closed = True
            try:
                entry.process.terminate()
            except RuntimeError:
                pass

    def close_all(self) -> None:
        for notification_id in list(self._notification_ids.values()):
            self._close_notification(notification_id)
        for entry in list(self._processes.values()):
            entry.closed = True
            try:
                entry.process.terminate()
            except RuntimeError:
                pass
        self._processes.clear()
        self._replace_ids.clear()
        self._replace_handles.clear()
        self._notification_ids.clear()

    def _finished(self, process: QProcess, code: int) -> None:
        handle = str(id(process))
        entry = self._processes.pop(handle, None)
        try:
            if entry is None or entry.closed:
                return
            entry.output += self._read_output(process)
            if code != 0:
                self._release_replace_key(handle)
                detail = bytes(
                    process.readAllStandardError().data()
                ).decode("utf-8", "replace").strip()
                self.failed.emit(handle, detail.splitlines()[0] if detail else f"notify-send exited {code}")
                return
            self._remember_id(handle, entry)
            owns_key = (
                not entry.replace_key
                or self._replace_handles.get(entry.replace_key) == handle)
            try:
                if (entry.callback is not None and owns_key
                        and "default" in entry.output.split()):
                    entry.callback()
            finally:
                # Cleanup must run even if the activation callback fails.
                self.settled.emit(handle)
        except RuntimeError:
            pass
        finally:
            try:
                process.deleteLater()
            except RuntimeError:
                pass

    def _read_stdout(self, process: QProcess) -> None:
        """Collect ids and actions without waiting for the process to exit."""
        handle = str(id(process))
        entry = self._processes.get(handle)
        if entry is None or entry.closed:
            return
        try:
            entry.output += self._read_output(process)
        except RuntimeError:
            return
        self._remember_id(handle, entry)

    @staticmethod
    def _read_output(process: QProcess) -> str:
        try:
            return bytes(process.readAllStandardOutput().data()).decode(
                "utf-8", "replace")
        except RuntimeError:
            return ""

    def _remember_id(self, handle: str, entry: _Invocation) -> None:
        """Capture the id printed by ``-p`` for replacement and closing."""
        first_line = entry.output.splitlines()[0].strip() if entry.output else ""
        try:
            notification_id = str(int(first_line))
        except ValueError:
            return
        self._notification_ids[handle] = notification_id
        if (entry.replace_key
                and self._replace_handles.get(entry.replace_key) == handle):
            self._replace_ids[entry.replace_key] = notification_id

    def _release_replace_key(self, handle: str) -> None:
        for key, owner in list(self._replace_handles.items()):
            if owner == handle:
                self._replace_handles.pop(key, None)

    def _forget_replace_id(self, notification_id: str) -> None:
        if not notification_id:
            return
        for key, value in list(self._replace_ids.items()):
            if value == notification_id:
                self._replace_ids.pop(key, None)

    @staticmethod
    def _close_notification(notification_id: str) -> None:
        """Ask the notification daemon to remove a delivered notification."""
        try:
            from PySide6.QtDBus import QDBusConnection, QDBusMessage
        except ImportError:  # pragma: no cover - platform without QtDBus
            return
        try:
            message = QDBusMessage.createMethodCall(
                "org.freedesktop.Notifications",
                "/org/freedesktop/Notifications",
                "org.freedesktop.Notifications",
                "CloseNotification",
            )
            message.setArguments([int(notification_id)])
            QDBusConnection.sessionBus().send(message)
        except (RuntimeError, TypeError, ValueError):
            pass

    def _error(self, process: QProcess, error) -> None:
        handle = str(id(process))
        entry = self._processes.pop(handle, None)
        self._release_replace_key(handle)
        try:
            if entry is not None and not entry.closed:
                self.failed.emit(handle, f"notify-send could not start ({error})")
        except RuntimeError:
            pass
        try:
            process.deleteLater()
        except RuntimeError:
            pass

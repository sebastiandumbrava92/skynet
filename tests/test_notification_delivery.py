"""Click routing and ephemeral delivery behavior for desktop alerts."""

from __future__ import annotations

from PySide6.QtCore import Qt

from skynet.notifications.policy import completion_event, needs_input_event
from skynet.ui.notifications.base import DeliveryPlan
from skynet.ui.notifications.command_backend import CommandBackend
from skynet.ui.notifications.service import NotificationService
from skynet.ui.product.notifications import ProductNotificationMixin
from skynet.ui.product.surface_state import ProductState


class FakeHost:
    def __init__(self):
        self.notified_chat_id = ""

    def showNormal(self):
        pass

    def raise_(self):
        pass

    def activateWindow(self):
        pass


class FakeWindowHandle:
    def __init__(self):
        self.activated = 0

    def requestActivate(self):
        self.activated += 1


class ActivationHost:
    """Host exposing the real window capabilities the click path probes."""

    def __init__(self, *, state=0, visible=True, window_id=0):
        self._state = state
        self._visible = visible
        self.window_id = window_id
        self.handle = FakeWindowHandle()
        self.notified_chat_id = ""
        self.calls = []

    def windowState(self):
        return self._state

    def setWindowState(self, state):
        self.calls.append(("state", state))
        self._state = state

    def isVisible(self):
        return self._visible

    def show(self):
        self.calls.append("show")
        self._visible = True

    def showNormal(self):
        self.calls.append("showNormal")

    def raise_(self):
        self.calls.append("raise")

    def activateWindow(self):
        self.calls.append("activate")

    def windowHandle(self):
        return self.handle

    def winId(self):
        return self.window_id


class FakeActions:
    def __init__(self):
        self.loaded = []
        self.revealed = []

    def load_chat(self, chat_id):
        self.loaded.append(chat_id)

    def reveal_message(self, chat_id, message_index):
        self.revealed.append((chat_id, message_index))


class RoutingOwner(ProductNotificationMixin):
    def __init__(self, chats, host=None):
        self.host = host or FakeHost()
        self.chats = chats
        self.actions = FakeActions()


class FakeBackend:
    name = "fake"
    supports_actions = False
    supports_replace = False
    supports_close = True

    def __init__(self):
        self.closed = []

    def available(self):
        return True

    def notify(self, event, plan, on_activate=None):
        return "handle"

    def close(self, handle):
        self.closed.append(handle)

    def close_all(self):
        pass


class FakeData:
    def __init__(self, data):
        self._data = data

    def data(self):
        return self._data


class FakeSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class FakeProcess:
    """Minimal QProcess stand-in used to exercise notify-send bookkeeping."""

    def __init__(self, parent=None):
        self.finished = FakeSignal()
        self.errorOccurred = FakeSignal()
        self.readyReadStandardOutput = FakeSignal()
        self.stdout = b""
        self.stderr = b""
        self.terminated = False

    def setProgram(self, program):
        self.program = program

    def setArguments(self, arguments):
        self.arguments = arguments

    def start(self):
        pass

    def readAllStandardOutput(self):
        data, self.stdout = self.stdout, b""
        return FakeData(data)

    def readAllStandardError(self):
        data, self.stderr = self.stderr, b""
        return FakeData(data)

    def terminate(self):
        self.terminated = True

    def deleteLater(self):
        pass


def test_completion_notifications_are_clickable_and_transient(qapp):
    event = completion_event({"id": "r1", "chat_id": "c1", "model": "qwen"})
    plan = DeliveryPlan.from_event(event)

    assert plan.action_label == "Open"
    assert plan.persistent is False

    backend = CommandBackend(program="/usr/bin/notify-send")
    arguments = backend._arguments(plan)

    assert arguments[arguments.index("-h") + 1] == "boolean:transient:true"
    assert arguments[arguments.index("-A") + 1] == "default=Open"
    assert arguments[arguments.index("-t") + 1] == str(event.timeout_ms)


def test_input_notifications_keep_their_review_action(qapp):
    event = needs_input_event(
        {"id": "r2", "chat_id": "c1", "model": "qwen"}, variant="approval")
    plan = DeliveryPlan.from_event(event)

    assert plan.action_label == "Review"
    assert plan.persistent is True

    backend = CommandBackend(program="/usr/bin/notify-send")
    arguments = backend._arguments(plan)

    assert "boolean:transient:true" in arguments
    assert arguments[arguments.index("-A") + 1] == "default=Review"
    assert arguments[arguments.index("-t") + 1] == "0"


def test_notification_click_routes_to_the_matching_response():
    chat = {
        "id": "c1",
        "messages": [
            {"role": "user", "content": "first"},
            {"role": "assistant", "content": "reply", "request_id": "r0"},
            {"role": "user", "content": "second"},
            {"role": "assistant", "content": "later reply", "request_id": "r1"},
        ],
    }
    owner = RoutingOwner([chat])
    event = completion_event({"id": "r1", "chat_id": "c1", "model": "qwen"})

    owner._open_notified_chat(event)

    assert owner.actions.loaded == ["c1"]
    assert owner.actions.revealed == [("c1", 3)]


def test_notification_click_without_a_saved_response_only_opens_the_chat():
    chat = {"id": "c1", "messages": [{"role": "user", "content": "first"}]}
    owner = RoutingOwner([chat])
    event = needs_input_event({"id": "r2", "chat_id": "c1", "model": "qwen"})

    owner._open_notified_chat(event)

    assert owner.actions.loaded == ["c1"]
    assert owner.actions.revealed == []


def test_notification_click_opens_at_the_bottom_when_supported():
    class BottomActions(FakeActions):
        def __init__(self):
            super().__init__()
            self.loaded_at_bottom = []

        def load_chat_at_bottom(self, chat_id):
            self.loaded_at_bottom.append(chat_id)
            self.loaded.append(chat_id)

    chat = {"id": "c1", "messages": [{"role": "user", "content": "first"}]}
    owner = RoutingOwner([chat])
    owner.actions = BottomActions()
    event = needs_input_event({"id": "r2", "chat_id": "c1", "model": "qwen"})

    owner._open_notified_chat(event)

    assert owner.actions.loaded_at_bottom == ["c1"]
    assert owner.actions.loaded == ["c1"]
    assert owner.actions.revealed == []


def test_notification_click_restores_a_minimized_window_without_unmaximizing():
    state = Qt.WindowState.WindowMinimized | Qt.WindowState.WindowMaximized
    host = ActivationHost(state=state)
    chat = {"id": "c1", "messages": []}
    owner = RoutingOwner([chat], host=host)
    event = completion_event({"id": "r1", "chat_id": "c1", "model": "qwen"})

    owner._open_notified_chat(event)

    assert not host.windowState() & Qt.WindowState.WindowMinimized
    assert host.windowState() & Qt.WindowState.WindowMaximized
    assert "showNormal" not in host.calls
    assert host.handle.activated == 2
    assert owner.actions.loaded == ["c1"]


def test_notification_click_reopens_a_window_hidden_to_the_tray():
    host = ActivationHost(visible=False)
    owner = RoutingOwner([{"id": "c1", "messages": []}], host=host)
    event = completion_event({"id": "r1", "chat_id": "c1", "model": "qwen"})

    owner._open_notified_chat(event)

    assert "show" in host.calls
    assert host.handle.activated == 2


def test_product_state_exposes_the_activation_primitives():
    window = ActivationHost()
    state = ProductState(window)

    assert callable(state.windowState)
    assert callable(state.setWindowState)
    assert callable(state.windowHandle)
    assert callable(state.winId)
    assert callable(state.show)
    assert callable(state.isVisible)


def test_notification_click_uses_a_direct_x11_activation_request(monkeypatch):
    from skynet.ui.product import notifications

    requested = []
    monkeypatch.setattr(
        notifications, "request_x11_activation",
        lambda window_id: requested.append(window_id) or True)
    monkeypatch.setattr(
        notifications, "QGuiApplication",
        type("X11", (), {"platformName": staticmethod(lambda: "xcb")}))

    def unexpected(name):
        raise AssertionError(f"unexpected helper lookup: {name}")

    monkeypatch.setattr(notifications.shutil, "which", unexpected)

    host = ActivationHost(window_id=123)
    owner = RoutingOwner([{"id": "c1", "messages": []}], host=host)
    event = completion_event({"id": "r1", "chat_id": "c1", "model": "qwen"})

    owner._open_notified_chat(event)

    assert requested == [123, 123]


def test_x11_activation_is_skipped_without_an_x11_display(monkeypatch):
    from skynet.ui.shared import window_activation

    monkeypatch.setattr(window_activation, "_x11_display", lambda: None)

    assert window_activation.request_x11_activation(123) is False


def test_ephemeral_notifications_are_closed_after_their_display_window(qapp, qtbot):
    service = NotificationService(record=lambda *_: None)
    backend = FakeBackend()
    service._handle_backends["handle"] = backend

    service._arm_expiry("handle", 1)

    qtbot.waitUntil(lambda: backend.closed == ["handle"], timeout=1000)


def test_replacement_retires_the_previous_activation_callback(monkeypatch):
    from skynet.ui.notifications import command_backend

    monkeypatch.setattr(command_backend, "QProcess", FakeProcess)
    backend = command_backend.CommandBackend(program="/usr/bin/notify-send")
    backend.available = lambda: True
    activated = []
    first = completion_event({"id": "r1", "chat_id": "c1", "model": "qwen"})
    second = completion_event({"id": "r2", "chat_id": "c1", "model": "qwen"})

    first_handle = backend.notify(
        first, DeliveryPlan.from_event(first), lambda: activated.append("r1"))
    first_process = backend._processes[first_handle].process
    first_process.stdout = b"41\n"
    backend._read_stdout(first_process)

    second_handle = backend.notify(
        second, DeliveryPlan.from_event(second), lambda: activated.append("r2"))
    second_process = backend._processes[second_handle].process
    assert first_process.terminated is True

    # Both processes were given the same daemon id; only the current owner may
    # answer a click, otherwise a multi-turn chat jumps back to an older reply.
    second_process.stdout = b"41\n"
    backend._read_stdout(second_process)
    backend._finished(first_process, 0)
    assert activated == []

    second_process.stdout = b"default\n"
    backend._finished(second_process, 0)
    assert activated == ["r2"]


def test_replacement_without_a_daemon_id_keeps_the_previous_alert_clickable(monkeypatch):
    from skynet.ui.notifications import command_backend

    monkeypatch.setattr(command_backend, "QProcess", FakeProcess)
    backend = command_backend.CommandBackend(program="/usr/bin/notify-send")
    backend.available = lambda: True
    activated = []
    first = completion_event({"id": "r1", "chat_id": "c1", "model": "qwen"})
    second = completion_event({"id": "r2", "chat_id": "c1", "model": "qwen"})

    first_handle = backend.notify(
        first, DeliveryPlan.from_event(first), lambda: activated.append("r1"))
    first_process = backend._processes[first_handle].process

    # notify-send can withhold its id until the process exits (stdio is fully
    # buffered when it writes to a pipe). The new alert then cannot replace the
    # older one, so terminating the older process would leave a visible alert
    # that no longer responds to a click.
    second_handle = backend.notify(
        second, DeliveryPlan.from_event(second), lambda: activated.append("r2"))
    second_process = backend._processes[second_handle].process

    assert first_process.terminated is False
    assert "-r" not in second_process.arguments

    first_process.stdout = b"41\ndefault\n"
    backend._finished(first_process, 0)
    assert activated == ["r1"]


def test_auto_detected_notify_send_is_line_buffered(monkeypatch):
    from skynet.ui.notifications import command_backend

    monkeypatch.setattr(
        command_backend.shutil, "which",
        lambda name: {"notify-send": "/usr/bin/notify-send",
                      "stdbuf": "/usr/bin/stdbuf"}.get(name))

    auto = command_backend.CommandBackend()
    assert auto._launcher == ["/usr/bin/stdbuf", "-oL", "/usr/bin/notify-send"]

    explicit = command_backend.CommandBackend(program="/usr/bin/notify-send")
    assert explicit._launcher == ["/usr/bin/notify-send"]


def test_superseded_handle_is_forgotten_without_closing_the_new_alert(qapp):
    service = NotificationService(record=lambda *_: None)
    backend = FakeBackend()
    event = completion_event({"id": "r1", "chat_id": "c1", "model": "qwen"})
    service._handle_backends["old"] = backend
    service._deliveries["old"] = (event, lambda: None)
    service._arm_expiry("old", 1000)

    service._superseded("old")

    assert "old" not in service._handle_backends
    assert "old" not in service._deliveries
    assert "old" not in service._expiry_timers
    assert backend.closed == []

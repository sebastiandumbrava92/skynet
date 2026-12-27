"""Client-side chrome covers the main window and every app-owned window."""

from __future__ import annotations

import pytest


def _open_window(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    return window


def _close_window(qtbot, window):
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def _assert_chromed(qtbot, widget, controls):
    from PySide6.QtCore import Qt

    qtbot.addWidget(widget)
    widget.show()
    qtbot.wait(20)
    chrome = getattr(widget, "_window_chrome", None)
    assert chrome is not None
    assert widget.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert chrome._controls == controls
    assert widget.layout().contentsMargins().top() >= 38
    assert chrome.title_bar.width() == widget.width()
    assert chrome.title_bar.isVisible()
    return chrome


def test_window_uses_client_side_title_bar(qtbot, profile_home):
    from PySide6.QtCore import Qt

    from skynet.ui.shared.window_chrome import WindowTitleBar

    window = _open_window(qtbot, profile_home)
    try:
        assert window.windowFlags() & Qt.WindowType.FramelessWindowHint
        bar = window.menuWidget()
        assert isinstance(bar, WindowTitleBar)
        assert window.window_chrome.title_bar is bar
        assert bar.isVisible()
        assert bar.height() > 0
        assert window.centralWidget().geometry().top() == bar.height()
    finally:
        _close_window(qtbot, window)


@pytest.mark.slow
def test_secondary_windows_get_full_chrome(qtbot, profile_home):
    from skynet.ui.file_viewer.window import FileViewerWindow
    from skynet.ui.inspector.window import InspectorWindow

    window = _open_window(qtbot, profile_home)
    try:
        for factory in (
            lambda: InspectorWindow(window, window),
            lambda: FileViewerWindow(window, window),
        ):
            child = factory()
            try:
                chrome = _assert_chromed(qtbot, child, "full")
                assert chrome.title_bar._maximize is not None
                assert chrome.title_bar._minimize is not None
            finally:
                child.close()
                qtbot.wait(20)
    finally:
        _close_window(qtbot, window)


def test_modal_dialog_gets_close_only_chrome(qtbot, profile_home):
    from skynet.ui.shared.widgets.dialogs import AboutDialog

    window = _open_window(qtbot, profile_home)
    dialog = AboutDialog(window)
    try:
        chrome = _assert_chromed(qtbot, dialog, "close")
        assert chrome.title_bar._maximize is None
        assert chrome.title_bar._minimize is None
    finally:
        dialog.close()
        _close_window(qtbot, window)


def test_platform_dialogs_keep_native_frames(qtbot, profile_home):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox

    window = _open_window(qtbot, profile_home)
    box = QMessageBox(window)
    box.setText("Native")
    try:
        qtbot.addWidget(box)
        box.show()
        qtbot.wait(20)
        assert getattr(box, "_window_chrome", None) is None
        assert not box.windowFlags() & Qt.WindowType.FramelessWindowHint
    finally:
        box.close()
        _close_window(qtbot, window)


def _titlebar_events():
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    def event(kind, local, global_pos, button, buttons):
        return QMouseEvent(
            kind,
            QPointF(*local),
            QPointF(*global_pos),
            button,
            buttons,
            Qt.KeyboardModifier.NoModifier,
        )

    return event


def test_title_bar_starts_the_move_on_press_with_the_press_position(qtbot, monkeypatch):
    """The compositor must receive the press position, not the screen edge.

    ``QWindow.startSystemMove`` reports the pointer position at call time as
    the move origin. Deferring the call until a drag threshold is crossed can
    therefore hand the window manager an origin already on the screen edge, so
    the edge-crossing motion that arms top-edge tiling/maximize is lost. The
    title bar dispatches the move itself, at the press, with that position.
    """
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtWidgets import QWidget

    from skynet.ui.shared import window_chrome
    from skynet.ui.shared.window_chrome import WindowTitleBar

    class _FakeHandle:
        def __init__(self) -> None:
            self.calls = 0

        def startSystemMove(self) -> bool:
            self.calls += 1
            return True

    class _FakeWindow:
        def __init__(self) -> None:
            self.handle = _FakeHandle()

        def windowHandle(self):
            return self.handle

    starts: list[tuple[object, object]] = []

    def fake_start(window, press_global):
        starts.append((window, press_global))
        return True

    monkeypatch.setattr(window_chrome, "_x11_start_system_move", fake_start)

    event = _titlebar_events()
    host = QWidget()
    qtbot.addWidget(host)
    bar = WindowTitleBar(host)
    fake = _FakeWindow()
    bar.window = lambda: fake  # type: ignore[method-assign]

    bar.mousePressEvent(
        event(
            QEvent.Type.MouseButtonPress,
            (10, 10),
            (110, 110),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
        )
    )
    assert len(starts) == 1
    assert starts[0][0] is fake
    assert starts[0][1].x() == 110
    assert starts[0][1].y() == 110
    assert fake.handle.calls == 0


def test_x11_start_system_move_sends_ewmh_without_qt_cancel(qtbot, monkeypatch):
    """The move must use EWMH directly so Qt cannot cancel a side snap.

    Qt's ``startSystemMove`` emits ``_NET_WM_MOVERESIZE_CANCEL`` from its
    XInput2 slave-release path. Cinnamon/Muffin treats that cancel as ending
    the grab without committing the tile preview, so the window only snaps
    after another click. Sending the EWMH message ourselves keeps the press
    anchor and avoids the cancel message.
    """
    from PySide6.QtCore import QPoint

    from skynet.ui.shared import window_chrome

    class _FakeHandle:
        def __init__(self) -> None:
            self.calls = 0

        def startSystemMove(self) -> bool:
            self.calls += 1
            return True

    class _FakeWindow:
        def __init__(self) -> None:
            self.handle = _FakeHandle()

        def windowHandle(self):
            return self.handle

        def winId(self) -> int:
            return 42

        def devicePixelRatioF(self) -> float:
            return 1.0

    sent: list[tuple[int, int, list[int]]] = []

    class _FakeLib:
        def XDefaultRootWindow(self, display) -> int:
            return 7

        def XInternAtom(self, display, name, only_if_exists) -> int:
            assert name == b"_NET_WM_MOVERESIZE"
            return 99

        def XUngrabPointer(self, display, timestamp) -> int:
            return 1

        def XSendEvent(self, display, window, propagate, mask, event) -> int:
            message = event.contents
            sent.append((message.window, message.message_type, list(message.data)))
            return 1

        def XSync(self, display, discard) -> int:
            return 0

    fake = _FakeWindow()
    monkeypatch.setattr(window_chrome, "_x11_library", lambda: _FakeLib())
    monkeypatch.setattr(window_chrome, "_x11_display", lambda: object())
    monkeypatch.setattr(window_chrome, "_x11_pointer_state", lambda: (1 << 8, 100, 100))
    assert window_chrome._x11_start_system_move(fake, QPoint(100, 100)) is True
    assert fake.handle.calls == 0
    assert sent == [(42, 99, [100, 100, 8, 1, 1])]

    monkeypatch.setattr(window_chrome, "_x11_pointer_state", lambda: (0, 100, 100))
    assert window_chrome._x11_start_system_move(fake, QPoint(100, 100)) is None
    assert len(sent) == 1


def test_x11_synthetic_release_clears_qt_input_state(qtbot, monkeypatch):
    import ctypes

    from PySide6.QtCore import QPoint

    from skynet.ui.shared import window_chrome

    class _FakeWindow:
        def winId(self) -> int:
            return 42

        def devicePixelRatioF(self) -> float:
            return 2.0

        def mapFromGlobal(self, point):
            assert point == QPoint(50, 100)
            return QPoint(10, 20)

    sent = []

    class _FakeLib:
        def XDefaultRootWindow(self, display) -> int:
            return 7

        def XSendEvent(self, display, window, propagate, mask, event) -> int:
            release = event.contents
            sent.append(
                (
                    release.type,
                    release.window,
                    release.root,
                    release.x,
                    release.y,
                    release.x_root,
                    release.y_root,
                    release.state,
                    release.button,
                    release.same_screen,
                )
            )
            return 1

        def XSync(self, display, discard) -> int:
            return 0

    monkeypatch.setattr(window_chrome, "_x11_library", lambda: _FakeLib())
    monkeypatch.setattr(window_chrome, "_x11_display", lambda: ctypes.c_void_p(1234))
    monkeypatch.setattr(window_chrome, "_x11_pointer_state", lambda: (0, 100, 200))
    window_chrome._x11_send_button_release(_FakeWindow())
    assert sent == [(5, 42, 7, 20, 40, 100, 200, 0, 1, 1)]


def test_title_bar_releases_qt_button_after_a_compositor_move(qtbot, monkeypatch):
    """The compositor consumes the release; the watcher must restore Qt's state."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget

    from skynet.ui.shared import window_chrome
    from skynet.ui.shared.window_chrome import WindowTitleBar

    class _FakeApp:
        @staticmethod
        def mouseButtons():
            return Qt.MouseButton.LeftButton

    host = QWidget()
    qtbot.addWidget(host)
    bar = WindowTitleBar(host)
    released: list[object] = []
    monkeypatch.setattr(window_chrome, "_x11_pointer_state", lambda: (0, 10, 10))
    monkeypatch.setattr(
        window_chrome,
        "_x11_send_button_release",
        lambda window: released.append(window),
    )
    monkeypatch.setattr(window_chrome, "QApplication", _FakeApp)

    bar._move_watch.start()
    bar._watch_system_move()
    assert not bar._move_watch.isActive()
    assert released == [host]


def test_title_bar_falls_back_to_qt_when_x11_cannot_start(qtbot, monkeypatch):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtWidgets import QWidget

    from skynet.ui.shared import window_chrome
    from skynet.ui.shared.window_chrome import WindowTitleBar

    class _FakeHandle:
        def __init__(self) -> None:
            self.calls = 0

        def startSystemMove(self) -> bool:
            self.calls += 1
            return True

    class _FakeWindow:
        def __init__(self) -> None:
            self.handle = _FakeHandle()

        def windowHandle(self):
            return self.handle

    event = _titlebar_events()
    host = QWidget()
    qtbot.addWidget(host)
    bar = WindowTitleBar(host)
    fake = _FakeWindow()
    bar.window = lambda: fake  # type: ignore[method-assign]

    monkeypatch.setattr(window_chrome, "_x11_start_system_move", lambda *_: False)
    bar.mousePressEvent(
        event(
            QEvent.Type.MouseButtonPress,
            (10, 10),
            (110, 110),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
        )
    )
    assert fake.handle.calls == 1


def test_title_bar_does_not_start_after_the_button_was_released(qtbot, monkeypatch):
    """A stale event must not open a grab with no release.

    If the UI thread dispatches a press after the physical button was already
    released, starting a compositor move would leave Cinnamon with a grab that
    never sees a release button, freezing its full-screen snap preview.
    """
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtWidgets import QWidget

    from skynet.ui.shared import window_chrome
    from skynet.ui.shared.window_chrome import WindowTitleBar

    class _FakeHandle:
        def __init__(self) -> None:
            self.calls = 0

        def startSystemMove(self) -> bool:
            self.calls += 1
            return True

    class _FakeWindow:
        def __init__(self) -> None:
            self.handle = _FakeHandle()

        def windowHandle(self):
            return self.handle

    event = _titlebar_events()
    host = QWidget()
    qtbot.addWidget(host)
    bar = WindowTitleBar(host)
    fake = _FakeWindow()
    bar.window = lambda: fake  # type: ignore[method-assign]

    monkeypatch.setattr(window_chrome, "_x11_start_system_move", lambda *_: None)
    bar.mousePressEvent(
        event(
            QEvent.Type.MouseButtonPress,
            (10, 10),
            (110, 110),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
        )
    )
    assert fake.handle.calls == 0


def test_title_bar_nudges_the_pointer_at_the_top_edge(qtbot, monkeypatch):
    """A no-op motion keeps Cinnamon's tile preview armed during a slow grab."""
    from PySide6.QtWidgets import QWidget

    from skynet.ui.shared import window_chrome
    from skynet.ui.shared.window_chrome import WindowTitleBar

    nudges: list[bool] = []
    monkeypatch.setattr(window_chrome, "_x11_nudge_pointer", lambda: nudges.append(True))

    host = QWidget()
    qtbot.addWidget(host)
    bar = WindowTitleBar(host)

    monkeypatch.setattr(window_chrome, "_x11_pointer_state", lambda: (1 << 8, 900, 0))
    monkeypatch.setattr(window_chrome, "_pointer_is_at_a_screen_top", lambda _y: True)
    bar._watch_system_move()
    assert nudges == [True]

    monkeypatch.setattr(window_chrome, "_x11_pointer_state", lambda: (0, 900, 0))
    bar._move_watch.start()
    bar._watch_system_move()
    assert not bar._move_watch.isActive()
    assert len(nudges) == 1


def test_title_bar_watches_the_move_only_while_the_button_is_down(qtbot, monkeypatch):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtWidgets import QWidget

    from skynet.ui.shared import window_chrome
    from skynet.ui.shared.window_chrome import WindowTitleBar

    class _FakeHandle:
        def startSystemMove(self) -> bool:
            return True

    class _FakeWindow:
        def windowHandle(self):
            return _FakeHandle()

    event = _titlebar_events()
    host = QWidget()
    qtbot.addWidget(host)
    bar = WindowTitleBar(host)
    bar.window = lambda: _FakeWindow()  # type: ignore[method-assign]
    monkeypatch.setattr(window_chrome, "_x11_start_system_move", lambda *_: True)

    bar.mousePressEvent(
        event(
            QEvent.Type.MouseButtonPress,
            (10, 10),
            (110, 110),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
        )
    )
    assert bar._move_watch.isActive()

    bar.mouseReleaseEvent(
        event(
            QEvent.Type.MouseButtonRelease,
            (10, 10),
            (110, 110),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
        )
    )
    assert not bar._move_watch.isActive()


def test_pointer_cursor_returns_from_a_resize_grip(qtbot, profile_home):
    """Moving off a grip must restore the hovered widget's cursor."""
    from PySide6.QtCore import QPoint, Qt

    window = _open_window(qtbot, profile_home)
    try:
        chrome = window.window_chrome
        handle = window.windowHandle()
        grip = chrome._grips._top
        chrome._apply_pointer_cursor(
            window, grip.mapToGlobal(grip.rect().center()))
        assert handle.cursor().shape() == Qt.CursorShape.SizeVerCursor

        interior = QPoint(window.width() // 2, window.height() // 2)
        chrome._apply_pointer_cursor(window, window.mapToGlobal(interior))
        assert handle.cursor().shape() == Qt.CursorShape.ArrowCursor
    finally:
        _close_window(qtbot, window)


def test_pointer_motion_restores_the_cursor_left_by_a_resize_grip(
    qtbot, profile_home, monkeypatch
):
    """Native-window motion clears a grip cursor without relying on enter/leave.

    Enter/leave based updates can be skipped while a window is not active.
    The chrome watches the native window's motion events so leaving a grip
    still reasserts the cursor of the widget underneath.
    """
    from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QCursor, QMouseEvent

    window = _open_window(qtbot, profile_home)
    try:
        chrome = window.window_chrome
        handle = window.windowHandle()
        assert chrome._cursor_window is handle
        calls = []
        original = chrome._apply_pointer_cursor

        def track(window_arg, global_pos):
            calls.append(global_pos)
            original(window_arg, global_pos)

        monkeypatch.setattr(chrome, "_apply_pointer_cursor", track)
        # Simulate the grip having left the native window showing its shape.
        handle.setCursor(QCursor(Qt.CursorShape.SizeVerCursor))
        assert handle.cursor().shape() == Qt.CursorShape.SizeVerCursor

        interior = QPoint(window.width() // 2, window.height() // 2)
        global_pos = window.mapToGlobal(interior)
        event = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(interior),
            QPointF(global_pos),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QCoreApplication.sendEvent(handle, event)
        assert calls and calls[-1] == global_pos
        assert handle.cursor().shape() == Qt.CursorShape.ArrowCursor
    finally:
        _close_window(qtbot, window)


def test_maximize_hides_resize_grips(qtbot, profile_home):
    window = _open_window(qtbot, profile_home)
    try:
        chrome = window.window_chrome
        assert chrome._grips._top.isVisible()

        window.showMaximized()
        qtbot.wait(20)
        assert window.isMaximized()
        assert not chrome._grips._top.isVisible()
        assert chrome.title_bar._maximize._maximized

        window.showNormal()
        qtbot.wait(20)
        assert chrome._grips._top.isVisible()
        assert not chrome.title_bar._maximize._maximized
    finally:
        _close_window(qtbot, window)


def test_title_bar_tracks_the_window_title(qtbot, profile_home):
    window = _open_window(qtbot, profile_home)
    try:
        window.setWindowTitle("Release checklist — Skynet")
        label = window.window_chrome.title_bar._title
        assert label._full == "Release checklist — Skynet"
        assert label.text() == "Release checklist — Skynet"
    finally:
        _close_window(qtbot, window)


def test_toast_does_not_replace_the_title_bar(qtbot, profile_home):
    window = _open_window(qtbot, profile_home)
    try:
        bar = window.window_chrome.title_bar
        window.toast.show_message("Saved")
        qtbot.wait(20)
        assert window.menuWidget() is bar
        assert bar.isVisible()
    finally:
        _close_window(qtbot, window)

"""Client-side window chrome shared by every Skynet window.

Native decorations are painted by the compositor and follow the desktop
theme, so the active Skynet accent can never reach them. This module replaces
the native frame with a title bar painted from the live theme tokens while
delegating moving, resizing, snapping, and maximizing back to the compositor
through EWMH on X11 (with ``QWindow.startSystemMove``/``startSystemResize``
fallbacks) and Qt's system resize handles.

Call :func:`install_window_chrome` once per top-level window, after its root
layout exists. ``QMainWindow`` places the bar as its menu widget; any other
window (dialogs, secondary windows) gets a full-width overlay bar and a
matching top margin on its root layout, so no per-window restructuring is
needed. Windows without minimise/maximise hints get a close-only bar. Pass
``auto_size=True`` for dialogs that rely on their size hint, so the bar does
not squeeze their content.

``SKYNET_NATIVE_FRAME=1`` skips installation everywhere and restores the
compositor frame for comparison.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys
import weakref

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QCursor,
    QGuiApplication,
    QMouseEvent,
    QPainter,
    QPen,
    QWindow,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QSizePolicy,
    QWidget,
)

from skynet.ui.shared.theme import color

TITLEBAR_HEIGHT = 38
TITLEBAR_ACCENT_HEIGHT = 2
CONTROL_WIDTH = 34
CONTROL_HEIGHT = 26
CONTROL_SPACING = 2
CONTROL_MARGIN = 6
GRIP_THICKNESS = 5
CORNER_SIZE = 11

# _NET_WM_MOVERESIZE constants (EWMH).
_X11_MOVERESIZE_MOVE = 8
_X11_BUTTON_RELEASE = 5
# _NET_WM_MOVERESIZE pointer-mask bit for the primary mouse button.
_X11_BUTTON1_MASK = 1 << 8
_X11_SUBSTRUCTURE_EVENT_MASK = (1 << 20) | (1 << 19)


class _XClientMessageEvent(ctypes.Structure):
    """The Xlib ``XClientMessageEvent`` layout used by ``XSendEvent``."""

    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("message_type", ctypes.c_ulong),
        ("format", ctypes.c_int),
        ("data", ctypes.c_long * 5),
    ]


class _XButtonEvent(ctypes.Structure):
    """The Xlib ``XButtonEvent`` prefix used to synthesize a release."""

    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("root", ctypes.c_ulong),
        ("subwindow", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("x_root", ctypes.c_int),
        ("y_root", ctypes.c_int),
        ("state", ctypes.c_uint),
        ("button", ctypes.c_uint),
        ("same_screen", ctypes.c_int),
    ]


# XEvent is a 24-long union; keep the full size when casting to XButtonEvent.
_XEventBuffer = ctypes.c_long * 24


_X11_LIBRARY: ctypes.CDLL | None = None
_X11_LOOKED_UP = False


def _x11_library() -> ctypes.CDLL | None:
    """Load libX11 once, with the prototypes needed for a movable press."""
    global _X11_LIBRARY, _X11_LOOKED_UP
    if _X11_LOOKED_UP:
        return _X11_LIBRARY
    _X11_LOOKED_UP = True
    if not sys.platform.startswith("linux"):
        return None
    name = ctypes.util.find_library("X11")
    if not name:
        return None
    try:
        lib = ctypes.CDLL(name)
        lib.XUngrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        lib.XUngrabPointer.restype = ctypes.c_int
        lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        lib.XInternAtom.restype = ctypes.c_ulong
        lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        lib.XDefaultRootWindow.restype = ctypes.c_ulong
        lib.XSendEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_long,
            ctypes.c_void_p,
        ]
        lib.XSendEvent.restype = ctypes.c_int
        lib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.XSync.restype = ctypes.c_int
        lib.XQueryPointer.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint),
        ]
        lib.XQueryPointer.restype = ctypes.c_int
        lib.XWarpPointer.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_int,
        ]
        lib.XWarpPointer.restype = ctypes.c_int
        lib.XFlush.argtypes = [ctypes.c_void_p]
        lib.XFlush.restype = ctypes.c_int
    except (AttributeError, OSError):
        return None
    _X11_LIBRARY = lib
    return lib


def _x11_display() -> ctypes.c_void_p | None:
    """Return the Xlib display pointer for the running Qt application."""
    app = QApplication.instance()
    if not isinstance(app, QApplication) or app.platformName() != "xcb":
        return None
    native = app.nativeInterface()
    get_display = getattr(native, "display", None)
    if not callable(get_display):
        return None
    raw = get_display()
    return ctypes.c_void_p(int(raw)) if raw else None


def _x11_pointer_state() -> tuple[int, int, int] | None:
    """Return ``(button_mask, root_x, root_y)`` for the X11 pointer."""
    lib = _x11_library()
    display = _x11_display()
    if lib is None or display is None:
        return None
    root = lib.XDefaultRootWindow(display)
    button_mask = ctypes.c_uint(0)
    root_return = ctypes.c_ulong()
    child_return = ctypes.c_ulong()
    root_x = ctypes.c_int()
    root_y = ctypes.c_int()
    win_x = ctypes.c_int()
    win_y = ctypes.c_int()
    if not lib.XQueryPointer(
        display,
        root,
        ctypes.byref(root_return),
        ctypes.byref(child_return),
        ctypes.byref(root_x),
        ctypes.byref(root_y),
        ctypes.byref(win_x),
        ctypes.byref(win_y),
        ctypes.byref(button_mask),
    ):
        return None
    return button_mask.value, root_x.value, root_y.value


def _pointer_is_at_a_screen_top(root_y: int) -> bool:
    """Whether the X11 root pointer y is on the top edge of its screen."""
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return False
    for screen in app.screens():
        geometry = screen.geometry()
        ratio = float(screen.devicePixelRatio() or 1.0)
        top = round(geometry.top() * ratio)
        bottom = round((geometry.top() + geometry.height()) * ratio)
        if top - 2 <= root_y < bottom:
            return root_y <= top + 2
    return False


def _x11_nudge_pointer() -> None:
    """Warp the pointer one pixel and back to emit a motion event.

    Cinnamon/Muffin arms its tile preview from pointer motion received *after*
    its grab begins. If the grab only begins once the pointer has already
    reached the top edge, releasing can show the preview without committing
    the tile/maximize, leaving the preview frozen on screen. A no-op motion
    supplies the event the window manager missed; the net pointer position is
    unchanged.
    """
    state = _x11_pointer_state()
    if state is None:
        return
    mask, x, y = state
    if not mask & _X11_BUTTON1_MASK:
        return
    lib = _x11_library()
    display = _x11_display()
    if lib is None or display is None:
        return
    root = lib.XDefaultRootWindow(display)
    lib.XWarpPointer(display, 0, root, 0, 0, 0, 0, x + 1, y)
    lib.XWarpPointer(display, 0, root, 0, 0, 0, 0, x, y)
    lib.XFlush(display)


def _x11_start_system_move(window: QWidget, press_global: QPoint) -> bool | None:
    """Start a compositor move anchored at the original button press.

    Sending EWMH ``_NET_WM_MOVERESIZE`` ourselves keeps the button-press
    position as the move origin, so the window manager receives the full drag
    gesture and arms edge snapping even for a short flick to an edge. It also
    avoids ``QWindow.startSystemMove``'s ``_NET_WM_MOVERESIZE_CANCEL`` on
    release: Qt emits that cancel from its XInput2 slave-release path, and
    Cinnamon/Muffin handles it by ending the grab without committing the side
    tile preview, so the window does not snap until the next click.

    Qt's own button state is recovered by :func:`_x11_send_button_release`
    once the physical button is released, because the compositor's grab
    consumes the release that Qt would otherwise use to clear it.

    Returns ``True`` when the request was sent, ``False`` when the platform
    cannot handle it (callers should fall back to Qt), and ``None`` when the
    physical button has already been released (the gesture is over; starting a
    move now would leave a pointer grab with no release and a frozen preview).
    """
    lib = _x11_library()
    display = _x11_display()
    if lib is None or display is None:
        return False

    # Qt may dispatch a press or motion event that was queued before the
    # physical button release. Asking the server avoids starting a grab that
    # will never see a matching release (which leaves Cinnamon's preview stuck).
    state = _x11_pointer_state()
    if state is None:
        return False
    if not state[0] & _X11_BUTTON1_MASK:
        return None

    root = lib.XDefaultRootWindow(display)
    ratio = float(window.devicePixelRatioF() or 1.0)
    event = _XClientMessageEvent()
    event.type = 33  # ClientMessage
    event.window = int(window.winId())
    event.message_type = lib.XInternAtom(display, b"_NET_WM_MOVERESIZE", 0)
    event.format = 32
    event.data[0] = round(press_global.x() * ratio)
    event.data[1] = round(press_global.y() * ratio)
    event.data[2] = _X11_MOVERESIZE_MOVE
    event.data[3] = 1  # Button1
    event.data[4] = 1  # application source

    # Release Qt's implicit pointer grab so the window manager can take over.
    lib.XUngrabPointer(display, 0)
    lib.XSendEvent(
        display,
        root,
        0,
        _X11_SUBSTRUCTURE_EVENT_MASK,
        ctypes.pointer(event),
    )
    lib.XSync(display, 0)
    return True


def _x11_send_button_release(window: QWidget) -> None:
    """Deliver the compositor-consumed release to Qt's input state.

    During a system move the compositor grabs the pointer, so Qt never sees
    the physical button release. Without this synthetic release the left
    button stays down in Qt's input state and blocks hover until the next
    click inside the window.
    """
    lib = _x11_library()
    display = _x11_display()
    if lib is None or display is None:
        return
    state = _x11_pointer_state()
    if state is None:
        return
    _mask, root_x, root_y = state
    ratio = float(window.devicePixelRatioF() or 1.0)
    global_pos = QPoint(round(root_x / ratio), round(root_y / ratio))
    local = window.mapFromGlobal(global_pos)
    buffer = _XEventBuffer()
    event_ptr = ctypes.cast(buffer, ctypes.POINTER(_XButtonEvent))
    event = event_ptr.contents
    event.type = _X11_BUTTON_RELEASE
    event.serial = 0
    event.send_event = 1
    event.display = display
    event.window = int(window.winId())
    event.root = lib.XDefaultRootWindow(display)
    event.subwindow = 0
    event.time = 0
    event.x = round(local.x() * ratio)
    event.y = round(local.y() * ratio)
    event.x_root = root_x
    event.y_root = root_y
    event.state = 0
    event.button = 1  # Button1
    event.same_screen = 1
    lib.XSendEvent(display, int(window.winId()), 0, 0, event_ptr)
    lib.XSync(display, 0)


class _ElidedLabel(QLabel):
    """A centre-aligned label that elides instead of squeezing the layout."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full = ""
        self._ink = ""
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(60)
        # Let the title bar own the drag hit-test.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._apply_style()

    def set_ink(self, ink: str) -> None:
        """Set the text colour; a widget sheet is needed to beat the app QSS."""
        if ink == self._ink:
            return
        self._ink = str(ink)
        self._apply_style()

    def _apply_style(self) -> None:
        self.setStyleSheet(
            "background: transparent; border: none;"
            f"color: {self._ink or color('text')};"
            "font-size: 12px; font-weight: 600;"
        )

    def set_full_text(self, text: str) -> None:
        self._full = str(text or "")
        self.setAccessibleName(self._full)
        self._elide()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        width = max(0, self.width() - 4)
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, width))


class _WindowControl(QAbstractButton):
    """A painted minimise/maximise/close button for the title bar."""

    def __init__(self, kind: str, tooltip: str, parent: QWidget) -> None:
        super().__init__(parent)
        self._kind = kind
        self._maximized = False
        self.setFixedSize(CONTROL_WIDTH, CONTROL_HEIGHT)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_maximized(self, maximized: bool) -> None:
        if self._maximized == maximized:
            return
        self._maximized = maximized
        if self._kind == "maximize":
            label = "Restore window" if maximized else "Maximize window"
            self.setToolTip(label)
            self.setAccessibleName(label)
            self.update()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        body = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        hovered = self.underMouse() or self.isDown()
        close = self._kind == "close"
        danger = close and hovered
        if hovered:
            background = color("danger_bg") if danger else color("surface_hover")
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(background))
            painter.drawRoundedRect(body, 6, 6)
        ink = color("danger") if danger else (color("text") if hovered else color("text_muted"))
        pen = QPen(QColor(ink), 1.25)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        self._paint_glyph(painter, body)
        painter.end()

    def _paint_glyph(self, painter: QPainter, body: QRectF) -> None:
        cx, cy = body.center().x(), body.center().y()
        if self._kind == "minimize":
            painter.drawLine(QPointF(cx - 4.5, cy), QPointF(cx + 4.5, cy))
        elif self._kind == "maximize":
            if self._maximized:
                painter.drawLine(QPointF(cx - 4.5, cy + 3.5), QPointF(cx - 4.5, cy - 4.5))
                painter.drawLine(QPointF(cx - 4.5, cy - 4.5), QPointF(cx + 3.5, cy - 4.5))
                painter.drawRoundedRect(QRectF(cx - 2.0, cy - 2.0, 7.0, 7.0), 1.2, 1.2)
            else:
                painter.drawRoundedRect(QRectF(cx - 4.0, cy - 4.0, 8.0, 8.0), 1.2, 1.2)
        else:
            painter.drawLine(QPointF(cx - 4.0, cy - 4.0), QPointF(cx + 4.0, cy + 4.0))
            painter.drawLine(QPointF(cx + 4.0, cy - 4.0), QPointF(cx - 4.0, cy + 4.0))


class WindowTitleBar(QWidget):
    """Theme-coloured replacement for the compositor-drawn caption."""

    def __init__(self, window: QWidget, *, controls: str = "full") -> None:
        super().__init__(window)
        self._controls = controls
        self._active = False
        self._maximized = False
        self._move_watch = QTimer(self)
        self._move_watch.setInterval(25)
        self._move_watch.timeout.connect(self._watch_system_move)
        self.setObjectName("windowTitleBar")
        self.setFixedHeight(TITLEBAR_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        full = controls == "full"
        count = 3 if full else 1
        controls_width = CONTROL_WIDTH * count + CONTROL_SPACING * (count - 1)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(CONTROL_MARGIN, 0, CONTROL_MARGIN, 0)
        layout.setSpacing(CONTROL_SPACING)
        # Mirror the control cluster on the left so the title is centred.
        layout.addSpacing(controls_width)

        self._title = _ElidedLabel(self)
        self._title.set_full_text(window.windowTitle())
        layout.addWidget(self._title, 1)

        self._minimize: _WindowControl | None = None
        self._maximize: _WindowControl | None = None
        if full:
            self._minimize = _WindowControl("minimize", "Minimize", self)
            self._maximize = _WindowControl("maximize", "Maximize window", self)
            self._minimize.clicked.connect(self._minimize_window)
            self._maximize.clicked.connect(self._toggle_maximized)
        self._close = _WindowControl("close", "Close window", self)
        self._close.clicked.connect(self._close_window)

        controls_widget = QWidget(self)
        control_layout = QHBoxLayout(controls_widget)
        control_layout.setContentsMargins(0, 0, 0, 0)
        control_layout.setSpacing(CONTROL_SPACING)
        for button in self._buttons():
            control_layout.addWidget(button)
        layout.addWidget(controls_widget)

        window.windowTitleChanged.connect(self._title.set_full_text)
        self.set_active(window.isActiveWindow())
        self.set_maximized(window.isMaximized())

    def _buttons(self) -> tuple[_WindowControl, ...]:
        buttons = [self._close]
        if self._maximize is not None:
            buttons.append(self._maximize)
        if self._minimize is not None:
            buttons.append(self._minimize)
        return tuple(reversed(buttons))

    # -- state ----------------------------------------------------------
    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self._title.set_ink(color("text") if self._active else color("text_faint"))
        self.update()

    def set_maximized(self, maximized: bool) -> None:
        self._maximized = bool(maximized)
        if self._maximize is not None:
            self._maximize.set_maximized(self._maximized)
        self.update()

    def refresh(self) -> None:
        window = self.window()
        if window is None:
            return
        self.set_active(window.isActiveWindow())
        self.set_maximized(window.isMaximized())
        for button in self._buttons():
            button.update()

    def refresh_theme(self) -> None:
        self.refresh()

    def changeEvent(self, event) -> None:
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            title = getattr(self, "_title", None)
            if title is not None:
                title.set_ink(color("text") if self._active else color("text_faint"))
                for button in self._buttons():
                    button.update()
                self.update()
        super().changeEvent(event)

    # -- painting -------------------------------------------------------
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(color("sidebar")))
        # The accent rail sits under the bar, separating it from the content.
        if self._active:
            painter.fillRect(
                QRect(
                    0,
                    self.height() - TITLEBAR_ACCENT_HEIGHT,
                    self.width(),
                    TITLEBAR_ACCENT_HEIGHT,
                ),
                QColor(color("accent")),
            )
        else:
            painter.fillRect(
                self.rect().adjusted(0, self.height() - 1, 0, 0), QColor(color("border"))
            )
        painter.end()

    # -- interaction ----------------------------------------------------
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            # Begin the compositor move on the press, anchored at the press
            # position. Deferring the request until a drag threshold is crossed
            # makes Qt report the *current* pointer position as the origin; a
            # short flick can then reach the top edge before the request, so
            # the window manager has no edge-crossing motion to arm its
            # tiling/maximize preview. Starting now also beats a fast release,
            # which would otherwise leave the manager with a grab that never
            # sees a release (and a frozen snap preview).
            window = self.window()
            handle = window.windowHandle() if window is not None else None
            started: bool | None = False
            if window is not None:
                started = _x11_start_system_move(window, event.globalPosition().toPoint())
            if started is False and handle is not None:
                # Wayland (or an X server without EWMH support): let Qt
                # dispatch the move instead.
                handle.startSystemMove()
            if started is True:
                self._move_watch.start()
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._show_window_menu(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._move_watch.stop()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._move_watch.stop()
            if self._maximize is not None:
                self._toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _watch_system_move(self) -> None:
        """Keep the compositor's edge preview armed while a drag is active.

        Cinnamon/Muffin starts its grab asynchronously. If the pointer is
        already at the top edge when the grab begins, no further motion reaches
        the window manager, so releasing shows the preview but never commits
        it (the blue shadow freezes). Give it a no-op motion at the top edge.
        """
        state = _x11_pointer_state()
        if state is None:
            self._move_watch.stop()
            return
        mask, _root_x, root_y = state
        if not mask & _X11_BUTTON1_MASK:
            window = self.window()
            if window is not None and QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
                _x11_send_button_release(window)
            self._move_watch.stop()
            return
        if _pointer_is_at_a_screen_top(root_y):
            _x11_nudge_pointer()

    def _minimize_window(self) -> None:
        window = self.window()
        if window is not None:
            window.showMinimized()

    def _close_window(self) -> None:
        window = self.window()
        if window is not None:
            window.close()

    def _toggle_maximized(self) -> None:
        window = self.window()
        if window is None:
            return
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()

    def _show_window_menu(self, global_pos: QPoint) -> None:
        window = self.window()
        if window is None:
            return
        menu = QMenu(self)
        if self._minimize is not None:
            menu.addAction("Minimize", window.showMinimized)
            menu.addAction(
                "Restore" if window.isMaximized() else "Maximize",
                self._toggle_maximized,
            )
            menu.addSeparator()
        menu.addAction("Close", window.close)
        menu.exec(global_pos)


class _ResizeGrip(QWidget):
    """Invisible border strip that hands resizing to the compositor."""

    def __init__(self, window: QWidget, edges: Qt.Edge, cursor: Qt.CursorShape) -> None:
        super().__init__(window)
        self._edges = edges
        self.setCursor(cursor)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            window = self.window()
            handle = window.windowHandle() if window is not None else None
            if handle is not None and handle.startSystemResize(self._edges):
                event.accept()
                return
        super().mousePressEvent(event)


class _ResizeGrips:
    """Position eight grips around the window edge."""

    def __init__(self, window: QWidget) -> None:
        self._window_ref = weakref.ref(window)
        edge = Qt.Edge
        shape = Qt.CursorShape
        self._grips = [
            _ResizeGrip(window, edge.TopEdge, shape.SizeVerCursor),
            _ResizeGrip(window, edge.BottomEdge, shape.SizeVerCursor),
            _ResizeGrip(window, edge.LeftEdge, shape.SizeHorCursor),
            _ResizeGrip(window, edge.RightEdge, shape.SizeHorCursor),
            _ResizeGrip(window, edge.TopEdge | edge.LeftEdge, shape.SizeFDiagCursor),
            _ResizeGrip(window, edge.TopEdge | edge.RightEdge, shape.SizeBDiagCursor),
            _ResizeGrip(window, edge.BottomEdge | edge.LeftEdge, shape.SizeBDiagCursor),
            _ResizeGrip(window, edge.BottomEdge | edge.RightEdge, shape.SizeFDiagCursor),
        ]
        top, bottom, left, right = (self._grips[index] for index in range(4))
        self._top, self._bottom, self._left, self._right = (top, bottom, left, right)

    def relayout(self) -> None:
        window = self._window_ref()
        if window is None:
            return
        width = max(0, window.width())
        height = max(0, window.height())
        thickness, corner = GRIP_THICKNESS, CORNER_SIZE
        self._top.setGeometry(0, 0, width, thickness)
        self._bottom.setGeometry(0, height - thickness, width, thickness)
        self._left.setGeometry(0, 0, thickness, height)
        self._right.setGeometry(width - thickness, 0, thickness, height)
        corner_rects = (
            (0, 0, corner, corner),
            (width - corner, 0, corner, corner),
            (0, height - corner, corner, corner),
            (width - corner, height - corner, corner, corner),
        )
        for grip, rect in zip(self._grips[4:], corner_rects, strict=False):
            grip.setGeometry(*rect)
        for grip in self._grips:
            if grip.isVisible():
                grip.raise_()

    def set_enabled(self, enabled: bool) -> None:
        for grip in self._grips:
            grip.setVisible(enabled)
        if enabled:
            self.relayout()


class WindowChrome(QObject):
    """Frameless chrome owned by one top-level window."""

    def __init__(
        self,
        window: QWidget,
        *,
        controls: str | None = None,
        auto_size: bool = False,
    ) -> None:
        super().__init__(window)
        self._window_ref = weakref.ref(window)
        self._overlay = not isinstance(window, QMainWindow)
        self._auto_size_done = not auto_size
        self._cursor_window: QWindow | None = None
        self._pointer_on_grip = False
        if controls is None:
            flags = window.windowFlags()
            window_like = isinstance(window, QMainWindow) or bool(
                flags
                & (Qt.WindowType.WindowMinimizeButtonHint | Qt.WindowType.WindowMaximizeButtonHint)
            )
            controls = "full" if window_like else "close"
        self._controls = controls

        was_visible = window.isVisible()
        was_maximized = window.isMaximized()
        was_minimized = window.isMinimized()
        was_fullscreen = window.isFullScreen()
        window.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)

        self.title_bar = WindowTitleBar(window, controls=controls)
        if isinstance(window, QMainWindow):
            window.setMenuWidget(self.title_bar)
        else:
            layout = window.layout()
            if layout is not None:
                margins = layout.contentsMargins()
                layout.setContentsMargins(
                    margins.left(),
                    margins.top() + TITLEBAR_HEIGHT,
                    margins.right(),
                    margins.bottom(),
                )
            self.title_bar.setParent(window)
            self._position_title_bar(window)

        self._grips = _ResizeGrips(window)
        window.installEventFilter(self)
        self._grips.relayout()
        self.sync(window)
        if was_visible:
            if was_fullscreen:
                window.showFullScreen()
            elif was_minimized:
                window.showMinimized()
            elif was_maximized:
                window.showMaximized()
            else:
                window.show()

    def _position_title_bar(self, window: QWidget) -> None:
        if self._overlay:
            self.title_bar.setGeometry(0, 0, window.width(), TITLEBAR_HEIGHT)
            self.title_bar.raise_()

    def refresh(self) -> None:
        self.title_bar.refresh()

    def _auto_size_once(self) -> None:
        """Size an auto-sized dialog once, after its content is polished."""
        if self._auto_size_done:
            return
        self._auto_size_done = True
        window = self._window_ref()
        if window is None or not self._overlay or not window.isVisible():
            return
        window.adjustSize()
        layout = window.layout()
        if layout is not None and layout.hasHeightForWidth():
            needed = layout.heightForWidth(window.width())
            if needed > window.height():
                window.resize(window.width(), needed)

    def sync(self, window: QWidget | None = None) -> None:
        window = window or self._window_ref()
        if window is None:
            return
        self._attach_cursor_filter(window)
        fullscreen = window.isFullScreen()
        self.title_bar.setVisible(not fullscreen)
        self.title_bar.refresh()
        if self._overlay:
            self._position_title_bar(window)
        resizable = (
            window.isVisible()
            and not fullscreen
            and not window.isMinimized()
            and not window.isMaximized()
        )
        self._grips.set_enabled(resizable)
        if resizable:
            self._grips.relayout()
        else:
            # The grips disappear on maximize/fullscreen. Do not leave their
            # resize cursor behind if the pointer was resting on one.
            self._reset_pointer_cursor(window)

    def _attach_cursor_filter(self, window: QWidget) -> None:
        """Watch the native window's pointer events for cursor tracking."""
        handle = window.windowHandle()
        if handle is self._cursor_window:
            return
        previous, self._cursor_window = self._cursor_window, handle
        self._pointer_on_grip = False
        if previous is not None:
            try:
                previous.removeEventFilter(self)
            except RuntimeError:
                pass  # The old native window is already gone.
        if handle is not None:
            handle.installEventFilter(self)

    def _cursor_target(self, window: QWidget, global_pos: QPoint) -> QWidget | None:
        """Return the widget that the cursor should follow, if any."""
        local = window.mapFromGlobal(global_pos)
        if not window.rect().contains(local):
            return None
        target = window.childAt(local)
        if target is None:
            return window
        # Mirror Qt's handling of disabled widgets: use the nearest enabled
        # ancestor instead of the cursor set on the disabled widget.
        while target is not None and not target.isEnabled() and not target.isWindow():
            target = target.parentWidget()
        return target or window

    def _apply_pointer_cursor(self, window: QWidget, global_pos: QPoint) -> None:
        """Reassert the hover cursor for the widget under the pointer.

        Qt normally derives the native window cursor from enter/leave events.
        An inactive window can miss that update, which leaves the resize
        cursor from a ``_ResizeGrip`` stuck after the pointer moves back into
        the title bar or content. Resolve the cursor from the hovered widget
        on every motion so it cannot outlive the grip.
        """
        if QGuiApplication.overrideCursor() is not None:
            return
        target = self._cursor_target(window, global_pos)
        if target is None:
            return
        handle = window.windowHandle()
        if handle is None:
            return
        cursor = target.cursor()
        on_grip = isinstance(target, _ResizeGrip)
        changed = handle.cursor().shape() != cursor.shape()
        if not changed and on_grip == self._pointer_on_grip:
            return
        leaving_grip = self._pointer_on_grip and not on_grip
        self._pointer_on_grip = on_grip
        if leaving_grip and not changed:
            # Force the update: Qt's cache may already claim the new shape
            # while the platform cursor still shows the resize shape.
            handle.unsetCursor()
        handle.setCursor(cursor)

    def _reset_pointer_cursor(self, window: QWidget) -> None:
        self._pointer_on_grip = False
        if QGuiApplication.overrideCursor() is not None:
            return
        handle = window.windowHandle()
        if handle is None or handle.cursor().shape() == Qt.CursorShape.ArrowCursor:
            return
        handle.setCursor(QCursor(Qt.CursorShape.ArrowCursor))

    def eventFilter(self, watched, event) -> bool:
        window = self._window_ref()
        if window is None:
            return super().eventFilter(watched, event)
        if self._cursor_window is not None and watched is self._cursor_window:
            kind = event.type()
            if kind == QEvent.Type.MouseMove:
                if event.buttons() == Qt.MouseButton.NoButton:
                    self._apply_pointer_cursor(
                        window, event.globalPosition().toPoint())
            elif kind == QEvent.Type.Enter:
                self._apply_pointer_cursor(
                    window, event.globalPosition().toPoint())
            elif kind == QEvent.Type.Leave:
                self._reset_pointer_cursor(window)
            elif kind in (
                QEvent.Type.WindowActivate,
                QEvent.Type.WindowDeactivate,
            ):
                self._apply_pointer_cursor(window, QCursor.pos())
            return super().eventFilter(watched, event)
        kind = event.type()
        if kind == QEvent.Type.WinIdChange:
            self._attach_cursor_filter(window)
        if kind == QEvent.Type.Resize:
            if self._overlay:
                self._position_title_bar(window)
            self._grips.relayout()
        elif kind in (
            QEvent.Type.WindowStateChange,
            QEvent.Type.Show,
            QEvent.Type.Hide,
        ):
            self.sync(window)
            if kind == QEvent.Type.Show and not self._auto_size_done:
                QTimer.singleShot(0, self._auto_size_once)
        elif kind in (
            QEvent.Type.ActivationChange,
            QEvent.Type.WindowActivate,
            QEvent.Type.WindowDeactivate,
        ):
            self.title_bar.set_active(window.isActiveWindow())
        return super().eventFilter(watched, event)


_LIVE_CHROME: dict[int, WindowChrome] = {}


def install_window_chrome(
    window: QWidget,
    *,
    controls: str | None = None,
    auto_size: bool = False,
) -> WindowChrome | None:
    """Make ``window`` frameless and install the Skynet title bar.

    Call once after the window's root layout exists (immediately after
    ``QVBoxLayout(self)`` for dialogs). Idempotent. ``SKYNET_NATIVE_FRAME=1``
    disables installation everywhere.
    """
    if os.environ.get("SKYNET_NATIVE_FRAME", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    ):
        return None
    existing = getattr(window, "_window_chrome", None)
    if existing is not None:
        return existing
    chrome = WindowChrome(window, controls=controls, auto_size=auto_size)
    window._window_chrome = chrome  # type: ignore[attr-defined]
    if auto_size and not window.isVisible():
        window.adjustSize()
    # PySide can drop the Python wrapper while the C++ event filter survives,
    # leaving a bare wrapper with no attributes. Pin the chrome until the
    # window is destroyed so filter dispatch always sees a live instance.
    key = id(window)
    if not os.environ.get("SKYNET_NO_CHROME_PIN"):
        _LIVE_CHROME[key] = chrome

    def forget(*_args, _key: int = key) -> None:
        _LIVE_CHROME.pop(_key, None)

    window.destroyed.connect(forget)
    return chrome

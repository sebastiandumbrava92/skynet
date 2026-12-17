"""Foreground requests for an already existing top-level window.

``QWidget.activateWindow()`` is only a request. Window managers commonly
ignore it when the call follows an event from another process, which is
exactly what happens when the user clicks a desktop notification: the click
belongs to the notification daemon, not to Skynet. On X11 the EWMH
``_NET_ACTIVE_WINDOW`` client message is the route task switchers and
launchers use, so sending it ourselves brings the window forward even though
the focus request carries no recent input timestamp.

Platforms without X11 (including Wayland and the offscreen test platform) get
``False``; callers keep their normal Qt activation request as the fallback.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import sys

from PySide6.QtGui import QGuiApplication

_X11_CLIENT_MESSAGE = 33
_X11_SUBSTRUCTURE_MASK = (1 << 20) | (1 << 19)
# Source indication 2 (pager/taskbar) is the one window managers let through
# when focus-stealing prevention is enabled for application requests.
_X11_ACTIVE_WINDOW_SOURCE = 2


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


_X11_LIBRARY: ctypes.CDLL | None = None
_X11_LOOKED_UP = False


def _x11_library() -> ctypes.CDLL | None:
    """Load libX11 once, with the prototypes needed for activation."""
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
        lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        lib.XDefaultRootWindow.restype = ctypes.c_ulong
        lib.XInternAtom.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        lib.XInternAtom.restype = ctypes.c_ulong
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
    except (AttributeError, OSError):
        return None
    _X11_LIBRARY = lib
    return lib


def _x11_display() -> ctypes.c_void_p | None:
    """Return the Xlib display pointer for the running Qt application."""
    app = QGuiApplication.instance()
    if not isinstance(app, QGuiApplication) or app.platformName() != "xcb":
        return None
    native = app.nativeInterface()
    get_display = getattr(native, "display", None)
    if not callable(get_display):
        return None
    raw = get_display()
    try:
        return ctypes.c_void_p(int(raw)) if raw else None
    except (TypeError, ValueError):
        return None


def request_x11_activation(window_id: int) -> bool:
    """Ask the X11 window manager to activate ``window_id``.

    Returns ``True`` only when a live X11 display accepted the request, so a
    caller can skip spawning another helper for the same job.
    """
    try:
        window_id = int(window_id)
    except (TypeError, ValueError):
        return False
    if not window_id:
        return False
    lib = _x11_library()
    display = _x11_display()
    if lib is None or display is None:
        return False
    event = _XClientMessageEvent()
    event.type = _X11_CLIENT_MESSAGE
    event.window = window_id
    event.message_type = lib.XInternAtom(display, b"_NET_ACTIVE_WINDOW", 0)
    event.format = 32
    # Same source indication and timestamp wmctrl uses for ``-a``: a
    # user-initiated switch is not subject to application focus stealing
    # prevention. CurrentTime (0) is accepted for this request.
    event.data[0] = _X11_ACTIVE_WINDOW_SOURCE
    event.data[1] = 0
    root = lib.XDefaultRootWindow(display)
    sent = lib.XSendEvent(
        display, root, 0, _X11_SUBSTRUCTURE_MASK, ctypes.byref(event))
    lib.XSync(display, 0)
    return bool(sent)

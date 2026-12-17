"""One-paint scroll batching for synchronous layout mutations.

Extracted from the trace widgets, where expanding a row used to trail the
``QScrollArea`` geometry by an event-loop turn and paint a stale frame.
The helpers are stateless and resolve their scroll area from the mutated
widget's ancestry, so two independent views batch independently.
"""

from __future__ import annotations

from contextlib import contextmanager

from PySide6.QtWidgets import QAbstractScrollArea, QLayout, QWidget


def _is_alive(widget):
    try:
        # Touching a deleted C++ widget raises RuntimeError in PySide6.
        widget.parentWidget()
        return True
    except RuntimeError:
        return False


def scroll_ancestor(widget):
    """Return the nearest scroll area for ``widget`` (or itself), if any."""
    if widget is None or not isinstance(widget, QWidget):
        return None
    try:
        if isinstance(widget, QAbstractScrollArea):
            return widget
        parent = widget.parentWidget()
        while parent is not None:
            if isinstance(parent, QAbstractScrollArea):
                return parent
            parent = parent.parentWidget()
    except RuntimeError:
        return None
    return None


def _resolve_target(widget):
    """The single widget whose updates this batch toggles."""
    scroll = scroll_ancestor(widget)
    if scroll is not None:
        return scroll
    try:
        return widget
    except RuntimeError:
        return None


def hold_scroll_repaint(widget):
    """Disable updates on the resolved target; return an ownership hold.

    The hold is ``(target, was_enabled)`` or ``None`` when there is nothing
    to hold. ``was_enabled`` records whether this scope owns re-enabling:
    an outer batch that already disabled updates stays in control.
    """
    if widget is None or not isinstance(widget, QWidget):
        return None
    target = _resolve_target(widget)
    if target is None:
        return None
    try:
        enabled = target.updatesEnabled()
        target.setUpdatesEnabled(False)
    except RuntimeError:
        return None
    return (target, enabled)


def _settle_scroll_content(scroll):
    """Resize resizable scroll content so its range is final this pass."""
    try:
        content = scroll.widget()
        if content is None or not scroll.widgetResizable():
            return
        content.resize(
            content.width(),
            max(scroll.viewport().height(),
                content.sizeHint().height(),
                content.minimumSizeHint().height()))
        layout = content.layout()
        if isinstance(layout, QLayout):
            layout.activate()
    except RuntimeError:
        pass


def release_scroll_repaint(hold):
    """Release a hold from :func:`hold_scroll_repaint`.

    Only re-enables (and, for a scroll area, settles geometry and repaints
    the viewport) when this scope was the one that disabled updates. When
    an outer owner kept updates disabled, this is a no-op so the outer
    owner settles the final frame.
    """
    if hold is None:
        return
    try:
        target, was_enabled = hold
    except (TypeError, ValueError):
        return
    if not was_enabled:
        return
    try:
        if isinstance(target, QAbstractScrollArea):
            _settle_scroll_content(target)
    except RuntimeError:
        pass
    finally:
        try:
            target.setUpdatesEnabled(True)
        except RuntimeError:
            return
    try:
        if isinstance(target, QAbstractScrollArea):
            target.viewport().repaint()
    except RuntimeError:
        pass


def activate_ancestor_layouts(widget):
    """Activate ``widget``'s layout and each ancestor's up to the scroll area."""
    if widget is None or not isinstance(widget, QWidget):
        return
    try:
        node = widget
        while node is not None:
            layout = getattr(node, "layout", None)
            if callable(layout):
                layout = layout()
            if isinstance(layout, QLayout):
                layout.activate()
            if isinstance(node, QAbstractScrollArea):
                break
            node = node.parentWidget()
    except RuntimeError:
        return


@contextmanager
def scroll_repaint_batch(widget):
    """Apply a synchronous layout mutation under ``widget`` as one paint.

    Accepts ``None`` as a no-op. Updates are disabled on the nearest
    ``QAbstractScrollArea`` (the exact widget ``_suspend_chat_repaint``
    toggles, not its viewport or content), or on ``widget`` itself when no
    scroll area exists. On exit the mutated layout chain is activated; only
    the scope that disabled updates settles scroll geometry, re-enables
    updates, and repaints. ``RuntimeError`` from widgets deleted mid-batch
    is contained and never leaves a surviving scroll area disabled.
    """
    if widget is None:
        yield
        return
    hold = None
    try:
        hold = hold_scroll_repaint(widget)
    except RuntimeError:
        hold = None
    try:
        yield
    finally:
        try:
            activate_ancestor_layouts(widget)
        except RuntimeError:
            pass
        finally:
            release_scroll_repaint(hold)

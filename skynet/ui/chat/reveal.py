"""Connect live ResponseView deltas to the presentation motion director."""

from __future__ import annotations

# Long final answers used to fall past this limit, which forced every streamed
# delta to start a fresh overlay. Each new overlay canceled the previous
# reveal, so highlights skipped the text that was still animating. The document
# cells are already measured for the delta; passing them through is cheaper
# than losing reveal continuity on long output.
_REBUILD_CELL_LIMIT = 20_000
# Recomputing every glyph rectangle on every streamed delta is quadratic in
# the response length. Keep the reveal's geometry window bounded to the recent
# tail; when text outgrows the window, start a fresh overlay on the new delta.
_REVEAL_WINDOW_CHARS = 600


class ChatRevealAdapter:
    """Report live Markdown changes to the motion runtime."""

    def __init__(self, motion=None):
        self.motion = motion

    def attach(self, view, token):
        set_callback = getattr(view, "set_reveal_callback", None)
        if callable(set_callback):
            set_callback(
                lambda old, new, markdown_view:
                self.append(view, token, old, new, markdown_view),
                before_update=lambda: self.release(token),
                enabled=lambda: self.motion is not None and getattr(
                    self.motion.resolved, "text_enabled", True))

    def mount(self, widget, token):
        if self.motion is not None:
            self.motion.mount(widget, token)

    def _window_cells(self, markdown_view, token, *, rewritten=False):
        """Return full cell geometry for the active trailing reveal window."""
        plain = getattr(markdown_view, "_cached_plain", "") or ""
        append_start = getattr(
            markdown_view, "_append_plain_start", len(plain))
        window_start = getattr(markdown_view, "_reveal_window_start", 0)
        reset = (
            rewritten
            or window_start < 0
            or window_start > len(plain)
            or len(plain) - window_start > _REVEAL_WINDOW_CHARS
        )
        if reset:
            # Start a fresh overlay at the new tail instead of re-measuring
            # and re-capturing an ever-growing document.
            candidate = max(0, min(len(plain), append_start))
            if len(plain) - candidate > _REVEAL_WINDOW_CHARS:
                markdown_view._reveal_window_start = len(plain)
                return None
            if window_start or rewritten:
                try:
                    self.motion.cancel(token)
                except RuntimeError:
                    pass
            window_start = candidate
        markdown_view._reveal_window_start = window_start
        if len(plain) - window_start > _REVEAL_WINDOW_CHARS:
            return None
        full_cells = markdown_view.cells_from_plain(window_start)
        return (full_cells
                if full_cells is not None
                and len(full_cells) <= _REBUILD_CELL_LIMIT else None)

    def append(self, view, token, old_text, new_text, markdown_view=None):
        if self.motion is None:
            return
        if not new_text.startswith(old_text):
            return
        suffix = new_text[len(old_text):]
        if not suffix.strip():
            return
        rewritten = False
        all_cells = None
        if markdown_view is None:
            part = view.last_part() if hasattr(view, "last_part") else None
            if not part or part[0] != "markdown":
                return
            target = part[1]
            region = None
            cells = None
        else:
            target = markdown_view.viewport()
            region = getattr(markdown_view, "_append_region", None)
            cells = getattr(markdown_view, "_append_cells", None)
            token = f"{token}:text:{id(markdown_view)}"
            rewritten = bool(getattr(markdown_view, "_append_rewritten", False))
        if rewritten:
            # The rendered document changed in place, so any running snapshot
            # for this view is stale. Restore the live text before revealing
            # only the genuinely new tail (if this update had one).
            try:
                self.motion.cancel(token)
            except RuntimeError:
                pass
            if not cells:
                return
        if markdown_view is not None:
            all_cells = self._window_cells(
                markdown_view, token, rewritten=rewritten)
        try:
            self.motion.append(
                target, token, region=region, cells=cells,
                all_cells=all_cells)
        except RuntimeError:
            pass

    def reveal_final(self, content, token):
        """Reveal a completed response whose text was replaced, not appended.

        A non-prefix final update never reaches the append callback. Without
        this path the completed answer appears at once and its highlight is
        never painted.
        """
        if self.motion is None or content is None:
            return
        from skynet.ui.shared.widgets.text_regions import text_document_cells

        token = str(token or "request")
        for kind, widget in getattr(content, "parts", ()):
            if kind == "markdown":
                views = list(getattr(widget, "views", ()) or ())
            elif kind == "code":
                view = getattr(widget, "view", None)
                views = [view] if view is not None else []
            else:
                views = []
            for view in views:
                target = view.viewport() if hasattr(view, "viewport") else view
                cells = (
                    view.cells() if callable(getattr(view, "cells", None))
                    else text_document_cells(view))
                if not cells:
                    continue
                try:
                    self.motion.mount(
                        target, f"{token}:text:{id(view)}", cells=cells)
                except RuntimeError:
                    pass

    def settle(self, widget, token=None):
        if self.motion is None:
            return
        try:
            # Text entrances finish on their own short stream clock.
            self.motion.settle(widget, token)
        except RuntimeError:
            pass

    def attention(self, widget, token):
        if self.motion is None or widget is None:
            return
        try:
            self.motion.attention(widget, token)
        except RuntimeError:
            pass

    def release(self, token):
        if self.motion is None:
            return
        try:
            release = getattr(self.motion, "release", None)
            if release is not None:
                self.motion.release_prefix(f"{token}:text:")
                release(token)
        except RuntimeError:
            pass

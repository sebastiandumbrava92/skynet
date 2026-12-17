"""Chat adapter that pins an expanded row's header to the viewport top."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer

from skynet.ui.chat.pinned import pinned_candidate
from skynet.ui.shared.widgets.trace_widgets import ExecutionTrace, PinnedRowMixin

PINNED_HEADER_INSET = 4
PINNED_HEADER_EDGE_GAP = 8
PINNED_HEADER_LINGER = 2
PINNED_HEADER_REFRESH_MS = 500


class ChatPinnedHeaderMixin:
    """Keep an expanded row's header reachable while its body fills the view.

    The ghost only appears once the real header has scrolled above the
    viewport and disappears as soon as the body's last row leaves it. Clicking
    the ghost collapses through the row's own toggle, so the remembered
    expansion key is cleared exactly like a click on the original header.
    """

    def _schedule_pinned_header_update(self):
        if getattr(self, "_pinned_header_pending", False):
            return
        self._pinned_header_pending = True
        receiver = getattr(self, "parent", None) or self
        QTimer.singleShot(0, receiver, self._update_pinned_header)

    def _pinned_rows(self):
        """Return every expanded row that currently crosses the viewport top."""
        viewport = self.chat_scroll.viewport()
        chat_id = getattr(getattr(self, "host", None), "active_chat_id", None)
        records = []
        for frame in self._pinned_frames():
            try:
                traces = frame.findChildren(
                    ExecutionTrace,
                    options=Qt.FindChildOption.FindDirectChildrenOnly)
            except RuntimeError:
                continue
            for trace in traces:
                scope = getattr(trace, "expansion_scope", None)
                for _kind, widget in getattr(trace, "rows", ()):
                    if not isinstance(widget, PinnedRowMixin):
                        continue
                    for row in widget.pinned_rows():
                        extent = row.pinned_extent(viewport)
                        if extent is None:
                            continue
                        records.append({
                            "row": row,
                            "chat_id": chat_id,
                            "scope": scope,
                            "key": getattr(row, "key", None),
                            "row_type": type(row),
                            "header_bottom": extent[0],
                            "body_bottom": extent[1],
                            "depth": self._pinned_depth(row),
                        })
        return records

    def _pinned_frames(self):
        """Return saved and live message cards without scanning duplicates.

        Live turns are not stored in ``_message_frames`` until they finish, so
        their cards must come from the live-view registry or a running action
        block would never expose the pinned header.
        """
        frames = []
        seen = set()
        for frame in list(getattr(self, "_message_frames", {}).values()):
            if frame is None or id(frame) in seen:
                continue
            seen.add(id(frame))
            frames.append(frame)
        host = getattr(self, "host", None)
        live_views = getattr(host, "live_views", None)
        cards = getattr(live_views, "cards", None)
        if callable(cards):
            try:
                live_cards = cards()
            except (AttributeError, RuntimeError):
                live_cards = ()
            content = getattr(self, "chat_scroll_content", None)
            for frame in live_cards:
                if frame is None or id(frame) in seen:
                    continue
                try:
                    if content is not None and not content.isAncestorOf(frame):
                        continue
                except RuntimeError:
                    continue
                seen.add(id(frame))
                frames.append(frame)
        return frames

    @staticmethod
    def _pinned_depth(row):
        depth = 0
        parent = row.parentWidget()
        while parent is not None:
            if isinstance(parent, PinnedRowMixin):
                depth += 1
            parent = parent.parentWidget()
        return depth

    def _update_pinned_header(self):
        self._pinned_header_pending = False
        overlay = getattr(self, "pinned_header", None)
        if overlay is None:
            return
        try:
            viewport = self.chat_scroll.viewport()
        except (AttributeError, RuntimeError):
            return
        records = self._pinned_rows()
        current = getattr(self, "_pinned_row", None)
        # A couple of pixels of linger keep the ghost from blinking when a
        # trackpad nudge pulls the header back into view by a hair.
        candidate = pinned_candidate(
            records, 0,
            linger=PINNED_HEADER_LINGER if current is not None else 0)
        if candidate is not None:
            row = records[candidate.index]["row"]
        else:
            row = self._anchor_fallback(records)
        if row is None:
            self._hide_pinned_header()
            return
        if row is not current:
            self._pinned_row = row
            self._pinned_width = 0
        overlay.show_row(row)
        self._place_pinned_header(overlay, row, viewport)
        if not overlay.isVisible() or overlay.hiding:
            overlay.reveal(getattr(self, "motion", None))
        shortcut = getattr(self, "pinned_header_shortcut", None)
        if shortcut is not None:
            shortcut.setEnabled(True)
        timer = getattr(self, "_pinned_refresh_timer", None)
        if timer is not None and not timer.isActive():
            timer.start(PINNED_HEADER_REFRESH_MS)

    def _place_pinned_header(self, overlay, row, viewport):
        try:
            origin = viewport.mapTo(self.chat_area, QPoint(0, 0))
            header = row.toggle.mapTo(self.chat_area, QPoint(0, 0))
        except (AttributeError, RuntimeError):
            return
        hint = overlay.sizeHint()
        height = max(24, hint.height())
        available = max(
            24, viewport.width() - (header.x() - origin.x()) - PINNED_HEADER_EDGE_GAP)
        width = max(getattr(self, "_pinned_width", 0), hint.width())
        width = min(width, available)
        self._pinned_width = width
        overlay.setGeometry(
            header.x(), origin.y() + PINNED_HEADER_INSET, width, height)
        overlay.raise_()

    def _refresh_pinned_header(self):
        """Mirror live label changes while the ghost is on screen."""
        overlay = getattr(self, "pinned_header", None)
        row = getattr(self, "_pinned_row", None)
        if overlay is None or row is None:
            self._hide_pinned_header()
            return
        try:
            visible = row.isVisible()
            viewport = self.chat_scroll.viewport()
        except (AttributeError, RuntimeError):
            # A live trace can replace the row widget mid-stream. Rescan on
            # the next turn so the ghost re-binds instead of vanishing.
            self._schedule_pinned_header_update()
            return
        if not visible:
            self._schedule_pinned_header_update()
            return
        if overlay.text() != row.toggle.text():
            overlay.show_row(row)
        self._place_pinned_header(overlay, row, viewport)

    def _note_trace_content_changed(self):
        """Refresh the ghost after a streaming trace update, if one is pinned."""
        if getattr(self, "_pinned_row", None) is not None:
            self._refresh_pinned_header()
            return
        # A live trace may recreate the expanded row while the ghost is hidden.
        # Re-evaluate only when the anchor's header is already above the
        # viewport, so ordinary streaming near the block costs one mapTo().
        key_info = getattr(self, "_pinned_anchor_key", None)
        anchor = getattr(self, "_pinned_anchor", None)
        try:
            if anchor is None:
                if key_info is not None:
                    self._schedule_pinned_header_update()
                return
            if not anchor.isVisible() or not anchor.toggle.isChecked():
                if key_info is not None:
                    self._schedule_pinned_header_update()
                return
            extent = anchor.pinned_extent(self.chat_scroll.viewport())
        except (AttributeError, RuntimeError):
            if key_info is not None:
                self._schedule_pinned_header_update()
            return
        if extent is not None and extent[0] <= 0:
            self._schedule_pinned_header_update()

    def _note_row_toggled(self, chat_id, key, expanded, trace, scope=None):
        """Remember the row the reader last expanded.

        The pinned header normally follows whichever expanded body crosses the
        viewport top. That rule hides it as soon as a block is scrolled fully
        above the viewport, which is exactly what happens after jumping to the
        latest reply. Remembering the reader's expansion lets the ghost remain
        reachable until they collapse it or expand another row.
        """
        if expanded:
            anchor = self._find_trace_row(trace, key)
            if chat_id is None:
                chat_id = getattr(
                    getattr(self, "host", None), "active_chat_id", None)
            self._pinned_anchor = anchor
            self._pinned_anchor_key = (chat_id, scope, key)
            self._pinned_anchor_type = type(anchor) if anchor is not None else None
            self._pinned_anchor_misses = 0
        elif (chat_id, scope, key) == getattr(self, "_pinned_anchor_key", None):
            self._clear_pinned_anchor()

    @classmethod
    def _find_trace_row(cls, trace, key):
        """Find a row by key, descending through materialized group bodies."""
        for widget in PinnedRowMixin.pinned_children(trace):
            if not isinstance(widget, PinnedRowMixin):
                continue
            if getattr(widget, "key", None) == key:
                return widget
            body = widget._pinned_body()
            if body is not None:
                found = cls._find_trace_row(body, key)
                if found is not None:
                    return found
        return None

    def _clear_pinned_anchor(self):
        self._pinned_anchor = None
        self._pinned_anchor_key = None
        self._pinned_anchor_type = None
        self._pinned_anchor_misses = 0

    def _anchor_fallback(self, records):
        """Return the anchored row when its header is above the viewport."""
        anchor = self._resolve_anchor(records)
        if anchor is None:
            return None
        try:
            if not anchor.toggle.isChecked():
                self._clear_pinned_anchor()
                return None
            if not anchor.isVisible():
                return None
            extent = anchor.pinned_extent(self.chat_scroll.viewport())
        except (AttributeError, RuntimeError):
            return None
        if extent is None:
            return None
        header_bottom, _body_bottom = extent
        if header_bottom > 0:
            # The real header is visible again; keep the anchor for the next
            # time the reader scrolls past it.
            return None
        return anchor

    def _resolve_anchor(self, records):
        """Re-bind the anchor after a live trace replaces its row widget."""
        key_info = getattr(self, "_pinned_anchor_key", None)
        if key_info is not None:
            active_chat = getattr(
                getattr(self, "host", None), "active_chat_id", None)
            if key_info[0] != active_chat:
                # Keep the key so returning to the expanded conversation can
                # re-bind the row, but do not follow a row from another chat or
                # count misses against it while the reader is elsewhere.
                self._pinned_anchor = None
                return None
        anchor = getattr(self, "_pinned_anchor", None)
        if anchor is not None:
            try:
                if anchor.isVisible() and anchor.toggle.isChecked():
                    self._pinned_anchor_misses = 0
                    return anchor
            except (AttributeError, RuntimeError):
                pass
        if not key_info:
            return None
        chat_id, scope, key = key_info
        matches = [record for record in records
                   if record.get("key") == key
                   and record.get("chat_id") == chat_id]
        scoped = [record for record in matches
                  if record.get("scope") == scope]
        if scoped:
            candidates = scoped
        elif len(matches) == 1:
            # A live-to-saved handoff can change the scope string while the
            # key stays unique in this chat.
            candidates = matches
        else:
            candidates = []
        if not candidates:
            # The display policy can re-key a row without replacing its widget.
            # Fall back to a unique row of the same type in this chat.
            anchor_type = getattr(self, "_pinned_anchor_type", None)
            if anchor_type is not None:
                same_kind = [record for record in records
                             if record.get("chat_id") == chat_id
                             and record.get("row_type") is anchor_type]
                scoped_kind = [record for record in same_kind
                               if record.get("scope") == scope]
                if len(scoped_kind) == 1:
                    candidates = scoped_kind
                elif len(same_kind) == 1:
                    candidates = same_kind
        if not candidates:
            # Keep the key through a live rebuild, but stop chasing a row that
            # has really gone away.
            misses = getattr(self, "_pinned_anchor_misses", 0) + 1
            if misses > 8:
                self._clear_pinned_anchor()
            else:
                self._pinned_anchor_misses = misses
            return None
        row = candidates[0]["row"]
        self._pinned_anchor = row
        self._pinned_anchor_misses = 0
        return row

    def _hide_pinned_header(self):
        self._pinned_row = None
        self._pinned_width = 0
        timer = getattr(self, "_pinned_refresh_timer", None)
        if timer is not None:
            timer.stop()
        shortcut = getattr(self, "pinned_header_shortcut", None)
        if shortcut is not None:
            shortcut.setEnabled(False)
        overlay = getattr(self, "pinned_header", None)
        if overlay is not None:
            overlay.clear_row(getattr(self, "motion", None))

    def _collapse_pinned_header(self):
        overlay = getattr(self, "pinned_header", None)
        row = getattr(overlay, "row", None) if overlay is not None else None
        if row is None:
            return
        had_focus = overlay.hasFocus()
        if getattr(self, "_pinned_anchor", None) is row:
            self._clear_pinned_anchor()
        self._hide_pinned_header()
        if self.scroll_following():
            self._pause_chat_follow()
        try:
            row.collapse_from_pin()
            if had_focus:
                # Keep keyboard readers on the row they just collapsed instead
                # of letting focus fall to whatever follows the hidden ghost.
                row.toggle.setFocus(Qt.FocusReason.OtherFocusReason)
        except (AttributeError, RuntimeError):
            return
        receiver = getattr(self, "parent", None) or self
        QTimer.singleShot(
            0, receiver, lambda widget=row: self._reveal_pinned_row(widget))
        self._schedule_pinned_header_update()

    def _reveal_pinned_row(self, row):
        try:
            if not row.isVisible():
                return
            self.chat_scroll.ensureWidgetVisible(row, 0, 12)
        except (AttributeError, RuntimeError):
            return
        self._schedule_pinned_header_update()

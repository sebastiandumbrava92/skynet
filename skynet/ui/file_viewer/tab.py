"""One file tab inside the read-only file and revision viewer."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import (
    QGuiApplication,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from skynet.chat import resolve_revision
from skynet.platform.files import write_private_text
from skynet.ui.file_viewer.find_controller import (
    close_find as find_close,
)
from skynet.ui.file_viewer.find_controller import (
    find as find_in_tab,
)
from skynet.ui.file_viewer.find_controller import (
    options_changed as find_options_changed,
)
from skynet.ui.file_viewer.find_controller import (
    query_changed as find_query_changed,
)
from skynet.ui.file_viewer.find_controller import (
    refresh as find_refresh,
)
from skynet.ui.file_viewer.find_controller import (
    sync_status as find_sync_status,
)
from skynet.ui.file_viewer.menus import (
    build_diff_context_menu,
    build_file_context_menu,
)
from skynet.ui.file_viewer.revision_rail import (
    append_revisions,
    populate_revisions,
)
from skynet.ui.file_viewer.tab_bars import (
    build_body,
    build_diff_bar,
    build_find_bar,
    build_toolbar,
)
from skynet.ui.file_viewer.tab_diff import (
    context_line_count,
    meta_text,
    normalized_text,
    patch_focus_line,
    status_text,
    unified_patch,
)
from skynet.ui.file_viewer.tab_state import (
    restore_reader_state as restore_tab_reader_state,
)
from skynet.ui.file_viewer.tab_state import (
    restore_tab_state,
    save_tab_state,
)
from skynet.ui.shared.theme import color, icon
from skynet.ui.shared.widgets.components import (
    ElidedLabel,
    copy_with_feedback,
    label,
)
from skynet.ui.shared.widgets.diff_widgets import diff_changed_lines


class FileViewerTab(QWidget):
    """One file tab: revision rail, full-file view, and diff view."""

    open_external = Signal(str)
    open_external_at = Signal(str, int)
    reload_requested = Signal(str, str, str)
    chat_text_requested = Signal(str)
    reveal_in_chat_requested = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path = ""
        self.absolute_path = ""
        self.chat_id = ""
        self.root = ""
        self.history = []
        self.current_text = None
        self.current_truncated = False
        self.external = False
        self.drift = False
        self.error = ""
        self._resolved = None
        self._selected_index = -1
        self._mode = "file"
        self._wrap = False
        self._highlight = True
        self._side_by_side = False
        self._word_diff = True
        self._more_context = False
        self._ignore_ws = False
        self._all_context = False
        self._diff_change_count = 0
        self._diff_change_index = 0
        self._compare_target = None
        self._compare_label = ""
        self._loading = False
        self._active_patch = ""
        self._compare_error = ""
        self._encoding = ""
        self._resolved_cache = {}
        self._changed_cache = {}
        self._focus_cache = {}
        self._released = False
        self._released_state = None
        self._content_bytes = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.title = ElidedLabel("")
        self.title.setObjectName("fileViewerPath")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.title)
        self.meta = label("", muted=True)
        self.meta.setObjectName("fileViewerMeta")
        self.meta.setWordWrap(True)
        layout.addWidget(self.meta)

        self._build_toolbar(layout)
        self._build_find_bar(layout)
        self._build_diff_bar(layout)
        self._build_body(layout)

        self.status = label("", muted=True)
        self.status.setObjectName("fileViewerStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self._sync_nav()
        self._sync_mode_buttons()
        self._sync_change_nav()
        self._sync_find_status()

    def _build_toolbar(self, layout):
        build_toolbar(self, layout)

    def _build_find_bar(self, layout):
        build_find_bar(self, layout)

    def _build_diff_bar(self, layout):
        build_diff_bar(self, layout)

    def _build_body(self, layout):
        build_body(self, layout)

    # -- content -------------------------------------------------------

    @property
    def loading(self):
        return self._loading

    @property
    def released(self):
        return self._released

    @property
    def released_state(self):
        return self._released_state

    @property
    def content_bytes(self):
        return self._content_bytes

    @staticmethod
    def _measure_content(history, current_text):
        total = len(current_text.encode("utf-8")) if current_text else 0
        for revision in history or ():
            for value in (revision.before_text, revision.after_text,
                          revision.patch):
                if value:
                    total += len(value.encode("utf-8"))
        return total

    def release_content(self):
        """Drop the heavy document and history while keeping the tab and state."""
        if self._loading or self._released:
            return False
        if not self.current_text and not self.history:
            return False
        self._released_state = self.save_state()
        self._released = True
        self._content_bytes = 0
        self.current_text = None
        self.history = []
        self._selected_index = -1
        self._resolved = None
        self._active_patch = ""
        self._compare_error = ""
        self._compare_target = None
        self._compare_label = ""
        self._diff_change_count = 0
        self._diff_change_index = 0
        self._clear_render_cache()
        self.revisions.clear()
        self.text.set_plain_text("")
        self.diff.set_diff("", self.path)
        self.revision_label.setText("Unloaded")
        self.meta.setText("Content released to save memory")
        self.meta.setToolTip("")
        self.notice.setText(
            "Content released to save memory. Select this tab to reload it.")
        self.status.setText("Content released to save memory")
        self.stack.setCurrentWidget(self.notice)
        self._sync_nav()
        self._sync_mode_buttons()
        self._sync_change_nav()
        self._sync_find_status()
        return True

    def restore_released_state(self, state):
        if not isinstance(state, dict):
            return
        self.restore_state(state)
        revision = str(state.get("revision") or "")
        if revision:
            for index, item in enumerate(self.history):
                if item.key == revision or item.event_id == revision:
                    self._show_index(index)
                    break
        self.restore_reader_state(state)

    def _clear_render_cache(self):
        self._resolved_cache.clear()
        self._changed_cache.clear()
        self._focus_cache.clear()

    def _changed_lines(self, revision):
        if (not self._highlight
                or revision.source not in ("local", "server", "stored", "unrecorded")
                or not revision.patch):
            return ()
        cached = self._changed_cache.get(revision.key)
        if cached is None:
            cached = tuple(sorted(diff_changed_lines(revision.patch)))
            self._changed_cache[revision.key] = cached
        return cached

    def _focus_line(self, revision):
        if not revision.patch:
            return None
        if revision.key in self._focus_cache:
            return self._focus_cache[revision.key]
        value = patch_focus_line(revision.patch)
        self._focus_cache[revision.key] = value
        return value

    def set_loading(self, path, *, absolute_path="", root="", external=False,
                    chat_id=""):
        """Show a pending state while the snapshot loads in the background."""
        self.path = str(path or "")
        self.absolute_path = str(absolute_path or "")
        self.chat_id = str(chat_id or "")
        self.root = str(root or "")
        self.history = []
        self.current_text = None
        self.current_truncated = False
        self.external = bool(external)
        self.drift = False
        self.error = ""
        self._selected_index = -1
        self._resolved = None
        self._active_patch = ""
        self._compare_error = ""
        self._compare_target = None
        self._compare_label = ""
        self._diff_change_count = 0
        self._diff_change_index = 0
        self._loading = True
        self._encoding = ""
        self._released = False
        self._released_state = None
        self._content_bytes = 0
        self._clear_render_cache()
        self.text.set_path(self.path)
        self.text.set_plain_text("")
        self.title.setText(self.path or "File")
        self.title.setToolTip(self.absolute_path or self.path)
        self.revisions.clear()
        self.diff.set_diff("", self.path)
        self.revision_label.setText("Loading…")
        self.meta.setText("Loading file…")
        self.meta.setToolTip("")
        self.notice.setText("Loading file…")
        self.status.setText("Loading file…")
        self.stack.setCurrentWidget(self.notice)
        self.compare_dropdown.blockSignals(True)
        self.compare_dropdown.clear()
        self.compare_dropdown.addItem("No comparison", None)
        self.compare_dropdown.blockSignals(False)
        self.compare_current_button.hide()
        self._sync_nav()
        self._sync_mode_buttons()
        self._sync_change_nav()
        self._sync_find_status()

    def set_load_error(self, message):
        """Replace the pending state with a visible load failure."""
        self._loading = False
        self.history = []
        self.current_text = None
        self.current_truncated = False
        self.drift = False
        self.error = str(message or "The file could not be opened.")
        self._selected_index = -1
        self._resolved = None
        self._active_patch = ""
        self._compare_error = ""
        self._compare_target = None
        self._compare_label = ""
        self._diff_change_count = 0
        self._diff_change_index = 0
        self._encoding = ""
        self._released = False
        self._released_state = None
        self._content_bytes = 0
        self._clear_render_cache()
        self.revisions.clear()
        self.text.set_plain_text("")
        self.diff.set_diff("", self.path)
        self.revision_label.setText("Unavailable")
        self.meta.setText("")
        self.meta.setToolTip("")
        self.notice.setText(self.error)
        self.status.setText(self.error)
        self.stack.setCurrentWidget(self.notice)
        self.compare_dropdown.blockSignals(True)
        self.compare_dropdown.clear()
        self.compare_dropdown.addItem("No comparison", None)
        self.compare_dropdown.blockSignals(False)
        self.compare_current_button.hide()
        self._sync_nav()
        self._sync_mode_buttons()
        self._sync_change_nav()
        self._sync_find_status()

    def set_content(
        self,
        path,
        history,
        current_text,
        *,
        focus_event_id="",
        error="",
        external=False,
        absolute_path="",
        root="",
        current_truncated=False,
        drift=False,
        chat_id="",
    ):
        self.path = str(path or "")
        self.absolute_path = str(absolute_path or "")
        self.chat_id = str(chat_id or "")
        self.root = str(root or "")
        self.history = list(history or [])
        self.current_text = current_text
        self.current_truncated = bool(current_truncated)
        self.error = str(error or "")
        self.external = bool(external)
        self.drift = bool(drift)
        self._loading = False
        self._resolved = None
        self._selected_index = -1
        self._active_patch = ""
        self._compare_error = ""
        self._compare_target = None
        self._compare_label = ""
        self._encoding = ""
        self._released = False
        self._released_state = None
        self._content_bytes = self._measure_content(self.history, current_text)
        self._clear_render_cache()
        self.text.set_path(self.path)
        self.title.setText(self.path or "File")
        self.title.setToolTip(self.absolute_path or self.path)
        self._populate_revisions(focus_event_id)
        self._sync_nav()

    def refresh_content(
        self,
        path,
        history,
        current_text,
        *,
        error="",
        external=False,
        absolute_path="",
        root="",
        current_truncated=False,
        drift=False,
        chat_id="",
    ):
        """Replace this tab's snapshot without moving the reader.

        Agent edits refresh open tabs in the background.  Keep the revision the
        reader is inspecting (or follow the newest one only when they were
        already there), and restore scroll, find, and comparison state.
        """
        state = self.save_state()
        history = list(history or [])
        if (self.history
                and str(path or "") == self.path
                and [item.key for item in history]
                == [item.key for item in self.history]):
            # The revision set did not change; only the current snapshot did.
            # Keep the rail rows mounted and re-render the active state.
            self._apply_refreshed_snapshot(
                path, history, current_text,
                error=error, external=external,
                absolute_path=absolute_path, root=root,
                current_truncated=current_truncated, drift=drift,
                chat_id=chat_id)
            if not 0 <= self._selected_index < len(self.history):
                self._selected_index = len(self.history) - 1
            self._show_index(self._selected_index)
            self.restore_reader_state(state)
            return
        old_length = len(self.history)
        if (old_length
                and str(path or "") == self.path
                and self.history[-1].is_current
                and history and history[-1].is_current
                and len(history) > old_length
                and [item.key for item in history[:-1]][:old_length - 1]
                == [item.key for item in self.history[:-1]]):
            # The history only appended revisions before the disk row. Keep
            # the existing rail rows and insert the new ones.
            follow_latest = self._selected_index >= old_length - 1
            selected_key = None if follow_latest else self._current_revision_key()
            self._apply_refreshed_snapshot(
                path, history, current_text,
                error=error, external=external,
                absolute_path=absolute_path, root=root,
                current_truncated=current_truncated, drift=drift,
                chat_id=chat_id)
            if follow_latest:
                selected = len(history) - 1
            else:
                selected = next(
                    (index for index, revision in enumerate(history)
                     if revision.key == selected_key),
                    len(history) - 1)
            append_revisions(self, old_length, selected)
            self._show_index(selected)
            self.restore_reader_state(state)
            return
        follow_latest = (
            not self.history
            or self._selected_index >= len(self.history) - 1)
        focus = "" if follow_latest else self._current_revision_key()
        compare_key = self._compare_key()
        self.set_content(
            path,
            history,
            current_text,
            focus_event_id=focus,
            error=error,
            external=external,
            absolute_path=absolute_path,
            root=root,
            current_truncated=current_truncated,
            drift=drift,
            chat_id=chat_id,
        )
        if not 0 <= self._selected_index < len(self.history):
            self._selected_index = -1
        self._restore_compare_key(compare_key)
        self.restore_reader_state(state)

    def _apply_refreshed_snapshot(self, path, history, current_text, *,
                                  error, external, absolute_path, root,
                                  current_truncated, drift, chat_id):
        self.path = str(path or "")
        self.absolute_path = str(absolute_path or "")
        self.root = str(root or "")
        self.chat_id = str(chat_id or "")
        self.history = history
        self.current_text = current_text
        self.current_truncated = bool(current_truncated)
        self.error = str(error or "")
        self.external = bool(external)
        self.drift = bool(drift)
        self._loading = False
        self._released = False
        self._released_state = None
        self._content_bytes = self._measure_content(history, current_text)
        self.text.set_path(self.path)
        self.title.setText(self.path or "File")
        self.title.setToolTip(self.absolute_path or self.path)
        self._clear_render_cache()
        self._resolved = None

    def _compare_key(self):
        target = self._compare_target
        if target == "current":
            return "current"
        if (isinstance(target, int) and not isinstance(target, bool)
                and 0 <= target < len(self.history)):
            return self.history[target].key
        return None

    def _restore_compare_key(self, key):
        if not key:
            return
        target = None
        if key == "current":
            target = "current"
        else:
            for index, revision in enumerate(self.history):
                if revision.key == key:
                    target = index
                    break
        if target is None:
            return
        self._compare_target = target
        if self._selected_index >= 0:
            self._show_index(self._selected_index)

    def _populate_revisions(self, focus_event_id):
        populate_revisions(self, focus_event_id)

    def _revision_selected(self, row):
        item = self.revisions.item(row)
        if item is None:
            return
        index = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(index, int) and not isinstance(index, bool):
            self._show_index(index)

    def _revision_clicked(self, item):
        """Re-focus a revision even when it is already the selected row.

        ``currentRowChanged`` stays silent when the highlighted row is clicked
        again, so without this the file would remain wherever the reader
        scrolled instead of returning to the revision's first changed line.
        """
        index = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not isinstance(index, int) or isinstance(index, bool):
            return
        if 0 <= index < len(self.history):
            self._focus_revision(self.history[index])

    def _focus_revision(self, revision):
        if not revision.patch:
            return
        focus_line = patch_focus_line(revision.patch)
        if focus_line is not None:
            self.text.scroll_to_line(focus_line)
        self._diff_change_index = 0
        self._sync_change_nav()
        self.diff_scroll.verticalScrollBar().setValue(0)
        self.diff.verticalScrollBar().setValue(0)

    def _show_index(self, index, *, render_text=True):
        if not 0 <= index < len(self.history):
            return
        previous_index = self._selected_index
        self._selected_index = index
        revision = self.history[index]
        if (index == previous_index
                and self._resolved is not None
                and self._resolved.revision.key == revision.key):
            resolved = self._resolved
        else:
            resolved = self._resolved_cache.get(revision.key)
            if resolved is None:
                resolved = resolve_revision(
                    self.history, index, self.current_text)
                self._resolved_cache[revision.key] = resolved
            self._resolved = resolved
        self.revision_label.setText(revision.label)
        self.meta.setText(meta_text(revision, resolved))
        details = [part for part in (revision.event_id, revision.summary) if part]
        self.meta.setToolTip("\n".join(details))
        self._sync_compare_options(revision)
        if render_text:
            changed = self._changed_lines(revision)
            focus_line = self._focus_line(revision)
            text_scroll = self.text.verticalScrollBar().value()
            text_position = self.text.textCursor().position()
            if resolved.text is not None:
                self.text.set_plain_text(
                    resolved.text, changed,
                    syntax_highlight=not self.current_truncated)
                if index != previous_index:
                    if focus_line is not None:
                        self.text.scroll_to_line(focus_line)
                else:
                    # Theme re-renders should not move the file reading
                    # position or reset the cursor to the start.
                    cursor = self.text.textCursor()
                    cursor.setPosition(min(text_position, len(resolved.text)))
                    self.text.setTextCursor(cursor)
                    self.text.verticalScrollBar().setValue(text_scroll)
        active_patch, compare_error, compare_label = self._comparison_patch(
            revision, resolved)
        self._active_patch = active_patch
        self._compare_error = compare_error
        self._compare_label = compare_label
        if active_patch:
            self.diff.set_diff(active_patch, self.path)
        else:
            self.diff.set_diff("", self.path)
        self._diff_change_count = self.diff.change_count
        if index != previous_index or not self._diff_change_count:
            self._diff_change_index = 0
        else:
            self._diff_change_index = min(
                self._diff_change_index, self._diff_change_count - 1)
        self._sync_change_nav()
        self.status.setText(status_text(
            mode=self._mode,
            resolved=resolved,
            patch=active_patch,
            compare_label=compare_label,
            compare_error=compare_error,
            diff_change_count=self._diff_change_count,
            current_truncated=self.current_truncated,
            encoding=self._encoding,
            external=self.external,
            drift=self.drift,
            error=self.error,
        ))
        self._sync_nav()
        self._sync_mode_buttons()
        self._sync_mode_view()
        if index != previous_index:
            # Each revision has its own patch. Start the Changes pane at the
            # top instead of inheriting the previous revision's scroll offset.
            self.diff_scroll.verticalScrollBar().setValue(0)
            self.diff.verticalScrollBar().setValue(0)

    def _sync_mode_view(self):
        """Switch the visible pane without rebuilding the file or diff."""
        if self._released:
            self.notice.setText(
                "Content released to save memory. Select this tab to reload it.")
            self.stack.setCurrentWidget(self.notice)
            return
        if self._loading:
            self.notice.setText("Loading file…")
            self.stack.setCurrentWidget(self.notice)
            return
        if self._resolved is None and self.error:
            self.notice.setText(self.error)
            self.stack.setCurrentWidget(self.notice)
            return
        if self._mode == "file":
            if self._resolved is not None and self._resolved.text is not None:
                self.stack.setCurrentWidget(self.text)
            else:
                reason = self._resolved.reason if self._resolved is not None else ""
                self.notice.setText(
                    self.error or reason or "This revision is not available.")
                self.stack.setCurrentWidget(self.notice)
            return
        if self._active_patch:
            self.stack.setCurrentWidget(self.diff_scroll)
            return
        if self._compare_error:
            self.notice.setText(self._compare_error)
        elif self._compare_target is not None:
            self.notice.setText(
                f"No textual differences compared with {self._compare_label}.")
        else:
            reason = self._resolved.reason if self._resolved is not None else ""
            if (self._ignore_ws and self._resolved is not None
                    and self._resolved.text is not None):
                self.notice.setText(
                    "No text changes after ignoring whitespace.")
            else:
                self.notice.setText(
                    reason or "No textual patch is available for this revision.")
        self.stack.setCurrentWidget(self.notice)

    def _sync_compare_options(self, revision):
        target = self._compare_target
        valid = target is None
        if target == "current":
            valid = (
                self.current_text is not None
                and revision.source != "disk")
        elif isinstance(target, int) and not isinstance(target, bool):
            valid = (
                0 <= target < len(self.history)
                and target != self._selected_index
                and self.history[target].source != "disk")
        if target is not None and not valid:
            target = None
            self._compare_target = None
        self.compare_dropdown.blockSignals(True)
        self.compare_dropdown.clear()
        self.compare_dropdown.addItem("No comparison", None)
        if self.current_text is not None and revision.source != "disk":
            self.compare_dropdown.addItem("Current file on disk", "current")
        for index, candidate in enumerate(self.history):
            if index == self._selected_index or candidate.source == "disk":
                continue
            self.compare_dropdown.addItem(candidate.label, index)
        selected = (0 if target is None
                    else self.compare_dropdown.findData(target))
        if selected < 0:
            selected = 0
            self._compare_target = None
        self.compare_dropdown.setCurrentIndex(selected)
        self.compare_dropdown.blockSignals(False)
        self.compare_current_button.setVisible(
            self._mode == "changes"
            and self.drift
            and self.current_text is not None
            and revision.source != "disk"
            and self._compare_target != "current")

    def _compare_changed(self, _index):
        target = self.compare_dropdown.currentData()
        if target == self._selected_index:
            target = None
        self._compare_target = target
        if self._selected_index >= 0:
            self._show_index(self._selected_index, render_text=False)

    def _compare_to_current(self):
        index = self.compare_dropdown.findData("current")
        if index >= 0:
            self.compare_dropdown.setCurrentIndex(index)
            return
        self._compare_target = "current"
        if self._selected_index >= 0:
            self._show_index(self._selected_index, render_text=False)

    def _revision_patch(self, revision, resolved):
        if (not (self._more_context or self._all_context or self._ignore_ws)
                or not revision.patch or resolved.text is None):
            return revision.patch
        before = revision.before_text
        if before is None and self._selected_index > 0:
            before = resolve_revision(
                self.history, self._selected_index - 1,
                self.current_text).text
        if before is None:
            return revision.patch
        if (self._ignore_ws
                and normalized_text(before)
                == normalized_text(resolved.text)):
            return ""
        return unified_patch(
            before,
            resolved.text,
            from_label="Previous revision",
            to_label=revision.label,
            context=context_line_count(
                all_context=self._all_context,
                more_context=self._more_context,
                before=before,
                after=resolved.text),
        )

    def _comparison_patch(self, revision, resolved):
        target = self._compare_target
        if target is None:
            return self._revision_patch(revision, resolved), "", ""
        if target == "current":
            label = "Current file on disk"
            target_text = self.current_text
        elif (isinstance(target, int) and not isinstance(target, bool)
              and 0 <= target < len(self.history)):
            label = self.history[target].label
            target_text = resolve_revision(
                self.history, target, self.current_text).text
        else:
            return revision.patch, "", ""
        if resolved.text is None:
            return "", "This revision is not available for comparison.", label
        if target_text is None:
            return "", f"{label} is not available for comparison.", label
        if (self._ignore_ws
                and normalized_text(target_text)
                == normalized_text(resolved.text)):
            return "", "", label
        patch = unified_patch(
            target_text,
            resolved.text,
            from_label=label,
            to_label=revision.label,
            context=context_line_count(
                all_context=self._all_context,
                more_context=self._more_context,
                before=target_text,
                after=resolved.text),
        )
        return patch, "", label

    def _refresh_status(self):
        if not 0 <= self._selected_index < len(self.history):
            return
        resolved = self._resolved
        if resolved is None:
            resolved = resolve_revision(
                self.history, self._selected_index, self.current_text)
            self._resolved = resolved
        self.status.setText(status_text(
            mode=self._mode,
            resolved=resolved,
            patch=self._active_patch,
            compare_label=self._compare_label,
            compare_error=self._compare_error,
            diff_change_count=self._diff_change_count,
            current_truncated=self.current_truncated,
            encoding=self._encoding,
            external=self.external,
            drift=self.drift,
            error=self.error,
        ))

    def set_encoding(self, encoding):
        self._encoding = str(encoding or "")
        self._refresh_status()

    def set_mode(self, mode):
        previous_mode = self._mode
        self._mode = "changes" if mode == "changes" else "file"
        self._sync_mode_buttons()
        if 0 <= self._selected_index < len(self.history):
            self._sync_compare_options(self.history[self._selected_index])
        self._sync_mode_view()
        self._refresh_status()
        if self.find_edit.text():
            self._refresh_search(move=False)
            self._sync_find_status()
        if (previous_mode != self._mode and self._mode == "changes"
                and self._diff_change_count):
            self._scroll_to_change(self._diff_change_index)

    def _sync_mode_buttons(self):
        file_mode = self._mode == "file"
        self.file_button.blockSignals(True)
        self.changes_button.blockSignals(True)
        self.file_button.setChecked(file_mode)
        self.changes_button.setChecked(not file_mode)
        self.file_button.blockSignals(False)
        self.changes_button.blockSignals(False)
        self.wrap_button.setVisible(file_mode)
        self.highlight_button.setVisible(file_mode)
        self.find_edit.setPlaceholderText(
            "Find in file…" if file_mode else "Find in changes…")
        self.find_edit.setToolTip(
            "Search the full file" if file_mode
            else "Search the current diff")
        self.diff_bar.setVisible(not file_mode)

    def set_side_by_side(self, enabled):
        self._side_by_side = bool(enabled)
        self.side_by_side_button.blockSignals(True)
        self.side_by_side_button.setChecked(self._side_by_side)
        self.side_by_side_button.blockSignals(False)
        self.diff.set_side_by_side(self._side_by_side)
        self._sync_diff_changes()

    def set_word_diff(self, enabled):
        self._word_diff = bool(enabled)
        self.word_diff_button.blockSignals(True)
        self.word_diff_button.setChecked(self._word_diff)
        self.word_diff_button.blockSignals(False)
        self.diff.set_word_level(self._word_diff)
        self._sync_diff_changes()

    def set_more_context(self, enabled):
        enabled = bool(enabled)
        if self._more_context == enabled:
            return
        self._more_context = enabled
        self.more_context_button.blockSignals(True)
        self.more_context_button.setChecked(enabled)
        self.more_context_button.blockSignals(False)
        if self._selected_index >= 0:
            self._show_index(self._selected_index, render_text=False)

    def set_all_context(self, enabled):
        enabled = bool(enabled)
        if self._all_context == enabled:
            return
        self._all_context = enabled
        self.all_context_button.blockSignals(True)
        self.all_context_button.setChecked(enabled)
        self.all_context_button.blockSignals(False)
        if self._selected_index >= 0:
            self._show_index(self._selected_index, render_text=False)

    def set_ignore_whitespace(self, enabled):
        enabled = bool(enabled)
        if self._ignore_ws == enabled:
            return
        self._ignore_ws = enabled
        self.ignore_whitespace_button.blockSignals(True)
        self.ignore_whitespace_button.setChecked(enabled)
        self.ignore_whitespace_button.blockSignals(False)
        if self._selected_index >= 0:
            self._show_index(self._selected_index, render_text=False)

    def _sync_diff_changes(self):
        self._diff_change_count = self.diff.change_count
        self._diff_change_index = min(
            self._diff_change_index, max(0, self._diff_change_count - 1))
        self._sync_change_nav()
        if self._mode == "changes" and self._diff_change_count:
            self._scroll_to_change(self._diff_change_index)

    def _diff_line_clicked(self, line):
        if not isinstance(line, int) or isinstance(line, bool) or line < 1:
            return
        if self._mode != "file":
            self.set_mode("file")
        self.text.scroll_to_line(line)

    def _navigate_change(self, delta):
        if self._diff_change_count < 1:
            return
        index = max(0, min(
            self._diff_change_count - 1,
            self._diff_change_index + int(delta)))
        if index == self._diff_change_index:
            return
        self._diff_change_index = index
        self._sync_change_nav()
        self._scroll_to_change(index)

    def _sync_change_nav(self):
        count = self._diff_change_count
        self.prev_change_button.setEnabled(
            count > 0 and self._diff_change_index > 0)
        self.next_change_button.setEnabled(
            count > 0 and self._diff_change_index < count - 1)
        if count:
            self.change_label.setText(
                f"Change {self._diff_change_index + 1} of {count}")
        else:
            self.change_label.setText("No changes")

    def _scroll_to_change(self, index):
        self._apply_change_scroll(index)
        QTimer.singleShot(0, self, self._apply_pending_change_scroll)

    def _apply_pending_change_scroll(self):
        self._apply_change_scroll(self._diff_change_index)

    def _apply_change_scroll(self, index):
        if index != self._diff_change_index:
            return
        offset = self.diff.change_offset(index)
        if offset is None:
            return
        bar = self.diff_scroll.verticalScrollBar()
        bar.setValue(max(bar.minimum(), min(bar.maximum(), offset - 4)))

    def set_wrapped(self, wrapped):
        self._wrap = bool(wrapped)
        self.wrap_button.blockSignals(True)
        self.wrap_button.setChecked(self._wrap)
        self.wrap_button.blockSignals(False)
        self.text.set_wrapped(self._wrap)

    def adjust_font_size(self, delta):
        return self.text.adjust_font_size(delta)

    def set_highlight(self, highlight):
        self._highlight = bool(highlight)
        self.highlight_button.blockSignals(True)
        self.highlight_button.setChecked(self._highlight)
        self.highlight_button.blockSignals(False)
        if 0 <= self._selected_index < len(self.history):
            revision = self.history[self._selected_index]
            self.text.set_changed_lines(self._changed_lines(revision))

    def _navigate(self, delta):
        if not self.history:
            return
        index = max(0, min(len(self.history) - 1, self._selected_index + int(delta)))
        for row in range(self.revisions.count()):
            item = self.revisions.item(row)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == index:
                self.revisions.setCurrentRow(row)
                return

    def _sync_nav(self):
        self.prev_button.setEnabled(self._selected_index > 0)
        self.next_button.setEnabled(0 <= self._selected_index < len(self.history) - 1)

    def _find_query_changed(self):
        find_query_changed(self)

    def _find_options_changed(self):
        find_options_changed(self)

    def _refresh_search(self, move=True):
        find_refresh(self, move=move)

    def _sync_find_status(self):
        find_sync_status(self)

    def _find(self, backward=False):
        find_in_tab(self, backward=backward)

    @staticmethod
    def _anchor_line(anchor):
        prefix = "skynet-line:"
        anchor = str(anchor or "")
        if not anchor.startswith(prefix):
            return None
        try:
            line = int(anchor[len(prefix):])
        except ValueError:
            return None
        return line if line > 0 else None

    def _copy_text(self, text):
        text = str(text or "")
        if text:
            QGuiApplication.clipboard().setText(text)

    def _reference_path(self):
        return self.path or self.absolute_path

    def _copy_reference(self, line):
        path = self._reference_path()
        if path and line:
            self._copy_text(f"{path}:{line}")

    def _copy_patch(self):
        if self._active_patch:
            self._copy_text(self._active_patch)

    def _save_patch(self):
        if not self._active_patch:
            return
        name = (Path(self.path).name or "change") + ".diff"
        target, _selected = QFileDialog.getSaveFileName(
            self, "Save patch", name,
            "Diff files (*.diff *.patch);;All files (*)")
        if not target:
            return
        try:
            write_private_text(target, self._active_patch)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(
                self, "Save patch", f"Could not save the patch: {exc}")

    def _markdown_reference(self, line, text):
        path = self._reference_path()
        reference = f"{path}:{line}" if path and line else ""
        text = str(text or "").rstrip()
        if not text:
            return reference
        suffix = Path(self.path).suffix.lstrip(".")
        fence = f"```{suffix}" if suffix else "```"
        body = f"{fence}\n{text}\n```"
        return f"{reference}\n\n{body}" if reference else body

    def _send_chat_text(self, text):
        text = str(text or "").strip()
        if text:
            self.chat_text_requested.emit(text)

    def _reveal_selected_revision(self):
        if not 0 <= self._selected_index < len(self.history):
            return
        message_index = self.history[self._selected_index].message_index
        if message_index is None:
            return
        self.reveal_in_chat_requested.emit(
            self.absolute_path or self.path, int(message_index))

    def _selected_message_index(self):
        if not 0 <= self._selected_index < len(self.history):
            return None
        return self.history[self._selected_index].message_index

    def _find_selection(self, text):
        query = str(text or "").strip()
        if not query:
            return
        if self.regex_button.isChecked():
            self.regex_button.setChecked(False)
        self.find_edit.setText(query)
        self._find_timer.stop()
        self._refresh_search(move=True)
        self.find_edit.setFocus()
        self.find_edit.selectAll()

    def _open_at(self, line):
        if line:
            self.open_external_at.emit(
                self.absolute_path or self.path, int(line))

    def _file_context_menu(self, pos):
        viewport_pos = self.text.viewport().mapFrom(self.text, pos)
        menu = self._build_file_context_menu(viewport_pos)
        menu.exec(self.text.viewport().mapToGlobal(viewport_pos))

    def _build_file_context_menu(self, pos):
        return build_file_context_menu(self, pos)

    def _diff_context_menu(self, pos):
        viewport_pos = self.diff.viewport().mapFrom(self.diff, pos)
        menu = self._build_diff_context_menu(viewport_pos)
        menu.exec(self.diff.viewport().mapToGlobal(viewport_pos))

    def _build_diff_context_menu(self, pos):
        return build_diff_context_menu(self, pos)

    def close_find(self):
        find_close(self)

    def go_to_line(self, line):
        if not isinstance(line, int) or isinstance(line, bool) or line < 1:
            return
        if self._mode != "file":
            self.set_mode("file")
        self.text.scroll_to_line(line)

    def go_to_start(self):
        if self._mode == "changes":
            self.diff_scroll.verticalScrollBar().setValue(0)
            return
        self.text.moveCursor(QTextCursor.MoveOperation.Start)
        self.text.ensureCursorVisible()

    def go_to_end(self):
        if self._mode == "changes":
            scroll = self.diff_scroll.verticalScrollBar()
            scroll.setValue(scroll.maximum())
            return
        self.text.moveCursor(QTextCursor.MoveOperation.End)
        self.text.ensureCursorVisible()

    def _current_event_id(self):
        if 0 <= self._selected_index < len(self.history):
            return str(self.history[self._selected_index].event_id or "")
        return ""

    @property
    def mode(self):
        return self._mode

    @property
    def change_count(self):
        return self._diff_change_count

    @property
    def active_patch(self):
        return self._active_patch

    def navigate_revision(self, delta):
        self._navigate(delta)

    def navigate_change(self, delta):
        self._navigate_change(delta)

    def find(self, backward=False):
        self._find(backward)

    def focus_find(self):
        self.find_edit.setFocus()
        self.find_edit.selectAll()

    def current_event_id(self):
        return self._current_event_id()

    def _current_revision_key(self):
        if 0 <= self._selected_index < len(self.history):
            revision = self.history[self._selected_index]
            return str(revision.key or revision.event_id or "")
        return ""

    def _reload(self):
        self.reload_requested.emit(
            self.absolute_path or self.path, self.path, self._current_event_id()
        )

    def _copy_path(self):
        if self.path:
            copy_with_feedback(self.path, self.copy_path_button)

    def _open_external(self):
        if self.absolute_path or self.path:
            self.open_external.emit(self.absolute_path or self.path)

    def apply_theme(self):
        scroll = self.text.verticalScrollBar().value()
        self.text.apply_theme()
        self.diff.apply_theme()
        self.prev_button.setIcon(icon("chevron-up", color("text_muted"), 13))
        self.next_button.setIcon(icon("chevron-down", color("text_muted"), 13))
        self.find_prev_button.setIcon(
            icon("chevron-up", color("text_muted"), 13))
        self.find_next_button.setIcon(
            icon("chevron-down", color("text_muted"), 13))
        self.find_clear_action.setIcon(
            icon("x", color("text_muted"), 12))
        self.prev_change_button.setIcon(
            icon("chevron-up", color("text_muted"), 13))
        self.next_change_button.setIcon(
            icon("chevron-down", color("text_muted"), 13))
        self.copy_path_button.setIcon(icon("copy", color("text_muted"), 13))
        self.reload_button.setIcon(icon("refresh", color("text_muted"), 13))
        self.external_button.setIcon(icon("arrow-up-right", color("text_muted"), 13))
        if self._selected_index >= 0:
            self._show_index(self._selected_index)
            self.text.verticalScrollBar().setValue(scroll)
            if self._mode == "changes" and self._diff_change_count:
                self._scroll_to_change(self._diff_change_index)

    def save_state(self):
        return save_tab_state(self)

    def restore_state(self, state):
        restore_tab_state(self, state)

    def restore_reader_state(self, state):
        restore_tab_reader_state(self, state)



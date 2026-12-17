"""Feature lifecycle for the modeless File Viewer."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QCoreApplication, QFileSystemWatcher, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox, QPushButton, QWidget

from skynet.chat import (
    FileSnapshot,
    build_file_snapshot,
    normalize_revision_path,
    prepare_file_target,
    resolve_snapshot_root,
)
from skynet.platform.files import MAX_VIEW_BYTES
from skynet.ui.file_viewer.window import FileViewerWindow
from skynet.ui.shared.widgets.confirm_dialog import confirmation_badge
from skynet.ui.shared.window_chrome import install_window_chrome


class FileViewerFeature:
    """Own File Viewer and resolve chat-scoped file paths for it."""

    def __init__(
        self,
        host=None,
        *,
        chats=None,
        request_for_chat=None,
        active_chat_id=None,
        current_project_root=None,
        settings=None,
        save=None,
        schedule_save=None,
        toast=None,
        load_revisions=None,
        insert_chat_text=None,
        reveal_message=None,
        run_read=None,
        confirm_large_file=None,
        parent=None,
    ):
        self.host = host
        self.chats = (
            chats if chats is not None else (getattr(host, 'chats', None) or []))
        self.request_for_chat = (
            request_for_chat
            if request_for_chat is not None
            else (lambda chat_id: (None, None)))
        self.active_chat_id = (
            active_chat_id
            if active_chat_id is not None
            else (lambda: getattr(host, 'active_chat_id', '')))
        def _default_root():
            value = getattr(host, 'current_project_root', '')
            return value() if callable(value) else value

        self.current_project_root = (
            current_project_root
            if current_project_root is not None else _default_root)
        self.settings = (
            settings if settings is not None
            else (getattr(host, 'settings', None) or {}))
        self.save = save
        self.schedule_save = schedule_save
        self.toast = toast
        self.load_revisions = load_revisions
        self.insert_chat_text = insert_chat_text
        self.reveal_message = reveal_message
        self.run_read = run_read if callable(run_read) else None
        self.confirm_large_file = (
            confirm_large_file if callable(confirm_large_file)
            else self._confirm_large_file)
        self.parent = parent or host
        self.window = None
        self._restored = False
        self._refresh_timer = None
        self._pending_refresh = {}
        self._load_jobs = {}
        self._load_tokens = {}
        self._pending_reader_state = {}
        self._watcher = None
        self._watched_dirs = set()

    # -- window lifecycle --------------------------------------------------

    def _create_window(self):
        window = FileViewerWindow(self.parent, self.parent)
        window.open_external.connect(self._open_external)
        window.open_external_at.connect(self._open_external_at)
        window.reload_requested.connect(self._reload)
        window.reopen_requested.connect(self._reopen)
        window.recent_requested.connect(self._open_recent)
        window.chat_text_requested.connect(self._send_to_chat)
        window.reveal_in_chat_requested.connect(self._reveal_in_chat)
        window.closed.connect(self._window_closed)
        window.tabs_changed.connect(self._sync_watchers)
        window.restore_state({
            'geometry': self.settings.get('file_viewer_geometry'),
            'maximized': self.settings.get('file_viewer_maximized', False),
            'tab': self.settings.get('file_viewer_tab'),
        })
        window.set_new_tab_defaults({
            'wrap': bool(self.settings.get('file_viewer_wrap', False)),
            'font_size': self._viewer_font_size(),
        })
        window.set_recent_files(self.settings.get('file_viewer_recent', []))
        self.window = window
        return window

    def _window_closed(self):
        self._save_state()
        self._clear_watchers()

    # -- filesystem watching ----------------------------------------------

    def _ensure_watcher(self):
        if self._watcher is not None:
            return self._watcher
        if self.window is None:
            return None
        watcher = QFileSystemWatcher(self.window)
        watcher.fileChanged.connect(self._on_watched_change)
        watcher.directoryChanged.connect(self._on_directory_changed)
        self._watcher = watcher
        return watcher

    def _sync_watchers(self):
        window = self.window
        if window is None:
            return
        watcher = self._ensure_watcher()
        if watcher is None:
            return
        tabs = list(window._tabs())
        files = {str(tab.absolute_path) for tab in tabs if tab.absolute_path}
        dirs = {str(Path(path).parent) for path in files}
        current_files = set(watcher.files())
        current_dirs = set(watcher.directories())
        add_files = sorted(files - current_files)
        remove_files = sorted(current_files - files)
        add_dirs = sorted(dirs - current_dirs)
        remove_dirs = sorted(current_dirs - dirs)
        if remove_files:
            watcher.removePaths(remove_files)
        if remove_dirs:
            watcher.removePaths(remove_dirs)
        if add_files:
            watcher.addPaths(add_files)
        if add_dirs:
            watcher.addPaths(add_dirs)
        self._watched_dirs = dirs
        keep = set(files)
        keep.update(
            str(entry[0]) for entry in window._closed_tabs
            if entry and entry[0]
        )
        for path in list(self._pending_reader_state):
            if path not in keep:
                self._pending_reader_state.pop(path, None)

    def _clear_watchers(self):
        watcher = self._watcher
        if watcher is None:
            return
        paths = list(watcher.files()) + list(watcher.directories())
        if paths:
            watcher.removePaths(paths)
        self._watched_dirs.clear()

    def _on_watched_change(self, path):
        path = str(path)
        if self.window is None:
            return
        tab = next(
            (item for item in self.window._tabs()
             if str(item.absolute_path or "") == path),
            None,
        )
        if tab is not None and tab.chat_id:
            self.refresh_open_tabs(tab.chat_id, [path])

    def _on_directory_changed(self, path):
        path = str(path)
        if path not in self._watched_dirs or self.window is None:
            return
        changed = []
        for tab in list(self.window._tabs()):
            absolute = str(tab.absolute_path or "")
            if not absolute or str(Path(absolute).parent) != path:
                continue
            if tab.chat_id:
                changed.append((tab.chat_id, absolute))
        for chat_id, absolute in changed:
            self.refresh_open_tabs(chat_id, [absolute])
        self._sync_watchers()

    def _save_state(self):
        if self.window is None:
            return
        state = self.window.save_state()
        self.settings['file_viewer_geometry'] = state.get('geometry', [])
        self.settings['file_viewer_maximized'] = bool(
            state.get('maximized', False))
        self.settings['file_viewer_tab'] = state.get('tab', {})
        tabs = []
        for entry in state.get('tabs', []):
            if not isinstance(entry, dict):
                continue
            entry = dict(entry)
            entry['chat_id'] = str(entry.get('chat_id') or '')
            tabs.append(entry)
        self.settings['file_viewer_tabs'] = tabs
        try:
            current = int(state.get('current', 0))
        except (TypeError, ValueError):
            current = 0
        self.settings['file_viewer_current'] = max(0, current)
        if callable(self.schedule_save):
            self.schedule_save(500)
        elif callable(self.save):
            self.save()

    def restore(self):
        """Restore the previous tab set once, after product startup."""
        if self._restored:
            return
        self._restored = True
        if not bool(self.settings.get('file_viewer_restore_tabs', True)):
            return
        entries = self.settings.get('file_viewer_tabs')
        if not isinstance(entries, list):
            return
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            absolute_path = str(entry.get('absolute_path') or '')
            path = str(entry.get('path') or '')
            if not absolute_path and not path:
                continue
            window = self.open_file(
                absolute_path or path,
                event_id=str(entry.get('revision') or ''),
                chat_id=str(entry.get('chat_id') or ''),
                remember=False,
                restore_state=entry,
            )
            if window is None:
                continue
        if self.window is not None and self.window.tabs.count():
            try:
                current = int(self.settings.get('file_viewer_current', 0))
            except (TypeError, ValueError):
                current = 0
            self.window.tabs.setCurrentIndex(
                max(0, min(self.window.tabs.count() - 1, current)))

    def _viewer_font_size(self):
        try:
            value = int(self.settings.get('file_viewer_font_size', 10))
        except (TypeError, ValueError):
            value = 10
        return max(6, min(48, value))

    def _recent_limit(self):
        try:
            value = int(self.settings.get('file_viewer_recent_limit', 10))
        except (TypeError, ValueError):
            value = 10
        return max(5, min(20, value))

    def _memory_limit(self):
        try:
            value = int(self.settings.get('file_viewer_memory_limit', 32))
        except (TypeError, ValueError):
            value = 32
        return max(8, min(256, value)) * 1024 * 1024

    def _enforce_memory_budget(self):
        if self.window is not None:
            self.window.release_for_budget(self._memory_limit())

    def _remember_recent(self, absolute_path, display_path, chat_id):
        entry = {
            'absolute_path': str(absolute_path or ''),
            'path': str(display_path or ''),
            'chat_id': str(chat_id or ''),
        }
        if not entry['absolute_path'] and not entry['path']:
            return
        recent = [
            item for item in self.settings.get('file_viewer_recent', [])
            if isinstance(item, dict)
            and item.get('absolute_path') != entry['absolute_path']
        ]
        recent.insert(0, entry)
        self.settings['file_viewer_recent'] = recent[:self._recent_limit()]
        if self.window is not None:
            self.window.set_recent_files(self.settings['file_viewer_recent'])
        if callable(self.schedule_save):
            self.schedule_save(500)
        elif callable(self.save):
            self.save()

    def _open_recent(self, absolute_path, display_path='', chat_id=''):
        return self.open_file(
            absolute_path or display_path,
            chat_id=str(chat_id or ''),
        )

    def _send_to_chat(self, text):
        text = str(text or '').strip()
        if not text:
            return
        if callable(self.insert_chat_text):
            self.insert_chat_text(text)
            return
        self._show_toast('Chat integration is not available.')

    def _reveal_in_chat(self, absolute_path, message_index):
        tab = self._find_open_tab(str(absolute_path))
        chat_id = str(tab.chat_id or '') if tab is not None else ''
        if (not chat_id or not callable(self.reveal_message)
                or not isinstance(message_index, int)
                or isinstance(message_index, bool) or message_index < 0):
            return
        self.reveal_message(chat_id, message_index)

    def close(self):
        self._pending_refresh.clear()
        if self._refresh_timer is not None:
            self._refresh_timer.stop()
        for job in self._load_jobs.values():
            try:
                job.cancel()
            except (AttributeError, RuntimeError):
                pass
        self._load_jobs.clear()
        self._load_tokens.clear()
        self._pending_reader_state.clear()
        if self.window is not None:
            self._save_state()
            self.window.close()

    def apply_theme(self):
        if self.window is not None and self.window.isVisible():
            self.window.apply_theme()

    # -- opening -----------------------------------------------------------

    def _chat_by_id(self, chat_id):
        return next(
            (chat for chat in self.chats
             if isinstance(chat, dict) and chat.get('id') == chat_id),
            None,
        )

    def _show_toast(self, message, timeout=6000):
        if callable(self.toast):
            self.toast(message, timeout=timeout)
            return
        show_toast = getattr(self.toast, 'show', None)
        if callable(show_toast):
            show_toast(message, timeout=timeout)
            return
        host = self.host
        shell = getattr(host, 'shell_feature', None) if host is not None else None
        show = getattr(shell, 'show_toast', None)
        if callable(show):
            show(message, timeout=timeout)

    def _root_for_chat(self, chat):
        current = self.current_project_root
        try:
            default_root = current() if callable(current) else current
        except (RuntimeError, TypeError, ValueError):
            default_root = ''
        return resolve_snapshot_root(chat, default_root)

    @staticmethod
    def _file_size(path):
        try:
            return Path(path).stat().st_size
        except OSError:
            return None

    @staticmethod
    def _human_size(value):
        value = max(0, int(value))
        if value >= 1024 ** 3:
            return f"{value / 1024 ** 3:.1f} GiB"
        if value >= 1024 ** 2:
            return f"{value / 1024 ** 2:.1f} MiB"
        if value >= 1024:
            return f"{value / 1024:.0f} KiB"
        return f"{value} B"

    def _confirm_large_file(self, path, size, max_bytes):
        parent = self.window
        if parent is None and isinstance(self.parent, QWidget):
            parent = self.parent
        box = QMessageBox(parent)
        box.setObjectName("confirmDialog")
        box.setWindowTitle("Large file")
        box.setText(
            f"{path} is {self._human_size(size)}. The viewer shows the first "
            f"{self._human_size(max_bytes)}.\n\n"
            "Open the first part here, or hand the file to the system's "
            "default application.")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setIconPixmap(confirmation_badge("alert", "warning"))
        truncate = QPushButton("Open first 4 MiB")
        truncate.setObjectName("primary")
        external = QPushButton("Open externally")
        external.setObjectName("quiet")
        cancel = QPushButton("Cancel")
        cancel.setObjectName("quiet")
        box.addButton(truncate, QMessageBox.ButtonRole.AcceptRole)
        box.addButton(external, QMessageBox.ButtonRole.ActionRole)
        box.addButton(cancel, QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(truncate)
        box.setEscapeButton(cancel)
        install_window_chrome(box, auto_size=True)
        box.exec()
        clicked = box.clickedButton()
        if clicked is truncate:
            return "truncate"
        if clicked is external:
            return "external"
        return "cancel"

    def _large_file_allowed(self, target):
        size = self._file_size(target.resolved)
        if size is None or size <= MAX_VIEW_BYTES:
            return True
        choice = str(self.confirm_large_file(
            target.display_path, size, MAX_VIEW_BYTES) or "cancel")
        if choice == "external":
            self._open_external(target.resolved)
            return False
        return choice == "truncate"

    def open_file(self, path, *, event_id='', chat_id=None, source='local',
                  server_values=None, remember=True, restore_state=None):
        """Open ``path`` in File Viewer, focusing ``event_id`` if supplied.

        Files inside the project open immediately with a loading tab; the
        snapshot is built on a worker thread when ``run_read`` is available.
        Files outside the project still load synchronously because their
        recorded-external permission depends on the projected history.
        """
        if chat_id is None:
            chat_id = str(self._active_id() or '')
        else:
            chat_id = str(chat_id)
        chat = self._chat_by_id(chat_id) if chat_id else None
        if chat is None:
            # Standalone opening: a stale chat id, or no chat at all, must not
            # prevent the reader from opening an absolute path.
            chat = {}
            chat_id = ""
        raw = str(path or '').strip()
        if not raw:
            self._show_toast('No file path was supplied.')
            return None
        root = self._root_for_chat(chat)
        target = prepare_file_target(raw, root)
        if target is None:
            self._show_toast(
                'Choose a project folder or open an absolute path.')
            return None
        if not self._large_file_allowed(target):
            return None
        if not target.inside:
            prepared = self._load(raw, chat, server_values=server_values)
            if prepared is None:
                self._show_toast('No file path was supplied.')
                return None
            if chat_id and not prepared.recorded_external:
                self._show_toast('That file is outside the project.')
                return None
            return self._present_snapshot(
                prepared, chat_id=chat_id, event_id=event_id,
                remember=remember, restore_state=restore_state)

        window = self._ensure_window()
        tab = window.open_pending(
            target.display_path,
            absolute_path=target.resolved,
            root=target.root,
            chat_id=chat_id,
        )
        if restore_state is not None:
            tab.restore_state(restore_state)
            self._pending_reader_state[target.resolved] = restore_state
        self._present_window(window)
        if remember:
            self._remember_recent(
                target.resolved, target.display_path, chat_id)
        token = self._next_load_token(target.resolved)
        self._start_load(
            target.resolved, raw, chat, token, root=root,
            event_id=str(event_id or ''), server_values=server_values,
            chat_id=chat_id)
        return window

    def _ensure_window(self):
        if self.window is None:
            self._create_window()
        return self.window

    def _present_window(self, window):
        window.apply_theme()
        window._restore_maximized = bool(
            self.settings.get('file_viewer_maximized', False))
        if not window.isVisible() or window.isMinimized():
            if window.isMinimized():
                window.showNormal()
            else:
                window.show()
            if getattr(window, '_restore_maximized', False):
                window.showMaximized()
        window.raise_()
        window.activateWindow()

    def _present_snapshot(self, snapshot: FileSnapshot, *, chat_id,
                          event_id='', remember=True, restore_state=None):
        window = self._ensure_window()
        tab = window.open_file(
            snapshot.display_path,
            history=snapshot.history,
            current_text=snapshot.current_text,
            focus_event_id=str(event_id or ''),
            error=snapshot.error,
            external=not snapshot.inside,
            absolute_path=snapshot.resolved,
            root=snapshot.root,
            current_truncated=snapshot.current_truncated,
            drift=snapshot.drift,
            chat_id=chat_id,
        )
        if restore_state is not None:
            tab.restore_state(restore_state)
        tab.set_encoding(snapshot.encoding)
        reader_state = self._pending_reader_state.pop(snapshot.resolved, None)
        if reader_state is None and restore_state is not None:
            reader_state = restore_state
        if reader_state is not None:
            tab.restore_reader_state(reader_state)
        self._present_window(window)
        if remember:
            self._remember_recent(
                snapshot.resolved, snapshot.display_path, chat_id)
        self._report_snapshot_issue(snapshot)
        self._enforce_memory_budget()
        return window

    def _next_load_token(self, key):
        token = int(self._load_tokens.get(key, 0)) + 1
        self._load_tokens[key] = token
        return token

    def _snapshot_for_load(self, chat, *, root=None):
        """Capture an immutable-enough snapshot on the GUI thread before worker I/O."""
        if root is None:
            root = self._root_for_chat(chat)
        if not isinstance(chat, dict):
            return {}, root, (None, None)
        chat_id = str(chat.get("id") or "")
        messages = chat.get("messages")
        copied_messages = []
        if isinstance(messages, list):
            # Avoid forcing full materialization of paged/lazy transcripts;
            # copy only resident messages or materialized lists.
            if getattr(messages, "_lazy_messages", False):
                if getattr(messages, "complete", False):
                    copied_messages = [
                        dict(msg) for msg in list(messages.all())
                        if isinstance(msg, dict)
                    ]
                else:
                    window = getattr(messages, "_window", None)
                    appended = getattr(messages, "_appended", None)
                    if isinstance(window, dict):
                        copied_messages.extend(
                            dict(window[idx]) for idx in sorted(window)
                            if isinstance(window[idx], dict)
                        )
                    if isinstance(appended, list):
                        copied_messages.extend(
                            dict(msg) for msg in list(appended)
                            if isinstance(msg, dict)
                        )
            else:
                copied_messages = [
                    dict(msg) for msg in list(messages)
                    if isinstance(msg, dict)
                ]
        chat_copy = {
            key: value for key, value in chat.items() if key != "messages"
        }
        chat_copy["messages"] = copied_messages
        req_pair = (None, None)
        if chat_id and callable(self.request_for_chat):
            req_id, req = self.request_for_chat(chat_id)
            if isinstance(req, dict):
                req_copy = dict(req)
                if isinstance(req.get("tool_events"), list):
                    req_copy["tool_events"] = [
                        dict(ev) if isinstance(ev, dict) else ev
                        for ev in list(req["tool_events"])
                    ]
                req_pair = (req_id, req_copy)
            else:
                req_pair = (req_id, req)
        return chat_copy, root, req_pair

    def _start_load(self, key, raw, chat, token, *, root=None, event_id='',
                    server_values=None, chat_id=''):
        if self.run_read is None:
            snapshot = self._load(
                raw, chat, root=root, server_values=server_values)
            self._deliver_snapshot(
                key, token, snapshot, event_id=event_id, chat_id=chat_id)
            return
        chat_snapshot, resolved_root, req_pair = self._snapshot_for_load(
            chat, root=root)
        job = self.run_read(
            lambda: self._load(
                raw, chat_snapshot, root=resolved_root,
                server_values=server_values, request_pair=req_pair),
            lambda snapshot: self._deliver_snapshot(
                key, token, snapshot, event_id=event_id, chat_id=chat_id),
            lambda message: self._fail_load(key, token, message),
        )
        if job is not None:
            self._load_jobs[key] = job

    def _deliver_snapshot(self, key, token, snapshot: FileSnapshot | None,
                          *, event_id='', chat_id=''):
        if self._load_tokens.get(key) != token:
            return
        self._load_jobs.pop(key, None)
        if snapshot is None:
            self._fail_load(key, token, 'No file path was supplied.')
            return
        window = self.window
        if window is None:
            return
        tab = window.fill_file(
            snapshot.display_path,
            history=snapshot.history,
            current_text=snapshot.current_text,
            focus_event_id=str(event_id or ''),
            error=snapshot.error,
            external=not snapshot.inside,
            absolute_path=snapshot.resolved,
            root=snapshot.root,
            current_truncated=snapshot.current_truncated,
            drift=snapshot.drift,
            chat_id=chat_id,
        )
        reader_state = self._pending_reader_state.pop(snapshot.resolved, None)
        if reader_state is not None and tab is not None:
            tab.restore_reader_state(reader_state)
        if tab is not None:
            tab.set_encoding(snapshot.encoding)
        self._report_snapshot_issue(snapshot)
        self._enforce_memory_budget()

    def _fail_load(self, key, token, message):
        if self._load_tokens.get(key) != token:
            return
        self._load_jobs.pop(key, None)
        self._pending_reader_state.pop(key, None)
        window = self.window
        if window is not None:
            window.fail_file(
                key, str(message or 'The file could not be opened.'))

    def _report_snapshot_issue(self, snapshot: FileSnapshot):
        if snapshot.revision_error:
            self._show_toast(
                f'Exact revisions are unavailable: {snapshot.revision_error}')

    def _load(self, path, chat, *, root=None, server_values=None,
              request_pair=None):
        """Collect one file snapshot without touching the viewer widgets."""
        if root is None:
            root = self._root_for_chat(chat)
        req_lookup = (
            (lambda _chat_id: request_pair)
            if request_pair is not None
            else self.request_for_chat
        )
        return build_file_snapshot(
            chat,
            path,
            root=root,
            load_revisions=self.load_revisions,
            request_for_chat=req_lookup,
            server_values=server_values,
        )

    def _active_id(self):
        value = self.active_chat_id
        try:
            return value() if callable(value) else value
        except (RuntimeError, TypeError, ValueError):
            return ''

    def _find_open_tab(self, absolute_path, display_path=''):
        window = self.window
        if window is None:
            return None
        key = str(absolute_path or display_path)
        return next(
            (tab for tab in window._tabs()
             if (tab.absolute_path or tab.path) == key),
            None,
        )

    def _reload(self, absolute_path, display_path='', event_id=''):
        absolute_path = str(absolute_path or '')
        tab = self._find_open_tab(absolute_path, display_path)
        window = self.window
        chat_id = str(tab.chat_id or '') if tab is not None else ''
        released_state = (
            tab.released_state
            if tab is not None and tab.released else None)
        if tab is not None and window is not None:
            chat = self._chat_by_id(chat_id) if chat_id else {}
            if chat is not None:
                snapshot = self._load(absolute_path or display_path, chat)
                if snapshot is not None:
                    refreshed = window.refresh_file(
                        snapshot.display_path,
                        history=snapshot.history,
                        current_text=snapshot.current_text,
                        error=snapshot.error,
                        external=not snapshot.inside,
                        absolute_path=snapshot.resolved,
                        root=snapshot.root,
                        current_truncated=snapshot.current_truncated,
                        drift=snapshot.drift,
                        chat_id=chat_id,
                    )
                    self._report_snapshot_issue(snapshot)
                    if refreshed is not None:
                        refreshed.set_encoding(snapshot.encoding)
                        if released_state is not None:
                            refreshed.restore_released_state(released_state)
                        self._enforce_memory_budget()
                        return window
        return self.open_file(
            absolute_path or display_path, event_id=event_id,
            chat_id=chat_id)

    def _reopen(self, absolute_path, display_path='', event_id='', chat_id='',
                state=None):
        return self.open_file(
            absolute_path or display_path,
            event_id=event_id,
            chat_id=str(chat_id or ''),
            restore_state=state,
        )

    # -- live refresh ------------------------------------------------------

    def refresh_open_tabs(self, chat_id=None, paths=None):
        """Refresh open tabs after agent file activity, without focusing them.

        ``paths`` may be project-relative or absolute; ``None`` refreshes every
        open tab belonging to ``chat_id``.  Calls are debounced so one
        multi-file agent step rebuilds each tab once.
        """
        if self.window is None:
            return
        if chat_id is None:
            chat_id = str(self._active_id() or '')
        else:
            chat_id = str(chat_id)
        requested = None
        if paths is not None:
            if isinstance(paths, str):
                requested = {paths} if paths.strip() else set()
            else:
                requested = {str(item) for item in paths if item}
            if not requested:
                return
        pending = self._pending_refresh
        if requested is None:
            pending[chat_id] = None
        elif chat_id not in pending:
            pending[chat_id] = set(requested)
        elif pending[chat_id] is not None:
            pending[chat_id].update(requested)
        timer = self._ensure_refresh_timer()
        if timer is None:
            self._flush_refresh()
        else:
            timer.start()

    def _ensure_refresh_timer(self):
        if self._refresh_timer is not None:
            return self._refresh_timer
        if QCoreApplication.instance() is None:
            return None
        timer = QTimer()
        timer.setSingleShot(True)
        timer.setInterval(200)
        timer.timeout.connect(self._flush_refresh)
        self._refresh_timer = timer
        return timer

    def _flush_refresh(self):
        timer = self._refresh_timer
        if timer is not None:
            timer.stop()
        pending, self._pending_refresh = self._pending_refresh, {}
        if self.window is None:
            return
        for chat_id, paths in pending.items():
            self._refresh_chat_tabs(chat_id, paths)
        self._sync_watchers()

    def _refresh_chat_tabs(self, chat_id, paths):
        window = self.window
        if window is None:
            return
        chat = self._chat_by_id(chat_id)
        if chat is None and chat_id:
            return
        chat = chat or {}
        root = str(self._root_for_chat(chat) or "")
        wanted = None
        if paths is not None:
            wanted = {
                normalize_revision_path(str(item), root)
                for item in paths
                if str(item or '').strip()
            }
            if not wanted:
                return
        for tab in list(window._tabs()):
            absolute_path = str(tab.absolute_path or '')
            if str(tab.chat_id or '') != chat_id:
                continue
            if wanted is not None:
                candidates = {
                    normalize_revision_path(tab.path, root),
                    normalize_revision_path(absolute_path, root),
                }
                if not candidates & wanted:
                    continue
            prepared = self._load(absolute_path or tab.path, chat)
            if prepared is None:
                continue
            refreshed = window.refresh_file(
                prepared.display_path,
                history=prepared.history,
                current_text=prepared.current_text,
                error=prepared.error,
                external=not prepared.inside,
                absolute_path=prepared.resolved,
                root=prepared.root,
                current_truncated=prepared.current_truncated,
                drift=prepared.drift,
                chat_id=chat_id,
            )
            if refreshed is not None:
                refreshed.set_encoding(prepared.encoding)
        self._enforce_memory_budget()

    def _open_external(self, path):
        try:
            candidate = Path(path).expanduser()
        except (OSError, ValueError):
            self._show_toast('That file path is not valid.')
            return
        if not candidate.is_file():
            self._show_toast('That file is no longer available.')
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(candidate)))

    def _open_external_at(self, path, line):
        try:
            candidate = Path(path).expanduser()
        except (OSError, ValueError):
            self._show_toast('That file path is not valid.')
            return
        if not candidate.is_file():
            self._show_toast('That file is no longer available.')
            return
        url = QUrl.fromLocalFile(str(candidate))
        if isinstance(line, int) and not isinstance(line, bool) and line > 0:
            url.setFragment(f'L{line}')
        QDesktopServices.openUrl(url)

"""Mirror window registry and lifecycle controller."""

from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import QPoint

from skynet.ui.chat.mirror_window import MirrorWindow


class MirrorController:
    """Own the chat_id -> Mirror window registry and lifecycle."""

    def __init__(self, window):
        self.window = window
        self._windows: dict[str, MirrorWindow] = {}
        self._geometry: dict[str, list[int]] = {}
        self._drafts: dict[str, dict] = {}

    def has_mirror(self, chat_id) -> bool:
        chat_id = str(chat_id or "")
        return chat_id in self._windows

    def mirror_for(self, chat_id):
        return self._windows.get(str(chat_id or ""))

    def drafts_for(self, chat_id):
        return self._drafts.get(str(chat_id or ""), {})

    def remember_drafts(self, chat_id, host):
        self._drafts[str(chat_id)] = {
            "drafts": deepcopy(host.drafts),
            "context_drafts": deepcopy(host.context_drafts),
        }

    def can_open(self, chat_id) -> bool:
        chat_id = str(chat_id or "")
        if not chat_id:
            return False
        chat = next(
            (item for item in self.window.chats
             if isinstance(item, dict) and str(item.get("id")) == chat_id),
            None)
        if chat is None:
            return False
        return bool(chat.get("messages"))

    def open_for_chat(self, chat_id):
        chat_id = str(chat_id or "")
        existing = self._windows.get(chat_id)
        if existing is not None:
            existing.showNormal()
            existing.raise_()
            existing.activateWindow()
            return existing
        if not self.can_open(chat_id):
            return None
        window = MirrorWindow(self.window, chat_id, self)
        self._windows[chat_id] = window
        geometry = self._geometry.get(chat_id)
        if geometry:
            try:
                window.setGeometry(*geometry)
            except (TypeError, ValueError):
                pass
        else:
            self._place_offset(window)
        window.show()
        window.raise_()
        window.activateWindow()
        self.refresh_glyph()
        self._render_sidebar()
        return window

    def _render_sidebar(self):
        recents = getattr(self.window, "recents_feature", None)
        render = getattr(recents, "render_sidebar_recent", None)
        if callable(render):
            try:
                render()
            except RuntimeError:
                pass

    def _place_offset(self, window):
        main = self.window
        x = main.x() + 48
        y = main.y() + 48
        screen = main.screen()
        if screen is not None:
            area = screen.availableGeometry()
            if not area.contains(QPoint(x, y)):
                x = area.left() + 48
                y = area.top() + 48
        window.move(x, y)

    def focus(self, chat_id):
        window = self._windows.get(str(chat_id or ""))
        if window is not None:
            window.showNormal()
            window.raise_()
            window.activateWindow()
            return True
        return False

    def toggle_for_chat(self, chat_id):
        chat_id = str(chat_id or "")
        if chat_id in self._windows:
            return self.focus(chat_id)
        return self.open_for_chat(chat_id) is not None

    def window_closed(self, chat_id, window):
        current = self._windows.get(chat_id)
        if current is window:
            self._windows.pop(chat_id, None)
            geometry = getattr(window, "_last_geometry", None)
            if geometry is not None:
                self._geometry[chat_id] = list(geometry.getRect())
        self.refresh_glyph()
        self._render_sidebar()

    def close_all(self):
        for chat_id, window in list(self._windows.items()):
            self.remember_drafts(chat_id, window.host)
            self._windows.pop(chat_id, None)
            window._unregister()
            try:
                window.close()
            except RuntimeError:
                pass
        self._drafts.clear()
        self._geometry.clear()
        self.refresh_glyph()

    def apply_theme(self):
        for window in list(self._windows.values()):
            try:
                window.apply_theme(force=True)
            except RuntimeError:
                continue

    def _for_each_brain_mark(self, method, *args, **kwargs):
        for window in list(self._windows.values()):
            page = getattr(window, "view", None)
            mark = getattr(page, "empty_chat_mark", None)
            if mark is None:
                continue
            callback = getattr(mark, method, None)
            if not callable(callback):
                continue
            try:
                callback(*args, **kwargs)
            except RuntimeError:
                continue

    def set_brain_activity(self, rate, active=None):
        self._for_each_brain_mark(
            "set_activity_rate", rate, active=active)

    def finish_brain_activity(self):
        self._for_each_brain_mark("finish_activity")

    def error_brain_activity(self):
        self._for_each_brain_mark("error_activity")

    def set_brain_state(self, state):
        """Compatibility bridge for terminal brain transitions."""
        normalized = str(state or "idle").strip().lower()
        if normalized == "done":
            self.finish_brain_activity()
        elif normalized == "error":
            self.error_brain_activity()

    def apply_presentation_layout(self, style_id=None):
        for window in list(self._windows.values()):
            apply_mirror = getattr(window, "apply_presentation_layout", None)
            if callable(apply_mirror):
                apply_mirror(style_id)

    def mirror_chat_ids(self):
        return set(self._windows)

    def notify_attendance(self):
        return {chat_id for chat_id, window in self._windows.items()
                if window.isVisible() and not window.isMinimized()
                and window.isActiveWindow()}

    def refresh_glyph(self):
        page = getattr(self.window, "chat_page_feature", None)
        update = getattr(page, "refresh_mirror_glyph", None)
        if callable(update):
            update()

    def delete_chats(self, chat_ids):
        for chat_id in list(chat_ids):
            chat_id = str(chat_id)
            window = self._windows.pop(chat_id, None)
            if window is not None:
                window._unregister()
                try:
                    window.close()
                except RuntimeError:
                    pass
            self._drafts.pop(chat_id, None)
            self._geometry.pop(chat_id, None)
        self.refresh_glyph()

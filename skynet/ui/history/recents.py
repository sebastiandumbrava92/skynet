"""Sidebar Recent Chats behavior: entries, actions, and History routing."""

from datetime import datetime
from pathlib import Path

from skynet.domain.injection import pick
from skynet.ui.ports.host_adapters import (
    HostAgentStatus,
    HostConversationMenu,
    HostPageState,
    HostPersistence,
    HostRecentsPanels,
    HostSessionChats,
    HostStatusSink,
    HostToastSink,
)
from skynet.ui.shared.widgets.dialogs import confirm_action
from skynet.ui.shared.widgets.recents import MAX_ENTRIES


def _recent_time_text(timestamp, now=None):
    """Compact, human-readable activity age for a sidebar row."""
    try:
        value = datetime.fromtimestamp(float(timestamp))
    except (TypeError, ValueError, OSError, OverflowError):
        return ""
    if value.year < 2000:
        return ""
    current = now or datetime.now()
    seconds = max(0.0, (current - value).total_seconds())
    if seconds < 60:
        return "now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h"
    days = max(1, int(seconds // 86400))
    if days < 7:
        return f"{days}d"
    if value.year == current.year:
        return value.strftime("%b %d")
    return value.strftime("%Y")


def _recent_status_kind(status):
    status = str(status or "")
    if status.startswith(("Needs answer", "Needs attention", "Awaiting approval")):
        return "attention"
    if status:
        return "active"
    return ""


def _project_label(root):
    root = str(root or "").strip()
    if not root:
        return ""
    try:
        return Path(root).name or root
    except (OSError, ValueError):
        return root


class RecentsFeature:
    """Sidebar Recents behavior with explicit collaborators."""

    def __init__(
        self,
        host=None,
        *,
        chats=None,
        recents=None,
        settings=None,
        persistence=None,
        render=None,
        status=None,
        toast=None,
        page_state=None,
        agent_status=None,
        conversation_menu=None,
        panels=None,
        session=None,
        parent=None,
    ):
        self.chats = pick(chats, host, "chats", [])
        self.recents = pick(recents, host, "recents")
        self.settings = pick(settings, host, "settings", {})
        self.persistence = persistence or HostPersistence(host)
        self.render = render or self.render_sidebar_recent
        self.status = status or HostStatusSink(host)
        self.toast = toast or HostToastSink(host)
        self.page_state = page_state or HostPageState(host)
        self.agent_status = agent_status or HostAgentStatus(host)
        self.conversation_menu = conversation_menu or HostConversationMenu(host)
        self.panels = panels or HostRecentsPanels(host)
        self.session = session or HostSessionChats(host)
        self.parent = parent or host

    def _build_entries(self):
        existing = {
            chat['id'] for chat in self.chats
            if not chat.get('archived')
        }
        session_ids = self.session.ids()
        ordered = self.recents.visible_ids(existing)
        chats = {chat['id']: chat for chat in self.chats}
        entries = []
        for chat_id in ordered:
            if not chat_id:
                continue
            chat = chats.get(chat_id)
            if chat is None:
                continue
            title = str(chat.get('title') or 'New chat')
            project = _project_label(chat.get('project_root'))
            model = str(chat.get('model') or chat.get('connection_name') or '')
            meta = ' · '.join(part for part in (project, model) if part)
            status = self.agent_status.job_status(chat_id)
            busy = self.agent_status.request(chat_id)[1] is not None
            unread = self.recents.is_unread(chat_id)
            time_text = _recent_time_text(
                chat.get('last_user_submission') or chat.get('updated'))
            controller = getattr(self.parent, "mirror_controller", None)
            mirrored = bool(
                controller is not None and controller.has_mirror(chat_id))
            tooltip = '\n'.join(
                part for part in (
                    title, status, 'New reply' if unread else '',
                    'Mirror window open' if mirrored else '', meta) if part)
            accessible = ', '.join(
                part for part in (
                    title,
                    status or ('Running' if busy else ''),
                    'New reply' if unread else '',
                    'mirror open' if mirrored else '',
                    f'project {project}' if project else '',
                    f'model {model}' if model else '',
                    f'last active {time_text}' if time_text else '',
                ) if part)
            entries.append({
                'id': chat_id,
                'title': title,
                'meta': meta,
                'time': time_text,
                'status': status,
                'status_kind': _recent_status_kind(status),
                'busy': busy,
                'unread': unread,
                'favorite': bool(chat.get('favorite')),
                'pinned': self.recents.is_pinned(chat_id),
                'active': chat_id == self.page_state.active_chat_id(),
                'interacted': chat_id in session_ids,
                'mirror': mirrored,
                'tooltip': tooltip or title,
                'accessible': accessible or title,
            })
        return entries

    def _render_sidebar_recent(self):
        entries = self._build_entries()
        visible = entries[:MAX_ENTRIES]
        for panel in self.panels.panels():
            if panel is not None:
                panel.set_entries(visible, len(visible))

    def _mark_recent_unread(self, chat_id):
        """Flag a completed turn unless the user is already viewing that chat."""
        if not chat_id:
            return False
        if (self.page_state.current_page() == 'Chat'
                and self.page_state.active_chat_id() == chat_id):
            return False
        if not self.recents.mark_unread(chat_id):
            return False
        self.render()
        return True

    def _mark_recent_read(self, chat_id):
        """Clear the completed-turn marker once a chat is opened."""
        if not chat_id or not self.recents.mark_read(chat_id):
            return False
        self.persistence.save()
        self.render()
        return True

    def _recent_context_menu(self, chat_id, position):
        menu = self.conversation_menu.menu(chat_id, 'recents')
        if menu is not None:
            menu.exec(position)
            menu.deleteLater()

    def _remove_recent_chat(self, chat_id):
        recents = self.recents
        if recents is None or not recents.hide(chat_id):
            if recents is not None and recents.is_pinned(chat_id):
                self.status.show(
                    'Unpin this conversation before hiding it from Recents.', 5000)
            return
        self.persistence.save()
        self.render()
        self.toast.show(
            'Hidden from Recents',
            action_text='Undo',
            callback=lambda: self._undo_hide_recent(chat_id),
            timeout=6000,
        )

    def _undo_hide_recent(self, chat_id):
        if self.recents.unhide(chat_id):
            self.persistence.save()
            self.render()
            self.status.show('Restored to Recents.', 4000)

    def _set_recent_pinned(self, chat_id, pinned):
        if pinned:
            self.recents.pin(chat_id)
            message = 'Pinned to Recents.'
        else:
            self.recents.unpin(chat_id)
            message = 'Unpinned from Recents.'
        self.persistence.save()
        self.render()
        self.status.show(message, 4000)

    def _clear_recents(self):
        if not len(self.recents):
            return False
        confirmed = confirm_action(
            self.parent,
            'Clear recent chats',
            'Clear the Recent Chats list? Conversations will stay in History.',
            confirm_text='Clear',
            cancel_text='Cancel',
            icon_name='recents',
        )
        if not confirmed:
            return False
        active_chat_id = self.page_state.active_chat_id()
        keep_active = (
            bool(active_chat_id) and self.page_state.current_page() == 'Chat')
        self.recents.clear()
        if keep_active:
            # The conversation on screen should stay in Recents so clearing the
            # list never drops the user's current context.
            self.recents.mark_active(active_chat_id)
        self.persistence.save()
        self.render()
        self.status.show('Recent chats cleared.', 4000)
        return True

    def _recents_collapsed_changed(self, collapsed):
        self.settings['recents_collapsed'] = bool(collapsed)
        self.persistence.save()

    def render_sidebar_recent(self, *args, **kwargs):
        """Public feature API for render sidebar recent."""
        return self._render_sidebar_recent(*args, **kwargs)

    def mark_recent_unread(self, *args, **kwargs):
        """Public feature API for mark recent unread."""
        return self._mark_recent_unread(*args, **kwargs)

    def clear_recents(self, *args, **kwargs):
        """Public feature API for clear recents."""
        return self._clear_recents(*args, **kwargs)

    def mark_recent_read(self, *args, **kwargs):
        """Public feature API for mark recent read."""
        return self._mark_recent_read(*args, **kwargs)

    def recent_context_menu(self, *args, **kwargs):
        """Public feature API for recent context menu."""
        return self._recent_context_menu(*args, **kwargs)

    def recents_collapsed_changed(self, *args, **kwargs):
        """Public feature API for recents collapsed changed."""
        return self._recents_collapsed_changed(*args, **kwargs)

    def remove_recent_chat(self, *args, **kwargs):
        """Public feature API for remove recent chat."""
        return self._remove_recent_chat(*args, **kwargs)

    def set_recent_pinned(self, *args, **kwargs):
        """Public feature API for set recent pinned."""
        return self._set_recent_pinned(*args, **kwargs)



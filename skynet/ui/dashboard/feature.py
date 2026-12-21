"""Extracted page and feature behavior for Skynet: DashboardMixin."""

import re
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QListWidget,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from skynet.domain.chat_data import (
    chat_message_count,
    model_capabilities,
    model_context_limit,
)
from skynet.domain.injection import pick
from skynet.settings import is_opencode_agent_provider
from skynet.ui.dashboard.empty_mark import DashboardEmptyMark
from skynet.ui.dashboard.history_card import (
    DashboardHistoryCard,
    DashboardItemDelegate,
)
from skynet.ui.dashboard.state import DashboardState
from skynet.ui.ports.host_adapters import (
    HostPageActions,
    HostPersistence,
    HostStatusSink,
    HostToastSink,
)
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import icon
from skynet.ui.shared.widgets.components import label
from skynet.ui.shared.widgets.conversation_list import ConversationList, ConversationPage
from skynet.ui.shared.widgets.dashboard_cards import DashboardCards

# The dashboard is a resume surface: the most recently active conversations are
# compact rows. Bound the rendered rows so completion and theme refreshes do not
# scale with the entire session history; History remains the full list.
DASHBOARD_MAX_ROWS = 8
# Keep the conversation panel compact enough that extra rows scroll within it,
# so its own scrollbar is the position indicator instead of a distant page bar.
DASHBOARD_VISIBLE_ROWS = 5



class DashboardFeature:
    """Explicit dashboard feature; the window is the host."""

    def __init__(
        self,
        host: DashboardState | None = None,
        *,
        settings=None,
        chats=None,
        connections=None,
        requests=None,
        active_chat_id=None,
        request_for_chat=None,
        selected_profile=None,
        chat_context=None,
        last_context_tokens=None,
        persistence=None,
        toast=None,
        status=None,
        inline_open=None,
        inline_drafts=None,
        dismissed_chats=None,
        dismissed_at=None,
        dirty=None,
        activity_events=None,
        parent=None,
        actions=None,
    ):
        self._host = host
        self.actions = actions or HostPageActions(host)
        self.settings = pick(settings, host, "settings", {})
        self.chats = pick(chats, host, "chats", [])
        self.connections = pick(connections, host, "connections", [])
        self.requests = pick(requests, host, "requests", {})
        self.active_chat_id = active_chat_id or (
            lambda: getattr(host, "active_chat_id", ""))
        self.request_for_chat = request_for_chat or host.workspace_feature.request_for_chat
        self.selected_profile = selected_profile or host.workspace_feature.selected_profile
        self.chat_context = chat_context or host.workspace_feature.chat_context
        self.last_context_tokens = last_context_tokens or host.chat_runtime_feature.last_context_tokens
        self.persistence = persistence or HostPersistence(host)
        self.toast = toast or HostToastSink(host)
        self.status = status or HostStatusSink(host)
        self.inline_open = pick(inline_open, host, "dashboard_inline_open", set()) or set()
        self.inline_drafts = pick(inline_drafts, host, "dashboard_inline_drafts", {}) or {}
        self.dismissed_chats = pick(
            dismissed_chats, host, "dashboard_dismissed_chats", set()) or set()
        self.dismissed_at = pick(dismissed_at, host, "dashboard_dismissed_at", {}) or {}
        self.dirty = pick(dirty, host, "dashboard_dirty", True) if dirty is not None else True
        # Keep the host's list identity even while it is empty. Replacing an
        # empty list here makes record_activity() append to the host list while
        # the unread-count reader sees a different, permanently empty list.
        self.activity_events = pick(
            activity_events, host, "activity_events", None)
        if not isinstance(self.activity_events, list):
            self.activity_events = []
        self.parent = parent or host

    def _make_dashboard_page(self):
        host = self._host
        page = ConversationPage(scrollable=True)
        self.dashboard_scroll_area = page.scroll_area
        self.dashboard_scroll_fade = page.scroll_fade
        # Keep the dashboard from stretching conversation rows across an
        # ultrawide window. The scroll area centers the capped column.
        page.content.setMaximumWidth(1240)
        area = page.findChild(QScrollArea)
        if area is not None:
            area.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        _, layout = self.actions.page_container(page.content)
        self._make_dashboard_hero(layout, host)
        self._make_dashboard_live(layout, host)
        self._make_recent_section(layout, page)
        layout.addStretch(1)
        self._render_dashboard_chats()
        return page

    def _make_dashboard_hero(self, layout, host):
        hero = QFrame()
        hero.setObjectName("dashboardToolbar")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(16, 12, 16, 12)
        hero_layout.setSpacing(26)
        copy = QVBoxLayout()
        copy.setSpacing(3)
        copy.addWidget(label("WORKSPACE", "dashboardEyebrow"))
        self.dashboard_context = label("", "welcomeMeta")
        self.dashboard_context.setTextFormat(Qt.TextFormat.PlainText)
        self.dashboard_context.setWordWrap(True)
        copy.addWidget(self.dashboard_context)
        hero_actions = QHBoxLayout()
        hero_actions.setSpacing(10)
        start_chat = QPushButton("New chat")
        self.dashboard_start_button = start_chat
        start_chat.setObjectName("primary")
        start_chat.setMinimumHeight(39)
        start_chat.setIcon(icon("message", theme_color("accent_text"), 15))
        start_chat.clicked.connect(self.actions.new_chat)
        hero_actions.addWidget(start_chat)
        add_endpoint = QPushButton("Manage connections")
        add_endpoint.setObjectName("quiet")
        add_endpoint.clicked.connect(lambda: self.actions.open_settings_tab("Connections"))
        hero_actions.insertWidget(0, add_endpoint)
        hero_layout.addLayout(copy, 1)
        hero_layout.addLayout(hero_actions)
        layout.addWidget(hero)

    def _make_dashboard_live(self, layout, host):
        self.dashboard_live_cards = DashboardCards(host, actions=self.actions)
        layout.addWidget(self.dashboard_live_cards)

    def _make_recent_section(self, layout, page):
        columns = QHBoxLayout()
        columns.setSpacing(12)
        recent = QFrame()
        recent.setObjectName('dashboardSection')
        recent_layout = QVBoxLayout(recent)
        recent_layout.setContentsMargins(0, 0, 0, 0)
        recent_layout.setSpacing(12)
        recent_head = QHBoxLayout()
        recent_head.setContentsMargins(0, 0, 0, 0)
        self.dashboard_recent_title = label("Session conversations", "sectionTitle")
        recent_head.addWidget(self.dashboard_recent_title)
        recent_head.addStretch(1)
        all_chats = QPushButton("View history")
        all_chats.setObjectName("quiet")
        all_chats.setIcon(icon("arrow-right", theme_color("text_muted"), 13))
        all_chats.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        all_chats.clicked.connect(lambda: self.actions.navigate("History"))
        recent_head.addWidget(all_chats)
        recent_head_widget = QWidget()
        recent_head_widget.setFixedHeight(28)
        recent_head_widget.setLayout(recent_head)
        recent_layout.addWidget(recent_head_widget)

        self.dashboard_chat_list = ConversationList(selectable=False)
        self.dashboard_chat_list.setObjectName("dashboardChats")
        self.dashboard_chat_list.setSpacing(0)
        page.bind_list(self.dashboard_chat_list, self.dashboard_start_button)
        self.dashboard_chat_list.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.dashboard_chat_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.dashboard_chat_list.setVerticalScrollMode(
            QListWidget.ScrollMode.ScrollPerPixel)
        self.dashboard_chat_list.setToolTip("Double-click a conversation to continue where you left off")
        self.dashboard_chat_list.setItemDelegate(DashboardItemDelegate(self.dashboard_chat_list))
        self.actions.install_context_menu(self.dashboard_chat_list.viewport(), lambda pos: self.actions.conversation_list_menu(self.dashboard_chat_list, pos, 'dashboard'))
        recent_layout.addWidget(self.dashboard_chat_list)
        self._make_dashboard_empty(recent_layout)
        columns.addWidget(recent, 3)
        layout.addLayout(columns)

    def _make_dashboard_empty(self, recent_layout):
        self.dashboard_empty = QFrame()
        self.dashboard_empty.setObjectName("emptyState")
        self.dashboard_empty.setMinimumHeight(320)
        empty_layout = QVBoxLayout(self.dashboard_empty)
        empty_layout.setContentsMargins(8, 12, 8, 12)
        empty_layout.setSpacing(0)
        host = self._host
        self.dashboard_empty_mark = DashboardEmptyMark(
            self.dashboard_empty,
            motion=getattr(host, "motion", None),
            settings=self.settings,
            settings_service=getattr(host, "settings_service", None),
        )
        empty_layout.addWidget(self.dashboard_empty_mark, 1)
        recent_layout.addWidget(self.dashboard_empty, 1)
        shell = getattr(host, "shell_feature", None)
        source_mark = getattr(shell, "brain_mark", None)
        if source_mark is not None:
            self.dashboard_empty_mark.set_activity_rate(
                source_mark._input_rate,
                active=source_mark._agents_active,
            )
        self.dashboard_empty.hide()

    def _render_dashboard_chats(self, force=False):
        host = self._host
        if not hasattr(self, "dashboard_chat_list"):
            return
        if not hasattr(host, '_dashboard_inline_drafts'):
            self.inline_drafts = {}
        if not hasattr(host, '_dashboard_inline_open'):
            self.inline_open = set()
        if not hasattr(host, '_dashboard_dismissed_chats'):
            self.dismissed_chats = set()
        if not hasattr(host, '_dashboard_dismissed_at'):
            self.dismissed_at = {}
        # The sidebar is cheap and always current; the dashboard card list is
        # only synchronized when the page is actually visible.
        self.actions.render_sidebar_recent()
        active_id = self.active_chat_id()
        seen = set()
        candidates = []
        for chat in self.chats:
            chat_id = chat.get("id")
            if (not chat_id or chat_id in seen or chat.get("archived")
                    or chat_id not in host.session_chat_ids):
                continue
            seen.add(chat_id)
            candidates.append(chat)
        chats = sorted(candidates,
                       key=lambda chat: (
                           chat["id"] == active_id,
                           chat.get("last_user_submission", chat.get("updated", 0))),
                       reverse=True)
        dismissed = host.dashboard_dismissed_chats
        dismissed_at = host.dashboard_dismissed_at
        chat_by_id = {chat['id']: chat for chat in chats}
        for chat_id in list(dismissed):
            chat = chat_by_id.get(chat_id)
            if chat is None:
                dismissed.discard(chat_id)
                dismissed_at.pop(chat_id, None)
                continue
            stamp = dismissed_at.get(chat_id)
            if stamp is None:
                continue
            values = (chat.get('last_user_submission'), chat.get('updated'))
            activity = max((value for value in values
                            if isinstance(value, (int, float))
                            and not isinstance(value, bool)), default=0)
            if activity > stamp:
                dismissed.discard(chat_id)
                dismissed_at.pop(chat_id, None)
        available = [chat for chat in chats if chat['id'] not in dismissed]
        if not force and host.shell_feature.current_page != "Dashboard":
            self.dirty = True
            return
        self.dirty = False
        visible_chats = available[:DASHBOARD_MAX_ROWS]
        self.dashboard_chat_list.sync_rows(
            ((chat['id'], (chat, False)) for chat in visible_chats),
            self._update_dashboard_row)
        self._set_dashboard_list_height()
        self.dashboard_chat_list.setVisible(bool(visible_chats))
        if hasattr(self, "dashboard_empty"):
            self.dashboard_empty.setVisible(not available)
        if hasattr(self, "dashboard_recent_title"):
            self.dashboard_recent_title.setText(
                "Earlier conversations" if self.requests else "Session conversations")
        live_cards = getattr(self, "dashboard_live_cards", None)
        if live_cards is not None:
            live_cards.refresh()

    def _set_dashboard_list_height(self):
        """Size the panel to a short window of rows so its scrollbar can show."""
        rows = self.dashboard_chat_list
        count = rows.count()
        if not count:
            rows.setFixedHeight(0)
            return
        visible = min(count, DASHBOARD_VISIBLE_ROWS)
        rows.setFixedHeight(
            sum(rows.sizeHintForRow(i) for i in range(visible))
            + rows.spacing() * (visible + 1) + 2)

    def _dashboard_metadata(self, chat, *, include_messages=True):
        """The single-line trail beneath a conversation title."""
        parts = []
        model = chat.get('model') or chat.get('connection_name')
        if model:
            parts.append(str(model))
        project_root = chat.get('project_root')
        if project_root:
            name = Path(project_root).name or project_root
            parts.append(f'Project: {name}')
        if include_messages:
            count = chat_message_count(chat)
            if count:
                parts.append(f"{count} message{'s' if count != 1 else ''}")
        return '  ·  '.join(parts)

    @staticmethod
    def _dashboard_time(chat):
        """Return a short relative timestamp and its absolute tooltip."""
        updated = chat.get('updated')
        if not isinstance(updated, (int, float)) or isinstance(updated, bool):
            return '', ''
        try:
            stamp = datetime.fromtimestamp(updated)
        except (OverflowError, OSError, ValueError):
            return '', ''
        delta = max(0, time.time() - updated)
        if delta < 60:
            text = 'Just now'
        elif delta < 3600:
            text = f'{int(delta // 60)}m ago'
        elif delta < 86400:
            text = f'{int(delta // 3600)}h ago'
        elif delta < 172800:
            text = 'Yesterday'
        elif delta < 604800:
            text = f'{int(delta // 86400)}d ago'
        else:
            text = stamp.strftime('%b %d')
        return text, stamp.strftime('%b %d, %Y at %H:%M')

    def _update_dashboard_row(self, item, payload):
        host = self._host
        chat, _auto_featured = payload
        text = chat.get("title", "New chat")
        item.setText(text)
        _, full_metadata = self.actions.history_metadata(chat)
        metadata = self._dashboard_metadata(chat)
        short_metadata = self._dashboard_metadata(chat, include_messages=False) or metadata
        time_text, time_tooltip = self._dashboard_time(chat)
        status = self._chat_job_status(chat["id"])
        messages = chat.get('messages', [])
        messages_ready = not (
            getattr(messages, "_lazy_messages", False)
            and not getattr(messages, "loaded", False))
        pending_inbox = next(
            (message for message in reversed(messages)
             if message.get('inbox_status') in ('submitting', 'waiting')),
            None) if messages_ready else None
        if pending_inbox:
            inbox_status = ('Waiting for tool call…' if pending_inbox.get('inbox_delivery') == 'steer'
                            else 'Queued in OpenCode')
            status = f'{status} · {inbox_status}' if status else inbox_status
        item.setData(Qt.ItemDataRole.UserRole + 1,
                     f"{status}  ·  {metadata}" if status else metadata)
        preview = chat.get("preview")
        if not isinstance(preview, str):
            preview = ""
            if messages_ready:
                for message in reversed(messages):
                    if message.get("role") == "user" and message.get("content"):
                        preview = re.sub(
                            r"\s+", " ", str(message["content"])).strip()
                        break
        item.setData(Qt.ItemDataRole.UserRole + 2, preview)
        item.setData(Qt.ItemDataRole.UserRole + 5, bool(chat.get("favorite")))
        item.setToolTip(full_metadata
                        + (f"\nLast activity: {time_tooltip}" if time_tooltip else "")
                        + (f"\nStatus: {status}" if status else ""))
        request_id, request = self.request_for_chat(chat['id'])
        connection_id, _ = self.chat_context(chat)
        profile = next((p for p in self.connections if p['id'] == connection_id), {})
        active_opencode = bool(request and chat.get('opencode_session_id')
                               and is_opencode_agent_provider(profile))
        queueing = bool(request or host.queue.has(chat['id']))
        inline_open = chat['id'] in host.dashboard_inline_open
        draft = host.dashboard_inline_drafts.get(chat['id'], '')
        card = self.dashboard_chat_list.itemWidget(item)
        if card is not None:
            card.set_featured(False)
            card.update_summary(text, metadata, preview, status, active_opencode, queueing,
                                short_metadata, time_text, time_tooltip)
        else:
            card = DashboardHistoryCard(
                text, metadata, preview, status, active_opencode, queueing,
                editor_open=inline_open, draft=draft, short_metadata=short_metadata,
                parent=self.dashboard_chat_list, featured=False,
                time_text=time_text, time_tooltip=time_tooltip)
            card.size_changed.connect(lambda cid=chat['id']: self._resize_dashboard_card(cid))
            card.activated.connect(lambda cid=chat['id']: self.actions.load_chat(cid))
            card.dismissed.connect(lambda cid=chat['id']: self._dismiss_dashboard_chat(cid))
            card.editor_toggled.connect(
                lambda opened, cid=chat['id']:
                    self._set_dashboard_inline_open(cid, opened))
            card.composer.textChanged.connect(
                lambda cid=chat['id'], editor=card.composer:
                    self.inline_drafts.__setitem__(cid, editor.toPlainText()))
            card.prompt_submitted.connect(
                lambda message, delivery, cid=chat['id']:
                    self.actions.dashboard_submit_prompt(cid, message, delivery))
            self.dashboard_chat_list.setItemWidget(item, card)
        card.spinner.set_active(request is not None)
        if request is not None:
            # Apply the context already known for this request before arming the
            # live tracker. Rows can be rendered while another page is current
            # (navigation renders the Dashboard before switching to it), and
            # the live refresh skips off-screen trackers, which used to leave a
            # running agent stuck on "Context usage starting…" until the next
            # provider report.
            values = self._dashboard_context_values(chat, request)
            if values is None:
                card.update_context(
                    "Context usage starting…", None, False,
                    "Waiting for the first context report from this agent.",
                    "", visible=True)
            else:
                card.update_context(*values)
            host.live_views.set(
                request_id, 'dashboard_context_tracker',
                (card.context_label, card.context_meter, card.context_row))
            self.actions.refresh_response_activity(request)
        else:
            used = self.last_context_tokens(chat)
            values = self._saved_context_values(chat, used)
            if values is None:
                card.update_context()
            else:
                card.update_context(*values)
        self._resize_dashboard_card(chat['id'])

    def _dashboard_context_values(self, chat, request=None):
        """Use reported context on conversation rows, without output-rate estimates."""
        metrics = (request or {}).get('metrics') or {}
        used = metrics.get('context_tokens') if isinstance(metrics, dict) else None
        reported = isinstance(used, int) and not isinstance(used, bool) and used >= 0
        if not reported:
            used = self.last_context_tokens(chat)
        values = self._saved_context_values(chat, used)
        if reported and values is not None:
            text, percent, show_meter, _tooltip, meter_tooltip = values
            return (text, percent, show_meter,
                    'Context usage from the latest reported model step.', meter_tooltip)
        return values

    def _saved_context_values(self, chat, used_tokens):
        """Describe the most recent completed turn's context usage."""
        if used_tokens is None:
            return None
        connection_id, model = self.chat_context(chat)
        profile = next((p for p in self.connections if p['id'] == connection_id), None)
        limit = model_context_limit(profile, model)
        if limit:
            percent = max(0, min(100, round(used_tokens / max(1, limit) * 100)))
            return (f"Context {used_tokens:,} tokens {percent}%", percent, True,
                    "Context usage from the latest completed turn.",
                    f"Context usage relative to the model's {limit:,}-token context limit.")
        return (f"Context {used_tokens:,} tokens", None, False,
                "Context usage from the latest completed turn.",
                "This model has no published context limit.")

    def _resize_dashboard_card(self, chat_id):
        for row in range(self.dashboard_chat_list.count()):
            item = self.dashboard_chat_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) != chat_id:
                continue
            card = self.dashboard_chat_list.itemWidget(item)
            if card is not None:
                card.layout().activate()
                hint = card.sizeHint()
                if item.sizeHint() != hint:
                    item.setSizeHint(hint)
                self._set_dashboard_list_height()
            break

    def _stop_dashboard_chat(self, chat_id):
        """Stop one agent from the dashboard without opening its chat."""
        host = self._host
        request_id, _request = self.request_for_chat(chat_id)
        worker = host.workers.get(request_id) if request_id else None
        if worker is not None:
            worker.cancel()
            self.status.show("Stopping agent…", 3000)
        self._render_dashboard_chats()

    def _activity_log(self):
        """Return the one activity list shared with the header and popup."""
        host_events = getattr(self._host, "activity_events", None)
        if isinstance(host_events, list):
            # Keep the feature's reference aligned if the host replaced it.
            self.activity_events = host_events
            return host_events
        if not isinstance(self.activity_events, list):
            self.activity_events = []
        return self.activity_events

    def _record_activity(self, kind, title, chat_id="", model="", variant=""):
        """Keep a bounded, privacy-safe session log for the activity viewer."""
        host = self._host
        events = self._activity_log()
        title = str(title or "").strip()
        if not title:
            return
        events.insert(0, {
            "kind": str(kind or ""),
            "variant": str(variant or ""),
            "title": title,
            "chat_id": str(chat_id or ""),
            "model": str(model or ""),
            "created": time.time(),
            "read": False,
        })
        del events[40:]
        viewer = getattr(host.shell_feature, '_activity_popup', None)
        if viewer is not None and viewer.isVisible():
            viewer.refresh()
        self._update_activity_indicator()
        live_cards = getattr(self, "dashboard_live_cards", None)
        if live_cards is not None and getattr(host.shell_feature, "current_page", "") == "Dashboard":
            live_cards.refresh()

    def _activity_unread_count(self):
        events = self._activity_log()
        return sum(1 for event in events
                   if isinstance(event, dict) and not event.get("read", True))

    def _mark_activity_read(self):
        """Mark every recorded event read and clear the header indicator."""
        events = self._activity_log()
        changed = False
        for event in events:
            if isinstance(event, dict) and not event.get("read", True):
                event["read"] = True
                changed = True
        if changed:
            self._update_activity_indicator()

    def _update_activity_indicator(self):
        """Reflect the unread activity count on the header bell."""
        host = self._host
        count = self._activity_unread_count()
        button = getattr(host.shell_feature, "activity_button", None)
        if button is None:
            return
        tooltip = "Notifications & activity"
        if count:
            tooltip = f"{tooltip} · {count} unread"
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip)
        button.setIcon(icon(
            "bell", theme_color("accent" if count else "text_muted"), 17))
        badge = getattr(host.shell_feature, "activity_unread_badge", None)
        if badge is None:
            return
        badge.setVisible(bool(count))
        if not count:
            return
        text = str(count) if count < 10 else "9+"
        badge.setText(text)
        badge.resize(
            max(14, badge.fontMetrics().horizontalAdvance(text) + 9), 14)
        badge.move(button.width() - badge.width(), 0)

    def _dismiss_dashboard_chat(self, chat_id):
        host = self._host
        dismissed = host.dashboard_dismissed_chats
        if dismissed is None:
            dismissed = self.dismissed_chats = set()
        dismissed.add(chat_id)
        dismissed_at = host.dashboard_dismissed_at
        if not isinstance(dismissed_at, dict):
            dismissed_at = self.dismissed_at = {}
        dismissed_at[chat_id] = time.time()
        self._render_dashboard_chats()

    def _set_dashboard_inline_open(self, chat_id, opened):
        host = self._host
        values = host.dashboard_inline_open
        if values is None:
            values = self.inline_open = set()
        if opened:
            values.add(chat_id)
        else:
            values.discard(chat_id)

    def _chat_job_status(self, chat_id):
        request = next((request for request in self.requests.values() if request.get("chat_id") == chat_id), None)
        if not request:
            return ""
        if request.get('forms'):
            return 'Needs answer'
        if request.get('kind') == 'watch':
            return 'Following session'
        if request.get('phase') in ('Queued', 'Server retry scheduled', 'Compacting context'):
            return request['phase']
        model = request.get("model", "")
        if request.get("awaiting_approval"):
            return f"Awaiting approval · {model}"
        if request.get("kind") == "compact":
            return f"Compacting · {model}" if model else "Compacting"
        return f"Running · {model}" if model else "Running"

    def _check_chat_connection(self):
        profile = self.selected_profile()
        if profile:
            self.actions.test_connection(profile['id'], quiet=True)

    def _update_chat_status(self):
        host = self._host
        if not hasattr(host.chat_page_feature, 'context_button'):
            return
        profile = self.selected_profile()
        model = host.shell_feature.model_combo.currentText()
        state = (profile or {}).get('state', 'Not checked')
        host.chat_page_feature.chat_health.setText(state if profile else 'No connection')
        state_key = ('ok' if state == 'Connected' else 'error' if state == 'Unavailable'
                     else 'warn' if state == 'Checking…' else 'idle')
        host.chat_page_feature.chat_health.setProperty('state', state_key)
        host.chat_page_feature.chat_health.style().unpolish(host.chat_page_feature.chat_health)
        host.chat_page_feature.chat_health.style().polish(host.chat_page_feature.chat_health)
        icon_tint = {'ok': 'success', 'warn': 'warning', 'error': 'danger'}.get(state_key, 'text_faint')
        host.chat_page_feature.chat_health.setIcon(icon('wifi', theme_color(icon_tint), 14))
        host.chat_page_feature.chat_health.setEnabled(bool(profile) and state != 'Checking…')
        error = (profile or {}).get('last_error', '') if state == 'Unavailable' else ''
        host.chat_page_feature.chat_health.setToolTip(error or 'Click to check connection and refresh models')
        host.chat_page_feature.chat_connection_error.setText(error)
        host.chat_page_feature.chat_connection_error.setVisible(bool(error))
        connection_name = (profile or {}).get('name', 'No connection')
        if hasattr(host, 'sidebar_status_dot'):
            host.sidebar_status_dot.setProperty('state', state_key)
            host.sidebar_status_dot.style().unpolish(host.sidebar_status_dot)
            host.sidebar_status_dot.style().polish(host.sidebar_status_dot)
            host.sidebar_status_connection.setText(connection_name)
            host.sidebar_status_model.setText(model or 'Choose a model')
            host.sidebar_status.setToolTip(
                f'{connection_name}\n{model or "No model selected"}\n{state}'
                + (f'\n{error}' if error else ''))
        if hasattr(host.shell_feature, 'status_connection'):
            host.shell_feature.status_connection.setText(connection_name)
            host.shell_feature.status_model.setText(model or 'No model')
            host.shell_feature.status_connection.setToolTip(
                error or f'{connection_name} · {state}')
        caps = model_capabilities(profile, model)
        names = {True: 'supported', False: 'unavailable', None: 'unknown'}
        agent = bool(profile and is_opencode_agent_provider(profile))
        active = self.request_for_chat(self.active_chat_id())[0] is not None
        root = self.actions.current_project_root()
        host.chat_page_feature.agent_context_note.hide()
        thinking_available = bool(
            profile and model and caps['thinking'] is True
            and profile.get('provider') in ('Ollama', 'DeepSeek', 'Google Gemini'))
        host.chat_page_feature.thinking_check.setVisible(thinking_available)
        if agent:
            directory = root or str(Path.cwd())
            host.chat_page_feature.agent_context_note.setText(
                f"OpenCode workspace: {directory}  ·  Skynet Agent files and system prompts are excluded.")
            host.chat_page_feature.agent_context_note.setToolTip(
                "Only your latest message and explicitly attached files are sent. "
                "OpenCode manages its own session history and project instructions.")
            host.chat_page_feature.chat_capabilities.setText(
                'OpenCode Local · server-managed tools, reasoning, and permissions')
            host.chat_page_feature.chat_capabilities.setToolTip(
                'OpenCode runs the agent loop in the selected project. '
                'Tools and permissions are configured in OpenCode.')
            host.chat_page_feature.thinking_check.setEnabled(False)
            host.chat_page_feature.thinking_check.setToolTip('Reasoning is managed by OpenCode.')
        else:
            host.chat_page_feature.chat_capabilities.setText(' · '.join(f'{title}: {names[caps[key]]}' for key, title in
                                                     (('tools', 'Tools'), ('thinking', 'Thinking'))) if model else 'Select a model to begin')
            host.chat_page_feature.chat_capabilities.setToolTip('Capabilities come from detected model metadata. Other endpoints may not expose them.')
            host.chat_page_feature.thinking_check.setEnabled(
                not active and thinking_available)
            host.chat_page_feature.thinking_check.setToolTip(
                'This model does not support thinking.' if caps['thinking'] is False else
                'Ask this model to reason before answering. Thinking support is unknown '
                'until model metadata is available.' if caps['thinking'] is None else
                'Ask this model to reason before answering. Returned reasoning is shown '
                'in the transcript.')
            if model and caps['tools'] is not False:
                if not self.settings.get('project_tools_enabled', True):
                    tool_note = 'Tools disabled in Agent settings'
                elif not root:
                    tool_note = 'Choose a project to use tools'
                else:
                    tool_note = 'Project tools enabled' + ('; model support unknown' if caps['tools'] is None else '')
                host.chat_page_feature.chat_capabilities.setToolTip(tool_note + '. Capabilities come from detected model metadata.')
        count = len(host._context_drafts.get(self.active_chat_id(), []))
        host.chat_page_feature.context_button.setText('')
        host.chat_page_feature.context_button.setAccessibleName(f'Attach files ({count} attached)' if count else 'Attach files')
        host.chat_page_feature.context_button.setEnabled(True)
        host.chat_page_feature.context_button.setToolTip('Attach text files to your next message')
        connection = (profile or {}).get("name", "No connection")
        host.chat_page_feature.chat_capabilities.setToolTip(f"Model: {model}\nConnection: {connection}\nProject: {root or 'Choose a folder to enable tools'}\n" + host.chat_page_feature.chat_capabilities.toolTip())
        welcome = getattr(host, "welcome_selection", None)
        if welcome is not None:
            welcome.setText(f"{model or 'Choose a model'} · {connection}\nProject: {root or 'Choose a project folder to enable tools'}")
        dashboard_context = getattr(self, "dashboard_context", None)
        if dashboard_context is not None:
            dashboard_context.setText(
                f"{connection}  ·  {model or 'No model selected'}  ·  "
                f"{Path(root).name if root else 'No project'}")
        self.actions.refresh_attachment_chips(active)
        host.chat_page_feature.chat_capabilities.hide()

    def record_activity(self, *args, **kwargs):
        """Public feature API for record activity."""
        return self._record_activity(*args, **kwargs)

    def update_chat_status(self, *args, **kwargs):
        """Public feature API for update chat status."""
        return self._update_chat_status(*args, **kwargs)

    def render_dashboard_chats(self, *args, **kwargs):
        """Public feature API for render dashboard chats."""
        return self._render_dashboard_chats(*args, **kwargs)

    def saved_context_values(self, *args, **kwargs):
        """Public feature API for saved context values."""
        return self._saved_context_values(*args, **kwargs)

    def chat_job_status(self, *args, **kwargs):
        """Public feature API for chat job status."""
        return self._chat_job_status(*args, **kwargs)

    def check_chat_connection(self, *args, **kwargs):
        """Public feature API for check chat connection."""
        return self._check_chat_connection(*args, **kwargs)

    def dismiss_dashboard_chat(self, *args, **kwargs):
        """Public feature API for dismiss dashboard chat."""
        return self._dismiss_dashboard_chat(*args, **kwargs)

    def make_dashboard_page(self, *args, **kwargs):
        """Public feature API for make dashboard page."""
        return self._make_dashboard_page(*args, **kwargs)

    def mark_activity_read(self, *args, **kwargs):
        """Public feature API for mark activity read."""
        return self._mark_activity_read(*args, **kwargs)

    def stop_dashboard_chat(self, *args, **kwargs):
        """Public feature API for stop dashboard chat."""
        return self._stop_dashboard_chat(*args, **kwargs)

    def update_activity_indicator(self, *args, **kwargs):
        """Public feature API for update activity indicator."""
        return self._update_activity_indicator(*args, **kwargs)

    def dashboard_context_values(self, *args, **kwargs):
        """Public feature API for dashboard context values."""
        return self._dashboard_context_values(*args, **kwargs)






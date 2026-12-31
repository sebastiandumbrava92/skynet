"""Message-card construction and section rendering."""

from datetime import datetime

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from skynet.domain.chat_data import (
    final_message_text,
    metrics_text,
    model_context_limit,
    prompt_preview,
    thinking_for_message,
    tool_events_for_message,
    transcript_display_policy,
)
from skynet.settings import is_opencode_agent_provider
from skynet.ui.chat.expansion import expansion_scope, keys_for_scope
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import (
    icon,
    presentation_style_spec,
)
from skynet.ui.shared.widgets.components import (
    CopyGlyphButton,
    MessageFrame,
    WrappingLabel,
    label,
)
from skynet.ui.shared.widgets.form_card import FormCard
from skynet.ui.shared.widgets.markdown import MarkdownView, ResponseView
from skynet.ui.shared.widgets.scroll_repaint import scroll_repaint_batch
from skynet.ui.shared.widgets.tool_cards import TurnSummary
from skynet.ui.shared.widgets.trace_widgets import ExecutionTrace


def _context_menu_target(widget):
    """Return the widget a message menu should describe, or ``None`` to skip.

    Controls and editable fields keep their own menus so text entry still
    works. Scroll areas such as the command-output view receive context-menu
    events through their viewport, so resolve those back to the scroll area.
    """
    parent = widget.parentWidget()
    if isinstance(parent, QAbstractScrollArea) and widget is parent.viewport():
        widget = parent
    if isinstance(widget, (QPushButton, QLineEdit, QComboBox,
                           QSpinBox, QDoubleSpinBox)):
        return None
    if isinstance(widget, QPlainTextEdit) and not widget.isReadOnly():
        return None
    if isinstance(widget, QTextEdit) and not widget.isReadOnly():
        return None
    return widget


class MessageContextMenuRouter(QObject):
    """Route message context menus for a card and its later-added widgets.

    Tool cards materialize their output only when the reader expands them,
    well after the message card is built. Wiring the menu to the widgets that
    existed at build time left those rows with Qt's default text menu, so this
    router also follows widgets added later.
    """

    def __init__(self, frame, show_menu):
        super().__init__(frame)
        self.frame = frame
        self.show_menu = show_menu

    def install(self, root=None):
        self._install(self.frame if root is None else root)

    def _install_one(self, widget):
        # Follow every widget, including controls that keep their own context
        # menus, so children materialized beneath either kind of parent are
        # still discovered. The filter declines context-menu events for the
        # skipped controls themselves.
        if getattr(widget, "_ctx_menu_router", None) is not self:
            widget.installEventFilter(self)
            widget._ctx_menu_router = self

    def _install(self, widget):
        self._install_one(widget)
        # findChildren() includes scroll-area viewports and their descendants.
        # Qt forwards context-menu events from a viewport to its scroll area,
        # so the viewport needs its own filter.
        for child in widget.findChildren(QWidget):
            self._install_one(child)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.ChildAdded, QEvent.Type.ChildPolished):
            child = event.child()
            if isinstance(child, QWidget):
                # ChildAdded can arrive while a widget is still being
                # constructed, before its own children (such as the viewport
                # a text browser handles context menus through) exist.
                # ChildPolished re-scans once construction is complete, but
                # repeated polish events must not rescan the same subtree.
                if event.type() == QEvent.Type.ChildPolished:
                    if getattr(child, "_ctx_menu_polished", None) is self:
                        return False
                    child._ctx_menu_polished = self
                self._install(child)
            return False
        if event.type() != QEvent.Type.ContextMenu:
            return False
        target = _context_menu_target(watched)
        if target is None:
            return False
        self.show_menu(target, target.mapFromGlobal(event.globalPos()))
        return True


class MessageViewFeature:
    """Build one message card from a conversation snapshot."""

    def __init__(
        self, surface, *,
        chats=None,
        connections=None,
        requests=None,
        event_expansion=None,
        reveal=None,
        settings=None,
    ):
        self.surface = surface
        self.chats = chats if chats is not None else []
        self.connections = connections if connections is not None else []
        self.requests = requests if requests is not None else {}
        self.event_expansion = event_expansion if event_expansion is not None else {}
        self.reveal = reveal
        self.settings = settings if settings is not None else {}

    def _build_header(self, frame, message, role, live_request):
        """Return the one remaining transcript heading, if it is meaningful.

        Completed user and agent messages read as prose, not labelled cards.
        Only a live compaction request keeps a small heading so the reader can
        tell the summary apart from an ordinary response.
        """
        if role != "assistant" or live_request.get("kind") != "compact":
            return None
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(0)
        header.addWidget(label("Compaction summary", "roleLabel"))
        header.addStretch(1)
        return header

    def _context_token_state(self, message, role, remote_agent):
        observed_output_tokens = message.get("observed_output_tokens")
        saved_metrics = message.get("metrics", {})
        reported_context_tokens = (saved_metrics.get("context_tokens")
                                  if isinstance(saved_metrics, dict) else None)
        estimated_context_tokens = message.get("context_estimate_tokens")
        has_reported_context = (isinstance(reported_context_tokens, int)
                                and not isinstance(reported_context_tokens, bool)
                                and reported_context_tokens >= 0)
        has_estimated_context = (isinstance(estimated_context_tokens, int)
                                 and not isinstance(estimated_context_tokens, bool)
                                 and estimated_context_tokens >= 0)
        if (remote_agent and not has_reported_context and not has_estimated_context
                and isinstance(saved_metrics, dict)):
            fallback_tokens = 0
            for key in ('input_tokens', 'output_tokens',
                        'cache_read_tokens', 'cache_write_tokens'):
                value = saved_metrics.get(key)
                if (isinstance(value, int) and not isinstance(value, bool)
                        and value >= 0):
                    fallback_tokens += value
            if fallback_tokens > 0:
                estimated_context_tokens = fallback_tokens
                has_estimated_context = True
        has_observed_output = (isinstance(observed_output_tokens, int)
                               and not isinstance(observed_output_tokens, bool)
                               and observed_output_tokens > 0)
        show_saved_output = bool(
            role == "assistant"
            and (has_reported_context or has_estimated_context
                 or (remote_agent and has_observed_output))
        )
        return (reported_context_tokens, has_reported_context,
                estimated_context_tokens, has_estimated_context,
                observed_output_tokens, has_observed_output, show_saved_output)

    def _saved_context_text(self, context_label, context_meter, message,
                            source_profile, reported_context_tokens,
                            has_reported_context, estimated_context_tokens,
                            has_estimated_context, observed_output_tokens):
            context_limit = model_context_limit(source_profile, message.get("model", ""))
            # Completed turns have no active stream; omit a live TPS value.
            rate_text = ""
            if has_reported_context or has_estimated_context:
                context_tokens = (reported_context_tokens if has_reported_context
                                  else estimated_context_tokens)
                prefix = "" if has_reported_context else "~"
                percent = (max(0, min(100, round(
                    context_tokens / max(1, context_limit) * 100)))
                           if context_limit else None)
                context_label.setText(
                    f"{prefix}{context_tokens:,} tokens"
                    + (f" ({percent}%)" if percent is not None else "") + rate_text)
                if has_reported_context:
                    context_label.setToolTip(
                        "Context usage reported by the provider from the latest completed model step."
                    )
                else:
                    context_label.setToolTip(
                        f"Estimated context: ~{context_tokens:,} tokens through this response."
                    )
                if context_limit:
                    context_meter.setValue(percent)
                    context_meter.setToolTip(
                        f"Reported context usage relative to the model's {context_limit:,}-token context limit."
                        if has_reported_context else
                        f"Estimated context usage relative to the model's {context_limit:,}-token context limit."
                    )
                else:
                    context_meter.hide()
            else:
                context_label.setText(
                    f"Observed output ~{observed_output_tokens:,} tokens{rate_text}")
                context_label.setToolTip(
                    f"Observed output estimate: ~{observed_output_tokens:,} tokens. "
                    "This does not represent OpenCode's total session context."
                )
                if context_limit:
                    context_meter.setValue(max(0, min(100, round(
                        observed_output_tokens / max(1, context_limit) * 100))))
                    context_meter.setToolTip(
                        f"Output estimate relative to the model's {context_limit:,}-token context limit; "
                        "not total session context."
                    )
                else:
                    context_meter.hide()

    def _build_context_tracker(self, frame, message, role, remote_agent,
                               source_profile, live_id):
        surface = self.surface
        (reported_context_tokens, has_reported_context,
         estimated_context_tokens, has_estimated_context,
         observed_output_tokens, _has_observed_output,
         show_saved_output) = self._context_token_state(
            message, role, remote_agent)
        context_tracker = None
        if live_id or show_saved_output:
            context_tracker = QWidget(frame)
            context_tracker.setObjectName("liveContextTracker")
            tracker_row = QHBoxLayout(context_tracker)
            tracker_row.setContentsMargins(2, 0, 2, 0)
            tracker_row.setSpacing(7)
            context_label = QLabel("")
            context_label.setObjectName("liveContextText")
            context_meter = QProgressBar()
            context_meter.setObjectName("liveContextMeter")
            context_meter.setRange(0, 100)
            context_meter.setTextVisible(False)
            context_meter.setFixedWidth(112)
            context_meter.setFixedHeight(4)
            tracker_row.addWidget(context_label)
            tracker_row.addWidget(context_meter)
            tracker_row.addStretch(1)
            if live_id:
                surface.live_views.set(live_id, "context_tracker", (context_label, context_meter))
                surface.refresh_response_activity(self.requests[live_id])
            elif show_saved_output:
                self._saved_context_text(
                    context_label, context_meter, message, source_profile,
                    reported_context_tokens, has_reported_context,
                    estimated_context_tokens, has_estimated_context,
                    observed_output_tokens)
        return context_tracker

    def _build_actions(self, frame, message, chat_id, message_index,
                       footer_host=None):
        """Build the quiet message footer: timestamp followed by a copy glyph."""
        surface = self.surface
        host = footer_host if footer_host is not None else frame
        time_text = surface.message_time_text(message.get("created"))
        can_copy = chat_id is not None and message_index is not None
        if not time_text and not can_copy:
            return None
        action_bar = QWidget(host)
        actions = QHBoxLayout(action_bar)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(7)
        actions.addStretch(1)
        if time_text:
            time_label = label(time_text, "messageModel")
            try:
                time_label.setToolTip(datetime.fromtimestamp(
                    float(message["created"])).strftime("%Y-%m-%d %H:%M:%S"))
            except (TypeError, ValueError, OSError, OverflowError):
                pass
            actions.addWidget(time_label)
        if can_copy:
            copy = CopyGlyphButton(host, tooltip="Copy message", glyph_size=13)
            text = final_message_text(message)[0] or message.get("content", "")

            def copy_message(checked=False, value=text, button=copy):
                surface.copy_text(value, "Message copied.")
                button.flash()

            copy.clicked.connect(copy_message)
            actions.addWidget(copy)
        host.set_actions(action_bar)
        return action_bar

    def _install_context_menus(self, frame, chat_id, message_index, *, root=None):
        surface = self.surface
        root = frame if root is None else root
        frame.setToolTip("Right-click for message actions")
        if root is not frame:
            root.setToolTip("Right-click for message actions")
        show_menu = (lambda target, position: surface.message_context_menu(
            target, chat_id, message_index, position))
        router = getattr(frame, "_message_context_menus", None)
        if not isinstance(router, MessageContextMenuRouter):
            router = MessageContextMenuRouter(frame, show_menu)
            frame._message_context_menus = router
        else:
            router.show_menu = show_menu
        router.install(root)

    def _make_turn_summary(self, summary_message, frame, *,
                           context_limit=None, chat_id=None):
        """Build a turn summary wired to this view's expansion surface."""
        summary = TurnSummary(
            summary_message, frame, context_limit=context_limit,
            hidden=transcript_display_policy(
                self.settings)['hide_turn_summary'])
        handler = getattr(self.surface, "on_turn_summary_toggled", None)
        if callable(handler):
            summary.expansion_changed.connect(
                lambda expanded, cid=chat_id, widget=summary:
                    handler(cid, expanded, widget))
        return summary

    def _fallback_response_text(self, message, text):
        events = tool_events_for_message(message)
        if text or not events:
            if not text and message.get("status") == "empty":
                return "The model returned no text."
            return text
        return (
            "Tool activity is available below; no final text response was returned."
            if events else "No final text response was returned.")

    def _prompt_toggle_label(self, preview, expanded):
        if expanded:
            return "Show less"
        if preview.get("line_count", 1) > 1:
            return f"Show all {preview['line_count']:,} lines"
        return "Show full prompt"

    def _add_prompt_truncation(self, layout, frame, content, full_text, preview):
        """Wrap a long prompt in an in-place preview/expand control."""
        surface = self.surface
        toggle = QPushButton(frame)
        toggle.setObjectName("promptToggle")
        toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        toggle.setIconSize(QSize(12, 12))
        expanded = [False]

        def settle_layout():
            current = frame
            for _ in range(3):
                current.updateGeometry()
                block = current.layout()
                if block is not None:
                    block.invalidate()
                    block.activate()
                current = current.parentWidget()
                if current is None:
                    break
            parent = frame.parentWidget()
            if parent is not None:
                parent.updateGeometry()

        def apply(expanded_now, *, rearrange=True):
            label_text = self._prompt_toggle_label(preview, expanded_now)
            toggle.setText(label_text)
            toggle.setIcon(icon(
                "chevron-up" if expanded_now else "chevron-down",
                theme_color("text_faint"), 12))
            tooltip = (
                "Collapse the prompt to its preview."
                if expanded_now else
                "Expand the full prompt in the transcript.")
            toggle.setToolTip(tooltip)
            toggle.setAccessibleName(
                "Collapse prompt" if expanded_now else label_text)
            visible_text = full_text if expanded_now else preview["text"]
            content.setText(visible_text)
            content.setProperty("plainText", visible_text)
            if rearrange:
                anchor = layout.indexOf(content)
                if anchor >= 0:
                    layout.removeWidget(toggle)
                    layout.insertWidget(
                        anchor if expanded_now else anchor + 1,
                        toggle, 0, Qt.AlignmentFlag.AlignLeft)
            settle_layout()

        def on_clicked(checked=False):
            expanded[0] = not expanded[0]
            with scroll_repaint_batch(toggle):
                apply(expanded[0])
            handler = getattr(surface, "on_prompt_toggled", None)
            if callable(handler):
                handler(expanded[0], frame)

        toggle.clicked.connect(on_clicked)
        layout.addWidget(toggle, 0, Qt.AlignmentFlag.AlignLeft)
        apply(False, rearrange=False)
        return toggle

    def _build_compaction_notice(self, layout, frame, message, live_id):
        """Render a durable OpenCode context-compaction notice in the transcript."""
        status = str(message.get("status") or "completed").lower()
        aborted = bool(message.get("aborted"))
        reason = str(message.get("reason") or "").strip()
        if status == "running":
            heading = "Compacting context…"
        elif status == "failed":
            heading = ("Context compaction cancelled" if aborted
                       else "Context compaction failed")
        else:
            heading = "Context compacted"
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        header.addWidget(label(heading, "roleLabel"))
        if reason:
            reason_text = {
                "auto": "Automatic",
                "automatic": "Automatic",
                "manual": "Requested",
                "user": "Requested",
                "requested": "Requested",
            }.get(reason.lower(), reason)
            header.addWidget(label(reason_text, "eventMeta"))
        header.addStretch(1)
        layout.addLayout(header)

        summary_text = str(message.get("content") or "").strip()
        content = None
        if summary_text:
            toggle = QPushButton("Show summary", frame)
            toggle.setObjectName("quiet")
            toggle.setCheckable(True)
            toggle.setIcon(icon("chevron-right", theme_color("text_faint"), 12))
            toggle.setIconSize(QSize(12, 12))
            toggle.setToolTip("Show the summary OpenCode saved for this compaction.")
            toggle.setAccessibleName("Toggle compaction summary")
            content = ResponseView(MarkdownView, frame)
            content.set_markdown(summary_text)
            content.hide()

            def apply(visible, button=toggle, widget=content):
                with scroll_repaint_batch(button):
                    widget.setVisible(bool(visible))
                    button.setText("Hide summary" if visible else "Show summary")
                    button.setIcon(icon(
                        "chevron-down" if visible else "chevron-right",
                        theme_color("text_faint"), 12))
                    widget.refresh_height()

            toggle.toggled.connect(apply)
            header.addWidget(toggle)
            layout.addWidget(content)

        if status == "failed":
            error = str(message.get("error") or "").strip()
            if aborted:
                detail = error or "Compaction was cancelled."
            else:
                detail = f"Compaction failed: {error}" if error else "Compaction failed."
            note = label(detail, "responseNotice", muted=True)
            note.setWordWrap(True)
            note.setTextFormat(Qt.TextFormat.PlainText)
            note.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(note)
        return content

    def _build_origin(self, layout, frame, message):
        origin = message.get("origin")
        if not isinstance(origin, dict) or not origin:
            return
        parent_id = origin.get("chat_id")
        parent = next(
            (chat for chat in self.chats
             if isinstance(chat, dict) and chat.get("id") == parent_id),
            None)
        if parent is not None:
            title = str(parent.get("title") or "another chat")
            text = f"Orchestrated by {title}"
        elif isinstance(parent_id, str) and parent_id:
            text = "Orchestrated prompt"
        else:
            text = "Automated prompt"
        row = QWidget(frame)
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(6)
        badge = label(text, "eventMeta")
        badge.setToolTip(
            "This prompt was sent automatically by an agent, not typed by hand.")
        row_layout.addWidget(badge)
        if parent is not None:
            open_parent = QPushButton("Open parent chat", row)
            open_parent.setObjectName("quiet")
            open_parent.setToolTip("Open the conversation that sent this prompt")
            open_parent.clicked.connect(
                lambda checked=False, chat_id=parent_id:
                    self.surface.open_chat(chat_id))
            row_layout.addWidget(open_parent)
        row_layout.addStretch(1)
        layout.addWidget(row)

    def _build_content(self, layout, frame, message, role, live_id,
                       defer_content, deferred):
        surface = self.surface
        prompt_truncation = None
        if role == "compaction":
            content = self._build_compaction_notice(
                layout, frame, message, live_id)
            return content, ""
        if role == "assistant":
            content = ResponseView(MarkdownView, frame)
            if live_id:
                content.set_streaming(True)
                if self.reveal is not None:
                    self.reveal.attach(content, live_id)
            text = final_message_text(message)[0]
            if live_id and not text:
                text = ""
            else:
                text = self._fallback_response_text(message, text)
            if defer_content and not live_id and text:
                deferred.append(lambda view=content, value=text: view.set_markdown(value))
            else:
                content.set_markdown(text)
        else:
            prompt_text = message.get("content", "")
            preview = (prompt_preview(prompt_text)
                       if transcript_display_policy(self.settings)[
                           "truncate_prompts"] else None)
            collapsed = bool(preview and preview["truncated"])
            content = WrappingLabel(
                preview["text"] if collapsed else prompt_text, frame)
            content.setObjectName("userText")
            content.setProperty("plainText", content.text())
            content.setTextFormat(Qt.TextFormat.PlainText)
            content.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
            if collapsed:
                prompt_truncation = (prompt_text, preview)
        if role == "user":
            layout.addWidget(content)
            self._build_origin(layout, frame, message)
            if prompt_truncation is not None:
                self._add_prompt_truncation(
                    layout, frame, content, *prompt_truncation)
            inbox_status = message.get('inbox_status')
            if inbox_status:
                delivery = message.get('inbox_delivery')
                status_text = {
                    'submitting': 'Sending to OpenCode…',
                    'waiting': 'Waiting for tool call…' if delivery == 'steer' else 'Queued in OpenCode',
                    'delivered': 'Delivered to OpenCode',
                    'cancelled': 'Cancelled in OpenCode',
                    'failed': message.get('inbox_error') or 'Could not send to OpenCode',
                    'local_queue': 'Queued locally · OpenCode inbox delivery unavailable',
                }.get(inbox_status, '')
                if status_text:
                    status_label = label(status_text, 'eventMeta')
                    status_label.setTextFormat(Qt.TextFormat.PlainText)
                    status_label.setToolTip(
                        'This input is part of the active OpenCode turn.' if delivery == 'steer'
                        else 'This input will run after the current OpenCode turn.' if delivery == 'queue'
                        else '')
                    layout.addWidget(status_label)
                if (delivery == 'queue'
                        and inbox_status in ('submitting', 'waiting')
                        and (message.get('inbox_id')
                             or message.get('inbox_submission_id'))):
                    remove_queued = QPushButton("Remove from queue", frame)
                    remove_queued.setObjectName("quiet")
                    remove_queued.setAccessibleName("Remove queued message")
                    remove_queued.setToolTip("Cancel this queued OpenCode prompt")
                    # Cancel only needs the scalar inbox identifiers. Shallow
                    # snapshots avoid copying embedded attachment payloads.
                    cancel_snapshot = dict(message)
                    remove_queued.clicked.connect(
                        lambda checked=False, value=cancel_snapshot:
                            surface.cancel_inbox_message(value))
                    layout.addWidget(remove_queued, 0, Qt.AlignmentFlag.AlignLeft)
        if role == "user" and message.get("context_files"):
            files = message["context_files"]
            context_info = label("Attached: " + ", ".join(file["path"] for file in files), muted=True)
            context_info.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(context_info)
            preview_files = QPushButton("View attached files", frame)
            preview_files.setObjectName("quiet")
            preview_files.setIcon(icon("attach", theme_color("text_muted"), 13))
            # Strings in attachment snapshots are immutable; copy only the
            # dictionaries so preview cannot observe later list edits.
            preview_snapshot = [
                dict(file) if isinstance(file, dict) else file
                for file in files
            ]
            preview_files.clicked.connect(
                lambda checked=False, files=preview_snapshot:
                    surface.view_attached_files(files))
            layout.addWidget(preview_files, 0, Qt.AlignmentFlag.AlignLeft)
        details_text = metrics_text(message.get("metrics") or {})
        # Completed assistant usage is shown in the Turn summary below.
        if details_text and (role != "assistant" or live_id):
            details_toggle = QPushButton("Response details", frame)
            details_toggle.setObjectName("quiet")
            details_toggle.setCheckable(True)
            details_toggle.setIcon(icon("chevron-right", theme_color("text_faint"), 12))
            details_toggle.setIconSize(QSize(12, 12))
            details_label = label(details_text, muted=True)
            details_label.setTextFormat(Qt.TextFormat.PlainText)
            details_label.hide()
            def toggle_details(visible, button=details_toggle, value=details_label):
                with scroll_repaint_batch(button):
                    value.setVisible(visible)
                    button.setIcon(icon("chevron-down" if visible else "chevron-right",
                                        theme_color("text_faint"), 12))
            details_toggle.toggled.connect(toggle_details)
            layout.addWidget(details_toggle, 0, Qt.AlignmentFlag.AlignLeft)
            layout.addWidget(details_label)
            frame.set_hover_widgets([details_toggle])
        return content, details_text

    def _build_assistant_sections(self, layout, frame, message, content,
                                  details_text, live_id, chat_id, message_index,
                                  defer_content, deferred, remote_agent,
                                  source_chat, source_profile):
        surface = self.surface
        role = "assistant"
        live_request = self.requests.get(live_id, {}) if live_id else {}
        if role == "assistant":
            expansion_chat = chat_id
            if live_id:
                expansion_chat = self.requests.get(live_id, {}).get("chat_id") or chat_id
            scope = expansion_scope(live_id, message, message_index)
            stored_keys = (self.event_expansion.get(expansion_chat, set())
                           if expansion_chat else set())
            expanded_keys = keys_for_scope(stored_keys, scope)
            steps = surface.message_execution_steps(message)
            tool_events = surface.message_tool_events(message, steps)
            if steps or live_id:
                trace = ExecutionTrace(
                    parent=frame, expanded_keys=expanded_keys,
                    interactive=bool(live_id),
                    motion=getattr(self.reveal, "motion", None),
                    scope=live_id)
                frame._live_trace = trace
                trace.expansion_scope = scope
                schedule_pinned = getattr(
                    surface, "trace_content_changed", None)
                if callable(schedule_pinned):
                    trace.content_changed.connect(schedule_pinned)
                trace.expanded_changed.connect(
                    lambda key, expanded, cid=expansion_chat, widget=trace,
                           row_scope=scope:
                        surface.on_trace_row_toggled(
                            cid, key, expanded, widget, row_scope))
                trace.event_expanded_changed.connect(
                    lambda key, expanded, cid=expansion_chat,
                           row_scope=scope:
                        surface.remember_event_expansion(
                            cid, key, expanded, row_scope))
                trace.view_subagent_requested.connect(surface.show_subagent_transcript)
                trace.open_file_requested.connect(surface.open_file_viewer)
                trace.open_chat_requested.connect(surface.open_chat)
                if live_id:
                    trace.approval_reply.connect(
                        lambda call_id, allowed, rid=live_id:
                            surface.resolve_inline_approval(rid, call_id, allowed))
                    trace.approval_always.connect(
                        lambda call_id, rid=live_id:
                            surface.always_allow_inline(rid, call_id))
                    trace.answer_requested.connect(
                        lambda _scope, rid=live_id: surface.focus_form(rid))
                    surface.live_views.set(live_id, "trace_widget", trace)
                if defer_content and not live_id and steps:
                    deferred.append(
                        lambda widget=trace, value=steps: widget.set_steps(value, live=False))
                else:
                    trace.set_steps(steps, live=bool(live_id))
                layout.addWidget(trace)
            layout.addWidget(content)
            if not live_id and (tool_events or details_text):
                summary_message = dict(message, tool_events=tool_events)
                context_limit = model_context_limit(source_profile, message.get("model"))
                layout.addWidget(self._make_turn_summary(
                    summary_message, frame, context_limit=context_limit,
                    chat_id=expansion_chat))
            if message.get("status") == "stopped":
                has_text = bool(message.get("content")) or bool(
                    thinking_for_message(message))
                note = "Stopped · partial response saved" if has_text else (
                    "Stopped · tool activity saved"
                    if tool_events_for_message(message)
                    else "Stopped before any response was received")
                layout.addWidget(label(note, "responseNotice", muted=True))
            elif message.get("status") in ("failed", "disconnected"):
                detail = message.get("error", "")
                note = "Incomplete response" if (
                    message.get("content") or thinking_for_message(message)
                ) else "No response received"
                error_note = label(f"{note} · {detail}" if detail else note)
                error_note.setObjectName("responseError")
                error_note.setWordWrap(True)
                error_note.setTextFormat(Qt.TextFormat.PlainText)
                error_note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                layout.addWidget(error_note)
                recovery = QHBoxLayout()
                recovery.setSpacing(6)
                choose_model = QPushButton("Choose another model", frame)
                choose_model.setObjectName("quiet")
                choose_model.clicked.connect(surface.model_combo.showPopup)
                recovery.addWidget(choose_model)
                connections = QPushButton("Connection settings", frame)
                connections.setObjectName("quiet")
                connections.clicked.connect(lambda: surface.open_settings_tab("Connections"))
                recovery.addWidget(connections)
                if remote_agent and source_chat.get('opencode_session_id'):
                    follow = QPushButton("Follow session", frame)
                    follow.clicked.connect(surface.follow_current_session)
                    recovery.addWidget(follow)
                recovery.addStretch(1)
                layout.addLayout(recovery)
            for result in live_request.get('form_results', []) if live_id else message.get('form_results', []):
                state = result.get('state', 'answered')
                state_text = 'Dismissed' if state == 'cancelled' else str(state).title()
                reason = result.get('reason')
                reason_text = {
                    'stopped': 'turn stopped',
                    'failed': 'turn failed',
                    'disconnected': 'disconnected',
                    'completed': 'turn ended',
                    'turn-ended': 'turn ended',
                    'detached': 'stopped following',
                }.get(reason if isinstance(reason, str) else '')
                if reason_text:
                    state_text = f"{state_text} · {reason_text}"
                layout.addWidget(label(f"{result.get('title', 'Question')} · {state_text}", 'eventMeta'))
            if live_id:
                surface.live_views.set(live_id, "form_cards", {})
                for form_id, form in live_request.get('forms', {}).items():
                    form_card = FormCard(form, frame)
                    form_card.submitted.connect(lambda fid, answer, rid=live_id: surface.submit_form(rid, fid, answer))
                    form_card.dismissed.connect(lambda fid, rid=live_id: surface.dismiss_form(rid, fid))
                    layout.addWidget(form_card)
                    surface.live_views.get(live_id, "form_cards", {})[form_id] = form_card
            if live_id:
                surface.live_views.set(live_id, "answer_widget", content)

    def finalize_live_card(self, frame, message, chat_id, message_index):
        """Convert a live assistant card into its completed form in place.

        Reusing the already-rendered Markdown and trace avoids rebuilding a
        large response when a turn finishes. Returns ``False`` when the card
        does not have the expected live structure, so the caller can fall back
        to a full replacement.
        """
        surface = self.surface
        layout = frame.layout()
        content = getattr(frame, "_live_content", None)
        if layout is None or content is None:
            return False
        final_text = final_message_text(message)[0]
        previous_text = content.text()
        # Deliver completion-only text through the live reveal path. Stopping
        # streaming flushes the newest buffered text with final rendering.
        content.set_markdown(final_text)
        content.set_streaming(False)
        trace = getattr(frame, "_live_trace", None)
        steps = surface.message_execution_steps(message)
        if trace is not None:
            try:
                trace.finalize(steps)
            except AttributeError:
                trace.set_steps(steps, live=False)
        source_chat = next((item for item in self.chats
                            if item.get("id") == chat_id), {})
        source_profile = next((item for item in self.connections
                               if item.get("id") == source_chat.get("connection_id")), None)
        tracker = getattr(frame, "_live_context_tracker", None)
        if tracker is not None:
            used = surface.last_context_tokens(source_chat)
            values = surface.saved_context_values(source_chat, used)
            if values is None:
                try:
                    tracker[0].hide()
                    tracker[1].hide()
                    container = getattr(frame, "_live_context_container", None)
                    if container is not None:
                        container.hide()
                except RuntimeError:
                    pass
            else:
                surface.apply_context_tracker(tracker, values)
        details_text = getattr(frame, "_live_details_text", "")
        tool_events = surface.message_tool_events(message, steps)
        if tool_events or details_text:
            summary_message = dict(message, tool_events=tool_events)
            live_id = getattr(frame, "_live_request_id", None)
            live_request = self.requests.get(live_id, {}) if live_id else {}
            expansion_chat = live_request.get("chat_id") or chat_id
            summary = self._make_turn_summary(
                summary_message, frame,
                context_limit=model_context_limit(source_profile, message.get("model")),
                chat_id=expansion_chat)
            index = layout.indexOf(content)
            if index >= 0:
                layout.insertWidget(index + 1, summary)
            else:
                layout.addWidget(summary)
        action_bar = self._build_actions(frame, message, chat_id, message_index)
        if action_bar is not None:
            layout.addWidget(action_bar)
        self._install_context_menus(frame, chat_id, message_index)
        frame.setProperty('scrollMessageIndex', message_index)
        frame.setAccessibleName("Agent message")
        if self.reveal is not None:
            if (final_text and previous_text
                    and not final_text.startswith(previous_text)
                    and not previous_text.startswith(final_text)):
                # A real replacement never reached the append callback; give
                # the completed answer its own entrance and highlight.
                self.reveal.reveal_final(
                    content, getattr(frame, "_reveal_token", None))
            self.reveal.settle(frame, getattr(frame, "_reveal_token", None))
        return True

    def build_card(self, message, live_id=None, chat_id=None, message_index=None,
                   defer_content=False):
        surface = self.surface
        role = message.get("role", "assistant")
        deferred = []
        source_chat = next((item for item in self.chats if item.get("id") == chat_id), {})
        source_profile = next((item for item in self.connections
                               if item.get("id") == source_chat.get("connection_id")), None)
        remote_agent = is_opencode_agent_provider(source_profile)
        live_request = self.requests.get(live_id, {}) if live_id else {}
        spec = presentation_style_spec()
        frame = MessageFrame(
            surface.chat_scroll_content,
            motion=getattr(self.reveal, "motion", None))
        frame.setObjectName("userMessage" if role == "user" else "assistantMessage")
        footer_host = frame
        if role == "user":
            frame.setMaximumWidth(spec.transcript.user_max_width)
            frame.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
            # The footer lives outside the bubble so the prompt's surface ends
            # at its text. The group still gives the bubble and footer one
            # shared hover target, keeping the quiet actions easy to reach.
            footer_host = MessageFrame(
                surface.chat_scroll_content,
                motion=getattr(self.reveal, "motion", None))
            footer_host.setObjectName("messageGroup")
            footer_host.setMaximumWidth(spec.transcript.user_max_width)
            footer_host.setSizePolicy(
                QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            group_layout = QVBoxLayout(footer_host)
            group_layout.setContentsMargins(0, 0, 0, 0)
            group_layout.setSpacing(4)
            group_layout.addWidget(frame)
            outer = QWidget(surface.chat_scroll_content)
            outer_layout = QHBoxLayout(outer)
            outer_layout.setContentsMargins(0, 0, 0, 0)
            outer_layout.setSpacing(0)
            outer_layout.addStretch(1)
            outer_layout.addWidget(footer_host)
            wrapper = outer
        else:
            wrapper = frame

        # Long transcripts must grow vertically instead of compressing response
        # rows, but a short final card must not absorb the viewport's spare
        # height and push its footer controls away from the content.
        wrapper.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(frame)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.setContentsMargins(
            *(spec.transcript.user_margins if role == "user"
              else spec.transcript.assistant_margins))
        layout.setSpacing(6 if role == "user" else 10)
        footer_layout = group_layout if role == "user" else layout

        header = self._build_header(frame, message, role, live_request)
        if header is not None:
            layout.addLayout(header)

        context_tracker = self._build_context_tracker(
            frame, message, role, remote_agent, source_profile, live_id)
        content, details_text = self._build_content(
            layout, frame, message, role, live_id, defer_content, deferred)
        frame.setAccessibleName(
            "Context compaction notice" if role == "compaction"
            else f"{role.capitalize()} message")
        if defer_content and not live_id:
            def build_deferred_tail():
                if role == "assistant":
                    self._build_assistant_sections(
                        layout, frame, message, content, details_text, live_id,
                        chat_id, message_index, False, deferred, remote_agent,
                        source_chat, source_profile)
                if context_tracker is not None:
                    layout.addWidget(context_tracker)
                action_bar = self._build_actions(
                    frame, message, chat_id, message_index,
                    footer_host=footer_host)
                if action_bar is not None:
                    footer_layout.addWidget(action_bar)
                self._install_context_menus(
                    frame, chat_id, message_index, root=wrapper)
                layout.addStretch(1)
                layout.activate()
            deferred.append(build_deferred_tail)
        else:
            if role == "assistant":
                self._build_assistant_sections(
                    layout, frame, message, content, details_text, live_id,
                    chat_id, message_index, defer_content, deferred,
                    remote_agent, source_chat, source_profile)
            if context_tracker is not None:
                layout.addWidget(context_tracker)
            action_bar = self._build_actions(
                frame, message, chat_id, message_index,
                footer_host=footer_host)
            if action_bar is not None:
                footer_layout.addWidget(action_bar)
            self._install_context_menus(
                frame, chat_id or live_request.get("chat_id"),
                message_index, root=wrapper)
            layout.addStretch(1)
        if live_id:
            frame._live_content = content
            frame._live_context_tracker = surface.live_views.get(live_id, "context_tracker")
            frame._live_context_container = context_tracker
            frame._live_details_text = details_text
            frame._live_request_id = live_id
            frame._reveal_token = live_id
            # Live text owns its entrances. A whole-card snapshot would hide
            # descendants that arrive after that snapshot was captured.
        scroll_index = message_index
        if scroll_index is None and live_id:
            source = next((chat for chat in self.chats if chat['id'] == live_request.get('chat_id')), {})
            scroll_index = len(source.get('messages', []))
        if scroll_index is not None:
            wrapper.setProperty('scrollMessageIndex', scroll_index)
        if deferred:
            wrapper._deferred_render_callables = deferred
        block = frame.layout()
        if block is not None:
            block.activate()
        if footer_host is not frame:
            group_block = footer_host.layout()
            if group_block is not None:
                group_block.activate()
            footer_host.updateGeometry()
        frame.updateGeometry()
        wrapper.updateGeometry()
        return wrapper

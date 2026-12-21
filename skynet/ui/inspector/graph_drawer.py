"""In-place detail drawer for inspecting the selected node inside GraphView."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.shared.theme import color, icon
from skynet.ui.shared.widgets.components import set_theme_icon
from skynet.ui.shared.widgets.diff_widgets import DiffView
from skynet.ui.shared.widgets.markdown import MarkdownView

_GROUP_ICONS = {
    "reasoning": "thinking",
    "read": "file",
    "search": "search",
    "edit": "edit",
    "shell": "terminal",
    "question": "help",
    "subagent": "agent",
    "tool": "tool",
}

_RELATION_LABELS = {
    "next": ("Next turn", "Previous turn"),
    "replies": ("Replies to", "Replied by"),
    "executes": ("Executes", "Executed by"),
    "performs": ("Performs", "Performed by"),
    "current": ("Current file", "Current in"),
    "evolves": ("Evolves to", "Evolved from"),
    "informed": ("Informs", "Informed by"),
    "retries": ("Retries", "Retried by"),
}


class _WheelToHorizontalFilter(QObject):
    """Map a vertical wheel to horizontal scrolling when that is the only axis.

    A wide diff with no vertical overflow is otherwise awkward to pan: the wheel
    does nothing and the user has to grab the scrollbar. Let the wheel follow the
    only available direction, matching the behavior of many code viewers.

    ``view`` may be an inner text view whose vertical overflow lives in an
    enclosing scroll area. ``vertical_owner`` names that outer area so a tall
    diff still scrolls vertically instead of trapping the wheel on its
    horizontal axis.
    """

    def __init__(self, view, vertical_owner=None, parent=None):
        super().__init__(parent or view)
        self._view = view
        self._vertical_owner = vertical_owner or view

    @staticmethod
    def _delta(event):
        pixel = event.pixelDelta().y()
        if pixel:
            return pixel
        angle = event.angleDelta().y()
        return int(angle / 120 * 80) if angle else 0

    def eventFilter(self, watched, event):
        if event.type() != QEvent.Type.Wheel:
            return False
        modifiers = event.modifiers()
        if modifiers & (
            Qt.KeyboardModifier.ShiftModifier
            | Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
        ):
            return False
        delta = self._delta(event)
        if not delta:
            return False
        try:
            vertical = self._vertical_owner.verticalScrollBar()
            horizontal = self._view.horizontalScrollBar()
            outer_horizontal = self._vertical_owner.horizontalScrollBar()
        except AttributeError:
            return False
        if vertical.maximum() > 0:
            if self._vertical_owner is self._view:
                return False
            # The enclosing scroll area owns vertical motion; keep the wheel
            # moving down the diff instead of parking it on the X axis.
            vertical.setValue(vertical.value() - delta)
            event.accept()
            return True
        if horizontal.maximum() <= 0:
            horizontal = outer_horizontal
        if horizontal.maximum() <= 0:
            return False
        horizontal.setValue(horizontal.value() - delta)
        event.accept()
        return True


def _group_icon(group_kind, state=""):
    name = _GROUP_ICONS.get(str(group_kind or ""), "tool")
    tint = color("text_muted")
    if str(state or "").lower() in {"failed", "denied", "disconnected"}:
        tint = color("danger")
    elif str(state or "").lower() in {"waiting", "awaiting", "awaiting_approval"}:
        tint = color("warning")
    return icon(name, tint, 14)


def _node_icon(node):
    meta = node.meta if isinstance(node.meta, dict) else {}
    kind = str(getattr(node, "kind", ""))
    if kind == "diff":
        return icon("diff", color("text_muted"), 16)
    if kind == "action_group":
        return _group_icon(meta.get("group_kind"), meta.get("state") or node.status)
    icon_name = {
        "agent": "agent",
        "assistant": "chat",
        "prompt": "message",
    }.get(kind, "layers")
    return icon(icon_name, color("text_muted"), 16)


def _node_title(node):
    meta = node.meta if isinstance(node.meta, dict) else {}
    return str(
        meta.get("path")
        or getattr(node, "display_name", "")
        or str(getattr(node, "kind", "node")).replace("_", " ").title()
    )


def _member_key(member):
    return str(
        member.get("event_id")
        or member.get("call_id")
        or f"{member.get('sequence')}:{member.get('name')}:{member.get('target')}"
    )


def _state_label(value):
    return str(value or "").replace("_", " ").strip().title()


class GraphDetailDrawer(QFrame):
    """Collapsible right-hand drawer showing full node details without leaving Graph."""

    closed = Signal()
    impact_requested = Signal(str)
    view_file_requested = Signal(str, str)
    show_in_chat_requested = Signal(int)
    show_event_requested = Signal(str)
    focus_message_requested = Signal(int)
    focus_file_requested = Signal(str)
    open_file_requested = Signal(str)
    open_subagent_requested = Signal(str)
    center_node_requested = Signal(str)
    node_navigation_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("graphDetailDrawer")
        self.setMinimumWidth(280)
        self._node = None
        self._graph = None
        self._members = []
        self._files = []
        self._group_kind = ""
        self._group_event_id = ""
        self._group_message_index = None
        self._primary_file = ""
        self._event_id = ""
        self._message_index = None
        self._subagent_id = ""
        self._kind_icon_name = "layers"
        self._wheel_filters = []

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(8)

        # Header
        header = QHBoxLayout()
        header.setSpacing(8)
        self.kind_icon = QLabel(self)
        self.kind_icon.setObjectName("graphDetailIcon")
        self.kind_icon.setFixedSize(30, 30)
        self.kind_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.kind_icon, 0, Qt.AlignmentFlag.AlignTop)
        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self.kind_label = QLabel("INSPECTOR", self)
        self.kind_label.setObjectName("graphDetailKind")
        self.title_label = QLabel("Node details", self)
        self.title_label.setObjectName("sectionTitle")
        self.title_label.setWordWrap(True)
        self.subtitle_label = QLabel("", self)
        self.subtitle_label.setObjectName("inspectorMeta")
        self.subtitle_label.setWordWrap(True)
        title_col.addWidget(self.kind_label)
        title_col.addWidget(self.title_label)
        title_col.addWidget(self.subtitle_label)
        header.addLayout(title_col, 1)
        self.close_button = QPushButton(self)
        self.close_button.setObjectName("quiet")
        self.close_button.setIcon(icon("x", color("text_muted"), 13))
        self.close_button.setToolTip("Close detail drawer")
        self.close_button.setAccessibleName("Close detail drawer")
        self.close_button.clicked.connect(self._close_clicked)
        header.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        self.meta_box = QFrame(self)
        self.meta_box.setObjectName("graphDetailMeta")
        self.meta_layout = QGridLayout(self.meta_box)
        self.meta_layout.setContentsMargins(8, 6, 8, 6)
        self.meta_layout.setHorizontalSpacing(8)
        self.meta_layout.setVerticalSpacing(3)
        self.meta_layout.setColumnStretch(1, 1)
        self.meta_box.hide()
        root.addWidget(self.meta_box)

        # Action bar
        actions = QHBoxLayout()
        actions.setSpacing(5)
        self.impact_button = QPushButton("Impact", self)
        self.impact_button.setObjectName("quiet")
        self.impact_button.setToolTip(
            "Highlight every turn and action touching this file")
        self.impact_button.setAccessibleName("Highlight file impact")
        self.impact_button.clicked.connect(self._emit_impact)
        self.view_file_button = QPushButton("View", self)
        self.view_file_button.setObjectName("quiet")
        self.view_file_button.setToolTip("Open this file in the File Viewer")
        self.view_file_button.setAccessibleName("View file in File Viewer")
        self.view_file_button.clicked.connect(self._emit_view_file)
        self.show_chat_button = QPushButton("In Chat", self)
        self.show_chat_button.setObjectName("quiet")
        self.show_chat_button.setToolTip("Reveal this message in the chat transcript")
        self.show_chat_button.setAccessibleName("Show in chat")
        self.show_chat_button.clicked.connect(self._emit_show_chat)
        self.show_event_button = QPushButton("Activity", self)
        self.show_event_button.setObjectName("quiet")
        self.show_event_button.setToolTip("Show this item in Inspect → Activity")
        self.show_event_button.setAccessibleName("Show in Activity")
        self.show_event_button.clicked.connect(self._emit_show_activity)
        self.subagent_button = QPushButton("Subagent", self)
        self.subagent_button.setObjectName("quiet")
        self.subagent_button.setToolTip("Open this subagent session")
        self.subagent_button.setAccessibleName("Open subagent")
        self.subagent_button.clicked.connect(self._emit_subagent)
        for btn in (
            self.impact_button,
            self.view_file_button,
            self.show_chat_button,
            self.show_event_button,
            self.subagent_button,
        ):
            btn.hide()
            actions.addWidget(btn)
        actions.addStretch(1)

        self.more_button = QToolButton(self)
        self.more_button.setObjectName("graphDetailMore")
        self.more_button.setIcon(icon("more", color("text_muted"), 15))
        self.more_button.setToolTip("More actions for this node")
        self.more_button.setAccessibleName("More node actions")
        self.more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._build_more_menu()
        self.more_button.hide()
        actions.addWidget(self.more_button)
        root.addLayout(actions)

        # Optional file selector for action groups that touch several files.
        self.files_box = QWidget(self)
        files_layout = QVBoxLayout(self.files_box)
        files_layout.setContentsMargins(0, 0, 0, 0)
        files_layout.setSpacing(3)
        self.files_caption = QLabel("Files", self.files_box)
        self.files_caption.setObjectName("graphDetailSectionLabel")
        files_layout.addWidget(self.files_caption)
        self.files_list = QListWidget(self.files_box)
        self.files_list.setObjectName("graphDrawerFiles")
        self.files_list.setFlow(QListView.Flow.LeftToRight)
        self.files_list.setWrapping(False)
        self.files_list.setFixedHeight(42)
        self.files_list.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.files_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.files_list.setAccessibleName("Files touched by this node")
        self.files_list.currentRowChanged.connect(self._file_selected)
        files_layout.addWidget(self.files_list)
        self.files_box.hide()
        root.addWidget(self.files_box)

        # Body stack: 0=text, 1=diff, 2=action-group members + output
        self.stack = QStackedWidget(self)
        self.text_scroll = QScrollArea(self)
        self.text_scroll.setObjectName("graphDetailTextScroll")
        self.text_scroll.setWidgetResizable(True)
        self.text_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.text_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.text_view = MarkdownView(self.text_scroll)
        self.text_view.setObjectName("graphDetailText")
        self.text_view.setAccessibleName("Node detail text")
        self.text_scroll.setWidget(self.text_view)
        self.stack.addWidget(self.text_scroll)

        self.diff_view = DiffView(expand=True, line_links=False)
        self.diff_scroll = QScrollArea(self)
        self.diff_scroll.setObjectName("graphDetailDiffScroll")
        self.diff_scroll.setWidgetResizable(True)
        self.diff_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.diff_scroll.setWidget(self.diff_view)
        self.stack.addWidget(self.diff_scroll)

        group_page = QWidget(self)
        group_layout = QVBoxLayout(group_page)
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.setSpacing(6)
        self.member_caption = QLabel("Actions", group_page)
        self.member_caption.setObjectName("graphDetailSectionLabel")
        group_layout.addWidget(self.member_caption)
        self.member_list = QListWidget(group_page)
        self.member_list.setObjectName("graphDrawerMembers")
        self.member_list.setMaximumHeight(200)
        self.member_list.setUniformItemSizes(True)
        self.member_list.setIconSize(QSize(14, 14))
        self.member_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.member_list.setAccessibleName("Actions in this group")
        self.member_list.currentRowChanged.connect(self._member_selected)
        group_layout.addWidget(self.member_list)
        self.member_output = QPlainTextEdit(group_page)
        self.member_output.setReadOnly(True)
        self.member_output.setObjectName("monoEditor")
        self.member_output.setAccessibleName("Selected action output")
        self.member_output.setFont(
            QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        group_layout.addWidget(self.member_output, 1)
        self.stack.addWidget(group_page)

        root.addWidget(self.stack, 1)

        # Related nodes make the drawer a navigation surface instead of a
        # dead-end card.
        self.related_box = QWidget(self)
        related_layout = QVBoxLayout(self.related_box)
        related_layout.setContentsMargins(0, 0, 0, 0)
        related_layout.setSpacing(4)
        self.related_button = QPushButton("Related", self.related_box)
        self.related_button.setObjectName("graphRelatedToggle")
        self.related_button.setCheckable(True)
        self.related_button.setChecked(True)
        self.related_button.setAccessibleName("Toggle related nodes")
        self.related_button.toggled.connect(self._related_toggled)
        related_layout.addWidget(self.related_button)
        self.related_list = QListWidget(self.related_box)
        self.related_list.setObjectName("graphDrawerRelated")
        self.related_list.setIconSize(QSize(14, 14))
        self.related_list.setMaximumHeight(132)
        self.related_list.setAccessibleName("Related graph nodes")
        self.related_list.itemClicked.connect(self._related_clicked)
        self.related_list.itemActivated.connect(self._related_clicked)
        related_layout.addWidget(self.related_list)
        self.related_box.hide()
        root.addWidget(self.related_box)

        # A wide diff with no vertical overflow should pan with the wheel.
        self._install_wheel_fallback(self.diff_scroll)
        self._install_wheel_fallback(self.diff_view, self.diff_scroll)
        self._install_wheel_fallback(self.files_list)

    def _build_more_menu(self):
        self.more_menu = QMenu(self)
        self.show_in_files_action = self.more_menu.addAction("Show in Files")
        self.show_in_files_action.triggered.connect(self._emit_focus_file)
        self.open_external_action = self.more_menu.addAction("Open externally")
        self.open_external_action.triggered.connect(self._emit_open_file)
        self.copy_path_action = self.more_menu.addAction("Copy path")
        self.copy_path_action.triggered.connect(self._copy_path)
        self.more_menu.addSeparator()
        self.center_action = self.more_menu.addAction("Center on map")
        self.center_action.triggered.connect(self._emit_center)
        self.more_button.setMenu(self.more_menu)

    def _install_wheel_fallback(self, view, vertical_owner=None):
        filter_ = _WheelToHorizontalFilter(view, vertical_owner, self)
        view.installEventFilter(filter_)
        viewport = getattr(view, "viewport", None)
        if callable(viewport):
            viewport().installEventFilter(filter_)
        self._wheel_filters.append(filter_)

    def clear(self):
        self._node = None
        self._members = []
        self._files = []
        self._group_kind = ""
        self._group_event_id = ""
        self._group_message_index = None
        self._primary_file = ""
        self._event_id = ""
        self._message_index = None
        self._subagent_id = ""
        self._kind_icon_name = "layers"
        self.kind_label.setText("INSPECTOR")
        self.title_label.setText("Node details")
        self.subtitle_label.setText(
            "Select a node in the graph to inspect it here.")
        self._set_kind_icon()
        self._set_meta([])
        self._set_files([])
        self._set_relations(None)
        self.more_button.hide()
        for btn in (
            self.impact_button,
            self.view_file_button,
            self.show_chat_button,
            self.show_event_button,
            self.subagent_button,
        ):
            btn.hide()
        self.text_view.set_markdown("")
        self.text_scroll.verticalScrollBar().setValue(0)
        self.diff_view.set_diff("", path="")
        self.member_list.clear()
        self.member_output.clear()
        self.stack.setCurrentIndex(0)

    def set_node(self, node, graph=None):
        if node is None:
            self.clear()
            return
        if graph is not None:
            self._graph = graph
        previous_member_key = self._selected_member_key()
        previous_file = self._primary_file
        previous_output_scroll = self.member_output.verticalScrollBar().value()
        previous_text_scroll = self.text_scroll.verticalScrollBar().value()
        previous_node_id = str(self._node.id) if self._node is not None else ""
        self._node = node
        meta = node.meta if isinstance(node.meta, dict) else {}
        self._members = []
        self._files = []
        self._group_kind = ""
        self._group_event_id = ""
        self._group_message_index = None
        self._primary_file = ""
        self._event_id = str(meta.get("event_id") or "")
        msg_idx = meta.get("message_index")
        self._message_index = (
            msg_idx if isinstance(msg_idx, int) and not isinstance(msg_idx, bool)
            else None
        )
        self._subagent_id = ""
        self._kind_icon_name = {
            "diff": "diff",
            "agent": "agent",
            "assistant": "chat",
            "prompt": "message",
        }.get(str(node.kind), "layers")
        if node.kind == "action_group":
            self._kind_icon_name = _GROUP_ICONS.get(
                str(meta.get("group_kind") or ""), "tool")
        self.kind_label.setText(self._kind_text(node, meta))
        self._set_kind_icon()
        self._set_meta(self._meta_rows(node, meta))
        self.more_button.show()

        if node.kind == "diff":
            path = str(meta.get("path") or node.address or node.display_name)
            version = int(meta.get("version") or 1)
            total = int(meta.get("version_count") or 1)
            adds = int(meta.get("additions") or 0)
            dels = int(meta.get("deletions") or 0)
            turn_label = str(meta.get("turn_label") or "")
            self.title_label.setText(path)
            self.subtitle_label.setText(
                " · ".join(part for part in (
                    f"v{version}/{total}", f"+{adds}/-{dels}", turn_label,
                ) if part)
            )
            self._set_files([path], preferred=path)
            patch = str(meta.get("diff") or node.notes or "")
            self.diff_view.set_diff(patch, path=path)
            self.stack.setCurrentIndex(1)
        elif node.kind == "action_group":
            members = [m for m in (meta.get("members") or []) if isinstance(m, dict)]
            self._members = members
            self._group_kind = str(meta.get("group_kind") or "")
            self._group_event_id = str(meta.get("event_id") or "")
            group_index = meta.get("message_index")
            self._group_message_index = (
                group_index if isinstance(group_index, int)
                and not isinstance(group_index, bool) else None
            )
            files = self._unique_files(meta.get("files") or [])
            state = str(meta.get("state") or node.status or "")
            self.title_label.setText(str(node.display_name or "Actions"))
            self.subtitle_label.setText(
                " · ".join(part for part in (
                    _state_label(state),
                    str(meta.get("turn_label") or ""),
                ) if part)
            )
            self.member_caption.setText(
                f"Actions ({len(members)})" if members else "Actions")
            self._set_files(files, preferred=previous_file)
            self.member_list.clear()
            for index, member in enumerate(members):
                self._add_member_item(index, member, state)
            preserved = self._select_member(previous_member_key)
            if not members:
                self.member_output.setPlainText("")
            if preserved and previous_output_scroll:
                self.member_output.verticalScrollBar().setValue(
                    previous_output_scroll)
            self.stack.setCurrentIndex(2)
        elif node.kind == "agent":
            model = str(meta.get("model") or node.address or "Agent")
            status = str(meta.get("status") or node.status or "")
            ctx = int(meta.get("context_tokens") or 0)
            limit = int(meta.get("context_limit") or 0)
            self.title_label.setText(model or "Agent")
            self.subtitle_label.setText(
                " · ".join(part for part in (
                    _state_label(status), str(meta.get("turn_label") or ""),
                ) if part)
            )
            lines = []
            if status:
                lines.append(f"**Status:** {_state_label(status)}")
            lines.append(
                f"**Actions:** {int(meta.get('actions') or 0)}  ·  "
                f"**Tools:** {int(meta.get('tools') or 0)}  ·  "
                f"**Files:** {int(meta.get('files') or 0)}"
            )
            if ctx or limit:
                context = f"{ctx:,}"
                if limit:
                    context += f" / {limit:,} tokens"
                else:
                    context += " tokens"
                lines.append(f"**Context:** {context}")
            prompt = str(meta.get("prompt") or "")
            if prompt:
                lines.extend(["", "### Prompt", "", prompt])
            self.text_view.set_markdown("\n".join(lines))
            self.stack.setCurrentIndex(0)
        else:
            # prompt or assistant
            model = str(meta.get("model") or "")
            self.title_label.setText(str(node.display_name or node.kind.title()))
            self.subtitle_label.setText(
                " · ".join(part for part in (
                    str(meta.get("turn_label") or ""), model,
                ) if part)
            )
            content = str(meta.get("content") or node.notes or "")
            self.text_view.set_markdown(content)
            self.stack.setCurrentIndex(0)

        self._set_relations(node)
        if previous_node_id == str(node.id) and previous_text_scroll:
            self._restore_text_scroll(previous_text_scroll)
        else:
            self._reset_text_scroll()
        self._sync_buttons()

    def _kind_text(self, node, meta):
        if node.kind == "action_group":
            group = str(meta.get("group_kind") or "").replace("_", " ").upper()
            return f"ACTION GROUP · {group}" if group else "ACTION GROUP"
        return str(node.kind or "node").replace("_", " ").upper()

    def _meta_rows(self, node, meta):
        rows = []
        turn = str(meta.get("turn_label") or "").strip()
        if turn:
            rows.append(("Turn", turn))
        if node.kind == "diff":
            version = int(meta.get("version") or 1)
            total = int(meta.get("version_count") or 1)
            adds = int(meta.get("additions") or 0)
            dels = int(meta.get("deletions") or 0)
            rows.append(("Version", f"{version} of {total}"))
            rows.append(("Changes", f"+{adds} / -{dels}"))
        elif node.kind == "action_group":
            state = str(meta.get("state") or node.status or "")
            if state:
                rows.append(("State", _state_label(state)))
            rows.append(("Actions", str(len(meta.get("members") or []))))
            files = self._unique_files(meta.get("files") or [])
            if files:
                rows.append(("Files", f"{len(files)} file(s)"))
        elif node.kind == "agent":
            status = str(meta.get("status") or node.status or "")
            if status:
                rows.append(("Status", _state_label(status)))
            model = str(meta.get("model") or "")
            if model:
                rows.append(("Model", model))
            ctx = int(meta.get("context_tokens") or 0)
            limit = int(meta.get("context_limit") or 0)
            if ctx or limit:
                context = f"{ctx:,}"
                if limit:
                    context += f" / {limit:,} tokens"
                else:
                    context += " tokens"
                rows.append(("Context", context))
        else:
            model = str(meta.get("model") or "")
            if model:
                rows.append(("Model", model))
            created = str(meta.get("created") or "")
            if created:
                rows.append(("Created", created))
        index = meta.get("message_index")
        if isinstance(index, int) and not isinstance(index, bool):
            rows.append(("Message", f"#{index}"))
        return rows[:6]

    def _set_meta(self, rows):
        while self.meta_layout.count():
            item = self.meta_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        for row, (key, value) in enumerate(rows):
            key_label = QLabel(key, self.meta_box)
            key_label.setObjectName("graphDetailKey")
            value_label = QLabel(value, self.meta_box)
            value_label.setObjectName("graphDetailValue")
            value_label.setWordWrap(True)
            value_label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse)
            self.meta_layout.addWidget(
                key_label, row, 0, Qt.AlignmentFlag.AlignTop)
            self.meta_layout.addWidget(value_label, row, 1)
        self.meta_box.setVisible(bool(rows))

    @staticmethod
    def _unique_files(values):
        result = []
        for value in values:
            path = str(value or "").strip()
            if path and path not in result:
                result.append(path)
        return result

    def _set_files(self, files, preferred=""):
        self._files = self._unique_files(files or [])
        current = str(preferred or "")
        if current not in self._files:
            current = self._files[0] if self._files else ""
        self.files_list.blockSignals(True)
        self.files_list.clear()
        for path in self._files:
            item = QListWidgetItem(path)
            item.setToolTip(path)
            item.setData(Qt.ItemDataRole.UserRole, path)
            self.files_list.addItem(item)
        if self._files:
            row = self._files.index(current)
            self.files_list.setCurrentRow(row)
        self.files_list.blockSignals(False)
        show = len(self._files) > 1
        self.files_box.setVisible(show)
        if show:
            self.files_caption.setText(f"Files ({len(self._files)})")
        self._primary_file = current
        self._sync_buttons()

    def _file_selected(self, row):
        if 0 <= row < len(self._files):
            self._primary_file = self._files[row]
            self._sync_buttons()

    def _select_file(self, path):
        path = str(path or "")
        if path not in self._files:
            return False
        self._primary_file = path
        row = self._files.index(path)
        if self.files_list.currentRow() != row:
            self.files_list.blockSignals(True)
            self.files_list.setCurrentRow(row)
            self.files_list.blockSignals(False)
        return True

    def _add_member_item(self, index, member, group_state):
        name = str(member.get("name") or "action")
        target = str(member.get("target") or "")
        state = str(member.get("state") or "")
        duration = str(member.get("duration") or "")
        files = self._unique_files(member.get("files") or [])
        parts = [name]
        if target:
            parts.append(target)
        if state:
            parts.append(_state_label(state))
        if duration:
            parts.append(duration)
        if files:
            parts.append(f"{len(files)} file(s)")
        item = QListWidgetItem(" · ".join(parts))
        item.setData(Qt.ItemDataRole.UserRole, index)
        item.setIcon(_group_icon(self._group_kind, state or group_state))
        item.setSizeHint(QSize(0, 34))
        item.setToolTip("\n".join(filter(None, (
            name,
            f"Target: {target}" if target else "",
            f"State: {_state_label(state)}" if state else "",
            f"Duration: {duration}" if duration else "",
            ("Files: " + ", ".join(files)) if files else "",
            "",
            str(member.get("output") or "")[:500],
        ))))
        self.member_list.addItem(item)

    def _selected_member_key(self):
        row = self.member_list.currentRow()
        if 0 <= row < len(self._members):
            return _member_key(self._members[row])
        return ""

    def _select_member(self, previous_key):
        if not self._members:
            return False
        row = 0
        if previous_key:
            for index, member in enumerate(self._members):
                if _member_key(member) == previous_key:
                    row = index
                    break
        self.member_list.blockSignals(True)
        self.member_list.setCurrentRow(row)
        self.member_list.blockSignals(False)
        self._member_selected(row)
        return bool(previous_key and _member_key(self._members[row]) == previous_key)

    def _member_selected(self, row):
        if not 0 <= row < len(self._members):
            self.member_output.clear()
            return
        member = self._members[row]
        files = self._unique_files(member.get("files") or [])
        if files:
            preferred = self._primary_file if self._primary_file in files else files[0]
            self._select_file(preferred)
        self._event_id = str(member.get("event_id") or self._group_event_id or "")
        index = member.get("message_index")
        if isinstance(index, int) and not isinstance(index, bool):
            self._message_index = index
        else:
            self._message_index = self._group_message_index
        self._subagent_id = ""
        if self._group_kind == "subagent":
            self._subagent_id = str(member.get("call_id") or "")
        lines = []
        target = str(member.get("target") or "")
        if target:
            lines.append(f"Target: {target}")
        if files:
            lines.append("Files: " + ", ".join(files))
        output = str(member.get("output") or "")
        if output:
            if lines:
                lines.append("")
            lines.append(output)
        self.member_output.setPlainText("\n".join(lines) or "(No output recorded)")
        self.member_output.verticalScrollBar().setValue(0)
        self._sync_buttons()

    def _set_relations(self, node):
        self.related_list.clear()
        if node is None or self._graph is None:
            self.related_box.hide()
            return
        rows = []
        seen = set()
        for edge in self._graph.edges_for(node.id):
            other = self._graph.nodes.get(edge.other(node.id))
            if other is None:
                continue
            outgoing = edge.source == node.id
            labels = _RELATION_LABELS.get(str(edge.kind))
            if labels is None:
                label = str(edge.kind or "connected").replace("_", " ").title()
                label = f"To {label}" if outgoing else f"From {label}"
            else:
                label = labels[0] if outgoing else labels[1]
            key = (label, other.id)
            if key in seen:
                continue
            seen.add(key)
            rows.append((label, _node_title(other), other))
        rows.sort(key=lambda item: (item[0].lower(), item[1].lower()))
        for label, title, other in rows:
            item = QListWidgetItem(f"{label} · {title}")
            item.setData(Qt.ItemDataRole.UserRole, other.id)
            item.setToolTip(f"{label}\n{other.kind}: {title}")
            item.setIcon(_node_icon(other))
            self.related_list.addItem(item)
        self.related_box.setVisible(bool(rows))
        if rows:
            self.related_button.setText(f"Related ({len(rows)})")
            self.related_button.setEnabled(True)
            self.related_list.setVisible(self.related_button.isChecked())
        else:
            self.related_button.setText("Related")
            self.related_list.hide()

    def _related_toggled(self, visible):
        self.related_list.setVisible(bool(visible) and self.related_list.count() > 0)

    def _related_clicked(self, item):
        if item is None:
            return
        node_id = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if node_id:
            self.node_navigation_requested.emit(node_id)

    def _refresh_member_icons(self):
        for row in range(self.member_list.count()):
            item = self.member_list.item(row)
            if 0 <= row < len(self._members):
                member = self._members[row]
                item.setIcon(_group_icon(
                    self._group_kind, member.get("state") or ""))
                item.setSizeHint(QSize(0, 34))

    def _restore_text_scroll(self, value):
        bar = self.text_scroll.verticalScrollBar()
        bar.setValue(value)
        QTimer.singleShot(0, bar, lambda: bar.setValue(value))

    def _reset_text_scroll(self):
        bar = self.text_scroll.verticalScrollBar()
        bar.setValue(0)
        QTimer.singleShot(0, bar, lambda: bar.setValue(0))

    def _refresh_related_icons(self):
        if self._graph is None:
            return
        for row in range(self.related_list.count()):
            item = self.related_list.item(row)
            node = self._graph.nodes.get(
                str(item.data(Qt.ItemDataRole.UserRole) or ""))
            if node is not None:
                item.setIcon(_node_icon(node))

    def _set_kind_icon(self):
        set_theme_icon(
            self.kind_icon, self._kind_icon_name, 16, "text_muted", 1.0)

    def _sync_buttons(self):
        has_file = bool(self._primary_file)
        has_activity = bool(self._event_id) or self._message_index is not None
        self.impact_button.setVisible(has_file)
        self.view_file_button.setVisible(has_file)
        self.show_chat_button.setVisible(self._message_index is not None)
        self.show_event_button.setVisible(has_activity)
        self.subagent_button.setVisible(bool(self._subagent_id))
        self.more_button.setVisible(self._node is not None)
        self.show_in_files_action.setEnabled(has_file)
        self.open_external_action.setEnabled(has_file)
        self.copy_path_action.setEnabled(has_file)
        self.center_action.setEnabled(self._node is not None)

    def apply_theme(self):
        self.close_button.setIcon(icon("x", color("text_muted"), 13))
        self.more_button.setIcon(icon("more", color("text_muted"), 15))
        self._set_kind_icon()
        if hasattr(self.diff_view, "apply_theme"):
            self.diff_view.apply_theme()
        if hasattr(self.text_view, "apply_theme"):
            self.text_view.apply_theme()
        self._refresh_member_icons()
        self._refresh_related_icons()

    def _close_clicked(self):
        self.hide()
        self.closed.emit()

    def _emit_impact(self):
        if self._primary_file:
            self.impact_requested.emit(self._primary_file)

    def _emit_view_file(self):
        if self._primary_file:
            self.view_file_requested.emit(self._primary_file, self._event_id)

    def _emit_show_chat(self):
        if self._message_index is not None:
            self.show_in_chat_requested.emit(self._message_index)

    def _emit_show_activity(self):
        if self._event_id:
            self.show_event_requested.emit(self._event_id)
        elif self._message_index is not None:
            self.focus_message_requested.emit(self._message_index)

    def _emit_focus_file(self):
        if self._primary_file:
            self.focus_file_requested.emit(self._primary_file)

    def _emit_open_file(self):
        if self._primary_file:
            self.open_file_requested.emit(self._primary_file)

    def _copy_path(self):
        if not self._primary_file:
            return
        QApplication.clipboard().setText(self._primary_file)
        QToolTip.showText(
            self.more_button.mapToGlobal(self.more_button.rect().center()),
            "Path copied",
        )

    def _emit_center(self):
        if self._node is not None:
            self.center_node_requested.emit(str(self._node.id))

    def _emit_subagent(self):
        if self._subagent_id:
            self.open_subagent_requested.emit(self._subagent_id)

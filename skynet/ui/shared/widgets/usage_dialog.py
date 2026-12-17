"""About and local usage-statistics dialogs."""

from datetime import UTC, datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from skynet.providers import format_compact_count, format_cost_usd
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import icon_pixmap
from skynet.ui.shared.widgets.components import (
    BrandOrb,
    card_heading,
    card_layout,
    label,
    scrollable,
)
from skynet.ui.shared.widgets.heatmap import UsageCalendarHeatmap, UsageWeekdayHeatmap
from skynet.ui.shared.widgets.selectors import Dropdown
from skynet.ui.shared.window_chrome import install_window_chrome
from skynet.version import __version__

UsageHeatmap = UsageCalendarHeatmap
_UNSET = object()


def _format_reset(value):
    """Render a provider reset timestamp in local time."""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return text
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    local = parsed.astimezone()
    pattern = "%b %d, %H:%M" if local.year == datetime.now().year else "%b %d, %Y, %H:%M"
    return local.strftime(pattern)


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("About Skynet")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(10)
        heading = QHBoxLayout()
        mark = BrandOrb(48)
        heading.addWidget(mark)
        copy = QVBoxLayout()
        copy.setSpacing(2)
        copy.addWidget(label("Skynet", "dialogTitle"))
        copy.addWidget(label("AGENT CONSOLE", "eyebrow"))
        heading.addLayout(copy, 1)
        layout.addLayout(heading)
        layout.addWidget(label("A quiet console for local and hosted AI agents.", "heroText"))
        version = QApplication.applicationVersion() or __version__
        about_note = label(
            f"Version {version}\n\nBuilt with PySide6. Conversations, agent state, and connection "
            "settings stay on this device unless you send them to a configured endpoint.",
            "muted",
        )
        about_note.setWordWrap(True)
        layout.addWidget(about_note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)
        install_window_chrome(self, auto_size=True)


class UsageDialog(QDialog):
    """Application-only usage statistics from conversations saved locally."""

    def __init__(
        self,
        parent=None,
        device_stats=None,
        activity=None,
        account_quota=None,
        account_enabled=False,
    ):
        super().__init__(parent)
        self.device_stats = device_stats if isinstance(device_stats, dict) else {}
        self.account_quota = account_quota if isinstance(account_quota, dict) else {}
        self.account_enabled = bool(account_enabled)
        source_activity = activity
        if not isinstance(source_activity, dict):
            source_activity = self.device_stats.get("activity")
        self.activity = source_activity if isinstance(source_activity, dict) else {}
        self.setObjectName("usageDialog")
        self.setWindowTitle("Usage statistics")
        self.resize(780, 760)
        self.setMinimumSize(600, 500)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 18)
        root.setSpacing(14)
        install_window_chrome(self)
        self._build_usage_heading(root)
        self._content_scroll = None
        self._build_content(root)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        root.addWidget(buttons)
        self._update_heatmap_summary()

    def refresh(
        self,
        *,
        device_stats=_UNSET,
        activity=_UNSET,
        account_quota=_UNSET,
        account_enabled=_UNSET,
    ):
        """Replace the displayed totals with a fresh snapshot.

        The dialog is reused while the application is open. Rebuilding the
        cards here keeps a newly enabled account-usage setting, a changed
        active connection, and up-to-date local totals from going stale.
        """
        if account_enabled is not _UNSET:
            self.account_enabled = bool(account_enabled)
        if account_quota is not _UNSET:
            self.account_quota = (
                account_quota if isinstance(account_quota, dict) else {})
        if device_stats is not _UNSET:
            self.device_stats = (
                device_stats if isinstance(device_stats, dict) else {})
            if activity is _UNSET:
                activity = self.device_stats.get("activity")
        if activity is not _UNSET:
            self.activity = activity if isinstance(activity, dict) else {}
        old = self._content_scroll
        if old is not None:
            self.layout().removeWidget(old)
            old.setParent(None)
            old.deleteLater()
            self._content_scroll = None
        self._build_content(self.layout())
        self._update_heatmap_summary()

    def _build_content(self, root):
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(14)
        self._build_device_card(content_layout)
        if self.account_enabled:
            self._build_account_card(content_layout)
        self._build_heatmap_card(content_layout)
        self._build_rhythm_card(content_layout)
        content_layout.addStretch(1)
        scroll = scrollable(content)
        self._content_scroll = scroll
        root.insertWidget(1, scroll, 1)

    def _build_usage_heading(self, root):
        heading = QHBoxLayout()
        heading.setSpacing(11)
        mark = QLabel()
        mark.setObjectName("statIcon")
        mark.setFixedSize(42, 42)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setPixmap(icon_pixmap("chart", 21, theme_color("accent"), 1.5))
        heading.addWidget(mark)
        heading_copy = QVBoxLayout()
        heading_copy.setSpacing(1)
        heading_copy.addWidget(label("Usage statistics", "dialogTitle"))
        heading_copy.addWidget(
            label(
                "Token, message, and cost totals from conversations saved in Skynet.", "eventMeta"
            )
        )
        heading.addLayout(heading_copy, 1)
        root.addLayout(heading)

    def _build_device_card(self, content_layout):
        device_card = QFrame()
        device_layout = card_layout(device_card)
        device_layout.addLayout(self._card_heading("database", "This device"))
        device_layout.addWidget(
            label(
                "Totals from conversations saved by this application. Remote account, "
                "server, and workspace usage are not included.",
                muted=True,
            )
        )
        stats = self.device_stats
        cost_reported = bool(stats.get("cost_reported"))
        cost_value = format_cost_usd(stats.get("cost_usd", 0)) if cost_reported else "—"
        entries = [
            (
                f"{int(stats.get('conversations', 0)):,}",
                "Conversations",
                f"{int(stats.get('turns', 0)):,} assistant turns",
            ),
            (
                f"{int(stats.get('messages', 0)):,}",
                "Messages",
                f"{int(stats.get('prompts', 0)):,} prompts",
            ),
            (
                format_compact_count(stats.get("input_tokens", 0)),
                "Input tokens",
                f"{int(stats.get('input_tokens', 0)):,} reported",
            ),
            (
                format_compact_count(stats.get("output_tokens", 0)),
                "Output tokens",
                f"{int(stats.get('output_tokens', 0)):,} reported",
            ),
            (
                format_compact_count(stats.get("cache_read_tokens", 0)),
                "Cached input",
                f"{int(stats.get('cache_read_tokens', 0)):,} reported",
            ),
            (
                format_compact_count(stats.get("cache_write_tokens", 0)),
                "Cache writes",
                f"{int(stats.get('cache_write_tokens', 0)):,} reported",
            ),
            (
                cost_value,
                "Cost",
                "Reported by the provider"
                if cost_reported
                else "No cost was reported",
            ),
        ]
        self._add_stat_grid(device_layout, tuple(entries))
        content_layout.addWidget(device_card)

    def _build_account_card(self, content_layout):
        account_card = QFrame()
        account_layout = card_layout(account_card)
        account_layout.addLayout(self._card_heading("activity", "Account usage"))
        entries = []
        for key, title in (
            ("rolling_5h", "5-hour limit"),
            ("weekly", "Weekly limit"),
            ("monthly", "Monthly limit"),
        ):
            quota = self.account_quota.get(key)
            if isinstance(quota, dict) and quota.get("percent") is not None:
                entries.append(
                    (f"{quota['percent']}%", title, self._quota_detail(quota)))
        if entries:
            account_layout.addWidget(
                label(
                    "Live quota from the active connection's provider account. "
                    "Totals above remain local to this device.",
                    muted=True,
                )
            )
            self._add_stat_grid(
                account_layout, tuple(entries), columns=min(3, len(entries)))
        else:
            account_layout.addWidget(
                label(
                    "Account usage is not available for the active connection. "
                    "The provider may not support quota reporting, or the request "
                    "failed.",
                    muted=True,
                )
            )
        content_layout.addWidget(account_card)

    @staticmethod
    def _quota_detail(quota):
        resets_at = quota.get("resets_at")
        if resets_at:
            return f"Resets {_format_reset(resets_at)}"
        return str(quota.get("status") or "Account quota")

    def _build_heatmap_card(self, content_layout):
        heatmap_card = QFrame()
        heatmap_layout = card_layout(heatmap_card)
        heatmap_head = self._card_heading("chart", "Usage heatmap")
        self.metric_picker = Dropdown()
        self.metric_picker.addItem("Messages", "messages")
        self.metric_picker.addItem("Tokens", "tokens")
        self.metric_picker.addItem("Cost", "cost")
        self.metric_picker.setFixedWidth(136)
        self.metric_picker.setAccessibleName("Heatmap metric")
        self.metric_picker.setToolTip("Choose what the heatmaps measure")
        self.metric_picker.currentIndexChanged.connect(self._metric_changed)
        heatmap_head.addWidget(self.metric_picker)
        heatmap_layout.addLayout(heatmap_head)
        heatmap_layout.addWidget(
            label(
                "Daily usage over the last 12 months. Hover any square for that day's "
                "messages, tokens, and cost.",
                muted=True,
            )
        )
        self.heatmap = UsageCalendarHeatmap(self.activity, metric="messages")
        heatmap_layout.addWidget(self.heatmap)
        self.heatmap_summary = label("", "eventMeta")
        heatmap_layout.addWidget(self.heatmap_summary)
        content_layout.addWidget(heatmap_card)

    def _build_rhythm_card(self, content_layout):
        rhythm_card = QFrame()
        rhythm_layout = card_layout(rhythm_card)
        rhythm_layout.addLayout(self._card_heading("chart", "Weekly rhythm"))
        rhythm_layout.addWidget(
            label(
                "When saved messages happen across the week, based on local timestamps.", muted=True
            )
        )
        self.weekday_heatmap = UsageWeekdayHeatmap(self.activity, metric="messages")
        rhythm_layout.addWidget(self.weekday_heatmap)
        content_layout.addWidget(rhythm_card)

    @staticmethod
    def _card_heading(icon_name, title):
        return card_heading(icon_name, title)

    @staticmethod
    def _stat_tile(value, title, hint=""):
        tile = QFrame()
        tile.setObjectName("statTile")
        layout = QVBoxLayout(tile)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        value_label = label(str(value), "statValue")
        value_label.setToolTip(str(value))
        layout.addWidget(value_label)
        layout.addWidget(label(title, "statLabel"))
        if hint:
            hint_label = label(hint, "statHint")
            hint_label.setWordWrap(True)
            layout.addWidget(hint_label)
        return tile

    def _add_stat_grid(self, parent_layout, items, columns=4):
        strip = QFrame()
        strip.setObjectName("statsStrip")
        grid = QGridLayout(strip)
        grid.setContentsMargins(18, 16, 18, 16)
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(16)
        for index, (value, title, hint) in enumerate(items):
            grid.addWidget(self._stat_tile(value, title, hint), index // columns, index % columns)
        for column in range(columns):
            grid.setColumnStretch(column, 1)
        parent_layout.addWidget(strip)
        return strip

    def _metric_changed(self):
        metric = self.metric_picker.currentData() or "messages"
        self.heatmap.set_metric(metric)
        self.weekday_heatmap.set_metric(metric)
        self._update_heatmap_summary()

    def _update_heatmap_summary(self):
        activity = self.activity
        active_days = activity.get("active_days", 0)
        streak = activity.get("longest_streak", 0)
        try:
            active_days = int(active_days)
            streak = int(streak)
        except (TypeError, ValueError):
            active_days = streak = 0
        if active_days:
            text = (
                f"{active_days:,} active day{'s' if active_days != 1 else ''}"
                f" · longest streak {streak:,} day{'s' if streak != 1 else ''}"
            )
        else:
            text = "No saved activity yet. New messages will appear here."
        self.heatmap_summary.setText(text)

"""Collapsed-sidebar conversation dock.

The dock is a compact, non-scrolling view of Recents. Pinned conversations
come first, followed by recent conversations in Recents order; only complete
tiles that fit the available height are shown. Anything that does not fit is
reported through ``overflow_changed`` so the Recent chats button can advertise
the rest of the list without turning the rail into a scroll region.
"""

from __future__ import annotations

import unicodedata
from functools import lru_cache

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QAbstractButton, QApplication, QSizePolicy, QWidget

from skynet.ui.shared.theme import (
    UI_FONT,
    _preferred_family,
    color,
    icon_pixmap,
    presentation_style,
    presentation_style_spec,
    text_scale,
    ui_font_family,
)

COLLAPSED_SIDEBAR_WIDTH = 64
TILE_GAP = 4
DOCK_TOP_PAD = 11
DOCK_GROUP_GAP = 17
TOP_DIVIDER_WIDTH = 20
GROUP_DIVIDER_WIDTH = 12
STATUS_CENTER_OFFSET = 6
STATUS_HALO_RADIUS = 6
BUSY_INTERVAL_MS = 33
BUSY_PHASE_STEP = 0.0205
FACE_INSET = 3.0
FOCUS_INSET = 3.0
ORBIT_TRACK_INSET = 1.0
ORBIT_ARC_FRACTION = 0.31
# BusySpinner paints a 255-degree arc; a focused working tile expands its
# orbit to the same sweep so keyboard focus reads as clearly as the glyph.
ORBIT_FOCUS_ARC_FRACTION = 255.0 / 360.0
ORBIT_FOCUS_TRANSITION_MS = 180
ORBIT_SAMPLES = 48


def collapsed_tile_size() -> int:
    """Match the inner width of the collapsed sidebar for the active style."""
    spec = presentation_style_spec()
    return max(24, COLLAPSED_SIDEBAR_WIDTH - 2 * spec.shell.collapsed_sidebar_margin)


def _tile_radius() -> int:
    # Capsule uses a true circle so the working orbit keeps constant curvature
    # instead of slowing along straight edges and tightening at the corners.
    return {"classic": 8, "layered": 10, "capsule": 999}.get(
        presentation_style(), 10)


def _rail_background_role() -> str:
    return "overlay" if presentation_style() in {"layered", "capsule"} else "sidebar"


def _graphemes(text: str) -> list[str]:
    clusters: list[str] = []
    join_next = False
    for char in str(text or ""):
        if not clusters:
            clusters.append(char)
            join_next = char == "\u200d"
            continue
        codepoint = ord(char)
        previous = clusters[-1]
        regional_pair = (
            0x1F1E6 <= codepoint <= 0x1F1FF
            and len(previous) == 1
            and 0x1F1E6 <= ord(previous) <= 0x1F1FF
        )
        if (join_next or char == "\u200d"
                or unicodedata.category(char).startswith("M")
                or char in ("\ufe0e", "\ufe0f")
                or 0x1F3FB <= codepoint <= 0x1F3FF
                or regional_pair):
            clusters[-1] += char
        else:
            clusters.append(char)
        join_next = char == "\u200d"
    return clusters


def _upper_clusters(text: str) -> list[str]:
    clusters: list[str] = []
    for cluster in _graphemes(text):
        clusters.extend(_graphemes(cluster.upper()))
    return clusters


def monogram_text(title: str) -> str:
    """Return a one- or two-glyph monogram for a conversation title.

    Untitled conversations return an empty string so the tile can use the
    conversation glyph instead of a wall of identical ``NC`` tiles.
    """
    text = unicodedata.normalize("NFC", str(title or "")).strip()
    if not text or text.casefold() == "new chat":
        return ""
    words = text.split()
    picks: list[str] = []
    first_word_letters: list[str] = []
    for word in words:
        clusters = _graphemes(word)
        letters = [
            cluster for cluster in clusters
            if unicodedata.category(cluster[0])[0] in {"L", "N"}
        ]
        if not letters:
            continue
        if not first_word_letters:
            first_word_letters = letters
        picks.append(letters[0])
        if len(picks) == 2:
            break
    if not picks:
        picks = _graphemes(text)[:2]
    elif len(picks) == 1 and len(first_word_letters) > 1:
        picks.append(first_word_letters[1])
    uppercase: list[str] = []
    for pick in picks:
        uppercase.extend(_upper_clusters(pick))
    return "".join(uppercase[:2])


def entry_tooltip(entry: dict) -> str:
    title = str(entry.get("title") or "New chat")
    status = str(entry.get("status") or "")
    if not status and entry.get("busy"):
        status = "Running"
    flags = []
    if status:
        flags.append(status)
    if entry.get("pinned"):
        flags.append("Pinned")
    if entry.get("unread"):
        flags.append("New reply")
    if entry.get("mirror"):
        flags.append("Mirror window open")
    lines = [title]
    if flags:
        lines.append(" · ".join(flags))
    meta = str(entry.get("meta") or "")
    if meta:
        lines.append(meta)
    time_text = str(entry.get("time") or "")
    if time_text:
        lines.append(f"Last active {time_text}")
    return "\n".join(lines)


def entry_accessible_name(entry: dict) -> str:
    name = str(entry.get("accessible") or entry.get("title") or "New chat")
    if entry.get("pinned"):
        name = f"{name}, Pinned"
    return name


@lru_cache(maxsize=64)
def _cached_monogram_font(pixel_size: int, family: str) -> QFont:
    font = QFont(family)
    font.setPixelSize(max(1, int(pixel_size)))
    font.setWeight(QFont.Weight.DemiBold)
    return font


def _monogram_font(pixel_size: int) -> QFont:
    family = ui_font_family() or _preferred_family(UI_FONT)
    return _cached_monogram_font(int(pixel_size), family)


@lru_cache(maxsize=256)
def _fitted_monogram_font(
        text: str, glyphs: int, tile_size: int, scale: float,
        family: str) -> QFont:
    base = (13 if glyphs == 1 else 11) * max(0.85, min(1.5, scale))
    cap = max(8, int(tile_size * 0.48))
    target = max(8, min(cap, round(base)))
    limit = max(4, tile_size - 12)
    size = target
    font = _cached_monogram_font(size, family)
    metrics = QFontMetrics(font)
    while size > 7 and (
            metrics.horizontalAdvance(text) > limit
            or metrics.height() > limit):
        size -= 1
        font = _cached_monogram_font(size, family)
        metrics = QFontMetrics(font)
    return font


class ChatDockTile(QAbstractButton):
    """One compact conversation tile in the collapsed rail."""

    activated = Signal(str)
    context_requested = Signal(str, QPoint)
    navigate_requested = Signal(str, int)
    focused = Signal(str)

    def __init__(self, entry: dict, parent=None):
        super().__init__(parent)
        self.setObjectName("chatDockTile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._entry: dict = {}
        self._status_kind = ""
        self._busy_active = False
        self._unread = False
        self._tile_size = collapsed_tile_size()
        self._focus_visible = False
        self._monogram_value = ""
        self._orbit_track_key = None
        self._orbit_track = None
        self._orbit_points = []
        self._busy_phase = (sum(ord(char) for char in str(
            (entry or {}).get("id") or "chat")) % 100) / 100.0
        self._focus_arc = 0.0
        self._focus_arc_target = 0.0
        self._busy_timer = QTimer(self)
        self._busy_timer.setInterval(BUSY_INTERVAL_MS)
        self._busy_timer.timeout.connect(self._advance_busy)
        self.clicked.connect(lambda: self.activated.emit(self.chat_id))
        self.set_entry(entry)

    @property
    def chat_id(self) -> str:
        return str(self._entry.get("id") or "")

    @property
    def entry(self) -> dict:
        return dict(self._entry)

    @property
    def status_kind(self) -> str:
        return self._status_kind

    @property
    def busy_active(self) -> bool:
        return self._busy_active

    def set_entry(self, entry: dict):
        self._entry = dict(entry or {})
        self._monogram_value = monogram_text(self._entry.get("title") or "")
        self._status_kind = str(self._entry.get("status_kind") or "")
        self._busy_active = bool(
            self._entry.get("busy")) and self._status_kind != "attention"
        self._unread = bool(self._entry.get("unread"))
        self._sync_busy_timer()
        expanded = bool(self._entry.get("active")) or self.hasFocus()
        self._set_focus_arc_target(1.0 if expanded else 0.0)
        self.setToolTip(entry_tooltip(self._entry))
        self.setAccessibleName(entry_accessible_name(self._entry))
        self.update()

    def _reduced_motion(self) -> bool:
        app = QApplication.instance()
        return bool(app is not None and app.property("skynet_reduced_motion"))

    def _sync_busy_timer(self):
        timer = getattr(self, "_busy_timer", None)
        if timer is None:
            return
        if (self._busy_active and self.isVisible()
                and not self._reduced_motion()):
            if not timer.isActive():
                timer.start()
        else:
            timer.stop()

    def _advance_busy(self):
        if self._reduced_motion() or not self._busy_active:
            self._busy_timer.stop()
            return
        # The rounded path runs clockwise, so decreasing the phase moves the
        # orbit counter-clockwise to match BusySpinner.
        self._busy_phase = (self._busy_phase - BUSY_PHASE_STEP) % 1.0
        step = BUSY_INTERVAL_MS / ORBIT_FOCUS_TRANSITION_MS
        delta = self._focus_arc_target - self._focus_arc
        if abs(delta) <= step:
            self._focus_arc = self._focus_arc_target
        else:
            self._focus_arc += step if delta > 0 else -step
        self.update()

    def _set_focus_arc_target(self, target: float):
        self._focus_arc_target = float(target)
        # With no visible orbit there is nothing to animate; keep the stored
        # value aligned so the next working state starts at the right length.
        if self._reduced_motion() or not self._busy_active:
            self._focus_arc = self._focus_arc_target
        elif self._focus_arc != self._focus_arc_target:
            self._sync_busy_timer()
        self.update()

    def _orbit_arc_fraction(self) -> float:
        # Ease the arc-length change in and out so focus gains and losses do
        # not pop against the steadily rotating orbit.
        t = max(0.0, min(1.0, self._focus_arc))
        eased = t * t * (3.0 - 2.0 * t)
        return (
            ORBIT_ARC_FRACTION
            + (ORBIT_FOCUS_ARC_FRACTION - ORBIT_ARC_FRACTION) * eased
        )

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_busy_timer()

    def hideEvent(self, event):
        self._sync_busy_timer()
        super().hideEvent(event)

    def set_tile_size(self, size: int):
        size = max(1, int(size))
        self._tile_size = size
        self.setFixedSize(size, size)

    def set_focus_tab_stop(self, enabled: bool):
        self.setFocusPolicy(
            Qt.FocusPolicy.StrongFocus if enabled else Qt.FocusPolicy.ClickFocus)

    def _monogram(self) -> str:
        return self._monogram_value

    def _monogram_pixel_size(self, glyphs: int) -> int:
        base = (13 if glyphs == 1 else 11) * max(0.85, min(1.5, text_scale()))
        cap = max(8, int(self._tile_size * 0.48))
        return max(8, min(cap, round(base)))

    def _fit_font(self, text: str, glyphs: int):
        family = ui_font_family() or _preferred_family(UI_FONT)
        return _fitted_monogram_font(
            text, int(glyphs), int(self._tile_size), text_scale(), family)

    def _dot_kind(self) -> str:
        if self._status_kind == "attention":
            return "warning"
        if self._busy_active:
            return ""
        if self._status_kind == "active":
            return "accent"
        if self._unread:
            return "unread"
        return ""

    @staticmethod
    def _rounded_path(rect: QRectF, radius: float) -> QPainterPath:
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        return path

    def _orbit_segment(self, track: QPainterPath, phase: float) -> QPainterPath:
        arc_fraction = self._orbit_arc_fraction()
        steps = max(16, int(ORBIT_SAMPLES * arc_fraction))
        segment = QPainterPath()
        points = self._orbit_points
        if points:
            count = len(points)
            for index in range(steps + 1):
                percent = (phase + arc_fraction * index / steps) % 1.0
                point = points[int(percent * count) % count]
                if index == 0:
                    segment.moveTo(point)
                else:
                    segment.lineTo(point)
            return segment
        for index in range(steps + 1):
            point = track.pointAtPercent(
                (phase + arc_fraction * index / steps) % 1.0)
            if index == 0:
                segment.moveTo(point)
            else:
                segment.lineTo(point)
        return segment

    def _paint_busy_orbit(self, painter, rect, radius, *, active=False):
        track_rect = rect.adjusted(
            ORBIT_TRACK_INSET, ORBIT_TRACK_INSET,
            -ORBIT_TRACK_INSET, -ORBIT_TRACK_INSET)
        track_radius = max(1.0, radius - ORBIT_TRACK_INSET)
        track_key = (
            track_rect.x(), track_rect.y(),
            track_rect.width(), track_rect.height(), track_radius)
        if track_key != self._orbit_track_key:
            self._orbit_track_key = track_key
            self._orbit_track = self._rounded_path(track_rect, track_radius)
            self._orbit_points = [
                self._orbit_track.pointAtPercent(index / 256.0)
                for index in range(256)
            ]
        track = self._orbit_track
        painter.setBrush(Qt.BrushStyle.NoBrush)
        accent = QColor(color("accent"))
        if active:
            track_color = QColor(accent)
            track_color.setAlpha(150)
            painter.setPen(QPen(track_color, 1.0))
        else:
            painter.setPen(QPen(QColor(color("border")), 1.0))
        painter.drawPath(track)
        arc = self._orbit_segment(track, self._busy_phase)
        layers = (
            ((9.0, 72), (5.6, 140), (2.4, 255))
            if active else
            ((6.5, 20), (4.2, 48), (2.0, 235))
        )
        for width, alpha in layers:
            glow = QColor(accent)
            glow.setAlpha(alpha)
            painter.setPen(QPen(
                glow, width, Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(arc)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = self.width()
        rect = QRectF(
            FACE_INSET, FACE_INSET,
            size - 2.0 * FACE_INSET, size - 2.0 * FACE_INSET)
        radius = min(
            float(_tile_radius()), max(1.0, size / 2.0 - FACE_INSET))
        active = bool(self._entry.get("active"))
        hovered = self.underMouse()
        pressed = self.isDown()

        if active or pressed or self._busy_active:
            fill = color("accent_soft")
        elif hovered:
            fill = color("surface_alt")
        else:
            fill = None
        if fill is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(rect, radius, radius)

        if self._busy_active:
            # The working state is an orbiting arc on the tile outline; the
            # static border gives way to the track and light arc. Active work
            # keeps a dim accent track so the current conversation still reads.
            self._paint_busy_orbit(painter, rect, radius, active=active)
        else:
            if active:
                border_role, border_width = "accent", 1.5
            elif pressed:
                border_role, border_width = "border_strong", 1.5
            elif hovered:
                border_role, border_width = "border_strong", 1.0
            else:
                border_role, border_width = "border", 1.0
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(color(border_role)), border_width))
            painter.drawRoundedRect(rect, radius, radius)

        if self._focus_visible:
            # Keep the focus ring inside the tile face so it never covers the
            # working orbit on the outer edge.
            focus_rect = rect.adjusted(
                FOCUS_INSET, FOCUS_INSET, -FOCUS_INSET, -FOCUS_INSET)
            focus_radius = max(1.0, radius - FOCUS_INSET)
            painter.setPen(QPen(QColor(color("accent_alt")), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                focus_rect, focus_radius, focus_radius)

        dot_kind = self._dot_kind()
        if dot_kind:
            center = QPointF(
                rect.right() - STATUS_CENTER_OFFSET,
                rect.top() + STATUS_CENTER_OFFSET)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color(_rail_background_role())))
            painter.drawEllipse(center, STATUS_HALO_RADIUS, STATUS_HALO_RADIUS)
            dot_radius = 3.2 if dot_kind == "warning" else 3.0
            painter.setBrush(QColor(color(dot_kind)))
            painter.drawEllipse(center, dot_radius, dot_radius)

        text_role = (
            "text" if (active or hovered or pressed or self._busy_active)
            else "text_muted"
        )
        content = self._monogram()
        if content:
            font = self._fit_font(content, len(content))
            painter.setFont(font)
            painter.setPen(QColor(color(text_role)))
            painter.drawText(
                rect, Qt.AlignmentFlag.AlignCenter, content)
        else:
            glyph_size = max(12, round(size * 0.36))
            painter.drawPixmap(
                (size - glyph_size) // 2, (size - glyph_size) // 2,
                icon_pixmap("chat", glyph_size, color(text_role), 1.5))
        painter.end()

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def focusInEvent(self, event):
        parent = self.parentWidget()
        if (event.reason() == Qt.FocusReason.ActiveWindowFocusReason
                and parent is not None and parent.isWindow()):
            # A standalone dock should not auto-focus a tile just because its
            # window was activated; keyboard focus enters explicitly instead.
            self.clearFocus()
            return
        self._focus_visible = event.reason() != Qt.FocusReason.MouseFocusReason
        # The focus ring is keyboard-only, but a focused working tile should
        # always show its expanded orbit sweep.
        self._set_focus_arc_target(1.0)
        self.focused.emit(self.chat_id)
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self._focus_visible = False
        # Selecting a conversation moves keyboard focus to the chat surface.
        # The active conversation stays expanded so it still reads as the
        # focused entry instead of snapping back right after the click.
        expanded = bool(self._entry.get("active"))
        self._set_focus_arc_target(1.0 if expanded else 0.0)
        self.update()
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (
                Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Home,
                Qt.Key.Key_End):
            self.navigate_requested.emit(self.chat_id, key)
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.click()
            event.accept()
            return
        if (key == Qt.Key.Key_Menu
                or (key == Qt.Key.Key_F10
                    and event.modifiers() & Qt.KeyboardModifier.ShiftModifier)):
            self.context_requested.emit(
                self.chat_id, self.mapToGlobal(self.rect().center()))
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        self.context_requested.emit(self.chat_id, event.globalPos())
        event.accept()


class ChatDock(QWidget):
    """Vertical stack of conversation tiles for the collapsed sidebar."""

    chat_selected = Signal(str)
    context_requested = Signal(str, QPoint)
    overflow_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sidebarChatDock")
        self.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(0)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("Recent chats in collapsed sidebar")
        self._entries: list[dict] = []
        self._tiles: dict[str, ChatDockTile] = {}
        self._collapsed = False
        self._overflow = 0
        self._tab_id = ""
        self._rows: list[tuple[dict, int]] = []
        self._boundary_y: int | None = None
        self._tile_size = collapsed_tile_size()

    def entries(self) -> list[dict]:
        return [dict(entry) for entry in self._entries]

    def visible_chat_ids(self) -> list[str]:
        return [str(entry.get("id") or "") for entry, _y in self._rows]

    def visible_tiles(self) -> list[ChatDockTile]:
        return [self._tiles[chat_id] for chat_id in self.visible_chat_ids()
                if chat_id in self._tiles]

    def overflow_count(self) -> int:
        return self._overflow

    def has_entries(self) -> bool:
        return bool(self._entries)

    def set_collapsed(self, collapsed: bool):
        collapsed = bool(collapsed)
        self._collapsed = collapsed
        self._apply_visibility()
        if collapsed and self.isVisible():
            QTimer.singleShot(0, self._relayout_tiles)

    def set_entries(self, entries, total=None):
        # The dock mirrors the current session rather than every seeded Recents
        # row: only conversations opened or messaged in this session appear,
        # matching the Dashboard's session conversation list.
        self._entries = [
            dict(entry) for entry in (entries or [])
            if entry.get("interacted", True)
        ]
        self._apply_visibility()
        self._relayout_tiles()

    def _apply_visibility(self):
        # Stay visible while collapsed even with no conversations: the dock
        # owns the expanding layout slot that keeps the rail controls packed
        # at the top and bottom instead of spreading apart.
        self.setVisible(bool(self._collapsed))

    def _plan_rows(self):
        size = self._tile_size
        height = max(0, self.height())
        rows: list[tuple[dict, int]] = []
        boundary_y = None
        previous_pinned = False
        for entry in self._entries:
            pinned = bool(entry.get("pinned"))
            if not rows:
                y = DOCK_TOP_PAD
            elif previous_pinned and not pinned:
                y = rows[-1][1] + size + DOCK_GROUP_GAP
            else:
                y = rows[-1][1] + size + TILE_GAP
            if y + size > height:
                break
            if rows and previous_pinned and not pinned:
                boundary_y = rows[-1][1] + size + (DOCK_GROUP_GAP - 1) // 2
            rows.append((entry, y))
            previous_pinned = pinned
        return rows, boundary_y

    def _relayout_tiles(self):
        old_order = [
            str(entry.get("id") or "") for entry, _y in self._rows]
        self._tile_size = collapsed_tile_size()
        rows, boundary_y = self._plan_rows()
        self._rows = rows
        self._boundary_y = boundary_y
        visible_ids = [str(entry.get("id") or "") for entry, _y in rows]
        visible_set = set(visible_ids)
        tab_tile = self._tiles.get(self._tab_id)
        focus_lost_at = None
        if (tab_tile is not None and tab_tile.hasFocus()
                and self._tab_id not in visible_set):
            focus_lost_at = (
                old_order.index(self._tab_id)
                if self._tab_id in old_order else 0)
        for chat_id in list(self._tiles):
            if chat_id not in visible_set:
                tile = self._tiles.pop(chat_id)
                tile.hide()
                tile.deleteLater()
        x = max(0, (self.width() - self._tile_size) // 2)
        for entry, y in rows:
            chat_id = str(entry.get("id") or "")
            tile = self._tiles.get(chat_id)
            if tile is None:
                tile = ChatDockTile(entry, self)
                tile.activated.connect(self.chat_selected)
                tile.context_requested.connect(self.context_requested)
                tile.navigate_requested.connect(self._navigate)
                tile.focused.connect(self._tile_focused)
                self._tiles[chat_id] = tile
            else:
                tile.set_entry(entry)
            tile.set_tile_size(self._tile_size)
            tile.setGeometry(x, y, self._tile_size, self._tile_size)
            tile.show()
        if focus_lost_at is not None and visible_ids:
            self._tab_id = visible_ids[
                min(focus_lost_at, len(visible_ids) - 1)]
        elif self._tab_id not in visible_set:
            active_id = next(
                (str(entry.get("id") or "") for entry, _y in rows
                 if entry.get("active")), "")
            self._tab_id = (
                active_id if active_id in visible_set
                else (visible_ids[0] if visible_ids else ""))
        for chat_id, tile in self._tiles.items():
            tile.set_focus_tab_stop(chat_id == self._tab_id)
        if focus_lost_at is not None and self._tab_id in self._tiles:
            self._tiles[self._tab_id].setFocus(Qt.FocusReason.TabFocusReason)
        self._sync_overflow()
        self.update()

    def _sync_overflow(self):
        overflow = max(0, len(self._entries) - len(self._rows))
        if overflow != self._overflow:
            self._overflow = overflow
            self.overflow_changed.emit(overflow)

    def _tile_focused(self, chat_id: str):
        if chat_id not in self._tiles or chat_id == self._tab_id:
            return
        self._tab_id = chat_id
        for tile_id, tile in self._tiles.items():
            tile.set_focus_tab_stop(tile_id == chat_id)

    def _navigate(self, chat_id: str, key: int):
        order = [str(entry.get("id") or "") for entry, _y in self._rows]
        if not order:
            return
        try:
            index = order.index(chat_id)
        except ValueError:
            index = 0
        if key == Qt.Key.Key_Up:
            index = max(0, index - 1)
        elif key == Qt.Key.Key_Down:
            index = min(len(order) - 1, index + 1)
        elif key == Qt.Key.Key_Home:
            index = 0
        elif key == Qt.Key.Key_End:
            index = len(order) - 1
        target = self._tiles.get(order[index])
        if target is not None:
            target.setFocus(Qt.FocusReason.TabFocusReason)

    def refresh_theme(self):
        for tile in self._tiles.values():
            tile.update()
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout_tiles()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._relayout_tiles)

    def paintEvent(self, event):
        if not self._rows:
            return
        painter = QPainter(self)
        width = self.width()
        border = QColor(color("border"))
        painter.fillRect(
            (width - TOP_DIVIDER_WIDTH) // 2, 0,
            TOP_DIVIDER_WIDTH, 1, border)
        if self._boundary_y is not None:
            painter.fillRect(
                (width - GROUP_DIVIDER_WIDTH) // 2, int(self._boundary_y),
                GROUP_DIVIDER_WIDTH, 1, border)
        painter.end()

    def sizeHint(self):
        return QSize(collapsed_tile_size(), 0)

    def minimumSizeHint(self):
        return QSize(1, 0)

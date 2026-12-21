"""Per-window motion scheduling, cancellation, and overlay playback."""

from __future__ import annotations

import time
from dataclasses import dataclass
from math import ceil

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

from skynet.platform.perf import perf_span

from .append import AppendRevealMixin
from .catalog import DEFAULT_MOTION_ID, get_motion_spec
from .character import character_timing
from .easing import easing_value
from .handoff import HandoffFadeMixin
from .intensity import intensity_profile
from .overlay import SnapshotOverlay
from .policy import MOTION_SETTING_KEYS, resolve_motion
from .setup import RevealSetupMixin
from .specs import MotionSpec, ResolvedMotion, RevealSpec
from .ticker import MotionTicker
from .timeline import plan_batch, plan_bulk
from .token import RevealMode

_HEAVY_REGION_LIMIT = 700
_PREVIEW_REPEAT_GAP_MS = 240
# Bound physical snapshot allocation, including high-DPI displays.
_MAX_CAPTURE_PIXELS = 8_000_000


@dataclass
class _RevealToken:
    mode: RevealMode = RevealMode.IDLE
    slot: str = "enter"
    kind: str = ""
    spec: MotionSpec | None = None
    override: str | None = None
    region: QRegion | None = None
    cells: list | None = None
    target: QWidget | None = None
    loop: bool = False
    loop_spec: str | None = None
    masked: bool = False
    previous_mask: QRegion | None = None
    mask_region: QRegion | None = None
    timer: QTimer | None = None
    animation: QVariantAnimation | None = None
    overlay: SnapshotOverlay | None = None
    effect: QGraphicsOpacityEffect | None = None
    char_mode: bool = False
    started_ms: float = 0.0
    total_ms: float = 0.0
    capture_rect: QRect | None = None
    cells_target: list[QRectF] | None = None
    cells_all: list | None = None
    cell_offset: int = 0
    size: QSize | None = None
    origin: QPoint | None = None


class MotionDirector(RevealSetupMixin, AppendRevealMixin, HandoffFadeMixin, QObject):
    """Execute one window's resolved motion policy."""

    def __init__(
        self, parent=None, *, settings=None, settings_service=None,
    ):
        super().__init__(parent)
        self.settings = settings if isinstance(settings, dict) else {}
        self.settings_service = settings_service
        self._tokens: dict[object, _RevealToken] = {}
        self._init_handoff_fades()
        self._ticker: MotionTicker | None = None
        self._transitions: dict[object, tuple] = {}
        self._stream_cps = 120.0
        self._stream_last_at: float | None = None
        self._resolved = resolve_motion(self.settings)
        # Targets can outlive their director (for example when a view is cached).
        self.destroyed.connect(lambda: self.cancel())
        changed = getattr(settings_service, "changed", None)
        if changed is not None:
            changed.connect(self._setting_changed)

    @property
    def resolved(self) -> ResolvedMotion:
        return self._resolved

    @property
    def ticker(self) -> MotionTicker:
        if self._ticker is None:
            self._ticker = MotionTicker(self)
        return self._ticker

    def refresh(self):
        self._resolved = resolve_motion(self.settings)
        self.cancel_reveals()
        if not self._resolved.interface_enabled:
            self.cancel()

    def apply_policy(self, resolved: ResolvedMotion):
        self._resolved = resolved
        self.cancel_reveals()
        if not resolved.interface_enabled:
            self.cancel()

    def refresh_theme(self):
        """Recolour active snapshot overlays after the theme palette changes."""
        for token in list(self._tokens.values()):
            overlay = getattr(token, "overlay", None)
            refresh = getattr(overlay, "refresh_theme", None)
            if callable(refresh):
                try:
                    refresh()
                except RuntimeError:
                    continue
        self._refresh_theme_fades()

    def _refresh_theme_fades(self):
        for record in list(getattr(self, "_fading", {}).values()):
            if not isinstance(record, tuple) or len(record) < 2:
                continue
            overlay = record[1]
            refresh = getattr(overlay, "refresh_theme", None)
            if callable(refresh):
                try:
                    refresh()
                except RuntimeError:
                    continue

    def _setting_changed(self, _domain, key):
        if key in MOTION_SETTING_KEYS:
            self.refresh()

    def mount(self, target, token=None, *, region=None, cells=None):
        self._schedule("enter", target, token, debounce_ms=0,
                       region=region, cells=cells)

    def append(self, target, token=None, *, region=None, cells=None,
               all_cells=None):
        if self._resolved.stream == "off" or not self._resolved.text_enabled:
            return
        self._schedule("append", target, token,
                       debounce_ms=0, region=region, cells=cells,
                       all_cells=all_cells)

    def settle(self, target=None, token=None):
        """Complete a live reveal without replaying one.

        The widget has already been updated with its final content by the time
        this runs, so settling must only tear down the in-flight snapshot and
        restore the real widget. Scheduling another reveal here would fade the
        entire completed card from zero opacity and make every response blink.
        """
        if not self._resolved.text_enabled:
            self.cancel(token)
            return
        if token is not None:
            self.cancel(token)
        elif target is not None:
            self._clear_fades_for_target(target)
            self.cancel(id(target))
        else:
            self.cancel()

    def attention(self, target, token=None):
        """Draw a bounded, policy-controlled attention pulse."""
        self._schedule("attention", target, token, debounce_ms=0)

    def release(self, token=None):
        """Idempotently drop every reveal and pending timer for a turn."""
        self.cancel(token)

    def cancel_reveals(self, prefix=None):
        """Cancel snapshot reveals without touching value transitions.

        Transcript rebuilds and view caching need to drop overlays whose
        targets are about to be hidden or destroyed, but must not interrupt
        unrelated sidebar or hover transitions.
        """
        prefix = None if prefix is None else str(prefix)
        for key in list(self._tokens):
            if prefix is None or str(key).startswith(prefix):
                self.cancel(key)
        for key in list(self._fading):
            if prefix is None or str(key).startswith(prefix):
                self._cancel_fade(key)

    def release_prefix(self, prefix):
        """Release every reveal whose token starts with ``prefix``."""
        prefix = str(prefix)
        for key in list(self._tokens):
            if str(key).startswith(prefix):
                self.cancel(key)
        for key in list(self._fading):
            if str(key).startswith(prefix):
                self._cancel_fade(key)

    def animate_value(self, key, start, end, apply, *, duration=110, on_finished=None):
        """Animate one scalar property through the shared policy."""
        transition_key = ("transition", key)
        self._cancel_transition(transition_key)
        if not self._resolved.interface_enabled:
            apply(end)
            if on_finished is not None:
                try:
                    on_finished()
                except RuntimeError:
                    pass
            return
        animation = QVariantAnimation(self)
        animation.setStartValue(float(start))
        animation.setEndValue(float(end))
        factor = min(
            1.0, intensity_profile("fade", self._resolved.intensity).duration_scale)
        animation.setDuration(max(40, int(duration * factor)))
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)

        def apply_value(value):
            try:
                apply(float(value))
            except RuntimeError:
                pass

        animation.valueChanged.connect(apply_value)
        animation.finished.connect(
            lambda: self._finish_transition(
                transition_key, apply, end, on_finished))
        self._transitions[transition_key] = (animation, apply, end, on_finished)
        animation.start()

    def _finish_transition(self, key, apply, end, on_finished=None):
        transition = self._transitions.pop(key, None)
        if transition is not None:
            transition[0].deleteLater()
        try:
            apply(end)
        except RuntimeError:
            pass
        if on_finished is not None:
            try:
                on_finished()
            except RuntimeError:
                pass

    def _cancel_transition(self, key):
        transition = self._transitions.pop(key, None)
        if transition is None:
            return
        animation = transition[0]
        try:
            animation.stop()
            animation.deleteLater()
        except RuntimeError:
            pass

    def preview(self, target, token="preview", spec_id=None, *, loop=False,
                region=None, cells=None):
        key = self._key(token, target)
        self._schedule("enter", target, token, debounce_ms=0,
                       spec_override=spec_id, region=region, cells=cells)
        entry = self._tokens.get(key)
        visible = False
        try:
            visible = target.isVisible()
        except (AttributeError, RuntimeError):
            pass
        if entry is None or not visible:
            self.cancel(key)
            return
        entry.loop = bool(loop and self._resolved.text_enabled)
        entry.loop_spec = str(spec_id) if (loop and spec_id) else None

    def _key(self, token, target):
        return token if token is not None else id(target)

    def is_busy(self, token):
        key = token if token is not None else None
        if key is None:
            return bool(self._tokens)
        entry = self._tokens.get(key)
        return entry is not None and entry.mode is not RevealMode.IDLE

    def _schedule(self, slot, target, token, *, debounce_ms, spec_override=None,
                  region=None, cells=None, all_cells=None):
        if not self._resolved.text_enabled or not isinstance(target, QWidget):
            return
        if slot == "enter":
            # A fresh response establishes a new output-speed baseline.
            self._stream_cps = 120.0
            self._stream_last_at = None
        key = self._key(token, target)
        # A new reveal owns the target. Retire a completed handoff fade first
        # so its snapshot cannot sit above the fresh animation.
        self._clear_fades_for_target(target)
        # A widget can have only one snapshot owner, even if callers change
        # semantic tokens. Otherwise one completion can expose another reveal.
        for other_key, other in tuple(self._tokens.items()):
            if other_key != key and other.target is target:
                self.cancel(other_key)
        current = self._tokens.get(key)
        if slot == "append":
            if (current is not None and current.mode is RevealMode.ACTIVE
                    and current.target is target):
                # Continue the same linear reveal instead of dropping the new
                # delta. The widget already holds the newest text, so the
                # rebuilt cells join the existing clock in reading order.
                if all_cells:
                    if self._extend_append(current, all_cells):
                        return
                    if self._tokens.get(key) is not current:
                        # Capture may synchronously cancel or replace its owner.
                        return
                elif not cells:
                    # Non-text appends have no cell geometry to extend. Let the
                    # in-flight whole-region reveal finish rather than blinking
                    # the widget by cancelling it.
                    return
            if current is not None and current.mode is RevealMode.PENDING:
                return
            self.cancel(key)
            entry = _RevealToken(
                mode=RevealMode.PENDING,
                slot=slot,
                override=str(spec_override) if spec_override else None,
                region=region,
                cells=list(cells) if cells else None,
                cells_all=list(all_cells) if all_cells else None,
                target=target,
            )
            self._tokens[key] = entry
            # Start in the same call stack as the text update. Waiting for a
            # timer would let Qt paint the new text, then hide it behind a
            # fresh overlay, which reads as a flash on every delta.
            self._start(slot, target, key)
            return
        self.cancel(key)
        entry = _RevealToken(
            mode=RevealMode.PENDING,
            slot=slot,
            override=str(spec_override) if spec_override else None,
            region=region,
            cells=list(cells) if cells else None,
            target=target,
        )
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(
            lambda: self._start_pending(slot, target, key, entry))
        entry.timer = timer
        self._tokens[key] = entry
        target.installEventFilter(self)
        timer.start(max(0, int(debounce_ms)))

    def _start_pending(self, slot, target, key, entry):
        if self._tokens.get(key) is entry:
            self._start(slot, target, key)

    @staticmethod
    def _capture_allowed(target, rect):
        ratio = target.devicePixelRatioF()
        return rect.width() * rect.height() * ratio * ratio <= _MAX_CAPTURE_PIXELS

    @staticmethod
    def _snapshot_widget(target):
        """Render a whole widget without its window background.

        ``QWidget.grab`` paints the window background behind the widget, which
        fills the transparent corners of styled surfaces. Cards with a capsule
        radius then flash as sharp rectangles for as long as their snapshot
        overlay owns the view. Rendering into a transparent pixmap keeps only
        what the widget itself paints. Scroll-area viewports are excluded by
        the caller because their surface comes from that window background.
        """
        ratio = target.devicePixelRatioF()
        size = target.size()
        pixmap = QPixmap(ceil(size.width() * ratio),
                         ceil(size.height() * ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        try:
            target.render(
                painter, QPoint(0, 0), QRegion(),
                QWidget.RenderFlag.DrawChildren)
        finally:
            painter.end()
        return pixmap

    @staticmethod
    def _snapshot_uses_window_background(target):
        parent = target.parentWidget()
        while parent is not None:
            viewport = getattr(parent, "viewport", None)
            if callable(viewport) and viewport() is target:
                return True
            parent = parent.parentWidget()
        return False

    @staticmethod
    def _capture(slot, target, parent, region):
        layout = getattr(target, "layout", None)
        if callable(layout):
            layout = layout()
        if layout is not None:
            layout.activate()
        capture_rect = region.boundingRect() if region is not None else None
        if capture_rect is not None and capture_rect.isEmpty():
            return None
        budget_rect = capture_rect if capture_rect is not None else target.rect()
        if not MotionDirector._capture_allowed(target, budget_rect):
            return None
        with perf_span("motion.capture", slot=slot):
            if capture_rect is not None:
                pixmap = target.grab(capture_rect)
            elif MotionDirector._snapshot_uses_window_background(target):
                pixmap = target.grab()
            else:
                pixmap = MotionDirector._snapshot_widget(target)
        if pixmap.isNull():
            return None
        origin = target.mapTo(parent, QPoint(0, 0))
        rect = target.rect().translated(origin)
        if capture_rect is None:
            return pixmap, rect, region
        # Capture and paint only the requested lines, not the whole accumulated
        # response, on every streaming delta or clipped entrance.
        overlay_rect = QRect(
            rect.topLeft() + capture_rect.topLeft(), capture_rect.size())
        overlay_region = (region.translated(-capture_rect.topLeft())
                          if region is not None else None)
        return pixmap, overlay_rect, overlay_region

    @staticmethod
    def _clear_timer(entry):
        timer = entry.timer
        entry.timer = None
        if timer is not None:
            timer.stop()
            timer.deleteLater()

    def _prepare_start(self, slot, target, key, override, region):
        if not target.isVisible() or target.width() <= 0 or target.height() <= 0:
            return None
        if region is not None and region.isEmpty():
            return None
        if target.graphicsEffect() is not None:
            return None
        if slot == "append" and region is None:
            # Without an exact changed region, hiding the whole widget would
            # blank the rest of the response. Let the text appear.
            return None
        parent = target.parentWidget()
        if parent is None:
            return None
        spec = self._spec_for(slot, override)
        if spec is None:
            return None
        limit = self._resolved.enter_region_px if slot == "enter" else None
        selected = get_motion_spec(override) if override else self._resolved.spec
        if selected.cost == "heavy" and limit is not None:
            limit = min(limit, _HEAVY_REGION_LIMIT)
        visible = target.visibleRegion()
        if visible.isEmpty():
            visible = QRegion(target.rect())
        if limit is not None and target.height() > limit:
            # Long entrances keep their real flow, but only the visible slice
            # is snapshotted and animated. Bulk pacing compresses the cadence.
            region = visible
        if (slot == "enter" and region is None
                and not self._capture_allowed(target, target.rect())):
            # A full snapshot would exceed the physical-pixel budget (common on
            # high-DPI displays). Animate the visible slice instead of silently
            # dropping the entrance altogether.
            region = visible
        elif region is not None:
            # Append capture precedes transcript auto-scroll. New lines can
            # lie outside the currently visible slice, or behind the active
            # reveal's mask, but must already belong to the next snapshot.
            # The overlay's ancestors clip its painting as scrolling settles.
            bounds = QRegion(target.rect()) if slot == "append" else visible
            region = region.intersected(bounds)
            if region.isEmpty():
                return None
        captured = self._capture(slot, target, parent, region)
        if captured is None:
            return None
        pixmap, overlay_rect, overlay_region = captured
        return spec, parent, region, pixmap, overlay_rect, overlay_region

    def _observe_stream(self, count):
        """Track the model's recent output rate for streaming cadence."""
        if count <= 0:
            return
        now = time.monotonic()
        if self._stream_last_at is not None:
            elapsed = max(0.001, now - self._stream_last_at)
            instant = float(count) / elapsed
            self._stream_cps = max(
                10.0, min(2000.0, self._stream_cps * 0.7 + instant * 0.3))
        self._stream_last_at = now

    def _flow_timing(self, count, profile, selected, slot):
        """Return (span, stagger, enter) for one character batch."""
        if count <= 0:
            return None
        spec = selected or self._resolved.spec
        enter, stagger = character_timing(
            profile, self._resolved.pace, spec.enter_ms, spec.stagger_ms)
        if slot == "append":
            self._observe_stream(count)
            pacing = plan_batch(
                count, enter, stagger, self._stream_cps,
                max_span_ms=spec.batch_span_ms,
                min_span_ms=spec.min_batch_span_ms)
        else:
            pacing = plan_bulk(
                count, enter, stagger, max_span_ms=spec.bulk_span_ms)
        return pacing.span_ms, pacing.stagger_ms, pacing.enter_ms

    def _char_timing(self, count, base_duration, profile, selected=None, slot="enter"):
        """Pace characters against the model's output rate.

        Entrances use a bounded bulk span so long responses still receive a
        short left-to-right motion. Appends follow observed output speed while
        preserving a visible sweep for large bursts.
        """
        del base_duration
        return self._flow_timing(count, profile, selected, slot)


    def _start(self, slot, target, key):
        entry = self._tokens.get(key)
        if entry is None:
            return
        self._clear_timer(entry)
        override = entry.override
        region = entry.region
        cells = entry.cells
        cells_all = entry.cells_all
        entry.override = None
        entry.region = None
        entry.cells = None
        entry.cells_all = None
        if not self._resolved.text_enabled:
            self.cancel(key)
            return
        try:
            prepared = self._prepare_start(
                slot, target, key, override, region)
            if self._tokens.get(key) is not entry:
                return
            if prepared is None:
                self.cancel(key)
                return
            spec, parent, region, pixmap, overlay_rect, overlay_region = prepared
            selected = get_motion_spec(override) if override else self._resolved.spec
            masked, previous_mask, effect = self._begin_target(
                slot, target, region)
            # Record ownership before any subsequent setup can fail.
            entry.masked = masked
            entry.previous_mask = previous_mask
            entry.mask_region = QRegion(region) if masked else None
            entry.effect = effect
            overlay, duration, timing, start_offset = self._build_overlay(
                spec, parent, pixmap, overlay_rect, overlay_region,
                key, slot, cells, target, selected=selected)
            if self._tokens.get(key) is not entry:
                overlay.hide()
                overlay.deleteLater()
                return
            entry.overlay = overlay
            now_ms = time.monotonic() * 1000.0
            animation = QVariantAnimation(self)
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            animation.setDuration(int(duration))
            animation.setEasingCurve(QEasingCurve.Type.Linear)
            entry.mode = RevealMode.ACTIVE
            entry.slot = slot
            entry.kind = spec.kind
            entry.spec = selected
            entry.target = target
            entry.masked = masked
            entry.previous_mask = previous_mask
            entry.animation = animation
            entry.overlay = overlay
            entry.effect = effect
            entry.char_mode = timing is not None
            entry.started_ms = now_ms
            entry.total_ms = float(duration)
            entry.size = target.size()
            entry.origin = target.mapTo(parent, QPoint(0, 0))
            entry.cell_offset = 0
            if slot == "append" and region is not None and cells:
                entry.capture_rect = QRect(region.boundingRect())
                full = [QRectF(cell) for cell in (cells_all or ())]
                entry.cells_target = full or [QRectF(cell) for cell in cells]
                if full:
                    entry.cell_offset = self._cell_offset(full, cells[0])
            else:
                entry.capture_rect = None
                entry.cells_target = None
            animation.valueChanged.connect(
                lambda value, entry=entry, offset=start_offset, easing=spec.easing:
                self._advance(entry, offset, float(value) if entry.char_mode
                              else easing_value(easing, float(value))))
            animation.finished.connect(
                lambda entry=entry, key=key: self._finish(key, entry))
            target.installEventFilter(self)
            animation.start()
        except (RuntimeError, AttributeError, TypeError):
            if self._tokens.get(key) is entry:
                self.cancel(key)

    def eventFilter(self, watched, event):
        # Snapshot geometry and masks are valid only for the captured layout.
        # Restoring the live widget is safe during scrolling, reflow or removal.
        kind = event.type()
        if kind not in (
            QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Hide,
            QEvent.Type.ParentChange, QEvent.Type.Destroy,
        ):
            return super().eventFilter(watched, event)
        for key, entry in tuple(self._tokens.items()):
            if entry.target is not watched:
                continue
            if (entry.mode is RevealMode.PENDING
                    and kind in (QEvent.Type.Resize, QEvent.Type.Move)):
                # Initial layout is expected before the deferred capture.
                continue
            if kind in (QEvent.Type.Resize, QEvent.Type.Move) \
                    and entry.slot == "append":
                # A streaming response grows and shrinks through transient
                # document heights as it wraps, and its viewport can move while
                # the surrounding layout settles. Neither reflows the captured
                # width, so the linear reveal keeps going; a width change still
                # cancels.
                current = watched.size()
                previous = entry.size
                if previous is None or current.width() == previous.width():
                    parent = watched.parentWidget()
                    if (kind is QEvent.Type.Move and entry.overlay is not None
                            and parent is not None):
                        origin = watched.mapTo(parent, QPoint(0, 0))
                        old = entry.origin or origin
                        entry.overlay.shift_origin(
                            origin.x() - old.x(), origin.y() - old.y())
                        entry.origin = origin
                    entry.size = current
                    if entry.masked and entry.mask_region is not None:
                        self._apply_target_mask(watched, entry.mask_region, entry.previous_mask)
                    continue
            if (kind is QEvent.Type.Move and entry.overlay is not None
                    and entry.slot != "append"):
                # Finalization inserts action bars and summaries around the
                # card; a pure move does not invalidate the captured pixels.
                parent = watched.parentWidget()
                if parent is not None:
                    origin = watched.mapTo(parent, QPoint(0, 0))
                    old = entry.origin or origin
                    entry.overlay.shift_origin(
                        origin.x() - old.x(), origin.y() - old.y())
                    entry.origin = origin
                    entry.size = watched.size()
                    continue
            self.cancel(key)
        return super().eventFilter(watched, event)

    def _spec_for(self, slot, override=None):
        spec = get_motion_spec(override) if override else self._resolved.spec
        if slot == "append":
            if self._resolved.stream == "soft":
                # Streaming stays quiet even when the arrival flow is loud.
                return RevealSpec(kind="fade", duration_ms=110)
            return spec.append
        if slot == "settle":
            return spec.settle
        if slot == "attention":
            return RevealSpec(
                kind="pop",
                duration_ms=min(140, max(60, spec.enter.duration_ms)),
                distance_px=0,
            )
        return spec.enter

    def _highlight_for(self, key, slot):
        del key, slot
        highlight = self._resolved.highlight
        if highlight == "none" or self._resolved.highlight_strength <= 0.0:
            return "none"
        return highlight

    def _duration(self, spec, profile=None) -> int:
        if profile is None:
            profile = intensity_profile(
                spec.kind, self._resolved.intensity,
                extreme=self._resolved.intensity_level in ("max", "insane"))
        return max(40, int(
            spec.duration_ms * profile.duration_scale * self._resolved.pace))


    @staticmethod
    def _advance(entry: _RevealToken, start: QPoint, value: float):
        overlay = entry.overlay
        if overlay is None:
            return
        try:
            if entry.char_mode:
                elapsed = time.monotonic() * 1000.0 - entry.started_ms
                overlay.set_elapsed(elapsed)
                return
            overlay.set_phase(entry.kind, value)
            if start.x() or start.y():
                overlay.set_offset(QPoint(
                    int(start.x() * (1.0 - value)),
                    int(start.y() * (1.0 - value))))
        except RuntimeError:
            pass

    def _finish(self, key, entry: _RevealToken):
        if self._tokens.get(key) is not entry:
            return
        if not entry.loop or not self._resolved.text_enabled:
            self._handoff(key, entry)
            return
        self._cleanup(entry)
        entry.mode = RevealMode.LOOP_WAIT
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self._restart_loop(key))
        entry.timer = timer
        timer.start(_PREVIEW_REPEAT_GAP_MS)

    def _restart_loop(self, key):
        entry = self._tokens.get(key)
        if entry is None:
            return
        self._clear_timer(entry)
        if not entry.loop or not self._resolved.text_enabled:
            self._tokens.pop(key, None)
            return
        target = entry.target
        if target is None:
            self._tokens.pop(key, None)
            return
        try:
            if not target.isVisible():
                self._tokens.pop(key, None)
                return
        except RuntimeError:
            self._tokens.pop(key, None)
            return
        if entry.loop_spec:
            entry.override = str(entry.loop_spec)
        entry.mode = RevealMode.PENDING
        self._start("enter", target, key)

    def cancel(self, token=None):
        if token is None:
            for fade_key in list(self._fading):
                self._cancel_fade(fade_key)
            keys = list(self._tokens)
        else:
            self._cancel_fade(token)
            keys = [token]
        for key in keys:
            entry = self._tokens.pop(key, None)
            if entry is not None:
                self._cleanup(entry)
        if token is None:
            for transition_key in list(self._transitions):
                self._cancel_transition(transition_key)
        else:
            self._cancel_transition(("transition", token))

    def _cleanup(self, entry: _RevealToken):
        self._clear_timer(entry)
        target = entry.target
        if target is not None:
            try:
                target.removeEventFilter(self)
            except RuntimeError:
                pass
        animation = entry.animation
        entry.animation = None
        if animation is not None:
            try:
                animation.stop()
                animation.deleteLater()
            except RuntimeError:
                pass
        overlay = entry.overlay
        entry.overlay = None
        if overlay is not None:
            try:
                overlay.hide()
                overlay.deleteLater()
            except RuntimeError:
                pass
        self._restore_target(entry)
        entry.mask_region = None
        entry.char_mode = False
        entry.spec = None
        entry.capture_rect = None
        entry.cells_target = None
        entry.cells_all = None
        entry.cell_offset = 0
        entry.mode = RevealMode.IDLE


class NullMotionDirector:
    """No-op director for headless tests and SKYNET_MOTION=off."""

    def __init__(self, *_args, **_kwargs):
        self._resolved = ResolvedMotion(
            spec=get_motion_spec(DEFAULT_MOTION_ID),
            text_enabled=False,
            interface_enabled=False,
        )

    @property
    def resolved(self):
        return self._resolved

    def refresh(self):
        return None

    def apply_policy(self, _resolved):
        return None

    def is_busy(self, _token=None):
        return False

    def mount(self, _target, token=None, *, region=None, cells=None):
        return None

    def append(self, _target, token=None, *, region=None, cells=None,
               all_cells=None):
        return None

    def settle(self, _target=None, token=None):
        return None

    def attention(self, _target, token=None):
        return None

    def release(self, token=None):
        return None

    def cancel_reveals(self, prefix=None):
        return None

    def release_prefix(self, _prefix):
        return None

    def animate_value(self, _key, _start, end, apply, *, duration=110, on_finished=None):
        apply(end)
        if on_finished is not None:
            try:
                on_finished()
            except RuntimeError:
                pass

    def preview(self, _target, token="preview", spec_id=None, *, loop=False,
                region=None, cells=None):
        return None

    def cancel(self, token=None):
        return None

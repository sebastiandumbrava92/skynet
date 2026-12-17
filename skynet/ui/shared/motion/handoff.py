"""Crossfade handoff from a completed snapshot to the live widget."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from PySide6.QtCore import QEasingCurve, QObject, QVariantAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect

from .overlay import SnapshotOverlay
from .token import RevealMode

if TYPE_CHECKING:
    from .runtime import _RevealToken

_HANDOFF_FADE_MS = 90


class HandoffFadeMixin:
    """Fade completed snapshots without holding their reveal tokens."""

    _tokens: dict[object, _RevealToken]
    _fading: dict[object, tuple[object, SnapshotOverlay, QVariantAnimation]]

    if TYPE_CHECKING:
        def _clear_timer(self, entry: _RevealToken) -> None: ...
        def _restore_target(self, entry: _RevealToken) -> None: ...

    def _init_handoff_fades(self):
        self._fading: dict[
            object, tuple[object, SnapshotOverlay, QVariantAnimation]] = {}

    def _handoff(self, key, entry: _RevealToken):
        """Restore live text atomically; fade other completed snapshots away.

        The source is restored immediately so the reader can interact at once.
        Character snapshots already match the final text. Painting both at
        once doubles antialiased glyph edges and causes a brightness flash.
        """
        if self._tokens.get(key) is not entry:
            return
        character_reveal = entry.char_mode
        if entry.overlay is not None:
            try:
                if entry.char_mode:
                    entry.overlay.set_elapsed(entry.total_ms)
                else:
                    entry.overlay.set_phase(entry.kind, 1.0)
            except RuntimeError:
                pass
        self._clear_timer(entry)
        target = entry.target
        if target is not None:
            try:
                target.removeEventFilter(cast("QObject", self))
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
        self._restore_target(entry)
        entry.mode = RevealMode.IDLE
        entry.char_mode = False
        entry.capture_rect = None
        entry.cells_target = None
        entry.cells_all = None
        entry.cell_offset = 0
        self._tokens.pop(key, None)
        if overlay is None or target is None or character_reveal:
            if overlay is not None:
                try:
                    overlay.hide()
                    overlay.deleteLater()
                except RuntimeError:
                    pass
            return
        self._fade_overlay(key, target, overlay)

    def _fade_overlay(self, key, target, overlay: SnapshotOverlay):
        self._cancel_fade(key)
        effect = QGraphicsOpacityEffect(overlay)
        effect.setOpacity(1.0)
        overlay.setGraphicsEffect(effect)
        animation = QVariantAnimation(cast("QObject", self))
        animation.setStartValue(1.0)
        animation.setEndValue(0.0)
        animation.setDuration(_HANDOFF_FADE_MS)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.valueChanged.connect(
            lambda value, effect=effect: self._set_fade_opacity(effect, value))
        animation.finished.connect(
            lambda: self._finish_fade(key, overlay))
        self._fading[key] = (target, overlay, animation)
        animation.start()

    @staticmethod
    def _set_fade_opacity(effect, value):
        try:
            effect.setOpacity(max(0.0, min(1.0, float(value))))
        except RuntimeError:
            pass

    def _finish_fade(self, key, overlay: SnapshotOverlay):
        record = self._fading.get(key)
        if record is None or record[1] is not overlay:
            return
        self._fading.pop(key, None)
        try:
            overlay.setGraphicsEffect(None)  # type: ignore[arg-type]
            overlay.hide()
            overlay.deleteLater()
        except RuntimeError:
            pass

    def _cancel_fade(self, key):
        record = self._fading.pop(key, None)
        if record is None:
            return
        _, overlay, animation = record
        try:
            animation.stop()
            animation.deleteLater()
        except RuntimeError:
            pass
        try:
            overlay.setGraphicsEffect(None)  # type: ignore[arg-type]
            overlay.hide()
            overlay.deleteLater()
        except RuntimeError:
            pass

    def _clear_fades_for_target(self, target):
        for key, (fade_target, _overlay, _animation) in tuple(
                self._fading.items()):
            if fade_target is target:
                self._cancel_fade(key)

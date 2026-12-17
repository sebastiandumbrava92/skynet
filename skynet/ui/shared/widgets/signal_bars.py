"""Voice-reactive signal bars shown in the composer while dictating."""

from __future__ import annotations

import math
from collections import deque

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from skynet.ui.shared.theme import color
from skynet.ui.shared.widgets.dictate_button import (
    DICTATE_STATE_IDLE,
    DICTATE_STATE_LISTENING,
    DICTATE_STATE_STARTING,
    DICTATE_STATES,
)

# Seventeen bars with a center-weighted envelope. At full density the rack is
# 115px wide (3px bars, 4px gaps), close to the footprint of a labelled meter.
SIGNAL_BAR_COUNT = 17
SIGNAL_BAR_SHAPE = (
    0.34, 0.46, 0.55, 0.63, 0.70, 0.79, 0.86, 0.93, 1.00,
    0.93, 0.86, 0.79, 0.70, 0.63, 0.55, 0.46, 0.34,
)

# (bar width, gap, height reduction) presets used when the control row is
# narrow: full 115px, compact 91px, tight 66px.
_DENSITIES = (
    (3.0, 4.0, 0),
    (2.5, 3.0, 2),
    (2.0, 2.0, 4),
)

_ACTIVE_STATES = (DICTATE_STATE_STARTING, DICTATE_STATE_LISTENING)
# Waterfall memory: each bar samples the voice envelope from earlier in time,
# with the delay growing with distance from the centre bar. A pulse therefore
# appears in the middle and propagates out to both edges like a signal waterfall.
_WAVE_MAX_DELAY_SECONDS = 0.24
_WAVE_HISTORY_SECONDS = 1.2
_WAVE_FLOOR = 0.07
# Microphone RMS levels for ordinary speech sit well below full scale, so map
# amplitude through a decibel curve instead of a linear gain. The floor removes
# residual room hiss; the top end reaches full bars around -20 dBFS RMS.
_DISPLAY_FLOOR = 0.002
_DISPLAY_BOTTOM_DB = -56.0
_DISPLAY_RANGE_DB = 36.0


def _display_drive(level: float) -> float:
    """Map a raw peak envelope onto a responsive 0..1 bar-drive value."""
    amplitude = max(0.0, float(level) - _DISPLAY_FLOOR)
    if amplitude <= 0.0:
        return 0.0
    decibels = 20.0 * math.log10(max(amplitude, 1e-5))
    return max(0.0, min(1.0, (decibels - _DISPLAY_BOTTOM_DB) / _DISPLAY_RANGE_DB))


class SignalBars(QWidget):
    """A mouse-transparent signal meter driven by ``SpeechController``.

    ``set_level`` stores the microphone target and ``set_state`` follows the
    dictation state machine. A short timer smooths the level and opacity toward
    their targets and stops once the meter has faded to rest. When interface
    motion is disabled, the meter still paints a static level while listening
    but never starts its timer.
    """

    _INTERVAL_MS = 33
    BAR_COUNT = SIGNAL_BAR_COUNT
    SHAPE = SIGNAL_BAR_SHAPE

    def __init__(self, parent=None, *, motion=None, bar_height=22):
        super().__init__(parent)
        self._motion = motion
        self._base_height = max(14, int(bar_height))
        self._density = 0
        self._bar_width = 3.0
        self._gap = 4.0
        self._rack_width = 0.0
        self._area_available = True
        self._state = DICTATE_STATE_IDLE
        self._target_level = 0.0
        self._level = 0.0
        self._opacity = 0.0
        self._phase = 0.0
        self._spectrum: tuple[float, ...] = ()
        self._history: deque[tuple[float, float, tuple[float, ...]]] = deque()
        self._timer = QTimer(self)
        self._timer.setInterval(self._INTERVAL_MS)
        self._timer.timeout.connect(self._advance)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("Microphone input level")
        self._apply_metrics()
        self.hide()

    @property
    def state(self) -> str:
        return self._state

    @property
    def level(self) -> float:
        return self._level

    @property
    def opacity(self) -> float:
        return self._opacity

    @property
    def density(self) -> int:
        return self._density

    def set_preferred_height(self, height) -> None:
        """Use the bar height for the active presentation style (22 or 20px)."""
        height = max(14, int(height))
        if height != self._base_height:
            self._base_height = height
            self._apply_metrics()

    def fit_width(self, available) -> bool:
        """Pick a density that fits ``available`` px between the row controls.

        Returns whether any rack fits. ``ComposerShell`` calls this before it
        centres the overlay in the bottom control row.
        """
        available = max(0, int(available))
        if available >= self._rack_width_for(0):
            self._density = 0
        elif available >= self._rack_width_for(1):
            self._density = 1
        else:
            self._density = 2
        self._area_available = available >= self._rack_width_for(2)
        self._apply_metrics()
        return self._area_available

    def set_level(self, level) -> None:
        try:
            value = float(level)
        except (TypeError, ValueError):
            return
        self._target_level = max(0.0, min(1.0, value))
        if self._state != DICTATE_STATE_LISTENING:
            return
        if not self._motion_enabled():
            self._settle_static()
            return
        if self.isHidden():
            self.show()
            self.raise_()
        self._sync_timer()

    def set_spectrum(self, bands) -> None:
        """Store normalized voice-band strengths for the waterfall detail."""
        if not bands:
            self._spectrum = ()
            self.update()
            return
        try:
            values = tuple(
                max(0.0, min(1.0, float(band))) for band in list(bands)[:16])
        except (TypeError, ValueError):
            self._spectrum = ()
            self.update()
            return
        self._spectrum = values
        self.update()

    def set_state(self, state) -> None:
        normalized = str(state or DICTATE_STATE_IDLE)
        if normalized not in DICTATE_STATES:
            normalized = DICTATE_STATE_IDLE
        if normalized == self._state:
            return
        previous = self._state
        self._state = normalized
        if normalized in _ACTIVE_STATES and previous not in _ACTIVE_STATES:
            self._history.clear()
            self._spectrum = ()
        if not self._motion_enabled():
            self._settle_static()
            return
        if normalized in _ACTIVE_STATES:
            if normalized != DICTATE_STATE_LISTENING:
                self._target_level = 0.0
            self.show()
            self.raise_()
        else:
            self._target_level = 0.0
        self._sync_timer()
        self.update()

    def refresh_theme(self) -> None:
        """Repaint with the active theme accent (also used when paused)."""
        self.update()

    def _motion_enabled(self) -> bool:
        if self._motion is not None:
            resolved = getattr(self._motion, "resolved", None)
            return bool(getattr(resolved, "interface_enabled", True))
        app = QApplication.instance()
        if app is None:
            return True
        return not bool(app.property("skynet_reduced_motion"))

    def _rack_width_for(self, density) -> int:
        width, gap, _shrink = _DENSITIES[max(0, min(density, 2))]
        return math.ceil(self.BAR_COUNT * width + (self.BAR_COUNT - 1) * gap)

    def _apply_metrics(self) -> None:
        width, gap, shrink = _DENSITIES[self._density]
        self._bar_width = width
        self._gap = gap
        self._rack_width = self.BAR_COUNT * width + (self.BAR_COUNT - 1) * gap
        size = (max(1, math.ceil(self._rack_width)), max(12, self._base_height - shrink))
        if self.width() != size[0] or self.height() != size[1]:
            self.setFixedSize(*size)
        self.update()

    def _sync_timer(self) -> None:
        fading = self._opacity > 0.01 or self._level > 0.005
        should_run = (
            self.isVisible()
            and self._motion_enabled()
            and (self._state in _ACTIVE_STATES or fading)
        )
        if should_run:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def _settle_static(self) -> None:
        """Show a still meter while listening when motion is disabled."""
        self._timer.stop()
        if self._state == DICTATE_STATE_LISTENING:
            self._level = self._target_level
            self._opacity = 1.0
            self.show()
            self.raise_()
        else:
            self._target_level = 0.0
            self._level = 0.0
            self._opacity = 0.0
            self._spectrum = ()
            self.hide()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _advance(self, dt=None) -> None:
        if not self._motion_enabled():
            self._timer.stop()
            self._settle_static()
            return
        if not self.isVisible():
            self._timer.stop()
            return
        delta = self._INTERVAL_MS / 1000.0 if dt is None else max(0.0, float(dt))
        self._phase += delta

        goal = self._target_level if self._state == DICTATE_STATE_LISTENING else 0.0
        speed = 34.0 if goal > self._level else 24.0
        self._level += (goal - self._level) * min(1.0, delta * speed)
        if self._level < 0.002:
            self._level = 0.0
        self._record_wave_sample()

        if self._state == DICTATE_STATE_LISTENING:
            target_opacity = 1.0
        elif self._state == DICTATE_STATE_STARTING:
            target_opacity = 0.55
        else:
            target_opacity = 0.0
        fade_speed = 15.0 if target_opacity > self._opacity else 9.0
        self._opacity += (target_opacity - self._opacity) * min(1.0, delta * fade_speed)

        if target_opacity <= 0.0 and self._opacity < 0.01:
            self._opacity = 0.0
            self._level = 0.0
            self._target_level = 0.0
            self._spectrum = ()
            self._history.clear()
            self.update()
            self._timer.stop()
            self.hide()
            return
        self.update()

    def _record_wave_sample(self) -> None:
        if self._state == DICTATE_STATE_STARTING:
            drive = 0.13 + 0.07 * (
                0.5 + 0.5 * math.sin(self._phase * 5.2))
        elif self._state == DICTATE_STATE_LISTENING:
            drive = _display_drive(self._level)
        else:
            drive = 0.0
        bands = (
            self._spectrum
            if self._state == DICTATE_STATE_LISTENING and drive > 0.0
            else ())
        self._history.append((self._phase, max(0.0, drive), bands))
        cutoff = self._phase - _WAVE_HISTORY_SECONDS
        while self._history and self._history[0][0] < cutoff:
            self._history.popleft()

    @staticmethod
    def _interpolate_bands(older, newer, fraction):
        if not older and not newer:
            return ()
        if not older:
            return newer
        if not newer:
            return older
        if len(older) != len(newer):
            return newer if fraction >= 0.5 else older
        return tuple(
            older[index] + (newer[index] - older[index]) * fraction
            for index in range(len(older)))

    def _history_frame(self, moment: float):
        history = self._history
        if not history or moment < history[0][0]:
            return 0.0, ()
        latest_time, latest_value, latest_bands = history[-1]
        if moment >= latest_time:
            return latest_value, latest_bands
        newer_time, newer_value, newer_bands = (
            latest_time, latest_value, latest_bands)
        for sample_time, value, bands in reversed(history):
            if sample_time <= moment:
                span = newer_time - sample_time
                if span <= 1e-9:
                    return value, bands
                fraction = (moment - sample_time) / span
                scalar = value + (newer_value - value) * fraction
                return scalar, self._interpolate_bands(
                    bands, newer_bands, fraction)
            newer_time, newer_value, newer_bands = sample_time, value, bands
        return 0.0, ()

    def _history_sample(self, moment: float) -> float:
        return self._history_frame(moment)[0]

    @staticmethod
    def _spectral_gain(bands, distance: float) -> float:
        if not bands:
            return 1.0
        position = max(0.0, min(1.0, distance)) * (len(bands) - 1)
        lower = int(position)
        upper = min(lower + 1, len(bands) - 1)
        fraction = position - lower
        strength = (
            bands[lower] * (1.0 - fraction) + bands[upper] * fraction)
        strength = max(0.0, min(1.0, float(strength)))
        return 0.68 + 0.32 * strength

    def _static_scales(self, drive: float):
        if drive <= 0.0:
            return [_WAVE_FLOOR] * self.BAR_COUNT
        center = self.BAR_COUNT // 2
        scales = []
        for index, shape in enumerate(self.SHAPE):
            distance = abs(index - center) / float(center)
            gain = self._spectral_gain(self._spectrum, distance)
            amplitude = min(1.0, drive * 0.92 * gain)
            scales.append(_WAVE_FLOOR + shape * amplitude * 0.93)
        return scales

    def _bar_scales(self):
        if not self._motion_enabled():
            drive = (
                _display_drive(self._level)
                if self._state in _ACTIVE_STATES else 0.0)
            return self._static_scales(drive)
        if self._state not in _ACTIVE_STATES and not self._history:
            return [_WAVE_FLOOR] * self.BAR_COUNT
        center = self.BAR_COUNT // 2
        scales = []
        for index, shape in enumerate(self.SHAPE):
            offset = abs(index - center)
            distance = offset / float(center)
            delay = distance * _WAVE_MAX_DELAY_SECONDS
            sampled, bands = self._history_frame(self._phase - delay)
            gain = self._spectral_gain(bands, distance)
            # Fade each older sample toward the edges, like a centred pulse
            # travelling outward, so the newest voice energy stays readable
            # in the middle instead of lighting the whole rack equally.
            radial = 1.0 - offset / float(center + 1)
            amplitude = min(1.0, sampled * gain * radial)
            scales.append(_WAVE_FLOOR + shape * amplitude * 0.93)
        return scales

    def paintEvent(self, event):
        if not self._area_available or self._opacity <= 0.005:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        accent = QColor(color("accent"))
        gradient = QLinearGradient(0.0, float(self.height()), 0.0, 0.0)
        bottom = QColor(accent)
        bottom.setAlphaF(0.62)
        gradient.setColorAt(0.0, bottom)
        gradient.setColorAt(1.0, accent)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        left = (self.width() - self._rack_width) / 2.0
        center_y = self.height() / 2.0
        radius = self._bar_width / 2.0
        for index, scale in enumerate(self._bar_scales()):
            height = max(2.0, self.height() * scale)
            x = left + index * (self._bar_width + self._gap)
            rect = QRectF(
                x, center_y - height / 2.0, self._bar_width, height)
            opacity = self._opacity * (0.55 + 0.45 * self.SHAPE[index])
            painter.setOpacity(max(0.0, min(1.0, opacity)))
            painter.drawRoundedRect(rect, radius, radius)
        painter.end()

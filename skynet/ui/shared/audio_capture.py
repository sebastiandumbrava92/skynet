"""Lazy QtMultimedia microphone capture for composer dictation."""

from __future__ import annotations

import array
import logging
import math
import sys
import time
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from skynet.domain.speech import (
    CHANNELS,
    CHUNK_SECONDS,
    MIN_EMIT_SECONDS,
    SAMPLE_RATE,
    SAMPLE_WIDTH,
    SILENCE_PEAK,
    log_speech_event,
    pcm_to_wav,
)
from skynet.ui.shared.audio_pcm import (
    PcmNormalizer,
    convert_pcm,
    convertible_format,
    device_buffer_bytes,
    error_name,
    error_value,
    pcm_peak,
)

log = logging.getLogger(__name__)

# Envelope followers for the live level meter. Attack catches syllables right
# away; release bridges short consonant gaps so the meter does not collapse
# between words while the visual history carries the rest of the utterance.
_LEVEL_ATTACK_SECONDS = 0.012
_LEVEL_RELEASE_SECONDS = 0.15
_METER_FRAME_SECONDS = 0.02

# Meter voice detection. A short opening window learns the room's ambient RMS,
# then a high-passed RMS signal is compared with an adaptive noise floor so
# steady hiss, fans, and rumble stay flat while speech opens the gate. The
# noise floor is frozen while the gate is open, so sustained speech cannot
# raise the floor until it gates itself out.
_HIGHPASS_HZ = 80.0
_NOISE_CALIBRATION_SECONDS = 0.08
_CALIBRATION_DISPLAY_FLOOR = 0.2
_NOISE_FLOOR_MIN = 0.0015
_NOISE_FLOOR_MAX_CALIBRATION = 0.05
_NOISE_FLOOR_MAX = 0.25
_NOISE_FALL_SECONDS = 0.14
_NOISE_RISE_SECONDS = 2.0
_DETECT_ATTACK_SECONDS = 0.04
_DETECT_RELEASE_SECONDS = 0.12
_SPEECH_OPEN_DB = 4.5
_SPEECH_CLOSE_DB = 2.0
_SPEECH_HOLD_SECONDS = 0.30
_BAND_SPEECH_OPEN_DB = 8.0
_BAND_SPEECH_CLOSE_DB = 4.0
_NOISE_SUBTRACT = 1.1

# Low-gain or distant microphones can sit only a few dB above room noise.
# Normalize the cleaned speech envelope against a slowly adapting speech
# ceiling so ordinary speech reaches the upper display range on any mic while
# quiet ambient noise still maps to zero.
_SPEECH_LEVEL_TARGET = 0.105
_SPEECH_CEILING_MIN = 0.0025
_SPEECH_CEILING_FLOOR_RATIO = 0.7
_SPEECH_CEILING_ATTACK_SECONDS = 0.025
_SPEECH_CEILING_RELEASE_SECONDS = 0.45

# Six voice bands split by a bank of one-pole low-pass crossovers. Each band
# gets its own adaptive noise floor and speech ceiling so the waterfall can
# reflect timbre and formants instead of only overall loudness.
_METER_BAND_COUNT = 6
_BAND_CUTOFFS_HZ = (250.0, 600.0, 1300.0, 2600.0, 5200.0)
_BAND_NOISE_FLOOR_MIN = 0.00025
_BAND_NOISE_FLOOR_MAX = 0.15
_BAND_NOISE_FALL_SECONDS = 0.18
_BAND_NOISE_SUBTRACT = 1.05
_BAND_CEILING_MIN = 0.0006
_BAND_CEILING_FLOOR_RATIO = 0.65
_BAND_CEILING_GLOBAL_RATIO = 0.10
_BAND_CEILING_ATTACK_SECONDS = 0.04
_BAND_CEILING_RELEASE_SECONDS = 1.8


class AudioCapture(QObject):
    """Capture mono PCM, emit cumulative WAV snapshots, and follow input level.

    ``level_changed`` carries a smoothed live envelope for meters while
    ``peak_level`` keeps the session peak used for silence and clipping checks.
    QtMultimedia is imported inside :meth:`start`, so constructing this class
    (or leaving dictation disabled) does not load the multimedia plugin or ask
    for an audio device.
    """

    chunk_ready = Signal(object)
    pcm_ready = Signal(object)
    failed = Signal(str)
    started = Signal()
    stopped = Signal()
    level_changed = Signal(float)
    spectrum_changed = Signal(object)
    speech_state_changed = Signal(bool)

    def __init__(
        self,
        parent=None,
        *,
        chunk_ms: int | None = None,
        preferred_device_id: str = "",
    ):
        super().__init__(parent)
        if chunk_ms is None:
            chunk_ms = round(CHUNK_SECONDS * 1000)
        self.chunk_ms = max(250, int(chunk_ms))
        self.idle_chunk_ms = max(self.chunk_ms, self.chunk_ms * 2)
        self.preferred_device_id = str(preferred_device_id or "")
        self._source: Any = None
        self._io: Any = None
        self._pcm = bytearray()
        self._last_emit_size = 0
        self._tail_peak = 0
        self._last_emitted_level: float | None = None
        self._last_emitted_spectrum: tuple[float, ...] | None = None
        self._normalizer = PcmNormalizer()
        self._timer = QTimer(self)
        self._timer.setInterval(self.idle_chunk_ms)
        self._timer.timeout.connect(self._emit_chunk)
        self._bootstrap_timer = QTimer(self)
        self._bootstrap_timer.setSingleShot(True)
        self._bootstrap_timer.timeout.connect(self._bootstrap_emit)
        self._stopping = False
        self._sample_rate = SAMPLE_RATE
        self._channels = CHANNELS
        self._sample_width = SAMPLE_WIDTH
        self._sample_format = None
        self._started_at = 0.0
        self._last_packet_at = 0.0
        self._gate_opened_at = 0.0
        self._device_description = ""
        self._last_error = ""
        self._peak = 0
        self._level = 0.0
        self._last_level_at = 0.0
        self._filter_x: list[float] = []
        self._filter_y: list[float] = []
        self._filter2_x: list[float] = []
        self._filter2_y: list[float] = []
        self._band_states: list[list[float]] = [
            [] for _ in range(_METER_BAND_COUNT - 1)]
        self._last_band_rms = (0.0,) * _METER_BAND_COUNT
        self._reset_noise_tracker()

    @property
    def active(self) -> bool:
        return self._source is not None and self._io is not None

    @property
    def duration(self) -> float:
        frame = max(1, CHANNELS * SAMPLE_WIDTH)
        return float(len(self._pcm)) / float(SAMPLE_RATE * frame)

    @property
    def captured_bytes(self) -> int:
        return len(self._pcm)

    @property
    def device_description(self) -> str:
        return self._device_description

    @property
    def format_summary(self) -> str:
        return f"{self._sample_rate} Hz · {self._channels} channel" + (
            "" if self._channels == 1 else "s") + " · 16-bit"

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def peak_level(self) -> float:
        return min(1.0, float(self._peak) / 32768.0)

    @property
    def level(self) -> float:
        """Smoothed live input level for meters; unlike peak_level it decays."""
        return max(0.0, min(1.0, float(self._level)))

    @property
    def spectrum(self) -> tuple[float, ...]:
        """Normalized per-band speech strengths for the live waterfall meter."""
        return self._band_display

    def start(self) -> bool:
        """Open the default microphone and begin buffering."""
        self._release()
        try:
            from PySide6.QtMultimedia import (
                QAudio,
                QAudioFormat,
                QAudioSource,
                QMediaDevices,
            )
        except ImportError:
            self.failed.emit("Audio capture is unavailable in this installation.")
            return False
        self._last_error = ""
        try:
            devices = self._input_devices(QMediaDevices, self.preferred_device_id)
        except Exception as exc:  # noqa: BLE001 - boundary: multimedia backend
            log.warning("Could not enumerate audio inputs: %s", exc)
            self._last_error = "The audio backend could not be queried."
            self.failed.emit(self._last_error)
            return False
        if not devices:
            self._last_error = "No microphone was found."
            self.failed.emit(self._last_error)
            return False

        any_format = False
        last_error = "The microphone could not be opened."
        for device in devices:
            audio_format = self._supported_format(device, QAudioFormat)
            if audio_format is None:
                continue
            any_format = True
            self._sample_rate = audio_format.sampleRate()
            self._channels = audio_format.channelCount()
            self._sample_width = SAMPLE_WIDTH
            self._sample_format = audio_format.sampleFormat()
            self._filter_x = []
            self._filter_y = []
            self._filter2_x = []
            self._filter2_y = []
            self._band_states = [
                [] for _ in range(_METER_BAND_COUNT - 1)]
            self._last_band_rms = (0.0,) * _METER_BAND_COUNT
            source = None
            try:
                source = QAudioSource(device, audio_format, self)
                source.setBufferSize(self._device_buffer_bytes(
                    self._sample_rate, audio_format.bytesPerFrame()))
                source.stateChanged.connect(self._state_changed)
                stream = source.start()
            except Exception as exc:  # noqa: BLE001 - boundary: device backend failure
                last_error = (
                    f"The microphone could not be opened ({type(exc).__name__}).")
                log.warning(
                    "Could not open audio input %r: %s",
                    device.description(), exc)
                if source is not None:
                    source.deleteLater()
                continue
            if stream is None or self._error_value(source.error()) != 0:
                error_name = self._error_name(QAudio, source.error())
                last_error = (
                    f"The microphone could not be opened ({error_name}).")
                log.warning(
                    "Audio input %r failed with %s",
                    device.description(), error_name)
                try:
                    source.stop()
                except Exception:  # noqa: BLE001,S110 - best-effort device cleanup
                    pass
                source.deleteLater()
                continue
            self._source = source
            self._io = stream
            self._device_description = str(device.description() or "Microphone")
            self._pcm.clear()
            self._last_emit_size = 0
            self._tail_peak = 0
            self._last_emitted_level = None
            self._last_emitted_spectrum = None
            self._reset_resample_state()
            self._peak = 0
            self._level = 0.0
            self._last_level_at = 0.0
            self._filter_x = []
            self._filter_y = []
            self._filter2_x = []
            self._filter2_y = []
            self._band_states = [
                [] for _ in range(_METER_BAND_COUNT - 1)]
            self._last_band_rms = (0.0,) * _METER_BAND_COUNT
            self._reset_noise_tracker()
            self._stopping = False
            self._started_at = time.monotonic()
            self._last_packet_at = 0.0
            self._gate_opened_at = 0.0
            stream.readyRead.connect(self._read_ready)
            self._timer.start(self.idle_chunk_ms)
            self.started.emit()
            return True
        if not any_format:
            self._last_error = "The microphone does not support 16-bit mono audio."
        else:
            self._last_error = (
                last_error + " Check the system input device and permissions.")
        self.failed.emit(self._last_error)
        return False

    @staticmethod
    def _device_buffer_bytes(sample_rate, bytes_per_frame) -> int:
        """Return a short (~200 ms) device buffer in bytes."""
        return device_buffer_bytes(sample_rate, bytes_per_frame)

    @staticmethod
    def _input_devices(QMediaDevices, preferred_id=""):
        default = QMediaDevices.defaultAudioInput()
        preferred = None
        devices = []
        for device in QMediaDevices.audioInputs():
            if device is None or device.isNull():
                continue
            key = _device_key(device)
            if preferred_id and key == preferred_id:
                preferred = device
                continue
            if any(_device_key(existing) == key for existing in devices):
                continue
            devices.append(device)
        ordered = []
        if preferred is not None:
            ordered.append(preferred)
        if default is not None and not default.isNull():
            default_key = _device_key(default)
            if all(_device_key(existing) != default_key for existing in ordered):
                ordered.append(default)
        for device in devices:
            if all(_device_key(existing) != _device_key(device) for existing in ordered):
                ordered.append(device)
        return ordered

    @staticmethod
    def _supported_format(device, QAudioFormat):
        audio_format = QAudioFormat()
        audio_format.setChannelCount(CHANNELS)
        audio_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        for rate in (SAMPLE_RATE, 48_000, 44_100, 32_000, 22_050, 8_000):
            audio_format.setSampleRate(rate)
            if device.isFormatSupported(audio_format):
                return audio_format
        preferred = device.preferredFormat()
        if (preferred is not None and preferred.isValid()
                and preferred.channelCount() > 0
                and preferred.sampleRate() > 0
                and AudioCapture._convertible_format(
                    preferred.sampleFormat(), QAudioFormat)):
            return preferred
        return None

    @staticmethod
    def _convertible_format(sample_format, QAudioFormat):
        return convertible_format(sample_format, QAudioFormat)

    def _convert_pcm(self, data: bytes) -> bytes:
        """Convert the device format to little-endian signed 16-bit PCM."""
        return convert_pcm(data, self._sample_format)

    @staticmethod
    def _error_value(error) -> int:
        return error_value(error)

    @classmethod
    def _error_name(cls, QAudio, error) -> str:
        return error_name(QAudio, error)

    def _reset_resample_state(self) -> None:
        self._normalizer.reset()

    def _normalize_pcm(self, data: bytes) -> bytes:
        """Downmix and resample device PCM to canonical mono 16 kHz PCM16."""
        return self._normalizer.normalize(
            data, sample_rate=self._sample_rate, channels=self._channels)

    def _handle_gate_transition(self, is_open: bool) -> None:
        if not self.active or self._stopping:
            return
        if is_open:
            self._gate_opened_at = time.monotonic()
            log_speech_event("gate_open", audio_seconds=self.duration)
            self._timer.stop()
            if not self._bootstrap_timer.isActive():
                self._bootstrap_timer.start(
                    max(1, round(MIN_EMIT_SECONDS * 1000)))
        else:
            log_speech_event(
                "gate_close",
                started_at=self._gate_opened_at or None,
                audio_seconds=self.duration,
            )
            self._bootstrap_timer.stop()
            self._timer.stop()
            self._emit_chunk()
            if self.active and not self._stopping:
                self._timer.start(self.idle_chunk_ms)
        self.speech_state_changed.emit(bool(is_open))

    def _bootstrap_emit(self) -> None:
        if not self.active or self._stopping:
            return
        self._emit_chunk()
        if self.active and self._gate_open and not self._stopping:
            self._timer.start(self.chunk_ms)

    def _emit_meter_signals(self) -> None:
        level = self.level
        spectrum = self.spectrum
        level_changed = (
            self._last_emitted_level is None
            or abs(level - self._last_emitted_level) >= 0.001
        )
        spectrum_changed = (
            self._last_emitted_spectrum is None
            or len(spectrum) != len(self._last_emitted_spectrum)
            or any(
                abs(current - previous) >= 0.01
                for current, previous in zip(
                    spectrum, self._last_emitted_spectrum, strict=False)
            )
        )
        if level_changed:
            self._last_emitted_level = level
            self.level_changed.emit(level)
        if spectrum_changed:
            self._last_emitted_spectrum = spectrum
            self.spectrum_changed.emit(spectrum)

    def _read_ready(self) -> None:
        if self._io is None:
            return
        try:
            data = self._io.readAll()
        except RuntimeError:
            return
        if not data:
            return
        now = time.monotonic()
        gap_ms = (
            max(0.0, (now - self._last_packet_at) * 1000.0)
            if self._last_packet_at else 0.0
        )
        self._last_packet_at = now
        converted = self._convert_pcm(bytes(data))
        normalized = self._normalize_pcm(converted)
        was_open = self._gate_open
        peak = self._process_meter(normalized)
        log_speech_event(
            "audio_packet",
            packet_ms=gap_ms,
            audio_seconds=len(normalized) / float(
                SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH),
            device_rate=self._sample_rate,
            channels=self._channels,
        )
        if normalized:
            self._pcm.extend(normalized)
            self.pcm_ready.emit(bytes(normalized))
        self._peak = max(self._peak, peak)
        self._tail_peak = max(self._tail_peak, peak)
        self._emit_meter_signals()
        if self._gate_open != was_open:
            self._handle_gate_transition(self._gate_open)

    def _reset_noise_tracker(self) -> None:
        self._calibrating = True
        self._calibration_elapsed = 0.0
        self._calibration_sum = 0.0
        self._calibration_count = 0
        self._noise_floor = _NOISE_FLOOR_MIN
        self._speech_ceiling = 0.0
        self._gate_open = False
        self._gate_hold = 0.0
        self._detect_rms = 0.0
        self._detect_band_rms = [0.0] * _METER_BAND_COUNT
        self._band_calibration_sum = [
            0.0] * _METER_BAND_COUNT
        self._band_calibration_count = [
            0] * _METER_BAND_COUNT
        self._band_noise_floors = [
            _BAND_NOISE_FLOOR_MIN] * _METER_BAND_COUNT
        self._band_ceilings = [0.0] * _METER_BAND_COUNT
        self._band_display = (0.0,) * _METER_BAND_COUNT

    def _finish_calibration(self, baseline: float | None = None) -> None:
        if baseline is None:
            baseline = (
                self._calibration_sum / self._calibration_count
                if self._calibration_count else _NOISE_FLOOR_MIN)
        self._calibrating = False
        self._noise_floor = max(
            _NOISE_FLOOR_MIN,
            min(_NOISE_FLOOR_MAX_CALIBRATION, baseline),
        )
        self._detect_rms = self._noise_floor
        for band_index in range(_METER_BAND_COUNT):
            count = self._band_calibration_count[band_index]
            band_baseline = (
                self._band_calibration_sum[band_index] / count
                if count else self._noise_floor * 0.15)
            self._band_noise_floors[band_index] = max(
                _BAND_NOISE_FLOOR_MIN,
                min(_BAND_NOISE_FLOOR_MAX, band_baseline),
            )
            self._detect_band_rms[band_index] = (
                self._band_noise_floors[band_index])
            self._band_ceilings[band_index] = max(
                _BAND_CEILING_MIN,
                self._band_noise_floors[band_index]
                * _BAND_CEILING_FLOOR_RATIO,
            )

    def _process_meter(self, data: bytes) -> int:
        """Feed PCM to the meter in fixed 20ms frames and return packet peak.

        QAudioSource may deliver any amount of audio per ``readyRead`` (from a
        few milliseconds to a full buffer), so measuring the whole chunk at
        once makes sensitivity depend on the backend's callback size. Fixed
        frames keep the envelope, calibration, and adaptive floor time-based
        and responsive regardless of how the device packets the audio.
        """
        # ``_read_ready`` always feeds canonical mono 16 kHz PCM16 so high-rate
        # or multi-channel devices do not multiply pure-Python meter work.
        channels = CHANNELS
        sample_bytes = SAMPLE_WIDTH
        bytes_per_frame = sample_bytes * channels
        if len(data) < bytes_per_frame:
            return 0
        frame_samples = max(
            1, round(SAMPLE_RATE * _METER_FRAME_SECONDS))
        frame_bytes = frame_samples * bytes_per_frame
        total_samples = max(1, len(data) // bytes_per_frame)
        audio_duration = float(total_samples) / float(SAMPLE_RATE)
        now = time.monotonic()
        wall_elapsed = (
            0.0 if not self._last_level_at
            else max(0.0, now - self._last_level_at)
        )
        self._last_level_at = now
        total_elapsed = max(
            audio_duration, max(0.0, min(0.25, wall_elapsed)))
        peak = 0
        for start in range(0, len(data), frame_bytes):
            frame = data[start:start + frame_bytes]
            if len(frame) < bytes_per_frame:
                break
            frame_sample_count = len(frame) // bytes_per_frame
            frame_peak, rms = self._pcm_voice_energy(frame)
            peak = max(peak, frame_peak)
            fraction = float(frame_sample_count) / float(total_samples)
            self._update_meter(rms, elapsed=total_elapsed * fraction)
        return peak

    def _update_meter(
        self, rms: float, *, elapsed: float | None = None,
    ) -> None:
        """Convert one frame's voice-band RMS into the live display envelope."""
        elapsed = (
            _METER_FRAME_SECONDS if elapsed is None
            else max(0.0, min(0.25, float(elapsed)))
        )
        rms = max(0.0, float(rms))

        band_rms = self._last_band_rms
        if len(band_rms) != _METER_BAND_COUNT:
            band_rms = (0.0,) * _METER_BAND_COUNT

        if self._calibrating:
            mean = (
                self._calibration_sum / self._calibration_count
                if self._calibration_count else 0.0)
            onset = (
                rms > 1e-7
                and self._calibration_elapsed > 0.0
                and self._calibration_count == 0
                and rms >= _NOISE_FLOOR_MIN * 4.0
            )
            if onset:
                # Speech started inside the opening calibration window. Keep
                # the earlier quiet baseline instead of learning the voice as
                # ambient noise, then evaluate this frame through the gate.
                self._finish_calibration(
                    mean if self._calibration_count else _NOISE_FLOOR_MIN)
            else:
                self._calibration_elapsed += elapsed
                if rms > 1e-7:
                    self._calibration_sum += rms
                    self._calibration_count += 1
                for band_index in range(_METER_BAND_COUNT):
                    value = band_rms[band_index]
                    if value > 1e-7:
                        self._band_calibration_sum[band_index] += value
                        self._band_calibration_count[band_index] += 1
                if self._calibration_elapsed >= _NOISE_CALIBRATION_SECONDS:
                    self._finish_calibration()
                self._band_display = (0.0,) * _METER_BAND_COUNT
                target = rms if rms >= _CALIBRATION_DISPLAY_FLOOR else 0.0
                self._follow_level(target, elapsed=elapsed)
                return

        self._smooth_detection(rms, band_rms, elapsed)
        floor = max(self._noise_floor, _NOISE_FLOOR_MIN, 1e-6)
        detect_rms = max(0.0, self._detect_rms)
        snr_db = 20.0 * math.log10(max(detect_rms / floor, 1e-6))
        band_snr_db = max(
            20.0 * math.log10(max(
                max(0.0, self._detect_band_rms[index])
                / max(self._band_noise_floors[index],
                      _BAND_NOISE_FLOOR_MIN, 1e-6),
                1e-6,
            ))
            for index in range(_METER_BAND_COUNT)
        )

        if snr_db >= _SPEECH_OPEN_DB or band_snr_db >= _BAND_SPEECH_OPEN_DB:
            self._gate_open = True
            self._gate_hold = _SPEECH_HOLD_SECONDS
        elif self._gate_open:
            if (snr_db >= _SPEECH_CLOSE_DB
                    or band_snr_db >= _BAND_SPEECH_CLOSE_DB):
                self._gate_hold = _SPEECH_HOLD_SECONDS
            else:
                self._gate_hold -= elapsed
                if self._gate_hold <= 0.0:
                    self._gate_open = False
                    self._gate_hold = 0.0

        if not self._gate_open:
            time_constant = (
                _NOISE_FALL_SECONDS if detect_rms <= floor
                else _NOISE_RISE_SECONDS)
            coefficient = 1.0 - math.exp(-elapsed / time_constant)
            self._noise_floor = floor + (
                detect_rms - floor) * coefficient
            self._noise_floor = max(
                _NOISE_FLOOR_MIN,
                min(_NOISE_FLOOR_MAX, self._noise_floor),
            )

        if self._gate_open:
            clean = max(
                0.0, detect_rms - self._noise_floor * _NOISE_SUBTRACT)
            minimum_ceiling = max(
                _SPEECH_CEILING_MIN,
                self._noise_floor * _SPEECH_CEILING_FLOOR_RATIO,
            )
            if clean > self._speech_ceiling:
                ceiling_coefficient = 1.0 - math.exp(
                    -elapsed / _SPEECH_CEILING_ATTACK_SECONDS)
            else:
                ceiling_coefficient = 1.0 - math.exp(
                    -elapsed / _SPEECH_CEILING_RELEASE_SECONDS)
            self._speech_ceiling += (
                clean - self._speech_ceiling) * ceiling_coefficient
            self._speech_ceiling = max(minimum_ceiling, self._speech_ceiling)
            target = min(
                1.0,
                (clean / self._speech_ceiling) * _SPEECH_LEVEL_TARGET,
            )
        else:
            target = 0.0

        self._band_display = self._update_bands(band_rms, elapsed)
        self._follow_level(target, elapsed=elapsed)

    def _smooth_detection(
        self, rms: float, band_rms: tuple[float, ...], elapsed: float,
    ) -> None:
        """Smooth frame energy for gate decisions so noise cannot flicker it."""
        for target, current in ((max(0.0, rms), self._detect_rms),):
            time_constant = (
                _DETECT_ATTACK_SECONDS if target > current
                else _DETECT_RELEASE_SECONDS)
            coefficient = 1.0 - math.exp(-elapsed / time_constant)
            self._detect_rms = current + (target - current) * coefficient
        for index in range(_METER_BAND_COUNT):
            target = max(0.0, band_rms[index])
            current = self._detect_band_rms[index]
            time_constant = (
                _DETECT_ATTACK_SECONDS if target > current
                else _DETECT_RELEASE_SECONDS)
            coefficient = 1.0 - math.exp(-elapsed / time_constant)
            self._detect_band_rms[index] = current + (
                target - current) * coefficient

    def _update_bands(
        self, band_rms: tuple[float, ...], elapsed: float,
    ) -> tuple[float, ...]:
        band_norms = []
        for band_index in range(_METER_BAND_COUNT):
            value = band_rms[band_index]
            floor_k = max(
                self._band_noise_floors[band_index],
                _BAND_NOISE_FLOOR_MIN,
                1e-6,
            )
            if not self._gate_open:
                detected = max(0.0, self._detect_band_rms[band_index])
                band_time_constant = (
                    _BAND_NOISE_FALL_SECONDS if detected <= floor_k
                    else _NOISE_RISE_SECONDS)
                band_coefficient = 1.0 - math.exp(
                    -elapsed / band_time_constant)
                floor_k += (detected - floor_k) * band_coefficient
                floor_k = max(
                    _BAND_NOISE_FLOOR_MIN,
                    min(_BAND_NOISE_FLOOR_MAX, floor_k),
                )
            self._band_noise_floors[band_index] = floor_k
            band_clean = max(0.0, value - floor_k * _BAND_NOISE_SUBTRACT)

            minimum_band_ceiling = max(
                _BAND_CEILING_MIN,
                floor_k * _BAND_CEILING_FLOOR_RATIO,
                self._speech_ceiling * _BAND_CEILING_GLOBAL_RATIO,
            )
            band_ceiling = self._band_ceilings[band_index]
            if band_ceiling <= 0.0:
                band_ceiling = minimum_band_ceiling
            if band_clean > band_ceiling:
                time_constant = _BAND_CEILING_ATTACK_SECONDS
            else:
                time_constant = _BAND_CEILING_RELEASE_SECONDS
            band_coefficient = 1.0 - math.exp(-elapsed / time_constant)
            band_ceiling += (band_clean - band_ceiling) * band_coefficient
            band_ceiling = max(minimum_band_ceiling, band_ceiling)
            self._band_ceilings[band_index] = band_ceiling
            if self._gate_open:
                strength = min(1.0, band_clean / max(band_ceiling, 1e-6))
                band_norms.append(strength ** 0.8)
            else:
                band_norms.append(0.0)
        return tuple(band_norms)

    def _follow_level(
        self, target: float, *, now: float | None = None,
        elapsed: float | None = None,
    ) -> None:
        """Move the live meter envelope toward ``target`` at frame rate."""
        if elapsed is None:
            elapsed = _METER_FRAME_SECONDS
        time_constant = (
            _LEVEL_ATTACK_SECONDS if target > self._level
            else _LEVEL_RELEASE_SECONDS)
        coefficient = 1.0 - math.exp(-elapsed / time_constant)
        self._level += (target - self._level) * coefficient
        if self._level < 0.0005:
            self._level = 0.0

    def _pcm_voice_energy(self, data: bytes) -> tuple[int, float]:
        """Return ``(peak sample, normalized voice-band RMS)`` for a PCM frame.

        A two-pole high-pass at ``_HIGHPASS_HZ`` removes DC offsets and low
        rumble, then RMS measures sustained loudness without letting isolated
        clicks dominate the meter. A small crossover filter bank splits the
        same frame into six voice bands stored in ``_last_band_rms``.
        """
        if len(data) < 2:
            self._last_band_rms = (0.0,) * _METER_BAND_COUNT
            return 0, 0.0
        if len(data) % 2:
            data = data[:-1]
        samples = array.array("h")
        samples.frombytes(data)
        if sys.byteorder != "little":
            samples.byteswap()
        if not samples:
            self._last_band_rms = (0.0,) * _METER_BAND_COUNT
            return 0, 0.0
        channels = CHANNELS
        if len(self._filter_x) != channels:
            self._filter_x = [0.0] * channels
            self._filter_y = [0.0] * channels
            self._filter2_x = [0.0] * channels
            self._filter2_y = [0.0] * channels
        if (
            len(self._band_states) != _METER_BAND_COUNT - 1
            or any(len(state) != channels for state in self._band_states)
        ):
            self._band_states = [
                [0.0] * channels for _ in range(_METER_BAND_COUNT - 1)]
        peak = max(max(samples), -min(samples))
        if peak == 0:
            self._filter_x = [0.0] * channels
            self._filter_y = [0.0] * channels
            self._filter2_x = [0.0] * channels
            self._filter2_y = [0.0] * channels
            self._band_states = [
                [0.0] * channels for _ in range(_METER_BAND_COUNT - 1)]
            self._last_band_rms = (0.0,) * _METER_BAND_COUNT
            return 0, 0.0
        rate = SAMPLE_RATE
        cutoff = min(_HIGHPASS_HZ, rate * 0.45)
        alpha = math.exp(-2.0 * math.pi * cutoff / rate)
        band_alphas = [
            1.0 - math.exp(-2.0 * math.pi * min(fc, rate * 0.45) / rate)
            for fc in _BAND_CUTOFFS_HZ
        ]
        a0, a1, a2, a3, a4 = band_alphas
        first_inputs = self._filter_x
        first_outputs = self._filter_y
        second_inputs = self._filter2_x
        second_outputs = self._filter2_y
        s0, s1, s2, s3, s4 = self._band_states
        band_sums = [0.0] * _METER_BAND_COUNT
        sum_raw = 0.0
        sum_filtered = 0.0
        channel = 0
        for sample in samples:
            value = float(sample)
            sum_raw += value * value
            first = alpha * (
                first_outputs[channel] + value - first_inputs[channel])
            first_inputs[channel] = value
            first_outputs[channel] = first
            filtered = alpha * (
                second_outputs[channel] + first - second_inputs[channel])
            second_inputs[channel] = first
            second_outputs[channel] = filtered
            sum_filtered += filtered * filtered

            previous = 0.0
            y0 = s0[channel] + a0 * (filtered - s0[channel])
            s0[channel] = y0
            band_sums[0] += y0 * y0
            previous = y0
            y1 = s1[channel] + a1 * (filtered - s1[channel])
            s1[channel] = y1
            band_value = y1 - previous
            band_sums[1] += band_value * band_value
            previous = y1
            y2 = s2[channel] + a2 * (filtered - s2[channel])
            s2[channel] = y2
            band_value = y2 - previous
            band_sums[2] += band_value * band_value
            previous = y2
            y3 = s3[channel] + a3 * (filtered - s3[channel])
            s3[channel] = y3
            band_value = y3 - previous
            band_sums[3] += band_value * band_value
            previous = y3
            y4 = s4[channel] + a4 * (filtered - s4[channel])
            s4[channel] = y4
            band_value = y4 - previous
            band_sums[4] += band_value * band_value
            band_value = filtered - y4
            band_sums[5] += band_value * band_value

            channel += 1
            if channel >= channels:
                channel = 0
        count = float(len(samples))
        raw_rms = math.sqrt(sum_raw / count) / 32768.0
        filtered_rms = math.sqrt(sum_filtered / count) / 32768.0
        # A pure DC frame is inaudible in normal audio, but keeping its raw RMS
        # preserves meter behavior for synthetic test signals and offsets.
        if raw_rms > 0.0 and filtered_rms < raw_rms * 0.05:
            self._last_band_rms = (
                (raw_rms,) + (0.0,) * (_METER_BAND_COUNT - 1))
            return peak, raw_rms
        self._last_band_rms = tuple(
            math.sqrt(total / count) / 32768.0 for total in band_sums)
        return peak, filtered_rms

    @staticmethod
    def _pcm_peak(data: bytes) -> int:
        return pcm_peak(data)

    def _state_changed(self, state) -> None:
        if self._stopping or self._source is None:
            return
        try:
            from PySide6.QtMultimedia import QAudio
        except ImportError:
            return
        if self._error_value(state) != self._error_value(QAudio.State.StoppedState):
            return
        error = self._source.error()
        if self._error_value(error) != 0:
            self.failed.emit(
                "The microphone stopped unexpectedly "
                f"({self._error_name(QAudio, error)}).")

    def _wav_snapshot(self) -> bytes:
        if not self._pcm:
            return b""
        return pcm_to_wav(
            bytes(self._pcm),
            sample_rate=SAMPLE_RATE,
            channels=CHANNELS,
            sample_width=SAMPLE_WIDTH,
        )

    def snapshot(self) -> bytes:
        """Return a WAV snapshot of the current segment without consuming it."""
        return self._wav_snapshot()

    def _emit_chunk(self) -> None:
        if not self._pcm:
            return
        if self.duration < MIN_EMIT_SECONDS or self._peak < SILENCE_PEAK:
            return
        if len(self._pcm) <= self._last_emit_size:
            return
        if self._tail_peak < SILENCE_PEAK:
            return
        self._last_emit_size = len(self._pcm)
        self._tail_peak = 0
        wav = self._wav_snapshot()
        log_speech_event(
            "chunk_ready",
            started_at=self._gate_opened_at or None,
            audio_seconds=self.duration,
            wav_bytes=len(wav),
        )
        self.chunk_ready.emit(wav)

    def reset_buffer(self) -> None:
        """Commit the current text and start a fresh audio segment."""
        self._pcm.clear()
        self._last_emit_size = 0
        self._peak = 0
        self._tail_peak = 0
        self._reset_resample_state()

    def prime_buffer(self, pcm: bytes) -> None:
        """Start a fresh segment with canonical PCM already passed to a worker."""
        data = bytes(pcm or b"")
        if not data:
            return
        self._pcm.extend(data)
        peak = self._pcm_peak(data)
        self._peak = max(self._peak, peak)
        self._tail_peak = max(self._tail_peak, peak)

    def stop(self) -> bytes:
        """Close the device and return one final WAV snapshot."""
        self._stopping = True
        self._timer.stop()
        self._bootstrap_timer.stop()
        final = self._wav_snapshot()
        self._release()
        self.stopped.emit()
        return final

    def _release(self) -> None:
        stream, source = self._io, self._source
        self._io = None
        self._source = None
        self._timer.stop()
        self._bootstrap_timer.stop()
        self._reset_resample_state()
        self._last_emitted_level = None
        self._last_emitted_spectrum = None
        self._level = 0.0
        self._last_level_at = 0.0
        self._last_packet_at = 0.0
        self._gate_opened_at = 0.0
        self._filter_x = []
        self._filter_y = []
        self._filter2_x = []
        self._filter2_y = []
        self._band_states = [
            [] for _ in range(_METER_BAND_COUNT - 1)]
        self._last_band_rms = (0.0,) * _METER_BAND_COUNT
        self._reset_noise_tracker()
        if source is not None:
            try:
                source.stop()
            except RuntimeError:
                pass
        if stream is not None:
            try:
                stream.readyRead.disconnect(self._read_ready)
            except (RuntimeError, TypeError):
                pass
            try:
                stream.close()
            except RuntimeError:
                pass
        if source is not None:
            try:
                source.deleteLater()
            except RuntimeError:
                pass


def _device_key(device) -> str:
    try:
        return bytes(device.id()).hex()
    except (TypeError, ValueError):
        return str(device.id())


def list_input_devices():
    """Return ``(label, stable key, is_default)`` for every Qt input device."""
    try:
        from PySide6.QtMultimedia import QMediaDevices
    except ImportError:
        return []
    try:
        default = QMediaDevices.defaultAudioInput()
        default_key = (
            _device_key(default)
            if default is not None and not default.isNull() else "")
        result = []
        seen = set()
        for index, device in enumerate(QMediaDevices.audioInputs(), 1):
            if device is None or device.isNull():
                continue
            key = _device_key(device)
            if key in seen:
                continue
            seen.add(key)
            description = str(device.description() or f"Microphone {index}")
            result.append((description, key, key == default_key))
        return result
    except Exception:  # boundary: a missing multimedia backend is not fatal
        log.debug("Could not enumerate audio inputs", exc_info=True)
        return []


class MicrophoneTester(QObject):
    """Open the selected input and stream live visual levels until finished.

    A positive ``sample_ms`` stops automatically after that duration. Passing
    ``sample_ms=0`` keeps the test running until :meth:`cancel` is called. The
    test is visual feedback only and never stores a result or message.
    """

    finished = Signal()
    level = Signal(float)
    spectrum_changed = Signal(object)

    def __init__(
        self,
        parent=None,
        *,
        preferred_device_id: str = "",
        capture_factory=AudioCapture,
        sample_ms: int = 2000,
    ):
        super().__init__(parent)
        self.preferred_device_id = str(preferred_device_id or "")
        self.capture_factory = capture_factory
        sample_ms = int(sample_ms)
        self.sample_ms = 0 if sample_ms <= 0 else max(300, sample_ms)
        self._capture = None
        self._done = False
        self._last_emitted_level = -1.0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._finish)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(60)
        self._poll_timer.timeout.connect(self._poll_level)

    def test(self) -> None:
        if self._capture is not None:
            return
        self._done = False
        self._last_emitted_level = -1.0
        try:
            capture = self.capture_factory(
                self, preferred_device_id=self.preferred_device_id)
        except TypeError:
            capture = self.capture_factory(self)
        self._capture = capture
        capture.failed.connect(self._failed)
        level_signal = getattr(capture, "level_changed", None)
        if level_signal is not None:
            level_signal.connect(self._level)
        spectrum_signal = getattr(capture, "spectrum_changed", None)
        if spectrum_signal is not None:
            spectrum_signal.connect(self._spectrum_changed)
        if not capture.start():
            self._finish()
            return
        if self.sample_ms > 0:
            self._timer.start(self.sample_ms)
        self._poll_timer.start()

    def cancel(self) -> None:
        if self._capture is None or self._done:
            return
        self._finish()

    def _level(self, value: float) -> None:
        self.level.emit(float(value))

    def _spectrum_changed(self, value) -> None:
        self.spectrum_changed.emit(value)

    def _poll_level(self) -> None:
        capture = self._capture
        if capture is None:
            return
        if hasattr(capture, "level"):
            value = float(getattr(capture, "level", 0.0))
        else:
            value = float(getattr(capture, "peak_level", 0.0))
        if abs(value - self._last_emitted_level) >= 0.005:
            self._last_emitted_level = value
            self._level(value)

    def _failed(self, _message: str) -> None:
        if self._capture is not None:
            self._finish()

    def _finish(self) -> None:
        if self._done:
            return
        self._done = True
        self._timer.stop()
        self._poll_timer.stop()
        capture, self._capture = self._capture, None
        if capture is None:
            self.finished.emit()
            return
        capture.stop()
        try:
            capture.deleteLater()
        except RuntimeError:
            pass
        self.finished.emit()

"""Pure PCM conversion, resampling, and device-format helpers."""

from __future__ import annotations

import array
import sys

from skynet.domain.speech import SAMPLE_RATE

DEVICE_BUFFER_SECONDS = 0.2


def device_buffer_bytes(sample_rate, bytes_per_frame) -> int:
    """Return a short (~200 ms) device buffer in bytes."""
    frame = max(1, int(bytes_per_frame or 1))
    rate = max(1, int(sample_rate or 1))
    return max(frame, round(rate * frame * DEVICE_BUFFER_SECONDS))


def convertible_format(sample_format, QAudioFormat) -> bool:
    allowed = [QAudioFormat.SampleFormat.Int16]
    for name in ("Int32", "Float", "UInt8"):
        value = getattr(QAudioFormat.SampleFormat, name, None)
        if value is not None:
            allowed.append(value)
    return sample_format in allowed


def convert_pcm(data: bytes, sample_format) -> bytes:
    """Convert the device format to little-endian signed 16-bit PCM."""
    try:
        from PySide6.QtMultimedia import QAudioFormat
    except ImportError:
        return data
    if sample_format is None:
        return data
    if sample_format == QAudioFormat.SampleFormat.Int16:
        return data
    if sample_format == getattr(QAudioFormat.SampleFormat, "Float", None):
        if len(data) % 4:
            data = data[: len(data) // 4 * 4]
        floats = array.array("f")
        floats.frombytes(data)
        if sys.byteorder != "little":
            floats.byteswap()
        converted_float = array.array(
            "h", (max(-32768, min(32767, int(value * 32767)))
                  for value in floats))
        if sys.byteorder != "little":
            converted_float.byteswap()
        return converted_float.tobytes()
    if sample_format == getattr(QAudioFormat.SampleFormat, "Int32", None):
        if len(data) % 4:
            data = data[: len(data) // 4 * 4]
        ints = array.array("i")
        ints.frombytes(data)
        if sys.byteorder != "little":
            ints.byteswap()
        converted_int = array.array(
            "h", (max(-32768, min(32767, value >> 16))
                  for value in ints))
        if sys.byteorder != "little":
            converted_int.byteswap()
        return converted_int.tobytes()
    if sample_format == getattr(QAudioFormat.SampleFormat, "UInt8", None):
        return b"".join(
            (max(-32768, min(32767, (value - 128) << 8))).to_bytes(
                2, "little", signed=True)
            for value in data)
    return data


def error_value(error) -> int:
    value = getattr(error, "value", error)
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def error_name(QAudio, error) -> str:
    value = error_value(error)
    for name in ("OpenError", "IOError", "UnderrunError", "FatalError"):
        candidate = getattr(QAudio.Error, name)
        if value == error_value(candidate):
            return name.removesuffix("Error")
    return "unknown audio error"


def pcm_peak(data: bytes) -> int:
    if len(data) < 2:
        return 0
    if len(data) % 2:
        data = data[:-1]
    samples = array.array("h")
    samples.frombytes(data)
    if sys.byteorder != "little":
        samples.byteswap()
    return max(max(samples), -min(samples)) if samples else 0


class PcmNormalizer:
    """Downmix and resample device PCM to canonical mono 16 kHz PCM16."""

    def __init__(self) -> None:
        self._pending: list[float] = []
        self._pos = 0.0
        self._last = 0.0

    def reset(self) -> None:
        self._pending = []
        self._pos = 0.0
        self._last = 0.0

    def normalize(
        self, data: bytes, *, sample_rate: int, channels: int
    ) -> bytes:
        if not data or len(data) < 2:
            return b""
        if len(data) % 2:
            data = data[:-1]
        rate = max(1, int(sample_rate))
        channel_count = max(1, int(channels))
        if rate == SAMPLE_RATE and channel_count == 1:
            return data
        samples = array.array("h")
        samples.frombytes(data)
        if sys.byteorder != "little":
            samples.byteswap()
        if channel_count > 1:
            frames = len(samples) // channel_count
            if frames <= 0:
                return b""
            mono = [
                round(sum(
                    samples[frame * channel_count + channel]
                    for channel in range(channel_count)) / channel_count)
                for frame in range(frames)
            ]
        else:
            mono = list(samples)
        if rate == SAMPLE_RATE:
            return array.array("h", mono).tobytes()
        step = float(rate) / float(SAMPLE_RATE)
        pending = self._pending
        pending.extend(mono)
        pos = self._pos
        last = self._last
        output = array.array("h")
        while pos + 1.0 < float(len(pending)):
            index = int(pos)
            fraction = pos - index
            a = pending[index]
            b = pending[index + 1]
            value = a + (b - a) * fraction
            if step >= 1.5:
                previous = pending[index - 1] if index > 0 else last
                following = pending[index + 2] if index + 2 < len(pending) else b
                value = (previous + 2.0 * value + following) / 4.0
            output.append(max(-32768, min(32767, round(value))))
            pos += step
        drop = int(pos)
        if drop > 0:
            last = pending[drop - 1]
            del pending[:drop]
            pos -= drop
        self._pending = pending
        self._pos = pos
        self._last = float(last)
        return output.tobytes()

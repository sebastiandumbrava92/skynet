"""Pure PCM helper tests isolated from the Qt capture lifecycle."""

from __future__ import annotations

import array

from skynet.ui.shared.audio_pcm import (
    PcmNormalizer,
    device_buffer_bytes,
    error_value,
    pcm_peak,
)


def test_device_buffer_bytes_keeps_short_device_buffer():
    assert device_buffer_bytes(16_000, 2) == 6_400
    assert device_buffer_bytes(48_000, 4) == 38_400


def test_pcm_peak_handles_bounds_and_odd_lengths():
    samples = array.array("h", [-100, 200, 42]).tobytes()
    assert pcm_peak(samples) == 200
    assert pcm_peak(samples + b"\x01") == 200
    assert pcm_peak(b"") == 0
    assert pcm_peak(b"\x01") == 0


def test_normalizer_is_identity_for_canonical_pcm():
    samples = array.array("h", [-1000, 0, 1000]).tobytes()
    normalizer = PcmNormalizer()
    assert normalizer.normalize(
        samples, sample_rate=16_000, channels=1) == samples


def test_normalizer_downmixes_stereo_to_mono():
    stereo = array.array("h", [100, 300, -100, 100]).tobytes()
    normalizer = PcmNormalizer()
    mono = array.array("h")
    mono.frombytes(
        normalizer.normalize(stereo, sample_rate=16_000, channels=2))
    assert list(mono) == [200, 0]


def test_normalizer_resamples_across_packets_and_resets():
    normalizer = PcmNormalizer()
    samples = array.array("h", [100 * i for i in range(48)]).tobytes()
    first = normalizer.normalize(samples[:48], sample_rate=48_000, channels=1)
    second = normalizer.normalize(samples[48:], sample_rate=48_000, channels=1)
    assert len(first) + len(second) >= 10
    normalizer.reset()
    assert normalizer.normalize(
        array.array("h", [1, 2]).tobytes(),
        sample_rate=16_000, channels=1) == array.array("h", [1, 2]).tobytes()


def test_error_value_accepts_enums_and_unknown_values():
    class Foreign:
        value = 3

    assert error_value(Foreign()) == 3
    assert error_value(object()) == -1

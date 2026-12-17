"""Live composer signal bars, level forwarding, and style geometry."""

from __future__ import annotations

import array
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, QPoint, QRect, Signal
from PySide6.QtGui import QColor, QImage, QRegion
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.chat.speech import SpeechController
from skynet.ui.settings.speech_page import SpeechSettingsPageMixin
from skynet.ui.shared.audio_capture import AudioCapture, MicrophoneTester
from skynet.ui.shared.widgets.composer import ComposerShell
from skynet.ui.shared.widgets.signal_bars import SignalBars


class _FakeCapture(QObject):
    chunk_ready = Signal(object)
    failed = Signal(str)
    limit_reached = Signal()
    started = Signal()
    stopped = Signal()
    level_changed = Signal(float)
    spectrum_changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.duration = 0.0
        self.final_audio = b""

    def start(self):
        return True

    def stop(self):
        return self.final_audio

    def reset_buffer(self):
        return None


def _painted_pixels(widget):
    image = QImage(widget.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0))
    widget.render(
        image, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
    lit = 0
    for y in range(image.height()):
        for x in range(image.width()):
            if QColor(image.pixel(x, y)).red() > 0:
                lit += 1
    return lit


def test_signal_bars_use_seventeen_bars_and_fit_narrow_rows(qtbot):
    bars = SignalBars()
    qtbot.addWidget(bars)

    assert bars.BAR_COUNT == 17
    assert bars.SHAPE[8] == 1.0
    assert (bars.width(), bars.height()) == (115, 22)
    assert bars.isHidden()

    bars.set_preferred_height(20)
    assert (bars.width(), bars.height()) == (115, 20)

    assert bars.fit_width(130) is True
    assert (bars.width(), bars.height()) == (115, 20)
    assert bars.fit_width(100) is True
    assert bars.width() == 91
    assert bars.fit_width(80) is True
    assert (bars.width(), bars.height()) == (66, 16)
    assert bars.fit_width(60) is False
    assert bars.width() == 66


def test_signal_bars_paint_level_and_fade_to_rest(qtbot):
    motion = SimpleNamespace(resolved=SimpleNamespace(interface_enabled=True))
    bars = SignalBars(motion=motion)
    qtbot.addWidget(bars)
    bars.show()

    bars.set_state("listening")
    assert bars.isVisible()
    assert bars._timer.isActive()

    bars.set_level(0.8)
    for _ in range(8):
        bars._advance(0.033)
    assert bars.level > 0.5
    assert bars.opacity > 0.9
    loud = _painted_pixels(bars)
    assert loud > 0

    bars.set_level(0.0)
    for _ in range(30):
        bars._advance(0.033)
    quiet = _painted_pixels(bars)
    assert 0 < quiet < loud

    bars.set_state("idle")
    for _ in range(40):
        bars._advance(0.033)
    assert bars.opacity == 0.0
    assert bars.level == 0.0
    assert bars.isHidden()
    assert not bars._timer.isActive()


def test_signal_bars_lift_quiet_microphone_levels(qtbot):
    motion = SimpleNamespace(resolved=SimpleNamespace(interface_enabled=True))
    bars = SignalBars(motion=motion)
    qtbot.addWidget(bars)
    bars.show()
    bars.set_state("listening")

    def settle_and_measure(raw):
        bars.set_level(raw)
        for _ in range(14):
            bars._advance(0.033)
        scales = bars._bar_scales()
        return bars.level, scales[len(scales) // 2]

    raw_level, silent = settle_and_measure(0.0)
    assert raw_level == 0.0
    raw_level, quiet = settle_and_measure(0.04)
    assert raw_level == pytest.approx(0.04, abs=0.01)
    assert quiet > 0.4
    raw_level, normal = settle_and_measure(0.09)
    assert raw_level == pytest.approx(0.09, abs=0.01)
    assert normal > 0.5
    assert silent < quiet < normal


def test_signal_bars_respect_reduced_motion(qtbot):
    motion = SimpleNamespace(resolved=SimpleNamespace(interface_enabled=False))
    bars = SignalBars(motion=motion)
    qtbot.addWidget(bars)
    bars.show()

    bars.set_state("listening")
    bars.set_level(0.6)
    assert not bars._timer.isActive()
    assert bars.isVisible()
    assert bars.level == pytest.approx(0.6)
    assert bars.opacity == pytest.approx(1.0)
    assert _painted_pixels(bars) > 0

    bars.set_state("idle")
    assert not bars._timer.isActive()
    assert bars.isHidden()


def test_controller_forwards_capture_levels_and_clears_on_stop(qtbot):
    capture = _FakeCapture()
    workers = []
    controller = SpeechController(
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        connections=[],
        start_worker=workers.append,
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: True,
    )
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller.attach(composer, button)
    levels = []
    controller.level_changed.connect(levels.append)

    assert controller.start() is True
    capture.level_changed.emit(0.42)
    capture.level_changed.emit(1.7)
    capture.level_changed.emit(-0.2)
    controller._handle_level("not a level")
    assert levels == [pytest.approx(0.42), 1.0, 0.0]

    capture.chunk_ready.emit(b"wav")
    assert len(workers) == 1
    controller.stop(final=True)
    assert controller.state == "finalizing"
    assert levels[-1] == 0.0
    levels_before = len(levels)
    capture.level_changed.emit(0.8)
    assert len(levels) == levels_before
    controller.shutdown()


def test_audio_capture_emits_dynamic_envelope_and_keeps_session_peak(
        qtbot, monkeypatch):
    import skynet.ui.shared.audio_capture as audio_capture_module

    class _FakeIO:
        def __init__(self):
            self.data = b""

        def readAll(self):
            data = self.data
            self.data = b""
            return data

    clock = [100.0]
    monkeypatch.setattr(
        audio_capture_module.time, "monotonic", lambda: clock[0])
    capture = AudioCapture()
    capture._io = _FakeIO()
    levels = []
    capture.level_changed.connect(levels.append)
    loud = array.array("h", [16384] * 800).tobytes()
    quiet = array.array("h", [0] * 800).tobytes()

    capture._io.data = loud
    capture._read_ready()
    clock[0] += 0.03
    capture._io.data = loud
    capture._read_ready()
    assert capture.peak_level == pytest.approx(0.5)
    assert 0 < levels[0] < levels[1] <= 0.5

    clock[0] += 0.03
    capture._io.data = quiet
    capture._read_ready()
    assert capture.peak_level == pytest.approx(0.5)
    assert levels[-1] < levels[-2]

    clock[0] += 1.0
    capture._io.data = quiet
    capture._read_ready()
    clock[0] += 1.0
    capture._io.data = quiet
    capture._read_ready()
    assert capture.level < 0.1
    assert capture.peak_level == pytest.approx(0.5)
    assert capture.level < capture.peak_level


def test_audio_capture_filters_ambient_noise_and_responds_to_voice(
        qtbot, monkeypatch):
    import math
    import random

    import skynet.ui.shared.audio_capture as audio_capture_module

    class _FakeIO:
        def __init__(self):
            self.data = b""

        def readAll(self):
            data = self.data
            self.data = b""
            return data

    clock = [100.0]
    monkeypatch.setattr(
        audio_capture_module.time, "monotonic", lambda: clock[0])
    capture = AudioCapture()
    capture._io = _FakeIO()
    capture._sample_rate = 16000
    capture._channels = 1
    rng = random.Random(7)
    frames = 800

    def noise_frame(index):
        base = index * frames
        return array.array("h", (
            int(max(-32767, min(32767,
                2200 * math.sin(2 * math.pi * 55 * (base + i) / 16000)
                + rng.gauss(0, 350))))
            for i in range(frames)
        )).tobytes()

    def voice_frame(index):
        base = index * frames
        values = []
        for i in range(frames):
            t = (base + i) / 16000
            envelope = 0.35 + 0.65 * (
                0.5 + 0.5 * math.sin(2 * math.pi * 3.0 * t - 1.0))
            value = 9000 * envelope * (
                math.sin(2 * math.pi * 165 * t)
                + 0.55 * math.sin(2 * math.pi * 330 * t)
                + 0.3 * math.sin(2 * math.pi * 660 * t)) / 1.85
            values.append(int(max(-32767, min(32767, value))))
        return array.array("h", values).tobytes()

    def feed(data):
        clock[0] += 0.05
        capture._io.data = data
        capture._read_ready()
        return capture.level

    for index in range(30):
        feed(noise_frame(index))
    assert capture.level < 0.001

    speech_peak = 0.0
    for index in range(10):
        speech_peak = max(speech_peak, feed(voice_frame(index)))
    assert speech_peak > 0.05

    for index in range(20):
        feed(noise_frame(100 + index))
    assert capture.level < 0.001


def test_audio_capture_normalizes_quiet_low_snr_speech(qtbot, monkeypatch):
    import math
    import random

    import skynet.ui.shared.audio_capture as audio_capture_module
    from skynet.ui.shared.widgets.signal_bars import _display_drive

    class _FakeIO:
        def __init__(self):
            self.data = b""

        def readAll(self):
            data = self.data
            self.data = b""
            return data

    clock = [100.0]
    monkeypatch.setattr(
        audio_capture_module.time, "monotonic", lambda: clock[0])
    capture = AudioCapture()
    capture._io = _FakeIO()
    capture._sample_rate = 16000
    capture._channels = 1
    rng = random.Random(11)
    frames = 800

    def ambient_frame():
        return array.array(
            "h", (int(rng.gauss(0, 180)) for _ in range(frames))).tobytes()

    def quiet_voice_frame(index):
        base = index * frames
        values = []
        for i in range(frames):
            t = (base + i) / 16000
            envelope = 0.4 + 0.6 * (
                0.5 + 0.5 * math.sin(2 * math.pi * 3.0 * t - 1.0))
            value = 500 * envelope * (
                math.sin(2 * math.pi * 165 * t)
                + 0.55 * math.sin(2 * math.pi * 330 * t)
                + 0.3 * math.sin(2 * math.pi * 660 * t)) / 0.835
            values.append(int(max(-32767, min(32767, value))))
        return array.array("h", values).tobytes()

    spectra = []
    capture.spectrum_changed.connect(spectra.append)

    def feed(data):
        clock[0] += 0.05
        capture._io.data = data
        capture._read_ready()
        return capture.level

    for _ in range(25):
        assert feed(ambient_frame()) == 0.0
    assert spectra[-1] == (0.0,) * 6

    levels = [feed(quiet_voice_frame(index)) for index in range(10)]
    peak = max(levels)
    assert peak > 0.05
    assert _display_drive(peak) > 0.8
    assert len(spectra[-1]) == 6
    assert max(spectra[-1]) > 0.2
    assert all(0.0 <= band <= 1.0 for band in spectra[-1])

    for _ in range(20):
        feed(ambient_frame())
    assert capture.level < 0.001
    assert spectra[-1] == (0.0,) * 6


def test_audio_capture_sustained_speech_stays_responsive(
        qtbot, monkeypatch):
    import math
    import random

    import skynet.ui.shared.audio_capture as audio_capture_module
    from skynet.ui.shared.widgets.signal_bars import _display_drive

    class _FakeIO:
        def __init__(self):
            self.data = b""

        def readAll(self):
            data = self.data
            self.data = b""
            return data

    clock = [100.0]
    monkeypatch.setattr(
        audio_capture_module.time, "monotonic", lambda: clock[0])
    capture = AudioCapture()
    capture._io = _FakeIO()
    capture._sample_rate = 16000
    capture._channels = 1
    rng = random.Random(5)
    frames = 800

    def frame(index, voice):
        base = index * frames
        values = []
        for offset in range(frames):
            t = (base + offset) / 16000
            sample = rng.gauss(0, 250)
            if voice:
                sample += 6000 * (
                    math.sin(2 * math.pi * 165 * t)
                    + 0.55 * math.sin(2 * math.pi * 330 * t)
                    + 0.3 * math.sin(2 * math.pi * 660 * t)) / 1.85
            values.append(int(max(-32767, min(32767, sample))))
        return array.array("h", values).tobytes()

    def feed(data):
        clock[0] += 0.05
        capture._io.data = data
        capture._read_ready()
        return capture.level

    for index in range(20):
        assert feed(frame(index, False)) == 0.0

    levels = [feed(frame(100 + index, True)) for index in range(120)]
    tail = levels[-60:]
    assert min(tail) > 0.05
    assert _display_drive(min(tail)) > 0.8
    assert max(tail) <= 1.0

    for index in range(20):
        feed(frame(300 + index, False))
    assert capture.level < 0.001


def test_signal_bars_rest_is_flat_while_listening(qtbot):
    motion = SimpleNamespace(resolved=SimpleNamespace(interface_enabled=True))
    bars = SignalBars(motion=motion)
    qtbot.addWidget(bars)
    bars.show()
    bars.set_state("listening")
    bars.set_level(0.0)
    for _ in range(20):
        bars._advance(0.033)
    scales = bars._bar_scales()
    assert len(set(scales)) == 1
    assert max(scales) <= 0.08


def test_signal_bars_propagate_voice_history_outward_from_centre(qtbot):
    motion = SimpleNamespace(resolved=SimpleNamespace(interface_enabled=True))
    bars = SignalBars(motion=motion)
    qtbot.addWidget(bars)
    bars.show()
    bars.set_state("listening")
    bars.set_level(0.15)
    for _ in range(12):
        bars._advance(0.033)

    bars.set_level(0.0)
    for _ in range(7):
        bars._advance(0.033)
    scales = bars._bar_scales()
    assert scales[8] <= 0.08
    assert max(scales[:5] + scales[12:]) > 0.12

    for _ in range(30):
        bars._advance(0.033)
    settled = bars._bar_scales()
    assert max(settled) <= 0.08
    assert len(set(settled)) == 1


def test_signal_bars_use_spectral_bands_for_waterfall_shape(qtbot):
    motion = SimpleNamespace(resolved=SimpleNamespace(interface_enabled=True))
    low_bands = SignalBars(motion=motion)
    high_bands = SignalBars(motion=motion)
    qtbot.addWidget(low_bands)
    qtbot.addWidget(high_bands)
    for bars, spectrum in (
        (low_bands, (1.0, 0.0, 0.0, 0.0, 0.0, 0.0)),
        (high_bands, (0.0, 0.0, 0.0, 0.0, 0.0, 1.0)),
    ):
        bars.show()
        bars.set_state("listening")
        bars.set_level(0.12)
        bars.set_spectrum(spectrum)
        for _ in range(40):
            bars._advance(0.033)

    low_scales = low_bands._bar_scales()
    high_scales = high_bands._bar_scales()
    assert low_scales[8] > high_scales[8]
    assert low_scales[0] < high_scales[0]
    assert low_bands._spectral_gain((), 0.5) == 1.0


def test_controller_forwards_capture_spectrum(qtbot):
    capture = _FakeCapture()
    controller = SpeechController(
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        connections=[],
        start_worker=lambda worker: None,
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: True,
    )
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller.attach(composer, button)
    spectra = []
    controller.spectrum_changed.connect(spectra.append)
    assert controller.start() is True
    capture.spectrum_changed.emit((0.2, 1.4, -0.3))
    assert spectra == [pytest.approx((0.2, 1.0, 0.0))]
    controller.stop(final=False)
    assert spectra[-1] == ()
    emitted = len(spectra)
    capture.spectrum_changed.emit((0.7,))
    assert len(spectra) == emitted


def _widget_rect(widget, ancestor):
    return QRect(widget.mapTo(ancestor, QPoint(0, 0)), widget.size())


def _overlay_overlaps(bars, shell, widgets):
    overlay = bars.geometry()
    for widget in widgets:
        if widget is None or not widget.isVisible() or widget.width() <= 0:
            continue
        if _widget_rect(widget, shell).intersects(overlay):
            return True
    return False


def _make_overlay_shell(qtbot):
    shell = ComposerShell()
    qtbot.addWidget(shell)
    shell.resize(420, 120)
    outer = QVBoxLayout(shell)
    outer.setContentsMargins(8, 8, 8, 8)
    outer.addStretch(1)
    row = QHBoxLayout()
    row.setSpacing(6)
    left = []
    for _ in range(2):
        button = QPushButton()
        button.setFixedSize(32, 32)
        left.append(button)
        row.addWidget(button)
    row.addStretch(1)
    tokens = QLabel("")
    row.addWidget(tokens)
    mic = QPushButton()
    mic.setFixedSize(32, 32)
    row.addWidget(mic)
    send = QPushButton()
    send.setFixedSize(32, 32)
    row.addWidget(send)
    outer.addLayout(row)
    bars = SignalBars()
    shell.set_center_overlay(bars, row)
    shell.show()
    bars.set_state("listening")
    bars.set_level(0.6)
    return shell, row, bars, tokens, left + [mic, send]


def test_signal_bars_stay_clear_of_token_estimate_across_layout_changes(qtbot):
    shell, row, bars, tokens, controls = _make_overlay_shell(qtbot)
    tokens.setText("~12,345 tokens")
    qtbot.wait(20)

    assert bars.isVisible() and bars._area_available
    assert row.geometry().contains(bars.geometry())
    assert not _overlay_overlaps(bars, shell, [tokens, *controls])
    assert bars.width() == 115

    # A live token-count update (for example from dictation) must reposition
    # or shrink the rack before the next paint.
    tokens.setText("~1,234,567 tokens")
    qtbot.waitUntil(
        lambda: not _overlay_overlaps(bars, shell, [tokens, *controls]),
        timeout=1000,
    )

    # Narrowing selects a denser rack instead of overlapping the token label.
    shell.resize(360, 120)
    qtbot.waitUntil(lambda: bars.width() < 115, timeout=1000)
    assert bars._area_available
    assert not _overlay_overlaps(bars, shell, [tokens, *controls])

    # When even the tight rack cannot fit, nothing is painted over the row.
    shell.resize(300, 120)
    qtbot.waitUntil(lambda: not bars._area_available, timeout=1000)
    assert not _overlay_overlaps(bars, shell, [tokens, *controls])
    assert _painted_pixels(bars) == 0

    # Widening brings the full rack back without a stale position.
    shell.resize(460, 120)
    qtbot.waitUntil(
        lambda: bars._area_available and bars.width() == 115, timeout=1000)
    assert not _overlay_overlaps(bars, shell, [tokens, *controls])

    # Control visibility changes (mic/queue/stop) trigger a fresh fit too.
    controls[-2].hide()
    qtbot.wait(20)
    assert not _overlay_overlaps(bars, shell, [tokens, *controls])


def test_chat_composer_signal_bars_avoid_token_estimate(qtbot, profile_home):
    window = _open_chat_window(qtbot, profile_home)
    try:
        window.settings_service.set("speech_enabled", True, save="none")
        page = window.chat_page_feature
        bars = page.signal_bars
        shell = page.composer_shell
        page.composer.setPlainText("hello world " * 80)
        qtbot.wait(20)
        assert page.composer_tokens.text().startswith("~")
        bars.set_state("listening")
        bars.set_level(0.5)
        qtbot.waitUntil(lambda: bars.isVisible(), timeout=1500)
        qtbot.wait(20)

        assert not _overlay_overlaps(
            bars, shell, [page.composer_tokens, page.mic_button,
                          page.send_button, page.stop_button])
        assert page.composer_controls_layout.geometry().contains(
            bars.geometry())

        page.composer.setPlainText("a much longer draft " * 200)
        qtbot.wait(20)
        assert page.composer_tokens.text().startswith("~")
        assert not _overlay_overlaps(
            bars, shell, [page.composer_tokens, page.mic_button,
                          page.send_button, page.stop_button])
    finally:
        _close_window(qtbot, window)


def _open_chat_window(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    window.shell_feature.navigate("Chat")
    qtbot.wait(20)
    return window


def _close_window(qtbot, window):
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_signal_bars_are_centred_and_style_aware_in_the_composer(
        qtbot, profile_home):
    from skynet.ui.shared.theme import (
        presentation_style,
        set_presentation_style,
        theme_name,
    )

    original = presentation_style()
    window = _open_chat_window(qtbot, profile_home)
    window.settings_service.set("speech_enabled", True, save="none")
    page = window.chat_page_feature
    bars = page.signal_bars
    compose = page.composer_shell
    try:
        assert bars.parentWidget() is compose
        assert page.composer_controls_layout.indexOf(bars) == -1
        assert bars.isHidden()
        assert bars.BAR_COUNT == 17

        bars.set_state("listening")
        bars.set_level(0.7)
        expected_heights = {
            "classic": 22,
            "layered": 22,
            "capsule": 20,
        }
        for style_id, height in expected_heights.items():
            window.settings["presentation_style"] = style_id
            set_presentation_style(style_id)
            window.shell_feature.apply_theme(theme_name())
            qtbot.waitUntil(
                lambda height=height: bars.isVisible() and bars.height() == height,
                timeout=1500,
            )
            qtbot.wait(40)
            row = page.composer_controls_layout.geometry()
            geometry = bars.geometry()
            assert bars.width() == 115
            assert abs(geometry.center().x() - row.center().x()) <= 1
            assert abs(geometry.center().y() - row.center().y()) <= 1
            assert row.contains(geometry)
            blocked = [
                child.geometry()
                for child in compose.children()
                if isinstance(child, QWidget)
                and child is not bars
                and child.isVisible()
                and child.geometry().intersects(geometry)
            ]
            assert blocked == []

        bars.set_state("idle")
        qtbot.waitUntil(lambda: bars.isHidden(), timeout=1500)
    finally:
        _close_window(qtbot, window)
        set_presentation_style(original)


class _SpeechSettingsPage(SpeechSettingsPageMixin):
    pass


class _SpeechSettingsActions:
    def card_heading(self, _icon_name, _title):
        return QHBoxLayout()


def test_speech_settings_mic_test_uses_the_same_signal_bars(
        qtbot, monkeypatch):
    import skynet.ui.settings.speech_page as speech_page_module

    capture = _FakeCapture()
    monkeypatch.setattr(
        speech_page_module,
        "MicrophoneTester",
        lambda parent, preferred_device_id="", sample_ms=2000: MicrophoneTester(
            parent,
            preferred_device_id=preferred_device_id,
            sample_ms=sample_ms,
            capture_factory=lambda parent, preferred_device_id="": capture,
        ),
    )
    page = _SpeechSettingsPage()
    page.settings = {"speech_enabled": True}
    page.actions = _SpeechSettingsActions()
    card = page._make_speech_master_card()
    qtbot.addWidget(card)
    card.show()

    meter = page.speech_test_meter
    assert isinstance(meter, SignalBars)
    assert meter.isHidden()

    assert not hasattr(page, "speech_test_result")
    page._speech_test_microphone()
    assert page.speech_test_button.text() == "Stop test"
    assert meter.state == "listening"
    assert meter.isVisible()
    tester = page._speech_tester
    assert tester is not None
    assert tester.sample_ms == 0
    assert not tester._timer.isActive()

    capture.level_changed.emit(0.6)
    capture.spectrum_changed.emit((0.8, 0.5, 0.2, 0.1, 0.0, 0.0))
    qtbot.waitUntil(lambda: meter.level > 0.2, timeout=1000)
    assert meter.opacity > 0
    assert meter._spectrum == pytest.approx((0.8, 0.5, 0.2, 0.1, 0.0, 0.0))

    page._speech_test_microphone()
    assert page._speech_tester is None
    assert page.speech_test_button.text() == "Test microphone"
    assert meter.state == "idle"
    qtbot.waitUntil(lambda: meter.isHidden(), timeout=1500)


def test_dictation_state_and_levels_drive_the_composer_bars(
        qtbot, profile_home, monkeypatch):
    import skynet.ui.chat.speech as chat_speech_module

    monkeypatch.setattr(
        chat_speech_module, "local_model_loaded", lambda model: True)
    window = _open_chat_window(qtbot, profile_home)
    try:
        for key, value in (
            ("speech_enabled", True),
            ("speech_provider", "local"),
            ("speech_local_model", "base"),
        ):
            window.settings_service.set(key, value, save="none")
        page = window.chat_page_feature
        capture = _FakeCapture()
        page.speech.capture_factory = (
            lambda parent, preferred_device_id="": capture)
        page.speech.start_worker = lambda worker: None
        bars = page.signal_bars

        assert page.mic_button.property("dictateState") == "idle"
        assert bars.isHidden()

        assert page.speech.start() is True
        assert page.mic_button.property("dictateState") == "listening"
        capture.level_changed.emit(0.65)
        qtbot.waitUntil(
            lambda: bars.isVisible() and bars.level > 0.25, timeout=1500)
        assert bars.opacity > 0

        page.speech.toggle()
        assert page.mic_button.property("dictateState") == "idle"
        qtbot.waitUntil(lambda: bars.isHidden(), timeout=2000)
        assert not bars._timer.isActive()
    finally:
        _close_window(qtbot, window)


def test_audio_capture_does_not_reemit_unchanged_silence(qtbot):
    class _FakeIO:
        def __init__(self):
            self.data = b""

        def readAll(self):
            data = self.data
            self.data = b""
            return data

    capture = AudioCapture()
    capture._io = _FakeIO()
    capture._sample_rate = 16000
    capture._channels = 1
    capture._sample_width = 2
    chunks = []
    capture.chunk_ready.connect(chunks.append)
    loud = array.array("h", [10000] * 8000).tobytes()
    silence = b"\x00\x00" * 16000

    capture._io.data = loud
    capture._read_ready()
    capture._emit_chunk()
    assert len(chunks) == 1

    capture._io.data = silence
    capture._read_ready()
    capture._emit_chunk()
    capture._io.data = silence
    capture._read_ready()
    capture._emit_chunk()
    assert len(chunks) == 1

    capture._io.data = loud
    capture._read_ready()
    capture._emit_chunk()
    assert len(chunks) == 2

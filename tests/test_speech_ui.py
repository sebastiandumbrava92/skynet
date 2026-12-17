"""Composer dictation visibility, ordering, and non-clobbering replacement."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QPlainTextEdit, QPushButton

from skynet.ui.chat.speech import SpeechController
from skynet.ui.settings.speech_page import SpeechSettingsPageMixin
from skynet.ui.shared.audio_capture import MicrophoneTester
from skynet.ui.shared.widgets.dictate_button import DictateButton
from skynet.ui.shared.widgets.selectors import Dropdown


class _FakeCapture(QObject):
    chunk_ready = Signal(object)
    pcm_ready = Signal(object)
    failed = Signal(str)
    started = Signal()
    stopped = Signal()
    level_changed = Signal(float)
    speech_state_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.duration = 0.0
        self.start_calls = 0
        self.stop_calls = 0
        self.reset_calls = 0
        self.prime_calls = 0
        self.primed = b""
        self.final_audio = b""
        self.captured_bytes = 0
        self.device_description = "Test microphone"
        self.format_summary = "48000 Hz · 1 channel · 16-bit"
        self.peak_level = 0.0

    def start(self):
        self.start_calls += 1
        return True

    def stop(self):
        self.stop_calls += 1
        return self.final_audio

    def reset_buffer(self):
        self.reset_calls += 1
        self.duration = 0.0

    def prime_buffer(self, pcm):
        self.prime_calls += 1
        self.primed = bytes(pcm)


def _controller(qtbot, *, settings, capture, tasks=None, toasts=None):
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller = SpeechController(
        settings=settings,
        connections=[],
        start_worker=(tasks.append if tasks is not None else lambda worker: None),
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: True,
        show_toast=(
            (lambda *args, **kwargs: toasts.append(args))
            if toasts is not None else None),
    )
    controller.attach(composer, button)
    return controller, composer, button


def test_disabled_speech_has_no_button_and_never_opens_capture(qtbot):
    opened = []
    settings = {"speech_enabled": False}
    controller = SpeechController(
        settings=settings,
        connections=[],
        start_worker=lambda worker: None,
        capture_factory=lambda parent: opened.append(parent),
    )
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller.attach(composer, button)

    assert button.isHidden()
    assert controller.start() is False
    assert opened == []
    assert controller.recording is False


def test_audio_error_values_compare_across_pyside_enum_classes():
    from skynet.ui.shared.audio_capture import AudioCapture

    class ForeignNoError:
        value = 0

    assert AudioCapture._error_value(ForeignNoError()) == 0

    class Error:
        OpenError = type("OpenError", (), {"value": 1})()
        IOError = type("IOError", (), {"value": 2})()
        UnderrunError = type("UnderrunError", (), {"value": 3})()
        FatalError = type("FatalError", (), {"value": 4})()

    class QAudio:
        pass

    QAudio.Error = Error
    assert AudioCapture._error_name(QAudio, ForeignNoError()) == "unknown audio error"
    assert AudioCapture._error_name(QAudio, Error.OpenError) == "Open"


def test_microphone_tester_finishes_after_sample_without_result_payload(qtbot):
    capture = _FakeCapture()
    tester = MicrophoneTester(
        capture_factory=lambda parent, preferred_device_id="": capture,
        preferred_device_id="mic-1",
        sample_ms=20,
    )
    with qtbot.waitSignal(tester.finished, timeout=2000) as blocker:
        tester.test()
    assert blocker.args == []
    assert capture.start_calls == 1
    assert capture.stop_calls == 1
    assert not hasattr(tester, "_error")
    tester.deleteLater()


def test_microphone_tester_can_be_stopped(qtbot):
    capture = _FakeCapture()
    tester = MicrophoneTester(
        capture_factory=lambda parent, preferred_device_id="": capture,
        sample_ms=5000,
    )
    finished = []
    tester.finished.connect(lambda: finished.append(True))
    tester.test()
    tester.cancel()
    assert finished == [True]
    assert capture.stop_calls == 1
    tester.deleteLater()


def test_microphone_tester_persists_until_cancelled(qtbot):
    capture = _FakeCapture()
    tester = MicrophoneTester(
        capture_factory=lambda parent, preferred_device_id="": capture,
        sample_ms=0,
    )
    finished = []
    tester.finished.connect(lambda: finished.append(True))
    tester.test()
    assert tester.sample_ms == 0
    assert not tester._timer.isActive()
    qtbot.wait(350)
    assert finished == []
    assert capture.stop_calls == 0
    tester.cancel()
    assert finished == [True]
    assert capture.stop_calls == 1
    tester.deleteLater()


def test_microphone_tester_polls_level_when_signals_are_sparse(qtbot):
    capture = _FakeCapture()
    tester = MicrophoneTester(
        capture_factory=lambda parent, preferred_device_id="": capture,
        sample_ms=5000,
    )
    tester.test()
    capture.peak_level = 0.4
    with qtbot.waitSignal(tester.level, timeout=1000) as blocker:
        pass
    assert blocker.args[0] >= 0.4
    tester.cancel()
    tester.deleteLater()


def test_microphone_tester_open_failure_finishes_without_result(qtbot):
    class _FailingCapture(_FakeCapture):
        def start(self):
            self.start_calls += 1
            self.failed.emit("The microphone could not be opened (Open).")
            return False

    capture = _FailingCapture()
    tester = MicrophoneTester(
        capture_factory=lambda parent, preferred_device_id="": capture,
        sample_ms=20,
    )
    with qtbot.waitSignal(tester.finished, timeout=2000) as blocker:
        tester.test()
    assert blocker.args == []
    assert capture.stop_calls == 1
    tester.deleteLater()


def test_failed_start_does_not_leave_the_button_checked(qtbot):
    capture = _FakeCapture()
    controller, _composer, button = _controller(
        qtbot,
        settings={"speech_enabled": True, "speech_provider": "google"},
        capture=capture,
    )
    button.setChecked(True)
    assert controller.start() is False
    assert button.isChecked() is False
    assert capture.start_calls == 0


def test_live_transcript_replaces_only_the_dictated_segment(qtbot):
    capture = _FakeCapture()
    settings = {
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "base",
        "speech_dynamic_correct": True,
    }
    controller, composer, button = _controller(
        qtbot, settings=settings, capture=capture)
    composer.setPlainText("Before after")
    cursor = composer.textCursor()
    cursor.setPosition(7)
    composer.setTextCursor(cursor)

    assert controller.start() is True
    controller._replace_segment("hello")
    assert composer.toPlainText() == "Before helloafter"
    controller._replace_segment("hello world")
    assert composer.toPlainText() == "Before hello worldafter"
    controller.stop(final=False)
    assert composer.toPlainText() == "Before hello worldafter"
    assert capture.stop_calls == 1
    assert button.isChecked() is False


def test_starting_dictation_collapses_selection_without_deleting_draft(qtbot):
    capture = _FakeCapture()
    settings = {
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "base",
    }
    controller, composer, _button = _controller(
        qtbot, settings=settings, capture=capture)
    composer.setPlainText("Keep this draft")
    cursor = composer.textCursor()
    cursor.setPosition(5)
    cursor.setPosition(9, QTextCursor.MoveMode.KeepAnchor)
    composer.setTextCursor(cursor)
    assert cursor.selectedText() == "this"

    assert controller.start() is True
    assert composer.toPlainText() == "Keep this draft"
    assert not composer.textCursor().hasSelection()
    assert composer.textCursor().position() == 9
    controller.stop(final=False)
    assert composer.toPlainText() == "Keep this draft"


def test_emoji_transcript_keeps_valid_segment_anchors(qtbot):
    capture = _FakeCapture()
    settings = {
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "base",
    }
    controller, composer, _button = _controller(
        qtbot, settings=settings, capture=capture)
    composer.setPlainText("Before after")
    cursor = composer.textCursor()
    cursor.setPosition(7)
    composer.setTextCursor(cursor)
    assert controller.start() is True

    controller._replace_segment("😀 hi")
    assert composer.toPlainText() == "Before 😀 hiafter"
    controller._replace_segment("done")
    assert composer.toPlainText() == "Before doneafter"
    controller.stop(final=False)


def test_leaving_chat_page_disables_shortcut_and_stops_dictation(qtbot):
    class _Shortcut:
        def __init__(self):
            self.enabled = False

        def setEnabled(self, enabled):
            self.enabled = bool(enabled)

    capture = _FakeCapture()
    shortcut = _Shortcut()
    settings = {
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "base",
    }
    controller, _composer, button = _controller(
        qtbot, settings=settings, capture=capture)
    controller.attach(_composer, button, shortcut)
    assert shortcut.enabled is True
    assert controller.start() is True

    controller.set_page_active(False)
    assert controller.recording is False
    assert capture.stop_calls == 1
    assert shortcut.enabled is False
    assert controller.start() is False
    controller.toggle()
    assert controller.recording is False

    controller.set_page_active(True)
    assert shortcut.enabled is True


def test_local_recording_holds_model_against_deletion(qtbot, monkeypatch):
    import skynet.ui.chat.speech as speech_module

    held = []
    released = []
    monkeypatch.setattr(
        speech_module, "hold_local_model",
        lambda model: held.append(model) or model)
    monkeypatch.setattr(
        speech_module, "release_local_model",
        lambda model: released.append(model))
    capture = _FakeCapture()
    settings = {
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "small",
    }
    controller, _composer, _button = _controller(
        qtbot, settings=settings, capture=capture)
    assert controller.start() is True
    assert held == ["small"]
    controller.stop(final=False)
    assert released == ["small"]


def test_submit_click_stops_recording_even_when_send_fails(
        qtbot, profile_home):
    window = _open_chat_window(qtbot, profile_home)
    page = window.chat_page_feature
    try:
        window.settings_service.set("speech_enabled", True, save="none")
        window.settings_service.set("speech_provider", "local", save="none")
        window.settings_service.set("speech_local_model", "base", save="none")
        capture = _FakeCapture()
        page.speech.capture_factory = (
            lambda parent, preferred_device_id="": capture)
        page.speech.local_model_ready = lambda model: True
        page.speech.start_worker = lambda worker: None
        assert page.speech.start() is True
        assert page.speech.recording is True

        page.composer.setPlainText("hello there")
        assert page.send_button.isEnabled()
        page.send_button.click()

        assert page.speech.recording is False
        assert page.speech.state == "idle"
        assert capture.stop_calls == 1
    finally:
        _close_window(qtbot, window)


def test_submit_cancels_local_model_preparation(qtbot):
    capture = _FakeCapture()
    workers = []
    toasts = []
    controller = SpeechController(
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        connections=[],
        start_worker=workers.append,
        show_toast=lambda *args, **kwargs: toasts.append((args, kwargs)),
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: False,
    )
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller.attach(composer, button)
    assert controller.start() is True
    assert controller.state == "starting"
    prepare_worker = workers[0]

    controller.stop(final=False)

    assert prepare_worker.cancelled is True
    assert controller.state == "idle"
    assert capture.start_calls == 0


def _char_format_at(composer, position):
    cursor = composer.textCursor()
    cursor.setPosition(position)
    cursor.setPosition(position + 1, QTextCursor.MoveMode.KeepAnchor)
    return cursor.charFormat()


def test_live_dictation_is_muted_until_finalized(qtbot):
    from skynet.ui.shared.theme import color

    capture = _FakeCapture()
    settings = {
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "base",
    }
    controller, composer, _button = _controller(
        qtbot, settings=settings, capture=capture)
    composer.setPlainText("Before after")
    cursor = composer.textCursor()
    cursor.setPosition(7)
    composer.setTextCursor(cursor)
    assert controller.start() is True

    controller._replace_segment("live")
    live_format = _char_format_at(composer, 7)
    assert live_format.foreground().color().name() == QColor(color("text_muted")).name()
    assert live_format.foreground().color().alpha() == 180
    assert live_format.hasProperty(QTextCharFormat.Property.ForegroundBrush)

    capture.final_audio = b"wav"
    controller.stop(final=True)
    assert controller.state == "finalizing"
    assert _char_format_at(composer, 7).foreground().color().alpha() == 180
    worker = controller._dispatch_state.worker
    assert worker is not None
    controller._transcribed(worker.request_id, "done")
    assert composer.toPlainText() == "Before doneafter"
    final_format = _char_format_at(composer, 7)
    assert not final_format.hasProperty(QTextCharFormat.Property.ForegroundBrush)


def test_all_rolled_over_dictation_segments_clear_their_muted_format(qtbot):
    capture = _FakeCapture()
    settings = {
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "base",
    }
    controller, composer, _button = _controller(
        qtbot, settings=settings, capture=capture)
    composer.setPlainText("X")
    cursor = composer.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    composer.setTextCursor(cursor)
    assert controller.start() is True

    controller._replace_segment(" first")
    controller._commit_segment()
    controller._replace_segment(" second")
    assert _char_format_at(composer, 1).hasProperty(
        QTextCharFormat.Property.ForegroundBrush)
    assert _char_format_at(composer, 7).hasProperty(
        QTextCharFormat.Property.ForegroundBrush)

    controller.stop(final=False)
    assert composer.toPlainText() == "X first second"
    assert not _char_format_at(composer, 1).hasProperty(
        QTextCharFormat.Property.ForegroundBrush)
    assert not _char_format_at(composer, 7).hasProperty(
        QTextCharFormat.Property.ForegroundBrush)


def test_stale_results_are_discarded(qtbot):
    capture = _FakeCapture()
    settings = {
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "base",
    }
    controller, composer, _button = _controller(
        qtbot, settings=settings, capture=capture)
    assert controller.start() is True
    controller._replace_segment("fresh")
    controller._dispatch_state.active_sequence = 2
    controller._transcribed("1", "stale")
    assert composer.toPlainText() == "fresh"
    controller.stop(final=False)


def test_disabling_speech_stops_an_active_session(qtbot):
    capture = _FakeCapture()
    settings = {
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "base",
    }
    controller, _composer, button = _controller(
        qtbot, settings=settings, capture=capture)
    assert controller.start() is True
    assert controller.recording is True

    settings["speech_enabled"] = False
    controller.sync_enabled()

    assert controller.recording is False
    assert capture.stop_calls == 1
    assert button.isHidden()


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


def test_composer_mic_is_hidden_until_enabled_and_sits_before_send(
        qtbot, profile_home):
    window = _open_chat_window(qtbot, profile_home)
    page = window.chat_page_feature
    try:
        assert page.mic_button.isHidden()
        layout = page.composer_controls_layout
        assert layout.indexOf(page.mic_button) < layout.indexOf(page.send_button)
        assert layout.indexOf(page.send_button) < layout.indexOf(page.stop_button)

        window.settings_service.set("speech_enabled", True, save="none")
        assert not page.mic_button.isHidden()
        assert page.mic_button.toolTip() == "Dictate · Ctrl+Shift+M"
        assert page.speech_shortcut.isEnabled()

        capture = _FakeCapture()
        window.settings_service.set("speech_provider", "local", save="none")
        window.settings_service.set("speech_local_model", "base", save="none")
        page.speech.capture_factory = (
            lambda parent, preferred_device_id="": capture)
        page.speech.local_model_ready = lambda model: True
        page.speech.start_worker = lambda worker: None
        assert page.speech.start() is True
        window.shell_feature.navigate("Dashboard")
        assert not page.speech.recording
        assert capture.stop_calls == 1
        assert not page.speech_shortcut.isEnabled()
        window.shell_feature.navigate("Chat")
        assert page.speech_shortcut.isEnabled()

        window.settings_service.set("speech_enabled", False, save="none")
        assert page.mic_button.isHidden()
    finally:
        _close_window(qtbot, window)


@pytest.mark.slow
def test_speech_settings_tab_toggles_the_composer_mic(qtbot, profile_home):
    window = _open_chat_window(qtbot, profile_home)
    try:
        window.shell_feature.navigate("Settings")
        qtbot.wait(20)
        tabs = window.settings_feature.settings_tabs
        speech_index = next(
            index for index in range(tabs.count())
            if tabs.tabText(index) == "Speech")
        tabs.setCurrentIndex(speech_index)
        qtbot.wait(20)
        page = tabs.currentWidget()
        assert page is not None

        row = window.settings_feature.speech_enabled_row
        assert row.isChecked() is False
        row.setChecked(True)
        assert window.settings.get("speech_enabled") is True
        assert not window.chat_page_feature.mic_button.isHidden()

        combo = window.settings_feature.speech_provider_combo
        combo.setCurrentIndex(combo.findData("local"))
        assert window.settings.get("speech_provider") == "local"
        assert not window.settings_feature.speech_local_model_row.isHidden()
        assert window.settings_feature.speech_connection_row.isHidden()
    finally:
        _close_window(qtbot, window)


class _SpeechSettingsPage(SpeechSettingsPageMixin):
    pass


def test_speech_whisper_download_progresses_and_cancels(qtbot, monkeypatch):
    from PySide6.QtWidgets import QHBoxLayout

    import skynet.ui.settings.speech_page as speech_page_module

    monkeypatch.setattr(
        speech_page_module, "local_whisper_available", lambda: True)
    monkeypatch.setattr(
        speech_page_module, "whisper_model_cached", lambda model: False)
    monkeypatch.setattr(
        speech_page_module, "whisper_model_cache_size", lambda model: 0)
    callbacks = {}
    cancelled_calls = []

    def prepare(model, **kwargs):
        callbacks.update(kwargs)
        return True

    page = _SpeechSettingsPage()
    page.settings = {"speech_enabled": True, "speech_local_model": "small"}
    page.settings_service = _RecordingSettingsService()
    page.actions = SimpleNamespace(
        card_heading=lambda icon_name, title: QHBoxLayout(),
        prepare_local_speech_model=prepare,
        cancel_local_speech_model=lambda: cancelled_calls.append(True) or True,
    )
    card = page._make_speech_local_card()
    qtbot.addWidget(card)

    page._speech_prepare_local_model()
    assert page.speech_download_panel.isHidden() is False
    assert page.speech_prepare_progress.maximum() == 100
    assert page.speech_prepare_progress.value() == 0
    assert page.speech_prepare_progress.width() == 112
    assert page.speech_prepare_progress.height() == 4
    assert page.speech_prepare_percent.text() == "0%"
    assert page.speech_local_model_combo.isEnabled() is False
    assert page.speech_prepare_button.isEnabled() is False

    callbacks["on_status"]("Downloading Whisper 'small' (480 MB)…")
    callbacks["on_progress"](37)
    assert page.speech_download_title.text() == (
        "Downloading Whisper 'small' (480 MB)…")
    assert page.speech_prepare_progress.value() == 37
    assert page.speech_prepare_progress.text() == "37%"
    assert page.speech_prepare_percent.text() == "37%"

    page._speech_cancel_local_model()
    assert cancelled_calls == [True]
    assert page.speech_cancel_button.isEnabled() is False
    assert "Cancelling" in page.speech_download_title.text()

    callbacks["on_cancelled"]()
    assert page.speech_download_panel.isHidden() is True
    assert page.speech_local_status.isHidden() is False
    assert "cancelled" in page.speech_local_status.text().lower()
    assert page.speech_local_model_combo.isEnabled() is True
    assert page.speech_prepare_button.isEnabled() is True


class _RecordingSettingsService:
    def __init__(self):
        self.writes = []

    def set(self, *args, **kwargs):
        self.writes.append((args, kwargs))


def test_speech_microphone_dropdown_lists_and_persists_devices(qtbot, monkeypatch):
    import skynet.ui.settings.speech_page as speech_page_module

    page = _SpeechSettingsPage()
    page.settings = {"speech_enabled": True, "speech_input_device": "built-in-key"}
    page.settings_service = _RecordingSettingsService()
    page.speech_input_device_combo = Dropdown()
    page.speech_input_device_combo.currentIndexChanged.connect(
        page._speech_input_device_changed)
    monkeypatch.setattr(
        speech_page_module, "list_input_devices",
        lambda: [("Built-in Audio Analog Stereo", "built-in-key", True)],
    )

    page._speech_refresh_devices()

    combo = page.speech_input_device_combo
    assert combo.isEditable() is False
    assert [combo.itemText(index) for index in range(combo.count())] == [
        "System default", "Built-in Audio Analog Stereo (default)"]
    assert [combo.itemData(index) for index in range(combo.count())] == [
        "", "built-in-key"]
    assert combo.currentData() == "built-in-key"

    combo.setCurrentIndex(combo.findData(""))
    assert page.settings_service.writes == [
        (("speech_input_device", ""), {"save": "immediate"})]


def test_dictate_button_states_and_motion_policy(qtbot):
    motion = SimpleNamespace(resolved=SimpleNamespace(interface_enabled=True))
    button = DictateButton(icon_size=16, motion=motion)
    qtbot.addWidget(button)
    button.show()
    assert button.objectName() == "dictateButton"
    assert button.isCheckable() is False
    assert button.property("dictateState") == "idle"
    assert button.toolTip() == "Dictate · Ctrl+Shift+M"
    assert button.accessibleName() == "Dictate"
    assert not button._timer.isActive()

    button.set_state("starting")
    assert button.property("dictateState") == "starting"
    assert button.toolTip() == "Starting microphone…"
    assert button.accessibleName() == "Starting microphone"
    assert button._timer.isActive()

    button.set_state("listening")
    assert button.property("dictateState") == "listening"
    assert button.toolTip() == "Stop dictation · Ctrl+Shift+M"
    assert button.accessibleName() == "Stop dictation"
    assert button.isEnabled() is True
    assert not button._timer.isActive()

    button.set_state("finalizing")
    assert button.property("dictateState") == "finalizing"
    assert button.toolTip() == "Finishing dictation…"
    assert button.accessibleName() == "Finishing dictation"
    assert button.isEnabled() is False
    assert button._timer.isActive()

    button.set_state("idle")
    assert button.isEnabled() is True
    assert button.toolTip() == "Dictate · Ctrl+Shift+M"
    assert not button._timer.isActive()
    button.refresh_theme()

    reduced = DictateButton(
        motion=SimpleNamespace(resolved=SimpleNamespace(interface_enabled=False)))
    qtbot.addWidget(reduced)
    reduced.show()
    reduced.set_state("starting")
    assert not reduced._timer.isActive()
    reduced.set_state("finalizing")
    assert not reduced._timer.isActive()


def test_controller_publishes_explicit_dictation_states(qtbot):
    capture = _FakeCapture()
    workers = []
    settings = {
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "base",
    }
    controller, composer, button = _controller(
        qtbot, settings=settings, capture=capture, tasks=workers)
    states = []
    controller.state_changed.connect(states.append)
    assert controller.state == "idle"
    assert button.property("dictateState") == "idle"

    assert controller.start() is True
    assert states == ["starting", "listening"]
    assert controller.state == "listening"
    assert button.property("dictateState") == "listening"
    assert button.toolTip() == "Stop dictation · Ctrl+Shift+M"

    capture.chunk_ready.emit(b"wav")
    assert len(workers) == 1
    controller.stop(final=True)
    assert controller.state == "finalizing"
    assert button.property("dictateState") == "finalizing"
    assert button.isEnabled() is False

    worker = workers[0]
    controller._transcribed(worker.request_id, "done")
    assert states == ["starting", "listening", "finalizing", "idle"]
    assert controller.state == "idle"
    assert composer.toPlainText() == "done"
    assert button.isEnabled() is True
    assert button.property("dictateState") == "idle"


def test_stop_supersedes_inflight_request_with_immediate_final_pass(qtbot):
    from skynet.domain.speech import pcm_to_wav

    capture = _FakeCapture()
    base_audio = pcm_to_wav(b"\x00\x01" * 1600)
    capture.final_audio = pcm_to_wav(b"\x00\x01" * 1600 + b"\x00\x40" * 1600)
    workers = []
    controller, composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
    )
    assert controller.start() is True
    capture.chunk_ready.emit(base_audio)
    assert len(workers) == 1
    live_worker = workers[0]
    assert live_worker.final is False

    controller.stop(final=True)
    assert controller.state == "finalizing"
    assert len(workers) == 2
    final_worker = workers[1]
    assert final_worker.final is True
    assert live_worker.cancelled is True

    controller._transcribed(live_worker.request_id, "stale")
    controller._failed(live_worker.request_id, "old failure")
    controller._finished(live_worker.request_id)
    assert controller.state == "finalizing"
    assert composer.toPlainText() == ""

    controller._transcribed(final_worker.request_id, "done")
    assert controller.state == "idle"
    assert composer.toPlainText() == "done"


def test_stop_reuses_inflight_request_when_no_new_audio_arrived(qtbot):
    capture = _FakeCapture()
    capture.final_audio = b"wav"
    workers = []
    controller, composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
    )
    assert controller.start() is True
    capture.chunk_ready.emit(b"wav")
    assert len(workers) == 1
    worker = workers[0]

    controller.stop(final=True)
    assert controller.state == "finalizing"
    assert len(workers) == 1
    assert worker.cancelled is False

    controller._transcribed(worker.request_id, "done")
    assert controller.state == "idle"
    assert composer.toPlainText() == "done"


def test_stop_skips_final_pass_for_tiny_silent_tail(qtbot):
    from skynet.domain.speech import pcm_to_wav

    capture = _FakeCapture()
    base_pcm = b"\x00\x01" * 1600
    base_audio = pcm_to_wav(base_pcm)
    capture.final_audio = pcm_to_wav(base_pcm + b"\x00\x00" * 800)
    workers = []
    controller, _composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
    )
    assert controller.start() is True
    capture.chunk_ready.emit(base_audio)
    assert len(workers) == 1

    controller.stop(final=True)
    assert controller.state == "finalizing"
    assert len(workers) == 1
    controller._transcribed(workers[0].request_id, "done")
    assert controller.state == "idle"


def test_google_live_dictation_streams_pcm_and_commits_final(qtbot, monkeypatch):
    from skynet.domain.speech import pcm_to_wav
    from skynet.providers import GoogleLiveSpeechWorker

    monkeypatch.setattr(
        "skynet.ui.chat.speech.google_live_available", lambda: True)
    capture = _FakeCapture()
    capture.final_audio = pcm_to_wav(b"\x00\x40" * 1600)
    workers = []
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller = SpeechController(
        settings={
            "speech_enabled": True,
            "speech_provider": "google",
            "speech_connection_id": "g",
            "speech_model": "gemini-transcribe-live-1",
        },
        connections=[{
            "id": "g",
            "name": "Gemini",
            "provider": "Google Gemini",
            "url": "https://generativelanguage.googleapis.com/v1beta/openai/",
            "api_key": "secret",
        }],
        start_worker=workers.append,
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: True,
    )
    controller.attach(composer, button)
    assert controller.start() is True
    assert len(workers) == 1
    worker = workers[0]
    assert isinstance(worker, GoogleLiveSpeechWorker)
    capture.pcm_ready.emit(b"\x00\x40" * 1600)
    assert worker._audio.qsize() == 1

    worker.signals.partial.emit(worker.session_id, "hello")
    assert composer.toPlainText() == "hello"

    controller.stop(final=True)
    assert controller.state == "finalizing"
    assert worker.finished_input is True
    worker.signals.transcribed.emit(worker.session_id, "hello world")
    assert controller.state == "idle"
    assert composer.toPlainText() == "hello world"


def test_google_live_dictation_failure_cleans_up_capture(qtbot, monkeypatch):
    monkeypatch.setattr(
        "skynet.ui.chat.speech.google_live_available", lambda: True)
    capture = _FakeCapture()
    workers = []
    toasts = []
    controller = SpeechController(
        settings={
            "speech_enabled": True,
            "speech_provider": "google",
            "speech_connection_id": "g",
            "speech_model": "gemini-transcribe-live-1",
        },
        connections=[{
            "id": "g",
            "name": "Gemini",
            "provider": "Google Gemini",
            "url": "https://generativelanguage.googleapis.com/v1beta/openai/",
            "api_key": "secret",
        }],
        start_worker=workers.append,
        show_toast=lambda *args, **kwargs: toasts.append(args),
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: True,
    )
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller.attach(composer, button)
    assert controller.start() is True
    worker = workers[0]
    worker.signals.failed.emit(worker.session_id, "live failed")
    assert controller.state == "idle"
    assert capture.stop_calls == 1
    assert "live failed" in toasts[-1][0]


def test_openai_live_dictation_streams_pcm_and_commits_final(
        qtbot, monkeypatch):
    from skynet.domain.speech import pcm_to_wav
    from skynet.providers import OpenAILiveSpeechWorker

    monkeypatch.setattr(
        "skynet.ui.chat.speech.openai_live_available", lambda: True)
    capture = _FakeCapture()
    capture.final_audio = pcm_to_wav(b"\x00\x40" * 1600)
    workers = []
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller = SpeechController(
        settings={
            "speech_enabled": True,
            "speech_provider": "openai",
            "speech_connection_id": "o",
            "speech_model": "gpt-live-transcribe",
        },
        connections=[{
            "id": "o",
            "name": "OpenAI",
            "provider": "OpenAI-compatible",
            "url": "https://api.openai.com/v1",
            "api_key": "secret",
        }],
        start_worker=workers.append,
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: True,
    )
    controller.attach(composer, button)
    assert controller.start() is True
    assert len(workers) == 1
    worker = workers[0]
    assert isinstance(worker, OpenAILiveSpeechWorker)
    capture.pcm_ready.emit(b"\x00\x40" * 1600)
    assert worker._audio.qsize() == 1

    worker.signals.partial.emit(worker.session_id, "hello")
    assert composer.toPlainText() == "hello"

    capture.speech_state_changed.emit(False)
    assert controller._live_commit_timer.isActive()
    assert controller._live_commit_timer.interval() == 200
    controller._commit_streaming_turn()
    assert worker._commit_event.is_set()

    controller.stop(final=True)
    assert controller.state == "finalizing"
    assert worker.finished_input is True
    worker.signals.transcribed.emit(worker.session_id, "hello world")
    assert controller.state == "idle"
    assert composer.toPlainText() == "hello world"


def test_streaming_failure_falls_back_to_standard_transcription(
        qtbot, monkeypatch):
    from skynet.domain.speech import pcm_to_wav
    from skynet.providers import SpeechWorker

    monkeypatch.setattr(
        "skynet.ui.chat.speech.google_live_available", lambda: True)
    capture = _FakeCapture()
    capture.final_audio = pcm_to_wav(b"\x00\x40" * 1600)
    workers = []
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller = SpeechController(
        settings={
            "speech_enabled": True,
            "speech_provider": "google",
            "speech_connection_id": "g",
            "speech_model": "gemini-transcribe-live-1",
        },
        connections=[{
            "id": "g",
            "name": "Gemini",
            "provider": "Google Gemini",
            "url": "https://generativelanguage.googleapis.com/v1beta/openai/",
            "api_key": "secret",
        }],
        start_worker=workers.append,
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: True,
    )
    controller.attach(composer, button)
    assert controller.start() is True
    live_worker = workers[0]
    live_worker.signals.partial.emit(live_worker.session_id, "draft")
    assert composer.toPlainText() == "draft"

    live_worker.signals.failed.emit(live_worker.session_id, "socket lost")
    assert controller.state == "finalizing"
    assert len(workers) == 2
    fallback = workers[1]
    assert isinstance(fallback, SpeechWorker)
    assert fallback.request.model == "gemini-2.5-flash"
    assert fallback.final is True
    assert composer.toPlainText() == "draft"

    fallback.signals.transcribed.emit(
        fallback.request_id, "standard transcript")
    assert controller.state == "idle"
    assert composer.toPlainText() == "standard transcript"


def test_live_final_accuracy_pass_replaces_live_text(qtbot, monkeypatch):
    from skynet.domain.speech import pcm_to_wav
    from skynet.providers import SpeechWorker

    monkeypatch.setattr(
        "skynet.ui.chat.speech.google_live_available", lambda: True)
    capture = _FakeCapture()
    capture.final_audio = pcm_to_wav(b"\x00\x40" * 1600)
    workers = []
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller = SpeechController(
        settings={
            "speech_enabled": True,
            "speech_provider": "google",
            "speech_connection_id": "g",
            "speech_model": "gemini-transcribe-live-1",
            "speech_final_pass": True,
        },
        connections=[{
            "id": "g",
            "name": "Gemini",
            "provider": "Google Gemini",
            "url": "https://generativelanguage.googleapis.com/v1beta/openai/",
            "api_key": "secret",
        }],
        start_worker=workers.append,
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: True,
    )
    controller.attach(composer, button)
    assert controller.start() is True
    live_worker = workers[0]
    live_worker.signals.partial.emit(live_worker.session_id, "live text")
    assert composer.toPlainText() == "live text"

    controller.stop(final=True)
    assert controller.state == "finalizing"
    live_worker.signals.transcribed.emit(
        live_worker.session_id, "live text done")
    assert controller.state == "finalizing"
    assert len(workers) == 2
    polish = workers[1]
    assert isinstance(polish, SpeechWorker)
    assert polish.request.model == "gemini-2.5-flash"
    assert composer.toPlainText() == "live text done"

    polish.signals.transcribed.emit(polish.request_id, "polished text")
    assert controller.state == "idle"
    assert composer.toPlainText() == "polished text"


def test_local_streaming_dictation_routes_pcm_to_streaming_worker(
        qtbot):
    from skynet.domain.speech import pcm_to_wav
    from skynet.providers import LocalStreamingSpeechWorker

    capture = _FakeCapture()
    capture.final_audio = pcm_to_wav(b"\x00\x40" * 1600)
    workers = []
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller = SpeechController(
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
            "speech_local_streaming": True,
        },
        connections=[],
        start_worker=workers.append,
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: True,
    )
    controller.attach(composer, button)
    assert controller.start() is True
    assert len(workers) == 1
    worker = workers[0]
    assert isinstance(worker, LocalStreamingSpeechWorker)
    capture.pcm_ready.emit(b"\x00\x40" * 1600)
    assert worker._audio.qsize() == 1

    controller.stop(final=True)
    assert controller.state == "finalizing"
    assert worker.finished_input is True
    worker.signals.transcribed.emit(worker.session_id, "local streaming")
    assert controller.state == "idle"
    assert composer.toPlainText() == "local streaming"


def test_live_partial_stream_updates_composer_before_final(qtbot):
    capture = _FakeCapture()
    workers = []
    controller, composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
    )
    assert controller.start() is True
    capture.chunk_ready.emit(b"wav")
    worker = workers[0]
    controller._partial(worker.request_id, "hello")
    assert composer.toPlainText() == "hello"
    controller._partial(worker.request_id, "hello world")
    assert composer.toPlainText() == "hello world"
    controller._transcribed(worker.request_id, "hello world!")
    assert composer.toPlainText() == "hello world!"
    controller.stop(final=False)


def test_live_chunk_arriving_during_request_is_coalesced(qtbot):
    capture = _FakeCapture()
    workers = []
    controller, composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
    )
    assert controller.start() is True
    capture.chunk_ready.emit(b"one")
    assert len(workers) == 1
    capture.chunk_ready.emit(b"two")
    capture.chunk_ready.emit(b"three")
    assert len(workers) == 1

    controller._transcribed(workers[0].request_id, "hello")
    assert len(workers) == 2
    assert workers[1].audio == b"three"
    assert workers[1].final is False
    controller._transcribed(workers[1].request_id, "hello world")
    assert composer.toPlainText() == "hello world"
    controller.stop(final=False)


def test_completed_live_request_dispatches_latest_capture_snapshot(qtbot):
    capture = _FakeCapture()
    capture.snapshot = lambda: b"fresh"
    workers = []
    controller, composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
    )
    assert controller.start() is True
    capture.chunk_ready.emit(b"first")
    capture.chunk_ready.emit(b"stale-pending")
    assert len(workers) == 1

    controller._transcribed(workers[0].request_id, "hello")
    assert len(workers) == 2
    assert workers[1].audio == b"fresh"
    controller._transcribed(workers[1].request_id, "hello world")
    assert composer.toPlainText() == "hello world"
    controller.stop(final=False)


def test_audio_capture_default_chunk_interval_is_responsive():
    from skynet.ui.shared.audio_capture import AudioCapture

    capture = AudioCapture()
    assert capture.chunk_ms == 450
    assert AudioCapture._device_buffer_bytes(16_000, 2) == 6_400
    assert AudioCapture._device_buffer_bytes(48_000, 4) == 38_400


def test_audio_capture_meter_processes_canonical_16k_mono(qtbot, monkeypatch):
    import array

    from skynet.ui.shared.audio_capture import AudioCapture

    class _FakeIO:
        def __init__(self):
            self.data = b""

        def readAll(self):
            data = self.data
            self.data = b""
            return data

    capture = AudioCapture()
    capture._io = _FakeIO()
    capture._sample_rate = 48_000
    capture._channels = 2
    capture._sample_width = 2
    values = array.array("h", [9000] * (4800 * 2))
    frame_sizes = []
    original = capture._pcm_voice_energy

    def spy(data):
        frame_sizes.append(len(data))
        return original(data)

    monkeypatch.setattr(capture, "_pcm_voice_energy", spy)
    capture._io.data = values.tobytes()
    capture._read_ready()
    # 0.1 s normalized to 16 kHz mono is five 20 ms frames of 640 bytes each.
    assert frame_sizes == [640, 640, 640, 640, 640]


def test_live_model_falls_back_to_snapshot_without_websockets(
        qtbot, monkeypatch):
    from skynet.providers import SpeechWorker

    monkeypatch.setattr(
        "skynet.ui.chat.speech.google_live_available", lambda: False)
    capture = _FakeCapture()
    workers = []
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller = SpeechController(
        settings={
            "speech_enabled": True,
            "speech_provider": "google",
            "speech_connection_id": "g",
            "speech_model": "gemini-transcribe-live-1",
        },
        connections=[{
            "id": "g",
            "name": "Gemini",
            "provider": "Google Gemini",
            "url": "https://generativelanguage.googleapis.com/v1beta",
            "api_key": "secret",
        }],
        start_worker=workers.append,
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: True,
    )
    controller.attach(composer, button)
    assert controller.start() is True
    capture.chunk_ready.emit(b"wav")
    assert len(workers) == 1
    assert isinstance(workers[0], SpeechWorker)
    assert workers[0].request.model == "gemini-2.5-flash"
    controller.stop(final=False)


def test_live_chunks_update_composer_while_listening(qtbot, monkeypatch):
    import skynet.providers.speech.workers as speech_workers

    responses = iter(["hello", "hello world"])
    monkeypatch.setattr(
        speech_workers,
        "transcribe",
        lambda *args, **kwargs: next(responses),
    )
    capture = _FakeCapture()
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller = SpeechController(
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        connections=[],
        start_worker=lambda worker: QTimer.singleShot(0, worker.run),
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: True,
    )
    controller.attach(composer, button)
    assert controller.start() is True
    assert controller.state == "listening"

    capture.chunk_ready.emit(b"one")
    qtbot.waitUntil(lambda: composer.toPlainText() == "hello", timeout=1000)
    assert controller.state == "listening"

    capture.chunk_ready.emit(b"two")
    qtbot.waitUntil(
        lambda: composer.toPlainText() == "hello world", timeout=1000)
    assert controller.state == "listening"
    controller.stop(final=False)


def test_disabling_speech_cancels_inflight_worker(qtbot):
    capture = _FakeCapture()
    workers = []
    settings = {
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "base",
    }
    controller, _composer, button = _controller(
        qtbot, settings=settings, capture=capture, tasks=workers)
    assert controller.start() is True
    capture.chunk_ready.emit(b"one")
    assert len(workers) == 1
    assert workers[0].cancelled is False

    settings["speech_enabled"] = False
    controller.sync_enabled()

    assert workers[0].cancelled is True
    assert controller.recording is False
    assert button.isHidden()


def test_segment_boundary_preserves_latest_audio_and_commits_segment(qtbot):
    capture = _FakeCapture()
    workers = []
    settings = {
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "base",
    }
    controller, composer, _button = _controller(
        qtbot, settings=settings, capture=capture, tasks=workers)
    composer.setPlainText("Draft: ")
    cursor = composer.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    composer.setTextCursor(cursor)

    assert controller.start() is True
    capture.duration = 30.0
    capture.chunk_ready.emit(b"old-wav")
    assert len(workers) == 1
    assert workers[0].audio == b"old-wav"
    assert workers[0].final is True
    assert capture.reset_calls == 1

    capture.chunk_ready.emit(b"new-wav")
    assert len(workers) == 1
    assert controller._dispatch_state.pending_live == b"new-wav"

    controller._transcribed(workers[0].request_id, "first")
    assert composer.toPlainText() == "Draft: first"
    assert len(workers) == 2
    assert workers[1].audio == b"new-wav"
    assert workers[1].final is False

    controller._transcribed(workers[1].request_id, " second")
    assert composer.toPlainText() == "Draft: first second"
    controller.stop(final=False)


def test_stop_during_segment_rollover_finalizes_both_segments(qtbot):
    capture = _FakeCapture()
    workers = []
    settings = {
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "base",
    }
    controller, composer, _button = _controller(
        qtbot, settings=settings, capture=capture, tasks=workers)
    composer.setPlainText("X")
    cursor = composer.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    composer.setTextCursor(cursor)

    assert controller.start() is True
    capture.duration = 30.0
    capture.chunk_ready.emit(b"old-wav")
    assert len(workers) == 1
    capture.final_audio = b"new-final"
    controller.stop(final=True)
    assert controller.state == "finalizing"
    assert len(workers) == 1
    assert workers[0].cancelled is False
    assert controller._dispatch_state.pending_final_audio == b"new-final"

    controller._transcribed(workers[0].request_id, " one")
    assert composer.toPlainText() == "X one"
    assert len(workers) == 2
    assert workers[1].audio == b"new-final"
    assert workers[1].final is True
    assert controller.state == "finalizing"

    controller._transcribed(workers[1].request_id, " two")
    assert composer.toPlainText() == "X one two"
    assert controller.state == "idle"


def test_recording_has_no_session_limit(qtbot):
    from skynet.ui.shared.audio_capture import AudioCapture

    capture = _FakeCapture()
    workers = []
    settings = {
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "base",
    }
    controller, _composer, _button = _controller(
        qtbot, settings=settings, capture=capture, tasks=workers)
    assert controller.start() is True
    assert not hasattr(AudioCapture, "limit_reached")
    assert not hasattr(controller, "_session_limit_reached")
    capture.duration = 25.0
    capture.chunk_ready.emit(b"chunk")
    assert len(workers) == 1
    assert workers[0].final is False
    assert controller.recording is True
    assert controller.state == "listening"
    controller.stop(final=False)


def test_first_local_use_prepares_model_with_progress_before_recording(qtbot):
    from skynet.providers import WhisperPrepareWorker

    capture = _FakeCapture()
    workers = []
    toasts = []
    controller = SpeechController(
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        connections=[],
        start_worker=workers.append,
        show_toast=lambda *args, **kwargs: toasts.append((args, kwargs)),
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: False,
    )
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller.attach(composer, button)

    assert controller.start() is True
    assert controller.state == "starting"
    assert capture.start_calls == 0
    assert len(workers) == 1
    prepare_worker = workers[0]
    assert isinstance(prepare_worker, WhisperPrepareWorker)

    prepare_worker.signals.status.emit(
        "Downloading Whisper 'base' (~145 MB) from Hugging Face…")
    prepare_worker.signals.progress.emit(37)
    messages = [args[0] for args, _kwargs in toasts]
    assert "Downloading Whisper 'base'… 37%" in messages

    prepare_worker.signals.ready.emit("base")
    assert capture.start_calls == 1
    assert controller.state == "listening"
    assert controller.recording is True
    controller.stop(final=False)


def test_starting_dictation_can_cancel_local_model_preparation(qtbot):
    capture = _FakeCapture()
    workers = []
    toasts = []
    controller = SpeechController(
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        connections=[],
        start_worker=workers.append,
        show_toast=lambda *args, **kwargs: toasts.append((args, kwargs)),
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: False,
    )
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller.attach(composer, button)
    assert controller.start() is True
    assert controller.state == "starting"
    prepare_worker = workers[0]

    controller.toggle()

    assert prepare_worker.cancelled is True
    assert controller.state == "idle"
    assert capture.start_calls == 0
    assert "cancelled" in [args[0] for args, _kwargs in toasts][-1].lower()


def test_disabled_speech_settings_do_not_probe_devices_or_local_models(
        qtbot, monkeypatch):
    from PySide6.QtWidgets import QHBoxLayout

    import skynet.ui.settings.speech_page as speech_page_module

    calls = []
    monkeypatch.setattr(
        speech_page_module, "list_input_devices",
        lambda: calls.append("devices") or [])
    monkeypatch.setattr(
        speech_page_module, "local_whisper_available",
        lambda: calls.append("whisper") or True)
    monkeypatch.setattr(
        speech_page_module, "whisper_model_cached",
        lambda model: calls.append("cached") or False)
    monkeypatch.setattr(
        speech_page_module, "whisper_model_cache_size",
        lambda model: calls.append("size") or 0)
    page = _SpeechSettingsPage()
    page.settings = {
        "speech_enabled": False,
        "speech_provider": "local",
        "speech_local_model": "base",
    }
    page.settings_service = _RecordingSettingsService()
    page.actions = SimpleNamespace(
        card_heading=lambda icon_name, title: QHBoxLayout())
    cards = [
        page._make_speech_master_card(),
        page._make_speech_provider_card(),
        page._make_speech_local_card(),
    ]
    for card in cards:
        qtbot.addWidget(card)

    page._speech_refresh_devices()
    page._speech_refresh_local_status()
    page._speech_update_visibility()

    assert calls == []
    assert not page.speech_input_device_combo.isEnabled()
    assert not page.speech_refresh_devices_button.isEnabled()
    assert not page.speech_test_button.isEnabled()
    assert not page.speech_local_card.isEnabled()
    assert not page.speech_prepare_button.isEnabled()
    assert not page.speech_delete_button.isEnabled()


def test_provider_switch_clears_stale_connection_id(qtbot):
    from PySide6.QtWidgets import QHBoxLayout

    page = _SpeechSettingsPage()
    page.settings = {
        "speech_enabled": True,
        "speech_provider": "openai",
        "speech_connection_id": "google-id",
        "speech_model": "gpt-4o-transcribe",
    }
    page.settings_service = _RecordingSettingsService()
    page.host = SimpleNamespace(connections=[{
        "id": "openai-id",
        "name": "OpenAI",
        "provider": "OpenAI-compatible",
    }])
    page.actions = SimpleNamespace(
        card_heading=lambda icon_name, title: QHBoxLayout())
    card = page._make_speech_provider_card()
    qtbot.addWidget(card)

    page._speech_refresh_connections()

    assert page.speech_connection_combo.currentData() == ""
    assert (("speech_connection_id", ""), {"save": "immediate"}) in (
        page.settings_service.writes)


def test_speech_delete_uses_background_action(qtbot, monkeypatch):
    from PySide6.QtWidgets import QHBoxLayout

    import skynet.ui.settings.speech_page as speech_page_module

    calls = []
    monkeypatch.setattr(
        speech_page_module, "confirm_action",
        lambda *args, **kwargs: True)
    monkeypatch.setattr(
        speech_page_module, "local_whisper_available", lambda: True)
    monkeypatch.setattr(
        speech_page_module, "whisper_model_cached", lambda model: False)
    monkeypatch.setattr(
        speech_page_module, "whisper_model_cache_size", lambda model: 0)
    page = _SpeechSettingsPage()
    page.settings = {
        "speech_enabled": True,
        "speech_local_model": "base",
    }
    page.settings_service = _RecordingSettingsService()
    page.actions = SimpleNamespace(
        card_heading=lambda icon_name, title: QHBoxLayout(),
        delete_local_speech_model=lambda model, on_done=None: (
            calls.append((model, on_done)) or True),
    )
    card = page._make_speech_local_card()
    qtbot.addWidget(card)

    page._speech_delete_local_model()

    assert len(calls) == 1
    model, on_done = calls[0]
    assert model == "base"
    assert page.speech_delete_button.isEnabled() is False
    assert "Deleting" in page.speech_local_status.text()

    on_done(True, "Deleted the Whisper model.")
    assert page.speech_local_status.text() == "Deleted the Whisper model."


def test_transient_live_failure_does_not_toast_while_recording(qtbot):
    capture = _FakeCapture()
    workers = []
    toasts = []
    controller, composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
        toasts=toasts,
    )
    assert controller.start() is True
    capture.chunk_ready.emit(b"wav")
    worker = workers[0]
    controller._failed(
        worker.request_id, "The speech provider is temporarily unavailable.")
    assert controller.state == "listening"
    assert toasts == []

    capture.chunk_ready.emit(b"wav two")
    qtbot.waitUntil(lambda: len(workers) == 2, timeout=1000)
    controller._transcribed(workers[-1].request_id, "hello")
    assert composer.toPlainText() == "hello"
    controller.stop(final=False)


def test_final_failure_still_toasts(qtbot):
    capture = _FakeCapture()
    capture.final_audio = b"final"
    workers = []
    toasts = []
    controller, _composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
        toasts=toasts,
    )
    assert controller.start() is True
    controller.stop(final=True)
    assert controller.state == "finalizing"
    controller._failed(
        workers[0].request_id, "The speech provider is temporarily unavailable.")
    assert controller.state == "idle"
    assert "temporarily unavailable" in toasts[-1][0]


def test_live_deadline_timeout_recovers_with_fresh_snapshot(qtbot):
    capture = _FakeCapture()
    capture.snapshot = lambda: b"fresh"
    workers = []
    controller, composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
    )
    assert controller.start() is True
    capture.chunk_ready.emit(b"first")
    assert len(workers) == 1
    stale = workers[0]
    capture.chunk_ready.emit(b"pending")
    assert controller._dispatch_state.pending_live == b"pending"

    controller._deadline_expired()
    assert stale.cancelled is True
    assert len(workers) == 2
    assert workers[1].audio == b"fresh"
    assert workers[1].final is False
    assert controller._dispatch_state.pending_live == b""

    controller._transcribed(stale.request_id, "stale")
    assert composer.toPlainText() == ""
    controller._transcribed(workers[1].request_id, "fresh text")
    assert composer.toPlainText() == "fresh text"
    controller.stop(final=False)


def test_slow_live_request_is_superseded_after_age_threshold(
        qtbot, monkeypatch):
    import skynet.ui.chat.speech as speech_module

    clock = [100.0]
    monkeypatch.setattr(
        speech_module, "_time", SimpleNamespace(monotonic=lambda: clock[0]))
    capture = _FakeCapture()
    workers = []
    controller, _composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
    )
    assert controller.start() is True
    capture.chunk_ready.emit(b"one")
    stale = workers[0]
    clock[0] += 6.0
    capture.chunk_ready.emit(b"two")
    assert stale.cancelled is True
    assert len(workers) == 2
    assert workers[1].audio == b"two"
    controller._transcribed(stale.request_id, "stale")
    controller._transcribed(workers[1].request_id, "two")
    controller.stop(final=False)


def test_stop_supersedes_stalled_inflight_request_without_new_audio(
        qtbot, monkeypatch):
    import skynet.ui.chat.speech as speech_module

    clock = [100.0]
    monkeypatch.setattr(
        speech_module, "_time", SimpleNamespace(monotonic=lambda: clock[0]))
    capture = _FakeCapture()
    capture.final_audio = b"wav"
    workers = []
    controller, composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
    )
    assert controller.start() is True
    capture.chunk_ready.emit(b"wav")
    stale = workers[0]
    clock[0] += 5.0
    controller.stop(final=True)
    assert stale.cancelled is True
    assert len(workers) == 2
    assert workers[1].final is True
    controller._transcribed(stale.request_id, "stale")
    assert composer.toPlainText() == ""
    controller._transcribed(workers[1].request_id, "done")
    assert controller.state == "idle"
    assert composer.toPlainText() == "done"


def test_segment_boundary_during_inflight_request_cuts_and_retires(qtbot):
    capture = _FakeCapture()
    snap = [b"boundary", b"new-wav"]
    capture.snapshot = lambda: snap[0]
    workers = []
    controller, composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
    )
    assert controller.start() is True
    capture.duration = 20.0
    capture.chunk_ready.emit(b"old-live")
    stale = workers[0]
    capture.duration = 30.0
    capture.chunk_ready.emit(b"overflow")
    assert stale.cancelled is True
    assert len(workers) == 2
    boundary = workers[1]
    assert boundary.final is True
    assert boundary.audio == b"boundary"
    assert capture.reset_calls == 1

    snap[0] = b"new-wav"
    capture.duration = 1.0
    capture.chunk_ready.emit(b"new-wav")
    assert controller._dispatch_state.pending_live == b"new-wav"
    controller._transcribed(stale.request_id, "stale")
    assert composer.toPlainText() == ""
    controller._transcribed(boundary.request_id, "first")
    assert composer.toPlainText() == "first"
    assert len(workers) == 3
    assert workers[2].audio == b"new-wav"
    assert workers[2].final is False
    controller._transcribed(workers[2].request_id, " second")
    assert composer.toPlainText() == "first second"
    controller.stop(final=False)


def test_stable_prefix_commit_after_long_pause_preserves_both_segments(qtbot):
    capture = _FakeCapture()
    capture.snapshot = lambda: b"prefix"
    workers = []
    controller, composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
    )
    composer.setPlainText("X ")
    cursor = composer.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    composer.setTextCursor(cursor)
    assert controller.start() is True
    capture.duration = 4.0
    capture.chunk_ready.emit(b"first-wav")
    controller._transcribed(workers[0].request_id, "five, no, ten")
    assert composer.toPlainText() == "X five, no, ten"

    controller._handle_speech_state(False)
    assert controller._stable_commit_timer.isActive()
    controller._try_commit_stable_prefix()
    assert capture.reset_calls == 1
    assert composer.toPlainText() == "X five, no, ten"
    assert not controller._stable_commit_timer.isActive()

    capture.duration = 1.0
    capture.chunk_ready.emit(b"second-wav")
    assert len(workers) == 2
    assert "five, no, ten" in workers[1].context
    controller._transcribed(workers[1].request_id, " more")
    assert composer.toPlainText() == "X five, no, ten more"
    controller.stop(final=False)


def test_live_partial_cadence_slows_for_long_audio(qtbot, monkeypatch):
    import skynet.ui.chat.speech as speech_module

    clock = [100.0]
    monkeypatch.setattr(
        speech_module, "_time", SimpleNamespace(monotonic=lambda: clock[0]))
    capture = _FakeCapture()
    workers = []
    controller, composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
    )
    assert controller.start() is True
    capture.duration = 6.0
    capture.chunk_ready.emit(b"first")
    assert len(workers) == 1

    clock[0] += 0.1
    controller._transcribed(workers[0].request_id, "hello")
    assert len(workers) == 1

    capture.chunk_ready.emit(b"second")
    assert len(workers) == 1
    assert controller._live_timer.isActive()
    assert controller._dispatch_state.pending_live == b"second"

    clock[0] += 0.8
    controller._dispatch_pending_live()
    assert len(workers) == 2
    assert workers[1].audio == b"second"
    controller._transcribed(workers[1].request_id, "hello world")
    assert composer.toPlainText() == "hello world"
    controller.stop(final=False)


def test_short_pause_keeps_active_segment_correctable(qtbot):
    capture = _FakeCapture()
    workers = []
    controller, composer, _button = _controller(
        qtbot,
        settings={
            "speech_enabled": True,
            "speech_provider": "local",
            "speech_local_model": "base",
        },
        capture=capture,
        tasks=workers,
    )
    assert controller.start() is True
    capture.duration = 2.0
    capture.chunk_ready.emit(b"wav")
    controller._transcribed(workers[0].request_id, "five, no")
    controller._handle_speech_state(False)
    assert not controller._stable_commit_timer.isActive()
    controller._try_commit_stable_prefix()
    assert capture.reset_calls == 0
    controller._handle_speech_state(True)
    controller._replace_segment("ten")
    assert composer.toPlainText() == "ten"
    controller.stop(final=False)


def test_audio_capture_normalizes_48k_stereo_across_packets(qtbot):
    import array
    import io
    import math
    import wave

    from skynet.ui.shared.audio_capture import AudioCapture

    class _FakeIO:
        def __init__(self):
            self.data = b""

        def readAll(self):
            data = self.data
            self.data = b""
            return data

    capture = AudioCapture()
    capture._io = _FakeIO()
    capture._sample_rate = 48_000
    capture._channels = 2
    capture._sample_width = 2
    values = array.array("h")
    for frame in range(24_000):
        sample = int(8000 * math.sin(2 * math.pi * 440 * frame / 48_000))
        values.extend((sample, sample))
    raw = values.tobytes()
    chunks = []
    pcm_chunks = []
    capture.chunk_ready.connect(chunks.append)
    capture.pcm_ready.connect(pcm_chunks.append)
    capture._io.data = raw[: len(raw) // 2]
    capture._read_ready()
    capture._io.data = raw[len(raw) // 2:]
    capture._read_ready()
    assert capture.duration == pytest.approx(0.5, abs=0.01)
    assert sum(len(chunk) for chunk in pcm_chunks) == 16000
    capture._emit_chunk()
    assert len(chunks) == 1
    with wave.open(io.BytesIO(chunks[0]), "rb") as reader:
        assert reader.getnchannels() == 1
        assert reader.getframerate() == 16_000
        assert reader.getsampwidth() == 2
        assert reader.getnframes() == 8000


def test_audio_capture_onset_and_pause_emission_cadence(qtbot, monkeypatch):
    import array

    import skynet.ui.shared.audio_capture as audio_capture_module
    from skynet.ui.shared.audio_capture import AudioCapture

    class _FakeIO:
        def __init__(self):
            self.data = b""

        def readAll(self):
            data = self.data
            self.data = b""
            return data

    clock = [100.0]
    monkeypatch.setattr(
        audio_capture_module, "time",
        SimpleNamespace(monotonic=lambda: clock[0]))
    capture = AudioCapture()
    fake_source = SimpleNamespace(stop=lambda: None, deleteLater=lambda: None)
    capture._source = fake_source
    capture._io = _FakeIO()
    capture._sample_rate = 16_000
    capture._channels = 1
    capture._sample_width = 2
    chunks, states = [], []
    capture.chunk_ready.connect(chunks.append)
    capture.speech_state_changed.connect(states.append)
    quiet = b"\x00\x00" * 800
    loud = array.array("h", [10000] * 800).tobytes()

    for _ in range(2):
        clock[0] += 0.05
        capture._io.data = quiet
        capture._read_ready()
    for _ in range(6):
        clock[0] += 0.05
        capture._io.data = loud
        capture._read_ready()
    assert capture._gate_open is True
    assert states == [True]
    assert capture._bootstrap_timer.isActive()
    assert not capture._timer.isActive()

    capture._bootstrap_emit()
    assert len(chunks) == 1
    assert capture._timer.isActive()
    assert capture._timer.interval() == 450

    for _ in range(40):
        clock[0] += 0.05
        capture._io.data = quiet
        capture._read_ready()
    assert capture._gate_open is False
    assert states == [True, False]
    assert len(chunks) == 1
    assert capture._timer.interval() == 900
    capture._timer.stop()
    capture._bootstrap_timer.stop()


def test_audio_capture_gate_opens_when_speech_starts_near_capture_start(
        qtbot, monkeypatch):
    import array

    import skynet.ui.shared.audio_capture as audio_capture_module
    from skynet.ui.shared.audio_capture import AudioCapture

    class _FakeIO:
        def __init__(self):
            self.data = b""

        def readAll(self):
            data = self.data
            self.data = b""
            return data

    clock = [100.0]
    monkeypatch.setattr(
        audio_capture_module, "time",
        SimpleNamespace(monotonic=lambda: clock[0]))
    capture = AudioCapture()
    capture._source = SimpleNamespace(
        stop=lambda: None, deleteLater=lambda: None)
    capture._io = _FakeIO()
    capture._sample_rate = 16_000
    capture._channels = 1
    capture._sample_width = 2
    quiet = b"\x00\x00" * 800
    loud = array.array("h", [10000] * 800).tobytes()
    clock[0] += 0.05
    capture._io.data = quiet
    capture._read_ready()
    for _ in range(4):
        clock[0] += 0.05
        capture._io.data = loud
        capture._read_ready()
    assert capture._gate_open is True
    capture._timer.stop()
    capture._bootstrap_timer.stop()


def test_audio_capture_gate_opens_for_loud_speech_from_first_frame(
        qtbot, monkeypatch):
    import array

    import skynet.ui.shared.audio_capture as audio_capture_module
    from skynet.ui.shared.audio_capture import AudioCapture

    class _FakeIO:
        def __init__(self):
            self.data = b""

        def readAll(self):
            data = self.data
            self.data = b""
            return data

    clock = [100.0]
    monkeypatch.setattr(
        audio_capture_module, "time",
        SimpleNamespace(monotonic=lambda: clock[0]))
    capture = AudioCapture()
    capture._source = SimpleNamespace(
        stop=lambda: None, deleteLater=lambda: None)
    capture._io = _FakeIO()
    capture._sample_rate = 16_000
    capture._channels = 1
    capture._sample_width = 2
    loud = array.array("h", [10000] * 800).tobytes()
    for _ in range(4):
        clock[0] += 0.05
        capture._io.data = loud
        capture._read_ready()
    assert capture._gate_open is True
    capture._timer.stop()
    capture._bootstrap_timer.stop()


def test_streaming_segment_rollover_bounds_audio_and_commits_text(qtbot, monkeypatch):
    from skynet.domain.speech import pcm_to_wav

    monkeypatch.setattr(
        "skynet.ui.chat.speech.google_live_available", lambda: True)
    capture = _FakeCapture()
    capture.final_audio = pcm_to_wav(b"\x00\x40" * 1600)
    workers = []
    composer = QPlainTextEdit()
    button = QPushButton()
    qtbot.addWidget(composer)
    qtbot.addWidget(button)
    controller = SpeechController(
        settings={
            "speech_enabled": True,
            "speech_provider": "google",
            "speech_connection_id": "g",
            "speech_model": "gemini-transcribe-live-1",
        },
        connections=[{
            "id": "g",
            "name": "Gemini",
            "provider": "Google Gemini",
            "url": "https://generativelanguage.googleapis.com/v1beta/openai/",
            "api_key": "secret",
        }],
        start_worker=workers.append,
        capture_factory=lambda parent: capture,
        local_model_ready=lambda model: True,
    )
    controller.attach(composer, button)
    assert controller.start() is True
    old_worker = workers[0]
    old_worker.signals.partial.emit(old_worker.session_id, "first part")
    assert composer.toPlainText() == "first part"

    capture.duration = 30.0
    capture.pcm_ready.emit(b"tail-pcm")
    assert old_worker.cancelled is True
    assert len(workers) == 2
    new_worker = workers[1]
    assert new_worker.session_id != old_worker.session_id
    assert capture.reset_calls == 1
    assert capture.prime_calls == 1
    assert capture.primed == b"tail-pcm"
    assert new_worker._audio.get_nowait() == b"tail-pcm"

    new_worker.signals.partial.emit(new_worker.session_id, " second part")
    assert composer.toPlainText() == "first part second part"
    controller.stop(final=False)


def test_leaving_speech_tab_cancels_microphone_test():
    from skynet.ui.settings.feature import SettingsFeature

    class Tester:
        def __init__(self):
            self.cancelled = 0

        def cancel(self):
            self.cancelled += 1

    feature = object.__new__(SettingsFeature)
    tester = Tester()
    feature._speech_tester = tester
    feature._settings_tab_built = {"General": True, "Speech": True}
    feature._settings_tab_building = False
    feature.settings_tabs = SimpleNamespace(
        count=lambda: 2,
        tabText=lambda index: ("General", "Speech")[index],
    )
    feature._settings_tab_changed(0)
    assert tester.cancelled == 1

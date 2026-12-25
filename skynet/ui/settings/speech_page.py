"""Settings -> Speech: provider, credentials, microphone, and local Whisper."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.providers import (
    WHISPER_MODEL_SIZES,
    local_whisper_available,
    whisper_model_cache_size,
    whisper_model_cached,
)
from skynet.settings import (
    SPEECH_DEFAULT_MODELS,
    SPEECH_LOCAL_MODELS,
)
from skynet.ui.settings.controls import FeatureToggleRow
from skynet.ui.shared.audio_capture import MicrophoneTester, list_input_devices
from skynet.ui.shared.theme import icon
from skynet.ui.shared.widgets.components import (
    label,
    scrollable,
    section_layout,
    theme_icon_label,
)
from skynet.ui.shared.widgets.confirm_dialog import confirm_action
from skynet.ui.shared.widgets.selectors import Dropdown, compact_dropdown
from skynet.ui.shared.widgets.signal_bars import SignalBars

_SPEECH_PROVIDER_TITLES = (
    ("Google Gemini", "google"),
    ("OpenAI", "openai"),
    ("Local Whisper", "local"),
)
_SPEECH_MODEL_PRESETS = {
    "google": (
        "gemini-transcribe-live-1",
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-2.5-pro",
    ),
    "openai": (
        "gpt-live-transcribe",
        "gpt-4o-transcribe",
        "gpt-4o-mini-transcribe",
        "whisper-1",
    ),
    "local": tuple(SPEECH_LOCAL_MODELS),
}
_LOCAL_MODEL_TITLES = {
    "tiny": "Tiny · fastest",
    "base": "Base · balanced",
    "small": "Small · more accurate",
    "medium": "Medium · slower",
    "large-v3": "Large v3 · highest accuracy",
}
_SPEECH_FIELD_LABEL_WIDTH = 112


def _speech_field_label(text):
    widget = QLabel(str(text))
    widget.setObjectName("speechFieldLabel")
    widget.setFixedWidth(_SPEECH_FIELD_LABEL_WIDTH)
    widget.setAlignment(
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    return widget


def _speech_field_control(control):
    if isinstance(control, QComboBox):
        return compact_dropdown(control)
    control.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return control


class SpeechSettingsPageMixin:
    """Build and drive the Speech tab of Settings."""

    settings: dict

    def _make_speech_page(self):
        page, page_layout = self.actions.page_container()
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        page_layout.addWidget(scrollable(content), 1)
        layout.addWidget(self._make_speech_master_card())
        layout.addWidget(self._make_speech_provider_card())
        layout.addWidget(self._make_speech_local_card())
        layout.addStretch(1)
        self._speech_initialize()
        return page

    def _make_speech_master_card(self):
        card = QFrame()
        card.setProperty("last", True)
        body = section_layout(card)
        body.addLayout(self.actions.card_heading("mic", "Speech input"))
        self.speech_enabled_row = FeatureToggleRow(
            "mic", "Enable speech-to-text",
            "Adds a microphone to the composer. Off by default; no microphone "
            "or model is loaded until you start dictating.",
            checked=bool(self.settings.get("speech_enabled", False)))
        self.speech_enabled_row.toggled.connect(self._speech_enabled_changed)
        body.addWidget(self.speech_enabled_row)
        self.speech_disabled_hint = label(
            "Speech is off. The composer has no microphone and no audio or "
            "speech model is initialized.", muted=True)
        self.speech_disabled_hint.setWordWrap(True)
        body.addWidget(self.speech_disabled_hint)

        device_row = QHBoxLayout()
        device_row.setSpacing(10)
        device_row.addWidget(_speech_field_label("Microphone"))
        self.speech_input_device_combo = Dropdown()
        self.speech_input_device_combo.setAccessibleName("Microphone input device")
        self.speech_input_device_combo.currentIndexChanged.connect(
            self._speech_input_device_changed)
        device_row.addWidget(
            _speech_field_control(self.speech_input_device_combo))
        self.speech_refresh_devices_button = QPushButton("Refresh")
        self.speech_refresh_devices_button.setObjectName("quiet")
        self.speech_refresh_devices_button.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.speech_refresh_devices_button.clicked.connect(
            self._speech_refresh_devices)
        device_row.addWidget(self.speech_refresh_devices_button)
        device_row.addStretch(1)
        body.addLayout(device_row)

        test_row = QHBoxLayout()
        test_row.setSpacing(12)
        self.speech_test_button = QPushButton("Test microphone")
        self.speech_test_button.setIcon(icon("mic", None, 14))
        self.speech_test_button.clicked.connect(self._speech_test_microphone)
        test_row.addWidget(self.speech_test_button)
        self.speech_test_meter = SignalBars(
            card, motion=getattr(self, "motion", None))
        test_row.addWidget(
            self.speech_test_meter, 0, Qt.AlignmentFlag.AlignVCenter)
        test_row.addStretch(1)
        body.addLayout(test_row)
        self._speech_tester = None
        return card

    def _make_speech_provider_card(self):
        self.speech_provider_card = QFrame()
        body = section_layout(self.speech_provider_card)
        body.addLayout(self.actions.card_heading("globe", "Transcription"))
        body.addWidget(label(
            "Cloud providers use an existing connection, so API keys stay in "
            "the normal keyring and transport policy.", muted=True))

        provider_row = QHBoxLayout()
        provider_row.setSpacing(10)
        provider_row.addWidget(_speech_field_label("Provider"))
        self.speech_provider_combo = Dropdown()
        self.speech_provider_combo.setAccessibleName("Speech provider")
        for title, value in _SPEECH_PROVIDER_TITLES:
            self.speech_provider_combo.addItem(title, value)
        current_provider = self.settings.get("speech_provider", "google")
        self.speech_provider_combo.setCurrentIndex(
            max(0, self.speech_provider_combo.findData(current_provider)))
        self.speech_provider_combo.currentIndexChanged.connect(
            self._speech_provider_changed)
        provider_row.addWidget(
            _speech_field_control(self.speech_provider_combo))
        provider_row.addStretch(1)
        body.addLayout(provider_row)

        self.speech_connection_row = QWidget()
        connection_row = QHBoxLayout(self.speech_connection_row)
        connection_row.setContentsMargins(0, 0, 0, 0)
        connection_row.setSpacing(10)
        connection_row.addWidget(_speech_field_label("Connection"))
        self.speech_connection_combo = QComboBox()
        self.speech_connection_combo.setAccessibleName("Speech connection")
        self.speech_connection_combo.currentIndexChanged.connect(
            self._speech_connection_changed)
        connection_row.addWidget(
            _speech_field_control(self.speech_connection_combo))
        connection_row.addStretch(1)
        body.addWidget(self.speech_connection_row)

        self.speech_model_row = QWidget()
        model_row = QHBoxLayout(self.speech_model_row)
        model_row.setContentsMargins(0, 0, 0, 0)
        model_row.setSpacing(10)
        model_row.addWidget(_speech_field_label("Model"))
        self.speech_model_combo = QComboBox()
        self.speech_model_combo.setEditable(True)
        self.speech_model_combo.setAccessibleName("Speech model")
        self.speech_model_combo.currentTextChanged.connect(
            self._speech_model_changed)
        model_row.addWidget(_speech_field_control(self.speech_model_combo))
        model_row.addStretch(1)
        body.addWidget(self.speech_model_row)

        self.speech_dynamic_row = FeatureToggleRow(
            "zap", "Dynamic correction",
            "Strip filler words. On cloud providers, also resolve false "
            "starts and self-corrections and apply natural punctuation.",
            checked=bool(self.settings.get("speech_dynamic_correct", True)))
        self.speech_dynamic_row.toggled.connect(self._speech_dynamic_changed)
        body.addWidget(self.speech_dynamic_row)

        self.speech_final_pass_row = FeatureToggleRow(
            "refresh", "Final accuracy pass",
            "After live cloud dictation stops, re-transcribe the completed "
            "audio with the standard model. Uses one extra request.",
            checked=bool(self.settings.get("speech_final_pass", False)))
        self.speech_final_pass_row.toggled.connect(
            self._speech_final_pass_changed)
        body.addWidget(self.speech_final_pass_row)
        return self.speech_provider_card

    def _make_speech_local_card(self):
        self.speech_local_card = QFrame()
        body = section_layout(self.speech_local_card)
        body.addLayout(self.actions.card_heading("layers", "Local Whisper"))

        self.speech_local_model_row = QWidget()
        local_row = QHBoxLayout(self.speech_local_model_row)
        local_row.setContentsMargins(0, 0, 0, 0)
        local_row.setSpacing(10)
        local_row.addWidget(_speech_field_label("Whisper model"))
        self.speech_local_model_combo = Dropdown()
        self.speech_local_model_combo.setAccessibleName("Local Whisper model")
        for value in SPEECH_LOCAL_MODELS:
            size = WHISPER_MODEL_SIZES.get(value, "")
            title = _LOCAL_MODEL_TITLES.get(value, value)
            self.speech_local_model_combo.addItem(
                f"{title} · {size}" if size else title, value)
        current_local = self.settings.get("speech_local_model", "base")
        self.speech_local_model_combo.setCurrentIndex(
            max(0, self.speech_local_model_combo.findData(current_local)))
        self.speech_local_model_combo.currentIndexChanged.connect(
            self._speech_local_model_changed)
        local_row.addWidget(
            _speech_field_control(self.speech_local_model_combo))
        self.speech_prepare_button = QPushButton("Prepare model")
        self.speech_prepare_button.setObjectName("quiet")
        self.speech_prepare_button.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.speech_prepare_button.clicked.connect(
            self._speech_prepare_local_model)
        local_row.addWidget(self.speech_prepare_button)
        self.speech_delete_button = QPushButton("Delete model")
        self.speech_delete_button.setObjectName("quiet")
        self.speech_delete_button.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.speech_delete_button.setIcon(icon("trash", None, 14))
        self.speech_delete_button.clicked.connect(
            self._speech_delete_local_model)
        local_row.addWidget(self.speech_delete_button)
        local_row.addStretch(1)
        body.addWidget(self.speech_local_model_row)
        self.speech_local_status = label("", muted=True)
        self.speech_local_status.setWordWrap(True)
        body.addWidget(self.speech_local_status)

        self.speech_download_panel = QFrame()
        self.speech_download_panel.setObjectName("speechDownloadPanel")
        download_layout = QVBoxLayout(self.speech_download_panel)
        download_layout.setContentsMargins(0, 2, 0, 2)
        download_layout.setSpacing(8)
        download_header = QHBoxLayout()
        download_header.setSpacing(8)
        self.speech_download_icon = theme_icon_label(
            "download", 15, "text_muted", 1.0)
        self.speech_download_icon.setObjectName("speechDownloadIcon")
        self.speech_download_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.speech_download_icon.setFixedSize(16, 16)
        download_header.addWidget(self.speech_download_icon)
        self.speech_download_title = QLabel("")
        self.speech_download_title.setObjectName("speechDownloadTitle")
        self.speech_download_title.setWordWrap(True)
        download_header.addWidget(self.speech_download_title, 1)
        download_layout.addLayout(download_header)

        progress_row = QHBoxLayout()
        progress_row.setContentsMargins(2, 0, 2, 0)
        progress_row.setSpacing(7)
        self.speech_prepare_percent = QLabel("0%")
        self.speech_prepare_percent.setObjectName("speechDownloadPercent")
        self.speech_prepare_percent.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        progress_row.addWidget(
            self.speech_prepare_percent, 0, Qt.AlignmentFlag.AlignVCenter)
        self.speech_prepare_progress = QProgressBar()
        self.speech_prepare_progress.setObjectName("speechPrepareProgress")
        self.speech_prepare_progress.setRange(0, 100)
        self.speech_prepare_progress.setValue(0)
        self.speech_prepare_progress.setFormat("%p%")
        self.speech_prepare_progress.setTextVisible(False)
        self.speech_prepare_progress.setFixedSize(112, 4)
        self.speech_prepare_progress.setAccessibleName("Whisper download progress")
        progress_row.addWidget(
            self.speech_prepare_progress, 0, Qt.AlignmentFlag.AlignVCenter)
        self.speech_cancel_button = QPushButton("Cancel")
        self.speech_cancel_button.setObjectName("speechCancelButton")
        self.speech_cancel_button.setIcon(icon("x", None, 12))
        self.speech_cancel_button.setAccessibleName("Cancel Whisper download")
        self.speech_cancel_button.clicked.connect(
            self._speech_cancel_local_model)
        progress_row.addWidget(
            self.speech_cancel_button, 0, Qt.AlignmentFlag.AlignVCenter)
        progress_row.addStretch(1)
        download_layout.addLayout(progress_row)
        self.speech_download_panel.hide()
        body.addWidget(self.speech_download_panel)

        self.speech_local_streaming_row = FeatureToggleRow(
            "refresh", "Incremental local streaming",
            "Commit speech at pauses and decode only the recent window for "
            "live previews. Stop still transcribes the full current phrase.",
            checked=bool(self.settings.get("speech_local_streaming", True)))
        self.speech_local_streaming_row.toggled.connect(
            self._speech_local_streaming_changed)
        body.addWidget(self.speech_local_streaming_row)

        self.speech_local_note = label(
            "Preparation downloads the model from Hugging Face and keeps it "
            "on this machine. The first recording can take several minutes. "
            "Skynet never uploads the audio.",
            muted=True)
        self.speech_local_note.setWordWrap(True)
        body.addWidget(self.speech_local_note)

        self._speech_prepared_model = None
        self._speech_preparing_model = None
        self._speech_prepare_cancelling = False
        self._speech_deleting_model = None
        return self.speech_local_card

    # -- state -----------------------------------------------------------

    def _speech_provider(self) -> str:
        value = self.speech_provider_combo.currentData()
        return str(value or "google")

    def _speech_enabled(self) -> bool:
        row = getattr(self, "speech_enabled_row", None)
        if row is not None:
            return bool(row.isChecked())
        return bool(self.settings.get("speech_enabled", False))

    def _speech_refresh_devices(self, *_args):
        current = str(self.settings.get("speech_input_device", "") or "")
        devices = list_input_devices() if self._speech_enabled() else []
        self.speech_input_device_combo.blockSignals(True)
        self.speech_input_device_combo.clear()
        self.speech_input_device_combo.addItem("System default", "")
        for description, key, is_default in devices:
            suffix = " (default)" if is_default else ""
            self.speech_input_device_combo.addItem(description + suffix, key)
        index = self.speech_input_device_combo.findData(current)
        self.speech_input_device_combo.setCurrentIndex(max(0, index))
        self.speech_input_device_combo.blockSignals(False)

    def _speech_input_device_changed(self, _index):
        value = self.speech_input_device_combo.currentData() or ""
        self.settings_service.set(
            "speech_input_device", str(value), save="immediate")

    def cancel_speech_microphone_test(self):
        """Stop a running visual microphone test, releasing the input device."""
        tester = getattr(self, "_speech_tester", None)
        if tester is not None:
            tester.cancel()

    def _speech_test_microphone(self):
        if self._speech_tester is not None:
            self._speech_tester.cancel()
            return
        if not self._speech_enabled():
            return
        self.speech_test_button.setEnabled(True)
        self.speech_test_button.setText("Stop test")
        self.speech_input_device_combo.setEnabled(False)
        self.speech_refresh_devices_button.setEnabled(False)
        self.speech_test_meter.set_state("listening")
        self.speech_test_meter.set_level(0.0)
        self.speech_test_meter.set_spectrum(())
        device_id = self.speech_input_device_combo.currentData() or ""
        tester = MicrophoneTester(
            self.speech_test_button,
            preferred_device_id=str(device_id),
            sample_ms=0,
        )
        tester.level.connect(self._speech_test_level)
        tester.spectrum_changed.connect(self.speech_test_meter.set_spectrum)
        tester.finished.connect(self._speech_test_finished)
        self._speech_tester = tester
        tester.test()

    def _speech_test_level(self, value):
        self.speech_test_meter.set_level(max(0.0, min(1.0, float(value))))

    def _speech_test_finished(self):
        enabled = self._speech_enabled()
        self.speech_test_button.setEnabled(enabled)
        self.speech_test_button.setText("Test microphone")
        self.speech_input_device_combo.setEnabled(enabled)
        self.speech_refresh_devices_button.setEnabled(enabled)
        self.speech_test_meter.set_state("idle")
        tester, self._speech_tester = self._speech_tester, None
        if tester is not None:
            tester.deleteLater()

    def _speech_connections_for(self, provider: str):
        host = getattr(self, "host", None)
        connections = host.connections if host is not None else []
        if provider == "google":
            return [p for p in connections
                    if isinstance(p, dict) and p.get("provider") == "Google Gemini"]
        if provider == "openai":
            return [p for p in connections
                    if isinstance(p, dict)
                    and p.get("provider") == "OpenAI-compatible"]
        return []

    def _speech_refresh_connections(self):
        provider = self._speech_provider()
        self.speech_connection_combo.blockSignals(True)
        self.speech_connection_combo.clear()
        choices = self._speech_connections_for(provider)
        self.speech_connection_combo.addItem("Select a connection…", "")
        for profile in choices:
            self.speech_connection_combo.addItem(
                f"{profile.get('name', 'Unnamed')} · {profile.get('provider', '')}",
                profile.get("id", ""))
        current = str(self.settings.get("speech_connection_id", "") or "")
        index = self.speech_connection_combo.findData(current)
        if index >= 0:
            self.speech_connection_combo.setCurrentIndex(index)
        else:
            self.speech_connection_combo.setCurrentIndex(0)
            if current:
                service = getattr(self, "settings_service", None)
                if service is not None:
                    service.set(
                        "speech_connection_id", "", save="immediate")
                else:
                    self.settings["speech_connection_id"] = ""
        self.speech_connection_combo.blockSignals(False)

    def _speech_refresh_models(self):
        provider = self._speech_provider()
        current = str(self.settings.get("speech_model", "") or "")
        self.speech_model_combo.blockSignals(True)
        self.speech_model_combo.clear()
        presets = _SPEECH_MODEL_PRESETS.get(provider, ())
        self.speech_model_combo.addItems(list(presets))
        if current and current not in presets:
            self.speech_model_combo.addItem(current)
        default = str(SPEECH_DEFAULT_MODELS.get(provider, ""))
        self.speech_model_combo.setCurrentText(current or default)
        self.speech_model_combo.blockSignals(False)

    def _speech_update_visibility(self):
        enabled = self.speech_enabled_row.isChecked()
        provider = self._speech_provider()
        local = provider == "local"
        if not enabled and self._speech_tester is not None:
            self._speech_tester.cancel()
        testing = self._speech_tester is not None
        self.speech_provider_card.setEnabled(enabled)
        self.speech_local_card.setVisible(local)
        self.speech_local_card.setEnabled(enabled and local)
        self.speech_disabled_hint.setVisible(not enabled)
        self.speech_input_device_combo.setEnabled(enabled and not testing)
        self.speech_refresh_devices_button.setEnabled(enabled and not testing)
        self.speech_test_button.setEnabled(enabled)
        self.speech_connection_row.setVisible(enabled and not local)
        self.speech_model_row.setVisible(enabled and not local)
        self.speech_local_model_row.setVisible(local)
        self.speech_local_note.setVisible(local)
        self.speech_final_pass_row.setVisible(not local)
        self.speech_final_pass_row.setEnabled(enabled and not local)
    def _speech_enabled_changed(self, enabled):
        self.settings_service.set(
            "speech_enabled", bool(enabled), save="immediate")
        if enabled:
            self._speech_refresh_devices()
            if self._speech_provider() == "local":
                self._speech_refresh_local_status()
        self._speech_update_visibility()

    def _speech_provider_changed(self, _index):
        provider = self._speech_provider()
        self.settings_service.set(
            "speech_provider", provider, save="immediate")
        default = str(SPEECH_DEFAULT_MODELS.get(provider, ""))
        if default:
            self.settings_service.set(
                "speech_model", default, save="immediate")
        self._speech_refresh_connections()
        self._speech_refresh_models()
        if provider == "local":
            self._speech_refresh_local_status()
        self._speech_update_visibility()

    def _speech_connection_changed(self, _index):
        value = self.speech_connection_combo.currentData() or ""
        self.settings_service.set(
            "speech_connection_id", str(value), save="immediate")

    def _speech_model_changed(self, text):
        text = str(text or "").strip()
        if text:
            self.settings_service.set(
                "speech_model", text, save="debounced", delay_ms=350)
        self._speech_update_visibility()

    def _speech_dynamic_changed(self, enabled):
        self.settings_service.set(
            "speech_dynamic_correct", bool(enabled), save="immediate")
        self._speech_update_visibility()

    def _speech_final_pass_changed(self, enabled):
        self.settings_service.set(
            "speech_final_pass", bool(enabled), save="immediate")
        self._speech_update_visibility()

    def _speech_local_streaming_changed(self, enabled):
        self.settings_service.set(
            "speech_local_streaming", bool(enabled), save="immediate")
        self._speech_update_visibility()

    def _speech_local_model_changed(self, _index):
        value = self.speech_local_model_combo.currentData() or "base"
        self.settings_service.set(
            "speech_local_model", str(value), save="immediate")
        self._speech_refresh_local_status()

    def _speech_refresh_local_status(self):
        model = self.speech_local_model_combo.currentData() or "base"
        size = WHISPER_MODEL_SIZES.get(model, "")
        if not self._speech_enabled():
            self.speech_local_status.setText(
                "Enable speech-to-text to download or manage local Whisper "
                "models.")
            self.speech_prepare_button.setEnabled(False)
            self.speech_delete_button.setEnabled(False)
            return
        if not local_whisper_available():
            self.speech_local_status.setText(
                "faster-whisper is not installed. Install the speech extra: "
                "pip install \"skynet-agent-console[speech]\"")
            self.speech_prepare_button.setEnabled(False)
            self.speech_delete_button.setEnabled(False)
            return
        preparing = self._speech_preparing_model is not None
        deleting = self._speech_deleting_model is not None
        self.speech_prepare_button.setEnabled(not preparing and not deleting)
        cached = whisper_model_cached(model)
        cache_size = whisper_model_cache_size(model)
        self.speech_delete_button.setEnabled(
            (cached or cache_size > 0) and not preparing and not deleting)
        if getattr(self, "_speech_prepared_model", None) == model:
            self.speech_local_status.setText(
                f"Whisper '{model}' is ready in this session.")
            return
        if cached:
            actual = (f" ({cache_size / 1_000_000:.0f} MB on disk)"
                      if cache_size else "")
            self.speech_local_status.setText(
                f"Whisper '{model}' is downloaded{actual}. Click Prepare model "
                "to load it, or delete it to reclaim disk space.")
            return
        if cache_size:
            self.speech_local_status.setText(
                f"Whisper '{model}'" + (f" ({size})" if size else "")
                + " has an incomplete download. Click Prepare model to resume "
                "it, or Delete model to remove the partial files.")
            return
        self.speech_local_status.setText(
            f"Whisper '{model}'" + (f" ({size})" if size else "")
            + " is not downloaded. Click Prepare model, or start dictating; "
            "the first use downloads it and reports progress here.")

    def _speech_prepare_local_model(self):
        model = self.speech_local_model_combo.currentData() or "base"
        self._speech_prepared_model = None
        self._speech_preparing_model = model
        self._speech_prepare_cancelling = False
        self.speech_local_model_combo.setEnabled(False)
        self.speech_prepare_button.setEnabled(False)
        self.speech_delete_button.setEnabled(False)
        self.speech_prepare_button.setText("Preparing…")
        self._speech_show_prepare_panel(
            f"Preparing Whisper '{model}'…")
        action = getattr(self.actions, "prepare_local_speech_model", None)
        started = False
        if callable(action):
            started = action(
                model,
                on_status=self._speech_prepare_status,
                on_progress=self._speech_prepare_progress_changed,
                on_done=self._speech_prepare_done,
                on_cancelled=self._speech_prepare_cancelled,
            )
        if not started:
            self._speech_prepare_done(
                False, "Whisper preparation is already running or unavailable.")

    def _speech_delete_local_model(self):
        if getattr(self, "_speech_deleting_model", None) is not None:
            return
        model = self.speech_local_model_combo.currentData() or "base"
        parent = getattr(self, "parent", None) or self
        if not confirm_action(
            parent,
            "Delete Whisper model?",
            f"Remove the downloaded Whisper '{model}' model from the Hugging "
            "Face cache? You can download it again later.",
            confirm_text="Delete",
            cancel_text="Cancel",
            tone="danger",
            icon_name="trash",
        ):
            return
        self._speech_deleting_model = model
        self.speech_delete_button.setEnabled(False)
        self.speech_prepare_button.setEnabled(False)
        self.speech_local_status.setText(f"Deleting Whisper '{model}'…")
        action = getattr(self.actions, "delete_local_speech_model", None)
        started = False
        if callable(action):
            started = action(model, on_done=self._speech_delete_done)
        if not started:
            self._speech_delete_done(
                False, "Whisper model deletion is already running or unavailable.")

    def _speech_delete_done(self, ok, message):
        self._speech_deleting_model = None
        if ok:
            self._speech_prepared_model = None
        self._speech_refresh_local_status()
        self.speech_local_status.setText(str(message))

    def _speech_show_prepare_panel(self, title):
        self.speech_local_status.hide()
        self.speech_download_title.setText(str(title))
        self.speech_prepare_progress.setRange(0, 100)
        self.speech_prepare_progress.setValue(0)
        self.speech_prepare_percent.setText("0%")
        self.speech_cancel_button.setEnabled(True)
        self.speech_cancel_button.setText("Cancel")
        self.speech_cancel_button.setIcon(icon("x", None, 12))
        self.speech_download_panel.show()

    def _speech_hide_prepare_panel(self):
        self.speech_download_panel.hide()
        self.speech_local_status.show()
        self.speech_local_model_combo.setEnabled(True)
        self.speech_prepare_button.setEnabled(True)
        self.speech_prepare_button.setText("Prepare model")
        self.speech_cancel_button.setEnabled(True)
        self.speech_cancel_button.setText("Cancel")
        self.speech_cancel_button.setIcon(icon("x", None, 12))

    def _speech_prepare_status(self, message):
        if getattr(self, "_speech_prepare_cancelling", False):
            return
        self.speech_download_title.setText(str(message))

    def _speech_prepare_progress_changed(self, value):
        if getattr(self, "_speech_prepare_cancelling", False):
            return
        percent = max(0, min(100, int(value)))
        self.speech_prepare_progress.setValue(percent)
        self.speech_prepare_percent.setText(f"{percent}%")

    def _speech_cancel_local_model(self):
        model = getattr(self, "_speech_preparing_model", None)
        if model is None or getattr(self, "_speech_prepare_cancelling", False):
            return
        self._speech_prepare_cancelling = True
        self.speech_cancel_button.setEnabled(False)
        self.speech_cancel_button.setText("Cancelling…")
        self.speech_download_title.setText(
            f"Cancelling Whisper '{model}' download…")
        action = getattr(self.actions, "cancel_local_speech_model", None)
        result = action() if callable(action) else False
        if result is False:
            self._speech_prepare_cancelling = False
            self.speech_cancel_button.setEnabled(True)
            self.speech_cancel_button.setText("Cancel")
            self.speech_download_title.setText(
                f"Could not cancel Whisper '{model}'. Try again.")

    def _speech_prepare_done(self, ok, message):
        model = getattr(self, "_speech_preparing_model", None)
        self._speech_preparing_model = None
        self._speech_prepare_cancelling = False
        self._speech_hide_prepare_panel()
        if ok:
            self._speech_prepared_model = model
        self._speech_refresh_local_status()
        if ok:
            self.speech_local_status.setText(str(message))
            return
        self.speech_local_status.setText(
            str(message) + " Check the network and disk space, then retry.")

    def _speech_prepare_cancelled(self):
        self._speech_preparing_model = None
        self._speech_prepare_cancelling = False
        self._speech_prepared_model = None
        self._speech_hide_prepare_panel()
        self._speech_refresh_local_status()
        self.speech_local_status.setText(
            "Whisper download cancelled. Partial files are kept so you can "
            "resume the download later.")

    def _speech_initialize(self):
        self._speech_refresh_devices()
        self._speech_refresh_connections()
        self._speech_refresh_models()
        self._speech_refresh_local_status()
        self._speech_update_visibility()

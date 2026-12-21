"""Full-context preview studio for Settings -> Animations."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.settings.motion_samples import (
    DEFAULT_SCENARIO,
    SAMPLES,
    SCENARIO_CHOICES,
)
from skynet.ui.shared.motion import MotionDirector
from skynet.ui.shared.widgets.components import label
from skynet.ui.shared.widgets.markdown import MarkdownView
from skynet.ui.shared.widgets.selectors import Dropdown

_STREAM_TICK_MS = 55
_FINISH_DELAY_MS = 850


class MotionStudio(QWidget):
    """Play the selected flow on a representative assistant response."""

    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.director = MotionDirector(self, settings={})
        self._policy = self.director.resolved
        self._scenario = DEFAULT_SCENARIO
        self._chunks: list[str] = []
        self._chunk_index = 0
        self._text = ""
        self._token = "settings:preview:studio"
        self._stream_timer = QTimer(self)
        self._stream_timer.setInterval(_STREAM_TICK_MS)
        self._stream_timer.timeout.connect(self._tick_stream)
        self._finish_timer = QTimer(self)
        self._finish_timer.setSingleShot(True)
        self._finish_timer.timeout.connect(self._finish_playback)
        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(40)
        self._progress_timer.timeout.connect(self._tick_progress)

        shell = QFrame(self)
        shell.setObjectName("motionStudio")
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(14, 12, 14, 12)
        shell_layout.setSpacing(8)
        header = QHBoxLayout()
        header.addWidget(label("Assistant", "motionStudioTitle"))
        header.addStretch(1)
        self.scenario_combo = Dropdown()
        self.scenario_combo.setAccessibleName("Preview scenario")
        for title, key in SCENARIO_CHOICES:
            self.scenario_combo.addItem(title, key)
        index = self.scenario_combo.findData(self._scenario)
        if index >= 0:
            self.scenario_combo.setCurrentIndex(index)
        self.scenario_combo.currentIndexChanged.connect(
            self._scenario_changed)
        header.addWidget(self.scenario_combo)
        shell_layout.addLayout(header)

        self.view = MarkdownView()
        self.view.setMinimumHeight(88)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.view)
        self.scroll.setFixedHeight(150)
        self.scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }")
        self.scroll.viewport().setAutoFillBackground(False)
        shell_layout.addWidget(self.scroll)

        controls = QHBoxLayout()
        self.play_button = QPushButton("Play")
        self.play_button.setObjectName("quiet")
        self.play_button.setAccessibleName("Play motion preview")
        self.play_button.clicked.connect(self._toggle_playback)
        controls.addWidget(self.play_button)
        self.replay_button = QPushButton("Replay")
        self.replay_button.setObjectName("quiet")
        self.replay_button.setAccessibleName("Replay motion preview")
        self.replay_button.clicked.connect(self.play)
        controls.addWidget(self.replay_button)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(4)
        controls.addWidget(self.progress, 1)
        self.detail_label = label("", muted=True)
        controls.addWidget(self.detail_label)
        shell_layout.addLayout(controls)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(shell)
        self.set_scenario(self._scenario, replay=False)

    # -- policy and scenario ---------------------------------------------

    def apply_theme(self):
        self.view.apply_theme()
        refresh = getattr(self.director, "refresh_theme", None)
        if callable(refresh):
            refresh()
        self.scroll.viewport().update()
        self.update()

    def set_policy(self, policy):
        """Use the current Settings policy for the next playback."""
        if policy == self._policy:
            return
        self._policy = policy
        self.director.apply_policy(policy)
        self.detail_label.setText(self._details(policy))
        if not policy.text_enabled:
            self.stop()
            self._render_final()

    def _details(self, policy):
        flow = policy.spec.label
        highlight = policy.highlight if policy.highlight != "none" else "No highlight"
        glyph = (
            policy.glyph_effect.title()
            if policy.glyph_effect != "none" else "No glyph color")
        return f"{flow} · {glyph} · {highlight}"

    def set_scenario(self, key, *, replay=True):
        if key not in SAMPLES:
            key = DEFAULT_SCENARIO
        self._scenario = key
        index = self.scenario_combo.findData(key)
        if index >= 0 and self.scenario_combo.currentIndex() != index:
            self.scenario_combo.blockSignals(True)
            self.scenario_combo.setCurrentIndex(index)
            self.scenario_combo.blockSignals(False)
        sample = SAMPLES[key]
        self._chunks = list(sample.chunks)
        self._chunk_index = 0
        self._text = ""
        self.view.set_markdown(sample.markdown if not replay else "")
        self.progress.setValue(0)
        self.play_button.setText("Play")
        if replay:
            self.play()
        else:
            self._render_final()

    def _scenario_changed(self, _index):
        self.set_scenario(self.scenario_combo.currentData(), replay=True)

    # -- playback ---------------------------------------------------------

    def play(self):
        self.stop()
        policy = self._policy
        if not policy.text_enabled:
            self._render_final()
            return
        self.director.apply_policy(policy)
        sample = SAMPLES[self._scenario]
        self._chunks = list(sample.chunks)
        self._chunk_index = 0
        self._text = ""
        self.view.set_markdown("")
        self.progress.setValue(0)
        self.play_button.setText("Pause")
        if self._scenario == "streaming":
            self._stream_timer.start()
        else:
            self._play_at_once(sample)
        self._progress_timer.start()

    def _toggle_playback(self):
        if self._stream_timer.isActive() or self._finish_timer.isActive():
            self.stop()
            return
        self.play()

    def _play_at_once(self, sample):
        self.view.set_markdown(sample.markdown)
        self.view.settle_layout()
        self._text = sample.markdown
        QTimer.singleShot(0, self._mount_once)
        self._finish_timer.start(_FINISH_DELAY_MS)

    def _mount_once(self):
        try:
            # The scroll area may have added its scrollbar after the first
            # reflow, so settle once more before capturing the cells.
            self.view.settle_layout()
            # The whole response is already present, so hand the runtime every
            # character cell. The reveal then runs in reading order instead of
            # expanding the card as one opaque block.
            self.director.mount(
                self.view.viewport(), self._token, cells=self.view.cells())
        except RuntimeError:
            pass

    def _tick_stream(self):
        if self._chunk_index >= len(self._chunks):
            self._stream_timer.stop()
            self._schedule_finish()
            return
        chunk = self._chunks[self._chunk_index]
        self._chunk_index += 1
        self._text = chunk if not self._text else f"{self._text} {chunk}"
        self.view.set_markdown(self._text)
        try:
            if getattr(self.view, "_append_rewritten", False):
                # Closing Markdown delimiters rewrite earlier glyphs; drop the
                # stale snapshot before revealing only the new tail.
                self.director.cancel(self._token)
            self.director.append(
                self.view.viewport(),
                self._token,
                region=self.view.append_region(),
                cells=self.view.append_cells(),
                all_cells=self.view.cells(),
            )
        except RuntimeError:
            pass
        self.progress.setValue(
            min(95, int(100 * self._chunk_index / max(1, len(self._chunks)))))
        if self._chunk_index >= len(self._chunks):
            self._stream_timer.stop()
            self._schedule_finish()

    def _schedule_finish(self):
        self._finish_timer.start(_FINISH_DELAY_MS)

    def _tick_progress(self):
        if self.progress.value() < 95:
            self.progress.setValue(min(95, self.progress.value() + 2))

    def _finish_playback(self):
        try:
            if self.director.is_busy(self._token):
                # Line serialization can extend a long reveal beyond the
                # normal hold. Let the final glyph land before swapping in the
                # settled document.
                self._finish_timer.start(120)
                return
        except RuntimeError:
            pass
        self._stream_timer.stop()
        self._progress_timer.stop()
        try:
            self.director.cancel(self._token)
        except RuntimeError:
            pass
        sample = SAMPLES[self._scenario]
        self.view.set_markdown(sample.markdown)
        self._text = sample.markdown
        self.progress.setValue(100)
        self.play_button.setText("Play")
        self.finished.emit()

    def stop(self):
        self._stream_timer.stop()
        self._finish_timer.stop()
        self._progress_timer.stop()
        try:
            self.director.cancel(self._token)
        except RuntimeError:
            pass
        self.progress.setValue(0)
        self.play_button.setText("Play")

    def _render_final(self):
        try:
            self.director.cancel(self._token)
        except RuntimeError:
            pass
        sample = SAMPLES[self._scenario]
        self.view.set_markdown(sample.markdown)
        self._text = sample.markdown
        self.progress.setValue(100)
        self.play_button.setText("Play")

    def hideEvent(self, event):
        self.stop()
        super().hideEvent(event)

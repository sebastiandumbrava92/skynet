"""Settings -> Animations: response motion, highlights, and global motion."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from skynet.settings import (
    COMPOSER_GLOW_STYLE_CHOICES,
    DEFAULT_HIGHLIGHT,
    GLOW_STYLE_DESCRIPTIONS,
    INSANE_INTENSITY,
    MOTION_INTENSITY_ALL_CHOICES,
    normalize_composer_glow_style,
    normalize_glyph_effect,
    normalize_highlight,
    normalize_motion_color,
    normalize_motion_intensity,
)
from skynet.ui.settings.controls import (
    ChoiceChips,
    MotionColorPicker,
    MotionEffectPicker,
)
from skynet.ui.settings.motion_picker import (
    MOTION_NONE_VALUE,
    HighlightPicker,
    MotionPicker,
)
from skynet.ui.shared.motion import (
    DEFAULT_MOTION_ID,
    MOTION_SPECS,
    get_motion_spec,
    resolve_motion,
)
from skynet.ui.shared.widgets.components import (
    label,
    scrollable,
    section_layout,
)


class AnimationsSettingsPageMixin:
    """Build and drive the Animations tab of Settings."""

    def _make_animations_page(self):
        page, page_layout = self.actions.page_container()
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        page_layout.addWidget(scrollable(content), 1)
        layout.addWidget(self._make_response_motion_card())
        layout.addWidget(self._make_composer_glow_card())
        layout.addStretch(1)
        return page

    # -- response motion --------------------------------------------------

    def _make_response_motion_card(self):
        motion = QFrame()
        card = section_layout(motion)
        card.addLayout(self.actions.card_heading("zap", "Text motion"))

        current = self._chat_motion_flow()
        self.motion_picker = MotionPicker(current)
        self.motion_picker.selected.connect(self._motion_flow_changed)
        self.motion_picker.preview_requested.connect(self._preview_motion_for)
        self.motion_picker.preview_cancelled.connect(
            self._cancel_motion_preview)
        card.addWidget(self.motion_picker)

        self._add_motion_tuning(card)

        self._sync_motion_controls()
        return motion

    def _make_composer_glow_card(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QButtonGroup, QGridLayout, QPushButton

        from skynet.ui.shared.widgets.composer import ComposerShell

        composer = QFrame()
        composer.setProperty("last", True)
        card = section_layout(composer)
        card.addLayout(self.actions.card_heading("sparkles", "Composer"))

        current_style = normalize_composer_glow_style(
            self.settings.get("composer_glow_style"))
        if not bool(self.settings.get("composer_typing_glow", True)):
            current_style = "off"

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        self._composer_glow_cards = {}
        self._composer_glow_group = QButtonGroup()
        self._composer_glow_group.setExclusive(True)
        options = tuple(
            (style_id, title, GLOW_STYLE_DESCRIPTIONS[style_id])
            for title, style_id in COMPOSER_GLOW_STYLE_CHOICES
        )

        class _GlowOptionCard(QPushButton):
            def __init__(self, style_id, title, desc, selected):
                super().__init__()
                self.style_id = style_id
                self.setObjectName("choiceCard")
                self.setCheckable(True)
                self.setChecked(selected)
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                self.setAccessibleName(f"{title} composer glow")
                self.setAccessibleDescription(desc)
                self.setMinimumHeight(108)
                box = QVBoxLayout(self)
                box.setContentsMargins(10, 10, 10, 10)
                box.setSpacing(6)
                self.preview = ComposerShell(self)
                self.preview.setObjectName("composerGlowPreview")
                self.preview.setFixedHeight(40)
                self.preview.set_glow_style(style_id)
                self.preview.setAttribute(
                    Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                p_layout = QHBoxLayout(self.preview)
                p_layout.setContentsMargins(10, 4, 10, 4)
                msg_lbl = label("Message…", muted=True)
                msg_lbl.setAttribute(
                    Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                p_layout.addWidget(msg_lbl, 1)
                box.addWidget(self.preview)
                title_lbl = label(title)
                title_lbl.setAttribute(
                    Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                box.addWidget(title_lbl)
                desc_lbl = label(desc, muted=True)
                desc_lbl.setWordWrap(True)
                desc_lbl.setAttribute(
                    Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                box.addWidget(desc_lbl)
                self._timer = QTimer(self)
                self._timer.setSingleShot(True)
                self._timer.timeout.connect(self.preview.pulse_submit)

            def enterEvent(self, event):
                super().enterEvent(event)
                self._timer.stop()
                if self.style_id != "off":
                    self.preview.pulse_typing()
                    # Submit as soon as the typing pulse peaks; a longer gap
                    # reads as the preview freezing at 50% before it jumps.
                    self._timer.start(140)

            def leaveEvent(self, event):
                self._timer.stop()
                self.preview.reset_glow()
                super().leaveEvent(event)

        for col, (style_id, title, desc) in enumerate(options):
            btn = _GlowOptionCard(
                style_id, title, desc, style_id == current_style)
            btn.clicked.connect(
                lambda _checked=False, s=style_id:
                    self._composer_glow_style_changed(s))
            self._composer_glow_group.addButton(btn)
            self._composer_glow_cards[style_id] = btn
            grid.addWidget(btn, 0, col)
        card.addLayout(grid)
        self._sync_composer_glow_controls()
        return composer

    def _composer_glow_style_changed(self, style):
        style = normalize_composer_glow_style(style)
        enabled = style != "off"
        self.settings_service.apply(
            {
                "composer_typing_glow": enabled,
                "composer_glow_style": style,
            },
            save="immediate",
        )
        self._sync_composer_glow_controls()

    def _sync_composer_glow_controls(self):
        cards = getattr(self, "_composer_glow_cards", None)
        if not cards:
            return
        style = normalize_composer_glow_style(
            self.settings.get("composer_glow_style"))
        if not bool(self.settings.get("composer_typing_glow", True)):
            style = "off"
        for style_id, btn in cards.items():
            btn.setChecked(style_id == style)

    def _add_motion_tuning(self, card):
        intensity_row = QHBoxLayout()
        intensity_row.addWidget(QLabel("Intensity"))
        intensity = normalize_motion_intensity(
            self.settings.get("chat_output_motion_intensity"))
        self.motion_intensity_chips = ChoiceChips(
            MOTION_INTENSITY_ALL_CHOICES, intensity)
        self._insane_unlocked = intensity == INSANE_INTENSITY
        insane_button = self.motion_intensity_chips.buttons().get(
            INSANE_INTENSITY)
        if insane_button is not None:
            insane_button.setVisible(self._insane_unlocked)
            insane_button.setToolTip("Beyond Max.")
        max_button = self.motion_intensity_chips.buttons().get("max")
        if max_button is not None:
            max_button.setToolTip(
                "Max. Click it twice or Shift-click it for something beyond.")
        self.motion_intensity_chips.changed.connect(
            self._motion_intensity_changed)
        intensity_row.addWidget(self.motion_intensity_chips, 1)
        card.addLayout(intensity_row)

    def _add_effects_controls(self, card):
        card.addWidget(label("Effects"))
        self.motion_effect_picker = MotionEffectPicker(
            normalize_glyph_effect(
                self.settings.get("chat_output_glyph_effect")))
        self.motion_effect_picker.changed.connect(
            self._motion_effect_changed)
        card.addWidget(self.motion_effect_picker)

    def _make_highlight_card(self):
        highlight = QFrame()
        highlight.setProperty("last", True)
        card = section_layout(highlight)
        card.addLayout(self.actions.card_heading("star", "Highlight"))
        self.highlight_picker = HighlightPicker(
            normalize_highlight(
                self.settings.get("chat_output_highlight", DEFAULT_HIGHLIGHT)))
        self.highlight_picker.selected.connect(self._highlight_changed)
        self.highlight_picker.preview_requested.connect(
            self._preview_highlight_for)
        self.highlight_picker.preview_cancelled.connect(
            self._cancel_highlight_preview)
        card.addWidget(self.highlight_picker)

        card.addWidget(label("Effects"))
        self.highlight_color_picker = MotionColorPicker(
            normalize_motion_color(
                self.settings.get("chat_output_highlight_color")))
        self.highlight_color_picker.changed.connect(
            self._highlight_color_changed)
        card.addWidget(self.highlight_color_picker)

        strength_row = QHBoxLayout()
        strength_row.addWidget(QLabel("Strength"))
        self.highlight_strength_slider = QSlider(Qt.Orientation.Horizontal)
        self.highlight_strength_slider.setRange(0, 100)
        self.highlight_strength_slider.setValue(
            int(self.settings.get("chat_output_highlight_strength", 100)))
        self.highlight_strength_label = label(
            f"{self.highlight_strength_slider.value()}%")
        self.highlight_strength_slider.valueChanged.connect(
            self._highlight_strength_changed)
        strength_row.addWidget(self.highlight_strength_slider, 1)
        strength_row.addWidget(self.highlight_strength_label)
        card.addLayout(strength_row)

        self._sync_motion_controls()
        return highlight

    # -- motion state -----------------------------------------------------

    def _chat_motion_flow(self):
        value = str(self.settings.get("chat_output_motion", DEFAULT_MOTION_ID)
                    or DEFAULT_MOTION_ID).lower()
        if value in ("", "theme", "default"):
            return DEFAULT_MOTION_ID
        if value != "off" and value not in MOTION_SPECS:
            return DEFAULT_MOTION_ID
        return value

    def _motion_is_globally_off(self):
        level = str(self.settings.get("motion_level", "full") or "full")
        return level == "off" or bool(self.settings.get("reduced_motion", False))

    def _sync_motion_controls(self):
        level = str(self.settings.get("motion_level", "full") or "full")
        if self.settings.get("reduced_motion", False):
            level = "off"
        global_off = level == "off"
        flow = self._chat_motion_flow()
        animate = flow != "off"
        if hasattr(self, "motion_picker"):
            self.motion_picker.set_current(flow)
            self.motion_picker.setEnabled(not global_off)
        if hasattr(self, "motion_intensity_chips"):
            intensity = normalize_motion_intensity(
                self.settings.get("chat_output_motion_intensity"))
            if intensity == INSANE_INTENSITY:
                self._insane_unlocked = True
            insane_button = self.motion_intensity_chips.buttons().get(
                INSANE_INTENSITY)
            if insane_button is not None:
                insane_button.setVisible(
                    getattr(self, "_insane_unlocked", False))
            self.motion_intensity_chips.set_current(intensity)
            self.motion_intensity_chips.setEnabled(not global_off)
        if hasattr(self, "motion_effect_picker"):
            self.motion_effect_picker.set_current(normalize_glyph_effect(
                self.settings.get("chat_output_glyph_effect")))
            self.motion_effect_picker.setEnabled(animate and not global_off)
        if hasattr(self, "highlight_picker"):
            self.highlight_picker.set_current(normalize_highlight(
                self.settings.get("chat_output_highlight", DEFAULT_HIGHLIGHT)))
            self.highlight_picker.setEnabled(animate and not global_off)
        if hasattr(self, "highlight_color_picker"):
            self.highlight_color_picker.set_current(normalize_motion_color(
                self.settings.get("chat_output_highlight_color")))
            self.highlight_color_picker.setEnabled(animate and not global_off)
        if hasattr(self, "highlight_strength_slider"):
            strength = int(self.settings.get("chat_output_highlight_strength", 100))
            self.highlight_strength_slider.blockSignals(True)
            self.highlight_strength_slider.setValue(strength)
            self.highlight_strength_slider.blockSignals(False)
            self.highlight_strength_label.setText(f"{strength}%")
            self.highlight_strength_slider.setEnabled(animate and not global_off)
        if global_off:
            self._cancel_motion_preview()
            self._cancel_highlight_preview()
        self._sync_composer_glow_controls()
        self._refresh_studio()

    def _preview_policy(self):
        return resolve_motion(self.settings)

    def _refresh_studio(self, *, replay=False):
        studio = getattr(self, "motion_studio", None)
        if studio is None:
            return
        studio.set_policy(self._preview_policy())
        if replay:
            studio.play()

    def _motion_flow_changed(self, value):
        value = str(value or DEFAULT_MOTION_ID)
        if value == MOTION_NONE_VALUE:
            self._cancel_motion_preview()
            self._cancel_highlight_preview()
        self.settings_service.set(
            "chat_output_motion", value, save="immediate")
        self._sync_motion_controls()

    def _motion_intensity_changed(self, value):
        value = normalize_motion_intensity(value)
        previous = normalize_motion_intensity(
            self.settings.get("chat_output_motion_intensity"))
        shifted = bool(
            QApplication.keyboardModifiers()
            & Qt.KeyboardModifier.ShiftModifier)
        if value == "max" and (shifted or previous == "max"):
            self._unlock_insane()
            return
        self.settings_service.set(
            "chat_output_motion_intensity", value, save="immediate")
        self._sync_motion_controls()
        card = getattr(self, "_preview_card", None)
        if card is not None:
            self._start_motion_preview(card, loop=True)
        highlight = getattr(self, "_highlight_preview_card", None)
        if highlight is not None:
            self._start_highlight_preview(highlight, loop=True)

    def _motion_effect_changed(self, value):
        self.settings_service.set(
            "chat_output_glyph_effect", normalize_glyph_effect(value),
            save="immediate")
        self._sync_motion_controls()
        card = getattr(self, "_preview_card", None)
        if card is not None:
            self._start_motion_preview(card, loop=True)
        highlight = getattr(self, "_highlight_preview_card", None)
        if highlight is not None:
            self._start_highlight_preview(highlight, loop=True)

    def _highlight_color_changed(self, value):
        self.settings_service.set(
            "chat_output_highlight_color", normalize_motion_color(value),
            save="immediate")
        self._sync_motion_controls()

    def _highlight_strength_changed(self, value):
        self.settings_service.set(
            "chat_output_highlight_strength", int(value),
            save="debounced", delay_ms=150)
        self.highlight_strength_label.setText(f"{int(value)}%")

    def _unlock_insane(self):
        self._insane_unlocked = True
        button = self.motion_intensity_chips.buttons().get(INSANE_INTENSITY)
        if button is not None:
            button.setVisible(True)
        self.settings_service.set(
            "chat_output_motion_intensity", INSANE_INTENSITY,
            save="immediate")
        self._sync_motion_controls()
        show_toast = getattr(self.actions, "show_toast", None)
        if callable(show_toast):
            show_toast("Insane unlocked. Handle with care.")
        card = self.motion_picker.cards().get(self.motion_picker.current())
        if card is not None:
            self._start_motion_preview(card, loop=False)

    def _preview_motion_for(self, value):
        if value == MOTION_NONE_VALUE:
            self._cancel_motion_preview()
            return
        card = self.motion_picker.cards().get(value)
        if card is not None:
            self._start_motion_preview(card, loop=True)

    def _motion_spec_for(self, value):
        return get_motion_spec(value)

    def _preview_glyph_effect(self):
        return resolve_motion(self.settings).glyph_effect

    def _preview_glyph_color(self):
        return normalize_motion_color(
            self.settings.get("chat_output_glyph_color", "accent"))

    def _preview_intensity(self):
        return resolve_motion(self.settings).intensity

    def _preview_extreme(self):
        resolved = resolve_motion(self.settings)
        return resolved.intensity_level in ("max", INSANE_INTENSITY)

    def _preview_highlight_color(self):
        return normalize_motion_color(
            self.settings.get("chat_output_highlight_color"))

    def _preview_highlight_strength(self):
        try:
            value = float(self.settings.get("chat_output_highlight_strength", 100))
        except (TypeError, ValueError):
            value = 100.0
        return max(0.0, min(1.0, value / 100.0))

    def _start_motion_preview(self, card, *, loop):
        self._cancel_motion_preview()
        self._cancel_highlight_preview()
        if card.value == MOTION_NONE_VALUE:
            return
        spec = self._motion_spec_for(card.value)
        card.start_preview(
            spec.enter.kind, loop=loop,
            intensity=self._preview_intensity(),
            extreme=self._preview_extreme(),
            color=self._preview_highlight_color(),
            glyph_effect=self._preview_glyph_effect(),
            glyph_color=self._preview_glyph_color(),
            enter_ms=spec.enter_ms, stagger_ms=spec.stagger_ms,
            bulk_span_ms=spec.bulk_span_ms)
        self._preview_card = card

    def _cancel_motion_preview(self, *_args):
        card = getattr(self, "_preview_card", None)
        if card is not None:
            card.stop_preview()
            self._preview_card = None

    def refresh_theme(self):
        """Recolor preview layers that cache their palette colors."""
        for name in ("motion_picker", "highlight_picker"):
            picker = getattr(self, name, None)
            refresh = getattr(picker, "refresh_theme", None)
            if callable(refresh):
                refresh()
        studio = getattr(self, "motion_studio", None)
        apply_theme = getattr(studio, "apply_theme", None)
        if callable(apply_theme):
            apply_theme()
        for card in getattr(self, "_composer_glow_cards", {}).values():
            card.update()

    def _highlight_changed(self, value):
        value = normalize_highlight(value)
        self.settings_service.set(
            "chat_output_highlight", value, save="immediate")
        self._sync_motion_controls()
        self._preview_highlight(value)

    def _preview_highlight(self, highlight=None):
        if not hasattr(self, "highlight_picker"):
            return
        if self._motion_is_globally_off() or self._chat_motion_flow() == "off":
            return
        if highlight is None:
            highlight = self.highlight_picker.current()
        card = self.highlight_picker.cards().get(
            normalize_highlight(highlight))
        if card is not None:
            self._start_highlight_preview(card, loop=False)

    def _preview_highlight_for(self, value):
        card = self.highlight_picker.cards().get(normalize_highlight(value))
        if card is not None:
            self._start_highlight_preview(card, loop=True)

    def _start_highlight_preview(self, card, *, loop):
        self._cancel_highlight_preview()
        self._cancel_motion_preview()
        spec = self._motion_spec_for(self._chat_motion_flow())
        resolved = resolve_motion(self.settings)
        card.start_highlight(
            card.value, loop=loop,
            intensity=resolved.intensity * spec.intensity,
            strength=self._preview_highlight_strength(),
            extreme=self._preview_extreme(),
            color=self._preview_highlight_color(),
            glyph_effect=self._preview_glyph_effect(),
            glyph_color=self._preview_glyph_color(),
            motion_kind=spec.enter.kind,
            enter_ms=spec.enter_ms * resolved.pace,
            stagger_ms=spec.stagger_ms * resolved.pace,
            bulk_span_ms=spec.bulk_span_ms)
        self._highlight_preview_card = card

    def _cancel_highlight_preview(self, *_args):
        card = getattr(self, "_highlight_preview_card", None)
        if card is not None:
            card.stop_preview()
            self._highlight_preview_card = None

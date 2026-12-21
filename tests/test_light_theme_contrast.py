"""Light themes keep button labels and glyphs legible across states."""

from __future__ import annotations


def _contrast(first, second):
    from skynet.ui.shared.theme import _relative_luminance

    light, dark = sorted(
        (_relative_luminance(first), _relative_luminance(second)),
        reverse=True,
    )
    return (light + 0.05) / (dark + 0.05)


def _light_themes():
    from skynet.ui.shared.theme import THEMES, _relative_luminance

    return {
        name: palette
        for name, palette in THEMES.items()
        if _relative_luminance(palette["canvas"]) >= 0.5
    }


def test_light_theme_button_labels_meet_contrast_in_every_state():
    for name, palette in _light_themes().items():
        for state in ("accent", "accent_hover", "accent_pressed"):
            assert _contrast(
                palette["accent_text"], palette[state],
            ) >= 4.5, (name, state)


def test_light_theme_glyphs_stay_visible_on_button_surfaces():
    for name, palette in _light_themes().items():
        # Checked navigation and icon buttons use the accent glyph on these
        # fills; normal glyphs use the accent on the active surface.
        for surface in ("accent_soft", "accent_soft_hover", "sidebar_active",
                        "surface_alt", "surface_hover", "surface",
                        "surface_raised", "canvas", "sidebar"):
            assert _contrast(palette["accent"], palette[surface]) >= 3.0, (
                name, surface)
        # Muted/faint glyph inks appear on cards, prompts, and pill controls.
        for ink in ("accent_alt", "text_muted", "text_faint"):
            for surface in ("surface", "surface_alt", "surface_raised",
                            "surface_hover", "canvas", "sidebar", "overlay"):
                assert _contrast(palette[ink], palette[surface]) >= 4.5, (
                    name, ink, surface)


def test_light_theme_status_inks_meet_contrast_on_their_tints():
    for name, palette in _light_themes().items():
        for ink, surface in (
            ("danger", "danger_bg"),
            ("success", "success_bg"),
            ("warning", "warning_bg"),
            ("info", "info_bg"),
        ):
            assert _contrast(palette[ink], palette[surface]) >= 4.5, (
                name, ink, surface)

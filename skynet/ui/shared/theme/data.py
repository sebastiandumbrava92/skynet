"""Static design tokens and the two neutral core palettes."""

UI_FONT = ('Inter', 'Noto Sans', 'Segoe UI', 'SF Pro Text', 'Liberation Sans')
MONO_FONT = ('JetBrains Mono', 'Cascadia Code', 'Noto Sans Mono',
             'SFMono-Regular', 'DejaVu Sans Mono')


def _blend_hex(base, tint, amount):
    """Blend ``tint`` into ``base`` and return an ``#rrggbb`` color."""
    amount = max(0.0, min(1.0, float(amount)))

    def channels(value):
        text = str(value or '').lstrip('#')
        if len(text) == 3:
            text = ''.join(ch * 2 for ch in text)
        if len(text) != 6:
            return (0, 0, 0)
        return tuple(int(text[index:index + 2], 16) for index in (0, 2, 4))

    return '#' + ''.join(
        f'{round(start + (end - start) * amount):02x}'
        for start, end in zip(channels(base), channels(tint), strict=False))


# The core dark/light family is an exact grayscale ladder. Graphite and Fog are
# the two middle rungs; the outer rungs are derived in variants.py. Keeping the
# entire core set on the gray axis makes value, not hue, the differentiator.
THEMES = {
    'graphite': {
        'canvas': '#1b1b1b',
        'sidebar': '#141414',
        'sidebar_active': '#242424',
        'sidebar_border': '#101010',
        'surface': '#242424',
        'surface_alt': '#1f1f1f',
        'surface_raised': '#2e2e2e',
        'surface_hover': '#333333',
        'overlay': '#242424',
        'border': '#383838',
        'border_strong': '#484848',
        'text': '#e8e8e8',
        'text_muted': '#adadad',
        'text_faint': '#909090',
        'text_disabled': '#636363',
        'unread': '#f8f8f8',
        'accent': '#d7d7d7',
        'accent_hover': '#e8e8e8',
        'accent_pressed': '#b7b7b7',
        'accent_alt': '#a4a4a4',
        'accent_alt_hover': '#bebebe',
        'accent_soft': '#292929',
        'accent_soft_hover': '#333333',
        'accent_alt_soft': '#242424',
        'accent_text': '#121212',
        'link': '#d7d7d7',
        'selection': '#484848',
        'kbd_bg': '#242424',
        'kbd_text': '#adadad',
        'success': '#b7b7b7',
        'success_bg': '#242424',
        'success_border': '#424242',
        'warning': '#cecece',
        'warning_bg': '#2e2e2e',
        'warning_border': '#484848',
        'danger': '#f0f0f0',
        'danger_bg': '#242424',
        'danger_border': '#5d5d5d',
        'info': '#a4a4a4',
        'info_bg': '#1f1f1f',
        'info_border': '#3d3d3d',
        'code_bg': '#161616',
        'code_border': '#383838',
        'code_header': '#242424',
        'hero_start': '#242424',
        'hero_end': '#1b1b1b',
        'hero_glow': '#333333',
        'user_start': '#242424',
        'user_end': '#1b1b1b',
        'composer_start': '#242424',
        'composer_end': '#1b1b1b',
        'diff_add_bg': '#292929',
        'diff_add_text': '#d7d7d7',
        'diff_del_bg': '#0a0a0a',
        'diff_del_text': '#a4a4a4',
        'diff_meta_bg': '#1f1f1f',
        'diff_meta_text': '#adadad',
        'hunk_bg': '#333333',
        'hunk_text': '#dedede',
        'terminal_bg': '#050505',
        'terminal_text': '#e8e8e8',
        'scrim': '#050505',
    },
    'fog': {
        'canvas': '#ebebeb',
        'sidebar': '#dedede',
        'sidebar_active': '#d1d1d1',
        'sidebar_border': '#d7d7d7',
        'surface': '#f2f2f2',
        'surface_alt': '#ebebeb',
        'surface_raised': '#f8f8f8',
        'surface_hover': '#ebebeb',
        'overlay': '#f7f7f7',
        'border': '#cacaca',
        'border_strong': '#b7b7b7',
        'text': '#2b2b2b',
        'text_muted': '#4d4d4d',
        'text_faint': '#636363',
        'text_disabled': '#989898',
        'unread': '#121212',
        'accent': '#333333',
        'accent_hover': '#292929',
        'accent_pressed': '#1b1b1b',
        'accent_alt': '#666666',
        'accent_alt_hover': '#525252',
        'accent_soft': '#e4e4e4',
        'accent_soft_hover': '#dedede',
        'accent_alt_soft': '#eeeeee',
        'accent_text': '#f8f8f8',
        'link': '#333333',
        'selection': '#cecece',
        'kbd_bg': '#ebebeb',
        'kbd_text': '#525252',
        'success': '#4d4d4d',
        'success_bg': '#eeeeee',
        'success_border': '#cacaca',
        'warning': '#3d3d3d',
        'warning_bg': '#f5f5f5',
        'warning_border': '#d7d7d7',
        'danger': '#1b1b1b',
        'danger_bg': '#e8e8e8',
        'danger_border': '#bebebe',
        'info': '#5d5d5d',
        'info_bg': '#f0f0f0',
        'info_border': '#d7d7d7',
        'code_bg': '#ebebeb',
        'code_border': '#d1d1d1',
        'code_header': '#e8e8e8',
        'hero_start': '#eeeeee',
        'hero_end': '#f2f2f2',
        'hero_glow': '#dedede',
        'user_start': '#e8e8e8',
        'user_end': '#e4e4e4',
        'composer_start': '#f7f7f7',
        'composer_end': '#f2f2f2',
        'diff_add_bg': '#f8f8f8',
        'diff_add_text': '#3d3d3d',
        'diff_del_bg': '#dedede',
        'diff_del_text': '#525252',
        'diff_meta_bg': '#ebebeb',
        'diff_meta_text': '#4d4d4d',
        'hunk_bg': '#dedede',
        'hunk_text': '#333333',
        'terminal_bg': '#121212',
        'terminal_text': '#e8e8e8',
        'scrim': '#121212',
    },
}


def _changed_line_bg(palette):
    """Return the File Viewer tint for changed lines in the full file.

    Changed lines in the full-file view are additions relative to the compare
    base, so they reuse the diff addition tint. That keeps the cue aligned with
    the addition rows in the Changes pane instead of borrowing the accent or
    selection hue, which can read as a deletion on red-accented themes. The
    diff-tint invariant keeps this color visible on every ``code_bg``.
    """
    return palette['diff_add_bg']


def _word_tint(palette, key):
    """Return a word-highlight tint that stands out from its diff row.

    The row already uses the diff background, so changed-word spans blend that
    tint toward the palette's text color to remain visible without introducing
    a hue that clashes with the theme.
    """
    return _blend_hex(palette[key], palette['text'], 0.10)


for _palette in THEMES.values():
    _palette.setdefault('change_bg', _changed_line_bg(_palette))
    _palette.setdefault('diff_add_word_bg', _word_tint(_palette, 'diff_add_bg'))
    _palette.setdefault('diff_del_word_bg', _word_tint(_palette, 'diff_del_bg'))


def _variant(base, **overrides):
    """Derive a complete palette from a mode's base tokens."""
    palette = dict(THEMES[base])
    palette.update(overrides)
    # Links need their own token: a readable button accent and a readable link
    # can differ on very dark canvases.
    if "link" not in overrides:
        palette["link"] = palette["accent"]
    # Signature variants define their own code surface and diff tint, so derive
    # the changed-line tint from those instead of inheriting the base.
    if "change_bg" not in overrides:
        palette["change_bg"] = _changed_line_bg(palette)
    if "diff_add_word_bg" not in overrides:
        palette["diff_add_word_bg"] = _word_tint(palette, 'diff_add_bg')
    if "diff_del_word_bg" not in overrides:
        palette["diff_del_word_bg"] = _word_tint(palette, 'diff_del_bg')
    return palette

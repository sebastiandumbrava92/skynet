from __future__ import annotations

import json

from PySide6.QtCore import (
    QSize,
)
from PySide6.QtWidgets import (
    QSizePolicy,
    QSpacerItem,
)

from skynet.domain.tool_kinds import tool_event_kind
from skynet.ui.shared.theme import (
    color,
    icon,
)
from skynet.ui.shared.widgets.labels import set_theme_icon

EVENT_ICONS = {
    'completed': 'check',
    'failed': 'x',
    'denied': 'x',
    'cancelled': 'stop',
    'awaiting_approval': 'alert',
    'running': 'clock',
    'streaming': 'clock',
}


def set_expand_icon(button, expanded):
    button.setIcon(icon('chevron-up' if expanded else 'chevron-down',
                        color('text_faint'), 12))
    button.setIconSize(QSize(12, 12))


def reserve_expand_space(button, layout):
    """Keep a hidden expand toggle's height so card headers stay one height.

    Cards hide their expand button until there is output to reveal. Without a
    reserved height the header grows when the button appears, which makes a
    header-only running card and its completed form render at different sizes.

    Only height is reserved. Retaining the hidden button's width would push the
    state label and duration away from the card's right edge while a command is
    running; the narrower Capsule column makes that gap read as a misaligned
    "Running" label.
    """
    button.ensurePolished()
    layout.addItem(QSpacerItem(
        0, button.sizeHint().height(),
        QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed))


def prepare_approval_reply(card, *, always: bool = False) -> bool:
    """Disable one approval card after a decision and mark its note."""
    if not card.interactive:
        return False
    card.allow_button.setEnabled(False)
    card.deny_button.setEnabled(False)
    card.always_button.setEnabled(False)
    card.approval_label.setText(
        'Always-allow rule saved…' if always else 'Approval sent…')
    return True


def apply_state_style(label_widget, state):
    # Tool state is textual only; status color belongs to the operation output,
    # not to a colored badge around every terminal state.
    text = str(state or '').replace('_', ' ').title()
    tint = color("text_faint")
    key = (text, str(tint))
    if getattr(label_widget, "_state_style_key", None) == key:
        return
    label_widget._state_style_key = key
    label_widget.setText(text)
    label_widget.setStyleSheet(
        f'QLabel {{ background: transparent; color:{tint}; '
        f'border: none; padding: 0; font-size: 10px; }}')


def apply_event_icon(label_widget, state, fallback='tool', tint=None):
    name = EVENT_ICONS.get(state, fallback)
    set_theme_icon(
        label_widget, name, 13, "text_muted" if tint is None else tint, 1.5)
    label_widget.setToolTip(str(state or '').replace('_', ' ').title())


def event_kind(event):
    kind = event.get('kind') if isinstance(event, dict) else ''
    if isinstance(kind, str) and kind:
        return kind
    name = event.get('name') if isinstance(event, dict) else ''
    return tool_event_kind(name if isinstance(name, str) else '')


def _signature_token(value, depth=0):
    """Return a cheap, hashable change token for nested event values."""
    if isinstance(value, dict):
        if depth >= 3:
            return ('dict', id(value), len(value))
        return (
            'dict', id(value), len(value),
            tuple(sorted(
                (str(key), _signature_token(item, depth + 1))
                for key, item in value.items())),
        )
    if isinstance(value, (list, tuple)):
        if depth >= 3:
            return (type(value).__name__, id(value), len(value))
        return (
            type(value).__name__, id(value), len(value),
            tuple(_signature_token(item, depth + 1) for item in value),
        )
    if isinstance(value, (str, bytes)):
        return (type(value).__name__, id(value), len(value))
    if isinstance(value, (int, float, bool, type(None))):
        return value
    return (type(value).__name__, id(value))


def event_card_signature(event):
    """Return a change token for one tool event without deep-copying it.

    Tool cards live in a hot refresh loop while a response streams. Comparing
    this structural identity token lets an unchanged event skip rebuilding its
    widgets, serializing output, and snapshotting text for motion.
    """
    if not isinstance(event, dict):
        return (id(event),)
    return tuple(sorted(
        (str(key), _signature_token(value))
        for key, value in event.items()))


def save_duration(event):
    started = event.get('started')
    finished = event.get('finished')
    if not (isinstance(started, (int, float)) and not isinstance(started, bool)
            and isinstance(finished, (int, float)) and not isinstance(finished, bool)):
        return ''
    seconds = max(0.0, float(finished) - float(started))
    return f"{seconds * 1000:.0f} ms" if seconds < 1 else f"{seconds:.1f}s"


def human_bytes(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return ''
    value = float(value)
    for unit in ('B', 'KiB', 'MiB'):
        if value < 1024 or unit == 'MiB':
            return f"{value:.0f} {unit}" if unit == 'B' else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} MiB"


def _event_error(event):
    output = event.get('output')
    if not isinstance(output, str) or not output:
        return ''
    try:
        payload = json.loads(output)
    except (ValueError, TypeError):
        return output[:1200]
    if isinstance(payload, dict):
        for key in ('error', 'message'):
            value = payload.get(key)
            if isinstance(value, str) and value:
                return value[:1200]
    return output[:1200]

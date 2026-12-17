"""Themed confirmation dialogs and secure-delete prompts."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QCheckBox, QMessageBox, QPushButton

from skynet.ui.shared.theme import color, icon_pixmap
from skynet.ui.shared.window_chrome import install_window_chrome

SECURE_DELETE_LABEL = "Securely delete (vacuum the history database)"
SECURE_DELETE_TOOLTIP = (
    "Rewrite the local database so deleted messages are not left behind in "
    "unused pages. Server-side OpenCode sessions are not affected. Large "
    "histories take longer to compact and need temporary disk space."
)

_CONFIRMATION_TONES = {
    "accent": ("accent_soft", "border_strong", "accent"),
    "warning": ("warning_bg", "warning_border", "warning"),
    "danger": ("danger_bg", "danger_border", "danger"),
    "neutral": ("surface_alt", "border", "text_muted"),
}

_CONFIRMATION_ICON_ALIASES = {
    QMessageBox.Icon.Question: "help",
    QMessageBox.Icon.Information: "help",
    QMessageBox.Icon.Warning: "alert",
    QMessageBox.Icon.Critical: "alert",
}


def confirmation_badge(name=None, tone="accent", size=46):
    """Paint a rounded, theme-tinted badge for a message-box icon."""
    fill_key, border_key, ink_key = _CONFIRMATION_TONES.get(
        tone, _CONFIRMATION_TONES["accent"])
    ink = color(ink_key)
    scale = 2.0
    extent = int(size * scale)
    pixmap = QPixmap(extent, extent)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(color(border_key)), 1.2 * scale))
        painter.setBrush(QColor(color(fill_key)))
        inset = 1.5 * scale
        painter.drawRoundedRect(
            QRectF(inset, inset, extent - inset * 2, extent - inset * 2),
            12 * scale, 12 * scale)
        glyph = icon_pixmap(name or "help", int((size - 16) * scale), ink, 1.0)
        painter.drawPixmap(
            QPointF((extent - glyph.width()) / 2, (extent - glyph.height()) / 2),
            glyph)
    finally:
        painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap


def _show_confirmation(
    parent,
    title,
    text,
    *,
    confirm_text,
    cancel_text,
    tone,
    icon_name,
    default_confirm,
    checkbox,
):
    box = QMessageBox(parent)
    box.setObjectName("confirmDialog")
    box.setWindowTitle(title)
    box.setText(text)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setIconPixmap(confirmation_badge(
        icon_name or ("alert" if tone in ("warning", "danger") else "help"), tone))
    cancel = QPushButton(cancel_text)
    cancel.setObjectName("quiet")
    cancel.setAutoDefault(False)
    accept = QPushButton(confirm_text)
    accept.setObjectName("danger" if tone == "danger" else "primary")
    accept.setAutoDefault(False)
    box.addButton(cancel, QMessageBox.ButtonRole.RejectRole)
    box.addButton(accept, QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(accept if default_confirm else cancel)
    box.setEscapeButton(cancel)
    if checkbox is not None:
        checkbox.setParent(box)
        box.setCheckBox(checkbox)
    install_window_chrome(box, auto_size=True)
    box.exec()
    checked = bool(checkbox is not None and checkbox.isChecked())
    return box.clickedButton() is accept, checked


def confirm_action(
    parent,
    title,
    text,
    *,
    confirm_text="Yes",
    cancel_text="No",
    tone="accent",
    icon_name=None,
    default_confirm=False,
):
    """Show a themed confirmation and return whether the action was accepted."""
    confirmed, _checked = _show_confirmation(
        parent,
        title,
        text,
        confirm_text=confirm_text,
        cancel_text=cancel_text,
        tone=tone,
        icon_name=icon_name,
        default_confirm=default_confirm,
        checkbox=None,
    )
    return confirmed


def confirm_secure_delete(
    parent,
    title,
    text,
    *,
    icon=None,
    icon_name="trash",
    confirm_text="Delete",
    tone="danger",
):
    """Show a confirmation with an opt-in secure-delete checkbox.

    Returns ``(confirmed, secure)``. The option is only honored when the
    confirmation is accepted. ``icon`` accepts the old message-box icon enum
    for compatibility; the themed badge uses ``icon_name`` instead.
    """
    if icon is not None and icon_name == "trash":
        icon_name = _CONFIRMATION_ICON_ALIASES.get(icon, icon_name)
    secure = QCheckBox(SECURE_DELETE_LABEL)
    secure.setToolTip(SECURE_DELETE_TOOLTIP)
    secure.setChecked(False)
    confirmed, checked = _show_confirmation(
        parent,
        title,
        text,
        confirm_text=confirm_text,
        cancel_text="Cancel",
        tone=tone,
        icon_name=icon_name,
        default_confirm=False,
        checkbox=secure,
    )
    return confirmed, confirmed and checked

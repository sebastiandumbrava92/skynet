"""Shared presentation conventions for context menus."""

# Menus in the chat should read as one consistent surface instead of sizing
# themselves to whichever clipboard entries the platform provides.
CONTEXT_MENU_WIDTH = 260


def _clear_action_icons(menu):
    actions = getattr(menu, "actions", None)
    if not callable(actions):
        return
    try:
        from PySide6.QtGui import QIcon
    except ImportError:
        return
    try:
        entries = list(actions())
    except (RuntimeError, TypeError):
        return
    for action in entries:
        try:
            if action is None or action.isSeparator():
                continue
            if not action.icon().isNull():
                action.setIcon(QIcon())
            submenu = action.menu()
            if submenu is not None:
                _clear_action_icons(submenu)
        except (AttributeError, RuntimeError):
            continue


def standardize_context_menu(menu, width=CONTEXT_MENU_WIDTH):
    """Give ``menu`` a consistent width and a quiet, glyph-free surface."""
    _clear_action_icons(menu)
    set_attribute = getattr(menu, "setAttribute", None)
    if callable(set_attribute):
        try:
            from PySide6.QtCore import Qt
            set_attribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        except (ImportError, RuntimeError, TypeError):
            pass
    size_hint = getattr(menu, "sizeHint", None)
    if size_hint is None:
        return menu
    ensure_polished = getattr(menu, "ensurePolished", None)
    if ensure_polished is not None:
        ensure_polished()
    menu.setFixedWidth(max(width, size_hint().width()))
    return menu

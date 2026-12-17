"""Shared presentation conventions for context menus."""

# Menus in the chat should read as one consistent surface instead of sizing
# themselves to whichever clipboard entries the platform provides.
CONTEXT_MENU_WIDTH = 260


def standardize_context_menu(menu, width=CONTEXT_MENU_WIDTH):
    """Give ``menu`` a consistent width without clipping longer labels."""
    size_hint = getattr(menu, "sizeHint", None)
    if size_hint is None:
        return menu
    ensure_polished = getattr(menu, "ensurePolished", None)
    if ensure_polished is not None:
        ensure_polished()
    menu.setFixedWidth(max(width, size_hint().width()))
    return menu

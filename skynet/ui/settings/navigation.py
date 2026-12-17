"""Canonical ordering for the Settings rail.

The tab widget, rail buttons, theme icon refresh, and command-palette
fallback all read this tuple so the order lives in one place.
"""

SETTINGS_TAB_ENTRIES = (
    ("General", "sliders"),
    ("Themes", "sun"),
    ("Animations", "zap"),
    ("Chat", "layers"),
    ("Speech", "mic"),
    ("Agent", "agent"),
    ("Notifications", "bell"),
    ("Providers", "cpu"),
    ("Networking", "globe"),
    ("Privacy", "shield"),
    ("Diagnostics", "file"),
)

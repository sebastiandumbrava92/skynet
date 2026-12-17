"""Theme identifiers and display metadata shared by config and presentation.

This module stays free of Qt and palette details so configuration validation
can accept theme ids without importing the UI layer. Palette definitions live
in :mod:`skynet.ui.shared.theme`.
"""

DEFAULT_THEME = "graphite"

# Core dark/light themes form a single darkest-to-lightest neutral ladder.
# "order" is explicit because category display order is no longer the same as
# insertion order, and because the default theme is not the first in a row.
THEME_INFO = {
    "onyx": {
        "label": "Onyx",
        "description": "Deepest neutral",
        "category": "dark",
        "order": 0,
    },
    "graphite": {
        "label": "Graphite",
        "description": "Balanced dark",
        "category": "dark",
        "order": 1,
        "default": True,
    },
    "pewter": {
        "label": "Pewter",
        "description": "Softest dark",
        "category": "dark",
        "order": 2,
    },
    "ash": {
        "label": "Ash",
        "description": "Low-glare light",
        "category": "light",
        "order": 0,
    },
    "fog": {
        "label": "Fog",
        "description": "Balanced light",
        "category": "light",
        "order": 1,
        "default": True,
    },
    "chalk": {
        "label": "Chalk",
        "description": "Lightest neutral",
        "category": "light",
        "order": 2,
    },
    "matcha": {
        "label": "Venom",
        "description": "Warm oat and ceremonial green",
        "category": "general",
        "order": 1,
    },
    "blossom": {
        "label": "Kawaii",
        "description": "Blush pink and berry",
        "category": "general",
        "order": 5,
    },
    "sith": {
        "label": "Sith",
        "description": "Onyx black and crimson",
        "category": "general",
        "order": 8,
    },
    "imperial": {
        "label": "Vader",
        "description": "Vader black and crimson",
        "category": "general",
        "order": 9,
        "default": True,
    },
    "singularity": {
        "label": "Singularity",
        "description": "Singularity black and electric blue",
        "category": "general",
        "order": 10,
    },
    "alien": {
        "label": "Alien",
        "description": "Alien black and acid green",
        "category": "general",
        "order": 12,
    },
    "supernova": {
        "label": "Supernova",
        "description": "Eggshell and cobalt blue",
        "category": "general",
        "order": 13,
    },
    "jedi": {
        "label": "Jedi",
        "description": "Eggshell and emerald green",
        "category": "general",
        "order": 13.1,
    },
    "rootkit": {
        "label": "Rootkit",
        "description": "Eggshell and crimson",
        "category": "general",
        "order": 13.2,
    },
    "hacker": {
        "label": "Hacker",
        "description": "CRT green and terminal black",
        "category": "general",
        "order": 11,
    },
    "royal": {
        "label": "Cybercrime",
        "description": "Aubergine and brass",
        "category": "general",
        "order": 14,
    },
    "harbor": {
        "label": "Abyss",
        "description": "Cold navy and ice",
        "category": "general",
        "order": 16,
    },
    "contrast": {
        "label": "Laser",
        "description": "Maximum legibility",
        "category": "general",
        "order": 17,
    },
    "wood": {
        "label": "Whiskey",
        "description": "Deep walnut and amber",
        "category": "general",
        "order": 18,
    },
    "paper": {
        "label": "Manifesto",
        "description": "Cream parchment and saddle",
        "category": "general",
        "order": 20,
    },
}


def normalize_theme_name(name, default=DEFAULT_THEME):
    """Map unknown values onto a supported theme id."""
    return name if name in THEME_INFO else default


def theme_info(name=None):
    return THEME_INFO[normalize_theme_name(name)]


def theme_category(name=None):
    """Return the Settings category for a theme id."""
    return theme_info(name)["category"]


def themes_for_category(category):
    """Return ``(key, info)`` pairs for one category in display order."""
    themes = [(key, info) for key, info in THEME_INFO.items()
              if info["category"] == category]
    return sorted(themes, key=lambda item: item[1].get("order", 0))


def default_theme_for_category(category):
    """Return the designated default theme for a category.

    Core rows are ordered darkest to lightest, so the first entry is not
    necessarily the best default. Prefer an explicit ``default`` marker and
    fall back to the first registered theme for unmarked categories.
    """
    for key, info in THEME_INFO.items():
        if info["category"] == category and info.get("default"):
            return key
    for key, info in THEME_INFO.items():
        if info["category"] == category:
            return key
    return DEFAULT_THEME

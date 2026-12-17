"""Brand mark choices shared by configuration and presentation.

The shell exposes these as an icon-only picker. Brand marks are a dedicated
resource set: they must never be registered as functional icons or replace the
glyphs used by buttons, cards, and navigation elsewhere in the application.

The picker keeps its original sixteen marks and their order, so the 4 x 4 grid
stays stable. The ``brain`` mark is the primary application logo and the
default. ``BRAND_ICON_EXTRAS`` retains marks that saved profiles may still
reference even though the picker no longer shows them.

Configuration accepts any stored string but falls back to the default mark when
a saved icon no longer exists. Legacy ids are kept as aliases so previously
saved profiles do not silently lose their selection.
"""

DEFAULT_BRAND_ICON = "brain"

LEGACY_BRAND_ICON_ALIASES = {
    "logo": "skull",
}

BRAND_ICON_CHOICES = (
    "brain",
    "neuron",
    "chip",
    "robot",
    "helix",
    "atom",
    "terminal",
    "shield",
    "database",
    "container",
    "network",
    "browser",
    "layers",
    "chart",
    "pyramid",
    "benzene",
)

# Marks that are no longer offered in the picker but remain valid so an
# existing profile keeps its selected sidebar and window icon.
BRAND_ICON_EXTRAS = (
    "skull",
    "tree",
    "cog",
    "aperture",
    "pulse",
    "drone",
    "vortex",
    "infinity",
    "exponential",
    "cube",
)

BRAND_ICON_LABELS = {
    "brain": "Brain",
    "neuron": "Neuron",
    "chip": "Chip",
    "robot": "Robot",
    "helix": "Helix",
    "atom": "Atom",
    "terminal": "Terminal",
    "shield": "Shield",
    "database": "Database",
    "container": "Container",
    "network": "Network",
    "browser": "Browser",
    "layers": "Layers",
    "chart": "Stock chart",
    "pyramid": "Pyramid",
    "benzene": "Benzene ring",
    "skull": "Skull",
    "tree": "Tree",
    "cog": "Cog",
    "aperture": "Aperture",
    "pulse": "Pulse",
    "drone": "Drone",
    "vortex": "Vortex",
    "infinity": "Infinity",
    "exponential": "Exponential",
    "cube": "Cube",
}


def normalize_brand_icon(name):
    """Return a supported brand icon id, falling back to the default."""
    value = str(name or "").strip()
    value = LEGACY_BRAND_ICON_ALIASES.get(value, value)
    if value in BRAND_ICON_CHOICES or value in BRAND_ICON_EXTRAS:
        return value
    return DEFAULT_BRAND_ICON

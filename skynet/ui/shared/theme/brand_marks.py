"""AI and machine themed brand marks for the shell icon picker.

Brand marks are a dedicated resource set. They are resolved through
``brand_icon_pixmap``/``brand_icon`` and are deliberately not registered in the
functional icon table, so choosing a mark can never replace a button, card, or
navigation glyph.

Each mark is a tintable 24x24 glyph drawn with the same optical weight as the
functional icon set. Filled accents use ``currentColor`` so the marks recolor
with the active theme and stay legible on both light and dark surfaces.

The picker's original sixteen marks keep their ids and order so the grid stays
stable across releases. Marks that happen to share an id with a functional icon
(for example ``terminal`` or ``layers``) carry their own drawing here; the two
tables are never merged, so a brand choice cannot replace an app-wide glyph.
"""

from .brain_icon import BRAIN as _BRAIN

_SKULL = (
    '<path d="M12 2.4C8.1 2.4 5.0 5.2 4.7 9.2C4.5 11.0 5.3 12.8 6.6 '
    '14.0L7.6 14.9L6.9 15.7C6.4 16.3 6.6 17.1 7.3 17.5L7.6 17.7V18.8C7.6 '
    '19.8 8.6 20.6 9.8 20.6H14.2C15.4 20.6 16.4 19.8 16.4 18.8V17.7L16.7 '
    '17.5C17.4 17.1 17.6 16.3 17.1 15.7L16.4 14.9L17.4 14.0C18.7 12.8 19.5 '
    '11.0 19.3 9.2C19.0 5.2 15.9 2.4 12 2.4ZM6.7 8.8L10.6 9.8L9.7 11.9C8.4 '
    '12.0 7.2 11.3 6.7 10.2ZM17.3 8.8L13.4 9.8L14.3 11.9C15.6 12.0 16.8 '
    '11.3 17.3 10.2ZM10.95 12.15h2.10L12 15.05ZM8.9 15.8H15.1C15.4 15.8 '
    '15.6 16.1 15.5 16.4L14.9 18.7C14.7 19.4 14.1 19.8 13.4 19.8H10.6C9.9 '
    '19.8 9.3 19.4 9.1 18.7L8.5 16.4C8.4 16.1 8.6 15.8 8.9 '
    '15.8ZM9.300 15.800L10.150 19.200L11.000 15.800ZM13.000 15.800L13.850 '
    '19.200L14.700 15.800ZM10.980 19.800L11.400 18.400L11.820 '
    '19.800ZM12.180 19.800L12.600 18.400L13.020 19.800Z" '
    'fill-rule="evenodd" fill="currentColor" stroke="none"/>'
)

_SPIRAL = (
    '<path d="M13.80 12.00C13.96 12.59 13.79 13.35 13.25 13.90C12.71 14.44 '
    '11.81 14.73 10.92 14.52C10.03 14.31 9.18 13.59 8.84 12.57C8.49 '
    '11.56 8.68 10.29 9.45 9.34C10.22 8.38 11.56 7.80 12.93 7.95C14.29 '
    '8.10 15.65 9.00 16.33 10.37C17.02 11.74 16.99 13.55 16.13 15.00C15.27 '
    '16.45 13.59 17.49 11.75 17.57C9.91 17.64 7.97 16.73 6.81 15.10C5.66 '
    '13.47 5.34 11.17 6.13 9.17C6.92 7.17 8.81 5.54 11.06 5.08C13.32 '
    '4.61 15.88 5.35 17.62 7.09C19.35 8.84 20.19 11.55 19.64 14.11C19.10 '
    '16.67 17.18 18.99 14.60 19.99"/>'
)

_GEAR = (
    '<path d="M10.61 5.96 10.65 3.51 13.35 3.51 13.39 5.96 15.29 6.74 '
    '17.05 5.04 18.96 6.95 17.26 8.71 18.04 10.61 20.49 10.65 20.49 '
    '13.35 18.04 13.39 17.26 15.29 18.96 17.05 17.05 18.96 15.29 17.26 '
    '13.39 18.04 13.35 20.49 10.65 20.49 10.61 18.04 8.71 17.26 6.95 '
    '18.96 5.04 17.05 6.74 15.29 5.96 13.39 3.51 13.35 3.51 10.65 5.96 '
    '10.61 6.74 8.71 5.04 6.95 6.95 5.04 8.71 6.74Z"/>'
    '<circle cx="12" cy="12" r="2.7"/>'
)

BRAND_MARK_PATHS = {
    'brain': _BRAIN,
    'skull': _SKULL,
    'neuron': (
        '<circle cx="7.2" cy="12" r="2.9"/>'
        '<circle cx="7.2" cy="12" r="0.9" fill="currentColor" stroke="none"/>'
        '<path d="M7.2 9.1V5.4M7.2 14.9v3.7M4.3 12H2.2M5.1 9.9 3.3 8.1'
        'M5.1 14.1 3.3 15.9"/>'
        '<path d="M10.1 12h6.3"/>'
        '<path d="M16.4 12l3.2-3M16.4 12h3.2M16.4 12l3.2 3"/>'
    ),
    'tree': (
        '<path d="M12 4 6.8 10.5M12 4 17.2 10.5'
        'M6.8 10.5 3.5 18.5M6.8 10.5 9 18.5'
        'M17.2 10.5 15 18.5M17.2 10.5 20.5 18.5"/>'
        '<circle cx="12" cy="4" r="1.6" fill="currentColor" stroke="none"/>'
        '<circle cx="6.8" cy="10.5" r="1.4" fill="currentColor" stroke="none"/>'
        '<circle cx="17.2" cy="10.5" r="1.4" fill="currentColor" stroke="none"/>'
        '<circle cx="3.5" cy="18.5" r="1.15" fill="currentColor" stroke="none"/>'
        '<circle cx="9" cy="18.5" r="1.15" fill="currentColor" stroke="none"/>'
        '<circle cx="15" cy="18.5" r="1.15" fill="currentColor" stroke="none"/>'
        '<circle cx="20.5" cy="18.5" r="1.15" fill="currentColor" stroke="none"/>'
    ),
    'chip': (
        '<rect x="6" y="6" width="12" height="12" rx="2.2"/>'
        '<rect x="9.4" y="9.4" width="5.2" height="5.2" rx="1.2"/>'
        '<path d="M9 3.6V6M12 3.6V6M15 3.6V6M9 18v2.4M12 18v2.4M15 18v2.4'
        'M3.6 9H6M3.6 12H6M3.6 15H6M18 9h2.4M18 12h2.4M18 15h2.4"/>'
    ),
    # The original picker marks. Some ids also exist in the functional icon
    # table, but these drawings are brand-only and must not be merged there.
    'robot': (
        '<path d="M12 3.2V5.5"/><circle cx="12" cy="2.8" r="0.9" '
        'fill="currentColor" stroke="none"/><rect x="5" y="5.5" width="14" '
        'height="11" rx="2.5"/><circle cx="9.2" cy="10.2" r="1.2" '
        'fill="currentColor" stroke="none"/><circle cx="14.8" cy="10.2" r="1.2" '
        'fill="currentColor" stroke="none"/><path d="M8.5 13.8h7"/><path d="M3 '
        '9.5v3M21 9.5v3M9 16.5v3M15 16.5v3"/>'
    ),
    'terminal': (
        '<rect x="3" y="4.5" width="18" height="15" rx="2.2"/><path d="M7 9.5 '
        '10.2 12 7 14.5M12 14.5h4.5"/>'
    ),
    'shield': (
        '<path d="M12 3.2 4.5 6.4v5.3c0 4.6 3.2 8.2 7.5 9.3 4.3-1.1 7.5-4.7 '
        '7.5-9.3V6.4Z"/><path d="M9.5 12.2 11.3 14l3.5-3.8"/>'
    ),
    'database': (
        '<ellipse cx="12" cy="6.2" rx="7" ry="2.6"/><path d="M5 6.2v11.6c0 1.4 '
        '3.1 2.6 7 2.6s7-1.2 7-2.6V6.2"/><path d="M5 12c0 1.4 3.1 2.6 7 '
        '2.6s7-1.2 7-2.6"/>'
    ),
    'container': (
        '<path d="M12 3.4 4.2 7.8v8.4L12 20.6l7.8-4.4V7.8Z"/><path d="M4.2 7.8 '
        '12 12.2l7.8-4.4M12 12.2v8.4"/>'
    ),
    'network': (
        '<circle cx="12" cy="5.2" r="2.1"/><circle cx="5.6" cy="17.2" '
        'r="2.1"/><circle cx="18.4" cy="17.2" r="2.1"/><path d="M10.8 7 6.8 '
        '15.3M13.2 7l4 8.3M7.7 17.2h8.6"/>'
    ),
    'browser': (
        '<rect x="3" y="4.5" width="18" height="15" rx="2.2"/><path d="M3 '
        '8.8h18M9.5 8.8v10.7"/>'
    ),
    'layers': (
        '<path d="M12 4.2 3.8 8.4 12 12.6l8.2-4.2Z"/><path d="M3.8 12.2 12 '
        '16.4l8.2-4.2"/><path d="M3.8 16 12 20.2l8.2-4.2"/>'
    ),
    'chart': (
        '<path d="M3.5 4.5v15h17"/><path d="M6.2 16 9.5 11.5 12.5 13.8 16 8 18.2 '
        '9.5 20.5 5.5"/>'
    ),
    'pyramid': (
        '<path d="M12 3.5 3.8 17.5 12 20.5l8.2-3Z"/><path d="M12 3.5v17"/>'
    ),
    'cog': _GEAR,
    'helix': (
        '<path d="M8.2 3c0 3.8 7.6 3.8 7.6 9s-7.6 5.2-7.6 9"/>'
        '<path d="M15.8 3c0 3.8-7.6 3.8-7.6 9s7.6 5.2 7.6 9"/>'
        '<path d="M10.1 5.8h3.8M9.2 9.2h5.6M9.2 14.8h5.6M10.1 18.2h3.8"/>'
    ),
    'atom': (
        # Geometry of the Unicode ATOM SYMBOL, U+269B.
        '<g stroke-width="1.5">'
        '<ellipse cx="12" cy="12" rx="2.6" ry="8.8"/>'
        '<ellipse cx="12" cy="12" rx="2.6" ry="8.8" transform="rotate(60 12 12)"/>'
        '<ellipse cx="12" cy="12" rx="2.6" ry="8.8" transform="rotate(120 12 12)"/>'
        '</g>'
        '<circle cx="12" cy="12" r="1.5" fill="currentColor" stroke="none"/>'
    ),
    'aperture': (
        '<circle cx="12" cy="12" r="8.3"/>'
        '<path d="M12 8.5 15 10.3v3.4L12 15.5 9 13.7v-3.4Z"/>'
        '<path d="M12 8.5 16.15 4.81M15 10.3 20.3 12M15 13.7 16.15 19.19'
        'M12 15.5 7.85 19.19M9 13.7 3.7 12M9 10.3 7.85 4.81"/>'
    ),
    'pulse': '<path d="M2.6 13h4.2l2.1-6.1 4 12.2 2.3-6.1h6.2"/>',
    'drone': (
        '<circle cx="5.6" cy="5.6" r="2.6"/>'
        '<circle cx="18.4" cy="5.6" r="2.6"/>'
        '<circle cx="5.6" cy="18.4" r="2.6"/>'
        '<circle cx="18.4" cy="18.4" r="2.6"/>'
        '<circle cx="5.6" cy="5.6" r="1" fill="currentColor" stroke="none"/>'
        '<circle cx="18.4" cy="5.6" r="1" fill="currentColor" stroke="none"/>'
        '<circle cx="5.6" cy="18.4" r="1" fill="currentColor" stroke="none"/>'
        '<circle cx="18.4" cy="18.4" r="1" fill="currentColor" stroke="none"/>'
        '<path d="M10.44 10.44 7.44 7.44M13.56 10.44 16.56 7.44'
        'M10.44 13.56 7.44 16.56M13.56 13.56 16.56 16.56"/>'
        '<circle cx="12" cy="12" r="2.2" fill="currentColor" stroke="none"/>'
    ),
    'vortex': _SPIRAL,
    'benzene': (
        # Geometry of the Unicode BENZENE RING symbol, U+232C.
        '<path d="M12 2.8 19.97 7.4v9.2L12 21.2 4.03 16.6V7.4Z"/>'
        '<path d="M6.3 8.4v7.2M12.7 6.1l4.8 2.8M17.5 15.1l-4.8 2.8"/>'
    ),
    'infinity': (
        '<path d="M12 12C10.5 9.3 8.8 7.5 6.85 7.5a4.5 4.5 0 0 0 0 9'
        'c1.95 0 3.65-1.8 5.15-4.5 1.5-2.7 3.2-4.5 5.15-4.5a4.5 4.5 0 0 1'
        ' 0 9c-1.95 0-3.65-1.8-5.15-4.5Z"/>'
    ),
    'exponential': (
        '<path d="M5 3V20.5H21"/>'
        '<path d="M5.4 20.1C10 20 13.5 17.5 15.5 13 17 9.5 18.5 7 18.5 3.5"/>'
    ),
    'cube': (
        '<path d="M12 2.8 19.4 7v9.8L12 21.2l-7.4-4.4V7Z"/>'
        '<path d="M4.6 7 12 11.4 19.4 7M12 11.4v9.8"/>'
    ),
}

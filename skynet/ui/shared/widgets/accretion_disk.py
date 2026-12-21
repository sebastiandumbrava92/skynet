"""Accretion-disk anchor geometry and attraction warp for the hovered mark.

The final long-interaction form is a stylised edge-on, gravitationally lensed
accretion disk: a thin luminous band across the middle, a broad upper arch, a
smaller lower arch, and an empty (invisible) singularity in the middle.  No
black hole shadow, photon ring, or opaque dark disc is ever painted; the dark
cavity is just absence of glyph pixels.

The transition does not swap in a different image or palette.  The base glyph
is always the image being warped.  ``warp_glyph_geometry`` combines the
quantum pinch-off field (continuous wavy geometric strain curves) and the
gravitational anchor field (band and lensed arches) as one continuous forward
splatting coordinate map, so the separated lobes stretch smoothly onto the
disk without a cut.  Premultiplied colour is carried with each pixel and
normalised on overlap, keeping hue consistent with the warping geometry.
Running the field backwards reforms the brain on release.  There is no spin or
rotation animation.  Mouse movement still drives pose/local response through
the quantum warp and the disk motion metadata (roll, beaming, cursor
hotspot/vortex, flash).

``render_accretion_disk`` is an optional standalone projection of the same
geometry using theme-derived accent tokens; the live mark does not composite
it, keeping the glyph's own pixels and colors throughout.
"""

from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage

try:  # NumPy is optional in Skynet; the disk stays off without it.
    import numpy as np
except ImportError:  # pragma: no cover - exercised only without NumPy
    np = None

# Disk geometry in the mark buffer's normalized [-1, 1] square.  The half-width
# of the horizontal disk band equals ``DISK_OUTER_RADIUS``.
DISK_OUTER_RADIUS = 0.72
DISK_RENDER_RES = 160
DISK_MAX_RES = 192

# Texture tile dimensions (radius rows x periodic azimuth columns).
_TILE_R = 80
_TILE_PHI = 384

# Geometry ratios relative to the disk half-width.  These follow the lensed
# edge-on silhouette: thin band, tall upper arch, narrower lower arch, and a
# circular inner cavity left empty so the singularity itself is invisible.
_BAND_HALF = 0.052
_INNER_RATIO = 0.345
_TOP_WIDTH = 1.00
_TOP_HEIGHT = 0.68
_TOP_POWER = 1.6
_BOTTOM_WIDTH = 0.56
_BOTTOM_HEIGHT = 0.59

# Anchor geometry: the brain pixels are pulled by a strong attractive field
# toward outlines tracing the disk: the horizontal band line, three radial
# contours in the upper lensed arch, and two in the lower arch.
_ANCHOR_TOP_FRACTIONS = (0.12, 0.45, 0.80)
_ANCHOR_BOTTOM_FRACTIONS = (0.25, 0.75)
COLLAPSE_WORK_RES = 192

# Geometric separation / pinch-off tuning.  Separation is a continuous
# strain field: pixels are compressed along the tangent of each pinch curve
# and gently pulled outward along its normal.  Nothing is sliced, masked or
# displaced across a discontinuity, so the lobes neck down into a thin pinch
# and remain connected to the gravitational pull field that follows.
_SEPARATION_PINCH = 0.50
_SEPARATION_STRETCH = 0.24
_SEPARATION_LEAD = 0.055
_SEPARATION_FALLOFF = 0.18

# Gravitational pull tuning.  The final form uses a stronger maximum pull so
# the fractured quantum distortion visibly condenses onto the disk anchors;
# the pull eases in only after the pinch-off has formed and grows smoothly
# across every accretion energy scale.
_ACCRETION_MAX_PULL = 0.955
_SINGULARITY_MAX_PULL = 0.985
_SINGULARITY_PULL_BOOST = 0.055
_ACCRETION_PULL_POWER = 1.15
_ACCRETION_PULL_BASE_STRENGTH = 0.78
_ACCRETION_PULL_STAGE_GAIN = 0.22
_SEPARATION_PULL_START = 0.18
_SEPARATION_PULL_FULL = 0.92
_ANCHOR_SOFTNESS = 0.052

_TAU = 2.0 * math.pi


def available() -> bool:
    """Return True when the NumPy renderer can run."""
    return np is not None


def _mix_rgb(first, second, amount):
    return tuple(
        first[index] + (second[index] - first[index]) * amount
        for index in range(3)
    )


def _scale_rgb(color, factor):
    return tuple(max(0.0, min(1.0, channel * factor)) for channel in color)


@lru_cache(maxsize=64)
def theme_accretion_palette(accent_hex, alt_hex, hover_hex):
    """Return five RGB stops from cool outer disk to white-hot inner edge.

    Neutral themes keep their grey luminance ladder; coloured themes keep the
    accent hue, darkening toward the outer rim and lifting toward a light
    incandescent core.  Stops run outer -> inner (dark -> hot).
    """
    accent = QColor(accent_hex)
    alt = QColor(alt_hex)
    hover = QColor(hover_hex)
    if not accent.isValid():
        accent = QColor("#e8e8e8")
    if not alt.isValid():
        alt = accent
    if not hover.isValid():
        hover = accent
    a = (accent.redF(), accent.greenF(), accent.blueF())
    b = (alt.redF(), alt.greenF(), alt.blueF())
    h = (hover.redF(), hover.greenF(), hover.blueF())
    white = (1.0, 1.0, 1.0)
    stops = (
        _scale_rgb(_mix_rgb(a, b, 0.35), 0.42),
        _scale_rgb(a, 0.68),
        a,
        _mix_rgb(a, h, 0.65),
        _mix_rgb(_mix_rgb(a, h, 0.85), white, 0.35),
    )
    return tuple(
        tuple(max(0.0, min(1.0, channel)) for channel in stop)
        for stop in stops
    )


def _build_texture():
    """Build one seamless polar turbulence tile (slow, cached once)."""
    rng = np.random.default_rng(0x5C7E7)
    rows = np.linspace(0.0, 1.0, _TILE_R, dtype=np.float32)[:, None]
    cols = np.linspace(
        0.0, _TAU, _TILE_PHI, endpoint=False, dtype=np.float32,
    )[None, :]
    tile = np.zeros((_TILE_R, _TILE_PHI), dtype=np.float32)
    # Long tangential filaments: high radial frequency, low azimuth frequency.
    for _ in range(24):
        nr = int(rng.integers(6, 34))
        nphi = int(rng.integers(1, 7))
        amp = rng.uniform(0.5, 1.0) / (
            1.0 + 0.04 * (nr - 6) + 0.12 * (nphi - 1))
        phase = rng.uniform(0.0, _TAU)
        tile += amp * np.sin(_TAU * nr * rows + nphi * cols + phase)
    # Finer turbulent ripples.
    for _ in range(20):
        nr = int(rng.integers(10, 46))
        nphi = int(rng.integers(2, 15))
        amp = rng.uniform(0.2, 0.55) / (1.0 + 0.03 * nr)
        phase = rng.uniform(0.0, _TAU)
        tile += amp * np.sin(_TAU * nr * rows + nphi * cols + phase)
    # Large-scale mottling keeps the rings from reading as perfect bands.
    for _ in range(10):
        nr = int(rng.integers(1, 8))
        nphi = int(rng.integers(1, 5))
        amp = rng.uniform(0.3, 0.8)
        phase = rng.uniform(0.0, _TAU)
        tile += amp * np.sin(_TAU * nr * rows + nphi * cols + phase)
    tile -= float(tile.mean())
    tile /= max(float(tile.std()), 1e-6)
    base = np.clip(0.48 + 0.34 * tile, 0.0, 1.0)
    ridge = np.clip((base - 0.52) * 2.4, 0.0, 1.0) ** 1.6
    combined = np.clip(0.72 * base**1.15 + 0.55 * ridge, 0.0, 1.0)
    return np.ascontiguousarray(combined, dtype=np.float32)


@lru_cache(maxsize=1)
def _texture():
    if np is None:
        return None
    return _build_texture()


@lru_cache(maxsize=32)
def _palette_tables(palette):
    if np is None:
        return None
    stops = np.asarray(palette, dtype=np.float32)
    # Intensity -> tone -> colour LUT indexed by pre-saturation emission.
    steps = 512
    emission = np.linspace(0.0, 2.4, steps, dtype=np.float32)
    alpha = 1.0 - np.exp(-2.15 * emission)
    alpha = np.clip(alpha * 1.10, 0.0, 1.0)
    color_pos = np.clip(alpha, 0.0, 1.0) * (len(stops) - 1)
    lo = np.floor(color_pos).astype(np.int32)
    hi = np.minimum(lo + 1, len(stops) - 1)
    frac = (color_pos - lo)[:, None]
    rgb = stops[lo] * (1.0 - frac) + stops[hi] * frac
    # Premultiplied BGR float LUT for direct uint8 output.
    premul = np.empty((steps, 4), dtype=np.float32)
    premul[:, 0] = np.clip(rgb[:, 2] * alpha, 0.0, 1.0)
    premul[:, 1] = np.clip(rgb[:, 1] * alpha, 0.0, 1.0)
    premul[:, 2] = np.clip(rgb[:, 0] * alpha, 0.0, 1.0)
    premul[:, 3] = alpha
    return premul.astype(np.float32)


@lru_cache(maxsize=8)
def _grid(size):
    if np is None:
        return None
    half = size / 2.0
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    x = (xx + 0.5 - half) / half
    y = (yy + 0.5 - half) / half
    return x, y


def _smoothstep(start, end, value):
    t = np.clip(
        (value - start) / max(1e-6, end - start), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def accretion_glyph_retention(level):
    """Return remaining un-warped glyph visibility (1..0) for the morph.

    The geometric morph saturates before the final energy scales; the last
    stages continue to raise quantum distortion, dispersion, glow and flashes
    so every accretion energy scale remains distinct.
    """
    t = max(0.0, min(1.0, (float(level) - 0.06) / 0.68))
    t = t * t * (3.0 - 2.0 * t)
    return 1.0 - t


def _band_half_height(x):
    u = np.clip(x / DISK_OUTER_RADIUS, -1.0, 1.0)
    return (
        _BAND_HALF * DISK_OUTER_RADIUS
        * (0.55 + 0.45 * np.sqrt(np.maximum(1.0 - u * u, 0.0)))
    )


def _radial_extent(theta, width_ratio, height_ratio, power):
    c = np.abs(np.cos(theta)) / (width_ratio * DISK_OUTER_RADIUS)
    s = np.abs(np.sin(theta)) / (height_ratio * DISK_OUTER_RADIUS)
    return 1.0 / (c ** power + s ** power) ** (1.0 / power)


def _disk_geometry(x, y):
    """Return masks and component coordinates for the lensed disk shape."""
    radius = np.hypot(x, y)
    theta = np.arctan2(y, x)
    inner = _INNER_RATIO * DISK_OUTER_RADIUS

    band_half = _band_half_height(x)
    in_band = (
        (np.abs(x) <= DISK_OUTER_RADIUS) & (np.abs(y) <= band_half))
    band_u = np.clip(x / DISK_OUTER_RADIUS, -1.0, 1.0)
    band_v = np.clip(y / np.maximum(band_half, 1e-5), -1.0, 1.0)

    top_out = _radial_extent(
        theta, _TOP_WIDTH, _TOP_HEIGHT, _TOP_POWER)
    bottom_out = _radial_extent(theta, _BOTTOM_WIDTH, _BOTTOM_HEIGHT, 2.0)
    in_top = (y < 0.0) & (radius >= inner) & (radius <= top_out)
    in_bottom = (y > 0.0) & (radius >= inner) & (radius <= bottom_out)
    top_u = np.clip(
        (radius - inner) / np.maximum(top_out - inner, 1e-5), 0.0, 1.0)
    bottom_u = np.clip(
        (radius - inner) / np.maximum(bottom_out - inner, 1e-5), 0.0, 1.0)
    top_a = np.clip((theta + math.pi) / math.pi, 0.0, 1.0)
    bottom_a = np.clip(1.0 - theta / math.pi, 0.0, 1.0)
    return {
        "in_band": in_band,
        "band_u": band_u,
        "band_v": band_v,
        "in_top": in_top,
        "top_u": top_u,
        "top_a": top_a,
        "in_bottom": in_bottom,
        "bottom_u": bottom_u,
        "bottom_a": bottom_a,
    }


def _sample(texture, rho, phi, shear=0.0):
    """Bilinear sample the periodic polar texture at normalized radius/angle."""
    nr, nphi = texture.shape
    rows = np.clip(rho, 0.0, 1.0) * (nr - 1)
    r0 = rows.astype(np.int32)
    r1 = np.minimum(r0 + 1, nr - 1)
    fr = (rows - r0).astype(np.float32)
    phase = phi + shear * (np.clip(rho, 0.0, 1.0) - 0.5)
    cols = (np.mod(phase, _TAU) / _TAU) * nphi
    c0 = cols.astype(np.int32) % nphi
    c1 = (c0 + 1) % nphi
    fc = (cols - np.floor(cols)).astype(np.float32)
    top = texture[r0, c0] * (1.0 - fc) + texture[r0, c1] * fc
    bottom = texture[r1, c0] * (1.0 - fc) + texture[r1, c1] * fc
    return top * (1.0 - fr) + bottom * fr


def _emission(x, y, texture, pointer, motion, beam_angle, flash):
    """Evaluate the static edge-on lensed-disk emission on the pixel grid."""
    geo = _disk_geometry(x, y)
    px, py = pointer
    hotspot = 1.0 / (
        1.0 + 22.0 * ((x - px) ** 2 + (y - py) ** 2))
    local_swirl = hotspot * (0.45 + 0.65 * motion)
    total = np.zeros_like(x, dtype=np.float32)

    in_band = geo["in_band"]
    u = geo["band_u"]
    v = geo["band_v"]
    band_tex = _sample(
        texture,
        0.48 + 0.28 * v,
        u * 3.5 + local_swirl,
        shear=0.0,
    )
    env_x = np.clip(1.0 - u ** 4, 0.0, 1.0) ** 0.35
    env_y = np.clip(1.0 - v * v, 0.0, 1.0) ** 0.58
    core = np.exp(-(v / 0.35) ** 2)
    band = env_x * env_y * (0.62 + 1.02 * band_tex + 0.55 * core)
    total = np.where(in_band, band, total)

    for region, radial_key, angle_key, scale in (
        ("in_top", "top_u", "top_a", 1.0),
        ("in_bottom", "bottom_u", "bottom_a", 0.88),
    ):
        mask = geo[region]
        radial = geo[radial_key]
        angle = geo[angle_key]
        arch_tex = _sample(
            texture,
            radial,
            angle * _TAU * 1.2 + local_swirl,
            shear=2.0,
        )
        inner_ridge = np.exp(-((radial - 0.05) / 0.055) ** 2)
        envelope = (
            _smoothstep(0.0, 0.035, radial)
            * (1.0 - _smoothstep(0.60, 1.0, radial)) ** 1.15
        )
        body = (
            envelope
            * (0.32 + 1.20 * arch_tex + 0.70 * inner_ridge)
            * (0.85 + 0.35 * (1.0 - radial))
            * scale
        )
        total = np.where(mask, np.maximum(total, body), total)

    # Pointer motion / position modulates brightness and beaming, never the
    # disk's rotation.  The bright side follows velocity direction.
    radius = np.maximum(np.hypot(x, y), 1e-4)
    beam_cos = (
        math.cos(beam_angle) * x + math.sin(beam_angle) * y
    ) / radius
    beam = 0.92 + 0.18 * beam_cos
    total *= beam
    total *= 1.0 + hotspot * (0.35 + 0.55 * motion)
    total *= 1.0 + 0.45 * flash
    return np.maximum(total, 0.0)


def render_accretion_disk(
    size=DISK_RENDER_RES,
    *,
    time=0.0,
    level=1.0,
    cos_tilt=0.74,
    roll=0.0,
    beam_angle=0.0,
    pointer_x=0.0,
    pointer_y=0.0,
    motion_x=0.0,
    motion_y=0.0,
    motion_strength=0.0,
    accel_strength=0.0,
    turn=0.0,
    flash=0.0,
    palette=None,
):
    """Render the static edge-on accretion disk as an ARGB ``QImage``.

    The geometry is the lensed band + upper arch + lower arch; the centre is
    transparent (no black hole shadow or photon ring is painted).  The spiral
    texture does not rotate.  ``level`` fades the procedural glow in, while
    ``roll``/``cos_tilt``, pointer position/motion and ``flash`` provide the
    pointer-driven pose and local response.  Returns ``None`` when NumPy is
    unavailable or ``level`` is effectively zero.
    """
    if np is None:
        return None
    try:
        size = max(48, int(size))
    except (TypeError, ValueError):
        size = DISK_RENDER_RES
    level = max(0.0, min(1.0, float(level)))
    if level <= 0.002:
        return None
    texture = _texture()
    if texture is None:
        return None
    if palette is None:
        palette = theme_accretion_palette("#e8e8e8", "#b7b7b7", "#f5f5f5")
    luts = _palette_tables(tuple(tuple(stop) for stop in palette))
    x0, y0 = _grid(size)

    cos_tilt = max(0.10, min(1.0, float(cos_tilt)))
    vertical = 0.94 + 0.10 * ((cos_tilt - 0.45) / 0.55)
    roll = float(roll)
    c, s = math.cos(roll), math.sin(roll)
    x = (c * x0 - s * y0) / max(vertical, 0.2)
    y = (s * x0 + c * y0)
    pointer = (float(pointer_x), float(pointer_y))
    motion = max(0.0, min(1.0, float(motion_strength)))
    flash = max(0.0, min(1.0, float(flash)))
    total = _emission(
        x, y, texture, pointer, motion, float(beam_angle), flash)

    # Gentle brightness breathing; no rotation/spin phase exists.
    total *= 0.97 + 0.03 * math.sin(float(time) * 1.9)
    lut_idx = np.clip(
        (total * ((luts.shape[0] - 1) / 2.4)).astype(np.int32),
        0, luts.shape[0] - 1,
    )
    bgra = luts[lut_idx]
    morph = 1.0 - accretion_glyph_retention(level)
    opacity = _smoothstep(0.15, 1.0, morph)
    if opacity < 0.999:
        bgra = bgra * np.float32(opacity)
    return _image_from_bgra(bgra)


def _anchor_field(x, y):
    """Return the continuous soft-nearest accretion anchor for each pixel.

    Anchors trace the accretion-disk form: the horizontal band segment, three
    concentric contours through the upper lensed arch, and two through the
    lower arch.  Instead of a hard Voronoi switch between anchors (which can
    tear the pulled glyph), all nearby anchors contribute with smooth
    distance-based weights.  The resulting continuous attraction field pulls
    every glyph pixel smoothly toward the lensed form with no seams.
    """
    shape = x.shape
    weight_sum = np.zeros(shape, dtype=np.float32)
    anchor_x = np.zeros(shape, dtype=np.float32)
    anchor_y = np.zeros(shape, dtype=np.float32)
    inv_two_sigma_sq = 1.0 / (2.0 * _ANCHOR_SOFTNESS ** 2)

    def accumulate(px, py, gate=1.0):
        nonlocal weight_sum, anchor_x, anchor_y
        dist_sq = (x - px) ** 2 + (y - py) ** 2
        weight = gate * np.exp(-dist_sq * inv_two_sigma_sq)
        weight_sum = weight_sum + weight
        anchor_x = anchor_x + px * weight
        anchor_y = anchor_y + py * weight

    # Horizontal band anchor: nearest point on the disk line segment.
    band_x = np.clip(x, -DISK_OUTER_RADIUS, DISK_OUTER_RADIUS)
    accumulate(band_x, np.zeros(shape, dtype=np.float32))

    theta = np.arctan2(y, x)
    inner = _INNER_RATIO * DISK_OUTER_RADIUS
    top_gate = 1.0 - _smoothstep(0.0, 0.16, y)
    top_out = _radial_extent(
        theta, _TOP_WIDTH, _TOP_HEIGHT, _TOP_POWER)
    for fraction in _ANCHOR_TOP_FRACTIONS:
        curve_r = inner + fraction * (top_out - inner)
        accumulate(
            curve_r * np.cos(theta),
            curve_r * np.sin(theta),
            top_gate,
        )

    bottom_gate = _smoothstep(-0.16, 0.0, y)
    bottom_out = _radial_extent(
        theta, _BOTTOM_WIDTH, _BOTTOM_HEIGHT, 2.0)
    for fraction in _ANCHOR_BOTTOM_FRACTIONS:
        curve_r = inner + fraction * (bottom_out - inner)
        accumulate(
            curve_r * np.cos(theta),
            curve_r * np.sin(theta),
            bottom_gate,
        )

    weight_sum = np.maximum(weight_sum, 1e-9)
    return anchor_x / weight_sum, anchor_y / weight_sum


@lru_cache(maxsize=8)
def _anchor_grid(size):
    if np is None:
        return None
    grid = _grid(size)
    if grid is None:
        return None
    x, y = grid
    return _anchor_field(x, y)


def collapse_glyph_to_disk(source, *, level):
    """Pull the rendered glyph pixels into the lensed accretion-disk outline.

    A strong attractive field pulls every glyph pixel toward the nearest point
    on the accretion-disk anchor outline (band + upper/lower arch contours).
    The forward mapping is ``q = p + s * (anchor(p) - p)``; its inverse is
    evaluated directly so the visible glyph pixels stretch and condense onto
    the outline as ``level`` rises.  There is no rotation or spin.  Running
    the same field backwards returns the warped pixels to the brain glyph.
    Returns ``None`` while the morph is inactive.
    """
    if np is None or source is None or source.isNull():
        return None
    morph = 1.0 - accretion_glyph_retention(level)
    if morph <= 0.002:
        return None
    try:
        work_size = max(48, int(COLLAPSE_WORK_RES))
    except (TypeError, ValueError):
        work_size = COLLAPSE_WORK_RES
    if source.format() != QImage.Format.Format_ARGB32_Premultiplied:
        source = source.convertToFormat(
            QImage.Format.Format_ARGB32_Premultiplied)
    if max(source.width(), source.height()) > work_size:
        work = source.scaled(
            work_size, work_size,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    else:
        work = source
    width, height = work.width(), work.height()
    if width <= 1 or height <= 1:
        return None
    src = np.frombuffer(
        work.constBits(), dtype=np.uint8, count=width * height * 4,
    ).reshape(height, width, 4).astype(np.float32)

    anchor = _anchor_grid(max(width, height))
    if anchor is None:
        return None
    anchor_x, anchor_y = anchor
    if anchor_x.shape != (height, width):
        anchor_x = anchor_x[:height, :width]
        anchor_y = anchor_y[:height, :width]
    grid = _grid(max(width, height))
    if grid is None:
        return None
    x, y = grid
    if x.shape != (height, width):
        x = x[:height, :width]
        y = y[:height, :width]

    pull = min(0.88, 0.92 * (morph ** 0.75))
    scale = 1.0 / max(1.0 - pull, 1e-3)
    # Inverse of the attractive forward map: sample farther from the anchor
    # so the rendered glyph contracts along attraction lines onto the outline.
    sx = anchor_x + (x - anchor_x) * scale
    sy = anchor_y + (y - anchor_y) * scale
    gx = (sx * 0.5 + 0.5) * (width - 1)
    gy = (sy * 0.5 + 0.5) * (height - 1)
    valid = (
        (gx >= 0.0) & (gx <= width - 1.0)
        & (gy >= 0.0) & (gy <= height - 1.0)
    )
    gx = np.clip(gx, 0.0, width - 1.0)
    gy = np.clip(gy, 0.0, height - 1.0)
    x0 = np.floor(gx).astype(np.int32)
    y0 = np.floor(gy).astype(np.int32)
    x1 = np.minimum(x0 + 1, width - 1)
    y1 = np.minimum(y0 + 1, height - 1)
    fx = (gx - x0)[..., None].astype(np.float32)
    fy = (gy - y0)[..., None].astype(np.float32)
    top = src[y0, x0] * (1.0 - fx) + src[y0, x1] * fx
    bottom = src[y1, x0] * (1.0 - fx) + src[y1, x1] * fx
    out = top * (1.0 - fy) + bottom * fy
    out *= valid[..., None].astype(np.float32)

    # Late in the collapse, clip to the exact lensed silhouette so no stray
    # glyph pixels linger inside the invisible central cavity or outside the
    # arches (the attraction itself remains continuous throughout).
    geo = _disk_geometry(x, y)
    band_soft = (
        geo["in_band"]
        * np.clip(1.0 - geo["band_v"] ** 2, 0.0, 1.0) ** 0.45
    )
    top_soft = geo["in_top"] * (
        1.0 - _smoothstep(0.84, 1.0, geo["top_u"]))
    bottom_soft = geo["in_bottom"] * (
        1.0 - _smoothstep(0.84, 1.0, geo["bottom_u"]))
    silhouette = np.maximum(
        band_soft, np.maximum(top_soft, bottom_soft))
    finalize = _smoothstep(0.55, 1.0, morph)
    out *= (1.0 - finalize + finalize * silhouette)[..., None].astype(
        np.float32)

    image = QImage(
        width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    dest = np.frombuffer(
        image.bits(), dtype=np.uint8, count=width * height * 4,
    ).reshape(height, width, 4)
    dest[:] = np.clip(out + 0.5, 0, 255).astype(np.uint8)
    return image


def _image_from_bgra(bgra):
    height, width = bgra.shape[:2]
    image = QImage(
        width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    dest = np.frombuffer(
        image.bits(), dtype=np.uint8, count=width * height * 4,
    ).reshape(height, width, 4)
    dest[:] = np.clip(bgra * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return image


def _shape_coords(width, height):
    """Return normalized [-1, 1] pixel coordinates for a rectangular buffer."""
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    x = ((xx + 0.5) - width * 0.5) / (width * 0.5)
    y = ((yy + 0.5) - height * 0.5) / (height * 0.5)
    return x, y


def _separation_pinch(x, y, level):
    """Pinch glyph coordinates continuously along two wavy strain curves.

    Each curve compresses the coordinate tangent to the curve toward the
    curve centre while stretching gently along its normal.  The mapping has
    no sign discontinuity, mask or gap: neighbouring pixels stay neighbours,
    so the silhouette necks down into connected pinch-off waists instead of
    being cut.  The strain is purely geometric and never uses colour data.
    """
    level = max(0.0, min(1.0, float(level)))
    if level <= 1e-4:
        return x, y
    strength = _SEPARATION_PINCH * level
    stretch = _SEPARATION_STRETCH * level

    # Primary wavy vertical curve: x = lead * sin(5.5 y).
    slope1 = _SEPARATION_LEAD * 5.5 * np.cos(5.5 * y)
    denom1 = np.sqrt(1.0 + slope1 * slope1)
    seam1 = x - _SEPARATION_LEAD * np.sin(5.5 * y)
    sd1 = seam1 / denom1
    normal1_x = 1.0 / denom1
    normal1_y = -slope1 / denom1
    tangent1_x = slope1 / denom1
    tangent1_y = 1.0 / denom1
    profile1 = np.exp(-(sd1 / _SEPARATION_FALLOFF) ** 2)
    push1 = stretch * sd1 * profile1
    squeeze1 = strength * profile1
    tangent_coord1 = x * tangent1_x + y * tangent1_y
    x = x + normal1_x * push1 - tangent1_x * tangent_coord1 * squeeze1
    y = y + normal1_y * push1 - tangent1_y * tangent_coord1 * squeeze1

    # Secondary oblique cross-curve.
    base_y = 0.075
    seam2 = y - (base_y + 0.16 * x + 0.04 * np.sin(7.0 * x))
    slope2 = 0.16 + 0.28 * np.cos(7.0 * x)
    denom2 = np.sqrt(1.0 + slope2 * slope2)
    sd2 = seam2 / denom2
    normal2_x = -slope2 / denom2
    normal2_y = 1.0 / denom2
    tangent2_x = 1.0 / denom2
    tangent2_y = slope2 / denom2
    profile2 = np.exp(-(sd2 / _SEPARATION_FALLOFF) ** 2)
    push2 = stretch * sd2 * profile2
    squeeze2 = strength * profile2
    tangent_coord2 = (
        (x * tangent2_x) + (y - base_y) * tangent2_y)
    x = x + normal2_x * push2 - tangent2_x * tangent_coord2 * squeeze2
    y = y + normal2_y * push2 - tangent2_y * tangent_coord2 * squeeze2
    return x, y


def _forward_splat(source, target_x, target_y):
    """Bilinearly splat foreground pixels while preserving premultiplied hue.

    Every source pixel is pulled to its mapped destination; no pixel is
    masked out, so the geometry deforms without cuts or transparent seams.
    Overlapping samples are normalised by their accumulated alpha before
    clipping, so dense anchor compression cannot brighten or desaturate a
    coloured theme unequally across RGB channels.
    """
    width, height = source.width(), source.height()
    src = np.frombuffer(
        source.constBits(), dtype=np.uint8, count=width * height * 4,
    ).reshape(height, width, 4)
    ys, xs = np.nonzero(src[..., 3] > 0)
    if len(ys) == 0:
        return source
    tx = target_x[ys, xs]
    ty = target_y[ys, xs]
    gx = (tx * 0.5 + 0.5) * (width - 1)
    gy = (ty * 0.5 + 0.5) * (height - 1)
    valid = (
        (gx >= 0.0) & (gx <= width - 1.0)
        & (gy >= 0.0) & (gy <= height - 1.0)
    )
    if not np.any(valid):
        return _image_from_bgra(
            np.zeros((height, width, 4), dtype=np.float32))
    xs = xs[valid]
    ys = ys[valid]
    gx = gx[valid]
    gy = gy[valid]
    x0 = np.floor(gx).astype(np.int64)
    y0 = np.floor(gy).astype(np.int64)
    x1 = np.minimum(x0 + 1, width - 1)
    y1 = np.minimum(y0 + 1, height - 1)
    fx = (gx - x0).astype(np.float32)
    fy = (gy - y0).astype(np.float32)
    colors = src[ys, xs].astype(np.float32)
    output = np.zeros((height * width, 4), dtype=np.float32)
    for weight, xx, yy in (
        ((1.0 - fx) * (1.0 - fy), x0, y0),
        (fx * (1.0 - fy), x1, y0),
        ((1.0 - fx) * fy, x0, y1),
        (fx * fy, x1, y1),
    ):
        flat = yy.astype(np.int64) * width + xx.astype(np.int64)
        for channel in range(4):
            output[:, channel] += np.bincount(
                flat,
                weights=colors[:, channel] * weight,
                minlength=height * width,
            ).astype(np.float32)
    output = output.reshape(height, width, 4)
    overflow = np.maximum(1.0, output[..., 3:4] / 255.0)
    output = np.clip(output / overflow, 0.0, 255.0)
    image = QImage(
        width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    dest = np.frombuffer(
        image.bits(), dtype=np.uint8, count=width * height * 4,
    ).reshape(height, width, 4)
    dest[:] = np.clip(output + 0.5, 0, 255).astype(np.uint8)
    return image


def warp_glyph_geometry(
    source,
    *,
    accretion_level=0.0,
    separation_level=0.0,
    singularity_level=0.0,
    rebirth_level=0.0,
):
    """Apply the unified pinch-off and gravitational-pull coordinate field.

    Both stages are expressed as one continuous forward mapping of the same
    source pixels.  Separation smoothly pinches the geometry into thin waists;
    the accretion field then pulls those already-pinched coordinates toward
    the lensed disk anchors.  Every source pixel remains in the image and is
    only moved/stretched into place, so there is never a cut, mask or swap
    between quantum separation and the accretion form.  Only pixel positions
    change: the source's premultiplied colours are preserved.
    """
    if np is None or source is None or source.isNull():
        return source
    try:
        accretion = max(0.0, min(1.0, float(accretion_level)))
        separation = max(0.0, min(1.0, float(separation_level)))
        singularity = max(0.0, min(1.0, float(singularity_level)))
        rebirth = max(0.0, min(1.0, float(rebirth_level)))
    except (TypeError, ValueError):
        accretion = 0.0
        separation = 0.0
        singularity = 0.0
        rebirth = 0.0
    if rebirth > 0.001:
        relax = 1.0 - rebirth
        accretion *= relax
        separation *= relax
        singularity *= relax
    morph = 1.0 - accretion_glyph_retention(accretion)
    if morph > 0.002:
        pull = _ACCRETION_MAX_PULL * (morph ** _ACCRETION_PULL_POWER)
        pull *= (
            _ACCRETION_PULL_BASE_STRENGTH
            + _ACCRETION_PULL_STAGE_GAIN * accretion)
        if separation > 0.001:
            pull *= _smoothstep(
                _SEPARATION_PULL_START,
                _SEPARATION_PULL_FULL,
                separation,
            )
        if singularity > 0.001:
            pull *= 1.0 + _SINGULARITY_PULL_BOOST * singularity
            max_pull = (
                _ACCRETION_MAX_PULL
                + (_SINGULARITY_MAX_PULL - _ACCRETION_MAX_PULL)
                * _smoothstep(0.0, 1.0, singularity))
            pull = min(max_pull, pull)
        else:
            pull = min(_ACCRETION_MAX_PULL, pull)
    else:
        pull = 0.0
    if pull <= 1e-4 and separation <= 1e-4:
        return source
    if source.format() != QImage.Format.Format_ARGB32_Premultiplied:
        source = source.convertToFormat(
            QImage.Format.Format_ARGB32_Premultiplied)
    width, height = source.width(), source.height()
    if width <= 1 or height <= 1:
        return source
    x, y = _shape_coords(width, height)
    x, y = _separation_pinch(x, y, separation)
    if pull > 1e-4:
        anchor = _anchor_grid(width) if width == height else None
        if anchor is not None:
            anchor_x, anchor_y = anchor
        else:
            anchor_x, anchor_y = _anchor_field(x, y)
        x = x + pull * (anchor_x - x)
        y = y + pull * (anchor_y - y)
    return _forward_splat(source, x, y)


def attract_image_to_disk(source, *, level):
    """Warp the base glyph image by the accretion-disk attraction field.

    Every foreground pixel is pulled toward its nearest anchor point on the
    disk outline (band + lensed arch contours) and forward-splatted into the
    destination at the same resolution.  The source pixels/colors are never
    replaced: only their positions are distorted.  Returns ``source``
    unchanged when the morph is inactive.
    """
    return warp_glyph_geometry(source, accretion_level=level)

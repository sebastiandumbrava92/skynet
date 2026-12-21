"""Small 2-D incompressible Schrödinger flow (Schrödinger's Smoke) solver.

The solver stores a unit-norm two-component spinor ``psi = (psi_1, psi_2)`` in
C^2 on a periodic 64x64 grid.  Following Chern et al., "Schrödinger's Smoke"
(SIGGRAPH 2016), each step is split into a linear Schrödinger step in Fourier
space followed by an incompressibility projection implemented as a global
phase rotation ``psi -> exp(i phi / hbar) psi``.  The projection makes the
Madelung velocity divergence-free while preserving the spinor norm and the
non-trivial vorticity carried by the relative spin component.

A decoherence field derived from the spin component density and vorticity
magnitude supplies the QGDL coherence/decoherence bands.  NumPy is optional
in Skynet; without it the solver is unavailable and callers keep their
analytic fallback.
"""

from __future__ import annotations

import math
import random

try:
    import numpy as np
except ImportError:  # pragma: no cover - exercised only without NumPy
    np = None

_FLUID_GRID = 64
_FLUID_HBAR = 0.50
_FLUID_SPIN_SEED = 0x5F1D2
_FLUID_DRIVE_INTERVAL = 0.16
_FLUID_INK_DECAY = 0.30
_FLUID_INK_ADVECTION = 0.52
_FLUID_INK_DIFFUSION = 0.035
_FLUID_INK_WEIGHT = 0.32


def _smooth_periodic(values, passes=2):
    """Fast separable 1-2-1 periodic blur on the 64x64 fluid grid."""
    field = values
    for _ in range(max(1, int(passes))):
        tmp = (
            np.roll(field, -1, axis=1) + np.float32(2.0) * field
            + np.roll(field, 1, axis=1)
        ) * np.float32(0.25)
        field = (
            np.roll(tmp, -1, axis=0) + np.float32(2.0) * tmp
            + np.roll(tmp, 1, axis=0)
        ) * np.float32(0.25)
    return field.astype(np.float32, copy=False)


def _percentile_value(values, percent):
    flat = np.asarray(values).ravel()
    if flat.size == 0:
        return 0.0
    index = max(
        0, min(flat.size - 1, int(flat.size * float(percent) / 100.0)))
    return float(np.partition(flat, index)[index])


class SchrodingerFluid:
    """Two-component incompressible Schrödinger flow on a periodic grid."""

    available = np is not None

    def __init__(self, grid_size=_FLUID_GRID, hbar=_FLUID_HBAR):
        self.n = max(16, int(grid_size))
        self.hbar = float(hbar)
        self._x = None
        self._y = None
        self._kx = None
        self._ky = None
        self._k2 = None
        self._k2_safe = None
        self._cv2_checked = False
        self._cv2 = None
        self.vel_x = None
        self.vel_y = None
        self.vorticity = None
        self.ink = None
        self.time = 0.0
        self.psi1 = None
        self.psi2 = None
        self._drive_timer = 0.0
        self._drive_serial = 0
        self._version = 0
        self._mask_version = -1
        self._mask_cache = None
        self._vel_cache_version = -1
        self._vel_cache = None
        if not self.available:
            return
        self._setup_grid()
        self.reset()

    def _setup_grid(self):
        n = self.n
        h = 2.0 / float(n)
        self.h = h
        coords = -1.0 + (np.arange(n, dtype=np.float64) + 0.5) * h
        self._x = coords[None, :]
        self._y = coords[:, None]
        freq = np.fft.fftfreq(n, d=1.0 / float(n))
        k = np.float64(math.pi) * freq
        # Zero the Nyquist wavenumbers so real-field spectral derivatives and
        # the Poisson solve use exactly the same discrete operator (otherwise
        # even-grid Nyquist modes leave residual divergence).
        k = k.copy()
        k[n // 2] = 0.0
        self._kx = k[None, :]
        self._ky = k[:, None]
        self._ikx = 1j * self._kx
        self._iky = 1j * self._ky
        self._k2 = self._kx * self._kx + self._ky * self._ky
        self._k2_safe = np.where(self._k2 > 1e-12, self._k2, 1.0)
        grid = np.arange(n, dtype=np.float32)
        self._grid_x = np.tile(grid[None, :], (n, 1))
        self._grid_y = np.tile(grid[:, None], (1, n))

    def _get_cv2(self):
        if not self._cv2_checked:
            self._cv2_checked = True
            try:
                import cv2 as cv2_module
            except (ImportError, OSError):  # pragma: no cover - optional
                cv2_module = None
            self._cv2 = cv2_module
        return self._cv2

    def _fft2(self, values, inverse=False):
        """2-D DFT for complex/real 64x64 fields, preferring OpenCV."""
        cv2 = self._get_cv2()
        if cv2 is not None:
            complex_values = np.ascontiguousarray(
                values, dtype=np.complex128)
            grid = complex_values.view(np.float64).reshape(
                self.n, self.n, 2)
            flags = cv2.DFT_COMPLEX_OUTPUT
            if inverse:
                flags |= cv2.DFT_INVERSE | cv2.DFT_SCALE
            output = cv2.dft(grid, flags=flags)
            return output.view(np.complex128).reshape(self.n, self.n)
        if inverse:
            return np.fft.ifft2(values)
        return np.fft.fft2(values)

    def reset(self):
        """Reset to a deterministic seeded spinor and fluid state."""
        if not self.available:
            return
        self.time = 0.0
        self.psi1 = np.ones((self.n, self.n), dtype=np.complex128)
        self.psi2 = np.zeros((self.n, self.n), dtype=np.complex128)
        rng = random.Random(_FLUID_SPIN_SEED)
        # A handful of deterministic spin twists / phase vortices give the
        # initial fluid nontrivial vorticity and asymmetry.
        for index in range(9):
            angle = index * 2.3999632297 + rng.uniform(-0.25, 0.25)
            radius = 0.20 + 0.55 * rng.random()
            cx = radius * math.cos(angle) * 0.88
            cy = radius * math.sin(angle) * 0.78
            swirl = rng.choice((-1.0, 1.0)) * rng.uniform(0.75, 1.35)
            spin = rng.choice((-1.0, 1.0)) * rng.uniform(0.65, 1.15)
            self.apply_phase_vortex(cx, cy, swirl, 0.28, 0.085)
            self.apply_spin_kick(cx, cy, spin, 0.26, 0.35)
        self._normalize()
        self._drive_timer = 0.0
        self._drive_serial = 0
        self._version += 1
        self._mask_version = -1
        self.project_incompressible()
        self._seed_ink()

    def _seed_ink(self):
        vort = np.abs(self.vorticity)
        low = _percentile_value(vort, 58.0)
        high = max(_percentile_value(vort, 96.0), low + 1e-5)
        self.ink = np.clip(
            (vort - low) / (high - low), 0.0, 1.0).astype(np.float32)

    def _inject_ink(self, cx, cy, amount, radius=0.18):
        if self.ink is None:
            return
        dx = self._x - float(cx)
        dy = self._y - float(cy)
        sigma2 = max(1e-3, float(radius) * float(radius))
        self.ink += np.float32(amount) * np.exp(
            -(dx * dx + dy * dy) / (2.0 * sigma2)).astype(np.float32)

    def _advect_ink(self, dt):
        if self.ink is None:
            return
        h = self.h
        vel_x = np.clip(
            self.vel_x * np.float32(_FLUID_INK_ADVECTION), -1.5, 1.5)
        vel_y = np.clip(
            self.vel_y * np.float32(_FLUID_INK_ADVECTION), -1.5, 1.5)
        scale = np.float32(dt / max(h, 1e-6))
        map_x = self._grid_x - vel_x * scale
        map_y = self._grid_y - vel_y * scale
        cv2 = self._get_cv2()
        if cv2 is not None:
            advected = cv2.remap(
                self.ink, map_x, map_y, cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REPLICATE)
        else:
            advected = self._sample_ink(map_x, map_y)
        advected = advected.astype(np.float32)
        # Light diffusion keeps the ink wispy rather than grainy.
        if _FLUID_INK_DIFFUSION > 0.0:
            tmp = (
                np.roll(advected, -1, axis=1) + 2.0 * advected
                + np.roll(advected, 1, axis=1)) * 0.25
            smoothed = (
                np.roll(tmp, -1, axis=0) + 2.0 * tmp
                + np.roll(tmp, 1, axis=0)) * 0.25
            blend = np.float32(min(0.45, _FLUID_INK_DIFFUSION * dt * 8.0))
            advected = advected * (np.float32(1.0) - blend) + smoothed * blend
        self.ink = np.clip(
            advected * np.float32(math.exp(-_FLUID_INK_DECAY * dt)),
            0.0, 2.0)

    def _sample_ink(self, x, y):
        n = self.n
        x0 = np.floor(x).astype(np.int32)
        y0 = np.floor(y).astype(np.int32)
        tx = (x - x0).astype(np.float32)
        ty = (y - y0).astype(np.float32)
        x0m = np.mod(x0, n)
        y0m = np.mod(y0, n)
        x1m = np.mod(x0 + 1, n)
        y1m = np.mod(y0 + 1, n)
        top = (
            self.ink[y0m, x0m] * (1.0 - tx)
            + self.ink[y0m, x1m] * tx)
        bottom = (
            self.ink[y1m, x0m] * (1.0 - tx)
            + self.ink[y1m, x1m] * tx)
        return top * (1.0 - ty) + bottom * ty

    def _normalize(self):
        density = (
            np.abs(self.psi1) ** 2 + np.abs(self.psi2) ** 2)
        density = np.maximum(density, 1e-12)
        inv = 1.0 / np.sqrt(density)
        self.psi1 *= inv
        self.psi2 *= inv

    def apply_phase_vortex(self, cx, cy, strength, radius=0.28, core=0.085):
        """Multiply the spinor by a smooth localized phase winding."""
        if not self.available:
            return
        dx = self._x - float(cx)
        dy = self._y - float(cy)
        r2 = dx * dx + dy * dy
        sigma2 = max(1e-3, float(radius) * float(radius))
        core2 = max(1e-4, float(core) * float(core))
        envelope = np.exp(-r2 / (2.0 * sigma2)) * (r2 / (r2 + core2))
        theta = np.arctan2(dy, dx)
        phase = np.exp(1j * float(strength) * envelope * theta)
        self.psi1 *= phase
        self.psi2 *= phase

    def apply_spin_kick(self, cx, cy, strength, radius=0.26, axis_mix=0.35):
        """Apply a localized two-component spin rotation (vorticity source)."""
        if not self.available:
            return
        dx = self._x - float(cx)
        dy = self._y - float(cy)
        r2 = dx * dx + dy * dy
        sigma2 = max(1e-3, float(radius) * float(radius))
        envelope = np.exp(-r2 / (2.0 * sigma2))
        angle = float(strength) * envelope
        c = np.cos(angle)
        s = -1j * np.sin(angle) * float(axis_mix)
        old1 = self.psi1
        old2 = self.psi2
        self.psi1 = c * old1 + s * old2
        self.psi2 = s * old1 + c * old2
        self._normalize()

    def smoothing_step(self, dt):
        """Linear Schrödinger half/whole step in Fourier space."""
        n = self.n
        dt = max(0.0, min(0.06, float(dt)))
        if dt <= 0.0:
            return
        phase = np.exp(
            -1j * (self.hbar * 0.5) * self._k2 * dt)
        psi1_hat = self._fft2(self.psi1) * phase
        psi2_hat = self._fft2(self.psi2) * phase
        self.psi1 = self._fft2(psi1_hat, inverse=True)
        self.psi2 = self._fft2(psi2_hat, inverse=True)
        self._normalize()

    def _compute_velocity(self):
        """Extract the spectral Madelung velocity and finite-diff vorticity."""
        h = self.h
        psi1_hat = self._fft2(self.psi1)
        psi2_hat = self._fft2(self.psi2)
        d1x = self._fft2(self._ikx * psi1_hat, inverse=True)
        d1y = self._fft2(self._iky * psi1_hat, inverse=True)
        d2x = self._fft2(self._ikx * psi2_hat, inverse=True)
        d2y = self._fft2(self._iky * psi2_hat, inverse=True)
        conj1 = np.conj(self.psi1)
        conj2 = np.conj(self.psi2)
        density = np.maximum(
            np.abs(self.psi1) ** 2 + np.abs(self.psi2) ** 2, 1e-6)
        flux_x = np.imag(conj1 * d1x + conj2 * d2x)
        flux_y = np.imag(conj1 * d1y + conj2 * d2y)
        self.vel_x = (
            self.hbar * flux_x / density).astype(np.float32)
        self.vel_y = (
            self.hbar * flux_y / density).astype(np.float32)
        self._compute_vorticity()

    def _compute_vorticity(self):
        h = self.h
        dvy_dx = (
            np.roll(self.vel_y, -1, axis=1)
            - np.roll(self.vel_y, 1, axis=1)) / (2.0 * h)
        dvx_dy = (
            np.roll(self.vel_x, -1, axis=0)
            - np.roll(self.vel_x, 1, axis=0)) / (2.0 * h)
        self.vorticity = (
            dvy_dx - dvx_dy).astype(np.float32)

    def project_incompressible(self):
        """Pressure-project the spinor via a global phase rotation."""
        self._compute_velocity()
        ux_hat = self._fft2(self.vel_x)
        uy_hat = self._fft2(self.vel_y)
        div_hat = (
            self._ikx * ux_hat + self._iky * uy_hat)
        # Solve laplacian(phi) = div(u): phi_hat = div_hat / (-k^2).
        phi_hat = np.zeros_like(div_hat)
        nonzero = self._k2 > 1e-12
        phi_hat[nonzero] = div_hat[nonzero] / (-self._k2[nonzero])
        phi = self._fft2(phi_hat, inverse=True).real
        # u' = u - grad(phi); multiplying the spinor by exp(i * alpha)
        # shifts velocity by hbar * grad(alpha), so alpha = -phi / hbar.
        alpha = -phi / max(self.hbar, 1e-6)
        phase = np.exp(1j * alpha)
        self.psi1 *= phase
        self.psi2 *= phase
        self._normalize()
        grad_x = self._fft2(self._ikx * phi_hat, inverse=True).real
        grad_y = self._fft2(self._iky * phi_hat, inverse=True).real
        self.vel_x = (
            self.vel_x.astype(np.float64) - grad_x).astype(np.float32)
        self.vel_y = (
            self.vel_y.astype(np.float64) - grad_y).astype(np.float32)
        self._compute_vorticity()

    def step(self, dt):
        """Advance the spinor fluid by ``dt`` seconds."""
        if not self.available:
            return
        dt = max(0.0, min(0.06, float(dt)))
        if dt <= 0.0:
            return
        self.smoothing_step(dt)
        self.project_incompressible()
        self._advect_ink(dt)
        self.time += dt
        self._version += 1

    def drive(self, dt, pointer_x, pointer_y, strength=1.0):
        """Periodically inject counter-rotating vortex/spin kicks."""
        if not self.available:
            return
        self._drive_timer -= max(0.0, float(dt))
        if self._drive_timer > 0.0:
            return
        self._drive_timer = _FLUID_DRIVE_INTERVAL
        self._drive_serial += 1
        serial = self._drive_serial
        for index in range(2):
            angle = (
                serial * 2.399963 + self.time * 0.9 + index * 2.3)
            radius = 0.26 + 0.20 * (
                0.5 + 0.5 * math.sin(serial * 1.3 + index))
            cx = pointer_x + radius * math.cos(angle) * 0.82
            cy = pointer_y + radius * math.sin(angle) * 0.72
            cx = max(-0.92, min(0.92, cx))
            cy = max(-0.92, min(0.92, cy))
            kick = float(strength) * (
                0.80 + 0.20 * math.sin(serial * 1.1))
            if kick <= 1e-4:
                continue
            self.apply_spin_kick(cx, cy, kick, 0.22, 0.40)
            self.apply_phase_vortex(
                cx, cy, kick * 0.80, 0.24, 0.070)
            self._inject_ink(
                cx, cy, 0.032 * float(strength), 0.15)

    def stage_kick(self, tier, pointer_x=0.0, pointer_y=0.0, strength=1.0):
        """Inject a structured ring of vortices on a QGDL stage change."""
        if not self.available:
            return
        tier = max(1, int(tier))
        for index in range(4):
            angle = tier * 2.399963 + index * 1.570796
            radius = 0.24 + 0.10 * (
                0.5 + 0.5 * math.sin(tier * 1.7 + index * 1.9))
            cx = pointer_x + radius * math.cos(angle) * 0.82
            cy = pointer_y + radius * math.sin(angle) * 0.72
            cx = max(-0.94, min(0.94, cx))
            cy = max(-0.94, min(0.94, cy))
            kick = float(strength) * (
                1.05 + 0.10 * min(tier, 7)) * (
                1.0 if (tier + index) % 2 == 0 else -0.85)
            self.apply_spin_kick(cx, cy, kick, 0.20, 0.45)
            self.apply_phase_vortex(
                cx, cy, kick * 0.75, 0.22, 0.065)
            self._inject_ink(
                cx, cy, 0.15 * float(strength), 0.18)

    def seed_from_pockets(self, pockets, dt, strength=0.35):
        """Gently seed fluid vorticity and smoke wisps from live GDL pockets.

        Called during late Stage 2 so the Schrödinger's Smoke fluid nucleates
        organically at the gravitational lensing pocket rims before Stage 3
        begins.
        """
        if not self.available or not pockets or strength <= 1e-4:
            return
        step = max(0.0, min(0.08, float(dt)))
        if step <= 0.0:
            return
        scale = float(strength) * step * 3.0
        for index, pocket in enumerate(pockets):
            cx = max(-0.90, min(0.90, float(pocket.x)))
            cy = max(-0.90, min(0.90, float(pocket.y)))
            p_strength = max(0.15, float(pocket.strength) * float(pocket.life))
            kick = scale * p_strength * (1.0 if index % 2 == 0 else -1.0)
            self.apply_spin_kick(cx, cy, abs(kick) * 0.60, 0.20, 0.35)
            self.apply_phase_vortex(cx, cy, kick * 0.50, 0.22, 0.08)
            self._inject_ink(cx, cy, 0.075 * scale * p_strength, 0.16)

    def outward_wave_drive(self, dt, strength=1.0):
        """Physically emit and advect organic smoke wisps outward from center.

        Injects azimuthally perturbed ink along the accretion horizon ring and
        advects the smoke scalar gently outward along the radial vector so the
        smokey blur itself propagates outward as a unified fluid wave.
        """
        if not self.available or self.ink is None or strength <= 1e-4:
            return
        step = max(0.0, min(0.06, float(dt)))
        if step <= 0.0:
            return
        r = np.sqrt(self._x * self._x + self._y * self._y)
        theta = np.arctan2(self._y, self._x)
        # Organic breathing emission ring around the inner accretion horizon.
        wave_mod = 0.5 + 0.5 * np.cos(
            3.0 * theta - 1.5 * self.time
            + 2.0 * np.sin(2.0 * theta + 0.85 * self.time))
        pulse = 0.55 + 0.45 * math.sin(self.time * 2.4)
        ring = np.exp(-((r - 0.30) / 0.10) ** 2)
        self.ink = np.clip(
            self.ink + (
                ring * (0.30 + 0.70 * wave_mod)
                * (0.65 * float(strength) * pulse * step)
            ).astype(np.float32),
            0.0, 1.0,
        )
        # Semi-Lagrangian outward radial advection of the smoke scalar.
        r_safe = np.maximum(r, 1e-4)
        rad_x = (self._x / r_safe).astype(np.float32)
        rad_y = (self._y / r_safe).astype(np.float32)
        radial_speed = np.float32(0.46 * float(strength) * step * self.n * 0.5)
        src_x = np.clip(
            self._grid_x - rad_x * radial_speed,
            np.float32(0.0), np.float32(self.n - 1.0))
        src_y = np.clip(
            self._grid_y - rad_y * radial_speed,
            np.float32(0.0), np.float32(self.n - 1.0))
        cv2 = self._get_cv2()
        if cv2 is not None:
            self.ink = cv2.remap(
                self.ink, src_x, src_y,
                cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_CONSTANT,
            ).astype(np.float32, copy=False)
        else:
            ix0 = np.floor(src_x).astype(np.int32)
            iy0 = np.floor(src_y).astype(np.int32)
            ix1 = np.minimum(ix0 + 1, self.n - 1)
            iy1 = np.minimum(iy0 + 1, self.n - 1)
            fx = src_x - ix0
            fy = src_y - iy0
            ink = self.ink
            self.ink = (
                ink[iy0, ix0] * (1.0 - fx) * (1.0 - fy)
                + ink[iy0, ix1] * fx * (1.0 - fy)
                + ink[iy1, ix0] * (1.0 - fx) * fy
                + ink[iy1, ix1] * fx * fy
            ).astype(np.float32)
        self._mask_version = -1

    def smooth_velocity(self):
        """Return spatially smoothed ``(vel_x, vel_y)`` for silky glyph warp."""
        if not self.available or self.vel_x is None or self.vel_y is None:
            return None, None
        if (self._vel_cache is not None
                and self._vel_cache_version == self._version):
            return self._vel_cache
        sx = _smooth_periodic(self.vel_x, passes=3)
        sy = _smooth_periodic(self.vel_y, passes=3)
        self._vel_cache = (sx, sy)
        self._vel_cache_version = self._version
        return sx, sy

    def coherence_field(self):
        """Return the cached 64x64 decoherence field from the fluid state."""
        if not self.available:
            return None
        if (self._mask_cache is not None
                and self._mask_version == self._version):
            return self._mask_cache
        rho2 = np.abs(self.psi2) ** 2
        vort = np.abs(self.vorticity)
        low_base = _percentile_value(rho2, 12.0)
        high_base = _percentile_value(rho2, 88.0)
        if high_base <= low_base + 1e-7:
            base = np.zeros_like(rho2, dtype=np.float32)
        else:
            base = np.clip(
                (rho2 - low_base) / (high_base - low_base),
                0.0, 1.0).astype(np.float32)
            base = base * base * (3.0 - 2.0 * base)
        vort_scale = max(_percentile_value(vort, 88.0), 1e-5)
        texture = np.clip(vort / vort_scale, 0.0, 1.0).astype(np.float32)
        texture = texture * texture * (3.0 - 2.0 * texture)
        ink = self.ink
        if ink is not None:
            ink_low = _percentile_value(ink, 18.0)
            ink_high = _percentile_value(ink, 90.0)
            if ink_high <= ink_low + 1e-6:
                ink_norm = np.zeros_like(ink, dtype=np.float32)
            else:
                ink_norm = np.clip(
                    (ink - ink_low) / (ink_high - ink_low),
                    0.0, 1.0).astype(np.float32)
                ink_norm = ink_norm * ink_norm * (3.0 - 2.0 * ink_norm)
        else:
            ink_norm = np.zeros_like(base, dtype=np.float32)
        ink_weight = _FLUID_INK_WEIGHT
        combined = (
            (1.0 - ink_weight) * (0.72 * base + 0.28 * texture)
            + ink_weight * ink_norm)
        combined = _smooth_periodic(combined, passes=2)
        low = _percentile_value(combined, 10.0)
        high = _percentile_value(combined, 90.0)
        if high <= low + 1e-6:
            field = np.clip(combined, 0.0, 1.0).astype(np.float32)
        else:
            field = np.clip(
                (combined - low) / (high - low), 0.0, 1.0).astype(np.float32)
            field = field * field * (3.0 - 2.0 * field)
        self._mask_cache = field
        self._mask_version = self._version
        return field

    def coherence_mask(self, width, height):
        """Return a resampled 0..1 decoherence field for QGDL blur."""
        field = self.coherence_field()
        if field is None:
            return None
        cv2 = self._get_cv2()
        if cv2 is not None:
            return cv2.resize(
                field, (int(width), int(height)),
                interpolation=cv2.INTER_LINEAR)
        ys = np.linspace(
            0.0, self.n - 1.0, int(height), dtype=np.float32)
        xs = np.linspace(
            0.0, self.n - 1.0, int(width), dtype=np.float32)
        x0 = np.floor(xs).astype(np.int32)
        y0 = np.floor(ys).astype(np.int32)
        x1 = np.minimum(x0 + 1, self.n - 1)
        y1 = np.minimum(y0 + 1, self.n - 1)
        tx = (xs - x0)[None, :]
        ty = (ys - y0)[:, None]
        top = (
            field[y0[:, None], x0[None, :]] * (1.0 - tx)
            + field[y0[:, None], x1[None, :]] * tx)
        bottom = (
            field[y1[:, None], x0[None, :]] * (1.0 - tx)
            + field[y1[:, None], x1[None, :]] * tx)
        return (top * (1.0 - ty) + bottom * ty).astype(np.float32)

    def fluid_snapshot(self):
        """Return a copy of velocity/vorticity fields for testing."""
        if not self.available:
            return None
        return {
            "vel_x": self.vel_x.copy(),
            "vel_y": self.vel_y.copy(),
            "vorticity": self.vorticity.copy(),
            "ink": self.ink.copy() if self.ink is not None else None,
        }

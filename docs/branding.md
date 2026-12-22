# Branding and assets

![Skynet brain mark](../design/brand/preview-dark.png)

## Primary logo

The **brain** mark is the fixed Skynet logo. It is used for the animated sidebar
mark, window icon, tray icon, brand orb, and About/command-palette surfaces.

The sidebar mark is a small custom-painted widget
(`skynet/ui/shared/widgets/brain_mark.py`). The large **New chat** mark
(`skynet/ui/chat/empty_mark.py`) shares the same animation surface, scaled to
the empty transcript and following the same aggregate token rate and motion
policy. The mark is still at rest with no timer until output arrives; while
an agent works, a **Pulse Chorus** lights the brain:

- Nine anatomical hubs sit on actual fold pixels around the silhouette and
  fire in rotating chords. Each firing launches a neural activation cascade
  that propagates outward along the brain's fold network (its main folds,
  branches, and cross-links), clipped to the real glyph pixels so transparent
  fold gaps stay clear. The cascade draws a traveling excitation band with a
  softly decaying afterglow, branches at fold junctions, flashes small
  junction glints, and leaves a crisp four-point star at the hub. Throughput
  raises the chord size from a single hub up to four staggered hubs and
  shortens the firing interval; a thinking pause without tokens keeps a slow
  single-hub heartbeat. A glyph-masked finish layer adds a centre cascade plus
  all hub cascades, and glints use cached sprites with a capped live-wave
  budget so dense activity stays responsive at large mark sizes.
- Activity is driven by aggregate output tokens per second across all live
  conversations, including background chats, never by chat state labels.
  While any request is active, a resting 0.32 baseline continues through
  thinking gaps and tool pauses; token flow pushes activity above that
  baseline. During work the glyph keeps its natural ambient theme accent
  without dimming or shifting color; the chorus cascades, stars, glints,
  and finish accents are drawn in the theme's paired external `accent_text`
  ink, so they contrast against the glyph on both light and dark palettes.
  At idle the mark returns to its solid resting accent.
- Intensity uses multi-timescale averaging: a 0.45s-attack / 0.70s-release
  fast EMA follows bursts, a 1.8s-attack / 3.5s-release medium EMA averages
  chunk cadence, and a 1.4s-attack / 10s-release adaptive reference tracks
  recent pace. Release is slower than attack so inactive token-rate events
  fade gradually. Adaptive load is blended with an absolute saturation curve
  so slow and fast models both span a useful range (baseline 0.32, ~0.58 at
  10 tps, ~0.70 at 20 tps, ~0.85 at 50 tps) and amplifies the high end up to
  a 2.5 peak, 2.5 times the original ceiling. Pauses settle back to the active
  baseline quickly, and when no request remains the mark rests completely.
  Streamed chunk sizes are aggregated with an exponential kernel rather than
  a hard rolling window.
- **Done** plays a distinct completion flourish: every hub fires a delayed
  cascade around the glyph (with a centre cascade), plus an expanding ring,
  radial sparks, and a soft silhouette echo, while hub stars cascade around
  the brain.
- **Error** briefly shakes and flickers the mark, shifting thin glyph slices
  as a glitch during a fast decay.
- Smoothed token-rate **acceleration** drives a radial fisheye warp centered on
  the viewport: positive acceleration (speeding up) applies barrel distortion
  so the center expands and straight lines bow outward; negative acceleration
  (slowing down) applies pincushion distortion that contracts and pinches the
  frame inward. Constant speed and rest ease smoothly back to a neutral flat
  frame, with the edges clamped and overscaled during contraction so no blank
  borders appear. The warp applies to both the sidebar mark and the large
  **New chat** mark; the small sidebar icon uses a pixel-aware gain so the
  distortion stays visible at 24px.
- Hovering the large **New chat** mark (and only the glyph itself) runs a
  12-second, four-stage evolution in
  `skynet/ui/shared/widgets/quantum_warp.py`: Stage 1 (0-3s) QDL, Stage 2
  (3-6s) GDL, Stage 3 (6-9s) the Brain → Accretion Disk slideshow, and Stage 4
  (9-12s and hold) QGDL accretion-disk smoke propagating via Schrödinger's wave
  equation. Once Stage 4 completes, the accretion disk continues into the
  40-frame **Infinity Brain** loop
  (`skynet/ui/shared/widgets/infinity_loop_frames.py`): Seal Top → Dual Orbit
  CCW → Seal Top → Dual Orbit CW → Seal Top. After sealing the top once, the
  hovered loop wraps seamlessly forward from the final Seal Top frame back to
  the post-Seal-Top disk with the finale lensing still active. Each lensing effect contains seven
  compressed internal **Energy** tiers (the Energy is the artistic intensity
  of that lensing effect). Pointer
  motion accelerates the active stage clock up to 1.35×, so moving over the
  glyph reaches the later stages sooner while a still pointer keeps the full
  12-second choreography. The slideshow in
  `skynet/ui/shared/widgets/brain_morph_frames.py` holds the crisp brain
  through QDL and GDL (the first 6 seconds, with no blur on the brain), then
  Chaikin-smoothed traced silhouettes transition smoothly into the accretion
  disk across Stage 3 (6-9s) using a liquid soft-threshold alpha blend (paired
  with a subtle equatorial collapse pinch and half-frame bloom smoothing) and
  continue seamlessly into the loop frames (same liquid blend). Once the
  accretion disk forms, Stage 4 ignites
  Schrödinger-wave accretion smoke while keeping QDL and GDL active alongside
  it. A small
  exit margin around the glyph hit target prevents hover flicker on edge
  grazes, and `EmptyChatMark` handles both mouse and Qt `HoverEnter`/`HoverMove`/`HoverLeave`
  events. Gradient-heavy wave terms scale back in the QDL stages, and a
  second strain-relief curve eases the remaining map terms through QGDL so the
  shared Jacobian stabilizer stays near full response instead of contracting
  the whole coordinate map and making later hover stages feel stiff. Smooth
  low-frequency flux waves keep the final ring undulating fluidly. The lensing
  buffers adapt up to 768px
  and evaluate the curvature map at 96×96 so large HiDPI marks stay crisp
  while keeping the 30 fps hover budget, with stronger themed prismatic
  dispersion fading in with lensing energy and a photon-ring highlight
  blended onto existing lensed pixels along the Einstein ring (splitting into
  rotating interference arcs during QGDL):
  - **Stage 1 / QDL 1-7 (seconds 0-3): Quantum Distortion Lensing.** A 64×64
    split-step Fourier solver evolves `i∂ψ/∂t = [−½∇² + V(x,y,t)]ψ`, where `V`
    is the harmonic background trap plus an attractive Gaussian well riding
    the pointer. Smoothed `|ψ|²`, the Bohmian probability current, frame
    dragging and a traveling wave-like ripple bend the glyph's coordinate map
    inside a pointer-localized falloff. Each Energy stage injects an
    alternating-chirality orbital wavepacket, emits a signature wavefront and
    deepens the wave ripple; faint light crests mark outer outgoing wavefronts
    (the near-pointer pulse core is suppressed) and a brief four-point glint
    marks each orbital injection so the act reads on neutral as well as colored
    themes. The bloom is warped by the same map so no unwarped halo is left
    behind.
  - **Stage 2 / GDL 1-7 (seconds 3-6): Gravitational Distortion Lensing.**
    QDL stays at Energy 7 while two broad, stately orbital gravitational wells
    condense on crests of wave acceleration (the temporal second derivative of
    smoothed probability density blended with spatial curvature) with a wide
    Schwarzschild core (`_GDL_POCKET_CORE = 0.145`). Paired with macro
    quadrupole tidal shear across the silhouette and subtle Lense-Thirring
    frame-dragging swirl, they bend entire brain lobes into sweeping
    tangential Einstein arcs with luminous theme-derived caustic highlights and
    heightened prismatic dispersion. Each pocket's deflection rolls off
    smoothly beyond its local core so the gravitational lens bends the folds
    without ballooning the overall brain silhouette during GDL. During late Stage 2, the orbital wells
    pre-seed `SchrodingerFluid` with pocket-rim micro-vapor so Stage 2
    evaporates seamlessly into Stage 3.
  - **Stage 3 / QGDL 1-7 (seconds 6-9): Quantum Gravity Distortion
    Lensing.** QDL 7 and GDL 7 stay active while seven QGDL Energy stages add
    spatially selective decoherence: traveling coherent/decoherent islands
    blend crisp glyph regions with uneven, wave-like blur. The coherence field
    is driven by a 64×64 two-component incompressible Schrödinger flow
    (`skynet/ui/shared/widgets/schrodinger_fluid.py`, following Schrödinger's
    Smoke): split-step linear Schrödinger evolution plus an FFT pressure
    projection implemented as a spinor phase rotation keeps the Madelung
    velocity divergence-free while preserving spin vorticity, and the spinor
    density, vorticity magnitude, and advected smoke ink form the decoherence
    field. Pointer and QGDL-stage kicks inject vortex pairs; the projected
    fluid velocity also warps the glyph slightly so the blur bands roll and
    stretch like smoke with finer interference detail and stronger flow
    warping.
    The near-pointer QDL wave pulse is heavily softened: the crest highlight
    is faint and outer-radius only, map pulses ease in after their front
    leaves the pointer core, the QDL ripple fades out right at the pointer,
    and fluid driver kicks orbit farther from the cursor.
    Higher stages shorten the wave pattern and carve localized silky vapor
    ribbons (capped so the glowing brain folds stay legible) edged with
    luminous quantum-gravity caustics, while pocket lenses fade into the
    flowing decoherence field.
    Without NumPy the QGDL mask falls back to the analytic interference field.
    A passively advected smoke/ink scalar, seeded from vorticity and injected
    by pointer and stage kicks, stratifies into wisps under the divergence-free
    velocity; the blur itself gets a flow-aligned directional smear along the
    local velocity and the glyph warp is strengthened inside blurred smoke
    regions. The FFT smoke solve steps at 20 Hz while warp, smear, and paint
    continue at the 30 Hz tick cadence, and QGDL blur composites only the
    active glyph bbox so transparent buffer area costs nothing. During Stage 4
    (9-12s), scattered GDL pockets smoothly crystallize out as the brain folds
    condense into the crisp, unmistakable Gargantua accretion disk, while the
    smokey QGDL blur transitions into outward-propagating quantum mechanical
    probability-wave rings (with radial directional plumes and luminous
    wavefront caustics) radiating across and past the disk rim. The dreamy
    final hold adds
    a quantum finale: a glowing incandescent inner photon ring and equatorial
    core ridge, streaming relativistic plasma filaments, standing-wave
    interference fringes, three delicate theme-split luminous corona echoes
    (cool / incandescent / warm bands, reusing persistent offscreen buffers),
    cursor-steered relativistic Doppler beaming and subtle pointer-tilt
    parallax on the accretion ring, rotating interference corona arcs, a
    singularity lock-in shimmer at 12 seconds, stronger theme-derived
    prismatic dispersion, and gleaming white-hot four-point sparks along the
    ring triggered by stage flashes, holds, and cursor wakes. Leaving during
    the loop rapidly reverses the loop from its current frame back to the
    unsealed open-top disk with the lensing levels held full, then rewinds the
    twelve-second timeline
    proportionally (from ~0.45s on a brief graze up to 1.65s from a completed
    hold, clamped at the full timeline); re-entering mid-rewind resumes from
    the current loop frame or virtual stage clock without jumping. Hovering does not suppress the Pulse Chorus or the acceleration /
    deceleration fisheye warp: the activity animation, its glyph dimming, and
    the lensing remain active together, with the fisheye applied after the
    pointer lensing in display space. The bloom receives a scaled version of
    the pocket and wavefront lighting so the halo brightens locally around
    lensing pockets and wave crests. Subtle motion mode slows the stage clocks
    and scales the geometry down. The hover warp follows the app's motion
    policy (including `subtle` and reduced-motion/off) and degrades to the
    normal mark when NumPy is unavailable; OpenCV is used as an optional fast
    resampling/blur backend.
- Clicking activates the mark's springy pulse with an activation cascade and
  star at the pointer's origin (snapped onto the nearest fold path); tooltip
  and accessible description announce Idle, Active, Done, or Error.

The largest marks draw crisp dual-pass cascade strokes with a soft halo,
full-size hub stars, and radial finish sparks; the 24px sidebar mark keeps the
same chorus with pixel-aware minimum star sizes and a single softer cascade
stroke so motion still reads at icon scale. The mark keeps one solid color associated with the brain glyph for the
active theme: both the sidebar logo and the large **New chat** mark fill the
silhouette with the theme accent in every state and reserve the paired
`accent_text` contrast ink for the animated waves, stars, glints, and rings.
A silhouette-following bloom in the ambient accent replaces the broad
circular glow.

Motion follows the app's animation policy: `motion_level` `subtle` slows the
chorus and scales back transients, while reduced motion and `motion_level`
`off` render the crisp static mark without a timer. Every color resolves from
the active palette tokens, so the mark changes with the theme and never shows a
fixed semantic hue from another color family.

Saved profiles that still contain the retired `brand_icon` preference are
normalized to the fixed brain mark when configuration loads.

## Assets

- `design/brand/brain.svg` — exported source geometry and size previews.
- `skynet/ui/shared/theme/brain_icon.py` — runtime SVG geometry.
- `design/render_preview.py` — regenerates the preview sheets.

## Functional icons

Functional icons are registered in the inline `_ICON_PATHS` table in
`skynet/ui/shared/theme`. The brain mark is deliberately separate and never
replaces a button, card, or navigation glyph.

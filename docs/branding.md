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
- Hovering the large **New chat** mark (and only the glyph itself) adds a
  pointer-driven **quantum spacetime warp** in
  `skynet/ui/shared/widgets/quantum_warp.py`. A 64×64 split-step Fourier
  solver evolves `i∂ψ/∂t = [−½∇² + V(x,y,t)]ψ`, where `V` is the harmonic
  background trap plus an attractive Gaussian well that rides the pointer.
  Smoothed `|ψ|²`, the Bohmian probability current, and the frame dragging of
  the moving well twist and curve the glyph's coordinate map inside a
  pointer-localized falloff, so the lens follows the cursor while the far side
  of the mark stays coherent. The bloom is warped by the same map so no
  unwarped halo is left behind. Hovering does not
  suppress the Pulse Chorus or the acceleration / deceleration fisheye warp:
  the activity animation, its glyph dimming, and both distortions remain
  active together, with the fisheye applied after the pointer warp in display
  space. Sustained dwell on the glyph climbs a three-tier **Orbital Resonance**
  ladder (roughly 2.4s, 5.2s, and 8.5s of continuous hover): each tier injects
  a normalized orbital-angular-momentum wavepacket around the pointer well with
  alternating chirality/order and emits a signature wavefront, while the
  smooth resonance level boosts density/curvature/shear structure and adds a
  slowly orbiting, theme-tinted spectral dispersion coherence. Leaving the
  glyph after reaching resonance emits one coherence-collapse wavefront before
  relaxing.
- Sustained dwell past the Orbital Resonance ladder extends the energy ramp
  through three longer **Accretion** stages, starting at roughly 12.0s, 17.0s,
  and 22.0s of continuous hover. Each stage ramps its level over about 2.4s
  (subtle mode delays thresholds by 1.35× and lengthens the ramp slightly), so
  the glyph emerges into a static, edge-on **accretion disk** by about 24.4s
  (complete slightly later in subtle mode). The geometry follows the classic
  lensed-disk silhouette (NASA/Gargantua-style): a thin luminous horizontal
  band across the middle, a broad upper lensed arch, a smaller lower arch,
  and an empty central cavity. The singularity is invisible: the cavity is
  simply transparent background with no painted black hole shadow or photon
  ring. No separate disk image or palette is swapped in during the accretion
  phase: the base glyph is always the image being warped. Anchor geometry
  lives in `skynet/ui/shared/widgets/accretion_disk.py`. There is no spin or
  rotation animation. Pointer movement still drives roll, beaming, a local
  vortex/hotspot and brightness flash. The quantum coordinate warp transitions
  from its pointer field into a strong attraction field that pulls the glyph
  pixels toward the disk's anchor outlines (band line plus radial contours
  through the upper/lower arches), so the glyph visibly stretches and condenses
  into the lensed form while keeping its own accent colors. On release the same
  field runs backwards to reform the brain silhouette. The warp and spectral
  dispersion apply to the glyph and its bloom. Leaving after any accretion
  stage smoothly returns to the brain glyph over roughly 2.8s; only after it
  has fully converged does the mark settle and stop its ticker.
  Subtle motion mode delays the thresholds and scales the geometry down.
  Releasing the glyph lets the wavepacket relax and returns to the stationary
  ground state. The hover warp follows the app's motion policy (including
  `subtle` and reduced-motion/off) and degrades to the normal mark when NumPy
  is unavailable; OpenCV is used as an optional fast resampling backend.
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

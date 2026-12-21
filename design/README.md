# Design assets

Source artwork for Skynet. The runtime does not load these files; the application
uses inline SVG geometry from `skynet/ui/shared/theme`.

```text
design/
  brand/            final brain mark, previews, and exported SVG
  explorations/     early concepts and send-button studies
  icons/            source artwork for future feature icons
  render_preview.py regenerates brand/ from the runtime geometry
```

## Brand mark

- `brain.svg` — the fixed Skynet logo used for the animated sidebar mark,
  window icon, tray icon, brand orb, and About/command-palette surfaces.
- `preview-dark.png` and `preview-light.png` are size contact sheets for review.

The sidebar mark is rendered by `skynet/ui/shared/widgets/brain_mark.py`, which
adds a theme-aware, token-rate-driven **Pulse Chorus** — nine hubs on actual
fold pixels firing rotating chords of branching neural cascades that travel
along the fold network with four-point stars, a completion flourish, and error
glitch slices — without changing the primary silhouette. The former alternate mark picker has been retired; saved profiles
are normalized to the brain mark.

## Graph view icon

`icons/graph-view/` keeps the selected **Milestone rail, middle branch** glyph
for a future Inspect → Graph quick action. It includes the 512×512 tile source,
a preview, and a 24×24 monochrome glyph ready for the runtime icon registry.
Nothing references it yet; see the folder README before wiring it in.

## Regenerating

```bash
QT_QPA_PLATFORM=offscreen python design/render_preview.py
```

The renderer reads the runtime geometry and theme helpers, then rewrites
`design/brand/brain.svg` and the preview sheets. Update the Python geometry
first—do not hand-edit the exports.

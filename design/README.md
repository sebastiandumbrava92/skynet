# Design assets

Source artwork for Skynet. The runtime does not load these files; the application
uses inline SVG geometry from `skynet/ui/shared/theme`.

```text
design/
  brand/            final brand marks, previews, and exported SVGs
  explorations/     early concepts and send-button studies
  icons/            source artwork for future feature icons
  render_preview.py regenerates brand/ from the runtime geometry
```

## Brand marks

- `brain.svg` — primary logo and default brand icon.
- `neuron.svg`, `chip.svg`, `robot.svg`, `helix.svg`, `atom.svg`,
  `terminal.svg`, `shield.svg`, `database.svg`, `container.svg`,
  `network.svg`, `browser.svg`, `layers.svg`, `chart.svg`, `pyramid.svg`, and
  `benzene.svg` — the rest of the 4 x 4 picker set, in grid order.
- `skull.svg`, `tree.svg`, `cog.svg`, `aperture.svg`, `pulse.svg`,
  `drone.svg`, `vortex.svg`, `infinity.svg`, `exponential.svg`, and `cube.svg`
  — retained brand ids that saved profiles may still reference even though the
  picker no longer shows them.
- `preview-dark.png` and `preview-light.png` are contact sheets for review.

## Graph view icon

`icons/graph-view/` keeps the selected **Milestone rail, middle branch** glyph
for a future Inspect → Graph quick action. It includes the 512×512 tile source,
a preview, and a 24×24 monochrome glyph ready for the runtime icon registry.
Nothing references it yet; see the folder README before wiring it in.

## Regenerating

```bash
QT_QPA_PLATFORM=offscreen python design/render_preview.py
```

The renderer reads `skynet.platform.brand` and `skynet.ui.shared.theme`, then
rewrites every SVG and preview in `design/brand/`. Update the Python geometry
first—do not hand-edit the exports.

See [docs/branding.md](../docs/branding.md) for the full mark list and the steps
for adding a new mark.

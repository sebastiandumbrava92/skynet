# Graph view icon candidate

Source artwork for a future **Inspect → Graph** quick-action glyph.

```text
milestone-rail-middle-branch.svg       512×512 dark-tile source
milestone-rail-middle-branch.png       512×512 raster preview
milestone-rail-middle-branch-glyph.svg 24×24 monochrome runtime-ready glyph
glyph-preview.png                      glyph at 16/24/32/48/96 px, dark and light
```

The concept is three hollow rail stops, a branch from the middle stop to a
hollow junction, and a three-way action fan below. It is the **middle branch**
variant selected from the local concept set.

Nothing in the runtime references these files yet. To adopt the icon, add the
geometry from `milestone-rail-middle-branch-glyph.svg` to `_ICON_PATHS` in
`skynet/ui/shared/theme/__init__.py` under a name such as `graph`, then use
`icon("graph", ...)` wherever the Graph action appears.

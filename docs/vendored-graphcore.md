# Vendored graphcore

Skynet ships the graph engine it uses for **Inspect → Graph** as a top-level
`graphcore/` package in this repository. Nothing is fetched from a sibling
checkout or a package index at build or runtime.

| Field | Value |
| --- | --- |
| Upstream source | graphcore repository, copied once from the local sibling checkout; not needed at runtime |
| Upstream version | `0.1.0` |
| Vendored on | 2026-11-30 |
| Local path | `graphcore/` |
| Included | Pruned `graphcore/` package and `py.typed`: graph model, view protocols, canvas, and presenter |
| Excluded | upstream tests, scripts, `*.egg-info`, caches, project docs, `model/{analysis,history,layout,store}.py`, `sources/`, `ui/{query,theme}.py` |
| Local patches | Canvas patches, plus trimmed package `__init__` exports |
| License | MIT, as declared in the upstream `pyproject.toml` |

The package keeps upstream's relative imports, so it works as a top-level
package. It has small, documented canvas patches: `EdgeItem` can reveal a
path progressively from source to target instead of appearing all at once.
Skynet imports only the model and UI seams it needs:

- `graphcore.model.graph` for `Graph`, profiles, nodes, and edges;
- `graphcore.model.protocol` for read-only node/edge view helpers;
- `graphcore.ui.canvas.GraphCanvas` for rendering;
- `graphcore.ui.presenter` for card content.

The canvas theme is duck-typed by `skynet.ui.inspector.graph_theme.GraphTheme`.

## Local patches

- `graphcore/model/__init__.py` and `graphcore/ui/__init__.py`: export only
  the retained model, protocol, canvas, and presenter seams.
- `graphcore/ui/canvas.py`: `EdgeItem` has `_draw_progress`,
  `set_draw_progress()`, and `_partial_path()` so new edges can draw from source
  to target. The default remains fully drawn, so other consumers are unchanged.
- `graphcore/ui/canvas.py`: rebuilds restore exact horizontal/vertical scrollbar
  values instead of round-tripping a scene center, preventing sub-pixel viewport
  drift during live updates. `fit_to_content()` also recenters after applying
  its small-graph zoom cap.
- `graphcore/ui/canvas.py`: node press/release cursor changes only when the node
  is actually movable, so read-only consumers can disable dragging without
  showing a grab cursor.

## Upgrade policy

1. Replace `graphcore/` from a known upstream revision, excluding caches,
   tests, scripts, egg-info, and the unused modules listed above (or reapply
   the prune after replacing).
2. Reapply the documented canvas patches and the trimmed package exports; keep
   other adaptations in `skynet/graph/` or `skynet/ui/inspector/graph*.py`.
3. Run the graph builder, layout, view-state, inspector, and performance tests.
4. Build the wheel and confirm it contains `graphcore/` and
   `graphcore/py.typed`.
5. Rebuild the PyInstaller bundle and open **Inspect → Graph** once.

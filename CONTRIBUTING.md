# Contributing

Thank you for improving Skynet. This guide covers the local workflow, the
quality gates, and the project layout.

## Development setup

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev,keyring]"
```

Run the application from the checkout:

```bash
./run.sh
# or
python -m skynet --data-dir /tmp/skynet-dev
```

Use a separate `--data-dir` while developing so experiments do not touch your
normal profile.

## Quality gates

Every change should pass all four gates before review:

```bash
ruff check .
mypy
pytest
lint-imports
```

- `ruff` checks style, imports, and selected bug patterns. Configuration lives in
  `pyproject.toml`.
- `mypy` type-checks the Qt-free core modules listed in `pyproject.toml`.
- `pytest` runs the headless test suite under `tests/`. Qt tests use the
  offscreen platform, so no display is required:
  `QT_QPA_PLATFORM=offscreen python -m pytest -q`. The default run skips tests
  tagged `slow` (expensive Qt, timing, and source-tree scan tests) to keep the
  edit/test loop fast. Run `pytest -m slow` for just those, or `pytest -m ""`
  for the full suite; CI always runs the full suite.
- `lint-imports` enforces the subsystem layering and Qt-free boundaries.

Add focused tests when changing behavior. The suite currently covers the pure
`domain`, `settings`, `storage`, and `chat/lifecycle` cores, plus
characterization tests for finalization, queueing, saves, and a real
`SkynetWindow` smoke test. When adding a behavior change, extend the nearest
characterization test or add one under `tests/`.

## Project layout

```text
skynet/
  app/            composition root, window, CLI, save coordination
  chat/           chat runtime, generation, queueing, lifecycle, export
  domain/         Qt-free models, protocols, and shared data structures
  notifications/  Qt-free notification policy
  platform/       Qt-free paths, logging, appearance, brand, redaction
  providers/      HTTP transports and provider workers (Qt-free core)
  settings/       configuration schema, normalization, and services
  storage/        profile, configuration, history, and recovery stores
  tools/          agent tool runtime and schemas
  ui/             PySide6 features, widgets, themes, and shell
design/           source brand assets and the SVG preview renderer
docs/             architecture, configuration, distribution, and branding
packaging/        PyInstaller launcher, spec, and build helper
```

The import-linter contracts in `pyproject.toml` are the source of truth for
allowed dependencies. In particular:

- `skynet.ui` is the top layer; lower layers must not import it.
- `skynet.platform`, `skynet.domain`, `skynet.storage`, `skynet.settings`, and
  `skynet.tools` cores must stay Qt-free.
- Only `skynet.app` may import the composition-root modules.
- UI, chat, and provider code should use public subsystem APIs rather than
  reaching into another subsystem's private modules.

## Style

- Follow the existing module and naming patterns.
- Keep public re-exports explicit with `from ... import name as name`.
- Prefer small, focused changes over broad refactors.
- Keep user-facing strings concise and consistent with the existing UI.
- Do not commit generated caches, build output, or local profiles.

## Brand assets

The runtime icons are inline geometry in `skynet/ui/shared/theme`. The SVGs in
`design/brand` are exported from that geometry, so update the Python definitions
first and then regenerate the assets:

```bash
QT_QPA_PLATFORM=offscreen python design/render_preview.py
```

The brain mark is the primary logo; the skull mark is an alternate. See
[docs/branding.md](docs/branding.md).

## Releasing

Versioning, building, publishing, and desktop bundling are described in
[docs/distribution.md](docs/distribution.md).

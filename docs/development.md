# Development

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev,keyring,speech]"
```

Run from the checkout:

```bash
./run.sh
python -m skynet --data-dir /tmp/skynet-dev
```

Use a dedicated `--data-dir` for development. It keeps experiments, logs, and
conversation history out of your normal profile.

## Quality gates

```bash
ruff check .
mypy
pytest
lint-imports
```

- **Ruff** covers style, import ordering, and selected correctness rules. The
  configuration is in `pyproject.toml`. Public re-export aliases
  (`from x import y as y`) are intentional and allowed.
- **mypy** checks the core modules listed in `pyproject.toml`: domain,
  settings, platform, turn lifecycle, storage, chat, and providers, plus the
  `ui/ports`, `ui/file_viewer`, `ui/agent`, `ui/connections`, `ui/history`,
  `ui/models`, and `ui/settings` packages. The Qt-free
  domain/settings/platform/lifecycle/storage packages also enable
  `check_untyped_defs`.
- **pytest** runs the headless suite under `tests/`. Qt tests use the offscreen
  platform, so they work over SSH and in CI without a display. The default run
  skips tests marked `slow`; use `pytest -m slow` to run only those and
  `pytest -m ""` for everything (CI runs the full suite).
- **import-linter** enforces subsystem layering and Qt-free boundaries.

The suite covers the pure `domain`, `settings`, `storage`, and
`chat/lifecycle` cores, plus characterization tests for finalization, queueing,
background saves, and a real `SkynetWindow` smoke test. Add a focused test with
every behavior change. For the core coverage floor used by CI:

```bash
QT_QPA_PLATFORM=offscreen python -m pytest -q -m "" \
  --cov=skynet.domain --cov=skynet.settings --cov=skynet.storage \
  --cov=skynet.chat.lifecycle --cov=skynet.ui --cov-report=term-missing
python -m coverage report --include='skynet/ui/*' --fail-under=54
python -m coverage report \
  --include='skynet/domain/*,skynet/settings/*,skynet/storage/*,skynet/chat/lifecycle/*,skynet/ui/file_viewer/*' \
  --fail-under=55
python tools/check_coverage.py
```

`tools/check_coverage.py` holds ratcheting floors for modules that a package
average would otherwise hide, such as the OpenCode stream/client workers and
the storage pagination helpers. Raise a floor when coverage improves.

Tests live in `tests/`; use a temporary profile via `tmp_path` or the
`profile_home` fixture rather than `~/.skynet`.

## Headless checks

CLI metadata must not require PySide6:

```bash
python -m skynet --version
python -m skynet --help
```

For offscreen UI experiments:

```bash
QT_QPA_PLATFORM=offscreen python -m skynet --data-dir /tmp/skynet-headless
```

## Brand assets

Runtime icons are inline SVG geometry in `skynet/ui/shared/theme`. The fixed
brain mark lives in `theme/brain_icon.py` and is resolved with
`brain_icon_pixmap()`/`brain_icon()`; never register it in the functional icon
table. The animated sidebar mark lives in
`skynet/ui/shared/widgets/brain_mark.py`. After changing the mark, regenerate
the design exports:

```bash
QT_QPA_PLATFORM=offscreen python design/render_preview.py
```

The script writes `design/brand/brain.svg` and light/dark contact sheets to
`design/brand/`. See [branding](branding.md).

## Debugging

- Logs: `<profile>/logs/`
- Profile: `~/.skynet` or the path passed with `--data-dir`
- Configuration: `<profile>/config.json`
- History: `<profile>/history.db` (SQLite)

Increase the log level in settings, reproduce the issue, then inspect the log
file. Remove API keys and private content before sharing logs.

## Layout

See [architecture](architecture.md) for the subsystem map and dependency rules.

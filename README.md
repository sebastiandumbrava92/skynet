# Skynet

Skynet is a desktop client for local and hosted AI model endpoints. It combines
streaming chat, project-aware agent tools, local conversation history, provider
management, and a themeable PySide6 interface in a single application.

> **Status:** 0.1.0 alpha. Interfaces and on-disk formats may still change.

## Features

- **Multiple providers:** Supports Ollama (local or cloud), OpenAI-compatible
  endpoints, DeepSeek, Google Gemini, the OpenCode API, and local OpenCode
  servers.
- **Streaming chat:** Live responses, reasoning traces, tool activity, usage
  metrics, queued prompts, and per-turn inspection.
- **Project-aware agent tools:** File listing, reading, searching, writing,
  editing, and shell command execution with approval and edit-scope controls.
- **Agent state files:** Per-project editable `SOUL.md`, `TOOLS.md`, `USER.md`,
  `MEMORY.md`, `PLAN.md`, `HEARTBEAT.md`, `SCRATCHPAD.md`, and `AGENTS.md`.
- **History and export:** Searchable local SQLite history, Markdown and JSON
  export, and automatic redaction of known credentials.
- **Themes and motion:** Dark, light, and signature themes with configurable
  animation and navigation styles.
- **Desktop integration:** System tray notifications, quiet hours, and
  per-event notification controls.

## Requirements

- Python 3.11 or newer
- A desktop session supported by Qt 6 (Linux, macOS, or Windows)
- At least one configured model endpoint

## Installation

### Quick install (Linux and macOS)

```bash
./install.sh                     # Install via pip and add a Linux desktop entry
./install.sh --no-desktop-entry  # Skip the desktop menu entry
```

The installer runs `pip` directly without creating a virtual environment. Inside
an active virtual environment it installs there; otherwise it uses
`pip install --user` (no `sudo` required). On Linux it also creates a desktop
menu entry by default.

On externally managed Python installations (PEP 668, common on Debian and
Ubuntu), pass `--break-system-packages` or install inside a virtual environment.
Optional keyring and local Whisper support are included by default; customize
with `--python PATH`, `--system`, `--editable`, `--no-keyring`, or
`--no-speech`. Run `./install.sh --help` for all options.

To uninstall Skynet and remove its desktop entry while keeping your profile
data:

```bash
./install.sh --uninstall
```

### From source (recommended for development and Windows)

```bash
git clone https://github.com/sebastiandumbrava92/skynet.git
cd skynet
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -e ".[keyring,speech]"
```

### From PyPI or a wheel

```bash
python -m pip install "skynet-agent-console[keyring,speech]"
```

### Optional extras

| Extra | Purpose |
| --- | --- |
| `keyring` | Store API keys in the operating system credential service instead of the private profile file |
| `speech` | Local Whisper transcription via `faster-whisper` (cloud speech providers work without it) |
| `math` | Render LaTeX formulas as inline SVGs (without it, formulas display as plain source) |
| `dev` | Testing, linting, type-checking, and architecture verification tools |

## Running

```bash
skynet                  # Console entry point
skynet-desktop          # GUI entry point (no console window on Windows)
./run.sh                # Run directly from a source checkout
python -m skynet        # Module entry point
```

Common flags:

```bash
skynet --version
skynet --data-dir /path/to/profile
```

On first launch, open **Settings → Providers** to configure an endpoint, then
choose a model in the composer. To use file and shell tools, select a project
root from the workspace or settings.

## Data and privacy

Skynet stores one profile per data directory. The default location is
`~/.skynet` and can be overridden with `--data-dir` or the `SKYNET_HOME`
environment variable.

| Path | Contents |
| --- | --- |
| `config.json` | Connections, preferences, prompts, and tool policy |
| `history.db` | Conversation history (SQLite) |
| `layout.json` | Window and panel layout |
| `logs/` | Rotating application logs |

Profile files are created with owner-only permissions where supported.
Conversation exports redact known API keys, though you should still review
exported files before sharing them. See [SECURITY.md](SECURITY.md) for details.

## Documentation

- [Configuration and data](docs/configuration.md)
- [Architecture](docs/architecture.md)
- [Development](docs/development.md)
- [Packaging and distribution](docs/distribution.md)

## Development

```bash
python -m pip install -e ".[dev]"
ruff check .
mypy
pytest
lint-imports
python -m skynet --version
```

The test suite runs headless with `QT_QPA_PLATFORM=offscreen` and covers core
modules as well as chat finalization, queueing, saves, and window smoke tests.
See [CONTRIBUTING.md](CONTRIBUTING.md) and [docs/development.md](docs/development.md)
before opening a pull request.

## Packaging

```bash
python -m build                         # Build sdist and wheel in dist/
packaging/build_bundle.sh               # Build PyInstaller desktop bundle in dist/
```

See [docs/distribution.md](docs/distribution.md) for the release checklist, PyPI
publishing, and platform notes.

## License

MIT. See [LICENSE](LICENSE).

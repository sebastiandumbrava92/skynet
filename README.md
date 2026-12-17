# Skynet

Skynet is a desktop client for local and hosted AI model endpoints. It combines
streaming chat, project-aware agent tools, conversation history, provider
management, and a themeable PySide6 interface in one application.

> **Status:** 0.1.0 alpha. Interfaces and on-disk formats may still change.

The brain mark is the primary Skynet logo. The original skull mark is retained
as an alternate brand icon. See [Branding and assets](docs/branding.md) for the
full mark set and previews.

## Highlights

- **Multiple providers** — Ollama (local or cloud), any OpenAI-compatible
  endpoint, DeepSeek, Google Gemini, OpenCode API, and a local OpenCode server.
- **Streaming chat** — live responses, thinking traces, tool activity, usage
  metrics, queued prompts, and per-turn inspection.
- **Project-aware agent tools** — file listing, reading, searching, writing, and
  editing plus shell commands, with approval and edit-scope controls.
- **Agent state files** — editable `SOUL.md`, `TOOLS.md`, `USER.md`, `MEMORY.md`,
  `PLAN.md`, `HEARTBEAT.md`, `SCRATCHPAD.md`, and `AGENTS.md` per project.
- **History and export** — searchable local history, Markdown/JSON export, and
  redaction of known credentials.
- **Themes and motion** — dark, light, and signature themes with configurable
  animation and navigation styles.
- **Desktop integration** — tray notifications, quiet hours, and per-event
  notification controls.

## Requirements

- Python 3.11 or newer
- A desktop session supported by Qt 6 (Linux, Windows, or macOS)
- At least one configured model endpoint

## Installation

### Quick install (Linux and macOS)

```bash
./install.sh                     # pip install + Linux desktop entry
./install.sh --no-desktop-entry  # skip the desktop menu entry
```

The script installs Skynet directly with pip—no virtual environment is created.
Inside an activated environment it installs there; otherwise it uses
`pip install --user`, so no `sudo` is required. On Linux it adds a desktop menu
entry and icon by default.

If Python is externally managed (PEP 668, common on Debian and Ubuntu), pip
refuses to install into it. Use `./install.sh --break-system-packages` to install
into the user site anyway, or install inside a virtual environment. The script
also installs the optional keyring integration and local Whisper support. Use
`--python PATH`, `--system`, `--editable`, `--no-keyring`, or `--no-speech` to
customize the install. Run `./install.sh --help` for details.

To remove Skynet and its desktop entry while keeping your profile data:

```bash
./install.sh --uninstall
```

Because this installs into the same environment as your `python3`, avoid mixing
it with unrelated projects that may need conflicting dependency versions.

Windows users should use the source or wheel instructions below.

### From a source checkout

The quick installer above is the direct-pip path. The following development
setup uses a local virtual environment so the app and quality tools stay
isolated from your other Python projects.

```bash
git clone <repository-url>
cd skynet
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -e ".[keyring,speech]"
```

`keyring` is optional. When installed, API keys are stored through the operating
system credential service. Without it, keys stay in the private profile file.
`speech` adds local Whisper transcription through `faster-whisper`; without it,
cloud speech providers still work. Add `math` (e.g.
`pip install -e ".[keyring,speech,math]"`) to render LaTeX formulas as inline
SVGs; without it, formulas stay as readable plain source.

### From a wheel or PyPI

```bash
python -m pip install "skynet-agent-console[keyring,speech]"
```

## Running

```bash
skynet                  # console entry point
skynet-desktop          # GUI entry point (no console window on Windows)
./run.sh                # run from this checkout without activating a venv
python -m skynet        # equivalent module entry point
```

Useful options:

```bash
skynet --version
skynet --data-dir /path/to/profile
```

On first launch, open **Settings → Providers** to add an endpoint, then select
a model in the composer. Agent file and command tools also
need a project root; choose one from the workspace or settings.

## Data and privacy

Skynet keeps one profile per data directory. The default is `~/.skynet` and can
be changed with `--data-dir` or the `SKYNET_HOME` environment variable.

| Path | Contents |
| --- | --- |
| `config.json` | Connections, preferences, prompts, and tool policy |
| `history.db` | Conversation history (SQLite) |
| `layout.json` | Window and panel layout |
| `logs/` | Rotating application logs |

Profile files are created with owner-only permissions where the platform
supports them. Conversation exports redact known API keys, but review exported
files before sharing them. See [Security](SECURITY.md) for details.

## Documentation

- [Configuration and data](docs/configuration.md)
- [Architecture](docs/architecture.md)
- [Development](docs/development.md)
- [Packaging and distribution](docs/distribution.md)
- [Branding and assets](docs/branding.md)

## Development

```bash
python -m pip install -e ".[dev]"
ruff check .
mypy
pytest
lint-imports
python -m skynet --version
```

The test suite runs headless with `QT_QPA_PLATFORM=offscreen` and covers the
pure core modules plus characterization flows for chat finalization, queueing,
saves, and the application window. See [CONTRIBUTING.md](CONTRIBUTING.md) and
[docs/development.md](docs/development.md) before opening a pull request.

## Packaging

```bash
python -m build                         # sdist + wheel in dist/
packaging/build_bundle.sh               # PyInstaller desktop bundle in dist/
```

See [docs/distribution.md](docs/distribution.md) for the full release checklist,
PyPI setup, and platform notes.

## License

MIT. See [LICENSE](LICENSE).

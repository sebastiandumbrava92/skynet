# Skynet

**A desktop AI workspace for local and hosted models.** Skynet can do the work —
read, search, edit files, and run commands — while you stay in control of what
runs and what changes. Streaming chat, project-aware tools, per-turn inspection,
and a themeable PySide6 interface live in one native application.

![Skynet demo: a prompt is typed and sent, the live run streams tool activity, an approval is clicked, and the test result shows 2 passed in 0.02s](https://raw.githubusercontent.com/sebastiandumbrava92/skynet/main/docs/assets/readme-hero.gif)


[Watch the trailer on YouTube](https://youtube.com/shorts/hbuIGMkjS7w)

## Features

- **Multiple providers:** Supports Ollama (local or cloud), OpenAI-compatible
  endpoints such as LM Studio and vLLM, DeepSeek, Google Gemini, the OpenCode
  API, and local OpenCode servers.
- **Streaming chat with visible work:** Live responses, reasoning traces, tool
  activity, usage metrics, queued prompts, and per-turn inspection. Transcript
  output can collapse work, summarize actions, or reveal thinking while keeping
  the full trace one click away.
- **Project-aware agent tools with approvals:** File listing, reading,
  searching, writing, and editing plus shell command execution with approval
  prompts, edit-scope controls, and per-project allowlists. File tools stay
  inside the selected project root unless external edits are explicitly
  allowed.
- **Inspect every turn:** Review activity, file changes and diffs, context
  usage, and execution traces in the Inspector, with a read-only File Viewer
  for full files and earlier revisions.
- **Voice input when you want it:** Optional dictation through cloud speech
  providers or local Whisper (`faster-whisper`), with a live signal meter in
  the composer. Speech input is off until enabled in settings.
- **Local history and export:** Searchable SQLite conversation history,
  Markdown and JSON export, and automatic redaction of known credentials.
- **Themes, motion, and presentation styles:** Dark, light, and signature
  themes (Graphite by default), Classic / Layered / Capsule presentation styles,
  and configurable animation, motion, and navigation settings.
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

The installer reuses an already installed compatible `setuptools` build backend
instead of downloading one, and retries without optional extras if they cannot
be fetched. Installing from a checkout therefore works offline when the core
dependencies are already present.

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

## Python control API

Skynet can be controlled from an external Python script while the desktop app
is running; the orchestration operations are not exposed to models as agent
tools. The client uses the local control socket in the active profile
(`SKYNET_HOME`, `--data-dir`, or `~/.skynet`):

```python
from skynet import SkynetClient

with SkynetClient() as skynet:          # pass data_dir=... for another profile
    job = skynet.spawn(title="Audit", prompt="Inspect the parser", label="audit")
    job.wait(timeout_seconds=120)
    print(job.result()["reply"])
```

`SkynetClient` mirrors the orchestration surface: `list_chats`, `read_chat`,
`result`, `tree`, `statuses`, `open_chat`, `create_chat`, `send_message`,
`stop_chat`, `wait`, `spawn`, `spawn_many`, and `chat()` for a `ChatHandle`
with `.read()`, `.send()`, `.wait()`, `.result()`, `.stop()`, `.spawn()`, and
`.children()`. It also covers discovery (`list_connections`, `list_models`,
`get_defaults`), chat mutations (`rename_chat`, `set_project`, `set_model`,
`set_favorite`, `set_archived`, `update_chat`), deletion/compaction, export,
and pending approval/form resolution. `./install.sh` installs the full manual
as `~/.skynet/API.md`; `connect()` verifies that the profile's control endpoint
is reachable before returning a client.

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
- [Python control API](docs/api.md) — also installed as `~/.skynet/API.md` by `./install.sh`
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

## Contributing

Issues and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md)
for the local workflow and quality gates, and report security issues privately
as described in [SECURITY.md](SECURITY.md).

## License

MIT. See [LICENSE](LICENSE).

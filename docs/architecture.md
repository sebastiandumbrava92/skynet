# Architecture

Skynet is a layered PySide6 desktop application. The entry points are thin; most
behavior lives in feature objects that compose subsystem services.

## Layers

The import-linter contracts in `pyproject.toml` enforce this order, from highest
to lowest:

```text
skynet.ui
skynet.chat
skynet.providers
skynet.storage
skynet.tools
skynet.settings
skynet.notifications
skynet.graph
skynet.domain
skynet.platform
```

Higher layers may call lower layers through their public package APIs. Lower
layers must not import higher layers. Additional contracts enforce:

- `skynet.platform`, `skynet.domain`, `skynet.graph`, `skynet.storage`,
  `skynet.settings`, and the Qt-free tool modules never import PySide6.
- `skynet.domain` may import only `skynet.platform`.
- Only the composition root (`skynet.app`) may import `skynet.app`.
- UI, chat, provider, storage, settings, and tool code use public subsystem APIs
  rather than private modules of another subsystem.

## Entry points

| Entry | Purpose |
| --- | --- |
| `skynet.app.cli:main` | Qt-free argument parsing for `--help` and `--version`; imports Qt only when the app starts |
| `skynet.app.api:main` | Creates `QApplication`, resolves storage, installs logging and the global style, opens `SkynetWindow` |
| `skynet.__main__` | Supports `python -m skynet` |
| `packaging/launcher.py` | Entry point used by the frozen PyInstaller bundle |

`SkynetWindow` in `skynet/app/window.py` is the composition root. It creates the
store, settings service, feature objects, shared runtime state, and the UI shell.
Features receive narrow host adapters instead of importing the window.

The main window and every app-owned top-level window use client-side chrome
from `skynet/ui/shared/window_chrome.py`: a frameless window with a title bar
painted from the active theme, while move, snap, and edge-resize are delegated
to the compositor. Each window calls `install_window_chrome()` once after its
root layout exists; `QMainWindow` places the bar as its menu widget, while
dialogs and secondary windows get a full-width overlay bar plus a matching top
margin. **Inspect**, **File Viewer**, and the app's dialogs are covered this
way; dialogs without minimise/maximise hints get a close-only bar. Native
decorations cannot be tinted from Qt because the compositor owns them, and
Qt's own dialogs (message boxes, file pickers, progress dialogs) keep their
platform frames. `SKYNET_NATIVE_FRAME=1` restores the native frame everywhere
for comparison.

## UI dependency rules

The UI package graph is acyclic at runtime. `skynet.ui.shared` is a leaf for
theme, widgets, motion, localization, and constants; it must not import a
feature page or `skynet.ui.ports`. `skynet.ui.ports` owns the explicit
cross-feature adapters and may depend on `ui.shared` and domain contracts.
Feature pages depend on `ui.shared` and `ui.ports`, never on another feature's
private methods. The import-linter contracts and
`tests/test_ui_import_graph.py` enforce these rules.

## Feature areas

| Package | Responsibility |
| --- | --- |
| `skynet/ui/shell` | Window chrome, navigation, branding, page switching |
| `skynet/ui/chat` | Conversation rendering, composer, dictation, scrolling, pagination, search, subagents |
| `skynet/ui/agent` | Agent configuration, tools, and system prompts |
| `skynet/ui/connections` | Endpoint profiles, credentials, and connection checks |
| `skynet/ui/models` | Model discovery and selection |
| `skynet/ui/history` | Conversation history, recents, deletion, export dialogs |
| `skynet/ui/settings` | Preferences, appearance, providers, data maintenance |
| `skynet/ui/inspector` | Turn inspection, activity, diffs, timing, and traces |
| `skynet/ui/file_viewer` | Read-only file and revision viewer |
| `skynet/graph` | Qt-free conversation action-graph builder, layout, and view state |
| `graphcore/` | Vendored graph model, view protocols, and Qt canvas/presenter used by `skynet/graph` and Inspect → Graph |
| `skynet/ui/dashboard`, `ui/prompts`, `ui/workspace` | Supporting surfaces |
| `skynet/ui/shared` | Theme, widgets, motion, focus, localization, and constants |
| `skynet/ui/ports` | Explicit host adapters between feature objects and the composition root |

### Vendored graphcore

The graph engine is a top-level `graphcore/` package inside this repository. It
is copied from the upstream graphcore project, trimmed to the model, protocol,
canvas, and presenter seams Skynet uses, and keeps its relative imports and
`py.typed` marker. A small documented canvas patch adds edge draw-on progress
for the live graph. Setuptools packages
`graphcore*` alongside `skynet*`, `MANIFEST.in` includes its Python and typing
files, and the PyInstaller spec collects its submodules. Ruff excludes the
directory because it keeps its upstream formatting and lint baseline. There is
no `graph` extra, sibling checkout, or runtime package-index lookup.

## Python control API

`SkynetWindow` creates an `OrchestrationBridge` over the chat `Stage` and a
`ControlServer` listening on the profile's local control endpoint
(`control.sock` on POSIX, a loopback token file on platforms without Unix
sockets). The endpoint is removed when the window closes. External Python
scripts use `skynet.control.SkynetClient` (also exported as
`skynet.SkynetClient`) to send JSON requests over that endpoint. Requests are
marshalled onto the GUI thread through the bridge, so Python-controlled work
appears and streams exactly like manual chat work. The orchestration surface is
not attached to provider workers or exposed as model-facing tools.

## Chat and provider flow

1. The composer submits text, attachments, and context files through the chat
   feature.
2. `skynet.chat.runtime` and `skynet.chat.requests` coordinate a turn and choose
   the provider worker.
3. Provider workers in `skynet.providers` build request bodies, open HTTP streams
   through the credential-safe transport, and emit events.
4. `skynet.chat.lifecycle` reduces events into turn records and persists them.
5. UI features render streamed text, thinking traces, tool calls, and metrics.

OpenCode Local uses the OpenCode server API for sessions, event streams,
compaction, queued prompts, and subagent children. Other providers use Ollama's
`/api/chat` or an OpenAI-compatible Chat Completions endpoint.

Dictation is separate from chat completion. `providers.speech` routes in-memory
WAV audio to Google Gemini, an OpenAI-compatible transcription endpoint, or an
optional local `faster-whisper` model. The UI controller replaces only the
dictated composer range; audio is never written to storage.

### Follow session recovery

“Follow session” reattaches to an existing OpenCode server session after a
disconnect. It never sends a new prompt and does not stop server work when the
user stops following.

The recovery path has two required halves:

1. `skynet.providers.opencode.sessions` reads the server transcript and
   reconciles it into the local conversation.
2. `OpenCodeAgentWorker(observe_only=True)` attaches to the session event
   stream and updates the local view.

Reconciliation is deliberately conservative
(`skynet.providers.opencode.session_merge`): server messages are authoritative
by `server_message_id`, while pending inbox work, queued prompts, and local-only
messages without server identity are preserved. A local partial assistant is
matched to a server continuation instead of being duplicated; if the server copy
is still incomplete, the longer local text is retained and the watch continues
from that message. A completed server copy always wins.

The observer is seeded with pending inbox items, in-flight tool events,
background shells, and active subagents before it consumes events. This keeps a
followed turn alive while a tool, approval, form, or background job is still
pending, and lets later progress/terminal events update the existing cards.
Bounded timeouts prevent a lost completion from keeping the watch open forever.

Transcript import is a recovery requirement here; it is not compaction.
Conversation compaction uses local messages or the server-side compact endpoint
and does not call the session import path.

## Storage

`skynet.storage` owns the on-disk contract:

- `config.json` — connections, settings, prompts, and tool policy.
- `history.db` — SQLite conversation history, written incrementally. It also
  holds bounded, content-addressed exact file-revision snapshots outside the
  conversation payload.
- `layout.json` — window and panel layout.
- `logs/` — rotating logs.
- `.profile.lock` — an exclusive lock that prevents two processes from owning the
  same profile.

Writes are atomic and use private file modes. Configuration normalization lives
in `skynet.settings` and is Qt-free so malformed or older profiles can be
validated without a display.

### Background work and task pools

`SkynetWindow` owns two `TaskRunner` pools. Both are sized for blocking I/O
(provider streams, speech sockets, file and history reads, and subagent
followers) rather than for CPU-bound work, so their thread limits are not left
at Qt's core-count default. `pool` carries chat workers and short background
reads; `subagent_pool` isolates long-lived subagent followers so they cannot
starve the main pool. Long-running runnables still need cooperative
cancellation because a `QThreadPool` cannot stop work that has already started.
Python threads outside the Qt pools are created through
`skynet.platform.tasks.spawn`; long-lived service threads such as the save
coordinator opt out of global shutdown tracking because their owner has an
explicit stop/flush/join contract.

### Shutdown and history maintenance

History compaction and search-index rebuilds run as cancellable `QRunnable`
jobs. They check a cooperative cancel flag only between committed batches, never
inside a SQL transaction or a `VACUUM`. Closing the window cancels the active
job, waits for it to stop, retries the close with the window disabled, and only
then saves the final snapshot and closes the profile. The latest snapshot is
never written while maintenance still owns the database.

`HistoryStore` caches one connection per thread in a lock-protected registry.
Connections are created with `check_same_thread=False` so coordinated shutdown
can close every one after the owning workers have stopped; they are never shared
for concurrent use. `release_thread()` closes only the current thread's
connection and is used after startup loading, while `HistoryStore.close()` marks
the store closed and releases every registered connection. This keeps in-process
reopen and recovery from inheriting stale database or WAL handles.

## Adding a feature

1. Put pure logic in the lowest layer that can own it.
2. Add a feature module under the relevant `skynet/ui` package.
3. Wire it in `skynet/app/window.py` or the relevant feature composition point.
4. Expose only what other subsystems need through the package `__init__`.
5. Run `ruff check .`, `mypy`, and `lint-imports`.

## Where should this code live?

| Concern | Home |
| --- | --- |
| Pure data shape, protocol, or shared data helper | `skynet.domain` |
| Filesystem, logging, threads, or OS integration | `skynet.platform` |
| Profile/config/history persistence | `skynet.storage` |
| Settings validation, defaults, and writes | `skynet.settings` |
| Model endpoint transport and worker framing | `skynet.providers` |
| Turn lifecycle, queue, inbox, and orchestration | `skynet.chat` |
| Agent tool execution and schemas | `skynet.tools` |
| Composition, app startup, and task ownership | `skynet.app` |
| Reusable theme, widgets, motion, and constants | `skynet.ui.shared` |
| Cross-feature host adapters | `skynet.ui.ports` |
| A user-facing feature page | the matching `skynet.ui.<feature>` package |

# Configuration and data

Skynet stores everything for one profile inside a single data directory. The
default is `~/.skynet`.

## Choosing a profile

Resolution order:

1. `--data-dir PATH`
2. `SKYNET_HOME` environment variable
3. `~/.skynet`

```bash
skynet --data-dir ~/skynet-work
SKYNET_HOME=~/skynet-work skynet
```

A profile is locked while the application is open. Starting a second instance
against the same profile reports that the profile is already in use.

## Files

| File | Purpose |
| --- | --- |
| `config.json` | Connections, selected connection, preferences, prompts, and tool policy |
| `history.db` | Conversation history in SQLite |
| `layout.json` | Window geometry and panel layout |
| `logs/` | Rotating application logs |
| `.profile.lock` | Process lock for the active profile |

`config.json` and `history.db` are independent: conversation history never
appears in the configuration file. The profile directory and files are created
with owner-only permissions where the platform supports them.

## Connections

Connections are configured in **Settings → Providers**. Each profile stores a
name, location, provider, base URL, API key, context length, and optional model
overrides.

| Provider | Location | Default endpoint |
| --- | --- | --- |
| Ollama | Local | `http://localhost:11434` |
| Ollama | Remote | `https://ollama.com` |
| OpenAI-compatible | Local or remote | user supplied |
| DeepSeek | Remote | `https://api.deepseek.com` |
| Google Gemini | Remote | `https://generativelanguage.googleapis.com/v1beta/openai/` |
| OpenCode API | Remote | `https://opencode.ai/inference/openai/v1` |
| OpenCode Local | Local | running OpenCode server address |

Provider-specific behavior:

- **Ollama** supports local sampling options, context length, keep-alive, and
  thinking controls. Local addresses usually need no API key.
- **OpenAI-compatible** endpoints must accept Chat Completions requests. This
  covers LM Studio, vLLM, and similar servers.
- **DeepSeek** and **Google Gemini** use their OpenAI-compatible endpoints with
  provider-specific thinking fields.
- **OpenCode API** is pay-as-you-go inference. For a Go subscription configured
  in the terminal, use **OpenCode Local** and select an `opencode-go/` model.
- **OpenCode Local** talks to a running OpenCode server and adds sessions, event
  streams, compaction, queued prompts, and subagent children.

API keys are stored through the operating system credential service when the
optional `keyring` package is installed. Otherwise, they remain in the private
`config.json`. **Settings → Data → Remove credentials** clears saved keys.

## Speech input

Dictation is configured in **Settings → Speech** and is **off by default**.
While disabled, the composer has no microphone button and Skynet does not open
an audio device or load a speech model; the Speech settings controls stay
disabled. When enabled, the page lists detected input devices, allows choosing
one (or the system default), and includes **Test microphone**, which opens the
device and shows its live signal meter until **Stop test** is clicked.

Cloud providers reuse an existing connection, so their API keys stay in the
normal credential path described above. Local Whisper requires the optional
`faster-whisper` dependency:

```bash
pip install "skynet-agent-console[speech]"
```

The first local recording downloads the selected Whisper model before the
microphone starts listening and reports preparation progress in the composer;
clicking the mic again cancels preparation. **Settings → Speech** shows whether
`faster-whisper` is installed, whether the selected model is already cached and
how much disk it uses, and provides **Prepare model** with a progress indicator.
A confirmed **Delete model** action removes the cached model off the UI thread
and refuses while that model is transcribing. Audio stays in memory and is
never written to disk, added to history, or uploaded when the local provider is
selected. Local transcripts use deterministic cleanup only; no second local
model is invoked.

## Agent tools and permissions

Tool behavior is configured in **Settings → Agent**:

- Enable or disable project tools.
- Require approval for file changes, scoped edits, and commands.
- Set the maximum tool rounds per response and command timeout.
- Maintain a per-project allowlist.
- Edit agent state files (`SOUL.md`, `TOOLS.md`, `USER.md`, `MEMORY.md`,
  `PLAN.md`, `HEARTBEAT.md`, `SCRATCHPAD.md`, `AGENTS.md`).

File tools stay inside the selected project root unless external edits are
explicitly allowed. The command tool runs with the user's permissions and is not
sandboxed; approval prompts are the primary control.

## Appearance

Themes, UI font, text scale, animation intensity, motion style, navigation
style, and editor highlighting are configured under **Settings → Appearance**
and **Settings → Animations**. The default theme is `graphite`; legacy theme ids
are mapped to their current equivalents.

## History and export

Conversation saving can be disabled in **Settings → Chat**. History supports
search, per-conversation deletion, bulk deletion, and export to Markdown or JSON.
Exports redact known connection secrets. They may still contain sensitive text
from messages, tool output, attachments, or logs—review files before sharing.

## Backup and reset

To back up a profile, close Skynet and copy the entire data directory. To reset,
close Skynet and remove or rename the directory; a new default profile is created
on the next launch.

## Logs and diagnostics

Logs live in `logs/` inside the active profile. The log level is configurable in
settings. When reporting a problem, include the Skynet version, platform, and
relevant log lines with secrets removed.

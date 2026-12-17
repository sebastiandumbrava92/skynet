# Security policy

## Supported versions

Skynet is currently in alpha. Security fixes are applied to the latest release
only.

| Version | Supported |
| --- | --- |
| 0.1.x | Yes |

## Reporting a vulnerability

Please report security issues privately rather than opening a public issue.
Use the repository's **Security → Report a vulnerability** flow (GitHub private
security advisories) so the report and any proposed fix can be discussed before
disclosure.

Include:

- the affected version and platform,
- steps to reproduce,
- the impact you observed, and
- any relevant logs with secrets removed.

## Data handling

- One profile is stored per data directory, by default `~/.skynet`.
- `config.json`, `history.db`, and `layout.json` are created with owner-only
  permissions where the platform supports POSIX modes.
- When the optional `keyring` package is installed, connection secrets are stored
  through the operating system credential service. Otherwise they remain in the
  private configuration file.
- Conversation exports redact known connection secrets, but tool output and
  message text may still contain sensitive data. Review exported files before
  sharing them.
- The agent's `run_command` tool executes with the user's permissions and is not
  filesystem-sandboxed. Review approval prompts before allowing commands.
- HTTPS-to-HTTP redirects are refused, and authorization headers are stripped on
  cross-origin redirects.

## Logs

Application logs are written under `logs/` inside the active profile. They may
include request metadata and errors. Remove logs before sharing a profile or a
bug report if they contain private data.

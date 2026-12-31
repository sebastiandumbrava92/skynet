# Skynet Python Control API

Skynet exposes a local Python control API for driving a **running** Skynet
profile from an external Python process. The API talks to the application over
a private local endpoint owned by the running window:

- On Linux/macOS: `<profile>/control.sock` (mode `0600`).
- On platforms without Unix sockets: a loopback token file
  `<profile>/control.json` (mode `0600`).

The profile is discovered in this order:

1. `SkynetClient(data_dir=...)`
2. `SkynetClient(home=...)`
3. the `SKYNET_HOME` environment variable
4. `~/.skynet`

Only one Skynet window can own a profile at a time. The endpoint exists only
while that window is running and is removed when the window closes.

## Quick start

```python
from skynet import SkynetClient, connect

# connect() verifies the endpoint is reachable before returning.
with connect() as skynet:
    defaults = skynet.get_defaults()
    print(defaults)

    job = skynet.spawn(
        title="Repository audit",
        model=defaults["model"],
        connection_id=defaults["connection_id"],
        project="/path/to/project",
        label="audit",
    )
    job.send("List the project files and summarize the repository.")
    outcome = job.wait(timeout_seconds=300, until="terminal")
    print(job.result()["reply"])
```

`SkynetClient` can be constructed without contacting the app:

```python
client = SkynetClient()                    # default profile
client = SkynetClient(data_dir="/tmp/work")  # another profile
client.ping()                              # raises SkynetNotRunningError if absent
```

All methods are synchronous and safe to call from an ordinary Python script.
When embedding Skynet in the same process, run blocking calls such as `wait()`
off the Qt GUI thread.

## Discovery

| Method | Description |
| --- | --- |
| `ping()` | Return the app name, version, and `api_version`; raises `SkynetNotRunningError` if down |
| `get_defaults()` | Return the active profile's default `connection_id`, `connection_name`, `model`, and `project_root` |
| `list_connections()` | List configured connections (credentials are never included) with models and defaults |
| `list_models(connection_id="", include_metadata=False)` | List models for one connection, or all connections when omitted |

Connection entries contain `connection_id`, `name`, `provider`, `location`,
`url`, `models`, `selected_model`, `default_model`, and `context_length`.
`include_metadata=True` adds `model_metadata` for the requested connection.

## Chats and metadata

Every chat status includes:

`chat_id`, `title`, `exists`, `state` (`running`, `waiting`, `idle`), `phase`,
`terminal`, `blocked`, `waiting_for`, `needs`, `settled`, `outcome`, `reply`,
`error`, `revision`, `label`, `parent_chat_id`, `depth`, `model`,
`connection_id`, `connection_name`, `project_root`, `favorite`, `archived`,
`idempotency_key`, `created`, `updated`, `pending_approvals`, `pending_forms`,
and `queued_messages`.

For a chat ID that does not exist, `statuses()` returns a synthesized row with
`exists: false`, `state: "unknown"`, and `outcome: "unknown"`. Use `exists` (or
prefer `read_chat()` / `result()`, which raise `ChatNotFoundError`) to detect
missing chats.

### Reading and searching

```python
chats = client.list_chats(
    query="",                  # filter title / id / label
    status="",                 # "", "running", "waiting", or "idle"
    limit=20,                  # max 50
    label="",
    parent_chat_id="",
    root_chat_id="",           # chat plus all descendants
    offset=0,
    favorite=None,             # True / False / None
    archived=None,             # True / False / None
    project_root="",
    model="",
    connection_id="",
    idempotency_key="",
)
# returns {"chats": [...], "total": N, "offset": ..., "limit": ..., "has_more": bool}

client.status(chat_id)         # one status row
client.statuses([chat_id, ...])  # {"results": [...]}
client.read_chat(chat_id, tail=20, after_revision="")
client.result(chat_id)         # status + activity summary, changed files, commands, metrics
client.tree(chat_id)           # root and descendants with depth/parent metadata
client.export_chat(chat_id, format="markdown")  # "markdown" or "json"; content is redacted
```

`read_chat` returns a bounded window (up to 100 messages, 12,000 characters per
message) plus `first_index`, `total_messages`, and `has_more`. Pass the previous
`next_revision` as `after_revision` to fetch newer messages; if more than `tail`
new messages are pending, `read_chat` returns the earliest unread window and
`next_revision` advances only through that window so callers can catch up
without skipping messages. `export_chat` returns the complete conversation in
the chosen format.

### Creating chats

`create_chat()` / `spawn()` accept:

```python
job = client.spawn(
    title="Worker",
    project="/path/to/project",   # initial project root
    prompt="Start here",           # optional first prompt
    files=["/path/to/attachment"], # optional attachments; requires prompt
    open=False,                    # open in the Skynet window
    label="worker",                 # short orchestration label
    idempotency_key="worker-1",     # retries return the same child
    connection_id="...",            # optional connection override
    model="...",                    # optional model override
    parent_chat_id="",              # optional parent for lineage
)
```

`create_chat()` returns the new chat status plus `prompted` and `deduplicated`.
`spawn()` returns a `ChatHandle` and exposes those flags as
`handle.prompted` and `handle.deduplicated`; `spawn_many([...])` creates several
handles. Prompting requires a connection and model. With `idempotency_key`,
repeating the same key under the same parent returns the existing chat instead
of creating a duplicate, and `list_chats(idempotency_key=...)` can locate it
later. Parent IDs supplied under another chat's ownership must stay within that
chat's descendant tree.

### Updating chats

```python
job.rename("New title")
job.set_project("/path/to/project")    # also: set_project_root(...)
job.set_model("provider/model", connection_id="...")
job.set_favorite(True)
job.set_archived(True)
job.update(title="...", project_root="...", model="...", connection_id="...",
           favorite=False, archived=False)
```

`set_project("")` clears the project root. Changing the project root or
connection/model follows the same rules as the UI (including invalidating an
incompatible provider session). `update_chat(chat_id, **fields)` and
`ChatHandle.update(**fields)` accept the same fields. Mutations return the
updated status.

### Deleting and compacting

```python
job.delete()                       # returns {"chat_id": ..., "deleted": bool}
client.delete_chats([chat_id, ...])  # {"deleted_chat_ids": [...], "count": N}
job.compact()                      # starts compaction; returns status + started=True
```

Deleting a chat with an active turn raises `ChatBusyError`; stop it first or
wait for it to settle. `delete_chats()` also returns a `failed` list with
per-chat errors if any deletion does not complete. `compact_chat()` follows the
provider-specific path (local summary chat or OpenCode server-side compaction)
and raises `PromptRejectedError` if compaction cannot start.

## Messaging and waiting

```python
job.send(
    "Continue",
    delivery="steer",              # "steer" into a running turn, or "queue"
    files=["/path/to/file"],       # up to 20 paths
)
job.wait(timeout_seconds=120, until="settled")
job.stop()
```

`until="settled"` returns when a chat finishes, fails, stops, is disconnected,
or is waiting for approval/form input. `until="terminal"` waits past approval
and form prompts until a final outcome. `mode="any"` or `"all"` works for
multiple chats: `client.wait([job_a, job_b], mode="all", timeout_seconds=300)`.
The control server waits on state-change notifications, so external callers do
not busy-poll for status. Wait results include `results`, `settled_chat_ids`,
`blocked_chat_ids`, `until`, and `timed_out`.

For a one-shot request, `job.ask(text, timeout_seconds=120, until="terminal")`
sends the prompt, waits, and returns the final `result()` payload with
`timed_out` added. `send_message()` accepts the same options as `job.send()`;
`stop_chat()` is the same as `job.stop()`. `status()` exposes `queued_messages`
so a script can inspect queued work. `open_chat(chat_id)` brings a chat to the
foreground.

## Approvals and forms

When a chat is blocked on user input, its status includes `pending_approvals`
and/or `pending_forms` and `needs` is `"approval"` or `"form"`.

```python
job.resolve_approval(call_id="", allowed=True, always=False)
job.resolve_form(form_id="", answer={"question_id": "answer"}, dismiss=False)
```

`call_id` and `form_id` are optional when only one item is pending. `always=True`
also adds the tool approval rule just like the UI. Dismiss a form with
`dismiss=True` and no answer.

## Errors

Errors are raised as Python exceptions with a stable `.code` attribute where
applicable:

| Exception | Code | Meaning |
| --- | --- | --- |
| `SkynetNotRunningError` | — | No control endpoint for this profile |
| `OrchestrationError` | `orchestration_error` | Base error |
| `ChatNotFoundError` | `not_found` | Unknown conversation |
| `ChatNotOwnedError` | `not_owned` | Conversation is outside the caller's ownership scope |
| `SelfPromptError` | `self_prompt` | A chat tried to prompt itself |
| `ChatBusyError` | `busy` | Action cannot run while a turn is active |
| `DepthLimitError` | `depth_limit` | Orchestration depth limit reached |
| `ChildLimitError` | `child_limit` | Per-turn child limit reached |
| `ModelRequiredError` | `model_required` | A model/connection is required |
| `InvalidArgumentError` | `invalid_argument` | Invalid argument or missing pending item |
| `PromptRejectedError` | `not_accepted` | Prompt or compaction was not accepted |
| `FeatureUnavailableError` | `unavailable` | Operation is unavailable in this session |
| `WaitCancelledError` | `cancelled` | Wait was cancelled |

## ChatHandle shortcuts

A `ChatHandle` wraps one chat ID:

```python
job.status()
job.read(tail=20, after_revision="")
job.result()
job.send(text, delivery="steer", files=None)
job.ask(text, timeout_seconds=120, until="terminal")
job.wait(timeout_seconds=120, until="settled", stop_event=None)
job.stop()
job.open()
job.parent()
job.rename(title)
job.set_project(root)
job.set_model(model, connection_id="")
job.set_favorite(True)
job.set_archived(True)
job.update(**fields)
job.delete()
job.compact()
job.export(format="markdown")
job.resolve_approval(call_id="", allowed=True, always=False)
job.resolve_form(form_id="", answer=..., dismiss=False)
job.spawn(**create_chat_fields)
job.children(limit=50)
```

`ChatHandle` instances returned by `spawn()`/`spawn_many()` carry
`deduplicated` and `prompted` flags. `rename()` and `update()` refresh the
handle's `title`.

## Manual installation

Running `./install.sh` installs the manual into the profile directory as
`~/.skynet/API.md` (or `$SKYNET_HOME/API.md` when set), with owner-only
permissions. Uninstalling Skynet keeps profile data, including this manual.

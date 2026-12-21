# Skynet Orchestrator Plan

Status: design plan only. No implementation decisions beyond the stated invariants
are finalized; open problems are intentionally left unresolved in
[Open problems](#open-problems).

## Goal

A user starts a normal Skynet chat and prompts an orchestrator, for example:

> "I want you to act as an orchestrator. I have Skynet running. Using
> opencode-go/deepseek-v4.1-flash, keep refining this project until
> [specification]."

The orchestrator uses tools provided by Skynet to create and drive other Skynet
chats: creating chats, submitting prompts, observing results, refining prompts,
stopping work, and iterating toward the specification.

The result should look and behave as if the user were performing those actions
inside Skynet:

- New chats appear in Recent chats and in normal chat surfaces.
- Submitted prompts appear as ordinary user messages in those chats.
- Live responses, tool activity, approvals, unread state, and notifications use
  the existing Skynet UI paths.
- Any open Main or Mirror view of a delegated chat stays synchronized.
- The user can open, watch, steer, stop, or take over a delegated chat at any
  time.

## Hard invariants

1. **Skynet is the only control plane.**
   Every orchestration action is executed by the running Skynet application
   against Skynet state through Skynet's own feature and runtime APIs.

2. **Skynet is the only model-interaction path.**
   If the orchestrator asks for a model such as
   `opencode-go/deepseek-v4.1-flash` to do something, it does so by invoking a
   Skynet chat whose Skynet connection profile and model resolve to that model.
   The orchestrator must not call OpenCode, provider HTTP endpoints, provider
   SDKs, or an `opencode` CLI directly.

3. **Delegated chats are first-class Skynet chats.**
   They live in the same canonical chat collection, transcript store, Recent
   chats model, request store, queue, and session-event system as chats created
   by the user. There is no shadow conversation or separate orchestration-only
   storage.

4. **User actions and orchestrator actions share the same execution seam.**
   Prompt submission, queueing, cancellation, model/project assignment, live
   cards, persistence, and notifications should go through the same runtime
   methods as user actions wherever possible.

5. **No direct widget or worker-thread mutation.**
   Provider workers run off the GUI thread. All mutations of chats, requests,
   recents, Qt models, and widgets must be dispatched onto the GUI thread
   through an explicit control service.

6. **The user's current view is not hijacked.**
   Creating or prompting a delegated chat must not silently replace the user's
   active chat, discard the current composer draft, or change global model /
   connection selections.

7. **Skynet remains the approval authority.**
   Orchestration must not create a path that bypasses Skynet's tool approvals
   or form answers.

## Scope boundaries

The plan covers:

- an in-app control service and command surface,
- how an orchestrator chat receives and calls that surface,
- mapping commands onto existing runtime, storage, and UI behavior,
- provider-specific constraints, especially OpenCode Local,
- safety, observability, persistence, and testing,
- an incremental delivery plan.

The plan does not decide the items listed in
[Open problems](#open-problems), including how tools are enabled, exact
autonomy/approval rules, visual attribution, budgets, and the OpenCode Local
tool-bridge mechanism.

## Existing architecture touchpoints

| Concern | Existing seam | Planning note |
| --- | --- | --- |
| Per-chat submission | `skynet/chat/runtime.py:ChatRuntimeFeature.send_prompt_for_chat` and `skynet/chat/submission.py` (`_send_message_for_chat`, `_route_submission`, `_start_submission_worker`) | Canonical entry point for queued/steered prompts, user messages, live cards, recents, and session events. Needs richer command result metadata and explicit source attribution. |
| Per-chat controls | `ChatRuntimeFeature.stop_chat`, `set_chat_model`, `set_chat_project`, `compact_chat_for_chat` | Good initial control surface. Model/project updates must not rely on the shell pickers. |
| Chat creation | `ConversationRepository.create` (as used by `_send_target`), `RecentChats.mark_active` | Need an explicit helper for creating a chat without changing the active view or composer state. Empty-chat recents behavior is an open question. |
| Turn completion source of truth | `skynet/chat/requests.py:GenerationController.finish`, `TurnRegistry` / turn store, requests mapping | Waiting for a child turn should observe finalization/state transitions here, not poll provider-specific output. |
| Live synchronization | `skynet/chat/session.py:ChatSessionRegistry`, `ChatSession.publish` | Main and Mirror views already subscribe. Any canonical runtime transition should continue to publish the same session events. |
| Storage | `skynet/storage/conversations.py`, `skynet/storage/recents.py`, config normalization | New lineage/orchestration metadata must survive saving and loading; existing config normalizers may need awareness. |
| Recents / lists | `skynet/ui/history/recents.py:RecentsFeature`, `skynet/ui/product/feature.py:render_chat_list`, `render_dashboard_chats` | Calls to render are needed after creation/metadata changes. Live updates happen via existing rendering hooks. |
| Project tools | `skynet/tools/runtime.py:ToolRuntime`, `skynet/tools/schemas.py:TOOL_SCHEMAS` | Currently validates and executes only static project tools. Injected orchestrator tools should not make `skynet.tools` depend on `skynet.chat` or Qt. |
| API/model tool loop | `skynet/providers/worker.py:APIWorker._chat_with_tools` | Runs on a worker thread. Needs an injected non-project tool provider/callback without importing higher layers. |
| OpenCode Local | `skynet/providers/opencode/agent_worker.py`, `client.py`, `agent_events.py` | Skynet observes an OpenCode server session; its tool loop is server-side. Exposing Skynet tools here requires a Skynet-owned bridge. |
| Composition root | `skynet/app/window.py`, `skynet/app/feature_factories.py` | Owns pool, runtime features, session registry, mirror controller, and the GUI thread. Natural wiring point for the control service / dispatcher. |
| Dependency layering | `pyproject.toml` import-linter contracts and `docs/architecture.md` | `ui → chat → providers → storage → tools → settings → …`. Provider/tool modules cannot import `skynet.chat` or `skynet.app`; dependencies must be injected. |

## Proposed architecture

```text
User
  │
  ▼
Orchestrator chat (normal Skynet chat)
  │  tool calls
  ▼
Skynet tool registry (single source of truth for names, schemas, descriptions)
  ├─ native tool adapter → APIWorker tool loop
  └─ MCP adapter
       ├─ Skynet-managed local IPC bridge for OpenCode Local orchestrator
       └─ loopback MCP transport for other MCP-capable orchestrators
  │  request/response across thread boundary
  ▼
SkynetOrchestratorControl (GUI thread)
  │  validates capability, resolves targets, executes commands
  ▼
Existing Skynet features and canonical state
  ├─ ChatRuntimeFeature (send/stop/queue/model/project)
  ├─ ConversationRepository + RecentChats
  ├─ Turn/request stores + session registry
  └─ existing render/notification/save callbacks
  │
  ▼
Main / Mirror / Recent chats, normal provider workers
  │
  ▼
Provider transports (including OpenCode Local through existing integration)
```

The standard approach behind this shape is: expose application actions as
tools, route every action through one authoritative command service that also
backs the UI, publish canonical state through the existing event/session system,
and keep permissions, credentials, and limits in the app. MCP is the natural
external boundary when the orchestrator is not the in-app tool-loop provider.

### Proposed components

Names are illustrative until the open decisions are made.

1. **Shared Skynet tool registry**
   - Pure, serializable tool schemas, descriptions, validation, and result/error
     envelopes for the control surface.
   - Single source of truth used to generate both native provider tool
     definitions (OpenAI-style function schemas) and MCP tool definitions, so
     the two interfaces cannot drift.
   - Likely owned by a Qt-free module without importing `skynet.chat`,
     `skynet.ui`, or `skynet.app`.

2. **Native tool injection seam in provider workers**
   - `ToolRuntime` / `APIWorker` accept extra tool definitions and an injected
     handler callback (or an external-tool provider interface).
   - Built-in project tools keep their existing behavior and policy checks.
   - Tool calls to Skynet control tools are routed through the injected bridge,
     which marshals to the GUI thread and waits for a result.
   - Tool activity still emits the existing tool events and appears in the
     orchestrator transcript.

3. **GUI-thread control service**
   - Lives inside the running app and owns execution of control commands.
   - Receives requests from worker threads via queued Qt signals, an in-process
     dispatcher, or the local IPC/MCP adapter.
   - Executes against `ChatRuntimeFeature`, repositories, and render/save
     callbacks on the GUI thread.
   - Returns structured results/errors to the calling tool request.
   - Associates each request with the orchestrator chat/turn for policy,
     cancellation, and lineage. The orchestrator/session identity is supplied
     by Skynet's adapter, never trusted from model arguments.

4. **Wait/cancellation coordinator**
   - Tracks child turns by canonical request IDs / chat IDs.
   - Wakes waiting tool calls on terminal outcomes, attention states
     (approval/form), timeout, or cancellation of the orchestrator.
   - Does not block the GUI thread.

5. **MCP adapter and local bridge**
   - Exposes the shared tool registry to MCP-capable orchestrators.
   - For OpenCode Local, Skynet can configure a Skynet-owned MCP server/bridge
     into the session; the bridge talks over local IPC to the running app.
   - For other MCP clients, an authenticated loopback transport or local IPC
     can expose the same tools. The exact MCP transport/mechanism remains open.
   - The bridge must route tool calls back into the control service and must
     not expose direct provider control to the model. See
     [Exposing the control surface to a model without source access](#exposing-the-control-surface-to-a-model-without-source-access)
     for the contract design and provider/transport details.

## Exposing the control surface to a model without source access

Assume the orchestrating model has never seen Skynet's source, configuration,
storage paths, or internal classes. The interface must therefore be entirely
self-describing through tool definitions and tool results.

### Principles

1. **Task-oriented tools, not internal objects.**
   Expose the handful of operations an orchestrator needs rather than raw
   storage rows, widgets, threads, or provider payloads. Prefer clear verbs such
   as list chats, start/send chat, wait, inspect, and stop.
2. **One shared contract.**
   Define tool names, schemas, descriptions, validation, results, and errors
   once in the shared registry. Generate native tool declarations and MCP tool
   declarations from that registry.
3. **Self-describing schemas.**
   Every parameter needs a type, description, bounds, and any enum values.
   Use opaque IDs so the model never constructs internal paths or identifiers.
   Schemas should be strict (`additionalProperties: false`).
4. **Environment discovery through tools.**
   The model cannot read Skynet's config files, so tools must expose available
   choices: configured models/connections, permitted project roots, and
   existing chats (for example through `skynet_get_capabilities`,
   `skynet_list_models`, and `skynet_list_chats`). Do not require it to guess
   provider/model string formats.
5. **Consistent structured results.**
   Return a stable result envelope with status, bounded summary, relevant IDs,
   and optional `next_actions`. Errors should include a machine-readable code,
   a clear message, and an actionable hint (for example: "No such model. Call
   `skynet_list_models` to see configured models.").
6. **Bounded context.**
   Return summaries/excerpts by default with explicit pagination/limits and a
   `truncated` marker. Never dump full transcripts, raw tool output, or
   provider payloads into the orchestrator context by default.
7. **Workflow guidance in the contract.**
   Include a short usage guide in MCP server instructions if supported by the
   client and/or in tool descriptions, plus an optional help tool/resource. The
   guide should stay brief; the schemas should remain sufficient on their own.
8. **No reliance on source-reading or shell discovery.**
   The model should not need to read Skynet's repository, inspect a CLI's
   `--help`, or use shell commands to learn the control surface. These are
   slow, brittle, require extra permissions, and bypass the app's typed
   capability checks.

### Why MCP is the preferred external boundary

- It is supported by MCP-capable orchestrators such as OpenCode Local and
  Google Antigravity, as well as other agent clients.
- Tools carry their own names, descriptions, and JSON schemas.
- MCP can also expose short documentation/resources if needed.
- The in-app orchestrator can still use native function calling generated from
  the same registry; MCP is the provider-agnostic adapter for models whose tool
  loop Skynet does not own.

A raw local HTTP/JSON API could serve as a transport and is useful for CLI or
test tooling, but the model-facing contract should be the tool/MCP layer rather
than asking a model to hand-craft HTTP requests. A CLI could be a debugging
convenience later, but should not be the primary model interface.

### Transport sketch (details open)

```text
Skynet process (GUI thread control service)
  ├─ native in-process adapter (APIWorker tool loop)
  ├─ loopback/unix-socket MCP transport (MCP-capable clients)
  └─ stdio bridge process launched/configured by Skynet for OpenCode Local
```

- Local IPC (Unix domain socket on Linux/macOS, named pipe or authenticated
  loopback on Windows) is preferable to exposing a public network port.
- Use a per-orchestrator-session capability token created by Skynet and bind
  only to local transport.
- A stdio MCP bridge can be configured by Skynet into an OpenCode Local session;
  it should not be a separately user-managed server that knows how to reach the
  app without Skynet's lifecycle/authentication.
- Models only see tool definitions and results, never sockets, tokens, or
  provider endpoints.

### About Antigravity and similar external orchestrators

Based on current public Antigravity documentation (which changes quickly):

- Antigravity supports MCP as a client, plus a CLI headless mode, a Python SDK
  for programmatic agent harnesses, and its own multi-agent features (agents,
  subagents, workflows, swarms, and remote control of sessions).
- Skynet can expose its control surface as an MCP server so an Antigravity agent
  could drive Skynet actions; Skynet would still execute every action through
  its own UI/runtime, preserving the "done through Skynet" invariant.
- Antigravity's own orchestration features (subagents/swarms/sessions) are
  internal to its agent framework. There is no documented general-purpose
  public API found for an agent to create a new conversation in the Antigravity
  UI and inject prompts into it as user-typed turns. The plan must not depend
  on such an API.
- If Skynet's own in-app orchestrator is required (rather than an external
  Antigravity agent driving Skynet), the in-app tool/MCP registry above is the
  relevant path.

## Command surface

Start with a small, explicit set of commands. Every command should accept
structured arguments and return structured JSON-serializable results.

### Common semantics

- Commands operate only on Skynet IDs and Skynet configuration.
- Model/connection references are resolved against Skynet connection profiles.
- The model must be able to discover valid choices (models/connections,
  projects, chats) through tools; it should not need to read config or source.
- Tool descriptions and schemas must be self-contained and strict.
- Results should use a consistent envelope and include stable status/error codes
  and actionable hints so the orchestrator can recover instead of guessing.
- Large fields (transcripts, file diffs, tool outputs) must be bounded and/or
  paginated, with truncation indicated.
- Commands must report when the target state is waiting on the user rather than
  treating it as a failure or auto-answering it.
- Commands that create or mutate state should save via Skynet's existing save
  path.

#### Result / error shape (proposed)

```json
{
  "ok": true,
  "status": "completed",
  "chat_id": "...",
  "summary": "...",
  "truncated": false,
  "next_actions": ["..."]
}
```

```json
{
  "ok": false,
  "error": {
    "code": "model_not_configured",
    "message": "No Skynet connection provides this model.",
    "hint": "Call skynet_list_models to see configured models."
  }
}
```

### Candidate commands

#### `skynet_get_capabilities` / `skynet_list_models`

Expose Skynet's available orchestration targets in model-friendly form:

- configured connection/model choices that Skynet can resolve,
- permitted project roots (if the orchestrator may choose them),
- tool capability/version info and any workflow limits.

Should never expose API keys, auth headers, raw config files, or internal
storage details. Exact command split (one capabilities command vs separate list
commands) is open.

#### `skynet_help`

Optional concise usage guide / examples for a model with no source access.
Alternatively/supplementarily, put the guide in MCP server instructions and tool
descriptions. Whether a separate help tool is needed is open.

#### `skynet_list_chats`

List conversations visible in Skynet with bounded metadata:

- chat ID, title, project root, connection/model,
- busy/running status, needs-input/approval status,
- unread, archived/favorite/pinned if relevant,
- recency timestamps/order,
- optional filters (project, model, recent limit).

Should query canonical chat/recents/request state rather than duplicating list
logic.

#### `skynet_get_chat`

Return bounded details for one chat:

- metadata and current activity status (idle, running, awaiting approval,
  waiting for form answer, failed, stopped, etc.),
- recent messages and/or paginated transcript in a form suitable for model
  consumption,
- active/pending tool or form state summary,
- possibly changed-file summary derived from canonical tool events.

It must not return raw provider credentials or bypass redaction rules. Whether
it returns raw message objects, rendered text, or a summarized model-friendly
view is an open design detail.

#### `skynet_create_chat`

Create a first-class Skynet chat with:

- optional title,
- project root,
- Skynet connection ID and model (or a model selector resolved through Skynet),
- optional initial prompt (the atomic combined command is discussed below).

Requirements:

- use the same chat creation path/fields as user-created chats,
- set model/connection/project on the chat without mutating global pickers or
  the user's active chat,
- update chat list/dashboard/recents surfaces according to the chosen behavior,
- return the new chat ID and enough state to prompt it.

#### `skynet_start_chat`

Candidate convenience command that creates a chat and submits its first prompt in
one step. This may be more reliable for a model that has no source access than
requiring it to learn create-then-send sequencing, though whether to keep
separate `create_chat`/`send_prompt` commands as well is an open decision.

#### `skynet_send_prompt`

Submit a prompt to an existing Skynet chat:

- chat ID, text, optional attachments/context files,
- delivery semantics (new turn, queue, steer) mapped to existing submission
  behavior,
- optional send options supported by the runtime.

This must flow through the canonical submission path so user messages, live
cards, queue state, session events, storage, notifications, and recents update
normally. The command result should return enough identity to correlate the
submitted turn (request ID, message index, queued status, etc.), which likely
requires an additive runtime helper rather than relying on the current boolean
return of `_send_message_for_chat`.

#### `skynet_wait_for_chat`

Wait for a condition on a chat or specifically on a prompt submitted by this
orchestrator:

- chat ID / known request or turn identity,
- target condition (turn terminal, any running work done, attention/approval
  needed),
- timeout and cancellation awareness.

Returns either:

- completed/stopped/failed outcome plus a bounded result/summary, or
- still running / needs user input / timed out, with enough context to decide
  whether to call again.

Important semantics to specify in implementation:

- Waiting must baseline against the turn created by the orchestrator, not an
  older turn that happened to be in flight.
- User intervention while waiting must be handled cleanly (queue, steer, stop,
  approval, deletion).
- Waiting must be interruptible by orchestrator cancellation.

#### `skynet_stop_chat`

Stop the active turn in a chat using the same stop/cancellation path as the UI.
Returns whether work was running/stopped.

#### Later candidates

- `skynet_retry`
- `skynet_compact`
- `skynet_set_chat_model`
- `skynet_set_chat_project`
- richer chat search
- explicit open/Mirror/watch actions (if desired; see open problems)

## Execution mechanics

### GUI-thread dispatch

All control commands that read or mutate canonical app state execute on the
GUI thread. A worker-thread tool call should:

1. Serialize the request with an operation ID and orchestrator context.
2. Post it to the control service on the GUI thread.
3. Wait for the service to complete (with cancellation/timeout).
4. Receive the structured result/error and return it as tool output.

For `wait_for_chat`, the control service should not busy-wait on the GUI thread.
It should register a watch on canonical turn/session events and wake the waiting
call on state transitions or timeout.

### Prompt submission and reflection

Preferred path:

```text
skynet_send_prompt
  → control service (GUI thread)
  → ChatRuntimeFeature command / new helper around _route_submission
  → existing user-message append + submission worker
  → existing session events + render/save/list refresh
  → live card streams in any bound views
  → GenerationController finishes the turn
  → waiters receive terminal/attention state
```

Open implementation questions:

- Whether the control service should invoke existing view-oriented methods
  (`send_prompt_for_chat`) unchanged or add a dedicated runtime-level command
  API that avoids view payload assumptions.
- How to retain the canonical user-equivalent behavior without clearing or
  replacing the main composer/draft.
- How to avoid duplicate user-message rendering or double-publishing session
  events when adding orchestration metadata.

### Chat creation and model resolution

Creating a chat should reuse the same record shape and invariants as
`ConversationRepository` and normal new-chat submission:

- stable chat ID,
- title handling consistent with existing first-prompt auto-title behavior,
- model/connection fields explicitly set on the chat,
- project root set on the chat,
- recents/timestamp behavior consistent with user chats.

The model string from the prompt must be resolved against configured Skynet
connections. The resolution rules (ambiguaity, preference between OpenCode API
and OpenCode Local profiles, whether arbitrary models/connections are allowed)
are open.

### Cancellation and lifecycle

- Stopping the orchestrator should interrupt any in-progress Skynet tool call
  (including a waiting `wait_for_chat`).
- The effect on already-running child chats is an open problem.
- Closing the app/shutting down pools should not leave control requests or
  wait watchers dangling.
- Deleting a chat while an orchestrator waits or references it should produce a
  clear structured error and clean up watches.

## Provider-specific considerations

### APIWorker-based providers

`APIWorker._chat_with_tools` already runs a bounded tool-call loop. Injecting
Skynet tool definitions and a handler callback there is the shortest path for
orchestration on OpenAI-compatible, Ollama, or OpenCode API connections.

Constraints:

- Providers/tools layers cannot import `skynet.chat` or `skynet.app`; handler
  injection must happen from the composition root or chat layer.
- Tool definitions should be included only for chats/turns with orchestrator
  capability, subject to the unresolved activation/policy decision.
- Results must count against existing tool-call/round/output limits so an
  orchestrator cannot loop unboundedly or blow the model context.

### OpenCode Local

Existing behavior:

- `OpenCodeAgentWorker` creates/attaches to OpenCode V2 sessions and translates
  server events into Skynet events.
- Project tools and OpenCode-native subagents are handled server-side and
  surfaced in Skynet.
- Skynet does not currently inject its own tools into that loop.

Consequences:

1. **Delegated chats running OpenCode models** do not need special control
   machinery: the orchestrator creates/prompts a normal Skynet chat using the
   OpenCode Local connection profile. Skynet's existing worker owns the
   OpenCode interaction end to end.
2. **An OpenCode Local orchestrator** needs a Skynet-managed bridge so the
   model can call Skynet control tools. The candidate direction is the shared
   MCP tool contract exposed through a Skynet-owned stdio MCP bridge/local IPC
   connection configured into that OpenCode session. Other options (a Skynet
   plugin/tool shim, provider-native tool injection, or restricting
   orchestration to providers where Skynet runs the tool loop until the bridge
   exists) remain open. The bridge must be owned/managed by Skynet and must
   route tool calls back into the control service, not expose direct provider
   control to the model.
3. If the orchestrator wants a child task done, it must create a Skynet chat,
   not an OpenCode-native child session, so the work is visible in Recent chats
   and Skynet views. OpenCode-native subagents may still occur *inside* a
   child Skynet chat and remain rendered by Skynet's existing subagent UI.

### MCP and external orchestrators (including Antigravity)

- The shared registry can be exposed through MCP so any MCP-capable
  orchestrator (OpenCode Local, Antigravity, other agent clients) can call the
  same Skynet operations.
- For an external client, Skynet remains the executor: an MCP tool call creates
  or prompts chats through Skynet's own control service and UI/runtime. This
  preserves the "everything through Skynet" invariant even if the orchestrator
  model lives outside Skynet.
- Antigravity currently documents MCP client support, headless CLI, a Python
  SDK, and its own multi-agent orchestration features (subagents, workflows,
  swarms, session remote control). Its own multi-agent features are internal to
  Antigravity, and no documented public API was found for an Antigravity agent
  to create a new conversation in the Antigravity UI and submit prompts into it
  as user-typed turns. Treat product capabilities as moving and verify before
  designing a dependency on any specific Antigravity surface.
- The schema/result contract, local-only authentication, and tool descriptions
  are the same regardless of which MCP client initiates the call. The exact
  transport (stdio bridge, loopback HTTP/SSE/streamable HTTP, local IPC, or
  other) is open.

## UI reflection

Using canonical runtime paths gives most of this behavior automatically:

- **Recent chats:** created/prompted chats enter recents/ordering/status through
  the normal recents model and render callbacks.
- **Transcripts:** prompts and responses are canonical messages; first-prompt
  auto-title behavior applies unless overridden.
- **Live streaming:** existing session events and live cards update any bound
  Main or Mirror view.
- **Mirror:** Mirror windows subscribe to `ChatSessionRegistry`; no separate
  mirroring implementation is needed for data flow. Opening a Mirror for a chat
  from the orchestrator/UI is a possible convenience, not required for sync.
- **Notifications/unread/attention:** existing completion, unread, approval, and
  form-status paths should continue to work.
- **Orchestrator transcript:** tool events can render with existing tool cards.
  Richer action cards (links to open/mirror the target chat, concise child
  status) are a possible enhancement.
- **Attribution:** whether child chats carry a visible or hidden
  `orchestrated_by` marker is open. Internally, lineage metadata is useful for
  policy, cleanup, and debugging.

## Policy, safety, and limits

Candidate controls to include in the design:

- Enable Skynet control tools only for authorized orchestrator chats/turns
  (exact activation mechanism open).
- Keep the orchestrator's own tool policy separate from child chat project-tool
  policy; do not accidentally give orchestrator chats unrestricted shell access
  as part of enabling orchestration.
- Preserve user approval boundaries for child chats. In particular, decide
  whether and under what conditions an orchestrator can see or answer approvals
  (unresolved; default candidate is that it only reports blocked state).
- Treat child transcripts/tool output as untrusted task data when fed back into
  the orchestrator; prevent prompt injection from changing policy or granting
  extra capability.
- Bound tool output length, transcript excerpts, and returned file diffs.
- Apply concurrency, recursion-depth, turn-count, timeout, and cost/usage
  limits (specific levels open).
- Log orchestration commands and outcomes into existing diagnostic/logging
  mechanisms with secrets redacted.

## Persistence and recovery

Potential chat metadata:

- `orchestrated_by` / parent orchestrator chat ID,
- origin marker (`orchestrator` vs `user`),
- optional orchestration run/turn identifier or task label,
- optional linkage for cleanup/status.

Questions to address:

- Where metadata is stored and whether config normalization preserves it.
- Whether lineage belongs in chat records, history storage, or a separate
  index.
- How orchestration resumes after app restart: waits/tool calls are interrupted,
  but the orchestrator may recover through `list_chats` / `get_chat`.
- Cleanup rules when an orchestrator or child chat is deleted/archived.

## Error handling and edge cases

Commands should return clear structured errors for:

- unknown/deleted chat or unavailable connection/model,
- target chat currently busy or waiting (when relevant),
- permission/policy denial,
- invalid arguments or unsupported delivery mode,
- orchestrator cancellation/timeout while waiting,
- child chat stopped/failed/disconnected,
- child chat awaiting approval or form input,
- deleted/modified chat while waiting,
- shutdown while a tool call is in flight.

Concurrency scenarios needing explicit behavior:

- user opens and interacts with a child chat while the orchestrator waits,
- user queues a prompt behind or ahead of an orchestrated prompt,
- orchestrator submits to a busy child chat,
- two orchestrator turns/tools act on the same chat,
- child completion races with stop/delete,
- worker cancellation while a GUI command is queued.

## Testing strategy

1. **Pure/unit tests**
   - tool schema validation and error formatting,
   - shared registry consistency: native tool definitions and MCP tool
     definitions are generated from the same contract and match,
   - self-description checks: every tool/parameter has descriptions, strict
     schema bounds/enums where applicable, and actionable error hints,
   - capability/model discovery output contains no secrets,
   - model/connection resolution rules once decided,
   - bounded transcript/diff formatting,
   - policy/budget checks.

2. **Runtime integration tests (headless Qt)**
   - control service creates a chat and sends a prompt through a fake worker,
   - user message and live turn are visible in canonical chat state,
   - terminal wait wakes with correct outcome and cleans up,
   - stop cancels/wakes correctly,
   - concurrent prompts/queues preserve ordering and state,
   - recents/list render callbacks fire exactly as expected.

3. **UI smoke tests**
   - start with an orchestrator chat, invoke a scripted tool call that creates
     and prompts a chat,
   - assert the new chat appears in Recent chats,
   - open it and verify transcript/live state,
   - open a Mirror on it and verify session sync,
   - assert the user's active chat and composer draft were not disturbed.

4. **Provider/tool bridge tests**
   - `APIWorker` tool loop calls injected Skynet tools and reports tool events,
   - tool calls are rejected when orchestrator capability is not enabled,
   - MCP adapter exposes the same tool names/schemas/results as the native
     adapter and rejects malformed calls,
   - tool-call authentication is scoped to the owning orchestrator session and
     cannot be spoofed through model arguments,
   - if OpenCode Local bridge is added, test its authentication, session
     scoping, cancellation, and failure behavior without real network calls
     where possible.

5. **Source-independent model contract tests**
   - a scripted tool-only orchestrator with no access to Skynet source can
     discover models/projects/chats, start/prompt a chat, wait, inspect bounded
     results, and recover from structured errors using only tool
     descriptions/results,
   - oversized outputs are truncated with clear flags,
   - waiting returns attention states instead of looping indefinitely.

6. **Regression checks**
   - existing project tools and their approval behavior are unchanged,
   - existing chat submission/queue/mirror behavior remains unchanged for user
     actions,
   - layering checks (`lint-imports`) and type checks cover new modules.

## Phased delivery proposal

### Phase 0 — Decisions spike

- Resolve or explicitly prototype the open problems that block the first
  slice: tool activation, thread-dispatch shape, create/send result identity,
  wait semantics, discovery/help shape, MCP transport/bridge mechanism, and
  OpenCode Local orchestrator scope.
- Draft the shared tool registry contract (schemas, descriptions, result/error
  envelopes, workflow guidance) and state/outcome vocabulary.
- Identify exact existing methods to reuse vs. additively extend.

### Phase 1 — Shared tool contract + in-app control core + APIWorker path

- Add the shared Skynet tool registry and GUI-thread control service with:
  discovery/capabilities, `list_chats`, `get_chat`, `start_chat` /
  `create_chat`, `send_prompt`, `wait_for_chat`, `stop_chat`, and help guidance
  as decided.
- Add injectable extra-tool support to the tool loop/runtime without layering
  violations, generating native tool declarations from the registry.
- Wire into `SkynetWindow`/feature factories.
- Add tests proving seamless recents/transcript/session behavior with fakes and
  contract tests for source-independent tool use.

### Phase 2 — MCP adapter + OpenCode Local bridge

- Add the MCP adapter over the same registry/control service.
- Implement the Skynet-managed local bridge/MCP configuration exposing Skynet
  control tools to an OpenCode Local orchestrator session (transport and exact
  mechanism per open decision).
- Ensure no direct OpenCode/provider control is available to the model.
- Add MCP contract, authentication, scoping, and cancellation tests.

### Phase 3 — Safety, UX, and robustness

- Apply chosen policy controls, approval reporting, budgets, concurrency,
  cancellation, and ownership rules.
- Add lineage/persistence metadata and restart recovery behavior.
- Improve orchestrator tool-card UI and optional watch/Mirror affordances.
- Expand edge-case and long-running-loop tests.

## Open problems

These are deliberately unresolved. Each affects implementation and should be
decided explicitly before or during Phase 0.

1. **How are orchestrator tools enabled?**
   Options: always present in every chat; opt-in setting in Agent tool policy;
   dedicated Orchestrator chat type/preset; automatic only from a starter
   prompt. Trade-offs involve convenience, discoverability, and prompt-injection
   exposure.

2. **Which providers can host the orchestrator first?**
   APIWorker-managed loops are straightforward; OpenCode Local requires a
   Skynet-managed bridge. Whether an OpenCode Local orchestrator is required in
   the first release, or only OpenCode models as delegated child chats, is
   undecided.

3. **What is the MCP/bridge transport and OpenCode Local tool-bridge mechanism?**
   Candidate direction is one shared tool registry exposed through native tool
   generation and an MCP adapter, but the exact transport (Skynet-owned stdio
   MCP bridge, local IPC, authenticated loopback MCP, provider-native
   configuration, a Skynet plugin/tool shim, or another approach) remains open.
   Details of authentication, lifecycle, per-session scoping, timeouts, and how
   Skynet configures the OpenCode session remain open.

4. **Exact activation/authorization of control tools.**
   Should all chats have read-only Skynet tools? Can any user chat become an
   orchestrator mid-conversation? Are tools scoped to a turn, a chat, or an
   agent configuration? How is the orchestrator identity injected by Skynet's
   adapter rather than trusted from model arguments?

5. **Approval autonomy for delegated chats.**
   Can the orchestrator approve/deny child tool calls, answer forms, or grant
   allowlist rules? Candidates range from never (report blocked state to user)
   to an explicit autonomous mode with audit/limits. No default is finalized.

6. **Stop/cancel propagation policy.**
   When the orchestrator is stopped/stalls/deleted, should its child turns be
   cancelled, left running, or configurable per child? How are nested
   orchestration relationships tracked and cleaned up?

7. **Parallelism and budgets.**
   Should the orchestrator usually drive sequential child turns or can it run
   many concurrently? What concurrency cap, depth cap, wait timeout, round
   limit, and usage/token budget apply? How is usage attributed/reported?

8. **User/orchestrator contention on the same chat.**
   If the user and orchestrator both send to a child chat, what are the
   queue/steer priorities? Does a user submission cancel or pause orchestration
   ownership? How should waits react to user stops/edits?

9. **Command granularity, discovery, and return values.**
   Should `create_chat` and `send_prompt` remain separate, offer a combined
   `start_chat`, or both? What discovery commands are exposed
   (`get_capabilities` vs separate `list_models`/list commands, optional
   `help` tool/MCP instructions)? What exact bounded representation of
   transcripts/tool results/file changes should `get_chat` and `wait_for_chat`
   return to the model? How much context summarization belongs in Skynet versus
   the orchestrator?

10. **Model/connection resolution rules.**
    Given a model string like `opencode-go/deepseek-v4.1-flash`, how should
    Skynet choose among multiple connections/providers? Are arbitrary
    connections/models allowed to be selected by the orchestrator, or only
    configured/allowlisted ones? How are mismatches surfaced?

11. **Bare chat creation and Recent chats behavior.**
    Should an empty orchestrator-created chat appear in Recent chats before any
    prompt, or only after a prompt like typical user chats? Should it have a
    title before its first prompt?

12. **Visual attribution and watching.**
    Should child chats be completely indistinguishable from user chats, carry a
    subtle "orchestrated by" badge, or support filtering/grouping? Should
    orchestrator actions or the user be able to auto-open Mirror windows or a
    dedicated monitor view?

13. **Lineage persistence and restart behavior.**
    Where should parent/orchestrator metadata live so it survives normalization
    and reloads? What happens to orchestration loops and child status after a
    restart? Are runs resumable or only observable?

14. **Orchestrator tool policy scope.**
    Should the orchestrator itself have only Skynet control tools, or also
    project tools/shell? What prevents using project tools as a workaround for
    direct provider interaction or other side channels?

15. **Safety limits and prompt-injection handling.**
    What boundaries prevent a child transcript or web/tool result from
    instructing the orchestrator to escalate permissions, change policy, or
    exfiltrate data? Which redaction/filtering guarantees apply to returned
    child content?

16. **External/automation exposure and MCP scope.**
    Is the control service strictly internal to the running app and Skynet's
    own tool bridges, or should it also accept MCP calls from external agents
    (for example an Antigravity agent)? Any external interface needs its own
    pairing/auth/scope decision, transport choice, lifecycle rules, and
    capability limits. Related: how stable/versioned should the published tool
    contract be, and should an external orchestrator be allowed to do
    everything an in-app one can?

## Proposed file map

The final names may change with the open decisions.

```text
skynet/
  tools/
    orchestrator_contract.py    # shared tool registry: schemas, descriptions,
                                # validation, result/error envelopes (proposed)
  chat/
    orchestrator/
      __init__.py
      control.py                 # GUI-thread command service (proposed)
      commands.py                # command/result models, policy checks
      waits.py                   # turn/attention wait coordinator
      native_adapter.py          # registry → provider tool declarations
      mcp_adapter.py             # registry → MCP tools/resources/instructions
      local_bridge.py            # authenticated local IPC / stdio MCP bridge
      opencode_bridge.py         # OpenCode Local configuration/integration
  providers/
    worker.py                    # injectable non-project tool provider hook
    opencode/...                 # bridge integration points (if needed)
  app/
    window.py / feature_factories.py  # composition, dispatcher/MCP wiring
  storage/...                    # lineage metadata persistence (if needed)
  ui/...                         # tool action cards/watch UI (if needed)
tests/
  test_orchestrator_contract.py
  test_orchestrator_control.py
  test_orchestrator_ui_reflection.py
  test_orchestrator_mcp.py
  test_orchestrator_opencode_bridge.py
```

## Example flow

1. User opens a chat, enables/has orchestrator capability, and sends the
   orchestrator prompt.
2. If needed, the orchestrator calls discovery tools (`skynet_get_capabilities`
   / `skynet_list_models`) to learn the available Skynet connection/model and
   project choices without seeing Skynet source or config.
3. The orchestrator calls `skynet_start_chat` (or `create_chat` +
   `send_prompt`) with the project root and a Skynet connection/model resolving
   to `opencode-go/deepseek-v4.1-flash`.
4. Control service creates a normal chat record; Recents/list surfaces reflect
   it according to the chosen visibility rule.
5. Skynet's normal submission path appends the user message, starts the provider
   turn, streams the response, updates status/recents/session events, and
   persists.
6. Orchestrator calls `skynet_wait_for_chat`. On the GUI thread, the control
   service watches the canonical turn/request state and wakes the tool call
   when the turn finishes, fails, is stopped, times out, or needs user input.
7. The orchestrator receives a bounded result with structured status/hint data,
   decides whether to iterate with another prompt/chat, and continues until the
   specification is met or the user intervenes.
8. At any time, the user can open the child chat from Recents, watch it live
   (including in Mirror), interact with it, stop it, or answer approvals.

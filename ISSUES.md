# Project Issues Tracker

Tracked issues from the project audit, organized by severity so we can fix and verify them systematically.

---

## High Severity (Security, Data Corruption & Data Loss)

- [x] **H1 — Markdown local file read bypass (security / GUI hang)**
  - **Location:** `skynet/ui/shared/widgets/markdown.py:567-574`
  - **Details:** `MarkdownView.loadResource()` only blocks `file` and `qrc` schemes. Schemeless paths in model output (e.g. `![x](/etc/passwd)` or `![x](/dev/zero)`) have `url.scheme() == ""` and fall through to `super().loadResource()`, reading arbitrary local files via `QFile` or hanging the GUI thread on special files/FIFOs.
  - **Fix:** Return `None` for any scheme other than `MATH_SCHEME`.

- [x] **H2 — `PagedMessages` + append-only saves permanently duplicate messages**
  - **Location:** `skynet/storage/paged_messages.py:90-111, 256-264`; `skynet/storage/conversations.py:141-154, 443-471, 510-514`
  - **Details:** `PagedMessages.append()` buffers new messages in `_appended` without advancing `_base_total`. When an append-only save persists those rows to SQLite, `ack_appends()` clears dirty tracking without clearing `_appended` or updating `_base_total`. The next `PagedMessages.all()` loads the already-saved messages from SQLite and appends `_appended` again, duplicating them in memory and permanently on the next full save.
  - **Fix:** Advance `_base_total` and clear/trim `_appended` (or record acknowledged append counts) when `ack_appends()` completes.

- [x] **H3 — `PagedMessages._load_page()` and `before()` shift message ordinals when `_appended` is non-empty**
  - **Location:** `skynet/storage/paged_messages.py:70-88, 129-139`
  - **Details:** Page boundaries and `_store_page()` start offsets use `self._total` (`_base_total + len(_appended)`) instead of `self._base_total`, shifting disk-loaded messages forward in `_window` so indexing returns the wrong message.
  - **Fix:** Compute disk page boundaries and `_store_page()` offsets against `self._base_total`.

- [x] **H4 — `_append_conversation()` writes stale (or wiped) chat metadata**
  - **Location:** `skynet/storage/history_writes.py:131-161, 180-197`; `skynet/storage/history_store.py:198`
  - **Details:** `_append_conversation()` loads `row["metadata"]`, updates only `usage_messages`, and writes it back without merging updated chat fields (`updated`, `last_user_submission`, `title`, `model`, `favorite`, `archived`, `project_root`, `opencode_session_id`, etc.). `HistoryStore.load_all()` reconstructs chats from `row["metadata"]`, so updates are lost on restart—and a `NULL`/malformed `row["metadata"]` gets overwritten with only `{"usage_messages": [...]}`. Also, lines 183–190 use `or _text(row[...])`, preventing string fields from being cleared, and lines 163–164 omit chat-level fields from `chat_search_fields()`.
  - **Fix:** Merge current chat metadata fields into `metadata_column`, allow explicit clearing of string fields, and include chat-level metadata in `chat_search_fields()`.

- [x] **H5 — Silent data loss on append fallback / serialization failure in `HistoryStore.sync()`**
  - **Location:** `skynet/storage/history_store.py:478-484, 557-575`; `skynet/storage/store.py:266-271`
  - **Details:** If `_fallback_chat()` or `_prepare_conversation()` raises `(StorageError, TypeError, ValueError)`, the exception is swallowed and the chat is omitted from `full_writes`, yet `sync()` returns normally and `SkynetStore.save()` calls `after_save()` (`_ack()`), clearing dirty state for the unpersisted chat. Also, `record_chat_revisions()` commits revision rows even when `_prepare_conversation()` skips the chat.
  - **Fix:** Track failed chat IDs so `_ack()` never clears dirty/append state for unpersisted chats (or propagate the failure), and record revisions only for chats that prepare successfully.

- [x] **H6 — `_PooledHTTPResponse._finished()` closes `Connection: close` responses after the first chunk/line**
  - **Location:** `skynet/providers/transport.py:384-396, 415-433, 459-470`
  - **Details:** `_finished()` returns `True` whenever `self._response.will_close` is `True`. `read(amt)`, `readline()`, and `__next__()` all call `_release()` whenever `_finished()` is `True`, immediately closing the response and socket after the first line/chunk. Breaks streaming/multi-chunk `Connection: close` responses in `speech/http.py` and `speech/batch.py`.
  - **Fix:** Do not treat `will_close` as "body finished" in `_finished()`; `will_close` only means the connection cannot be reused once EOF is actually reached.

- [x] **H7 — `SaveCoordinator.shutdown()` permanently disables saving if join times out and close is aborted**
  - **Location:** `skynet/app/save_coordinator.py:112-119`; `skynet/app/window.py:459-542`
  - **Details:** `shutdown()` sets `_closing = True` and wakes the writer thread to close `store` and exit. If `_thread.join()` times out and `SkynetWindow.closeEvent()` aborts closing (`event.ignore()`), `_closing` remains `True` and all future `submit()` calls silently no-op. Also, `window.py` tears down mirrors, notifications, and workers *before* `save()`/`shutdown_saves()`, leaving the app half-closed on save failure, and reads `worker.turn_messages` if `pool.wait(500)` times out.
  - **Fix:** Flush and confirm save before irreversible teardown, and only set `_closing = True` / close `store` once close is committed.

- [x] **H8 — Unsynchronized cross-thread reads of live `chat` and `TurnStore` in `FileViewerFeature`**
  - **Location:** `skynet/ui/file_viewer/feature.py:572-578, 629-640`; `skynet/chat/file_snapshot.py:215-230`; `skynet/ui/workspace/feature.py:342-344`
  - **Details:** `_start_load` runs `build_file_snapshot` on `QThreadPool`, reading live mutable `chat["messages"]`, `tool_events`, and iterating `TurnStore.requests.items()` without synchronization while the GUI thread concurrently mutates them during streaming.
  - **Fix:** Snapshot the required immutable chat/turn data on the GUI thread before dispatching the background read job.

- [x] **H9 — Silent plaintext fallback when `keyring` fails & redaction gaps**
  - **Location:** `skynet/storage/store.py:296-306, 419-426`; `skynet/platform/redaction.py:43-77`; `skynet/platform/logging.py:138-190`; `skynet/ui/inspector/report.py:38-43`
  - **Details:**
    - When `keyring` is installed but `set_password()` raises, `SkynetStore` silently writes `api_key` in plaintext to `config.json` without warning (contradicting `SECURITY.md:31-33`).
    - `provider_error_detail()` and Inspect report exports do not pass known connection `secrets` to `redact_text()`.
    - `redact_text()` misses prefixed JSON keys (`"x-api-key"`, `"access_token"`, `"refresh_token"`, `"client_secret"`, `"private_key"`, `"authorization"`), non-Bearer/Basic `Authorization` schemes, and quoted values containing spaces.
    - `install_excepthook()` redacts logs written to `skynet.log`, then delegates to Python's default hooks, printing unredacted tracebacks to `stderr`.
  - **Fix:** Log/surface a clear warning on keyring fallback (or make fallback explicit), broaden `redact_text()` patterns and pass known `secrets` into `provider_error_detail()` and Inspect reports, and print redacted tracebacks to `stderr` in excepthooks.

- [x] **H10 — Settings import silently accepts security-critical tool policies and `allow_insecure_http`**
  - **Location:** `skynet/settings/transfer.py:38-45, 72-97`; `skynet/settings/schema.py:484-495`
  - **Details:** `agent_tool_policy` (`require_approval`, `scoped_edits`, `commands`, `file_changes`) and `approval_allowlist` are imported as ordinary `PREFERENCE` settings, and imported connection profiles preserve `allow_insecure_http: true`. On export, `ollama_server_environment` and `last_error` are not stripped/redacted.
  - **Fix:** Exclude security-sensitive execution policies and `allow_insecure_http` from automatic import (or require explicit confirmation), and redact/strip `ollama_server_environment` and `last_error` on export.

---

## Medium Severity (Reliability, Concurrency & Resource Leaks)

- [x] **M1 — Release CI workflow fails with HTTP 409 on duplicate `distributions` artifact**
  - **Location:** `.github/workflows/release.yml:11-12, 47-50`; `.github/workflows/ci.yml:96-99`
  - **Details:** `release.yml` calls `ci.yml` (whose `package` job uploads artifact `distributions`) and runs its own `build` job uploading another artifact named `distributions` via `actions/upload-artifact@v4`.
  - **Fix:** Use distinct artifact names (e.g. `ci-distributions` vs `release-distributions`) or reuse the single build artifact.

- [x] **M2 — `MirrorWindow` leaks every closed window and its widget tree**
  - **Location:** `skynet/ui/chat/mirror_window.py:59, 78, 372-388`; `skynet/ui/chat/mirror_controller.py:59-60, 112-120`
  - **Details:** Parented to `SkynetWindow` with `WA_DeleteOnClose=False` and never calls `deleteLater()` on close; every closed mirror stays alive as a hidden child until process exit.
  - **Fix:** Call `self.deleteLater()` (or enable `WA_DeleteOnClose`) when a mirror window closes and is removed from `MirrorController._windows`.

- [x] **M3 — System/env HTTP proxies bypassed in pooled HTTP and live WebSocket transports**
  - **Location:** `skynet/providers/transport.py:515-517`; `skynet/providers/speech/live_base.py:78-80`
  - **Details:** `pooled_open_safely` ignores env/OS proxies when `proxy_url == ""`, and `_websocket_connect` passes `proxy=None` (which disables proxy discovery in `websockets`) instead of `proxy=True`.
  - **Fix:** Check `urllib.request.getproxies()` in `pooled_open_safely` and pass `proxy = request.proxy_url or True` in `_websocket_connect`.

- [x] **M4 — SSRF redirect peer-check dropped on subsequent same-origin hop & DNS rebinding TOCTOU**
  - **Location:** `skynet/providers/transport.py:79-99, 124-135`
  - **Details:** `SafeRedirectHandler.redirect_request` only sets `_skynet_forbid_private_peer = True` when `old_origin != new_origin`, losing the flag on subsequent same-origin redirects. Also, `_verify_redirect_peer` resolves DNS separately from `http.client` connect.
  - **Fix:** Preserve `forbid_private` across all subsequent hops (matching `_redirect_request_pooled`), and validate the connected peer IP or pin the resolved IP.

- [x] **M5 — `_AbortableConnection` cancellation race before socket creation**
  - **Location:** `skynet/providers/transport.py:207-223, 234-237`
  - **Details:** `abort()` is a no-op if called before `connect()` assigns `self.sock`, allowing a cancelled request to proceed and block until timeout.
  - **Fix:** Track an `_aborted` flag under a lock and check it before/after `connect()` and `request()`.

- [x] **M6 — Unbounded line/event buffering in `iter_sse` and `iter_ndjson`**
  - **Location:** `skynet/providers/transport.py:681-717`
  - **Details:** `for raw_line in response:` has no line-length cap and `iter_sse` has no cap on accumulated `data_lines`, risking OOM on malformed/hostile streams.
  - **Fix:** Use bounded `readline(max_bytes)` and enforce a maximum event buffer size.

- [x] **M7 — `completion_usage()` silently drops `cost_usd`**
  - **Location:** `skynet/providers/session.py:238-255`
  - **Details:** `mapping` maps `"cost": "cost_usd"` but omits `"cost_usd": "cost_usd"`, dropping cost metrics emitted by `OpenAIUsageAdapter` and `OpenCodeUsageAdapter`.
  - **Fix:** Add `"cost_usd": "cost_usd"` to `mapping`.

- [x] **M8 — `CompletionSession._on_timeout()` emits `timed_out` before clearing `_worker`**
  - **Location:** `skynet/providers/session.py:193-199`
  - **Details:** `self.timed_out.emit(...)` runs before `self._finish(...)`, so slots see `session.running == True` and `session.result is None`, causing immediate retries to raise `CompletionBusy`.
  - **Fix:** Call `self._finish("timeout", ...)` before emitting `self.timed_out` (or emit inside `_finish`).

- [x] **M9 — `reconcile_session_messages` indexing bug on filtered `local_messages`**
  - **Location:** `skynet/providers/opencode/session_merge.py:379-383, 421, 433-471, 343, 502`
  - **Details:** `local` stores `(original_index, message)` for dict elements, then subsequent code indexes `local[original_index]` as a list position, causing `IndexError` or wrong-message merge if any non-dict element exists.
  - **Fix:** Index via a dict keyed by original index or re-enumerate the filtered list consistently.

- [x] **M10 — `OpenCodeAgentWorker` cancellation & concurrency bugs**
  - **Location:** `skynet/providers/opencode/agent_worker.py:454-461, 520-542, 574-585, 702-706`
  - **Details:** `cancel()` spawns `cancel_form` requests and immediately calls `client.cancel()`, aborting them; `_pending_inbox_ids` is mutated across threads without a lock; `_send_permission_reply` doesn't catch `InterruptedError`; `_stream_thread` is not stopped/joined in `finally`.
  - **Fix:** Cancel forms before aborting the client (or exempt them), guard `_pending_inbox_ids` with a lock, handle `InterruptedError` in permission reply threads, and stop/join `_stream_thread` in `finally`.

- [x] **M11 — `SubagentFollowWorker` drops prelude events and mislabels cancelled children as `'unavailable'`**
  - **Location:** `skynet/providers/opencode/subagent.py:70-97`
  - **Details:** Never drains `self._prelude` buffered by `_start_stream()`, and unconditionally marks non-terminal children `'unavailable'` in `finally` even when cleanly cancelled via `_stop_event`.
  - **Fix:** Drain `self._prelude` before reading `self._queue`, and skip overwriting status to `'unavailable'` when cleanly stopped.

- [x] **M12 — Live speech cancellation & OpenAI Realtime setup timeout**
  - **Location:** `skynet/providers/speech/live_base.py:130-146, 217-218`; `skynet/providers/speech/live_openai.py:381-405`
  - **Details:** `LiveSpeechWorkerBase.cancel()` never closes `self._connection` to unblock `connect()`/`send()`. `OpenAILiveSpeechWorker` has no setup deadline for `session.updated`, allowing unbounded `pending_audio` growth.
  - **Fix:** Close `self._connection` in `cancel()`, and add a setup deadline in `_openai_session_loop` matching `GoogleLiveSpeechWorker`.

- [x] **M13 — Lock-free read race on `_append_changes` / `_full_changes` in `ConversationRepository`**
  - **Location:** `skynet/storage/conversations.py:141-171, 412-415, 443-471`
  - **Details:** `build_save_snapshot()` reads `_append_changes` and `_full_changes` outside `self._lock` while the writer thread mutates them inside `ack_saved()` / `ack_appends()`.
  - **Fix:** Snapshot `_append_changes` and `_full_changes` under `self._lock`.

- [x] **M14 — Premature commit during v5 schema migration & unchunked `IN (...)` in `prune_chat_revisions()`**
  - **Location:** `skynet/storage/history_schema.py:47-86, 203`; `skynet/storage/revisions.py:312-319`
  - **Details:** `_migrate_messages()` calls `connection.commit()` every 8 rows, breaking `ensure_schema()`'s outer `BEGIN IMMEDIATE` transaction. `prune_chat_revisions()` builds an unchunked `IN (?, ...)` list that can exceed `SQLITE_MAX_VARIABLE_NUMBER`.
  - **Fix:** Keep the migration atomic (or manage per-batch transactions cleanly without an outer `BEGIN IMMEDIATE`), and chunk `prune_chat_revisions()` parameters (e.g. 500 per batch).

- [x] **M15 — `PagedMessages.unload()` breaks transcript cache eviction and can drop unpersisted mutations**
  - **Location:** `skynet/storage/paged_messages.py:50-52, 141-149`
  - **Details:** `has_window` stays `True` when `_appended` is non-empty, causing `release_inactive_transcripts()` to spin on the same chat; unloading a materialized instance with unpersisted in-place mutations discards them.
  - **Fix:** Do not count unacknowledged `_appended` as evictable window state (or skip unloading when dirty/unacknowledged).

- [x] **M16 — `_search_with_ripgrep()` 64 KiB cap & uncaught `TimeoutExpired` in `run_command()`**
  - **Location:** `skynet/tools/runtime.py:224, 236-241, 834, 878-890`
  - **Details:** `_search_with_ripgrep()` uses the default 64 KiB `MAX_OUTPUT_BYTES` for verbose `rg --json` output, causing premature truncation or 0 matches on minified lines >64 KiB. `run_command()` calls `process.wait(timeout=2)` outside `except subprocess.TimeoutExpired`, losing captured output if the child resists termination.
  - **Fix:** Pass an appropriate raw JSON buffer limit / stream-parse `rg --json`, and catch `subprocess.TimeoutExpired` around `process.wait(timeout=2)`.

- [x] **M17 — Reverse unified patch application misplaces restored lines for zero-context deletion hunks**
  - **Location:** `skynet/chat/file_revisions.py:440-448`
  - **Details:** `_apply_hunks(..., reverse=True)` computes `start = max(0, hunk.new_start - 1)` even when `hunk.new_count == 0`, inserting restored lines one line too early.
  - **Fix:** Use `hunk.new_start` when `hunk.new_count == 0` (mirroring the forward branch for `old_count == 0`).

- [x] **M18 — UI lifecycle, cancellation & stale-state bugs**
  - **Location:** `skynet/ui/product/reads.py:29-39`; `skynet/chat/generation.py:244-275`; `skynet/ui/chat/queue_panel.py:587, 593`; `skynet/ui/inspector/graph.py:361, 620`; `skynet/ui/inspector/graph_drawer.py:859, 864`; `skynet/ui/inspector/shell.py:566, 608, 680`; `skynet/ui/shell/chrome.py:235`
  - **Details:**
    - `ReadJob.run()` emits `ready` even if `self.cancelled` became `True` while `operation()` ran.
    - `_compact_opencode_session` / `_on_opencode_compaction_phase` update `compact_button` and `compact_status` without checking `state["chat_id"] == host.active_chat_id`.
    - Unscoped `QTimer.singleShot` callbacks risk `RuntimeError` when target Qt widgets are deleted before the timer fires.
  - **Fix:** Check `not self.cancelled` before emitting `ready`, guard compaction UI updates on active chat ID, and bind `QTimer.singleShot` to receiver `QObject`s or guard against deleted objects.

---

## Low Severity, Edge Cases & Packaging

- [x] **L1 — Five registered `PREFERENCE` settings omitted from `normalize_config()` + unenforced `MAX_PROMPT_LIBRARY`**
  - **Location:** `skynet/settings/config_settings.py:68-88, 171-306`; `skynet/settings/composer_glow.py:47-58`; `skynet/settings/config_constants.py:26`
  - **Details:** `presentation_style`, `motion_level`, `chat_output_motion`, `composer_typing_glow`, and `composer_glow_style` (including its `"radiation" -> "halo"` migration) are not normalized in `_cfg_settings()`; `MAX_PROMPT_LIBRARY` is never enforced in `_cfg_prompt_library()`.

- [x] **L2 — `pyproject.toml` placeholder URLs & `pytest` `pythonpath`**
  - **Location:** `pyproject.toml:32-38, 81-91`
  - **Details:** `[project.urls]` still has `https://github.com/your-org/skynet` placeholders. `[tool.pytest.ini_options]` does not set `pythonpath = ["."]`, so bare `pytest` can run against a stale site-packages install instead of the checkout.

- [x] **L3 — `install.sh` portability fixes**
  - **Location:** `install.sh:91, 204-207, 310-323`
  - **Details:** Hardcodes `scheme="posix_user"` (breaking `--user` on macOS framework Python; should use `sysconfig.get_preferred_scheme("user")`) and omits `--break-system-packages` in `uninstall_skynet()`.

- [x] **L4 — Streaming worker null/non-dict JSON handling & uncancellable OpenCode model fetch**
  - **Location:** `skynet/providers/worker.py:381-389, 579-580, 624-631`
  - **Details:** `_stream_ollama` crashes if `"message"` is `null`; `_stream_openai_compatible` crashes on non-dict JSON/choice payloads; `_fetch_models` for `OpenCode Local` does not wire `OpenCodeClient` to `cancel()`.

- [x] **L5 — `PagedMessages` / unloaded `LazyMessages` serialize as `[]` under `json.dumps()`** *(documented constraint)*
  - **Location:** `skynet/storage/paged_messages.py:16-28`; `skynet/storage/lazy_messages.py:8-25`
  - **Details:** Retained as `list` subclasses intentionally for `isinstance(messages, list)` compatibility; callers must materialize via `.all()` / `list(messages)` before calling `json.dumps()` directly.

- [x] **L6 — Ollama tool-call decoding & compaction metadata edge cases**
  - **Location:** `skynet/domain/protocol.py:22-39, 59-63`; `skynet/domain/chat_compaction.py:100-108, 134-153`
  - **Details:** `json.loads(fn['arguments'])` accepts non-dict JSON (`"null"`, `"[]"`, `"42"`); `assistant_message()` raises `AttributeError` on malformed `tool_calls`. `apply_message_limits()` overwrites `original_output_chars` when both output and trace budgets are active.

- [x] **L7 — `ProfileLock.acquire()` pre-lock write & error conflation, log file permission TOCTOU, and `_LOCAL_MODELS_LOCK` contention**
  - **Location:** `skynet/storage/paths.py:156-178`; `skynet/platform/logging.py:58-67`; `skynet/providers/speech/local_models.py:231, 713-782`
  - **Details:** `ProfileLock.acquire()` writes `b"\n"` before locking and wraps all `OSError`s as `ProfileInUseError`; `_PrivateRotatingFileHandler._open()` chmods after `super()._open()`; `_LOCAL_MODELS_LOCK` is held across multi-GB Whisper downloads.

- [x] **L8 — Word-level diff highlight CSS bleeds onto unchanged token segments**
  - **Location:** `skynet/ui/shared/widgets/diff_widgets.py:195-217`
  - **Details:** `css` is mutated inside the `while cursor < end:` loop so unchanged trailing segments of the same Pygments token inherit the highlight background.

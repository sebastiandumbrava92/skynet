# File Viewer Upgrade Plan

**Status:** Phases 0–3 complete. Phase 4 delivered its diff-workflow and
navigation subset and is closed; no further Phase 4 work is planned.
**Continuation:** none. This plan is closed. The “Implementation status” section
is the delivered scope; the phase work-item lists below are retained as design
history and are not planned work.
**Scope:** Read-only File Viewer (`skynet/ui/file_viewer`)  
**Theme:** make the viewer feel instant, stay current, and open more kinds of files
without weakening its read-only, project-aware safety model.

---

## 1. Objective

Turn File Viewer from a feature that works well on small, freshly edited files
into one that is reliable for real projects: large files, long revision
histories, files changed outside the agent, and files opened without a live
conversation.

The upgrade is organized around three high-value outcomes:

1. **Instant interaction** — no UI-thread stalls when opening, switching
   revisions, comparing, searching, or refreshing.
2. **Continuity and trust** — the viewer keeps the reader's place across
   reloads, surfaces on-disk drift for every file, and notices external edits.
3. **Reach** — files can be opened without a live chat, large files explain
   themselves, and non-UTF-8 content has a deliberate path instead of a dead end.

## 2. Principles

- Stay read-only. This upgrade does not add editing.
- Put pure logic in a lower layer; keep Qt only in `skynet/ui`.
- Preserve the existing safety model: project confinement, recorded-external
  access, private file modes, and conservative revision reconstruction.
- Every phase ships independently and leaves the app releasable.
- Measure before and after; add a performance guardrail with the first
  performance change.

## 3. Non-goals for this cycle

- Editing, saving, or formatting files.
- Image, PDF, or binary preview (a hex viewer may follow later).
- Project-wide search or a symbol index.
- Cross-chat file timelines or cross-repository comparisons.
- Encryption of revision blobs at rest.
- A full editor (folding, indent guides, bracket matching, multi-cursor).

## 4. Success metrics

| Metric | Target |
| --- | --- |
| First paint for a 1 MiB file | < 100 ms; content loads off the UI thread |
| Restoring 20 saved tabs | Linear, one render per tab (no global re-render per open) |
| Revision switch with cached text | < 50 ms |
| File/Changes mode toggle | < 50 ms, no re-lex of unchanged text |
| Live refresh on a 100-revision file | < 100 ms |
| External disk edit reflected | within ~1 s with a debounced watcher |
| Drift detection for files > 256 KiB | Always reported, even when exact snapshots are unavailable |
| Reload / reopen closed tab | Restores mode, revision, scroll, find, and comparison; no focus steal |
| Viewer test coverage | New coverage gate for `skynet.ui.file_viewer` |
| Viewer typing | `skynet/ui/file_viewer` included in `mypy` |

### Implementation status — Phase 0–1 complete

Complete:

- Qt-free `FileSnapshot` / `build_file_snapshot` / `prepare_file_target` in
  `skynet/chat/file_snapshot.py`.
- `run_read` wired through `create_file_viewer`; tabs show a loading state and
  fill from the background read pool, with superseded loads discarded and
  failures confined to the tab.
- Removing the global re-render on open; theme application is now a no-op when
  the theme has not changed.
- File/Changes switching is page-only; comparison and more-context changes
  refresh the diff without rebuilding the file document.
- Revision navigation caches resolved text, changed-line markers, and patch
  focus lines, so revisiting a revision does not reverse patches again.
- A debounced `QFileSystemWatcher` refreshes tabs after external file or
  directory changes.
- Revision capture records SHA-256 hashes for snapshots that exceed the text
  storage limit, so drift detection works for large edited files.
- A file changed after the last recorded revision gains a synthetic
  **Unrecorded changes** row with a diff against the recorded state.
- Each tab stores its own chat identity, so refresh, reveal, and reopen no
  longer depend on one path-to-chat map.
- **Reload** refreshes an open tab in place and keeps its mode, revision,
  find query, comparison, and scroll position without raising the window.
- Reopening a closed tab restores its mode, find query, and scroll position.
- Context menus, tab state, revision-rail rendering, and find behaviour now
  live in dedicated modules instead of the tab coordinator.
- The tab exposes a public API for mode, change count, revision/change
  navigation, find, focus, and current event/revision identity; the window no
  longer reaches into those fields directly.
- External edits that leave the revision set unchanged re-render the active
  view without rebuilding the revision rail; append-only revision growth keeps
  the existing rows and inserts only the new ones.
- Toolbar, find bar, diff bar, and body construction now live in
  `tab_bars.py`; the tab coordinator is down to roughly 1,100 lines.
- Performance guardrails, viewer `mypy` inclusion, and viewer coverage in CI.

Phase 0 and Phase 1 are complete. Phase 3 has started: absolute paths open
without a live chat, stale chat ids fall back to standalone viewing, relative
paths require an explicit project root, non-UTF-8 files use UTF-16/CP1252
fallback with the detected encoding shown in the status line, and files over
4 MiB ask whether to open the first part, open externally, or cancel.

**Settings → Chat → File Viewer** now controls tab restoration, default line
wrapping, default font size, the recent-file limit, and the loaded-content
memory budget. Over budget, the least-recently-used tab releases its content
and reloads when selected.

Phase 3 is complete. Phase 4 delivered the diff-workflow and navigation subset
and is closed: the Changes pane supports **Ignore whitespace**, **All context**,
**Copy/Save patch**, and in-Changes search; **Ctrl+wheel** zooms;
**Ctrl+PageUp/PageDown** and **Ctrl+Tab** switch tabs; tab icons mark
unavailable, drifted, and truncated files; and a header tabs menu covers
overflowing tab strips. No further Phase 4 work is planned.

---

## 5. Phase 0 — Seams and guardrails

**Outcome:** a safe refactor with no behaviour change, plus the test and typing
seams needed for the later phases.  
**Effort:** M

### Work items

1. **Introduce a snapshot value object and pure builder.**
   - Add `FileSnapshot` and `build_file_snapshot(...)` in a new Qt-free
     `skynet/chat/file_snapshot.py`.
   - Move path resolution, drift computation, history assembly, and current-text
     loading out of `FileViewerFeature._load`.
   - Keep `FileViewerFeature` as the Qt orchestration layer.
2. **Split `tab.py` along existing seams.**
   - `tab.py` becomes the coordinator.
   - Extract `revision_rail.py`, `find_bar.py`, `diff_bar.py`,
     `context_menus.py`, and `tab_state.py` (state codec).
   - Extract `text_view.py` concerns only if a second consumer appears.
3. **Define a public `FileViewerTab` API.**
   - Replace `window.py` and `feature.py` access to `tab._mode`,
     `tab._navigate`, `tab._find`, `tab._current_event_id()`, and
     `window._restore_maximized` with public methods.
4. **Add the async seam.**
   - Pass `run_read=window.product_feature.run_read` through
     `create_file_viewer`, mirroring `InspectorFeature`.
   - No behaviour change yet; the first load can still run synchronously.
5. **Add guardrails.**
   - Add `tests/test_file_viewer_perf.py` with a large-file smoke test.
   - Add `--cov=skynet.ui.file_viewer` to CI with a conservative floor.
   - Add `skynet/ui/file_viewer` to `mypy` files, one module at a time if
     needed.
   - Split `tests/test_file_viewer.py` by area.

### Acceptance

- Existing File Viewer tests pass unchanged (behaviour-preserving).
- `tab.py` is substantially smaller and the new modules are focused.
- `mypy` and the new coverage gate pass.
- No UI-thread timing assertions yet; the harness exists.

### Tests

- Characterization tests for open, navigate, search, compare, reload, and
  restore, moved to the new test modules.
- A smoke performance test that opens a 1 MiB file without asserting a budget
  yet.

---

## 6. Phase 1 — Instant interaction

**Outcome:** opening, navigating, and refreshing no longer block or re-render
work that has not changed. This is the highest-value phase.  
**Effort:** M–L  
**Depends on:** Phase 0

### Work items

1. **Load snapshots asynchronously.**
   - `open_file` creates the tab shell immediately with a loading state, then
     calls `run_read` for the snapshot.
   - Coalesce by `(chat_id, resolved_path, revision_key)` and discard stale
     results with a request token.
   - Use `ReadJob.cancel()` when the tab closes or a newer request supersedes
     the old one.
   - On failure, show the existing per-tab error state, not a global toast.
2. **Stop re-rendering every tab on open.**
   - Remove the `window.apply_theme()` call from `feature.open_file`; apply
     theme only to the new tab.
   - Make `FileViewerWindow.apply_theme` a no-op when the theme generation has
     not changed.
   - Fix the O(n²) session restore: each restored tab renders once.
3. **Make mode and comparison changes cheap.**
   - `set_mode` only switches the `QStackedWidget` page.
   - `compare_changed` re-renders the diff, not the full file document.
   - `set_highlight` and theme changes do not rebuild the text document.
4. **Cache resolved revisions and syntax tokens.**
   - `RevisionRenderCache` keyed by revision key, resolved text hash, and
     theme generation.
   - Reuse the cache across selection, mode switch, compare, and theme apply.
   - Invalidate only the refreshed revision and its dependants.
5. **Avoid redundant search scans.**
   - Re-run `_collect_matches` only when the document, query, or options change.
   - Reuse existing matches on mode switch and theme apply.
   - Build search `ExtraSelection`s once per match set.
6. **Memoize diff rendering.**
   - Cache `_diff_html` / `_split_html` by `(patch hash, path, word_level,
     side_by_side, line_links, theme generation)`.
   - Compute change offsets once per `set_diff` instead of scanning the
     document on every next/previous change.
7. **Refresh incrementally.**
   - When history only appends, add the new rail row and update the active
     rendering instead of clearing and rebuilding the list.
   - Preserve reader state through live agent updates (already partly done in
     `refresh_content`; extend it to the rail).

### Acceptance

- 1 MiB file first paint < 100 ms; content arrives off the UI thread.
- Mode toggle and compare change do not re-lex the file.
- Restoring 20 tabs is linear.
- Live refresh does not move the reader or rebuild unrelated rows.
- Performance tests enforce the budgets.

### Tests

- Async load completion, cancellation, and stale-result discard.
- Theme change and mode switch preserve scroll/cursor/find/compare.
- Cache invalidation on refresh.
- Incremental rail append.
- Perf budgets for open, switch, compare, and refresh.

---

## 7. Phase 2 — Continuity and trust

**Outcome:** the viewer notices external changes, reports drift reliably, and
keeps the reader exactly where they were across reload and reopen.  
**Effort:** M  
**Depends on:** Phase 1

### Work items

1. **Watch open files.**
   - Add one `QFileSystemWatcher` per window (or a small `FileWatchSet`).
   - Watch each open file and its parent directory; debounce 250 ms.
   - On change: refresh only that tab via the in-place refresh path.
   - Handle replace, rename, delete, and permission loss explicitly.
2. **Fix drift detection for all files.**
   - Do not depend on `after_sha` being present; large snapshots currently omit
     it.
   - Compare content hash when available, otherwise size + mtime, and expose
     “verified” versus “unverified” drift in the UI.
   - Keep the existing conservative revision semantics.
3. **Add an “Unrecorded changes” revision.**
   - When disk differs from the latest exact/stored state, add a synthetic
     revision comparing the last recorded state with disk.
   - Label it clearly and make it the default focus when the user opens a file
     with unrecorded changes.
4. **Preserve state on reload and reopen.**
   - `reload` refreshes in place and must not call `raise_()` /
     `activateWindow()`.
   - Store full `save_state()` plus the original tab index in `_closed_tabs`;
     reopening restores mode, revision, scroll, find, compare, and position.
5. **Scope chat identity correctly.**
   - Store the chat id on each tab instead of one global
     `_viewer_chat_ids` directory.
   - Prune entries on tab close and when a chat disappears.

### Acceptance

- External edit appears within ~1 s.
- Drift is reported for files above 256 KiB.
- Reload preserves comparison and scroll and does not steal focus.
- Reopening a closed tab restores the reader state.
- No stale chat mapping after tabs close.

### Tests

- Watcher change, replace, rename, delete, and debounce coalescing.
- Drift with and without exact snapshots, including large files.
- Unrecorded-changes revision content and ordering.
- Reload/reopen state round-trip and focus behaviour.
- Chat-id pruning.

---

## 8. Phase 3 — Reach: standalone opening and large files

**Outcome:** the viewer works as a general read-only file viewer, and hard file
limits become explicit choices instead of silent cutoffs.  
**Effort:** M–L  
**Depends on:** Phase 2

### Work items

1. **Make chat optional.**
   - Allow `open_file` with an explicit absolute path, a remembered project
     root, or no root at all.
   - Remove the silent `Path.cwd()` fallback in `_root_for_chat`; require an
     explicit project root or mark the file “outside project”.
   - Recent entries and saved tabs open even when their chat was deleted, with
     a clear badge instead of a hard refusal.
2. **Explain large files before loading.**
   - Probe size and type first; for files over the view limit offer
     “Open first 4 MiB”, “Open externally”, or cancel.
   - Make the limit configurable in settings.
   - Keep truncated reads from ending inside a multi-byte sequence.
3. **Add deliberate encoding handling.**
   - Try UTF-8, then UTF-8 BOM, then UTF-16 BOMs, then a locale/fallback
     decoding for display, and show which encoding was used.
   - Keep binary rejection, but make it an explicit state with an “Open
     externally” action.
4. **Bound tab memory.**
   - Track approximate content size per tab.
   - Keep tabs and state, but unload the largest/least-recently-used document
     bodies above a budget, reloading on activation.
5. **Expose viewer settings.**
   - Default mode, font family, recent limit, maximum view size, syntax
     highlighting on/off, and “reopen previous tabs” on launch.
   - Add a “Reset File Viewer state” action to data maintenance.

### Acceptance

- A file opens from a recent entry after its chat is deleted.
- No path is silently interpreted relative to `cwd`.
- A >4 MiB file shows an explicit choice and does not hang.
- A non-UTF-8 text file displays with its detected encoding or a clear action.
- Tab memory stays bounded with many large files.

### Tests

- Standalone open with no chat, stale chat, and explicit root.
- Size probe, truncation, and external-open choice.
- Encoding detection matrix and binary rejection.
- Memory-budget eviction and reload.
- Settings validation, persistence, and reset.

---

## 9. Phase 4 — Diff workflow and navigation (delivered, closed)

**Outcome:** the daily diff-review loop and tab navigation catch up with the
new foundation.  
**Status:** delivered and closed; no further Phase 4 work is planned.  
**Depends on:** Phases 1–3

### Delivered

1. **Diff workflow**
   - Ignore-whitespace filtering.
   - Search inside Changes.
   - Copy patch and save patch.
   - “All context” in addition to 3/10 lines.
2. **Navigation**
   - Ctrl+wheel zoom.
   - Ctrl+Tab and Ctrl+PageUp/PageDown tab switching.
   - Per-tab status icons for errors, drift, and truncation.
   - Header tabs menu for overflowing tab strips.

### Acceptance

- Diff review can ignore whitespace and search within Changes.
- Tabs and zoom are keyboard-operable.
- Long tab strips remain reachable through the tabs menu.

---

## 10. Sequencing and first slice

| Phase | Outcome | Effort | Depends on |
| --- | --- | --- | --- |
| 0 | Seams, split, guardrails | M | — |
| 1 | Instant open/switch/refresh | M–L | 0 |
| 2 | Watcher, drift, state preservation | M | 1 |
| 3 | Standalone open and large files | M–L | 2 |
| 4 | Diff workflow and navigation (delivered) | M | 1–3 |

**Recommended first PR:** Phase 0 plus Phase 1 items 1–3:

- `FileSnapshot` + `build_file_snapshot` in `skynet/chat/file_snapshot.py`.
- `run_read` wired into `FileViewerFeature`.
- Async open with a tab-local loading state.
- Remove the per-open `window.apply_theme()` and make mode switch page-only.
- The perf harness and the first two budgets (first paint, mode toggle).

That slice delivers the user-visible “instant” win while creating the structure
the remaining phases need.

## 11. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Async races or stale content | Request tokens, per-tab cancellation, path+revision keys |
| Watcher storms and duplicate refreshes | Debounce, watch only open files, coalesce by path |
| Memory growth from caches and watchers | Bounded LRU caches, byte budgets, cleanup on tab close |
| Behaviour regressions during the split | Characterization tests first; no functional changes in Phase 0 |
| Type/coverage gates block unrelated work | Add them module-by-module with conservative floors |
| Scope creep into an editor | Keep the non-goals list and gate new features on the three outcomes |
| Large-file promises outrun the implementation | Probe before load, show explicit choices, test on real files |

## 12. Definition of done

The upgrade is complete when a reader can open a large file without a stall,
switch revisions and comparisons without re-rendering unchanged content, see
external edits and unrecorded changes promptly, reload without losing their
place, and open a file without a live chat — with the viewer covered by
performance, state, watcher, and encoding tests.

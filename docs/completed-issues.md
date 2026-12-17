# Completed Review Items

Archive of fixes from the project-review backlog in [`../ISSUES.md`](../ISSUES.md).
These entries are kept for rationale and regression-test references; the live
backlog no longer includes completed work.

_Archived from the working tree on 2026-12-15._

---

## Bugs & Inconsistencies (original §1)

- **Speech: "No intelligible speech was detected" popup while using Whisper**
  - A silent or partial live local Whisper chunk surfaced an error toast immediately after starting to speak, even though the final transcription succeeded. Empty/non-meaningful local results now emit an empty transcript instead of an error, and transient live failures stay silent while a final pass can still succeed.
  - *(Fixed 2026-12-15: verified in `skynet/providers/speech.py` (`_decode_local`), `skynet/ui/chat/speech.py` (`_failed` transient-live handling), and `tests/test_speech_provider.py::test_local_whisper_silence_is_not_reported_as_an_error`, `tests/test_speech_ui.py::test_transient_live_failure_does_not_toast_while_recording`; the obsolete error text is no longer present in the codebase.)*
- **Selectable local Ollama correction model in Settings → Speech**
  - The optional Ollama cleanup/correction model, its **Cleanup model** selector, and the `speech_correction_model` preference were intentionally removed. Local Whisper transcripts now use deterministic cleanup only.
  - *(Resolved 2026-12-15 by feature removal; verified in `skynet/settings/config_settings.py` (retired preference), `skynet/ui/settings/speech_page.py`, `CHANGELOG.md`, and `tests/test_speech_domain.py`.)*
- **Settings → Speech → Test microphone level bar appeared broken**
  - The microphone test now uses the same `SignalBars` live signal meter as the composer, keeps listening until **Stop test** is clicked, and receives both level and spectrum updates from `MicrophoneTester`.
  - *(Fixed 2026-12-15: verified in `skynet/ui/settings/speech_page.py`, `skynet/ui/shared/audio_capture.py`, `skynet/ui/shared/widgets/signal_bars.py`, and `tests/test_signal_bars.py::test_speech_settings_mic_test_uses_the_same_signal_bars`.)*
- **Inspector Shell follow started at the top**
  - `ShellView._restore_scroll` applied its initial bottom scroll before the transcript had a real layout range. `Follow` stayed checked, but the viewport remained on the oldest command (especially when the Shell tab had been hidden). `ShellView` now re-anchors to the newest command on `rangeChanged` while follow is active, without moving the view when the user has unfollowed. *(Fixed 2026-12-13: added `_scroll_range_changed` and regression coverage in `tests/test_shell_view.py`.)*
- **Transcript expansion state leaked across turns**
  - `event_expansion` stored row keys per chat, so expanding `work:0` in one turn made every other turn's `work:0` row appear expanded—including a new `Working` row immediately after sending a prompt.
  - *(Fixed 2026-12-11: added turn/message-scoped expansion keys in `skynet/ui/chat/expansion.py`, persisted the assistant message's `request_id` so a live turn keeps its expansion state when finalized, and added regression coverage in `tests/test_transcript_display.py`.)*
- **`inspector_tab` persistence drops `"Graph"`**
  - `skynet/ui/inspector/window.py` defines `TABS = ("Activity", "Graph", "Subagents", "Trace", "Request", "Context", "Files")`, whereas `skynet/settings/config_settings.py` omits `"Graph"` from its allowlist and silently resets `inspector_tab` to `"Activity"` on config normalization. *(Fixed: added `"Graph"` to `config_settings.py` and added regression test in `tests/test_settings_config.py`.)*
- **Asymmetric `_opencode_compactions` property in `RuntimeState`**
  - `skynet/ui/chat/runtime_state.py` reads `self._window.opencode_compactions` in the getter but writes `self._window._opencode_compactions` in the setter, and `skynet/chat/generation.py` mutates `host._opencode_compactions` directly instead of using the public `host.opencode_compactions` property. *(Fixed: made `RuntimeState._opencode_compactions` symmetric on `_window._opencode_compactions`, initialized `_opencode_compactions` on `SkynetWindow`, updated `generation.py` to use `host.opencode_compactions`, and added a test in `tests/test_feature_state_view.py`.)*
- **Inconsistent Ollama provider check in `APIWorker._chat_with_tools`**
  - `skynet/providers/worker.py` checks `self.profile['provider'] == 'Ollama'` in `_chat_with_tools`, whereas `_stream_chat` uses `is_ollama_provider(self.profile)`. *(Fixed: updated `_chat_with_tools` to use `is_ollama_provider(self.profile)`.)*
- **Implicit `urllib.parse` import in `skynet/providers/worker.py`**
  - `APIWorker._open` calls `urllib.parse.urlsplit(...)` without importing `urllib.parse` explicitly (relying on transitive import via `urllib.request`). *(Fixed: added `import urllib.parse`.)*
- **Release trusted-publisher environment mismatch in docs vs CI**
  - `docs/distribution.md` instructs configuring PyPI trusted publishing for a `release` environment, while `.github/workflows/release.yml` uses `environment: name: pypi`. *(Fixed: updated `docs/distribution.md` to reference the `pypi` environment.)*
- **Question forms could become permanently disabled with no feedback**
  - `FormCard._submit()` disabled Submit/Dismiss before the product layer silently returned when the request, form, or worker was gone, or when `worker.reply_form()` raised synchronously. A stale `_submitting` flag also survived renders and left the form unusable, with no visible error, timeout, or diagnostic entry.
  - *(Fixed: form actions now re-enable the card and explain why the answer was not sent, stale `_submitting` is cleared when its worker is gone, and `FormCard` shows a `Submitting…` state with a bounded 35s recovery timeout. Added regression tests in `tests/test_form_card.py` and `tests/test_product_forms.py`.)*
- **Child OpenCode events raised `NameError` after the agent-event split**
  - `skynet/providers/opencode/agent_subagents.py` called `inbox_synthetic_payload()` and `shell_terminal_state()` without importing them from `common.py`, so child `session.inbox.enqueued` and `session.shell.ended` events aborted the subagent follower and marked its children unavailable.
  - *(Fixed 2026-12-10: restored both imports and added `tests/test_opencode_child_events.py` covering child shell completion, non-synthetic inbox events, and synthetic shell inbox completion.)*

---

## Architecture & Coupling (original §2)

- **Incomplete `host` / `State` adapter migration** *(Partially addressed; remaining callback/constructor refactoring tracked separately)*
  - Features receive a mix of explicit keyword callbacks, `Host*` action adapters (`skynet/ui/ports/host_actions.py`), and `State` proxies (`RuntimeState`, `WindowStateAliases` in `skynet/ui/shared/state_view.py`).
  - *(Fixed: eliminated direct `host._*` private mutations across `skynet/chat/` (`stream.py`, `submission.py`, `finalization.py`, `subagent.py`) and `skynet/ui/ports/host_adapters.py`, exposed `dirty_stream_ids` and `stream_render_timer` on `WindowStateAliases`, and moved runtime state field initialization (`_product_ready`, `_read_jobs`, `_diagnostics`, `subagent_follows`, `subagent_followers`, `_stream_rate_timer`, `_inbox_cancel_workers`, `_written_files_model`) into `SkynetWindow._init_runtime`.)*
- **Private feature method bypass in `feature_factories.py`**
  - `skynet/app/feature_factories.py` passes `window.product_feature.inspector._inspector_activity_changed()` instead of calling the public `window.product_feature.inspector_activity_changed()`. *(Fixed in `skynet/app/feature_factories.py` and `skynet/ui/ports/host_adapters.py`.)*
- **Duplicated HTTP/SSE/error-detail handling in provider clients**
  - `OpenCodeClient._events` (`skynet/providers/opencode/client.py`) reimplements SSE parsing instead of reusing `iter_sse` from `skynet/providers/transport.py`. *(Fixed: `OpenCodeClient._events` now uses `iter_sse`.)*
  - `OpenCodeClient.request` and `_events` re-parse JSON on the already-extracted string returned by `provider_error_detail(exc)` (`skynet/platform/redaction.py`). *(Fixed: consolidated into `OpenCodeClient._raise_service_error`.)*
  - `APIWorker._response_error_detail` (`skynet/providers/worker.py`) duplicates `provider_error_detail` without applying `redact_text` locally. *(Fixed: removed `_response_error_detail` and reused `provider_error_detail` with string `error` support.)*

---

## Security & Process Lifecycle Hardening (original §5)

- **Permissive initial file mode on atomic tool edits**
  - `ToolRuntime._apply_change` (`skynet/tools/runtime.py`) opened temporary replacement files with `0o666` before narrowing permissions with `os.chmod` to match the existing file's mode. *(Fixed: the temporary file is now opened with `0o600`; existing files still regain their original mode and new files stay owner-only. Added regression tests in `tests/test_revision_capture.py`.)*

---

## Packaging, Dependencies & Performance (original §6)

- **Generated artifacts present in the working tree**
  - `build/` and `.coverage` were present in the project root. *(Fixed: removed. `skynet_agent_console.egg-info/` is intentionally left in place because an editable install may still reference it; all three are already covered by `.gitignore`.)*

---

## UI, Theming & Accessibility (original §7)

- **Graph node hover falls back to black on light themes**
  - `graphcore` paints hovered cards with the `node_bg_hover` token (`graphcore/ui/canvas.py`), but `skynet/ui/inspector/graph_theme.py` did not map that key. `skynet_theme.color()` then fell back to the dark default palette and finally `#000000`, so light-theme cards went black on hover and their dark text became unreadable. *(Fixed: mapped `node_bg_hover` to `surface_raised` and added a regression test covering every theme in `tests/test_inspector_graph.py`.)*
- **Graph theme changes leave cached card renderings stale**
  - `GraphView.apply_theme` (`skynet/ui/inspector/graph.py`) only cleared the stylesheet and called `viewport().update()`, while `NodeItem` uses `DeviceCoordinateCache`. If a theme changed while the Inspector was hidden, the Graph tab could keep rendering cards with the previous theme's colors until the next rebuild. *(Fixed: call `canvas.refresh_theme()` to invalidate card and grid caches; added a regression test.)*
- **Graph category and kind colors ignore light/dark mode**
  - `_CATEGORY_COLORS` and `_KIND_COLORS` in `skynet/ui/inspector/graph_theme.py` are fixed pastels. On light canvases their contrast is roughly 1.2–2.0:1 (`sequence` `#9fb6c9` is 1.76:1 on Fog, 1.56:1 on Ash, 1.18:1 on Sandstone), and edge opacity further weakens them. Category colors are also used as edge-label text, so relationship labels become hard to read. *(Fixed: per-mode kind, tool, and category palettes now carry WCAG contrast on every theme; regression test covers all palettes.)*
- **Node accents bypass the theme in the model layer**
  - `skynet/graph/build.py` and `skynet/ui/inspector/graph_presenter.py` store fixed accent hexes (`TOOL_ACCENTS`, prompt/assistant/agent/diff fallbacks). They are painted as tile text, the left accent stripe, footer dots, and node pulses, with only ~1.2–2.4:1 contrast against light node backgrounds. These colors should be resolved through `GraphTheme` at paint time (or removed from the model) so they can follow the active palette. *(Fixed: the builder no longer stores accents; presenter cards and node pulses resolve colours through `GraphTheme`.)*
- **Card fill can match the canvas on light themes**
  - `GraphTheme` maps `node_bg` to `surface_alt`. In Fog (and nearly in Red Team Paper / Blue Team Paper) `surface_alt` equals or nearly equals `canvas`, leaving cards separated from the background only by a one-pixel border. Mapping cards to `surface` (one elevation step from `canvas`) would give a consistent fill contrast in both modes. *(Fixed: `node_bg` now maps to `surface`; hover remains `surface_raised`.)*
- **Silent token fallback hides future graph theme gaps**
  - `GraphTheme.color()` delegates unmapped keys to `skynet_theme.color()`, which silently falls back to Graphite (a dark palette) and then `#000000`. Any new graphcore token can therefore become a hard-coded dark color in light themes instead of failing visibly in tests. The canvas token contract should be explicit and tested for every palette. *(Fixed: unknown tokens fall back to the active theme's `text_muted`; regression test covers the light-theme fallback.)*

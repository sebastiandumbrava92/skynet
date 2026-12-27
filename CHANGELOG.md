# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Keep computer awake while agents are running** is now enabled by
  default under **Settings → General → Window behavior**. While an agent has
  runnable work—active turns, background subagents, or compaction—Skynet holds
  an OS sleep inhibitor (systemd-logind on Linux, `caffeinate` on macOS, and a
  Windows execution-state request where supported) so closing the laptop lid
  no longer suspends local work. Turns waiting only for tool approval or form
  answers release the lock, the status bar and tray tooltip show when the lock
  is held, and quitting or closing releases it immediately. The setting can be
  disabled, and the UI notes that the screen may still lock or turn off and
  battery drain increases.
- The sidebar **Skynet** brain mark now runs a token-rate-driven **Pulse
  Chorus** animation. The chat layer aggregates output tokens per second from
  every live conversation and feeds one rate to the mark. Nine hubs placed on
  the brain's actual fold pixels fire in rotating chords; each firing launches
  a neural activation cascade that travels along the fold network's branches
  and cross-links with a moving excitation band and softly decaying afterglow,
  clipped to real glyph pixels so transparent fold gaps stay clear, with small
  junction flashes and a crisp four-point star at its centre. Thinking gaps and
  tool pauses keep a slow single-hub heartbeat, while token flow raises the
  tempo and chord size from one hub up to four overlapping hubs. The glyph
  keeps its natural ambient accent without dimming or changing color on light
  or dark palettes; cascades, stars, glints, and rings use the theme's paired
  external `accent_text` contrast ink instead. Activity uses multi-timescale
  averaging: a 0.45s fast EMA follows bursts, a 1.8s medium EMA averages
  chunk cadence, and a 1.4s/10s adaptive reference tracks recent pace;
  adaptive load is blended with an absolute saturation curve, while streamed
  chunk sizes are averaged through an exponential kernel. Slow and fast models
  both span the scale, peak burst and dense-stream activation intensity reaches
  2.5 times the original ceiling, and inactive token-rate events decay more
  slowly than they ramp up so pauses settle back to the active baseline
  gradually. The large **New chat** mark shares the same Pulse Chorus
  animation. Finishing the last active turn queues cascades from every hub
  plus a centre cascade, with an expanding ring, radial sparks, and a
  silhouette echo; failures keep a brief flicker with glyph shake and glitch
  slices. Clicking activates a springy pulse with a cascade and star at the
  pointer, and tooltip and accessibility text report Idle, Active, Done, or
  Error. A dynamic radial fisheye warp driven by smoothed token-rate
  acceleration (tokens/second²) adds barrel distortion while speeding up and
  pincushion distortion while slowing down, easing back to neutral at constant
  speed or rest; the warp is centered on the viewport, clamped and overscaled
  during contraction so no blank edges appear, and applies to both the sidebar
  and New chat marks. The 24px sidebar mark uses a pixel-aware gain so the
  warp remains visible at icon scale.
  The sidebar logo and the large **New chat** mark keep the theme accent for
  the glyph itself, while animated waves, stars, glints, and rings use the
  paired `accent_text` ink for contrast on every palette. Effects stay within the mark
  bounds, and motion follows **Settings → Animations** (including reduced
  subtle transients and static fallback when motion is off).
- **Timeline tightened to four three-second stages:** the large **New
  chat** hover animation now evolves QDL for 3s, GDL for 3s, and QGDL for 3s
  (with the seven internal Energy tiers compressed into each three-second
  effect), and holds the slideshow on the brain glyph until all three lensing
  effects complete at 9s. The brain → accretion disk slideshow then runs as
  Stage 4 from 9-12s while the full lensing stack remains active. Pointer
  motion accelerates the active stage clock up to 1.35×, subtle motion mode
  scales the stage durations proportionally, and leaving still reverses over a
  fixed duration independent of hover time.
- The **New chat** hover animation continues after its final stage into the
  40-frame **Infinity Brain** loop (Seal Top → Dual Orbit CCW → Seal Top →
  Dual Orbit CW → Seal Top). After sealing the top once, the hovered loop
  wraps seamlessly forward from the final Seal Top frame back to the
  post-Seal-Top disk with the finale lensing active; leaving rapidly reverses
  the loop from its current frame back into the unsealed open-top disk and then
  rewinds the twelve-second stage timeline back to the brain, resuming cleanly
  if the pointer re-enters mid-rewind. The loop frames are crossfaded with the
  same liquid alpha blend and cached glow/bloom masks as the brain-to-disk
  morph.
- The **New chat** hover lensing animation now crossfades the brain-to-singularity
  slideshow instead of snapping between frames, renders the warped glyph at up
  to 768px with a 96×96 curvature map, fades in stronger theme-derived spectral
  dispersion with lensing energy, and blends photon-ring highlights onto
  existing lensed pixels (rotating interference arcs during QGDL). Gravitational
  lensing is now a second-order wave effect: multiple lensing pockets condense
  on wave-acceleration crests inside an elliptical glyph envelope, track crests
  with spring inertia plus probability-current drift, and shear along the local
  acceleration gradient instead of following the pointer. Pockets have varied
  sizes, birth and stage flashes, and partial shear-aligned elliptical photon
  arcs. QDL stages add crisp wavefront light crests and four-point orbital
  injection glints; QGDL sharpens coherence boundaries, fades and fragments
  pocket arcs into the interference bands, and finishes on a quantum finale:
  counter-rotating lobe warp, standing-wave brightness/contrast fringes,
  three breathing superposition ghost echoes (including a wider
  counter-rotating outer echo), rotating interference corona arcs, slow
  breathing/swirl pose, and denser flash- and hold-triggered quantum sparks.
  The bloom receives a scaled pass of the same pocket, wavefront, and finale
  lighting so it brightens locally. QGDL blur/smear composites only the active
  glyph bbox, the spectral dispersion map is resized once per layer instead of
  once per band, the Schrödinger smoke solve steps at 20 Hz, ring highlights
  accumulate into one composited weight pass, and the soft bloom snaps to the
  nearest slideshow frame to avoid per-tick glow-mask rebuilds.
  Slideshow frames 1-19
  are lightly Chaikin-smoothed, and a hover exit margin prevents flicker when
  grazing the glyph edge. Leaving reverses every active lensing stage over a
  fixed duration independent of hover time, with the active clock clamped at
  the completed timeline. Later hover stages scale back gradient-heavy wave
  terms to keep the coordinate map elastic instead of letting the Jacobian
  stabilizer stiffen it; lens pockets drift more freely with the probability
  current, QGDL coherence bands flow with the live wave field, and the finale
  twist, fringes, ghost echoes, and breathing pose respond to the wave state
  and pointer motion. A second strain-relief curve eases the remaining map
  terms through QGDL so the Jacobian stabilizer stays near full response in the
  final stage, while smooth low-frequency flux waves keep the final ring
  undulating fluidly. QGDL decoherence is now driven by a two-component
  incompressible Schrödinger flow (Schrödinger's Smoke): split-step FFT
  evolution and a phase-rotation pressure projection maintain a divergence-free
  velocity with spin vorticity, pointer/stage vortex kicks keep the smoke
  rolling, and a subtle projected-velocity warp deforms the glyph along the
  same flow field. A passively advected ink/smoke scalar seeded from vorticity
  and injected by pointer/stage kicks forms wispy coherence structures;
  QGDL blur also applies a flow-aligned directional smear along the fluid
  velocity, and the glyph warp is stronger inside blurred regions. The
  persistent near-pointer wave pulse was softened considerably: faint
  outer-only crests, a map-pulse ease-in after leaving the pointer core, a
  faded QDL ripple core, and fluid driver kicks orbiting farther from the
  cursor. QGDL wave blur uses a downsampled fast path that preserves its look
  at lower frame cost.

### Fixed

- Clicking or dragging the client-side title bar no longer leaves Qt's left
  mouse button stuck down after the compositor takes over the pointer grab,
  and side snapping now commits on the release that reaches the screen edge.
  The title bar sends the EWMH `_NET_WM_MOVERESIZE` move request itself on the
  press so Qt cannot emit `_NET_WM_MOVERESIZE_CANCEL` on release, which made
  Cinnamon/Muffin drop the tile preview until the next click. Once the
  physical button is released, the title bar delivers a synthetic release to
  restore Qt's input state, so hover and click interaction with the **New
  chat** brain animation (and the rest of the window content) works
  immediately without clicking inside the window first.

### Changed

- The logo is now permanently the **brain**; the old change-brand-icon picker
  and alternate mark set were removed. Existing profiles with a saved
  `brand_icon` preference load as the brain mark.
- **Recent Chats** now uses a dedicated chat-bubble-with-clock glyph, and
  **History** uses an archive glyph, so neither is confused with status clocks,
  reload controls, or truncated-file indicators.

## [1.0.0] - 2026-12-17

### Added

- **Settings → Chat → Transcript output** can now **Truncate long prompts**,
  folding prompts longer than 8 lines or 600 characters into a readable
  preview with a **Show all N lines** control. Expanding keeps **Show less** at
  the top of the prompt so very large prompts remain easy to collapse; copy,
  export, search, and the saved chat always use the complete prompt.
- **Settings → Chat → Transcript output** can now **Hide turn summary**,
  collapsing each completed turn's activity and usage summary under one
  expandable **Turn summary** row. It is on by default; expanding the row
  reveals the same summary card, and **Details** still lists changed files and
  commands.
- **Settings → Chat → Transcript output** can now **Collapse work** into a
  live `Working` row that becomes `Worked for …` when answer text begins, or
  **Summarize actions** into an evolving one-liner such as
  `Explored files, ran commands, edited files`. Both modes keep the full trace
  one click away, compose with the existing hiding toggles, exclude approval
  wait from work durations, and leave the inspector, export, copy, and search
  on the full trace. `Include thinking` folds reasoning into summaries, and
  older saved turns without approval timing simply omit the duration.
- **Prompts** cards now offer **Send now** and **Use in new chat** in their
  overflow menu, and the library header can restore starter prompts that were
  deleted.
- **Settings → Chat → Composer** can keep the model and project selectors in
  the toolbar above the conversation or move them into the message card. The
  in-composer layout is the default; the toolbar layout remains available as
  **Above transcript**. The in-composer layout also moves Inspect into the same
  context row; selections, saved chats, attachments, and send/queue behavior
  are unchanged.
- **Composer dictation** now shows a live, label-free signal meter in the
  empty bottom-centre of the composer while the microphone is listening. The
  17 rounded bars follow the input level through a decibel-scaled response so
  ordinary microphones at moderate gain visibly drive the meter, settle back
  during pauses, fade out when dictation stops, and keep their height and edge
  spacing in step with the
  **Classic**, **Layered**, and **Capsule** presentation styles without shifting
  tokens, the mic, or Send. Reduced-motion settings show a still meter instead
  of animating. **Settings → Speech → Test microphone** now uses the same
  signal meter beside the test button in place of the old progress bar, so an
  explicit microphone check shows the identical speech-detection animation.
- Chat responses render LaTeX math through Qt Markdown. Inline and display
  formulas use cached, theme-colored SVG images from matplotlib's mathtext
  renderer; code fences, inline code, escaped dollars, and currency stay
  literal. Unsupported LaTeX environments fall back to their source text.
- **File Viewer** is a modeless, read-only file viewer for Inspect. It opens
  the full file with line numbers and native scrolling, lists the file's recorded
  revisions, reconstructs earlier versions from the stored patches when possible,
  and keeps **Open externally** as a secondary action. The same viewer is wired
  to Inspector Files/Activity/Graph/Trace, chat transcript file cards, and the
  chat written-files rail. Exact before/after snapshots are stored as compressed,
  content-addressed blobs with bounded retention, so historical revisions remain
  exact across restarts and the chat payload stays small. History schema 6 adds
  the revision tables and leaves older chats on the patch-reconstruction path.
- **File Viewer** watches each open file and its directory, so edits from an
  editor, formatter, or shell command refresh the tab after a short debounce.
  Revision navigation reuses resolved text and changed-line markers, and
  revision capture records a SHA-256 even when the snapshot text is too large
  to store, so drift is reported for large files too. Tabs keep their own chat
  identity, reopened tabs restore their mode, find query, and scroll position,
  and a file changed after the last recorded revision gains an
  **Unrecorded changes** row with a diff against the recorded state. Refreshes
  keep existing rail rows mounted for external edits and append-only revision
  growth.
- **File Viewer** can open absolute paths without a live conversation, and a
  stale chat id falls back to standalone opening. Relative paths require a
  project root instead of silently resolving against the process directory.
  Non-UTF-8 text falls back to UTF-16 BOMs or CP1252, with the detected encoding
  shown in the status line. Files larger than 4 MiB now ask whether to open the
  first part, open externally, or cancel instead of truncating silently.
- **Settings → Chat → File Viewer** controls whether the last tab set reopens,
  default line wrapping, default font size, how many recent files the viewer
  remembers, and how much loaded tab content stays in memory. Tabs over the
  budget release their content and reload when selected again.
- **File Viewer** adds **Ignore whitespace** and **All context** to the Changes
  pane, plus **Copy patch** / **Save patch…** actions. **Ctrl+wheel** zooms the
  file, **Ctrl+PageUp/PageDown** (and **Ctrl+Tab**) switch tabs, and tab icons
  mark unavailable, drifted, and truncated files. Search now follows the active
  pane, so it works inside Changes, and the header tabs menu lists every open
  tab when the strip overflows.
- **Inspect** gains a **Graph** tab that renders a live conversation as milestone
  hubs, grouped action clouds, and collapsible file-diff stacks. It opens from the
  chat, History/Recents/Dashboard context menus, and the command palette. The
  graph engine (`graphcore`) is vendored in the repository root, so the tab is
  self-contained and needs no optional extra or external checkout.
- **Inspect → Graph** has an in-tab search field and a compact summary of turns,
  actions, files, and failed actions. Search is debounced, dims non-matching
  cards, and Enter centers the first visible match.
- **Inspect → Graph** has a turn strip with action, file, and failure counts.
  Clicking a turn isolates it; **All turns** restores the full timeline.
- **Inspect → Graph** has **Next issue** navigation for failed and pending
  actions. Turn chips mark failures, and scoped graphs label turns as
  **Recent turn N** so they cannot be mistaken for global turn numbers.
- Chat message menus can open **Inspect → Graph** at that exact turn. If the
  graph is scoped to recent history, the deep link expands to all history so the
  requested message is found rather than silently mis-targeted.
- **Inspect → Graph** defaults paged conversations to the recent 300 messages so
  they do not materialize their entire transcript on the UI thread. In-memory
  transcripts still open at **All history**; the scope is explicit in the
  toolbar. Scoped builds keep absolute message indices so chat, Activity, and
  File Viewer links still land correctly.
- Chat's **Prompts** menu starts with a **Continue** prompt on first use.
  Deleting it keeps it deleted.
- Completed chat turns show their local completion date and time in the turn
  summary.
- `./install.sh --uninstall` removes the Python package and the Linux desktop
  entry and icon while leaving profile data untouched.
- Headless pytest suite covering the domain, settings, storage, and turn
  lifecycle cores, plus chat finalization, queueing, saves, and a real window
  smoke test. CI now runs the suite on Python 3.11 and 3.12 with a core
  coverage floor.
- Closing the window while a model turn is still executing now asks for
  confirmation, so an accidental click on the close button cannot silently
  stop a running agent. Choosing **Keep running** leaves the window open, and
  quitting from the tray follows the same safeguard.

### Changed

- Composer dictation is more responsive on both cloud and local providers.
  The capture backend now requests a ~200 ms buffer instead of ~2 seconds,
  meter analysis runs on the normalized 16 kHz mono stream instead of raw
  device PCM, and new Google/OpenAI settings default to their live streaming
  models with automatic fallback to snapshot transcription when the websockets
  extra is unavailable. OpenAI live turns commit after 200 ms instead of
  700 ms, and local Whisper live previews skip VAD and repeated decodes of
  unchanged audio while final passes keep VAD. Opt-in DEBUG speech timing
  events record privacy-safe durations and sizes without audio or transcript
  text.
- Composer dictation now updates faster while listening: live audio chunks
  are dispatched every 450 ms instead of 900 ms, and a completed transcription
  reads the newest capture snapshot immediately instead of waiting for the
  next timer tick. Gemini 2.5 Flash transcription disables hidden thinking
  tokens, and local Whisper uses greedy, timestamp-free decoding for live
  partial snapshots while keeping beam search for the final pass.
- Composer dictation now finishes faster when you click the mic to stop.
  Stopping supersedes an in-flight live transcription immediately instead of
  waiting for it and then starting a second full pass, ignores tiny silent
  tails, and coalesces chunks that arrive during a request.
- Local Whisper dictation now uses deterministic cleanup only. The optional
  Ollama clean-up model, its **Settings → Speech → Cleanup model** selector,
  and the `speech_correction_model` preference have been removed.
- The composer dictation and **Settings → Speech → Test microphone** signal
  meter now filters out steady ambient noise with a voice-band high-pass filter,
  an adaptive noise floor, and a speech gate with hysteresis. The meter stays
  flat during silence or background hiss and responds faster to speech. Voice
  pulses now mirror outward from the centre as a propagating waveform that
  retains a short history of what was just spoken before settling flat.
  **Settings → Speech → Test microphone** now keeps listening until
  **Stop test** is clicked and shows only the button and meter, with no text
  result line. Level analysis runs on fixed 20 ms audio frames and freezes the
  noise floor while the speech gate is open, so sustained speech stays
  responsive instead of slowly raising the floor and gating itself out.
  Low-gain or distant microphones are normalized against a
  slowly adapting speech ceiling so ordinary speech still drives the full
  waterfall while quiet room noise stays flat. Audio is also split into six
  voice bands with independent adaptive noise floors and speech ceilings, and
  their normalized strengths travel through the center-out history so the
  waterfall contour reflects the speaker's timbre and formants.
- Queued prompts now live in a composer-attached **queue runway** instead of a
  list above the transcript. While a response runs it collapses to one summary
  line, then expands when the queue is ready. Rows reorder by drag or
  `Ctrl+↑/↓`, each local prompt can be edited back into the composer or removed,
  OpenCode inbox prompts get their own quiet section, and **Run now** replaces
  the old full-width button row. Width, density, spacing, and corner radii
  follow the active **Settings → Themes → Presentation style**.
- Shell command cards in the transcript now use a terminal-window glyph for
  **Copy command**. The glyph is a separate functional icon, so changing the
  terminal mark in the **4 x 4 brand-mark picker** cannot change the copy action.
- **Settings → Animations → Composer** now offers **Halo** in place of
  **Radiation**: a soft accent aura that hugs the border and fades inward
  instead of tinting the prompt. Saved **Radiation** choices load as **Halo**.
- **Settings → Themes → Presentation style** now defaults to **Capsule** for
  new settings and resets; existing saved choices are preserved.
- **Settings → Themes → Presentation style** now offers three deliberately
  related static identities: **Classic**, **Layered**, and **Compact**. Each
  changes the shell silhouette, surface language, reading-column width,
  composer shape, and settings/card treatment. Typography and animation remain
  independent. Compact builds on Layered's floating form with tighter chrome,
  capsule controls, and a smaller pill composer whose send, stop, attach, and
  prompt controls scale with it.
- **Settings → Chat → Transcript output** now defaults to **Summarize
  actions** and **Include thinking** on. **Hide thinking**, **Hide tool calls**,
  and **Hide shell commands** remain on, and **Collapse work** remains off.
- **Recent Chats** now reorders only when the user sends a prompt or answers an
  agent question. Opening an entry no longer promotes it, so browsing older
  conversations leaves the list where it was.
- Desktop completion alerts are now clickable and route to the exact response
  that finished. Alerts are also transient: they leave the operating system's
  notification history when their display window ends instead of accumulating
  until the user clears them manually.
- The **Prompts** page keeps its named, categorized collection as the **Prompt
  library**, while the composer’s quick-text popup is now called **Prompts**
  and its entry reads **Save a prompt**. Clicking a prompt card inserts it at
  the composer cursor instead of replacing an existing draft.
- **File Viewer** opens a tab immediately and builds the file snapshot on the
  background read pool, so large files and restored sessions no longer freeze
  the window. Background failures stay inside their tab, superseded loads are
  discarded, and opening another file no longer re-renders every open tab.
  Switching between **File** and **Changes** now only changes panes instead of
  rebuilding the document. **Reload** refreshes the current tab in place and
  keeps its mode, revision, find query, comparison, and scroll position.
- The **Prompts** page starter library now covers the full development loop with
  one-sentence routes: Continue, Improve, Locate, Plan, Compare, Implement, Fix,
  Refactor, Simplify, Optimize, Test, Verify, Review, Secure, Debug, Explain,
  Summarize, Document, Ship, and Diff only. **Improve** enumerates the features
  with the highest potential for improvement. Existing libraries are unchanged
  because starters only seed once.
- The **Prompts** page now presents its library as category sections of
  two-column cards: **Your prompts**, Momentum, Shape and repair, Quality,
  Understanding, and Wrap-up. Each card opens its prompt in chat when clicked,
  keeps Copy visible, and moves Edit/Delete into an overflow menu. The add form
  stays collapsed behind **New prompt** until needed.
- The in-composer model and project selectors drop their dropdown chevrons for
  a quieter look, relying on text hierarchy and spacing instead.
- Confirmation prompts now use the active theme. The icon sits in a tinted
  badge, affirmative actions use the primary accent, destructive actions use
  the danger treatment, and cancel stays a quiet text action. Prompts name their
  action instead of asking **Yes**/**No**.
- Primary-clicking a card in the chat **Files changed** rail now opens the
  **File Viewer** at that change. **Show in Inspect** remains available from the
  card’s context menu.
- **File Viewer** keeps its revision rail and file text in sync while an agent
  works. Completed edits refresh the open tab in place, following the newest
  revision when the reader was already there and preserving the selected
  revision, comparison, find query, and scroll position otherwise. Refreshes are
  debounced and never raise or focus the viewer.
- Every app-owned top-level window draws **client-side chrome** instead of
  relying on the compositor frame: a theme-tinted title bar with an accent
  strip and custom controls. The main window and the modeless **Inspect** and
  **File Viewer** windows get minimise/maximise/close; modal dialogs get a
  close-only bar. Each window installs the shared chrome after its root layout
  exists. Move, snap, and edge-resize are still delegated to the compositor
  through `startSystemMove`/`startSystemResize`. Qt's own dialogs (message
  boxes, file pickers, progress dialogs) keep native frames, and
  `SKYNET_NATIVE_FRAME=1` restores the native frame everywhere for comparison.
- **Inspect → Graph** now tints alternating turns behind the cards and labels
  each column at the top, so wide conversations have a visible turn rhythm.
  Failed, denied, and waiting actions get a semantic card outline and accent
  instead of relying on footer text alone, while running agent/action cards use
  the same cue in their live state. Card subtitles and footers are slightly
  larger for legibility when the full graph is fitted, and navigating to a turn
  scrolls its chip into view.
- **Inspect → Graph** no longer reserves a permanent header row for search.
  **Search** sits beside **Follow live** and drops the field open on demand;
  **Ctrl+F** opens it too. The history scope now lives inside that reveal, and
  the separate Next issue button is gone. **Escape**, the button, or switching
  chats closes search, clears the filter, hides the scope control, and restores
  the selection and viewport captured when search opened, so a hidden search
  cannot leave the graph dimmed or parked on a match. Summary stats now sit
  beside the turn chips instead of taking their own row.
- **Inspect → Graph** accents now follow the active theme instead of using the
  same fixed pastels on every palette. Node kinds, tool families, edge
  categories, and live/failed/waiting states blend a stable semantic hue with
  the theme's **info**, **success**, **warning**, **danger**, and **accent**
  tokens, so monochrome themes stay muted and colored themes carry their own
  character. A contrast guard keeps the blended accents readable on the card
  surface.
- The **Inspect → Graph** altitude breadcrumb now separates its steps with a
  clear slash instead of a small chevron that was easily read as a question
  mark, and the crumb uses a slightly larger, theme-aware text color. Each step
  remains a link, with a tooltip and accessible description explaining how to
  navigate.
- The **Inspect → Graph** node drawer is now a theme-styled inspector with a
  kind icon, structured metadata, per-file chips, richer action rows, Markdown
  rendering for prompt and reply prose, and a **Related** section that follows
  graph edges to nearby turns and nodes. Member selection, file selection, and
  scroll positions survive live rebuilds, and member actions now use the selected
  action's message and event targets instead of the group's first action.
  A wheel over a horizontally overflowing diff now pans sideways when there is
  nothing to scroll vertically.
- **Inspect → Graph** keeps the live scene mounted: expanding or collapsing a
  diff stack reflows positions and toggles item visibility instead of rebuilding
  the canvas. Collapsed stacks reserve one card of vertical space, so later diff
  rows stay close. On a 640-action chat, opening is under 200 ms.
- Live graph rebuilds reuse edge items, skip edge geometry when only card content
  changed, and back off from 250 ms to 350/500 ms on dense conversations instead
  of queueing updates that cannot finish.
- **Inspect** search labels graph results from a recent-window build as
  **recent window**, so a scoped graph cannot look like a complete-history
  search.
- The **Graph** context menu is now read-only and task-oriented. Right-clicking
  a file-diff node offers an explicit **Expand/Collapse file stack** action,
  alongside **Show in Files**, Activity/chat navigation, and **Center on map**.
  The generic **Edit node**, **Remove node**, **Link to another node**, and
  **Open inspector** actions are gone, as are edge editing actions. Background
  right-click offers **Fit graph** and **Tidy layout** instead of a no-op
  **Auto-arrange**.
- **Inspect → Graph** now uses a compact two-column action shelf and fixed
  vertical bands instead of a radial cloud that grew horizontally with the
  action count. The top rail has turn markers, dashed turn separators, and
  **Fit turn** / **Follow live** controls. New edges draw from source to
  target, live state changes get a one-shot pulse, and Tidy, diff-stack reflow,
  Fit, and focus moves animate instead of jumping.
- **Inspect → Graph** gives the whole lower half to the canvas. Double-clicking
  a card expands or collapses it in place when it has detail—action groups show
  their member rows, and file stacks show their revisions. Double-click no
  longer switches to another Inspect tab; navigation stays in the context menu.
  Long-form output stays in Activity and chat.
- The graph has three semantic depth levels — **Overview**, **Actions**, and
  **Details**. The toolbar button cycles them, and zooming in or out reveals the
  same structure. File revisions stay visible at every depth so edited files
  never require a deep zoom. At **Details**, Shell, Edit, Thinking, and other
  action groups show a one-line member preview; expanding a group's full action
  list stays explicit through double-click, its context menu, or **Expand all**.
- Live state changes send a travelling highlight along the Agent-to-action
  edge and raise a short border pulse around the destination card.
- The live graph frontier now tidies incrementally: action groups fill
  append-only shelf slots, and new file stacks take the next free stack slot.
  Adding one action group or one changed file no longer re-centers the cards
  that were already visible.
- Action groups now have the same navigation affordances as file nodes:
  **Show in Activity**, **Show in Files**, **Open file**, and an
  **Open action** member menu for Reasoning / Read / Edit / Shell / Search /
  Question / Tool groups. File nodes also gained **Show in Activity** through
  the same context menu.
- Collapsed file-diff cards advertise their stack with a `N versions ▾` footer
  that expands on click; expanded stacks show `vN of M ▴`. Selection survives
  live rebuilds where the node still exists.
- Completion notifications are on by default; profiles that explicitly turned
  them off keep that choice.
- The default window opens at 1864×1000, large enough for the expanded
  **Files changed** and **Spawned subagents** rails at first launch.
- The **Inspect** window fills spare table width instead of leaving empty
  columns, keeps the trace selector from crowding its hint, and shows a
  proper empty state in **Files**.
- **Settings → Animations → Composer → Sweep** now reads as a real comet: a
  soft, round head bloom replaces the hard-edged stripe, the tail trails
  behind the travel, the light covers the perimeter at an even pace on wide
  cards, and the comet keeps looping while the glow is lit instead of freezing
  after one lap.

### Removed

- **Settings → Animations → Text motion** no longer offers **Animate long
  responses**. Long response entrances use the bounded visible-slice reveal,
  and tool-output deltas over 2000 characters keep their no-motion path.
- The inferred **Verifies** edge in **Chat → Inspect → Graph** has been removed.
  It only reflected a shell command running after an edit in the same turn, so it
  could imply a verification that never happened.

### Fixed

- **Summarize actions** now keeps folded hidden meta-tool calls visible in the
  aggregate label alongside reasoning and other actions, instead of showing
  only `Thinking` / `Finished thinking`.
- **Mirror** windows now use the same outer `appShell` / `workspaceSurface`
  presentation layers as main, so the **Classic**, **Layered**, and **Capsule**
  backgrounds, margins, and chrome updates match, the composer receives the
  active style's metrics immediately on open (for example Capsule's 600px pill
  column), and transcript cards rebuild when the presentation style changes.
  The **Latest reply / New reply** scroll
  pill now works in the Mirror. Composer popups, context dialogs, attachment
  removal, queue refresh, and turn-minimap draft tracking work against the
  Mirror's own view, and the Mirror inspector shortcut targets the mirrored
  chat. Removed the one-time descriptive hint and the in-window **Show in main
  window** button; closing the window is handled by the window itself. Dictation
  in a Mirror now stops before sending and releases the microphone when the
  window closes. Added regression coverage in `tests/test_mirror.py`.
- The composer dictation signal meter now fits into the free gap between the
  composer controls and follows layout changes such as token-estimate updates,
  mic/send/stop visibility, presentation-style changes, and window resizing.
  It prefers staying centred on the row when that fits, shrinks density before
  hiding, and never paints over the token estimate or other controls. Added
  regression coverage in `tests/test_signal_bars.py`.
- Speech dictation now cancels in-flight transcription when disabled or stopped, preserves the latest audio at the 30-second segment boundary and on the two-minute limit, stops re-sending unchanged audio during pauses, prepares the local Whisper model with progress before recording starts, validates that the selected speech connection matches the provider, and keeps the Speech settings page from probing devices or Whisper while disabled. Deleting a local Whisper model now runs off the UI thread and refuses to remove a model that is actively transcribing. Added regression coverage in `tests/test_speech_*.py` and `tests/test_signal_bars.py`.
- Reopening **Usage statistics** now refreshes the cached window instead of
  showing the snapshot from its first opening. Enabling **Settings → General
  → Account usage**, switching to an OpenCode connection, or completing new
  turns is reflected immediately, including the provider's quota card. Added
  regression coverage in `tests/test_usage_statistics.py`.
- **Settings → General → Account usage** now saves through the settings
  service, so enabling it survives a restart and the statistics dialog can
  fetch live quota. The usage dialog also pulls the provider's weekly window
  alongside the 5-hour rolling and monthly windows, lists account quota in a
  separate **Account usage** card with local reset times, and explains when
  quota is unavailable instead of silently showing nothing. The local cost
  tile is labeled **Cost** and marked as provider-reported rather than
  **Recorded cost**. Added regression coverage in
  `tests/test_usage_statistics.py`.
- Short user prompts now keep Capsule's pill corners in the transcript. A
  one-line prompt is shorter than twice the 22px radius, so Qt fell back to a
  square card; the capsule now reserves the height the radius needs. Added
  regression coverage in `tests/test_presentation_styles.py`.
- Cancelling a queued OpenCode prompt now clears the composer's live status
  footer instead of leaving it stuck on **Queued** while the current response
  continues. The footer returns to normal activity once no queued item remains.
  Added regression coverage in `tests/test_opencode_inbox_phase.py`.
- Cancelling a queued OpenCode prompt now removes it from both the queue and
  the transcript instead of leaving a submitted-looking user bubble marked
  **Cancelled in OpenCode**. The record stays hidden until cancellation is
  confirmed so a failed cancel can restore it to the queue.
- **Prompts** card overflow menus no longer show square popup corners around
  their rounded surface in Layered or Capsule. The menu window is translucent,
  so every **Presentation style** keeps its intended menu shape. Added
  regression coverage in `tests/test_prompts_page.py`.
- **Prompts** card copy and overflow controls now match the transcript's quiet
  glyph treatment: no button container, the glyph brightens on hover, and
  **Copy** briefly confirms with a check. Added regression coverage in
  `tests/test_prompts_page.py`.
- Running command cards now keep their **Running** status aligned with the
  card's right edge in every **Presentation style**. The hidden expand control
  reserves only its height, so Capsule's narrower transcript column no longer
  leaves the status stranded left of the header's right side. Added regression
  coverage in `tests/test_presentation_styles.py`.
- A background conversation's agent output no longer turns the current chat's
  **Latest reply** pill into **New reply**. The unread state now follows only
  the conversation on screen, and the pill is text-only in every **Presentation
  style** without a chevron arrow. Added regression coverage in
  `tests/test_chat_stream_text.py` and `tests/test_presentation_styles.py`.
- Pressing **Escape** in the **Inspect** window no longer closes it. Escape
  still steps back in the Graph tab, but the modeless window ignores it
  everywhere else instead of treating it as a dialog cancel.
- The usage-statistics button in the top bar now reuses the Statistics
  window's chart glyph, while the brand-mark picker draws from a separate
  resource table. The picker again shows its original sixteen marks in their
  original 4 x 4 order, and choosing a brand mark can no longer replace
  functional icons such as Chart, Layers, or Terminal even when the ids match.
  Marks from the interim picker remain valid for saved profiles but stay out of
  the grid. Added regression coverage in `tests/test_ui_glyphs.py`.
- Clicking a desktop notification now always opens Skynet, including when its
  chat sent an earlier alert. `notify-send` buffered the id printed by `-p`
  until the process exited, so a newer alert could not replace or close the
  previous one and retiring that process left a visible alert with no listener.
  The command backend now line-buffers the helper's stdout and, when an id is
  still unavailable, keeps the earlier process alive so its alert stays
  clickable.
- Clicking a desktop notification now reliably returns to Skynet. The product
  window adapter did not expose its native window handle or state, so the
  activation code silently skipped both `requestActivate()` and the X11
  window-manager fallback. The click path now restores a minimized or
  tray-hidden window, keeps an existing maximized/fullscreen layout, and sends
  the EWMH `_NET_ACTIVE_WINDOW` request directly on X11 (no `wmctrl`/`xdotool`
  required) before routing to the notified chat. Added regression coverage in
  `tests/test_notification_delivery.py`.
- Collapsing and expanding the sidebar no longer shrinks the **New chat** button
  below its launch height, which made **Capsule** fall back to square corners
  after the round trip. The button keeps its presentation-style shape in every
  **Presentation style**. Added regression coverage in
  `tests/test_presentation_styles.py`.
- Settings glyphs now follow the active theme after a palette change instead of
  keeping the accent color they were built with, which left some icons
  permanently red after leaving a red-accented theme. The Chat attachment
  dialog also uses text-only **Use file**/**Clear attachments** and **Cancel**
  buttons again. Added regression coverage in `tests/test_ui_glyphs.py`.
- **Recent Chats** entries no longer touch their scrollbar in long lists. The
  list scrollbar floats in a transparent gutter with an inset rounded thumb, so
  it stays clear of the capsule row's rounded edge and the sidebar edge. Added
  regression coverage in `tests/test_recent_scrollbar.py`.
- **Recent Chats** now keeps the selected conversation visibly highlighted in
  every **Presentation style**, including Layered/Capsule's floating sidebar
  and the collapsed-sidebar Recents popup. The active row uses the selected
  surface with a contrasting border instead of a sidebar token that could
  match the surrounding plane, and hovering a selected row no longer replaces
  its selection with the unselected hover fill. Added regression coverage in
  `tests/test_recent_row_selection.py`.
- **Settings → Animations → Composer** glow previews now use the theme accent
  instead of the much darker selection color, so the effects are visible in
  every palette. **Radiation** is a distinct soft bloom from the card's center,
  **Sweep** renders a narrow comet traveling around the border without snapping
  back to its start when the submit pulse fires, and previews stop cleanly when
  the pointer leaves the card.
- **Settings → Animations → Composer** glow cards are selectable again. The
  chosen style now shows an accent selected state, saves immediately, and
  applies to the live chat composer's typing and submit glow.
- Long user prompts no longer clip their final lines or leave a large empty
  gap above the copy action in **Capsule** message cards. Wrapped prompt labels
  now track their measured height, so the card footer stays attached to the
  prompt even when unbroken runs force extra wrapping.
- The client-side chrome's resize cursor no longer sticks when the pointer
  leaves the top/side grip while the window is not focused. Qt can skip its
  enter/leave cursor update for an inactive window, so the chrome now
  reasserts the hovered widget's cursor from native pointer motion (and clears
  a grip cursor when maximize/fullscreen hides the grips). Added regression
  coverage in `tests/test_window_chrome.py`.
- A running shell command's card now updates the moment the command finishes
  instead of staying on **Running** until it is collapsed and reopened. Its
  header-only running state also keeps the active **Presentation style** corner
  radius instead of falling back to square corners until output appears: event
  cards reserve the height their capsule/layered radius needs, and live cards
  reserve the hidden output toggle's slot so a running card keeps the same
  size as its completed form instead of growing when output arrives.
- Presentation hover states now remain visible on elevated Layered and Compact
  surfaces: dashboard history rows and settings/provider rows no longer hover
  to the same color as their parent. Chat footers such as the context tracker
  stay attached to their message content, and oversized corner radii no longer
  render as square corners on small pills such as **Latest reply** or the
  written-file/subagent rail cards.
- The composer **Prompts** popup and the file attachment dialogs now follow the
  active **Presentation style** consistently. Capsule gives the prompt entry,
  add control, and rows their pill geometry and reserves row height so their
  corners stay rounded, while attachment previews and the context summary use
  the same capsule radii instead of sharper base values.
- Hidden meta-tool calls such as skills no longer break the **Summarize
  actions** run or appear as a stray `1 tool call` row. They are folded into
  the surrounding activity summary and remain expandable from there.
- Transcript expansion state is now scoped to each turn. Expanding a
  `Working`, aggregate, or Thought row no longer causes same-position rows in
  earlier or later turns to open automatically—including the next turn's
  `Working` row after sending a prompt. Live-turn expansion survives
  finalization, and the scroll range/content height now settle in the same pass
  as a row toggle so the viewport does not flash a stale frame.
- Deleting a **Prompts** entry now offers **Undo**, and the page scrolls the
  add/edit form into view before focusing its name field.
- Prompt libraries above 100 entries are no longer truncated when the config is
  reloaded. New prompts stop at the 100-entry soft limit with an explicit
  message, while existing entries and edits remain available.
- The chat **Files changed** rail keeps its addition/deletion counts and
  timestamps right-aligned for root-level files such as `CHANGELOG.md`. The
  card's directory line was hidden when a file had no directory, which also
  removed the row's stretch and pushed the stats to the left edge. Added
  regression coverage in `tests/test_chat_file_actions.py`.
- Chat prose no longer stops mid-sentence after a bare angle-bracket
  placeholder. Qt's Markdown importer drops raw HTML and lets an unclosed
  opening tag consume the rest of the document, so a reply that wrote
  `` `<shell>` `` or `` `<edit>` `` as prose lost everything after it. Markdown
  views now escape tag-like brackets outside code spans, fences, indented code,
  autolinks, and bracketed link destinations, which leaves the visible text
  unchanged. Added regression coverage in `tests/test_markdown_html.py`.
- Dragging the client-side title bar now hands the compositor the original
  press position rather than the point where a drag threshold was crossed.
  Qt's `startSystemMove` reports the current pointer as the move origin, so a
  short drag to the top could give the window manager an origin already on the
  screen edge; the edge-crossing motion was then lost, and Cinnamon either
  ignored the gesture or left its snap preview frozen. The title bar dispatches
  `_NET_WM_MOVERESIZE` itself at the press, supplies the window manager with a
  no-op motion while the pointer is held at the top so its asynchronous grab
  still arms the preview, and keeps the main window's minimum height below a
  half-monitor so top-edge tiling can fit. Side snapping, normal dragging, and
  double-click maximize keep their existing behavior.
- Child OpenCode subagent events no longer abort following when a child shell
  finishes or its inbox admits a normal item. Missing helper imports raised
  `NameError` and marked live children unavailable; child shell completion now
  records its terminal state, and synthetic shell notices merge their output as
  before. Added regression coverage in `tests/test_opencode_child_events.py`.
- Prompts now stay on the provider stored by their conversation. Starting or
  using another provider while a conversation is still running no longer lets
  the global connection and model pickers route the original conversation's
  next prompt to the newly selected endpoint. Compaction and OpenCode session
  recovery follow the same conversation-scoped provider.
- **Inspect → Graph** keeps its theme colors on every palette: hovering cards
  no longer falls back to black on light themes, card fills stay distinct from
  the canvas, and category, kind, and accent colors now carry readable contrast
  in both light and dark modes. A theme switch also refreshes cached card
  renderings immediately instead of leaving the previous palette visible.
- The Inspector remembers **Graph** as the selected tab across restarts instead
  of resetting to **Activity**.
- Question forms now explain why an answer was not sent and switch back to an
  editable state. A submission that loses its worker no longer leaves Submit
  disabled forever, and the `Submitting…` state recovers after a bounded
  timeout.
- Tool file edits create their replacement file owner-only until the previous
  file's permissions are restored, closing a brief window where a new file
  could be group- or world-readable.
- The chat composer's project selector list widens to fit its longest project
  name, including room for the row's remove control, instead of clipping names
  in the default in-composer layout.
- Startup opens only the main Skynet window. The modeless **File Viewer** no
  longer restores its previous tabs automatically; saved viewer state remains
  available when the viewer is opened explicitly.
- Starting a text selection in the transcript gutter now focuses the prompt or
  reply under the pointer. **Ctrl+C** copies the highlighted text instead of
  whichever widget held focus before the drag, so copying a previous prompt
  works even when the selection did not begin directly on its text.
- **Inspect → Graph** no longer turns failed, denied, awaiting-approval, no-op,
  or multi-file patch tool calls into file revisions. A file-diff node now means
  the change actually completed, matching the Files tab and written-files rail.
- **Inspect → Graph** projects a subagent child session once instead of counting
  both the spawn tool call and the child, and **Open subagent** targets the child
  session id rather than the parent call id. Live request subagents appear too.
- **Inspect → Graph** notices changes in earlier messages, execution steps, and
  subagent state instead of rebuilding only when the newest message changes.
- **Fit** and **Fit turn** include cross-turn file-evolution edges routed through
  the lower gutter, so file history no longer falls outside the fitted viewport.
- **Follow live** keeps the current turn fitted as its actions grow, not only
  when a new turn starts.
- Clearing the **Recent Chats** list while viewing a conversation keeps that
  conversation in Recents instead of dropping the context currently on screen.
- Opening a conversation from **Recents** no longer starts above its latest
  message and creeps downward. Assistant Markdown now waits for its real layout
  width before fixing its height, so the transcript no longer scrolls to a
  temporarily over-tall bottom.
- **File Viewer** changed-line highlighting now matches the diff addition tint
  used by the **Changes** pane, so added lines read as the theme's addition
  color in both views instead of borrowing the accent hue, which could look
  like a deletion on red-accented themes.
- **File Viewer → Changes** now renders the same inline syntax colors as the
  full-file view. Pygments emitted CSS classes without their stylesheet, so
  diffs fell back to flat addition/deletion text and were harder to scan.
- Word-level diffs keep that syntax highlighting and mark changed words with a
  stronger, theme-derived tint instead of replacing each changed line with
  plain text and a background identical to the row.
- Diff addition and deletion tints now keep a minimum contrast against every
  theme's code background and each other, so highlights stay visible on the
  neutral palettes (Graphite, Fog, Onyx, Ash, Chalk, Pewter) instead of
  collapsing into the code background.
- Selecting a revision in **File Viewer** now scrolls the full-file view to that
  revision’s first changed line, including when the viewer opens from a file
  card with a focused event id. The **Changes** pane also starts each new patch
  at the top instead of inheriting the previous patch’s scroll offset.
- Clicking an **Inspect → Graph** card no longer dims the rest of the graph.
  Selection highlights the card while hover keeps the transient neighborhood
  preview. Clicking empty canvas clears the selection, so a later live update
  cannot restore the old card's focus border.
- The **Activity** tree keeps the keyboard focus its arrow-key navigation
  needs under the shared text-only focus policy.
- The first **You** card in a new chat stays aligned when the first reply
  arrives instead of remaining at the lone-prompt coordinate, and appended
  turns inherit the preserved vertical band so their rails stay level.
- **Inspect → Graph** no longer hides edited files behind the **Details** zoom
  level. File revisions are visible at every depth, so users no longer have to
  zoom in until the rest of the graph is too small to navigate. Focusing a file
  expands its stack without forcing a depth change.
- **Inspect → Graph** no longer drifts toward the top-left during repeated live
  rebuilds. The canvas restores exact scrollbar values instead of round-tripping
  the scene center, and small-graph fitting recenters after applying its zoom
  cap.
- Clicking a **Graph** node no longer nudges it. Graph cards are read-only, so
  drag is disabled and mouse release never writes an intermediate animated
  position back into the graph model.
- **Inspect → Graph** now follows a live turn while it streams. Streamed prose,
  reasoning, and tool-state changes reach the provisional hub instead of
  waiting for finalization, and repeated updates can no longer starve the
  refresh/build timers.
- **Inspect → Graph** keeps the top rail evenly spaced: each user prompt sits
  halfway between the previous and next milestone instead of clinging to the
  following assistant and leaving a variable gap behind it. Live rebuilds now
  preserve existing milestone positions instead of laying out the entire graph
  again.
- **Inspect** no longer carries shell tasks from a chat's previous OpenCode
  session.
- **Inspect** keeps a turn opened from search or a message menu selected instead
  of snapping back to live activity on the next refresh, and clicking an older
  **Activity** row stops live follow. Turn numbers now agree across **Activity**,
  **Trace**, **Request**, and **Context**.
- **Search Inspect** labels earlier **Files** changes with their real turn
  number instead of `Turn ?`, selects the exact matched **Request** system
  message, and no longer exposes a stale request comparison after **Compare
  previous** is turned off. The search dialog remembers its size.
- Exported **Inspect** reports include server-reported system prompts and tools
  plus live subagent sessions that are still being followed.
- Following an OpenCode session now reconciles the server transcript without
  duplicating recovered prompts or replies. Partial assistant text, pending
  inbox work, running tools, pending forms/permissions, background shells, and
  active subagents are preserved while the watch waits for completion.
- OpenCode session history pagination no longer sends an explicit order with a
  cursor, fixing recovery/import for transcripts longer than one page.
- Closing Skynet during history compaction or search-index rebuild now cancels
  the job between batches, waits for it to release the database, and then saves
  the final snapshot.
- Closing a profile now releases history connections opened by every worker
  thread, so reopening the same profile in-process does not retain stale
  database or WAL handles.
- The header notification bell now shows its unread badge for completed chats,
  matching the recent-list dot, instead of reading an empty detached event list.
- Turning off **Settings → Chat → Start collapsed** now expands the files
  changed panel after a restart instead of restoring a stale per-chat collapse.
- The **Spawned subagents** rail now collapses to its count pill when the chat
  area is too narrow, matching the responsive **Files changed** rail.
- The Chat turn minimap no longer disappears after returning to Chat when
  subagents started while the page was hidden. The subagent rail now yields to
  the minimap when both cannot fit beside the reading column, and its collapsed
  count pill no longer counts as an expanded rail.
- **Alt+Up** and **Alt+Down** turn navigation now passes every node in both
  directions. Traversal follows the focused turn instead of the viewport's
  possibly lagging active turn, and jumps outside the rendered window include
  the requested turn so the first turn remains reachable.
- **Alt+Down** now returns to the latest reply from the final turn instead of
  stopping at the end of the turn list, so moving up from the bottom is
  reversible.
- The **Inspect** window now behaves as a normal top-level window, so
  double-clicking its title bar maximizes it instead of being blocked by the
  dialog window type.
- Pausing **Inspect** clears the live status tint, and the context meter is
  hidden when no model limit is known instead of contradicting its note.
- Trace expansion in **Inspect** is remembered per turn instead of leaking
  between turns.
- **Search Inspect** now finds file changes from every turn and source, not
  just the active scope, and says when result lists are capped.
- Clicking a **Files changed** card now reliably selects that file in
  **Inspect → Files**, even when another file was already selected.
- **Inspect → Files** and its summary now ignore failed or no-op edit events,
  matching the **Files changed** rail's definition of a change.
- Exported **Inspect** reports include server shell tasks, matching the
  **Activity** tab.
- Very large tool output now reports when the viewer limit is reached instead
  of leaving an enabled **Load more** button that does nothing.

## [0.1.0] - 2026-11-29

### Added

- Desktop chat client for Ollama, OpenAI-compatible endpoints, DeepSeek,
  Google Gemini, OpenCode API, and local OpenCode servers.
- Streaming responses with thinking traces, tool activity, usage metrics, and
  per-turn inspection.
- Project-aware agent tools with approval prompts, scoped edits, command
  timeouts, and editable agent state files.
- Local conversation history, search, Markdown/JSON export, and credential
  redaction.
- Dark, light, and signature themes with configurable motion and navigation.
- Tray notifications, quiet hours, and per-event notification policy.
- PyPI packaging metadata, PyInstaller bundle configuration, documentation, and
  GitHub Actions workflows.

### Changed

- The brain mark is now the primary application logo and default brand icon.
  The former logo mark was renamed to **Skull**; the legacy `logo` setting is
  aliased to `skull` so existing profiles keep their selection.

### Security

- Profile files are written atomically with private permissions.
- HTTPS-to-HTTP redirects are refused and credentials are stripped on
  cross-origin redirects.
- Conversation exports redact known connection secrets.

[Unreleased]: https://github.com/sebastiandumbrava92/skynet/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/sebastiandumbrava92/skynet/compare/v0.1.0...v1.0.0
[0.1.0]: https://github.com/sebastiandumbrava92/skynet/releases/tag/v0.1.0

# Prompts Page Upgrade Plan

**Status:** implemented — pending review  
**Scope:** `skynet/ui/prompts`, the Chat composer handoff, prompt-library
normalization, and user-facing vocabulary.  
**Goal:** remove the remaining data-loss paths, make editing the library
predictable, and give the two prompt stores distinct names.

---

## 1. What this cycle fixes

The Prompts page already has a good foundation: grouped two-column cards,
search, copy, edit/delete, keyboard activation, starter seeding, and per-profile
persistence. The remaining highest-impact problems are not missing features;
they are cases where the page can lose work or put editors in the wrong place.

Priority is based on two questions:

1. Can the user lose data?
2. Can the user trust what the page did?

| Priority | Fix | Why now |
| --- | --- | --- |
| P0 | Non-destructive prompt handoff | Primary click currently replaces the composer draft |
| P0 | Undoable delete and starter restore | Deleting is immediate and permanent |
| P1 | Reliable edit visibility and focus | Editing lower cards can open an off-screen form |
| P1 | Explicit library limit behavior | The 100-item normalization cap silently drops prompts on reload |
| P1 | Vocabulary separation | “Saved prompts” names both the page library and the composer popup |

## 2. Principles

- **Clicks must not destroy text.** The default card action must be additive.
  Destructive delivery is an explicit menu choice.
- **Deletion is reversible.** Follow the existing History undo-toast pattern.
- **Storage normalizes; it does not silently discard user content.**
- **Use the existing public feature seams.** Avoid new private host access.
- **Use one vocabulary per concept.** The page is the **Prompt library**;
  composer quick-text entries are **Prompts**.
- **Each fix lands with tests and independently.**
- **No schema migration in this cycle unless the limit fix requires one.**

## 3. Non-goals for this cycle

- Favorites, pins, recent-use sections, or usage counters.
- Drag-and-drop ordering or category reassignment.
- Import/export and share flows.
- Template variables or context injection.
- Responsive one-column layout, card preview clamping, or search redesign.
- Merging the Prompts page library with the composer prompts.
- Broad information-architecture changes beyond the vocabulary split.

Those remain in the broader review backlog.

---

## 4. Fix 1 — Non-destructive prompt handoff

### Problem

`HostPageActions.use_prompt` navigates to Chat and calls `use_starter`, which
does `composer.setPlainText(text)` (`skynet/ui/chat/composer.py:242-244`). If a
draft already exists, the prompt replaces it without warning.

### Target behavior

- **Primary click / Enter / Space:** insert the prompt at the composer cursor,
  preserving existing text.
- **Overflow menu:** explicit delivery choices:
  - **Send now**
  - **Use in new chat**
  - **Replace composer** (optional; only if users need the old behavior)
- **Copy** remains unchanged.
- Empty composer behaves like today: the prompt becomes the draft.

### Implementation

1. Add `ComposerFeature.insert_prompt(text)`:
   - Trim the prompt; ignore empty text.
   - If the composer is empty, use `setPlainText`.
   - Otherwise insert at the cursor with a blank-line separator and keep the
     user’s existing text intact.
   - Focus the composer.
2. Expose the existing `_start_prompt` path through the public chat API as
   `start_prompt`, so “Use in new chat” can reuse `new_chat()` and preserve the
   current chat’s draft. `_start_prompt` already exists at
   `skynet/ui/chat/composer.py:238-240` but is currently unused.
3. Extract the submit path from `_submit_saved_prompt` or add
   `ComposerFeature.submit_prompt(text, delivery="steer")` for “Send now”.
4. Forward the new methods through `skynet/ui/chat/feature.py` and
   `skynet/ui/chat/public_api.py`.
5. Change `HostPageActions.use_prompt(text, mode="insert")` to route:
   - `insert` → `insert_prompt`
   - `new` → `start_prompt`
   - `send` → `submit_prompt`
6. In `skynet/ui/prompts/feature.py`:
   - Card activation calls `use_prompt(text, "insert")`.
   - Add “Send now” and “Use in new chat” to the card overflow menu.
   - Keep “Edit prompt” and “Delete prompt” in the same menu.

### Acceptance criteria

- Clicking a card with an existing draft appends/inserts rather than replacing.
- “Use in new chat” saves the old chat draft through the existing `new_chat`
  path and places the prompt in the new composer.
- “Send now” submits into the active chat, or creates the first message when
  there is no active chat.
- The card’s default action is keyboard-accessible via Enter/Space.
- Existing Copy/Edit/Delete behavior is unchanged.

### Tests

- Composer: insert into empty and non-empty composer.
- Composer: `start_prompt` preserves the previous draft.
- Host actions: each mode routes to the expected chat method.
- Prompts page: primary activation passes `insert`; overflow actions pass
  `send`/`new`.

---

## 5. Fix 2 — Undoable delete and starter restore

### Problem

`_delete_prompt` removes the prompt immediately and saves. Starter prompts are
seeded only once (`prompt_library_seeded`), so deleting one is permanent
(`skynet/ui/prompts/feature.py:460-469`).

### Target behavior

- Delete shows `Prompt deleted.` with an **Undo** action.
- Undo restores the exact prompt at its previous position.
- A page-level overflow menu offers **Restore starter prompts**.
- Restore adds only missing starter IDs/content and never overwrites a prompt
  the user has edited under the same starter ID.

### Implementation

1. In `_delete_prompt`, capture the full prompt dict and its index before
   removing it.
2. Call `self.actions.show_toast("Prompt deleted.", "Undo", callback)`.
3. Add `_restore_deleted_prompt(snapshot, index)`:
   - Re-read the current library.
   - Reinsert at `min(index, len(prompts))`.
   - Save and re-render.
4. Add `_restore_starter_prompts`:
   - Compare existing IDs and content against `STARTER_PROMPTS`.
   - Insert only missing entries; preserve existing names, content, and edits.
   - Show a useful toast when there is nothing to restore.
5. Add a page-header overflow button next to **New prompt** with the menu item
   **Restore starter prompts**. This leaves room for later actions such as
   export/import.

### Acceptance criteria

- Deleting then Undo restores the prompt and its original ordering.
- A second delete replaces the undo toast; only the most recent delete is
  undoable, matching existing toast semantics.
- Restore starters brings back deleted starters without duplicating existing
  ones or overwriting edited ones.
- Restore works after the library has been emptied.
- Deleting while editing still resets the form cleanly.

### Tests

- Delete → read toast action → invoke callback → prompt returns.
- Delete two prompts and confirm the library remains correct.
- Restore after deleting one, several, and all starters.
- Restore does not duplicate content already present.
- Restore does not overwrite an edited starter with the same ID.

---

## 6. Fix 3 — Reliable edit visibility and focus

### Problem

The add/edit form sits above the library (`skynet/ui/prompts/feature.py:142`).
`_begin_edit` shows the form but does not scroll it into view
(`feature.py:434-443`). Editing a card near the bottom can leave the form
off-screen. Saving or cancelling also hides the form without choosing where
focus should go.

### Target behavior

- Opening the add/edit form scrolls it into view and focuses the name field.
- Saving, cancelling, and deleting return focus to a stable owner.
- The form’s state is clearly reset after save/cancel.

### Implementation

1. In `_show_add_form` and `_begin_edit`, after showing the form:
   - Use the page’s `QScrollArea` to `ensureWidgetVisible(self.prompt_form)`.
   - Focus `prompt_name` after layout settles, using a zero-delay
     `QTimer.singleShot` if needed.
2. After `_save_prompt` and `_cancel_edit`, explicitly focus the search field
   or the **New prompt** button instead of letting Qt choose the next widget.
3. After delete, focus the search field when the deleted card or its menu had
   focus.
4. Keep the current page design; do not introduce a modal editor in this cycle.

### Acceptance criteria

- Editing the last card in a long library shows the form in the viewport.
- The name field receives focus for both add and edit.
- Save and cancel do not leave focus on a hidden widget.
- Reopening the form starts clean and does not retain stale edit identity.

### Tests

- Edit populates the form and sets the edit title/button.
- Save and cancel clear edit state and hide the form.
- Focus returns to search or New prompt.
- A long-library edit leaves the form visible in the scroll area.

---

## 7. Fix 4 — Explicit library limit behavior

### Problem

The UI allows unlimited saves, but config normalization stops after 100 prompts
(`skynet/settings/config_settings.py:85-86`). The 101st prompt saves and then
silently disappears the next time the config is loaded. Users are never told
that a limit exists.

### Recommended behavior

Use a **soft UI limit** rather than silent truncation:

- Keep all existing prompts, even if a profile already has more than 100.
- Stop adding new prompts at 100 from the UI, with a clear message:
  “Prompt library is full (100). Delete a prompt first.”
- Keep editing existing prompts allowed, even above the soft limit.
- Allow **Restore starter prompts** because it is explicit and user-requested.
- Show the count in the header; change the badge or tooltip when at the limit.

### Implementation

1. Add `MAX_PROMPT_LIBRARY = 100` to
   `skynet/settings/config_constants.py`.
2. Remove the truncating `break` from `_cfg_prompt_library`; continue validating
   and normalizing every entry.
3. Import the constant into `skynet/ui/prompts/feature.py`.
4. In `_save_prompt`, block only **new** prompts at the limit and show a toast.
   Do not block edits.
5. Add a small limit state to the header, for example `badge("100 / 100")` or a
   tooltip on the count.
6. If the loaded library is already above 100, leave it intact and show a
   one-time or persistent “above recommended limit” hint.

### Acceptance criteria

- A 101st new prompt is blocked before any write.
- Existing prompts above 100 are not deleted on reload.
- The user receives an explicit reason when saving is blocked.
- Editing and undo/restore still work at the limit.

### Tests

- Normalize a 150-entry library and assert all entries survive.
- Add the 101st prompt through the page and assert no settings write occurs.
- Edit an existing prompt at the limit successfully.
- Undo/restore works when the library is at the limit.

---

## 8. Fix 5 — Vocabulary separation

### Problem

“Saved prompts” currently names two different things: the named, categorized
library on the Prompts page and the quick-text entries in the composer popup.
“Reusable prompts” adds a third label for the page. This makes it unclear which
store an action affects.

### Target behavior

- **Prompts** means named, categorized library entries.
- **Prompt library** is the page and its header.
- **Prompts** is also the composer’s quick-text popup, keeping one familiar
  term rather than introducing a second vocabulary for the same idea.
- Internal storage keys (`prompt_library`, `saved_prompts`) and object names stay
  unchanged to avoid a schema or QSS migration.

### Implementation

1. Prompts page:
   - Header: `Prompt library`
   - Intro: “Click a prompt to insert it into chat…”
   - Empty state: “No prompts yet. Use New prompt to add one.”
2. Composer:
   - Button accessible name and tooltip: `Prompts`
   - Entry placeholder: `Save a prompt`
   - Empty state: `No prompts yet. Add one above.`
   - Row tooltips and feedback: submit/queue/copy/remove **prompt**
3. Settings:
   - Prompt-library schema note refers to “composer prompts”.
   - Reset-preferences copy says “prompts” instead of “saved prompts”.

### Acceptance criteria

- No user-facing surface calls the page library “saved prompts”.
- The composer popup consistently calls its entries **prompts**.
- “Prompt library” remains distinct from the composer’s **Prompts** popup in
  tooltips, empty states, and toasts.
- Storage keys and object names remain backward-compatible.

### Tests

- The Prompts page exposes `Prompt library` and no longer exposes
  `Saved prompts`.
- Composer rows and the empty popup use “prompt” vocabulary.

---

## 9. Suggested sequence

1. **Prompt handoff API** — composer methods, public API, host action routing.
2. **Prompts page actions** — default insert, overflow send/new-chat actions,
   tests.
3. **Delete undo and starter restore** — snapshot/restore helpers, toast action,
   header overflow menu.
4. **Edit visibility and focus** — scroll-to-form and explicit focus return.
5. **Library limit** — constant, normalization change, UI guard, count state.
6. **Vocabulary separation** — page and composer user-facing strings.
7. **Regression pass** — focused prompt tests plus the existing chat/composer
   suites.

Each step should be a separate commit so regressions are easy to isolate.

## 10. Testing plan

Run at minimum:

```text
python -m pytest tests/test_prompts_page.py tests/test_prompt_catalog.py tests/test_chat_saved_prompts.py -q
```

Add new coverage in:

- `tests/test_prompts_page.py` — default activation mode, undo, restore, focus,
  limit.
- `tests/test_prompt_handoff.py` — insert/start/submit behavior and prompt
  vocabulary.
- `tests/test_settings_config.py` — normalization preserves entries above the
  soft limit.

A real window smoke test is not required for these changes, but the existing
`test_window_smoke.py` should remain green.

## 11. Decisions recorded

1. **Default card action:** insert at cursor. Sending immediately on a single
   click is too easy to trigger by accident.
2. **Replace-composer action:** omitted. The default action is additive.
3. **Library limit:** soft UI limit at 100 with no storage truncation. Existing
   libraries above 100 remain intact.
4. **Vocabulary:** “prompt library” for named entries; “prompts” for the
   composer’s quick-text entries.
5. **Category work:** deferred. Category selection, custom categories, and
   drag-and-drop are a separate feature cycle.

---

## 12. Implementation notes

- Chat delivery now exposes `insert_prompt`, `start_prompt`, and `submit_prompt`
  through the public feature API; the Prompts page uses insert by default and
  offers send/new-chat actions in each card menu.
- Delete keeps an undo snapshot, and the library header can restore missing
  starter prompts without overwriting edits or duplicating content.
- The add/edit form scrolls into view and restores focus after save, cancel, or
  delete.
- `MAX_PROMPT_LIBRARY` is a UI soft limit. Config normalization no longer
  truncates larger libraries.
- The page is now **Prompt library**; the composer popup is **Prompts**.
- Validation: focused prompt/settings suites pass, the full suite passes
  (647 tests), and Ruff plus targeted mypy checks are clean.

"""Pure formatting helpers for file-viewer revisions and diffs."""

from __future__ import annotations

from types import SimpleNamespace

from skynet.ui.file_viewer.tab_diff import (
    context_line_count,
    line_count,
    meta_text,
    normalized_text,
    status_text,
    unified_patch,
)


def test_line_count_and_normalized_text():
    assert line_count(None) is None
    assert line_count("") == 0
    assert line_count("one\n") == 1
    assert line_count("one\ntwo") == 2
    assert normalized_text("  a   b \n c ") == "a b\nc"


def test_context_line_count_modes():
    assert context_line_count(
        all_context=False, more_context=False, before="", after="") == 3
    assert context_line_count(
        all_context=False, more_context=True, before="", after="") == 10
    assert context_line_count(
        all_context=True, more_context=False,
        before="a\nb\n", after="a\nb\nc\n") == 4


def test_unified_patch_and_status_text():
    patch = unified_patch(
        "old\n", "new\n",
        from_label="Previous revision", to_label="Current",
        context=1,
    )
    assert "--- Previous revision" in patch
    assert "+++ Current" in patch
    assert "-old" in patch and "+new" in patch

    resolved = SimpleNamespace(text="a\nb\n", state="current")
    status = status_text(
        mode="changes", resolved=resolved, patch=patch,
        compare_label="Previous revision", diff_change_count=2,
        encoding="latin-1", external=True,
    )
    assert "vs Previous revision" in status
    assert "decoded as latin-1" in status
    assert "outside the project" in status
    assert status_text(
        mode="file", resolved=resolved, current_truncated=True,
    ) == "2 lines · showing the first 4 MiB"


def test_meta_text_includes_state_for_non_current_revision():
    revision = SimpleNamespace(timestamp=None)
    resolved = SimpleNamespace(state="missing_on_disk")
    assert meta_text(revision, resolved) == "Missing On Disk"

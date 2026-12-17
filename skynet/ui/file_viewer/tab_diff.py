"""Pure diff, revision-patch, and status formatting helpers for file tabs."""

from __future__ import annotations

import difflib
import re
import time

from skynet.ui.shared.widgets.diff_widgets import (
    diff_changed_lines,
    diff_line_stats,
)

_HUNK_START = re.compile(r'^@@ -\d+(?:,\d+)? \+(\d+)')


def patch_focus_line(patch):
    """Return the new-file line a reader should start at for ``patch``."""
    changed = diff_changed_lines(patch)
    if changed:
        return min(changed)
    for line in (patch or '').splitlines():
        match = _HUNK_START.match(line)
        if match:
            return int(match.group(1))
    return None


def line_count(text):
    if text is None:
        return None
    if not text:
        return 0
    return text.count("\n") + (0 if text.endswith("\n") else 1)


def normalized_text(text):
    return "\n".join(
        " ".join(line.split()) for line in str(text or "").splitlines())


def context_line_count(*, all_context, more_context, before, after):
    if all_context:
        return max(
            len(str(before or "").splitlines()),
            len(str(after or "").splitlines())) + 1
    return 10 if more_context else 3


def unified_patch(before, after, *, from_label, to_label, context):
    return "".join(difflib.unified_diff(
        before.splitlines(True),
        after.splitlines(True),
        fromfile=from_label,
        tofile=to_label,
        n=context,
    ))


def meta_text(revision, resolved):
    parts = []
    if revision.timestamp is not None:
        try:
            parts.append(time.strftime(
                "%H:%M:%S", time.localtime(revision.timestamp)))
        except (OSError, OverflowError, ValueError):
            pass
    if resolved.state != "current":
        parts.append(resolved.state.replace("_", " ").title())
    return " · ".join(parts)


def status_text(
    *,
    mode,
    resolved,
    patch=None,
    compare_label="",
    compare_error="",
    diff_change_count=0,
    current_truncated=False,
    encoding="",
    external=False,
    drift=False,
    error="",
):
    if mode == "changes":
        if compare_error:
            status = [compare_error]
        elif patch:
            changes = max(1, diff_change_count)
            added, deleted = diff_line_stats(patch)
            status = [
                f"{changes} change" + ("" if changes == 1 else "s"),
                f"+{added} −{deleted}",
            ]
            if compare_label:
                status.insert(0, f"vs {compare_label}")
        else:
            status = ["No textual differences" if compare_label
                      else "No textual changes"]
            if compare_label:
                status.append(f"vs {compare_label}")
    else:
        lines = line_count(resolved.text)
        if lines is None:
            status = ["Full text unavailable"]
        else:
            status = [f"{lines:,} line" + ("" if lines == 1 else "s")]
    if current_truncated:
        status.append("showing the first 4 MiB")
    if encoding and encoding not in ("utf-8", "utf-8-sig"):
        status.append(f"decoded as {encoding}")
    if external:
        status.append("outside the project")
    if drift:
        status.append("changed on disk since the latest snapshot")
    if error:
        status.append(error)
    return " · ".join(status)

"""Qt-free snapshot assembly for the read-only File Viewer.

This module owns the parts of opening a file that do not touch widgets: path
resolution, history projection, current-text loading, and drift detection. The
UI feature runs it on a worker thread so opening a file never blocks the event
loop.
"""

from __future__ import annotations

import difflib
import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from skynet.chat.file_revisions import (
    FileRevision,
    apply_unified_patch,
    build_file_history,
    normalize_revision_path,
    resolve_revision,
)
from skynet.platform.files import read_display_text_with_encoding


@dataclass(frozen=True)
class FileTarget:
    """A path resolved against one project root."""

    raw: str
    resolved: str
    display_path: str
    root: str
    inside: bool


@dataclass(frozen=True)
class FileSnapshot:
    """Everything the File Viewer needs to render one file state."""

    resolved: str
    display_path: str
    root: str
    inside: bool
    recorded_external: bool
    history: list[FileRevision]
    current_text: str | None
    current_truncated: bool
    error: str
    drift: bool
    revision_error: str = ""
    encoding: str = "utf-8"


def resolve_snapshot_root(chat: Mapping | None, default_root="") -> Path | None:
    """Return the project root for ``chat`` or ``None`` when none is selected.

    Files are never silently interpreted relative to the process directory; a
    relative path with no project root is rejected by :func:`prepare_file_target`.
    """
    value = (chat or {}).get("project_root") or default_root
    if not value:
        return None
    try:
        return Path(value).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def prepare_file_target(path, root) -> FileTarget | None:
    """Resolve ``path`` against ``root`` without reading the file."""
    raw = str(path or "").strip()
    if not raw:
        return None
    root_path = None
    if root:
        try:
            root_path = Path(root).expanduser().resolve()
        except (OSError, RuntimeError, ValueError):
            root_path = None
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        if root_path is None:
            return None
        candidate = root_path / candidate
    try:
        resolved = candidate.resolve()
    except (OSError, RuntimeError, ValueError):
        resolved = candidate
    if root_path is None:
        inside = False
        display_path = normalize_revision_path(
            str(resolved), "") or str(resolved)
    else:
        inside = resolved == root_path or root_path in resolved.parents
        display_path = normalize_revision_path(
            str(resolved), str(root_path)) or str(resolved)
    return FileTarget(
        raw=raw,
        resolved=str(resolved),
        display_path=display_path,
        root=str(root_path) if root_path is not None else "",
        inside=inside,
    )


def _revision_error(loader: Callable[[str], object] | None, chat_id: str) -> tuple[list, str]:
    if not callable(loader):
        return [], ""
    try:
        value = loader(chat_id) or []
    except Exception as exc:  # noqa: BLE001 - boundary: optional stored snapshots
        return [], str(exc)
    return value if isinstance(value, list) else [], ""


def _drift(stored, resolved: str, root: str, current_text: str | None,
           current_truncated: bool) -> bool:
    if current_text is None or current_truncated or not isinstance(stored, list):
        return False
    wanted = normalize_revision_path(resolved, root)
    latest_sha = ""
    latest_created = float("-inf")
    for item in stored:
        if not isinstance(item, dict):
            continue
        if normalize_revision_path(item.get("path"), root) != wanted:
            continue
        created = item.get("created")
        created = (created if isinstance(created, (int, float))
                   and not isinstance(created, bool) else 0.0)
        if created >= latest_created:
            latest_created = created
            latest_sha = str(item.get("after_sha") or "")
    if not latest_sha:
        return False
    return hashlib.sha256(current_text.encode("utf-8")).hexdigest() != latest_sha


def _recorded_text(revision, index, history, current_text):
    if revision.after_text is not None:
        return revision.after_text
    if revision.before_text is not None and revision.patch:
        try:
            return apply_unified_patch(revision.before_text, revision.patch)
        except ValueError:
            return None
    resolved = resolve_revision(history, index, current_text)
    if resolved.state in ("exact", "reconstructed"):
        return resolved.text
    return None


def _add_unrecorded_revision(history, current_text, display_path):
    """Add a synthetic revision when disk differs from the last recorded state."""
    if current_text is None or not history:
        return
    change_indexes = [
        index for index, revision in enumerate(history)
        if revision.source in ("local", "server", "stored")
    ]
    if not change_indexes:
        return
    revision = history[change_indexes[-1]]
    recorded = _recorded_text(
        revision, change_indexes[-1], history, current_text)
    if recorded is None or recorded == current_text:
        return
    patch = "".join(difflib.unified_diff(
        recorded.splitlines(True),
        current_text.splitlines(True),
        fromfile=f"{revision.label} (recorded)",
        tofile="Current on disk",
        n=3,
    ))
    if not patch:
        return
    unrecorded = FileRevision(
        key=f"unrecorded:{display_path}",
        path=display_path,
        operation="Unrecorded changes",
        patch=patch,
        after_text=current_text,
        source="unrecorded",
        external=revision.external,
        summary="Changed on disk after the last recorded revision.",
    )
    if history and history[-1].is_current:
        history.insert(len(history) - 1, unrecorded)
    else:
        history.append(unrecorded)


def build_file_snapshot(
    chat: Mapping | None,
    path,
    *,
    root,
    load_revisions: Callable[[str], object] | None = None,
    request_for_chat: Callable[[str], tuple] | None = None,
    server_values=None,
) -> FileSnapshot | None:
    """Collect one file snapshot without touching Qt widgets.

    ``chat`` is read as a plain mapping. Callers that run this on a worker
    thread should pass the current chat mapping and the already-resolved root.
    """
    chat = chat if isinstance(chat, Mapping) else {}
    chat_id = str(chat.get("id") or "")
    target = prepare_file_target(path, root)
    if target is None:
        return None

    if chat_id:
        stored, revision_error = _revision_error(load_revisions, chat_id)
        request_id, request = (None, None)
        if callable(request_for_chat):
            request_id, request = request_for_chat(chat_id)
    else:
        stored, revision_error = [], ""
        request_id, request = (None, None)
    history_chat = dict(chat)
    if target.root:
        history_chat["project_root"] = target.root
    history = build_file_history(
        history_chat,
        target.resolved,
        request=request,
        request_id=request_id,
        server_values=server_values,
        stored_revisions=stored,
    )
    recorded_external = any(item.external for item in history)

    current_text = None
    current_truncated = False
    encoding = ""
    error = ""
    resolved_path = Path(target.resolved)
    if resolved_path.is_file():
        try:
            current_text, current_truncated, encoding = (
                read_display_text_with_encoding(resolved_path))
        except (OSError, ValueError) as exc:
            error = str(exc)
    else:
        error = "The file is no longer available on disk."

    drift = _drift(
        stored, target.resolved, target.root, current_text,
        current_truncated)
    if drift:
        _add_unrecorded_revision(history, current_text, target.display_path)
    return FileSnapshot(
        resolved=target.resolved,
        display_path=target.display_path,
        root=target.root,
        inside=target.inside,
        recorded_external=recorded_external,
        history=history,
        current_text=current_text,
        current_truncated=current_truncated,
        error=error,
        drift=drift,
        revision_error=revision_error,
        encoding=encoding,
    )

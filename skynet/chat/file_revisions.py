"""Read-only file revision projection for File Viewer.

This module is deliberately Qt-free. It turns the same stored tool events that
feed the Inspector into an ordered list of file revisions, and resolves a
revision to full text when the current file plus the recorded patches make that
possible.

The projection is conservative: an unavailable or truncated patch never
produces guessed file content.
"""

from __future__ import annotations

import ntpath
import os
import posixpath
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from skynet.chat.inspection import ActivityEntry, build_activity, is_changed_file

_HUNK_RE = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@')
_CREATED_OPERATIONS = frozenset({'created', 'added', 'new', 'wrote'})
_CHANGE_SOURCES = frozenset({'local', 'server', 'stored', 'unrecorded'})


@dataclass(frozen=True)
class FileRevision:
    """One recorded file state, plus the current on-disk state."""

    key: str
    path: str
    turn_key: str = ""
    turn_index: int | None = None
    message_index: int | None = None
    event_id: str = ""
    timestamp: float | None = None
    operation: str = ""
    additions: int | None = None
    deletions: int | None = None
    patch: str = ""
    truncated: bool = False
    before_text: str | None = None
    after_text: str | None = None
    source: str = "local"
    external: bool = False
    summary: str = ""

    @property
    def label(self) -> str:
        if self.source == "disk":
            return "Current on disk"
        if self.source == "base":
            return "Before first change"
        if self.source == "stored":
            return self.operation or "Stored revision"
        if self.source == "unrecorded":
            return "Unrecorded changes"
        turn = (f"Turn {self.turn_index}" if self.turn_index is not None
                else "This turn")
        operation = self.operation or "Changed"
        return f"{turn} · {operation}"

    @property
    def is_current(self) -> bool:
        return self.source == "disk"

@dataclass(frozen=True)
class ResolvedRevision:
    """Result of resolving one revision, including why it is unavailable."""

    revision: FileRevision
    text: str | None
    state: str
    reason: str = ""


@dataclass
class _Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    old_lines: list[str] = field(default_factory=list)
    new_lines: list[str] = field(default_factory=list)


def _text(value):
    return value if isinstance(value, str) else ''


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _integer(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _is_absolute(value):
    drive, _remainder = ntpath.splitdrive(value)
    return bool(drive) or value.startswith('/')


def normalize_revision_path(path, project_root='') -> str:
    """Return a stable POSIX path for comparing events and files.

    Paths inside the project become relative. Absolute paths outside the project
    stay absolute so recorded external changes remain addressable.
    """
    raw = _text(path).strip().replace('\\', '/')
    if not raw:
        return ''
    raw = posixpath.normpath(raw)
    root_raw = _text(project_root).strip().replace('\\', '/')
    if not root_raw:
        return raw
    root = posixpath.normpath(root_raw)
    if not _is_absolute(raw) and _is_absolute(root):
        # Relative event paths are already the useful form.
        return raw
    root_key = os.path.normcase(root).rstrip('/')
    raw_key = os.path.normcase(raw)
    if raw_key == root_key:
        return ''
    prefix = root_key + '/'
    if raw_key.startswith(prefix):
        relative = raw[len(root_key) + 1:]
        return relative.lstrip('/')
    return raw


def _entry_operation(entry, metadata):
    operation = _text(metadata.get('operation')).strip()
    if operation:
        return operation
    status = _text(metadata.get('status')).strip().lower()
    if status == 'added':
        return 'Created'
    name = _text(entry.name).strip().lower()
    if name in ('write_file', 'write'):
        return 'Wrote'
    return 'Edited'


def _entry_patch(metadata):
    return _text(metadata.get('patch') or metadata.get('diff'))


def _entry_text(metadata, *keys):
    for key in keys:
        value = metadata.get(key)
        if isinstance(value, str):
            return value
    return None


def _entry_external(entry, path, project_root):
    if entry.metadata.get('external') is True:
        return True
    normalized = normalize_revision_path(path, project_root)
    return bool(normalized) and _is_absolute(normalized)


def _local_revision(entry, path, project_root, ordinal):
    metadata = entry.metadata if isinstance(entry.metadata, dict) else {}
    patch = _entry_patch(metadata)
    return FileRevision(
        key=f'local:{entry.key}',
        path=path,
        turn_key=entry.turn_key,
        turn_index=getattr(entry, 'turn_index', None) or ordinal,
        message_index=entry.message_index,
        event_id=_text(entry.event_id),
        timestamp=entry.finished or entry.started,
        operation=_entry_operation(entry, metadata),
        additions=_integer(metadata.get('additions')),
        deletions=_integer(metadata.get('deletions')),
        patch=patch,
        truncated=bool(metadata.get('truncated')),
        before_text=_entry_text(metadata, 'before_text', 'before'),
        after_text=_entry_text(metadata, 'after_text', 'after'),
        source='local',
        external=_entry_external(entry, path, project_root),
        summary=_text(metadata.get('summary')),
    )


def _server_revision(value, path, project_root, ordinal):
    patch = _text(value.get('patch') or value.get('diff'))
    operation = _text(value.get('operation') or value.get('summary'))
    state = _text(value.get('_event_state') or value.get('state')).replace('_', ' ')
    if not operation:
        operation = state.title() if state else 'Server change'
    return FileRevision(
        key=f'server:{ordinal}:{path}',
        path=path,
        event_id=_text(value.get('id') or value.get('event_id')),
        timestamp=_number(value.get('finished') or value.get('started')),
        operation=operation,
        additions=_integer(value.get('additions')),
        deletions=_integer(value.get('deletions')),
        patch=patch,
        truncated=bool(value.get('truncated') or value.get('more')),
        source='server',
        external=bool(value.get('external')) or _is_absolute(path),
        summary=_text(value.get('summary')),
    )


def _turn_index(turn, entry):
    index = getattr(turn, 'index', None)
    return index if isinstance(index, int) and not isinstance(index, bool) else None


def build_file_history(chat, path, *, request=None, request_id=None,
                       server_tasks=None, server_values=None,
                       stored_revisions=None) -> list[FileRevision]:
    """Build oldest-to-newest revisions for one file in a chat.

    ``ActivityEntry`` events are the canonical source for local changes. Server
    change rows from the Files tab can be supplied separately; duplicate
    ``(path, patch)`` pairs are suppressed so the same edit does not appear
    twice. ``stored_revisions`` are exact snapshots loaded from the revision
    store; they enrich matching events and recover revisions whose activity
    rows are no longer loaded.
    """
    chat = chat if isinstance(chat, dict) else {}
    root = _text(chat.get('project_root'))
    wanted = normalize_revision_path(path, root)
    if not wanted:
        return []

    turns = build_activity(
        chat, request=request, request_id=request_id,
        server_tasks=server_tasks)
    revisions: list[FileRevision] = []
    seen_patches: set[tuple[str, str]] = set()
    for turn in turns:
        for entry in turn.entries:
            if not isinstance(entry, ActivityEntry) or not is_changed_file(entry):
                continue
            target = normalize_revision_path(entry.target, root)
            if target != wanted:
                continue
            # ``ActivityEntry`` does not carry the turn object, so attach the
            # ordinal here without mutating the shared cached entry.
            revision = _local_revision(entry, target, root, _turn_index(turn, entry))
            revisions.append(revision)
            if revision.patch:
                seen_patches.add((target, revision.patch))

    server_values = server_values if isinstance(server_values, list) else []
    for ordinal, value in enumerate(server_values):
        if not isinstance(value, Mapping):
            continue
        target = normalize_revision_path(
            value.get('file') or value.get('path') or '', root)
        if target != wanted:
            continue
        revision = _server_revision(dict(value), target, root, ordinal)
        if revision.patch and (target, revision.patch) in seen_patches:
            continue
        revisions.append(revision)

    stored = [
        dict(item) for item in (stored_revisions or [])
        if isinstance(item, Mapping)
    ]
    stored_by_event = {}
    stored_extras = []
    used_stored = set()
    for item in stored:
        item_path = normalize_revision_path(item.get('path'), root)
        if item_path != wanted:
            continue
        event_id = _text(item.get('event_id'))
        before = item.get('before_text')
        after = item.get('after_text')
        if event_id:
            stored_by_event[event_id] = item
        stored_extras.append({
            'item': item,
            'event_id': event_id,
            'before': before if isinstance(before, str) else None,
            'after': after if isinstance(after, str) else None,
        })
    if stored_by_event:
        merged = []
        for revision in revisions:
            snapshot = stored_by_event.get(revision.event_id)
            if snapshot is None:
                merged.append(revision)
                continue
            used_stored.add(revision.event_id)
            before = snapshot.get('before_text')
            after = snapshot.get('after_text')
            merged.append(replace(
                revision,
                before_text=before if isinstance(before, str) else revision.before_text,
                after_text=after if isinstance(after, str) else revision.after_text,
                patch=_text(snapshot.get('patch')) or revision.patch,
                truncated=bool(revision.truncated or snapshot.get('truncated')),
                external=bool(revision.external or snapshot.get('external')),
            ))
        revisions = merged
    for item in stored_extras:
        event_id = item['event_id']
        if not event_id or event_id in used_stored:
            continue
        if any(revision.event_id == event_id for revision in revisions):
            continue
        raw = item['item']
        revisions.append(FileRevision(
            key=f'stored:{event_id}',
            path=wanted,
            turn_key=_text(raw.get('turn_key')),
            message_index=_integer(raw.get('message_index')),
            event_id=event_id,
            timestamp=_number(raw.get('created')),
            operation=_text(raw.get('operation')) or 'Stored revision',
            additions=_integer(raw.get('additions')),
            deletions=_integer(raw.get('deletions')),
            patch=_text(raw.get('patch')),
            truncated=bool(raw.get('truncated')),
            before_text=item['before'],
            after_text=item['after'],
            source='stored',
            external=bool(raw.get('external')),
        ))

    revisions.sort(key=lambda item: (
        item.timestamp is None, item.timestamp or 0.0, item.key))
    if revisions:
        first = revisions[0]
        before = first.before_text
        if before is not None:
            revisions.insert(0, FileRevision(
                key=f'base:{wanted}',
                path=wanted,
                operation='Before first change',
                after_text=before,
                source='base',
                external=first.external,
            ))
        elif first.operation.strip().lower() in _CREATED_OPERATIONS:
            revisions.insert(0, FileRevision(
                key=f'base:{wanted}',
                path=wanted,
                operation='Before first change',
                after_text='',
                source='base',
                external=first.external,
            ))

    revisions.append(FileRevision(
        key=f'disk:{wanted}',
        path=wanted,
        operation='Current',
        source='disk',
        external=any(item.external for item in revisions),
    ))
    return revisions


def _parse_hunks(patch):
    lines = patch.splitlines(keepends=True)
    hunks: list[_Hunk] = []
    index = 0
    while index < len(lines):
        match = _HUNK_RE.match(lines[index])
        if match is None:
            index += 1
            continue
        old_start = int(match.group(1))
        old_count = int(match.group(2) or 1)
        new_start = int(match.group(3))
        new_count = int(match.group(4) or 1)
        index += 1
        hunk = _Hunk(old_start, old_count, new_start, new_count)
        last_side = ''
        while index < len(lines) and _HUNK_RE.match(lines[index]) is None:
            line = lines[index]
            index += 1
            if line.startswith('\\'):
                # "No newline at end of file" applies only to the previous
                # body line, which may belong to the old side, the new side,
                # or both for a context line.
                targets = {
                    'both': (hunk.old_lines, hunk.new_lines),
                    'old': (hunk.old_lines,),
                    'new': (hunk.new_lines,),
                }.get(last_side, ())
                for values in targets:
                    if values:
                        values[-1] = values[-1].rstrip('\r\n')
                continue
            if not line:
                continue
            marker = line[0]
            body = line[1:]
            if marker == ' ':
                hunk.old_lines.append(body)
                hunk.new_lines.append(body)
                last_side = 'both'
            elif marker == '-':
                hunk.old_lines.append(body)
                last_side = 'old'
            elif marker == '+':
                hunk.new_lines.append(body)
                last_side = 'new'
            # File headers and diff metadata outside a hunk are ignored.
        if len(hunk.old_lines) != hunk.old_count or len(hunk.new_lines) != hunk.new_count:
            raise ValueError('The patch hunk line counts do not match.')
        hunks.append(hunk)
    return hunks


def _find_block(document, expected, start, limit=40):
    if not expected:
        return start if 0 <= start <= len(document) else None
    start = max(0, min(start, len(document)))
    if document[start:start + len(expected)] == expected:
        return start
    upper = min(len(document), start + limit + len(expected))
    for index in range(max(0, start - limit), upper):
        if document[index:index + len(expected)] == expected:
            return index
    return None


def _replace_block(document, start, expected, replacement):
    position = _find_block(document, expected, start)
    if position is None:
        raise ValueError('The patch does not match the current file contents.')
    document[position:position + len(expected)] = replacement


def _apply_hunks(text, hunks, *, reverse):
    document = text.splitlines(keepends=True)
    if reverse:
        for hunk in reversed(hunks):
            # Reverting a hunk targets the new-file side. When ``new_count`` is
            # 0 (a zero-context deletion hunk), ``new_start`` is the 1-based
            # line *before* the deletion boundary, so the 0-based insertion
            # index is ``new_start`` itself.
            start = (hunk.new_start if hunk.new_count == 0
                     else max(0, hunk.new_start - 1))
            _replace_block(document, start, hunk.new_lines, hunk.old_lines)
    else:
        delta = 0
        for hunk in hunks:
            start = (hunk.old_start + delta if hunk.old_count == 0
                     else hunk.old_start - 1 + delta)
            _replace_block(document, start, hunk.old_lines, hunk.new_lines)
            delta += len(hunk.new_lines) - len(hunk.old_lines)
    return ''.join(document)


def apply_unified_patch(text, patch, *, reverse=False) -> str:
    """Apply one unified patch, preserving line endings and final newlines.

    Raises ``ValueError`` with a human-readable reason when the patch is
    malformed, truncated, or does not match the supplied text.
    """
    text = text if isinstance(text, str) else ''
    patch = patch if isinstance(patch, str) else ''
    if not patch.strip():
        return text
    hunks = _parse_hunks(patch)
    if not hunks:
        return text
    return _apply_hunks(text, hunks, reverse=reverse)


def resolve_revision(history, index, current_text) -> ResolvedRevision:
    """Resolve one history entry to full text where possible."""
    history = history if isinstance(history, list) else []
    if not 0 <= index < len(history):
        return ResolvedRevision(FileRevision(key='', path=''), None,
                                'unavailable', 'The revision is no longer available.')
    revision = history[index]
    if revision.source == 'base':
        if revision.after_text is None:
            return ResolvedRevision(
                revision, None, 'unavailable',
                'The file existed before this conversation and no snapshot was recorded.')
        return ResolvedRevision(revision, revision.after_text, 'exact')
    if revision.source == 'disk':
        if current_text is None:
            return ResolvedRevision(
                revision, None, 'unavailable',
                'The file is no longer available on disk.')
        return ResolvedRevision(revision, current_text, 'current')
    if revision.after_text is not None:
        return ResolvedRevision(revision, revision.after_text, 'exact')
    if revision.source == 'stored' and not revision.patch:
        return ResolvedRevision(
            revision, None, 'unavailable',
            'The stored revision has no exact after snapshot and no patch.')
    if current_text is None:
        return ResolvedRevision(
            revision, None, 'unavailable',
            'The file is no longer available on disk.')

    later = [item for item in history[index + 1:]
             if item.source in _CHANGE_SOURCES]
    if any(item.truncated for item in later):
        return ResolvedRevision(
            revision, None, 'unavailable',
            'A later patch was truncated, so this revision cannot be reconstructed.')
    if any(not item.patch for item in later):
        return ResolvedRevision(
            revision, None, 'unavailable',
            'A later change has no patch, so this revision cannot be reconstructed.')

    text = current_text
    try:
        for item in reversed(later):
            text = apply_unified_patch(text, item.patch, reverse=True)
    except ValueError as exc:
        return ResolvedRevision(
            revision, None, 'unavailable',
            f'This revision could not be reconstructed: {exc}')
    return ResolvedRevision(
        revision, text, 'reconstructed',
        'Reconstructed by reversing the recorded patches from the current file.')

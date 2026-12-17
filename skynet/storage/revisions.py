"""Persisted exact file revisions for File Viewer.

Snapshots are kept outside the conversation payload so chat rows stay small and
history limits cannot silently truncate the exact before/after content. Blobs
are content-addressed and zlib-compressed; the revision rows reference them.
"""

from __future__ import annotations

import hashlib
import time
import zlib
from collections.abc import Mapping

from skynet.domain.chat_data import tool_events_for_message
from skynet.platform.files import MAX_REVISION_SNAPSHOT_BYTES
from skynet.tools import is_successful_change

MAX_SNAPSHOT_BYTES = MAX_REVISION_SNAPSHOT_BYTES
MAX_REVISIONS_PER_FILE = 100
MAX_BLOB_BYTES_PER_CHAT = 32 * 1024 * 1024
MAX_PATCH_BYTES = 131072


def _text(value):
    return value if isinstance(value, str) else ''


def _integer(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _safe_snapshot_text(value):
    if not isinstance(value, str):
        return None
    if '\x00' in value:
        return None
    if len(value.encode('utf-8')) > MAX_SNAPSHOT_BYTES:
        return None
    return value


def _safe_sha(value):
    if not isinstance(value, str):
        return None
    value = value.strip().lower()
    if len(value) != 64:
        return None
    try:
        int(value, 16)
    except ValueError:
        return None
    return value


def _store_blob(connection, text, created):
    encoded = text.encode('utf-8')
    if len(encoded) > MAX_SNAPSHOT_BYTES:
        return None
    sha = hashlib.sha256(encoded).hexdigest()
    connection.execute(
        "INSERT OR IGNORE INTO file_revision_blobs"
        " (sha256, zlib_data, raw_bytes, created) VALUES (?, ?, ?, ?)",
        (sha, zlib.compress(encoded, 9), len(encoded), float(created)),
    )
    return sha


def _load_blob(value, max_bytes=MAX_SNAPSHOT_BYTES):
    if not isinstance(value, (bytes, bytearray, memoryview)):
        return None
    limit = max(0, int(max_bytes))
    try:
        decompressor = zlib.decompressobj()
        data = decompressor.decompress(bytes(value), limit + 1)
        if len(data) > limit or decompressor.unconsumed_tail:
            return None
        remaining = limit - len(data)
        tail = decompressor.flush(remaining + 1)
        if len(tail) > remaining or not decompressor.eof:
            return None
        return (data + tail).decode('utf-8')
    except (zlib.error, UnicodeDecodeError, ValueError):
        return None


def _rows(connection, sql, parameters=()):
    cursor = connection.execute(sql, parameters)
    columns = [item[0] for item in cursor.description or ()]
    return [dict(zip(columns, row, strict=False)) for row in cursor]


def _snapshot_values(event):
    value = event.get('revision_snapshot')
    if not isinstance(value, Mapping):
        return None, None, None, None
    return (
        _safe_snapshot_text(value.get('before')),
        _safe_snapshot_text(value.get('after')),
        _safe_sha(value.get('before_sha')),
        _safe_sha(value.get('after_sha')),
    )


def _is_file_change(event):
    if not isinstance(event, dict):
        return False
    metadata = event.get('metadata')
    metadata = metadata if isinstance(metadata, dict) else {}
    name = _text(event.get('name'))
    if name == 'patch':
        return False
    kind = _text(event.get('kind'))
    if kind != 'file_edit' and name not in (
            'write_file', 'edit_file', 'write', 'edit'):
        return False
    return is_successful_change(metadata, _text(event.get('state')))


def _revision_identity(event, message_index, name, path):
    return _text(event.get('id') or event.get('call_id')) or (
        f"message:{message_index}:{name}:{path}:{_text(event.get('started'))}")


def record_message_revisions(connection, chat_id, messages, *,
                             project_root='', now=None, start_index=0) -> int:
    """Record exact snapshots from one or more message dictionaries.

    The transient ``revision_snapshot`` key is always removed from the event,
    even when it is unusable, so it cannot reach the persisted chat payload.
    Returns the number of revision rows touched.
    """
    chat_id = _text(chat_id)
    if not chat_id or not isinstance(messages, list):
        return 0
    touched = 0
    for message_index, message in enumerate(messages, start=int(start_index)):
        if not isinstance(message, dict):
            continue
        for event in tool_events_for_message(message):
            if not isinstance(event, dict):
                continue
            snapshot = event.pop('revision_snapshot', None)
            if not _is_file_change(event):
                continue
            before, after, before_sha_hint, after_sha_hint = _snapshot_values(
                {'revision_snapshot': snapshot})
            if (before is None and after is None
                    and before_sha_hint is None and after_sha_hint is None):
                continue
            metadata = event.get('metadata')
            metadata = metadata if isinstance(metadata, dict) else {}
            name = _text(event.get('name'))
            path = _text(
                metadata.get('file') or metadata.get('path')
                or (event.get('arguments') or {}).get('path'))
            if not path:
                continue
            created = _number(event.get('finished')) or _number(event.get('started'))
            created = created if created is not None else (
                float(now) if isinstance(now, (int, float)) else time.time())
            before_sha = (
                _store_blob(connection, before, created)
                if before is not None else before_sha_hint)
            after_sha = (
                _store_blob(connection, after, created)
                if after is not None else after_sha_hint)
            if before_sha is None and after_sha is None:
                continue
            patch = _text(metadata.get('patch') or metadata.get('diff'))
            if len(patch.encode('utf-8')) > MAX_PATCH_BYTES:
                patch = patch.encode('utf-8')[:MAX_PATCH_BYTES].decode('utf-8', 'ignore')
            connection.execute(
                "INSERT INTO file_revisions"
                " (chat_id, path, event_id, turn_key, message_index, created,"
                "  operation, additions, deletions, truncated, external,"
                "  before_sha, after_sha, patch)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(chat_id, event_id) DO UPDATE SET"
                " path=excluded.path, turn_key=excluded.turn_key,"
                " message_index=excluded.message_index, created=excluded.created,"
                " operation=excluded.operation, additions=excluded.additions,"
                " deletions=excluded.deletions, truncated=excluded.truncated,"
                " external=excluded.external, before_sha=excluded.before_sha,"
                " after_sha=excluded.after_sha, patch=excluded.patch",
                (
                    chat_id,
                    path,
                    _revision_identity(event, message_index, name, path),
                    f'message:{message_index}',
                    message_index,
                    float(created),
                    _text(metadata.get('operation')),
                    _integer(metadata.get('additions')),
                    _integer(metadata.get('deletions')),
                    1 if metadata.get('truncated') else 0,
                    1 if metadata.get('external') else 0,
                    before_sha,
                    after_sha,
                    patch,
                ),
            )
            touched += 1
    return touched


def record_chat_revisions(connection, chat_id, messages, *,
                          project_root='', now=None, start_index=0) -> int:
    """Record snapshots and apply the per-chat retention policy."""
    touched = record_message_revisions(
        connection, chat_id, messages, project_root=project_root, now=now,
        start_index=start_index)
    if touched:
        prune_chat_revisions(connection, chat_id)
    return touched


def load_revisions(connection, chat_id, path=None) -> list[dict]:
    """Load stored revisions, including decompressed exact snapshots."""
    chat_id = _text(chat_id)
    if not chat_id:
        return []
    sql = (
        "SELECT r.id, r.chat_id, r.path, r.event_id, r.turn_key,"
        " r.message_index, r.created, r.operation, r.additions, r.deletions,"
        " r.truncated, r.external, r.before_sha, r.after_sha, r.patch,"
        " b_before.zlib_data AS before_data,"
        " b_after.zlib_data AS after_data"
        " FROM file_revisions r"
        " LEFT JOIN file_revision_blobs b_before"
        "   ON b_before.sha256 = r.before_sha"
        " LEFT JOIN file_revision_blobs b_after"
        "   ON b_after.sha256 = r.after_sha"
        " WHERE r.chat_id = ?"
    )
    parameters = [chat_id]
    if isinstance(path, str) and path:
        sql += " AND r.path = ?"
        parameters.append(path)
    sql += " ORDER BY r.created ASC, r.id ASC"
    revisions = []
    for row in _rows(connection, sql, parameters):
        row['before_text'] = _load_blob(row.pop('before_data'))
        row['after_text'] = _load_blob(row.pop('after_data'))
        row['truncated'] = bool(row.get('truncated'))
        row['external'] = bool(row.get('external'))
        revisions.append(row)
    return revisions


def _delete_unreferenced_blobs(connection):
    connection.execute(
        "DELETE FROM file_revision_blobs WHERE sha256 NOT IN ("
        " SELECT before_sha FROM file_revisions WHERE before_sha IS NOT NULL"
        " UNION"
        " SELECT after_sha FROM file_revisions WHERE after_sha IS NOT NULL"
        ")"
    )


def prune_chat_revisions(connection, chat_id) -> int:
    """Trim per-file history and keep the snapshot budget bounded."""
    chat_id = _text(chat_id)
    if not chat_id:
        return 0
    rows = _rows(
        connection,
        "SELECT id, path, before_sha, after_sha, created FROM file_revisions"
        " WHERE chat_id = ? ORDER BY created DESC, id DESC",
        (chat_id,),
    )
    keep: list[int] = []
    counts: dict[str, int] = {}
    for row in rows:
        path = _text(row.get('path'))
        count = counts.get(path, 0)
        if count < MAX_REVISIONS_PER_FILE:
            keep.append(int(row['id']))
            counts[path] = count + 1
    keep_set = set(keep)
    removed = [int(row['id']) for row in rows if int(row['id']) not in keep_set]
    if removed:
        connection.executemany(
            "DELETE FROM file_revisions WHERE id = ?",
            [(identifier,) for identifier in removed],
        )

    rows = _rows(
        connection,
        "SELECT id, path, before_sha, after_sha, created FROM file_revisions"
        " WHERE chat_id = ? ORDER BY created DESC, id DESC",
        (chat_id,),
    )
    if not rows:
        _delete_unreferenced_blobs(connection)
        return len(removed)

    newest: dict[str, int] = {}
    for row in rows:
        newest.setdefault(_text(row.get('path')), int(row['id']))

    shas = {
        value for row in rows
        for value in (row.get('before_sha'), row.get('after_sha'))
        if isinstance(value, str) and value
    }
    sizes = {}
    if shas:
        sorted_shas = sorted(shas)
        for start in range(0, len(sorted_shas), 500):
            chunk = sorted_shas[start:start + 500]
            placeholders = ','.join('?' for _ in chunk)
            for row in _rows(
                    connection,
                    f"SELECT sha256, raw_bytes FROM file_revision_blobs"
                    f" WHERE sha256 IN ({placeholders})",
                    tuple(chunk)):
                sizes[_text(row.get('sha256'))] = int(row.get('raw_bytes') or 0)
    refs: dict[str, int] = {}
    for row in rows:
        for value in (row.get('before_sha'), row.get('after_sha')):
            if isinstance(value, str) and value:
                refs[value] = refs.get(value, 0) + 1
    total = sum(sizes.values())
    if total > MAX_BLOB_BYTES_PER_CHAT:
        for row in sorted(rows, key=lambda item: (
                item.get('created') or 0.0, int(item['id']))):
            if total <= MAX_BLOB_BYTES_PER_CHAT:
                break
            identifier = int(row['id'])
            if newest.get(_text(row.get('path'))) == identifier:
                continue
            for value in (row.get('before_sha'), row.get('after_sha')):
                if not isinstance(value, str) or not value:
                    continue
                refs[value] = refs.get(value, 0) - 1
                if refs[value] <= 0:
                    refs.pop(value, None)
                    total -= sizes.get(value, 0)
            connection.execute(
                "DELETE FROM file_revisions WHERE id = ?", (identifier,))
            removed.append(identifier)

    _delete_unreferenced_blobs(connection)
    return len(removed)


def delete_chat_revisions(connection, chat_id) -> int:
    """Delete one chat's revision rows and any now-unreferenced blobs."""
    chat_id = _text(chat_id)
    if not chat_id:
        return 0
    cursor = connection.execute(
        "DELETE FROM file_revisions WHERE chat_id = ?", (chat_id,))
    _delete_unreferenced_blobs(connection)
    return max(cursor.rowcount, 0)


def delete_all_revisions(connection) -> None:
    """Delete every revision row and blob for a history clear."""
    connection.execute("DELETE FROM file_revisions")
    connection.execute("DELETE FROM file_revision_blobs")

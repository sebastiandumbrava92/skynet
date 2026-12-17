"""Explicit bounded file snapshots and private UTF-8 output."""

import hashlib
import os
from pathlib import Path

MAX_CONTEXT_BYTES = 262144
MAX_CONTEXT_FILES = 20
MAX_VIEW_BYTES = 4 * 1024 * 1024
MAX_REVISION_SNAPSHOT_BYTES = 262144


def revision_snapshot(before, after) -> dict | None:
    """Build the bounded before/after payload stored for exact revisions.

    Either side may be ``None`` when the source could not be read. A side whose
    text exceeds the snapshot limit is omitted so it is never mistaken for an
    exact version, but its SHA-256 is still recorded when available. That keeps
    drift detection working for large files that cannot store a full snapshot.
    """
    values = {}
    for key, value in (('before', before), ('after', after)):
        if value is None:
            continue
        if not isinstance(value, str):
            return None
        if '\x00' in value:
            return None
        encoded = value.encode('utf-8')
        values[f'{key}_sha'] = hashlib.sha256(encoded).hexdigest()
        if len(encoded) <= MAX_REVISION_SNAPSHOT_BYTES:
            values[key] = value
    return values or None


def read_text_file(path):
    """Read a regular UTF-8 file within the shared 256 KiB limit."""
    if not path.is_file():
        raise ValueError('Reading requires a regular file.')
    with path.open('rb') as stream:
        content = stream.read(MAX_CONTEXT_BYTES + 1)
    if len(content) > MAX_CONTEXT_BYTES:
        raise ValueError('File exceeds the 256 KiB read limit.')
    return content.decode('utf-8')


def read_display_text(path, max_bytes=MAX_VIEW_BYTES):
    """Read a text file for the read-only viewer.

    Returns ``(text, truncated)``. Unlike :func:`read_text_file`, this is a
    display path: it allows larger files, reports truncation, and rejects
    binary content instead of trying to decode it. A truncated read may end in
    the middle of a UTF-8 sequence, so replacement decoding is used only in
    that case.
    """
    text, truncated, _encoding = read_display_text_with_encoding(
        path, max_bytes)
    return text, truncated


def read_display_text_with_encoding(path, max_bytes=MAX_VIEW_BYTES):
    """Read display text and report the encoding used to decode it."""
    path = Path(path)
    if not path.is_file():
        raise ValueError('The file is no longer available.')
    try:
        with path.open('rb') as stream:
            content = stream.read(max_bytes + 1)
    except OSError as exc:
        raise ValueError(f'The file could not be read: {exc}') from exc
    if not content:
        return '', False, 'utf-8'
    truncated = len(content) > max_bytes
    if truncated:
        content = content[:max_bytes]
    errors = 'replace' if truncated else 'strict'
    if content.startswith((b'\xff\xfe', b'\xfe\xff')):
        return (
            content.decode('utf-16', errors),
            truncated,
            'utf-16',
        )
    if content.startswith(b'\xef\xbb\xbf'):
        return (
            content.decode('utf-8-sig', errors),
            truncated,
            'utf-8-sig',
        )
    if b'\x00' in content:
        raise ValueError('This looks like a binary file and cannot be shown as text.')
    try:
        return content.decode('utf-8', errors), truncated, 'utf-8'
    except UnicodeDecodeError:
        try:
            return content.decode('cp1252', 'replace'), truncated, 'cp1252'
        except UnicodeDecodeError as fallback_exc:  # pragma: no cover
            raise ValueError('This file is not valid UTF-8 text.') from fallback_exc


def context_snapshot(root, paths, *, confined=True):
    """Read explicit UTF-8 snapshots; optionally confine them to a project."""
    root = Path(root or Path.cwd()).expanduser().resolve()
    if not root.is_dir():
        raise ValueError('Choose an existing project folder first.')
    files = []
    seen = set()
    total = 0
    for value in paths:
        path = Path(value)
        if not path.is_absolute():
            path = root / path
        path = path.resolve()
        if confined and root not in path.parents:
            raise ValueError(f'{path.name} is outside the project folder.')
        relative = path.relative_to(root).as_posix() if root in path.parents else path.as_posix()
        if relative in seen:
            continue
        content = read_text_file(path)
        if '\x00' in content:
            raise ValueError(f'{relative} is not a text file.')
        total += len(content.encode('utf-8'))
        if total > MAX_CONTEXT_BYTES:
            raise ValueError('Selected files exceed the combined 256 KiB limit.')
        files.append({'path': relative, 'content': content})
        seen.add(relative)
        if len(files) > MAX_CONTEXT_FILES:
            raise ValueError(f'Select at most {MAX_CONTEXT_FILES} files.')
    return files



def context_files_metadata(files):
    """Return small, JSON-safe attachment metadata for persisted drafts."""
    result = []
    for item in files if isinstance(files, list) else ():
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            continue
        entry = {"path": item["path"]}
        content = item.get("content")
        if isinstance(content, str):
            entry["size"] = len(content.encode("utf-8"))
        elif isinstance(item.get("size"), int) and not isinstance(item.get("size"), bool):
            entry["size"] = item["size"]
        result.append(entry)
        if len(result) >= MAX_CONTEXT_FILES:
            break
    return result



def restore_context_files(root, files):
    """Re-read attachment contents from path-only draft metadata.

    Missing or unreadable files are skipped and reported so a restored draft
    never prevents the application from starting.
    """
    restored: list[dict] = []
    warnings = []
    total = 0
    base = Path(root or Path.cwd())
    for entry in files if isinstance(files, list) else ():
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            continue
        path = entry["path"]
        try:
            snapshot = context_snapshot(base, [path], confined=False)
        except (OSError, UnicodeError, ValueError) as exc:
            warnings.append(f"{Path(path).name}: {exc}")
            continue
        if not snapshot:
            continue
        item = snapshot[0]
        size = len(item.get("content", "").encode("utf-8"))
        total += size
        if total > MAX_CONTEXT_BYTES:
            warnings.append("Restored attachments exceed the combined 256 KiB limit.")
            break
        expected = entry.get("size")
        if (isinstance(expected, int) and not isinstance(expected, bool)
                and expected >= 0 and expected != size):
            warnings.append(f"{Path(path).name} changed since it was attached.")
        if len(restored) >= MAX_CONTEXT_FILES:
            warnings.append("Restored attachments exceed the 20-file limit.")
            break
        restored.append(item)
    return restored, warnings



def write_private_text(path, text):
    """Atomically write a UTF-8 text file readable only by the current user.

    Exports can contain pasted credentials or tool output. Writing through a
    private sibling temp file with fsync and atomic replacement avoids leaving
    truncated files on mid-write failure.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        f'.{path.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp')
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL
             | getattr(os, 'O_BINARY', 0))
    fd = os.open(temporary, flags, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except Exception:  # boundary: best-effort
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def write_private_lines(path, lines):
    """Atomically write an iterable of UTF-8 lines as a private file.

    The destination is replaced only after every line is written. If the
    iterable yields nothing, no file is created and an existing destination
    is left untouched. Returns the number of lines written.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        f'.{path.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp')
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL
             | getattr(os, 'O_BINARY', 0))
    fd = os.open(temporary, flags, 0o600)
    count = 0
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as stream:
            for line in lines:
                stream.write(line)
                count += 1
            stream.flush()
            os.fsync(stream.fileno())
        if not count:
            os.unlink(temporary)
            return 0
        os.replace(temporary, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return count
    except Exception:  # boundary: best-effort
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


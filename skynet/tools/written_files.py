"""Pure projection of conversation tool events into written-file entries.

The feed is intentionally derived from canonical tool events rather than the
filesystem. Widgets and chat lifecycle code consume this module; no Qt imports
belong here so the projection can be tested without a display.
"""

import ntpath
import os
import posixpath
from collections.abc import Mapping

from skynet.domain.changes import is_successful_change
from skynet.domain.chat_data import tool_events_for_message
from skynet.domain.tool_kinds import tool_event_kind

_INTEGER_TYPES = (int,)


def _metadata(event):
    value = event.get('metadata') if isinstance(event, dict) else None
    return value if isinstance(value, dict) else {}


def _integer(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _root_text(project_root):
    value = project_root if isinstance(project_root, str) else ''
    value = value.replace('\\', '/')
    if not value:
        return ''
    value = posixpath.normpath(value)
    if value == '.':
        return ''
    if value != '/' and value.endswith('/'):
        value = value.rstrip('/')
    return value


def _is_absolute(value):
    drive, _remainder = ntpath.splitdrive(value)
    return bool(drive) or value.startswith('/')


def _same_root(left, right):
    left = _root_text(left)
    right = _root_text(right)
    if not left or not right:
        return True
    return os.path.normcase(left) == os.path.normcase(right)


def normalize_feed_path(project_root, raw_path):
    """Return a safe project-relative POSIX path, or an empty string.

    The check is lexical. It never stats the filesystem or follows symlinks;
    activation validates the target again before opening anything.
    """
    raw = raw_path.strip() if isinstance(raw_path, str) else ''
    if not raw or '\x00' in raw:
        return ''
    root = _root_text(project_root)
    value = raw.replace('\\', '/')
    if _is_absolute(value):
        if not root:
            return ''
        candidate = posixpath.normpath(value)
        root_key = os.path.normcase(root)
        candidate_key = os.path.normcase(candidate)
        if candidate_key == root_key:
            return ''
        if root_key == '/':
            prefix_length = 1
        else:
            # On Windows normcase turns '/' into '\\', so derive the prefix
            # from the normalized root rather than assuming a slash separator.
            normalized_root = root_key.rstrip('/\\')
            separator = root_key[len(normalized_root):]
            prefix = normalized_root + (separator or os.sep)
            if not candidate_key.startswith(prefix):
                return ''
            prefix_length = len(prefix)
        relative = candidate[prefix_length:]
        relative = relative.lstrip('/\\')
        return relative if relative and relative not in ('.', '..') else ''
    candidate = posixpath.normpath(value)
    if candidate in ('', '.', '..') or candidate.startswith('../'):
        return ''
    if candidate.startswith('//'):
        return ''
    return candidate


def event_is_successful_change(event):
    if not isinstance(event, dict):
        return False
    name = event.get('name') if isinstance(event.get('name'), str) else ''
    if name == 'patch':
        # Multi-file patch paths are not projected yet; an empty or incidental
        # path would produce a misleading card.
        return False
    kind = event.get('kind')
    if not (isinstance(kind, str) and kind):
        kind = tool_event_kind(name)
    if kind != 'file_edit':
        return False
    return is_successful_change(_metadata(event), event.get('state'))


def _operation(event, metadata):
    operation = metadata.get('operation')
    if isinstance(operation, str) and operation.strip():
        return operation.strip()
    if metadata.get('status') == 'added' and metadata.get('changed') is not False:
        return 'Created'
    name = event.get('name') if isinstance(event.get('name'), str) else ''
    if name in ('write', 'edit', 'write_file', 'edit_file'):
        return 'Edited'
    return 'Changed'


def build_entry(event, project_root, sequence=0):
    """Convert one successful file-change event into a feed entry."""
    if not event_is_successful_change(event):
        return None
    metadata = _metadata(event)
    raw_path = metadata.get('file') or metadata.get('path')
    path = normalize_feed_path(project_root, raw_path)
    if not path:
        return None
    additions = _integer(metadata.get('additions'))
    deletions = _integer(metadata.get('deletions'))
    return {
        'path': path,
        'name': posixpath.basename(path),
        'operation': _operation(event, metadata),
        'additions': additions,
        'deletions': deletions,
        'finished': _number(event.get('finished')),
        'event_id': str(event.get('id') or ''),
        'sequence': int(sequence),
    }


class WrittenFilesModel:
    """Incremental deduplicating projection for one conversation."""

    def __init__(self):
        self.chat_id = ''
        self.project_root = ''
        self._entries = {}
        self._seen_event_ids = set()
        self._sequence = 0

    def clear(self):
        self.chat_id = ''
        self.project_root = ''
        self._entries = {}
        self._seen_event_ids = set()
        self._sequence = 0

    def reset(self, chat, active_request=None):
        """Rebuild from stored messages plus the current request, if any."""
        self.clear()
        chat = chat if isinstance(chat, dict) else {}
        self.chat_id = str(chat.get('id') or '')
        self.project_root = chat.get('project_root') or ''
        messages = chat.get('messages')
        window = getattr(messages, "window", None)
        if callable(window):
            total = len(messages)
            messages = window(max(0, total - 128), total)
        for message in messages if isinstance(messages, list) else []:
            if not isinstance(message, dict):
                continue
            for event in tool_events_for_message(message):
                self.apply(event)
        # Live requests are TurnRecord mappings, not plain dicts. Accepting only
        # dict here drops in-flight file changes when a chat is re-synced (for
        # example, when switching away and back while a turn is streaming).
        request = active_request if isinstance(active_request, Mapping) else None
        if request and (not self.chat_id or request.get('chat_id') in (None, self.chat_id)):
            events = request.get('tool_events')
            for event in events if isinstance(events, list) else []:
                self.apply(event)
        return self.entries()

    def apply(self, event, project_root=None):
        """Apply one event; return the updated entry or ``None`` if ignored."""
        if project_root is not None:
            self.project_root = project_root
        if not event_is_successful_change(event):
            return None
        event_root = event.get('project_root')
        if event_root and self.project_root and not _same_root(event_root, self.project_root):
            return None
        event_id = str(event.get('id') or '')
        if event_id and event_id in self._seen_event_ids:
            return None
        entry = build_entry(event, self.project_root, self._sequence + 1)
        if entry is None:
            return None
        if event_id:
            self._seen_event_ids.add(event_id)
        self._sequence += 1
        entry['sequence'] = self._sequence
        self._entries[entry['path']] = entry
        return entry

    def entries(self):
        """Newest successful change first."""
        return sorted(self._entries.values(),
                      key=lambda entry: (entry.get('sequence', 0), entry.get('path', '')),
                      reverse=True)

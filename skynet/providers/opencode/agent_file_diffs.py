"""File path resolution and diff metadata helpers for OpenCodeAgentWorker."""

from __future__ import annotations

import difflib
from pathlib import Path

from skynet.platform.files import revision_snapshot
from skynet.tools import MAX_FILE_BYTES, _clip_patch, _diff_stats


class OpenCodeFileDiffMixin:
    """Resolve tool file paths and compute bounded before/after diffs."""

    def _content_text(self, content):
        if not isinstance(content, list):
            return str(content or '')
        parts = []
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get('type') == 'text' and isinstance(item.get('text'), str):
                parts.append(item['text'])
            elif item.get('type') == 'file':
                parts.append(f"[file: {item.get('name') or item.get('uri', '')}]")
        return '\n'.join(parts)

    def _tool_path(self, arguments):
        for key in ('path', 'filePath', 'file'):
            value = arguments.get(key)
            if isinstance(value, str) and value:
                return value
        return ''

    def _resolve_path(self, value):
        if not value:
            return None
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = Path(self.project_root) / path
        try:
            return path.resolve()
        except (OSError, RuntimeError):
            return path

    def _confined_path(self, value):
        """Resolve an event path only when it is inside the project root.

        OpenCode supplies paths in event metadata. They are untrusted data and
        must not be allowed to turn a diff card into a local file read.
        """
        path = self._resolve_path(value)
        if path is None:
            return None
        try:
            root = Path(self.project_root).expanduser().resolve()
            if path == root or root not in path.parents:
                return None
        except (OSError, RuntimeError, ValueError):
            return None
        return path

    def _relative_path(self, value):
        path = self._resolve_path(value)
        if path is None:
            return ''
        try:
            root = Path(self.project_root).resolve()
            if root in path.parents:
                return path.relative_to(root).as_posix()
        except (OSError, RuntimeError, ValueError):
            pass
        return str(path)

    def _capture_before(self, call_id, name, arguments):
        if name not in ('write', 'edit') or call_id in self._before_files:
            return
        path = self._confined_path(self._tool_path(arguments))
        if path is None or not path.is_file():
            return
        try:
            if path.stat().st_size <= MAX_FILE_BYTES:
                self._before_files[call_id] = path.read_text(encoding='utf-8')
            else:
                # Record that the file existed even though its contents were
                # not available for a full diff. None is not the same as a
                # missing file.
                self._before_files[call_id] = None
        except (OSError, UnicodeError):
            self._before_files[call_id] = None

    def _external_file_metadata(self, name, arguments, reported):
        """Describe external changes from event data without reading local files."""
        path = self._relative_path(self._tool_path(arguments))
        result = {
            'file': path, 'external': bool(path), 'status': 'modified',
            'operation': 'Wrote' if name == 'write' else 'Edited',
            'patch': '', 'changed': True, 'truncated': True,
        }
        patch = reported.get('diff') or reported.get('patch')
        summary = ''
        if not isinstance(patch, str) or not patch:
            file_diff = reported.get('filediff')
            file_diff = file_diff if isinstance(file_diff, dict) else {}
            before, after = file_diff.get('before'), file_diff.get('after')
            if not (isinstance(before, str) and isinstance(after, str)):
                before, after = arguments.get('oldString'), arguments.get('newString')
                if isinstance(before, str) and isinstance(after, str):
                    summary = 'Diff shows the replacement text supplied to OpenCode.'
                elif name == 'write' and isinstance(arguments.get('content'), str):
                    before, after = '', arguments['content']
                    summary = 'Written content; prior file contents were not supplied by OpenCode.'
                else:
                    before = after = None
            if isinstance(before, str) and isinstance(after, str):
                patch = ''.join(difflib.unified_diff(
                    before.splitlines(True), after.splitlines(True),
                    fromfile=path, tofile=path))
                result['changed'] = before != after
                result['truncated'] = False
            else:
                patch = arguments.get('patchText') if name == 'patch' else ''
        else:
            result['truncated'] = False
        if isinstance(patch, str) and patch:
            result['additions'], result['deletions'] = _diff_stats(patch)
            result['patch'], clipped = _clip_patch(patch)
            result['truncated'] = clipped
        elif result['changed'] is False:
            summary = 'No textual changes.'
        elif not summary:
            summary = ('OpenCode completed this file operation outside the project root, '
                       'but did not supply a textual diff.')
        if summary:
            result['summary'] = summary
        return result, None

    def _file_diff_metadata(self, call_id, name, arguments, reported=None):
        path = self._confined_path(self._tool_path(arguments))
        if path is None:
            self._before_files.pop(call_id, None)
            return self._external_file_metadata(name, arguments, reported or {})
        relative = self._relative_path(self._tool_path(arguments))
        existed = call_id in self._before_files
        before = self._before_files.pop(call_id, None)
        after = None
        if path is not None:
            try:
                if path.is_file() and path.stat().st_size <= MAX_FILE_BYTES:
                    after = path.read_text(encoding='utf-8')
            except (OSError, UnicodeError):
                after = None
        if after is None and name == 'write' and isinstance(arguments.get('content'), str):
            after = arguments['content']
        if name == 'patch':
            patch = arguments.get('patchText')
            if isinstance(patch, str):
                additions, deletions = _diff_stats(patch)
                clipped, truncated = _clip_patch(patch)
                return {'file': relative, 'status': 'modified', 'operation': 'Patched',
                        'patch': clipped, 'additions': additions, 'deletions': deletions,
                        'truncated': truncated}, None
        if after is None:
            return {'file': relative, 'status': 'modified' if existed or name == 'edit' else 'added',
                    'operation': 'Edited' if name == 'edit' else 'Wrote',
                    'patch': '', 'truncated': True, 'changed': True,
                    'summary': 'OpenCode completed the file operation, but the diff could not be reconstructed.'}, None
        if existed and before is None:
            return {'file': relative, 'status': 'modified',
                    'operation': 'Replaced' if name == 'write' else 'Edited',
                    'patch': '', 'truncated': True, 'changed': True,
                    'summary': 'OpenCode completed the file operation, but the prior contents were not available for a full diff.'}, revision_snapshot(None, after)
        before_text = before or ''
        diff = ''.join(difflib.unified_diff(
            before_text.splitlines(True), after.splitlines(True),
            fromfile=relative, tofile=relative))
        additions, deletions = _diff_stats(diff)
        patch, truncated = _clip_patch(diff)
        return {
            'file': relative,
            'status': 'added' if not existed else 'modified',
            'operation': 'Created' if not existed else 'Edited',
            'patch': patch,
            'additions': additions,
            'deletions': deletions,
            'before_bytes': len(before_text.encode('utf-8')),
            'after_bytes': len(after.encode('utf-8')),
            'truncated': truncated,
            'changed': before_text != after,
        }, revision_snapshot(before_text if existed else '', after)


"""Validated project tools with configurable approval for writes and commands."""
import base64
import copy
import difflib
import fnmatch
import hashlib
import json
import mimetypes
import os
import shutil
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path

from skynet.platform.files import read_text_file, revision_snapshot
from skynet.platform.tasks import spawn
from skynet.tools.schemas import (
    MAX_FILE_BYTES as MAX_FILE_BYTES,
)
from skynet.tools.schemas import (
    MAX_OUTPUT_BYTES as MAX_OUTPUT_BYTES,
)
from skynet.tools.schemas import (
    MAX_PATCH_BYTES as MAX_PATCH_BYTES,
)
from skynet.tools.schemas import (
    TOOL_EVENT_KINDS as TOOL_EVENT_KINDS,
)
from skynet.tools.schemas import (
    TOOL_SCHEMAS as TOOL_SCHEMAS,
)
from skynet.tools.schemas import (
    tool_event_kind as tool_event_kind,
)


def _diff_stats(patch):
    additions = 0
    deletions = 0
    in_hunk = False
    for line in patch.splitlines():
        if line.startswith('@@'):
            in_hunk = True
            continue
        if not in_hunk and line.startswith(('--- ', '+++ ')):
            continue
        if line.startswith('+'):
            additions += 1
        elif line.startswith('-'):
            deletions += 1
    return additions, deletions


def _clip_patch(patch):
    encoded = patch.encode('utf-8')
    if len(encoded) <= MAX_PATCH_BYTES:
        return patch, False
    clipped = encoded[:MAX_PATCH_BYTES].decode('utf-8', 'ignore')
    if '\n' in clipped:
        clipped = clipped.rsplit('\n', 1)[0]
    return clipped + '\n[Diff truncated; full patch exceeded 128 KiB.]', True


READ_ONLY_TOOL_NAMES = frozenset({
    'list_files', 'read_file', 'search_text', 'directory_tree', 'file_info',
})


class ToolRuntime:
    def __init__(self, root, stop_event, policy=None, approve=None, report=None,
                 *, external_tools=(), include_project_tools=True):
        self.root = Path(root).expanduser().resolve() if root else None
        self.stop = stop_event
        self.policy = dict(policy or {})
        self.approve = approve
        self.report = report or (lambda event: None)
        self._process_lock = threading.Lock()
        self._processes: set[subprocess.Popen] = set()
        self._denied_lock = threading.Lock()
        self._denied_actions = set()
        self._local = threading.local()
        self.include_project_tools = bool(include_project_tools)
        self._external = {}
        for provider in tuple(external_tools or ()):
            if provider is None:
                continue
            for definition in provider.definitions():
                function = definition.get('function') if isinstance(definition, dict) else None
                name = function.get('name') if isinstance(function, dict) else None
                if isinstance(name, str) and name:
                    self._external[name] = (provider, definition)

    def _provider_for(self, name):
        entry = self._external.get(name)
        return entry[0] if entry is not None else None

    @property
    def _scan_truncated(self):
        return bool(getattr(self._local, 'scan_truncated', False))

    @_scan_truncated.setter
    def _scan_truncated(self, value):
        self._local.scan_truncated = bool(value)

    def is_read_only(self, name):
        """Return whether a built-in tool only reads project state."""
        return (
            self.include_project_tools
            and name in READ_ONLY_TOOL_NAMES
            and name not in self._external
            and self.allowed(name)
        )

    def definitions(self):
        definitions = []
        scoped = bool(self.policy.get('scoped_edits', True))
        if self.include_project_tools:
            for tool in TOOL_SCHEMAS:
                name = tool['function']['name']
                if not self.allowed(name):
                    continue
                if not scoped and name in ('write_file', 'edit_file'):
                    tool = copy.deepcopy(tool)
                    function = tool['function']
                    function['description'] += (' File paths may be absolute or outside the project root'
                                                ' because edit scoping is disabled.')
                    function['parameters']['properties']['path']['description'] = (
                        'Project-relative or absolute file path')
                definitions.append(tool)
        for name, (_provider, definition) in self._external.items():
            if self.allowed(name):
                definitions.append(copy.deepcopy(definition))
        return definitions

    def allowed(self, name):
        if name in self.policy.get('disabled_tools', []):
            return False
        if name in self._external:
            return True
        if not self.include_project_tools:
            return False
        if name in ('write_file', 'edit_file'):
            return bool(self.policy.get('file_changes', True))
        if name == 'run_command':
            return bool(self.policy.get('commands', True))
        return name in ('list_files', 'read_file', 'search_text', 'directory_tree', 'file_info')

    def scoped_edits(self):
        return bool(self.policy.get('scoped_edits', True))

    def _validate_value(self, key, value, field):
        kind = field.get('type')
        if kind == 'array':
            if not isinstance(value, list):
                raise ValueError(f'{key} must be an array.')
            if len(value) < field.get('minItems', 0):
                raise ValueError(f'{key} must have at least {field["minItems"]} items.')
            if 'maxItems' in field and len(value) > field['maxItems']:
                raise ValueError(f'{key} must have at most {field["maxItems"]} items.')
            item_field = field.get('items') if isinstance(field.get('items'), dict) else {}
            if item_field:
                for index, item in enumerate(value):
                    self._validate_value(f'{key}[{index}]', item, item_field)
            return
        valid = (kind == 'string' and isinstance(value, str) or kind == 'boolean' and isinstance(value, bool)
                 or kind == 'integer' and isinstance(value, int) and not isinstance(value, bool))
        if not valid:
            raise ValueError(f'{key} must be a {kind}.')
        if 'enum' in field and value not in field['enum']:
            raise ValueError(f'{key} must be one of: ' + ', '.join(field['enum']))
        if isinstance(value, str) and len(value) > field.get('maxLength', MAX_FILE_BYTES):
            raise ValueError(f'{key} is too long.')
        if kind == 'integer':
            minimum = field.get('minimum')
            maximum = field.get('maximum')
            if minimum is not None and value < minimum or maximum is not None and value > maximum:
                raise ValueError(f'{key} must be between {minimum} and {maximum}.')

    def validate(self, name, arguments):
        if name in self._external:
            spec = self._external[name][1]['function']['parameters']
        elif self.include_project_tools:
            spec = next((t['function']['parameters'] for t in TOOL_SCHEMAS if t['function']['name'] == name), None)
        else:
            spec = None
        if spec is None or not self.allowed(name):
            raise ValueError(f'Unknown or disabled tool: {name}')
        if not isinstance(arguments, dict):
            raise TypeError('Tool arguments must be a JSON object.')
        if set(arguments) - set(spec['properties']):
            raise ValueError('Unexpected arguments: ' + ', '.join(sorted(set(arguments) - set(spec['properties']))))
        if any(key not in arguments for key in spec['required']):
            raise ValueError('Required arguments: ' + ', '.join(spec['required']))
        for key, value in arguments.items():
            self._validate_value(key, value, spec['properties'][key])

    def path(self, relative):
        if self.root is None or not self.root.is_dir():
            raise ValueError('Choose an existing project root before using tools.')
        if not relative or Path(relative).is_absolute():
            raise ValueError('Use a nonempty project-relative path.')
        target = (self.root / relative).resolve()
        if target == self.root or self.root not in target.parents:
            raise ValueError('Path is outside the configured project root or refers to the root directory.')
        return target

    def edit_path(self, value):
        """Resolve a write/edit target, honoring the project edit-scope setting."""
        if self.scoped_edits():
            return self.path(value)
        if self.root is None or not self.root.is_dir():
            raise ValueError('Choose an existing project root before using tools.')
        if not isinstance(value, str):
            raise TypeError('Use a nonempty path.')
        raw = value.strip()
        if not raw or '\x00' in raw:
            raise ValueError('Use a nonempty path.')
        candidate = Path(raw).expanduser()
        target = (candidate if candidate.is_absolute() else self.root / candidate).resolve()
        if target == self.root:
            raise ValueError('Path refers to the project root directory.')
        return target

    def outside_root(self, path):
        return self.root is None or path == self.root or self.root not in path.parents

    def scope(self, relative='.', *, directory=False):
        if self.root is None or not self.root.is_dir():
            raise ValueError('Choose an existing project root before using tools.')
        target = self.root if relative == '.' else self.path(relative)
        if not target.exists():
            raise ValueError('The requested path does not exist.')
        if directory and not target.is_dir():
            raise ValueError('The requested path must be a directory.')
        return target

    @staticmethod
    def read(path):
        return read_text_file(path)

    def files(self, pattern, include_directories=False, *, base=None, include_hidden=True, max_depth=None):
        if self.root is None or not self.root.is_dir():
            raise ValueError('Choose an existing project root before using tools.')
        if Path(pattern).is_absolute() or '..' in Path(pattern).parts:
            raise ValueError('Pattern must stay inside the project root.')
        visited = 0
        self._scan_truncated = False
        base = base or self.root
        for directory, dirs, files in os.walk(base, followlinks=False):
            visited += 1
            if self.stop.is_set() or visited > 20000:
                self._scan_truncated = True
                return
            dirs[:] = sorted(d for d in dirs if d not in {'.git', '.venv', 'venv', 'node_modules', '__pycache__'}
                             and not Path(directory, d).is_symlink() and (include_hidden or not d.startswith('.')))
            if max_depth is not None and len(Path(directory).relative_to(base).parts) >= max_depth:
                if dirs or files:
                    self._scan_truncated = True
                dirs[:] = []
                continue
            for name in sorted(files + dirs if include_directories else files):
                visited += 1
                if self.stop.is_set() or visited > 20000:
                    self._scan_truncated = True
                    return
                if not include_hidden and name.startswith('.'):
                    continue
                path = Path(directory, name)
                if path.is_symlink() or not (path.is_file() or include_directories and path.is_dir()):
                    continue
                relative = path.relative_to(base).as_posix()
                if (pattern in ('*', '**/*') or fnmatch.fnmatch(relative, pattern) or Path(relative).match(pattern)
                        or pattern.startswith('**/') and fnmatch.fnmatch(relative, pattern[3:])):
                    yield path

    def _search_with_ripgrep(self, arguments, executable, query, base, limit,
                             context_lines, matches, context):
        command = [executable, '--no-config', '--json', '--color=never', '--no-messages',
                   '--no-ignore-parent', '--max-filesize', str(MAX_FILE_BYTES),
                   '--max-count', str(limit + 1), '--context', str(context_lines)]
        if arguments.get('literal', True):
            command.append('--fixed-strings')
        command.append('--case-sensitive' if arguments.get('case_sensitive', False) else '--ignore-case')
        if arguments.get('include_hidden', True):
            command.append('--hidden')
        if arguments.get('pattern'):
            command += ['--glob', arguments['pattern']]
        for excluded in ('.git', '.venv', 'venv', 'node_modules', '__pycache__'):
            command += ['--glob', f'!**/{excluded}/**']
        command += ['--regexp', query, '--', str(base)]
        response = self.run_command(
            {'command': command, 'timeout_seconds': 30, 'max_output_bytes': 4 * 1024 * 1024},
            shell=False,
        )
        # ripgrep uses exit 1 for a successful search with no matches.
        if response.get('error') and not (response['exit_code'] == 1
                and response['error'] == 'Command exited with a nonzero status.'):
            raise ValueError(response['error'] + '\n' + response['output'][:4000])
        truncated = response['truncated']

        def text_field(value):
            if 'text' in value:
                return value['text']
            return base64.b64decode(value.get('bytes', '')).decode('utf-8', 'replace')

        for line in response['output'].splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                truncated = True
                continue
            kind, data = record.get('type'), record.get('data', {})
            if kind not in ('match', 'context'):
                continue
            path = Path(text_field(data['path']))
            relative = path.relative_to(self.root).as_posix()
            entry = {'path': relative, 'line': data['line_number'],
                     'text': text_field(data['lines']).rstrip('\r\n')[:2000]}
            if kind == 'match':
                if len(matches) >= limit:
                    truncated = True
                    break
                matches.append(entry)
            else:
                context.append(entry)
        return truncated

    def _search_with_python(self, arguments, query, base, limit, context_lines,
                            matches, context):
        if not arguments.get('literal', True):
            raise ValueError('Regex search requires ripgrep (rg) on PATH. Install it or use literal=true.')
        candidates = ([base] if base.is_file() else self.files(arguments.get('pattern') or '**/*',
                      base=base, include_hidden=arguments.get('include_hidden', True)))
        needle = query if arguments.get('case_sensitive', False) else query.casefold()
        scanned = 0
        truncated = False
        self._scan_truncated = False
        for path in candidates:
            if self.stop.is_set():
                raise InterruptedError('Search cancelled.')
            scanned += 1
            if scanned > 2000:
                truncated = True
                break
            try:
                lines = self.read(path).splitlines()
            except (OSError, UnicodeError, ValueError):
                continue
            for index, text in enumerate(lines):
                haystack = text if arguments.get('case_sensitive', False) else text.casefold()
                if needle not in haystack:
                    continue
                if len(matches) >= limit:
                    truncated = True
                    break
                relative = path.relative_to(self.root).as_posix()
                matches.append({'path': relative, 'line': index + 1, 'text': text[:2000]})
                for neighbor in range(max(0, index - context_lines), min(len(lines), index + context_lines + 1)):
                    if neighbor != index:
                        context.append({'path': relative, 'line': neighbor + 1, 'text': lines[neighbor][:2000]})
            if truncated:
                break
        truncated = truncated or getattr(self, '_scan_truncated', False)
        return truncated

    @staticmethod
    def _search_result(mode, matches, context, context_lines, truncated, executable):
        counts = {}
        for match in matches:
            counts[match['path']] = counts.get(match['path'], 0) + 1
        result = {'truncated': truncated, 'engine': 'ripgrep' if executable else 'python',
                  'output_mode': mode}
        if mode == 'files':
            result['files'] = sorted(counts)
        elif mode == 'count':
            result['counts'] = [{'path': path, 'count': count} for path, count in sorted(counts.items())]
            result['total_matches'] = len(matches)
        else:
            result['matches'] = matches
            if context_lines:
                matched = {(match['path'], match['line']) for match in matches}
                unique = {(entry['path'], entry['line']): entry for entry in context
                          if (entry['path'], entry['line']) not in matched}
                result['context'] = list(unique.values())
        return result

    def search_text(self, arguments):
        query = arguments['query']
        if not query:
            raise ValueError('Search query cannot be empty.')
        base = self.scope(arguments.get('path', '.'))
        limit = arguments.get('max_results', 200)
        context_lines = arguments.get('context_lines', 0)
        mode = arguments.get('output_mode', 'content')
        matches, context = [], []
        executable = shutil.which('rg')
        if executable:
            truncated = self._search_with_ripgrep(
                arguments, executable, query, base, limit, context_lines,
                matches, context)
        else:
            truncated = self._search_with_python(
                arguments, query, base, limit, context_lines, matches, context)
        return self._search_result(
            mode, matches, context, context_lines, truncated, executable)

    def _run_tool(self, name, arguments, event):
        provider = self._provider_for(name)
        if provider is not None:
            return provider.execute(name, arguments, call_id=str(event.get('id') or ''))
        if name == 'list_files':
            base = self.scope(arguments.get('path', '.'), directory=True)
            offset, limit = arguments.get('offset', 0), arguments.get('limit', 500)
            found = []
            more = False
            for index, path in enumerate(self.files(arguments.get('pattern') or '**/*', base=base,
                                                   include_hidden=arguments.get('include_hidden', True))):
                if index < offset:
                    continue
                if len(found) >= limit:
                    more = True
                    break
                found.append(path.relative_to(self.root).as_posix())
            return {'files': found, 'truncated': more or self._scan_truncated,
                    'next_offset': offset + len(found) if more else None}
        if name == 'read_file':
            result = self.read(self.path(arguments['path']))
            start = arguments.get('start_line', 1)
            end = arguments.get('end_line', 1000000)
            if end < start:
                raise ValueError('end_line must be at least start_line.')
            lines = result.splitlines(True)[start - 1:end]
            return ''.join(f'{number}: {line}' for number, line in enumerate(lines, start)) if arguments.get('line_numbers') else ''.join(lines)
        if name == 'search_text':
            return self.search_text(arguments)
        if name == 'directory_tree':
            base = self.scope(arguments.get('path', '.'), directory=True)
            entries = set()
            depth = arguments.get('max_depth', 4)
            offset, limit = arguments.get('offset', 0), arguments.get('limit', 500)
            for path in self.files(arguments.get('pattern') or '**/*', include_directories=True, base=base,
                                   include_hidden=arguments.get('include_hidden', True), max_depth=depth):
                parts = path.relative_to(base).parts
                for index in range(1, len(parts) + 1):
                    entry = '/'.join(parts[:index]) + ('/' if index < len(parts) or path.is_dir() else '')
                    entries.add(entry)
            more = len(entries) > offset + limit
            # Collect the bounded traversal before sorting so pages share one order.
            ordered = sorted(entries, key=lambda entry: tuple(entry.rstrip('/').split('/')))
            return {'files': ordered[offset:offset + limit], 'base_path': base.relative_to(self.root).as_posix(),
                    'truncated': more or self._scan_truncated,
                    'next_offset': offset + limit if more else None}
        if name == 'file_info':
            path = self.scope(arguments['path'])
            info = path.stat()
            result = {'path': path.relative_to(self.root).as_posix(),
                      'kind': 'directory' if path.is_dir() else 'file',
                      'size_bytes': info.st_size, 'modified_at': info.st_mtime,
                      'permissions': oct(info.st_mode & 0o777),
                      'media_type': mimetypes.guess_type(path.name)[0] if path.is_file() else None}
            if arguments.get('sha256'):
                if not path.is_file():
                    raise ValueError('Hashing requires a regular file.')
                with path.open('rb') as stream:
                    data = stream.read(MAX_FILE_BYTES + 1)
                if len(data) > MAX_FILE_BYTES:
                    raise ValueError('Hashing is limited to files up to 256 KiB.')
                result['sha256'] = hashlib.sha256(data).hexdigest()
            return result
        if name in ('write_file', 'edit_file'):
            return self.change_file(name, arguments, event)
        if self.root is None or not self.root.is_dir():
            raise ValueError('Choose an existing project root before running commands.')
        cwd = self.scope(arguments.get('cwd', '.'), directory=True)
        timeout = min(arguments.get('timeout_seconds', 120),
                      int(self.policy.get('command_timeout', 120)))
        event['metadata'] = {
            'command': arguments['command'],
            'cwd': str(cwd),
            'timeout_seconds': timeout,
        }
        proposal = dict(event, state='awaiting_approval', project_root=str(self.root),
                        preview=arguments['command'], warning='This command runs on your computer with your user permissions. It can access files outside the project root.')
        self.require_approval(proposal)
        self.report(dict(event, state='running'))
        if self.scope(arguments.get('cwd', '.'), directory=True) != cwd:
            raise ValueError('Working directory changed while approval was pending.')

        def progress(text, is_truncated):
            metadata = dict(event.get('metadata') or {})
            metadata['output'] = text
            metadata['truncated'] = is_truncated
            self.report(dict(event, state='running', metadata=metadata))

        return self.run_command(arguments, progress=progress)

    def _update_event_metadata(self, name, arguments, result, event):
        if name in self._external and isinstance(result, dict):
            metadata = {}
            for key in ('chat_id', 'title', 'state', 'phase', 'outcome',
                        'needs', 'label', 'opened', 'stopped', 'timed_out',
                        'terminal', 'blocked', 'deduplicated', 'accepted'):
                value = result.get(key)
                if isinstance(value, (str, bool, int, float)) and value not in ('', None):
                    metadata[key] = value
            rows = result.get('results')
            if isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict):
                chat_id = rows[0].get('chat_id')
                if isinstance(chat_id, str) and chat_id:
                    metadata.setdefault('chat_id', chat_id)
            if metadata:
                event.setdefault('metadata', {}).update(metadata)
            return
        if name == 'list_files' and isinstance(result, dict):
            event['metadata'] = {
                'pattern': arguments.get('pattern') or '**/*',
                'file_count': len(result.get('files') or []),
                'truncated': bool(result.get('truncated')),
            }
        elif name == 'read_file' and isinstance(result, str):
            event['metadata'] = {
                'file': arguments['path'],
                'start_line': arguments.get('start_line'),
                'end_line': arguments.get('end_line'),
                'bytes': len(result.encode('utf-8')),
                'lines': len(result.splitlines()),
            }
        elif name == 'search_text' and isinstance(result, dict):
            event['metadata'] = {
                'query': arguments['query'],
                'pattern': arguments.get('pattern') or '**/*',
                'match_count': (result.get('total_matches') if 'total_matches' in result
                                else len(result.get('matches') or result.get('files') or [])),
                'engine': result.get('engine'),
                'output_mode': result.get('output_mode'),
                'truncated': bool(result.get('truncated')),
            }
        elif name == 'run_command' and isinstance(result, dict):
            event.setdefault('metadata', {}).update({
                'output': result.get('output', ''),
                'exit_code': result.get('exit_code'),
                'truncated': bool(result.get('truncated')),
                'duration_ms': round((time.time() - event['started']) * 1000),
            })
            if result.get('error'):
                event['metadata']['error'] = result['error']

    def _clamp_tool_output(self, name, arguments, result, event):
        output = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
        if len(output.encode('utf-8')) > MAX_OUTPUT_BYTES:
            if isinstance(result, str):
                output = output.encode('utf-8')[:MAX_OUTPUT_BYTES].decode('utf-8', 'ignore') + '\n[Tool output truncated; request a narrower range.]'
            else:
                result['truncated'] = True
                for key in ('patch', 'preview'):
                    if isinstance(result.get(key), str):
                        result[key] = result[key].encode('utf-8')[:MAX_OUTPUT_BYTES // 4].decode('utf-8', 'ignore')
                if isinstance(result.get('output'), str):
                    result['output'] = result['output'].encode('utf-8')[:MAX_OUTPUT_BYTES - 4096].decode('utf-8', 'ignore')
                file_count_before = len(result.get('files') or [])
                for field in ('matches', 'files', 'context', 'counts'):
                    if isinstance(result.get(field), list):
                        while len(json.dumps(result, ensure_ascii=False).encode('utf-8')) > MAX_OUTPUT_BYTES and result[field]:
                            result[field] = result[field][:len(result[field]) // 2]
                if name in ('list_files', 'directory_tree') and len(result['files']) < file_count_before:
                    result['next_offset'] = arguments.get('offset', 0) + len(result['files'])
                if name == 'search_text' and 'counts' in result:
                    result['total_matches'] = sum(entry['count'] for entry in result['counts'])
                output = json.dumps(result, ensure_ascii=False)
                while len(output.encode('utf-8')) > MAX_OUTPUT_BYTES:
                    key = max((key for key in result if isinstance(result[key], str)),
                              key=lambda key: len(result[key]), default=None)
                    if key is None or not result[key]:
                        break
                    result[key] = result[key][:len(result[key]) // 2]
                    output = json.dumps(result, ensure_ascii=False)
                while len(output.encode('utf-8')) > MAX_OUTPUT_BYTES:
                    lists = [key for key in result
                             if isinstance(result.get(key), list) and result[key]]
                    if not lists:
                        break
                    key = max(lists, key=lambda item: len(result[item]))
                    result[key] = result[key][:max(1, len(result[key]) // 2)]
                    output = json.dumps(result, ensure_ascii=False)
                if len(output.encode('utf-8')) > MAX_OUTPUT_BYTES:
                    output = output.encode('utf-8')[:MAX_OUTPUT_BYTES].decode('utf-8', 'ignore')
            metadata = event.setdefault('metadata', {})
            metadata['truncated'] = True
            if name == 'run_command' and isinstance(result, dict) and isinstance(result.get('output'), str):
                metadata['output'] = result['output']
        return output

    def execute(self, name, arguments, call_id=''):
        event = {
            'version': 1,
            'kind': tool_event_kind(name),
            'id': call_id,
            'name': name,
            'arguments': arguments,
            'state': 'running',
            'started': time.time(),
            'project_root': str(self.root) if self.root else '',
            'metadata': {},
        }
        self.report(dict(event))
        try:
            self.validate(name, arguments)
            if self.stop.is_set():
                raise InterruptedError('Tool execution cancelled.')
            result = self._run_tool(name, arguments, event)
            self._update_event_metadata(name, arguments, result, event)
            output = self._clamp_tool_output(name, arguments, result, event)
            changed = (isinstance(result, dict)
                       and result.get('changed') is True)
            state = ('completed' if changed or not self.stop.is_set()
                     else 'cancelled')
            if (state != 'cancelled' and isinstance(result, dict)
                    and result.get('error')):
                state = 'failed'
        except PermissionError as exc:
            payload = {'error': str(exc), 'denied': True}
            code = getattr(exc, 'code', '')
            if isinstance(code, str) and code:
                payload['code'] = code
            output = json.dumps(payload); state = 'denied'
        except InterruptedError as exc:
            payload = {'error': str(exc), 'cancelled': True}
            code = getattr(exc, 'code', '')
            if isinstance(code, str) and code:
                payload['code'] = code
            output = json.dumps(payload); state = 'cancelled'
        except Exception as exc:  # noqa: BLE001 - boundary: surface failure without crashing
            payload = {'error': str(exc)}
            code = getattr(exc, 'code', '')
            if isinstance(code, str) and code:
                payload['code'] = code
            output = json.dumps(payload); state = 'failed'
        self.report(dict(event, state=state, output=output, finished=time.time()))
        return output

    def _approval_action_key(self, proposal):
        name = proposal.get('name')
        arguments = proposal.get('arguments')
        if not isinstance(arguments, dict):
            return json.dumps([name, arguments], sort_keys=True, ensure_ascii=False)
        metadata = proposal.get('metadata') or {}
        if name == 'run_command':
            command = arguments.get('command')
            normalized_cmd = command.strip() if isinstance(command, str) else command
            cwd = metadata.get('cwd')
            if not cwd:
                try:
                    cwd = str(self.scope(arguments.get('cwd', '.'), directory=True))
                except Exception:  # noqa: BLE001
                    cwd = arguments.get('cwd', '.')
            canonical = {'command': normalized_cmd, 'cwd': cwd}
        elif name in ('write_file', 'edit_file'):
            raw_path = arguments.get('path', '')
            try:
                resolved_path = str(self.edit_path(raw_path))
            except Exception:  # noqa: BLE001
                resolved_path = metadata.get('path') or raw_path
            if name == 'write_file':
                canonical = {
                    'path': resolved_path,
                    'content': arguments.get('content', ''),
                    'create_only': bool(arguments.get('create_only', False)),
                }
            else:
                canonical = {
                    'path': resolved_path,
                    'old_text': arguments.get('old_text', ''),
                    'new_text': arguments.get('new_text', ''),
                    'replace_all': bool(arguments.get('replace_all', False)),
                }
        else:
            canonical = arguments
        return json.dumps([name, canonical], sort_keys=True, ensure_ascii=False)

    def require_approval(self, proposal):
        action = self._approval_action_key(proposal)
        with self._denied_lock:
            already_denied = action in self._denied_actions
        if already_denied:
            raise PermissionError(
                'This action was already denied during this response. '
                'Wait for a new user instruction.'
            )
        if self.stop.is_set():
            raise InterruptedError('Tool execution cancelled.')
        if not self.policy.get('require_approval', True):
            return
        is_external = bool((proposal.get('metadata') or {}).get('external'))
        if not is_external and proposal.get('name') in (self.policy.get('allowed_tools') or []):
            return
        proposal = dict(proposal)
        proposal['metadata'] = dict(proposal.get('metadata') or {})
        self.report(proposal)
        if self.approve is None or not self.approve(proposal):
            if self.stop.is_set():
                raise InterruptedError('Tool execution cancelled.')
            with self._denied_lock:
                self._denied_actions.add(action)
            raise PermissionError(
                'User denied this action. Do not retry it without a new user instruction.'
            )
        if self.stop.is_set():
            raise InterruptedError('Tool execution cancelled.')

    def _read_change_source(self, name, path, existed):
        before = ''
        before_stat = None
        before_readable = True
        if existed:
            try:
                before = self.read(path)
            except ValueError:
                if name == 'edit_file':
                    raise
                # A binary or oversized file can still be replaced by write_file,
                # but the approval preview cannot include its full contents.
                before_readable = False
                before_stat = path.stat()
        return before, before_stat, before_readable

    def _compute_change_after(self, name, arguments, before, existed,
                              before_readable):
        expected = arguments.get('expected_sha256')
        if expected is not None and (
                not existed or not before_readable or len(expected) != 64
                or hashlib.sha256(before.encode('utf-8')).hexdigest() != expected.lower()):
            raise ValueError('expected_sha256 does not match the existing file. Read it again before editing.')
        if name == 'edit_file':
            old = arguments['old_text']
            if not old:
                raise ValueError('old_text cannot be empty.')
            count = before.count(old)
            if 'expected_replacements' in arguments and count != arguments['expected_replacements']:
                raise ValueError(f'Expected {arguments["expected_replacements"]} replacements, found {count}.')
            if count == 0 or count > 1 and not arguments.get('replace_all', False):
                raise ValueError(f'old_text matches {count} times. Provide an exact unique match or set replace_all.')
            after = before.replace(old, arguments['new_text'], -1 if arguments.get('replace_all') else 1)
        else:
            after = arguments['content']
        after_bytes = len(after.encode('utf-8'))
        if after_bytes > MAX_FILE_BYTES:
            raise ValueError('New file content exceeds 256 KiB.')
        return after, after_bytes

    def _change_preview(self, arguments, display_path, outside, existed,
                        before, before_stat, before_readable, after,
                        after_bytes):
        status = 'added' if not existed else 'modified'
        metadata = {
            'file': display_path,
            'path': display_path,
            'status': status,
            'external': outside,
            'changed': True,
            'before_bytes': (before_stat.st_size if before_stat is not None
                             else len(before.encode('utf-8'))),
            'after_bytes': after_bytes,
            'truncated': False,
        }
        if existed and before_readable and after == before:
            metadata.update({'changed': False, 'operation': 'No changes',
                             'patch': '', 'additions': 0, 'deletions': 0})
            early = {'path': display_path,
                     'bytes_written': 0 if arguments.get('dry_run') else after_bytes,
                     'changed': False,
                     'dry_run': bool(arguments.get('dry_run')),
                     'would_change': False}
            return metadata, '', early
        if existed and before_readable:
            diff = ''.join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                             fromfile=display_path, tofile=display_path))
            additions, deletions = _diff_stats(diff)
            patch, truncated = _clip_patch(diff)
            metadata.update({'operation': 'Edited', 'patch': patch,
                             'additions': additions, 'deletions': deletions,
                             'truncated': truncated})
        elif existed:
            diff = (f'Replace existing file {display_path}.\n'
                    f'Current size: {before_stat.st_size:,} bytes; contents were not read '
                    '(binary or over the 256 KiB review limit).\n'
                    f'New size: {after_bytes:,} bytes.')
            metadata.update({
                'operation': 'Replaced',
                'patch': '',
                'summary': diff,
                'additions': None,
                'deletions': None,
                'truncated': True,
                'unavailable_reason': 'Contents were not read (binary or over the 256 KiB review limit).',
            })
        else:
            diff = ''.join(difflib.unified_diff([], after.splitlines(True),
                                                fromfile=display_path,
                                                tofile=display_path))
            additions, deletions = _diff_stats(diff)
            patch, truncated = _clip_patch(diff)
            metadata.update({'operation': 'Created', 'patch': patch,
                             'additions': additions, 'deletions': deletions,
                             'truncated': truncated})
        return metadata, diff, None

    def _apply_change(self, arguments, path, outside, existed, before,
                      before_stat, before_readable, after, display_path,
                      diff, event):
        if arguments.get('dry_run'):
            metadata = event['metadata']
            metadata['changed'] = False
            metadata['operation'] = 'Preview'
            return {'path': display_path, 'dry_run': True, 'changed': False,
                    'would_change': True, 'patch': metadata.get('patch', ''),
                    'preview': diff, 'truncated': metadata.get('truncated', False)}
        proposal = dict(event, state='awaiting_approval', project_root=str(self.root),
                        preview=diff or '(No text changes)')
        if outside:
            proposal['warning'] = (
                f'This file is outside the project folder: {display_path}. '
                'Approve it only if you intend to change a file outside the project.')
        self.require_approval(proposal)
        self.report(dict(event, state='running'))
        if self.edit_path(arguments['path']) != path or path.exists() != existed:
            raise ValueError('File changed while approval was pending. Read it again before retrying.')
        if existed:
            if before_readable:
                if self.read(path) != before:
                    raise ValueError('File changed while approval was pending. Read it again before retrying.')
            else:
                current = path.stat()
                if (current.st_size, current.st_mtime_ns) != (before_stat.st_size, before_stat.st_mtime_ns):
                    raise ValueError('File changed while approval was pending. Read it again before retrying.')
        path.parent.mkdir(parents=True, exist_ok=True)
        if self.edit_path(arguments['path']) != path:
            raise ValueError('File path changed during execution.')
        temp_name = f'.skynet-{uuid.uuid4().hex}'
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
        use_dir_fd = (
            os.name == 'posix'
            and hasattr(os, 'O_DIRECTORY')
            and os.replace in os.supports_dir_fd
            and os.unlink in os.supports_dir_fd
        )
        if use_dir_fd:
            dir_flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, 'O_NOFOLLOW', 0)
            dir_fd = os.open(path.parent, dir_flags)
            created = False
            try:
                if not os.path.samefile(dir_fd, self.edit_path(arguments['path']).parent):
                    raise ValueError('File path changed during execution.')
                if existed:
                    target_stat = os.stat(path.name, dir_fd=dir_fd, follow_symlinks=False)
                    if self.scoped_edits() and (target_stat.st_mode & 0o170000) == 0o120000:
                        raise ValueError('File path changed during execution.')
                fd = os.open(temp_name, flags, 0o600, dir_fd=dir_fd)
                created = True
                with os.fdopen(fd, 'w', encoding='utf-8', newline='') as stream:
                    stream.write(after)
                if existed:
                    mode = target_stat.st_mode & 0o777
                    if os.chmod in os.supports_dir_fd:
                        os.chmod(temp_name, mode, dir_fd=dir_fd)
                    else:
                        os.chmod(path.parent / temp_name, mode)
                if self.stop.is_set():
                    raise InterruptedError('File change cancelled before replacement.')
                os.replace(temp_name, path.name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
                created = False
            finally:
                if created:
                    try:
                        os.unlink(temp_name, dir_fd=dir_fd)
                    except FileNotFoundError:
                        pass
                os.close(dir_fd)
        else:
            temporary = path.parent / temp_name
            # Owner-only until the narrow chmod below restores an existing file's
            # mode, so the replacement is never briefly group/world-readable.
            fd = os.open(temporary, flags, 0o600)
            try:
                with os.fdopen(fd, 'w', encoding='utf-8', newline='') as stream:
                    stream.write(after)
                if existed:
                    os.chmod(temporary, path.stat().st_mode & 0o777)
                if self.stop.is_set():
                    raise InterruptedError('File change cancelled before replacement.')
                os.replace(temporary, path)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        snapshot = revision_snapshot(
            before if before_readable else None, after)
        if snapshot is not None:
            event['revision_snapshot'] = snapshot
        return {'path': display_path, 'changed': True,
                'bytes_written': len(after.encode('utf-8'))}

    def change_file(self, name, arguments, event):
        path = self.edit_path(arguments['path'])
        outside = self.outside_root(path)
        display_path = str(path) if outside else arguments['path']
        existed = path.exists()
        if existed and path.is_dir():
            raise ValueError('Writing requires a file path, not a directory.')
        if name == 'write_file' and arguments.get('create_only') and existed:
            raise ValueError('create_only refuses to replace an existing file.')
        before, before_stat, before_readable = self._read_change_source(
            name, path, existed)
        after, after_bytes = self._compute_change_after(
            name, arguments, before, existed, before_readable)
        metadata, diff, early = self._change_preview(
            arguments, display_path, outside, existed, before, before_stat,
            before_readable, after, after_bytes)
        event['metadata'] = metadata
        if early is not None:
            return early
        return self._apply_change(
            arguments, path, outside, existed, before, before_stat,
            before_readable, after, display_path, diff, event)

    @staticmethod
    def _terminate_process(process, force=False):
        try:
            if os.name == 'posix':
                os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
            elif os.name == 'nt':
                if force:
                    # A shell process can leave children holding the output
                    # pipe. Ask Windows to terminate the whole tree.
                    subprocess.run(
                        ['taskkill', '/PID', str(process.pid), '/T', '/F'],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                        check=False)
                elif process.poll() is None:
                    process.terminate()
            elif process.poll() is None:
                process.kill() if force else process.terminate()
        except (ProcessLookupError, OSError, subprocess.SubprocessError):
            pass

    def cancel_process(self, force=False):
        with self._process_lock:
            processes = tuple(self._processes)
        for process in processes:
            self._terminate_process(process, force=force)

    def run_command(self, arguments, progress=None, shell=True):
        timeout = min(arguments.get('timeout_seconds', 120), int(self.policy.get('command_timeout', 120)))
        output = bytearray()
        output_lock = threading.Lock()
        truncated = threading.Event()
        max_output = arguments.get('max_output_bytes', MAX_OUTPUT_BYTES)
        cwd = self.scope(arguments.get('cwd', '.'), directory=True) if 'cwd' in arguments else self.root
        popen_kwargs = {}
        if os.name == 'posix':
            popen_kwargs['start_new_session'] = True
        elif os.name == 'nt':
            popen_kwargs['creationflags'] = getattr(
                subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        process = subprocess.Popen(arguments['command'], shell=shell, cwd=cwd,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   **popen_kwargs)
        with self._process_lock:
            self._processes.add(process)
        def drain():
            progress_truncated = False
            last_progress = 0.0
            try:
                while chunk := process.stdout.read(4096):
                    with output_lock:
                        before = len(output)
                        remaining = max_output - len(output)
                        output.extend(chunk[:max(0, remaining)])
                        if len(chunk) > remaining:
                            truncated.set()
                        is_truncated = truncated.is_set()
                        now = time.monotonic()
                        should_report = (
                            progress is not None
                            and (
                                (len(output) > before
                                 and now - last_progress >= 0.1)
                                or (is_truncated and not progress_truncated)
                            )
                        )
                        if should_report:
                            last_progress = now
                        snapshot = bytes(output) if should_report else None
                    if should_report and snapshot is not None:
                        progress_truncated = is_truncated
                        try:
                            progress(snapshot.decode('utf-8', 'replace'), is_truncated)
                        except Exception:  # noqa: S110,BLE001 - intentional best-effort
                            # Progress rendering must never break execution.
                            pass
            except (OSError, ValueError):
                pass
        reader = spawn(drain, name="skynet-command-drain")
        started = time.monotonic()
        timed_out = False
        reaped = False
        try:
            while process.poll() is None:
                timed_out = time.monotonic() - started >= timeout
                if self.stop.is_set() or timed_out:
                    self._terminate_process(process)
                    try:
                        process.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        self._terminate_process(process, force=True)
                    break
                self.stop.wait(0.05)
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
            reaped = process.poll() is not None
        finally:
            if not reaped or timed_out or self.stop.is_set():
                self._terminate_process(process, force=True)
            reader.join(timeout=2)
            if reader.is_alive():
                # Descendants still hold the output pipe open, so the PGID is still active.
                self._terminate_process(process, force=True)
                reader.join(timeout=1)
            try:
                process.stdout.close()
            except OSError:
                pass
            with self._process_lock:
                self._processes.discard(process)
        with output_lock:
            final_output = bytes(output).decode('utf-8', 'replace')
        result = {'exit_code': process.returncode, 'output': final_output, 'truncated': truncated.is_set()}
        if timed_out:
            result['error'] = f'Command exceeded the {timeout}-second time limit.'
        elif self.stop.is_set():
            result['error'] = 'Command cancelled.'
        elif process.returncode:
            result['error'] = 'Command exited with a nonzero status.'
        return result

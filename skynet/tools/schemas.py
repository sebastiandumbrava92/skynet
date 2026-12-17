"""Tool names, event kinds, and JSON schemas."""

from skynet.domain.tool_kinds import (
    TOOL_EVENT_KINDS as TOOL_EVENT_KINDS,
)
from skynet.domain.tool_kinds import (
    tool_event_kind as tool_event_kind,
)

MAX_FILE_BYTES = 262144
MAX_OUTPUT_BYTES = 65536
MAX_PATCH_BYTES = 131072



def _schema(name, description, properties, required=()):
    return {'type': 'function', 'function': {'name': name, 'description': description,
        'parameters': {'type': 'object', 'properties': properties, 'required': list(required), 'additionalProperties': False}}}


def _string(description='', limit=MAX_FILE_BYTES):
    return {'type': 'string', 'description': description, 'maxLength': limit}


TOOL_SCHEMAS = [
    _schema('list_files', 'List project files, optionally matching a relative glob.',
            {'pattern': _string('Defaults to **/*', 4096),
             'path': _string('Project-relative directory; defaults to .', 4096),
             'offset': {'type': 'integer', 'minimum': 0, 'maximum': 20000},
             'limit': {'type': 'integer', 'minimum': 1, 'maximum': 2000},
             'include_hidden': {'type': 'boolean'}}),
    _schema('read_file', 'Read a UTF-8 file inside the project root (up to 256 KiB).',
            {'path': _string('Project-relative path', 4096),
             'start_line': {'type': 'integer', 'minimum': 1, 'maximum': 1000000},
             'end_line': {'type': 'integer', 'minimum': 1, 'maximum': 1000000},
             'line_numbers': {'type': 'boolean'}}, ['path']),
    _schema('search_text', 'Search project contents with ripgrep. Defaults to case-insensitive literal search, 200 matching lines, hidden files included. max_results caps matching lines even in files/count modes; truncated counts are partial. Context lines are separate. Respects ignore files and skips dependency/VCS directories and symlinks. Regex requires rg on PATH; literal search has a bounded Python fallback.',
            {'query': _string('Search expression; literal by default', 4096),
             'pattern': _string('Optional file glob relative to the search path', 4096),
             'path': _string('Project-relative file or directory; defaults to .', 4096),
             'literal': {'type': 'boolean'}, 'case_sensitive': {'type': 'boolean'},
             'include_hidden': {'type': 'boolean'},
             'context_lines': {'type': 'integer', 'minimum': 0, 'maximum': 10},
             'max_results': {'type': 'integer', 'minimum': 1, 'maximum': 1000},
             'output_mode': {'type': 'string', 'enum': ['content', 'files', 'count']}}, ['query']),
    _schema('write_file', 'Create or replace a UTF-8 project file. Approval follows the configured permissions.',
            {'path': _string('Project-relative path', 4096), 'content': _string('Complete new file content'),
             'create_only': {'type': 'boolean'}, 'dry_run': {'type': 'boolean', 'description': 'Preview the diff without writing or requesting approval'},
             'expected_sha256': _string('Optional hash of the existing content; fail if it differs', 64)}, ['path', 'content']),
    _schema('edit_file', 'Replace exact text in a project file. Approval follows the configured permissions. Fails if text is ambiguous unless replace_all is true.',
            {'path': _string('Project-relative path', 4096), 'old_text': _string(), 'new_text': _string(),
             'replace_all': {'type': 'boolean'}, 'dry_run': {'type': 'boolean', 'description': 'Preview the diff without writing or requesting approval'},
             'expected_replacements': {'type': 'integer', 'minimum': 1, 'maximum': 10000},
             'expected_sha256': _string('Optional hash of the existing content; fail if it differs', 64)}, ['path', 'old_text', 'new_text']),
    _schema('run_command', 'Run a shell command in the project directory according to configured permissions. Commands are not filesystem-sandboxed.',
            {'command': _string('Shell command to execute', 65536),
             'timeout_seconds': {'type': 'integer', 'minimum': 1, 'maximum': 600},
             'cwd': _string('Project-relative working directory; defaults to .', 4096),
             'max_output_bytes': {'type': 'integer', 'minimum': 1024, 'maximum': MAX_OUTPUT_BYTES}}, ['command']),
    _schema('directory_tree', 'Show project file and directory paths, skipping dependency and VCS folders. Supports depth limits and pagination; defaults to 500 entries.',
            {'pattern': _string('Optional file glob; defaults to **/*', 4096),
             'max_depth': {'type': 'integer', 'minimum': 1, 'maximum': 20},
             'path': _string('Project-relative directory; defaults to .', 4096),
             'offset': {'type': 'integer', 'minimum': 0, 'maximum': 20000},
             'limit': {'type': 'integer', 'minimum': 1, 'maximum': 2000},
             'include_hidden': {'type': 'boolean'}}),
    _schema('file_info', 'Inspect file/directory metadata including media type. Optionally hash files up to 256 KiB without changing them.',
            {'path': _string('Project-relative path; . inspects the project root', 4096),
             'sha256': {'type': 'boolean'}}, ['path']),

]



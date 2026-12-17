"""File Viewer projection and patch application tests."""

from __future__ import annotations

import difflib

import pytest

from skynet.chat.file_revisions import (
    apply_unified_patch,
    build_file_history,
    normalize_revision_path,
    resolve_revision,
)


def _patch(before, after):
    return ''.join(difflib.unified_diff(
        before.splitlines(True), after.splitlines(True),
        fromfile='file.py', tofile='file.py'))


def _event(event_id, path, patch, *, operation='Edited', state='completed',
           metadata=None):
    values = {
        'path': path,
        'patch': patch,
        'operation': operation,
        'additions': 1,
        'deletions': 1,
    }
    if metadata:
        values.update(metadata)
    return {
        'id': event_id,
        'kind': 'file_edit',
        'name': 'write_file',
        'state': state,
        'started': 1.0,
        'finished': 2.0,
        'metadata': values,
    }


def _history(events, path='file.py', root='/repo'):
    chat = {
        'id': 'chat-1',
        'project_root': root,
        'messages': [
            {'role': 'user', 'content': 'change it'},
            {'role': 'assistant', 'content': '', 'tool_events': events},
        ],
    }
    return build_file_history(chat, path)


def test_normalize_revision_path_keeps_external_paths_addressable():
    assert normalize_revision_path('/repo/src/app.py', '/repo') == 'src/app.py'
    assert normalize_revision_path('src/app.py', '/repo') == 'src/app.py'
    assert normalize_revision_path('/etc/passwd', '/repo') == '/etc/passwd'


def test_apply_unified_patch_round_trips_multiple_hunks():
    before = 'one\ntwo\nthree\nfour\nfive\nsix\n'
    after = 'one\nTWO\nthree\nfour\nFIVE\nsix\nseven\n'
    patch = _patch(before, after)

    assert apply_unified_patch(before, patch) == after
    assert apply_unified_patch(after, patch, reverse=True) == before


def test_apply_unified_patch_preserves_missing_final_newline():
    before = 'a\nb'
    after = 'a\nB'
    patch = (
        '--- file.py\n'
        '+++ file.py\n'
        '@@ -1,2 +1,2 @@\n'
        ' a\n'
        '-b\n'
        '\\ No newline at end of file\n'
        '+B\n'
        '\\ No newline at end of file\n'
    )

    assert apply_unified_patch(before, patch) == after
    assert apply_unified_patch(after, patch, reverse=True) == before


def test_apply_unified_patch_rejects_mismatched_context():
    patch = (
        '--- file.py\n'
        '+++ file.py\n'
        '@@ -1,1 +1,1 @@\n'
        '-missing\n'
        '+replacement\n'
    )
    with pytest.raises(ValueError):
        apply_unified_patch('different\n', patch)


def test_history_contains_current_and_reconstructs_each_revision():
    first = 'a\nb\nc\n'
    second = 'a\nB\nc\n'
    third = 'a\nB\nc\nd\n'
    history = _history([
        _event('e1', 'file.py', _patch(first, second)),
        _event('e2', 'file.py', _patch(second, third)),
    ])

    assert [item.source for item in history] == ['local', 'local', 'disk']
    assert history[-1].is_current
    assert resolve_revision(history, 0, third).text == second
    assert resolve_revision(history, 1, third).text == third
    assert resolve_revision(history, 2, third).state == 'current'


def test_created_file_gets_an_empty_base_revision():
    after = 'new file\n'
    history = _history([
        _event('e1', 'file.py', _patch('', after), operation='Created'),
    ])

    assert history[0].source == 'base'
    assert resolve_revision(history, 0, after).text == ''
    assert resolve_revision(history, 1, after).text == after


def test_truncated_later_patch_marks_revision_unavailable():
    first = 'a\nb\n'
    second = 'a\nB\n'
    third = 'a\nB\nc\n'
    history = _history([
        _event('e1', 'file.py', _patch(first, second)),
        _event('e2', 'file.py', _patch(second, third), metadata={'truncated': True}),
    ])

    resolved = resolve_revision(history, 0, third)
    assert resolved.state == 'unavailable'
    assert 'truncated' in resolved.reason


def test_recorded_snapshot_wins_over_reconstruction():
    before = 'a\n'
    after = 'a\nb\n'
    history = _history([
        _event(
            'e1', 'file.py', _patch(before, after),
            metadata={'after_text': after}),
    ])

    resolved = resolve_revision(history, 0, 'changed externally\n')
    assert resolved.text == after
    assert resolved.state == 'exact'


def test_server_revision_is_deduplicated_against_local_patch():
    before = 'a\n'
    after = 'a\nb\n'
    patch = _patch(before, after)
    chat = {
        'id': 'chat-1',
        'project_root': '/repo',
        'messages': [
            {'role': 'assistant', 'content': '', 'tool_events': [
                _event('e1', 'file.py', patch),
            ]},
        ],
    }
    history = build_file_history(
        chat, 'file.py',
        server_values=[{'file': 'file.py', 'patch': patch, 'summary': 'Edited'}])

    assert len([item for item in history if item.source == 'server']) == 0
    assert len([item for item in history if item.source == 'local']) == 1


def test_stored_snapshot_enriches_a_matching_activity_event():
    before = 'a\n'
    after = 'a\nb\n'
    stored = [{
        'event_id': 'e1',
        'path': 'file.py',
        'created': 2.0,
        'operation': 'Edited',
        'before_text': before,
        'after_text': after,
        'patch': '',
        'after_sha': 'abc',
    }]
    chat = {
        'id': 'chat-1',
        'project_root': '/repo',
        'messages': [
            {'role': 'assistant', 'content': '', 'tool_events': [
                _event('e1', 'file.py', ''),
            ]},
        ],
    }
    merged = build_file_history(chat, 'file.py', stored_revisions=stored)

    assert merged[0].source == 'base'
    assert merged[1].after_text == after
    assert resolve_revision(merged, 1, 'changed on disk\n').state == 'exact'


def test_stored_revision_recovers_a_history_without_activity_rows():
    stored = [{
        'event_id': 'e1',
        'path': 'file.py',
        'created': 2.0,
        'operation': 'Edited',
        'before_text': 'a\n',
        'after_text': 'b\n',
        'patch': '',
    }]
    chat = {'id': 'chat-1', 'project_root': '/repo', 'messages': []}
    merged = build_file_history(chat, 'file.py', stored_revisions=stored)

    assert [item.source for item in merged] == ['base', 'stored', 'disk']
    assert resolve_revision(merged, 1, 'b\n').state == 'exact'


def test_non_text_later_patch_is_reported_as_unavailable():
    before = 'a\n'
    after = 'a\nb\n'
    history = _history([
        _event('e1', 'file.py', _patch(before, after)),
        _event('e2', 'file.py', '', metadata={'truncated': False}),
    ])

    resolved = resolve_revision(history, 0, after)
    assert resolved.state == 'unavailable'
    assert 'no patch' in resolved.reason

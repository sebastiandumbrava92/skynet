"""Tests for the Qt-free File Viewer snapshot builder."""

from __future__ import annotations

import hashlib

from skynet.chat.file_snapshot import (
    build_file_snapshot,
    prepare_file_target,
)


def _chat(root):
    return {'id': 'c1', 'project_root': str(root), 'messages': []}


def test_prepare_target_resolves_relative_and_outside_paths(tmp_path):
    inside = prepare_file_target('src/app.py', tmp_path)
    assert inside is not None
    assert inside.inside
    assert inside.display_path == 'src/app.py'

    outside = prepare_file_target(str(tmp_path.parent / 'other.txt'), tmp_path)
    assert outside is not None
    assert not outside.inside
    assert outside.display_path == str(tmp_path.parent / 'other.txt')


def test_build_snapshot_reads_text_and_adds_disk_revision(tmp_path):
    (tmp_path / 'a.py').write_text('print(1)\n', encoding='utf-8')

    snapshot = build_file_snapshot(_chat(tmp_path), 'a.py', root=tmp_path)

    assert snapshot is not None
    assert snapshot.inside
    assert snapshot.current_text == 'print(1)\n'
    assert snapshot.current_truncated is False
    assert snapshot.error == ''
    assert snapshot.history[-1].source == 'disk'


def test_build_snapshot_reports_missing_files(tmp_path):
    snapshot = build_file_snapshot(_chat(tmp_path), 'gone.py', root=tmp_path)

    assert snapshot is not None
    assert snapshot.current_text is None
    assert snapshot.error == 'The file is no longer available on disk.'


def test_build_snapshot_reports_revision_loader_failure(tmp_path):
    (tmp_path / 'a.py').write_text('print(1)\n', encoding='utf-8')

    def load_revisions(_chat_id):
        raise RuntimeError('history database is busy')

    snapshot = build_file_snapshot(
        _chat(tmp_path), 'a.py', root=tmp_path,
        load_revisions=load_revisions,
    )

    assert snapshot is not None
    assert snapshot.revision_error == 'history database is busy'
    assert snapshot.current_text == 'print(1)\n'


def test_build_snapshot_detects_drift_against_the_latest_stored_hash(tmp_path):
    (tmp_path / 'a.py').write_text('new\n', encoding='utf-8')
    stored = [{
        'event_id': 'e1',
        'path': 'a.py',
        'created': 1.0,
        'operation': 'Edited',
        'before_text': 'base\n',
        'after_text': 'old\n',
        'after_sha': hashlib.sha256(b'old\n').hexdigest(),
    }]

    snapshot = build_file_snapshot(
        _chat(tmp_path), 'a.py', root=tmp_path,
        load_revisions=lambda _chat_id: stored,
    )

    assert snapshot is not None
    assert snapshot.drift
    assert any(revision.source == 'stored' for revision in snapshot.history)


def test_build_snapshot_adds_an_unrecorded_changes_revision(tmp_path):
    (tmp_path / 'a.py').write_text('new\n', encoding='utf-8')
    stored = [{
        'event_id': 'e1',
        'path': 'a.py',
        'created': 1.0,
        'operation': 'Edited',
        'before_text': 'base\n',
        'after_text': 'old\n',
        'after_sha': hashlib.sha256(b'old\n').hexdigest(),
    }]

    snapshot = build_file_snapshot(
        _chat(tmp_path), 'a.py', root=tmp_path,
        load_revisions=lambda _chat_id: stored,
    )

    assert snapshot is not None
    unrecorded = next(
        revision for revision in snapshot.history
        if revision.source == 'unrecorded')
    assert unrecorded.label == 'Unrecorded changes'
    assert '-old' in unrecorded.patch
    assert '+new' in unrecorded.patch
    assert snapshot.history[-1].source == 'disk'

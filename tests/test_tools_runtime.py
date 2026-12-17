"""Comprehensive unit tests for skynet.tools (ToolRuntime and written_files)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import threading

import pytest

from skynet.tools.runtime import ToolRuntime
from skynet.tools.written_files import normalize_feed_path


def _runtime(tmp_path, policy=None, approve=None, report=None):
    return ToolRuntime(
        tmp_path,
        threading.Event(),
        policy=policy,
        approve=approve,
        report=report,
    )


def test_allowed_and_definitions_respect_policy(tmp_path):
    rt = _runtime(tmp_path, policy={
        "file_changes": False,
        "commands": False,
        "disabled_tools": ["file_info"],
    })
    names = {item["function"]["name"] for item in rt.definitions()}
    assert "write_file" not in names
    assert "edit_file" not in names
    assert "run_command" not in names
    assert "file_info" not in names
    assert {"list_files", "read_file", "search_text", "directory_tree"} == names

    unscoped = _runtime(tmp_path, policy={"scoped_edits": False})
    write_schema = next(
        t for t in unscoped.definitions() if t["function"]["name"] == "write_file"
    )
    assert "outside the project root" in write_schema["function"]["description"]


def test_validate_rejects_bad_arguments(tmp_path):
    rt = _runtime(tmp_path)
    with pytest.raises(ValueError, match="Unknown or disabled"):
        rt.validate("nonexistent_tool", {})
    with pytest.raises(TypeError, match="JSON object"):
        rt.validate("list_files", ["bad"])
    with pytest.raises(ValueError, match="Unexpected arguments"):
        rt.validate("list_files", {"bogus": 1})
    with pytest.raises(ValueError, match="Required arguments"):
        rt.validate("read_file", {})
    with pytest.raises(ValueError, match="must be a integer"):
        rt.validate("read_file", {"path": "a.txt", "start_line": True})
    with pytest.raises(ValueError, match="must be between"):
        rt.validate("read_file", {"path": "a.txt", "start_line": 0})
    with pytest.raises(ValueError, match="must be one of"):
        rt.validate("search_text", {"query": "x", "output_mode": "invalid"})


def test_path_scoping_blocks_traversal_and_symlinks(tmp_path):
    outside = tmp_path.parent / f"{tmp_path.name}-outside.txt"
    outside.write_text("secret", encoding="utf-8")
    try:
        rt = _runtime(tmp_path)
        with pytest.raises(ValueError, match="nonempty project-relative"):
            rt.path("")
        with pytest.raises(ValueError, match="nonempty project-relative"):
            rt.path(str(outside))
        with pytest.raises(ValueError, match="outside the configured project root"):
            rt.path(f"../{outside.name}")
        link = tmp_path / "escape.txt"
        link.symlink_to(outside)
        with pytest.raises(ValueError, match="outside the configured project root"):
            rt.path("escape.txt")

        unscoped = _runtime(tmp_path, policy={"scoped_edits": False})
        assert unscoped.edit_path(str(outside)) == outside.resolve()
        assert unscoped.outside_root(outside.resolve()) is True
    finally:
        outside.unlink(missing_ok=True)


def test_list_files_directory_tree_read_file_and_file_info(tmp_path):
    (tmp_path / "a.txt").write_text("line1\nline2\nline3\n", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.py").write_text("print('hi')\n", encoding="utf-8")
    (tmp_path / ".hidden").write_text("h", encoding="utf-8")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "ignored.pyc").write_bytes(b"x")

    rt = _runtime(tmp_path)

    listed = json.loads(rt.execute("list_files", {"include_hidden": False, "limit": 1}))
    assert listed["files"] == ["a.txt"]
    assert listed["truncated"] is True
    assert listed["next_offset"] == 1

    listed_next = json.loads(rt.execute("list_files", {"include_hidden": False, "offset": 1, "limit": 10}))
    assert listed_next["files"] == ["sub/b.py"]
    assert listed_next["truncated"] is False
    assert listed_next["next_offset"] is None

    tree = json.loads(rt.execute("directory_tree", {"include_hidden": False, "max_depth": 2}))
    assert "a.txt" in tree["files"]
    assert "sub/" in tree["files"]
    assert "sub/b.py" in tree["files"]
    assert "__pycache__/" not in tree["files"]

    content = rt.execute("read_file", {"path": "a.txt", "start_line": 2, "end_line": 3, "line_numbers": True})
    assert content == "2: line2\n3: line3\n"

    bad_range = json.loads(rt.execute("read_file", {"path": "a.txt", "start_line": 3, "end_line": 2}))
    assert "end_line must be at least start_line" in bad_range["error"]

    info = json.loads(rt.execute("file_info", {"path": "a.txt", "sha256": True}))
    assert info["kind"] == "file"
    assert info["sha256"] == hashlib.sha256(b"line1\nline2\nline3\n").hexdigest()

    dir_hash = json.loads(rt.execute("file_info", {"path": "sub", "sha256": True}))
    assert "Hashing requires a regular file" in dir_hash["error"]


def test_search_text_python_fallback_modes(tmp_path, monkeypatch):
    (tmp_path / "alpha.txt").write_text("one\nHello World\nthree\n", encoding="utf-8")
    (tmp_path / "beta.txt").write_text("hello again\n", encoding="utf-8")
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)

    rt = _runtime(tmp_path)
    content = json.loads(rt.execute("search_text", {"query": "hello", "context_lines": 1}))
    assert content["engine"] == "python"
    assert len(content["matches"]) == 2
    assert any(c["line"] == 1 and c["path"] == "alpha.txt" for c in content["context"])

    files_mode = json.loads(rt.execute("search_text", {"query": "Hello", "case_sensitive": True, "output_mode": "files"}))
    assert files_mode["files"] == ["alpha.txt"]

    count_mode = json.loads(rt.execute("search_text", {"query": "hello", "output_mode": "count"}))
    assert count_mode["total_matches"] == 2

    regex_err = json.loads(rt.execute("search_text", {"query": "h.*o", "literal": False}))
    assert "requires ripgrep" in regex_err["error"]


def test_write_file_and_edit_file_flows(tmp_path):
    events = []
    rt = _runtime(tmp_path, policy={"require_approval": False}, report=events.append)

    # Dry run creates no file
    preview = json.loads(rt.execute("write_file", {"path": "notes.txt", "content": "v1\n", "dry_run": True}))
    assert preview["dry_run"] is True
    assert preview["would_change"] is True
    assert not (tmp_path / "notes.txt").exists()

    # Actual write + revision snapshot
    written = json.loads(rt.execute("write_file", {"path": "notes.txt", "content": "foo\nbar\nfoo\n"}))
    assert written["bytes_written"] == len("foo\nbar\nfoo\n")
    assert (tmp_path / "notes.txt").read_text(encoding="utf-8") == "foo\nbar\nfoo\n"
    assert any("revision_snapshot" in e for e in events)

    # create_only refuses overwrite
    create_err = json.loads(rt.execute("write_file", {"path": "notes.txt", "content": "x", "create_only": True}))
    assert "create_only refuses" in create_err["error"]

    # No-op write reports changed=False
    noop = json.loads(rt.execute("write_file", {"path": "notes.txt", "content": "foo\nbar\nfoo\n"}))
    assert noop["changed"] is False

    # Ambiguous edit fails without replace_all
    ambig = json.loads(rt.execute("edit_file", {"path": "notes.txt", "old_text": "foo", "new_text": "baz"}))
    assert "matches 2 times" in ambig["error"]

    # Wrong expected_sha256 fails
    sha_err = json.loads(rt.execute("edit_file", {
        "path": "notes.txt", "old_text": "bar", "new_text": "qux", "expected_sha256": "0" * 64,
    }))
    assert "expected_sha256 does not match" in sha_err["error"]

    # replace_all + expected_replacements succeeds
    edited = json.loads(rt.execute("edit_file", {
        "path": "notes.txt", "old_text": "foo", "new_text": "baz",
        "replace_all": True, "expected_replacements": 2,
    }))
    assert edited["bytes_written"] == len("baz\nbar\nbaz\n")
    assert (tmp_path / "notes.txt").read_text(encoding="utf-8") == "baz\nbar\nbaz\n"


def test_approval_and_denial_caching(tmp_path):
    prompts = []
    rt = _runtime(
        tmp_path,
        policy={"require_approval": True},
        approve=lambda proposal: (prompts.append(proposal["name"]), False)[1],
    )
    first = json.loads(rt.execute("write_file", {"path": "x.txt", "content": "hi"}))
    assert first["denied"] is True
    assert len(prompts) == 1

    # Retrying identical action is denied immediately without re-prompting
    second = json.loads(rt.execute("write_file", {"path": "x.txt", "content": "hi"}))
    assert second["denied"] is True
    assert "already denied" in second["error"]
    assert len(prompts) == 1


def test_run_command_exit_timeout_and_truncation(tmp_path):
    rt = _runtime(tmp_path, policy={"require_approval": False})

    ok = json.loads(rt.execute("run_command", {"command": f"{sys.executable} -c \"print('hello')\""}))
    assert ok["exit_code"] == 0
    assert ok["output"].strip() == "hello"

    fail = json.loads(rt.execute("run_command", {"command": f"{sys.executable} -c \"import sys; sys.exit(3)\""}))
    assert fail["exit_code"] == 3
    assert "nonzero status" in fail["error"]

    trunc = json.loads(rt.execute("run_command", {
        "command": f"{sys.executable} -c \"print('A' * 4096)\"",
        "max_output_bytes": 1024,
    }))
    assert trunc["truncated"] is True
    assert len(trunc["output"]) <= 1024

    timed = rt.run_command(
        {"command": [sys.executable, "-c", "import time; time.sleep(5)"], "timeout_seconds": 0.2},
        shell=False,
    )
    assert "time limit" in timed["error"]


def test_normalize_feed_path_sanitizes_inputs():
    root = "/workspace/proj"
    assert normalize_feed_path(root, "src/app.py") == "src/app.py"
    assert normalize_feed_path(root, "/workspace/proj/src/app.py") == "src/app.py"
    assert normalize_feed_path(root, "/workspace/other/app.py") == ""
    assert normalize_feed_path(root, "../escape.py") == ""
    assert normalize_feed_path(root, "bad\x00path.py") == ""
    assert normalize_feed_path(root, ".") == ""
    if os.name == "posix":
        assert normalize_feed_path(root, "/workspace/proj") == ""

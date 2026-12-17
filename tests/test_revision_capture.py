"""Local tool changes expose the exact snapshot consumed by storage."""

from __future__ import annotations

import hashlib
import os
import threading

import pytest

from skynet.chat.export import _safe_chat
from skynet.providers.opencode.agent_events import OpenCodeAgentEventsMixin
from skynet.tools.runtime import ToolRuntime


def test_local_write_event_carries_an_exact_snapshot(tmp_path):
    events = []
    runtime = ToolRuntime(
        tmp_path,
        threading.Event(),
        policy={"require_approval": False},
        report=events.append,
    )

    runtime.execute("write_file", {"path": "file.py", "content": "new\n"})

    final = events[-1]
    assert final["state"] == "completed"
    assert final["revision_snapshot"] == {
        "before": "",
        "after": "new\n",
        "before_sha": hashlib.sha256(b"").hexdigest(),
        "after_sha": hashlib.sha256(b"new\n").hexdigest(),
    }


def test_local_edit_event_captures_before_and_after(tmp_path):
    (tmp_path / "file.py").write_text("old\n", encoding="utf-8")
    events = []
    runtime = ToolRuntime(
        tmp_path,
        threading.Event(),
        policy={"require_approval": False},
        report=events.append,
    )

    runtime.execute(
        "edit_file",
        {"path": "file.py", "old_text": "old\n", "new_text": "new\n"},
    )

    final = events[-1]
    assert final["state"] == "completed"
    assert final["revision_snapshot"] == {
        "before": "old\n",
        "after": "new\n",
        "before_sha": hashlib.sha256(b"old\n").hexdigest(),
        "after_sha": hashlib.sha256(b"new\n").hexdigest(),
    }


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_new_local_write_is_owner_only(tmp_path):
    runtime = ToolRuntime(
        tmp_path,
        threading.Event(),
        policy={"require_approval": False},
        report=lambda _event: None,
    )

    runtime.execute("write_file", {"path": "file.py", "content": "new\n"})

    mode = (tmp_path / "file.py").stat().st_mode & 0o777
    assert mode & 0o077 == 0
    assert mode & 0o200


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_existing_local_file_keeps_its_mode(tmp_path):
    target = tmp_path / "file.py"
    target.write_text("old\n", encoding="utf-8")
    target.chmod(0o640)
    runtime = ToolRuntime(
        tmp_path,
        threading.Event(),
        policy={"require_approval": False},
        report=lambda _event: None,
    )

    runtime.execute(
        "edit_file",
        {"path": "file.py", "old_text": "old\n", "new_text": "new\n"},
    )

    assert (target.stat().st_mode & 0o777) == 0o640


class _EventMixinHarness(OpenCodeAgentEventsMixin):
    def __init__(self, root):
        self.project_root = str(root)
        self._before_files = {}


def test_opencode_file_change_carries_an_exact_snapshot(tmp_path):
    target = tmp_path / "file.py"
    target.write_text("new\n", encoding="utf-8")
    harness = _EventMixinHarness(tmp_path)
    harness._before_files["e1"] = "old\n"

    metadata, snapshot = harness._file_diff_metadata(
        "e1", "edit", {"path": "file.py"}, {})

    assert metadata["file"] == "file.py"
    assert snapshot == {
        "before": "old\n",
        "after": "new\n",
        "before_sha": hashlib.sha256(b"old\n").hexdigest(),
        "after_sha": hashlib.sha256(b"new\n").hexdigest(),
    }


def test_conversation_export_omits_transient_snapshots():
    chat = {
        "id": "chat-1",
        "messages": [{
            "role": "assistant",
            "content": "",
            "tool_events": [{
                "id": "e1",
                "kind": "file_edit",
                "name": "write_file",
                "state": "completed",
                "metadata": {"path": "file.py"},
                "revision_snapshot": {"before": "old\n", "after": "new\n"},
            }],
        }],
    }

    safe = _safe_chat(chat, [])

    event = safe["messages"][0]["tool_events"][0]
    assert "revision_snapshot" not in event

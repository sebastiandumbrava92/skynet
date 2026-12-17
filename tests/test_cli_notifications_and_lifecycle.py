"""Unit and regression tests for CLI bootstrap, notification policy, storage sync, and lifecycle."""

from __future__ import annotations

import ast
import subprocess
import sys
from datetime import datetime
from importlib.resources import files
from pathlib import Path

import pytest

from skynet.app.api import _parse_arguments
from skynet.app.cli import build_parser
from skynet.chat.inbox import InboxController
from skynet.chat.lifecycle import TurnKind, TurnRecord, TurnRegistry, TurnStore
from skynet.chat.requests import GenerationController, TerminalOutcome
from skynet.notifications.policy import (
    completion_event,
    event_enabled,
    needs_input_event,
    quiet_hours_active,
    suppression_reason,
)
from skynet.platform.files import revision_snapshot
from skynet.providers.opencode.client import OpenCodeInboxCancelWorker
from skynet.providers.opencode.compact_worker import OpenCodeCompactWorker
from skynet.providers.worker import APIWorker
from skynet.settings.transfer import (
    TRANSFER_KIND,
    TRANSFER_VERSION,
    TransferError,
    import_payload,
)
from skynet.storage.conversations import ConversationRepository
from skynet.storage.history_store import HistoryStore
from skynet.storage.paths import StorageError, StorageInfo
from skynet.version import __version__


def test_cli_version_and_help_do_not_import_pyside6():
    repo_root = Path(__file__).resolve().parents[1]
    probe = (
        "import sys\n"
        "from skynet.app.cli import main\n"
        "try:\n"
        "    main(['skynet', '--version'])\n"
        "except SystemExit as exc:\n"
        "    assert exc.code == 0\n"
        "assert 'PySide6' not in sys.modules"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    assert __version__ in proc.stdout

    args, qt_argv = _parse_arguments(["skynet", "--data-dir", "/tmp/demo", "-style", "Fusion"])
    assert args.data_dir == "/tmp/demo"
    assert qt_argv == ["skynet", "-style", "Fusion"]
    assert build_parser().prog == "skynet"


def test_notification_policy_quiet_hours_privacy_and_suppression():
    def fake_clock(hour: int, minute: int):
        return lambda _ts: datetime(2026, 12, 10, hour, minute)

    # Daytime window 09:00 -> 17:00
    assert quiet_hours_active(0, "09:00", "17:00", localtime=fake_clock(10, 30)) is True
    assert quiet_hours_active(0, "09:00", "17:00", localtime=fake_clock(17, 0)) is False

    # Overnight window 22:00 -> 07:00
    assert quiet_hours_active(0, "22:00", "07:00", localtime=fake_clock(23, 15)) is True
    assert quiet_hours_active(0, "22:00", "07:00", localtime=fake_clock(6, 45)) is True
    assert quiet_hours_active(0, "22:00", "07:00", localtime=fake_clock(12, 0)) is False

    # Malformed or zero-width windows are inactive
    assert quiet_hours_active(0, "22:00", "22:00", localtime=fake_clock(22, 0)) is False
    assert quiet_hours_active(0, "bad", "07:00", localtime=fake_clock(1, 0)) is False

    assert event_enabled(None, "completed") is True
    assert event_enabled(None, "stopped") is False
    assert event_enabled({"stopped": True}, "stopped") is True

    req = {"id": "r1", "chat_id": "c1", "model": "qwen3", "content": "TOP_SECRET_TEXT"}
    done_ev = completion_event(req, TerminalOutcome(kind="completed", error="SECRET_ERR"))
    assert done_ev.title == "Response finished"
    assert done_ev.body == "qwen3"
    assert "TOP_SECRET_TEXT" not in repr(done_ev)
    assert "SECRET_ERR" not in repr(done_ev)

    input_ev = needs_input_event(req, variant="approval")
    assert input_ev.urgency == "critical"
    assert input_ev.persistent is True
    assert input_ev.action_label == "Review"

    assert (
        suppression_reason(
            done_ev,
            enabled=True,
            closing=False,
            window_active=True,
            page="Chat",
            active_chat_id="c1",
        )
        == "focused"
    )
    assert (
        suppression_reason(
            input_ev,
            enabled=True,
            closing=False,
            window_active=False,
            page="Dashboard",
            active_chat_id="c1",
            tray_available=False,
        )
        == "no_os_channel"
    )


def test_history_sync_preserves_revisions_and_deduplicates_append_fallback(tmp_path: Path):
    info = StorageInfo(home=tmp_path / "profile", source="test")
    history = HistoryStore(info)
    try:
        history.sync(
            [{"id": "c_app", "title": "A", "messages": [{"role": "user", "content": "m0"}]}]
        )
        appended_event = {
            "version": 1,
            "id": "ev_app",
            "kind": "file_edit",
            "name": "write_file",
            "state": "completed",
            "metadata": {"file": "b.py", "changed": True, "operation": "Created"},
            "revision_snapshot": revision_snapshot(None, "x = 2\n"),
        }
        history.sync(
            [{"id": "c_app", "title": "A"}],
            append_changes={
                "c_app": {
                    "base_count": 1,
                    "message_count": 2,
                    "messages": [
                        (
                            1,
                            {
                                "role": "assistant",
                                "content": "m1",
                                "tool_events": [appended_event],
                            },
                        )
                    ],
                }
            },
        )
        app_revs = history.load_file_revisions("c_app")
        assert len(app_revs) == 1
        assert app_revs[0]["message_index"] == 1

        full_event = {
            "version": 1,
            "id": "ev_full",
            "kind": "file_edit",
            "name": "write_file",
            "state": "completed",
            "metadata": {"file": "a.py", "changed": True, "operation": "Created"},
            "revision_snapshot": revision_snapshot(None, "x = 1\n"),
        }
        history.sync(
            [
                {
                    "id": "c_full",
                    "title": "Full",
                    "messages": [
                        {
                            "role": "assistant",
                            "content": "done",
                            "tool_events": [full_event],
                        }
                    ],
                },
                {"id": "c_app", "title": "A"},
                {"id": "c_new", "title": "New"},
            ],
            append_changes={
                "c_app": {
                    "base_count": 1,
                    "message_count": 3,
                    "messages": [
                        (1, {"role": "assistant", "content": "duplicate_m1"}),
                        (2, {"role": "user", "content": "m2"}),
                    ],
                },
                "c_new": {
                    "base_count": 0,
                    "message_count": 1,
                    "messages": [(0, {"role": "user", "content": "first"})],
                },
            },
        )
        assert len(history.load_file_revisions("c_full")) == 1
        assert [m["content"] for m in history.load_chat("c_app")] == ["m0", "m1", "m2"]
        assert [m["content"] for m in history.load_chat("c_new")] == ["first"]
    finally:
        history.close()


def test_build_save_snapshot_skips_unreadable_lazy_chat_and_import_validates():
    class CorruptLazy:
        _lazy_messages = True

        def all(self):
            raise StorageError("corrupt sqlite page")

    repo = ConversationRepository(
        [
            {"id": "corrupt", "title": "Broken", "messages": CorruptLazy()},
            {"id": "healthy", "title": "Healthy", "messages": [{"role": "user", "content": "ok"}]},
        ]
    )
    repo.mark_dirty("corrupt")
    repo.mark_dirty("healthy")
    snapshot = repo.build_save_snapshot([], {}, "")
    assert [chat["id"] for chat in snapshot["chats"]] == ["healthy"]

    with pytest.raises(TransferError, match="system_prompts"):
        import_payload(
            {
                "kind": TRANSFER_KIND,
                "version": TRANSFER_VERSION,
                "settings": {"system_prompts": "invalid-string"},
            }
        )


def test_compaction_dispatches_queue_and_inbox_recovers_after_turn_end():
    class DummySurface:
        def dismiss_prompts(self, _rid):
            pass

        def discard_stream(self, _rid):
            pass

        def release_request(self, _rid):
            pass

        def active_chat_id(self):
            return "c1"

        def render_chat(self):
            pass

        def sync_written_files(self):
            pass

        def inspector_changed(self):
            pass

    dispatched: list[str] = []
    requests = TurnStore()
    turns = TurnRegistry(requests)
    record = TurnRecord(request_id="req_compact", chat_id="c1", kind=TurnKind.COMPACT)
    requests["req_compact"] = record
    turns.add(record)

    controller = GenerationController(
        requests,
        {},
        chats=[{"id": "c1", "messages": []}],
        connections=[],
        conversations=ConversationRepository([{"id": "c1", "messages": []}]),
        surface=DummySurface(),
        request_text=lambda _req: ("", ""),
        finalize_subagents=lambda *_: None,
        finalize_execution_steps=lambda *_: None,
        estimate_context=lambda *_: 0,
        save=lambda: None,
        mark_recent_unread=lambda *_: None,
        notify_completion=lambda *_: None,
        render_chat_list=lambda: None,
        render_dashboard=lambda: None,
        refresh_queue=lambda: None,
        dispatch_queued=dispatched.append,
        defer=lambda fn: fn(),
        turn_registry=turns,
        compaction_finished=lambda *_args, **_kwargs: None,
    )
    controller.finish("req_compact", TerminalOutcome(kind="completed"))
    assert dispatched == ["c1"]

    chats = [
        {
            "id": "c1",
            "opencode_session_id": "sess-42",
            "messages": [
                {
                    "role": "user",
                    "content": "queued",
                    "inbox_delivery": "queue",
                    "inbox_id": "item-7",
                    "inbox_status": "cancelled",
                }
            ],
        }
    ]
    sub_workers = {"gone-1": object(), "gone-2": object()}

    def noop(*_, **__):
        return None

    inbox = InboxController(
        chats=chats,
        requests={},
        conversations=ConversationRepository(chats),
        settings={},
        queue=None,
        context_drafts={},
        request_for_chat=lambda _cid: (None, None),
        active_chat_id=lambda: "c1",
        request_text=lambda _req: ("", ""),
        clear_request_text=noop,
        close_timeline_step=noop,
        save=noop,
        clear_composer=noop,
        render_chat=noop,
        refresh_queue=noop,
        render_chat_list=noop,
        render_dashboard=noop,
        start_worker=noop,
        show_status=noop,
        dispatch_queued_later=noop,
        cancel_message=noop,
        submission_workers=sub_workers,
        event_cache={},
    )
    inbox.on_admitted("gone-1", {"id": "x"})
    inbox.on_failed("gone-2", "err")
    assert sub_workers == {}

    inbox.on_event(
        "finished-request",
        {
            "type": "session.inbox.cancel_failed",
            "data": {"inboxID": "item-7", "sessionID": "sess-42", "error": "already running"},
        },
    )
    assert chats[0]["messages"][0]["inbox_status"] == "waiting"

    inbox.on_event(
        "finished-request",
        {
            "type": "session.inbox.cancelled",
            "data": {"inboxID": "item-7", "sessionID": "sess-42"},
        },
    )
    assert chats[0]["messages"] == []


def test_worker_cancellation_contracts_and_vendored_graphcore():
    model_worker = APIWorker(
        {"id": "p1", "provider": "Ollama", "url": "http://127.0.0.1:11434"}, "models"
    )
    stopped: list[str] = []
    failed: list[tuple[str, str]] = []
    model_worker.signals.stopped.connect(stopped.append)
    model_worker.signals.failed.connect(lambda pid, err: failed.append((pid, err)))

    def aborting_fetch():
        model_worker.cancel()
        raise OSError("aborted")

    model_worker._fetch_models = aborting_fetch  # type: ignore[method-assign]
    model_worker.run()
    assert stopped == ["p1"]
    assert failed == []

    compact = OpenCodeCompactWorker({"url": "http://127.0.0.1:4096"}, "rc1", "s1")
    compact_stopped: list[str] = []
    compact.signals.stopped.connect(compact_stopped.append)
    compact.cancel()
    compact.run()
    assert compact_stopped == ["rc1"]

    cancel_worker = OpenCodeInboxCancelWorker({"url": "http://127.0.0.1:4096"}, "s1", "i1")
    cancel_worker.cancel()
    cancel_worker.run()
    assert cancel_worker.cancelled is True

    assert files("graphcore").joinpath("py.typed").is_file()
    graphcore_root = Path(__file__).resolve().parents[1] / "graphcore"
    for py_file in sorted(graphcore_root.rglob("*.py")):
        ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))

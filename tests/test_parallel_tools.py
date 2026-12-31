"""Parallel read-only tool calls and multi-process tool runtime safety."""

from __future__ import annotations

import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from skynet.providers.worker import APIWorker
from skynet.tools.runtime import ToolRuntime


def test_read_only_tool_batch_runs_concurrently_and_preserves_order(tmp_path, qapp):
    class _FakeRuntime:
        def __init__(self):
            self.lock = threading.Lock()
            self.events = []
            self.active = set()
            self.barrier = threading.Barrier(2, timeout=2.0)

        def definitions(self):
            return []

        @staticmethod
        def is_read_only(name):
            return name.startswith("read")

        def execute(self, name, arguments, call_id):
            with self.lock:
                self.events.append(("start", call_id))
                self.active.add(call_id)
            try:
                if name == "read_parallel":
                    self.barrier.wait()
                elif name == "write_file":
                    with self.lock:
                        assert self.active == {call_id}
                elif name == "read_after":
                    with self.lock:
                        assert ("done", "c3") in self.events
                time.sleep(0.01)
                return f"{name}:{arguments.get('path', call_id)}"
            finally:
                with self.lock:
                    self.active.discard(call_id)
                    self.events.append(("done", call_id))

    worker = APIWorker(
        {"id": "p1", "provider": "OpenAI-compatible", "location": "cloud",
         "url": "https://example.com/v1"},
        "chat", request_id="req-1", model="m1",
        tools_enabled=True, project_root=str(tmp_path),
        tool_policy={"max_rounds": 2},
    )
    runtime = _FakeRuntime()
    worker.tool_runtime = runtime
    responses = [
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {
                "name": "read_parallel", "arguments": '{"path":"a"}'}},
            {"id": "c2", "type": "function", "function": {
                "name": "read_parallel", "arguments": '{"path":"b"}'}},
            {"id": "c3", "type": "function", "function": {
                "name": "write_file", "arguments": '{"path":"c"}'}},
            {"id": "c4", "type": "function", "function": {
                "name": "read_after", "arguments": '{"path":"d"}'}},
        ]},
        {"role": "assistant", "content": "done"},
    ]
    worker._stream_openai_compatible = lambda messages=None, tools=None: responses.pop(0)

    worker._chat_with_tools()

    # The first two reads must overlap; the write waits for both, and the
    # trailing read waits for the write.
    starts = [call_id for kind, call_id in runtime.events if kind == "start"]
    assert starts[:2] == ["c1", "c2"]
    assert starts[2:] == ["c3", "c4"]
    done = {call_id: index for index, (kind, call_id) in enumerate(runtime.events)
            if kind == "done"}
    assert done["c1"] < runtime.events.index(("start", "c3"))
    assert done["c2"] < runtime.events.index(("start", "c3"))
    assert done["c3"] < runtime.events.index(("start", "c4"))

    tool_messages = [
        message for message in worker.turn_messages
        if message.get("role") == "tool"
    ]
    assert [message["tool_call_id"] for message in tool_messages] == [
        "c1", "c2", "c3", "c4"]
    assert [message["content"] for message in tool_messages] == [
        "read_parallel:a", "read_parallel:b",
        "write_file:c", "read_after:d"]


def test_tool_runtime_read_only_classification_and_concurrent_reads(tmp_path):
    for index in range(6):
        (tmp_path / f"file{index}.txt").write_text(
            f"hello {index}\n", encoding="utf-8")
    runtime = ToolRuntime(tmp_path, threading.Event())

    for name in ("list_files", "read_file", "search_text",
                 "directory_tree", "file_info"):
        assert runtime.is_read_only(name)
    for name in ("write_file", "edit_file", "run_command"):
        assert not runtime.is_read_only(name)
    disabled = ToolRuntime(
        tmp_path, threading.Event(), policy={"disabled_tools": ["read_file"]})
    assert not disabled.is_read_only("read_file")

    def read(index):
        return runtime.execute(
            "read_file", {"path": f"file{index}.txt"}, f"c{index}")

    with ThreadPoolExecutor(max_workers=4) as pool:
        outputs = list(pool.map(read, range(6)))
    assert outputs == [f"hello {index}\n" for index in range(6)]


def test_cancel_process_terminates_all_concurrent_commands(tmp_path):
    runtime = ToolRuntime(
        tmp_path, threading.Event(), policy={"require_approval": False})
    results = []

    def run():
        results.append(runtime.run_command(
            {"command": [sys.executable, "-c",
                         "import time; time.sleep(10)"],
             "timeout_seconds": 10},
            shell=False,
        ))

    threads = [threading.Thread(target=run, daemon=True) for _ in range(2)]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        with runtime._process_lock:
            if len(runtime._processes) == 2:
                break
        time.sleep(0.01)
    else:
        runtime.cancel_process(force=True)
        raise AssertionError("commands did not start")
    runtime.cancel_process(force=True)
    for thread in threads:
        thread.join(timeout=2.0)
        assert not thread.is_alive()
    with runtime._process_lock:
        assert not runtime._processes
    assert len(results) == 2
    assert all(result["exit_code"] != 0 for result in results)

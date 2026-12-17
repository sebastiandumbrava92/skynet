"""Training export projects conversations into trainer-ready records."""

import json
from types import SimpleNamespace

from skynet.chat.training_export import (
    TrainingExportOptions,
    training_record,
)


def test_training_record_uses_latest_captured_system_prompt():
    chat = {
        "id": "c1",
        "title": "Prompt change",
        "messages": [
            {
                "role": "user",
                "content": "first",
                "created": 1.0,
                "request_context": {
                    "system_messages": [
                        {"role": "system", "content": "old prompt"},
                    ],
                },
            },
            {"role": "assistant", "content": "one", "created": 2.0},
            {
                "role": "user",
                "content": "second",
                "created": 3.0,
                "request_context": {
                    "system_messages": [
                        {"role": "system", "content": "new prompt"},
                    ],
                },
            },
            {"role": "assistant", "content": "two", "created": 4.0},
        ],
    }

    record, reason = training_record(chat)

    assert reason is None
    assert record["messages"][0] == {
        "role": "system",
        "content": "new prompt",
    }


def test_training_export_job_runs_and_reports_progress(qapp, tmp_path):
    from skynet.ui.history.export_dialog import TrainingExportJob

    path = tmp_path / "training.jsonl"
    chat = {
        "id": "c1",
        "title": "Training",
        "messages": [
            {"role": "user", "content": "hello", "created": 1.0},
            {"role": "assistant", "content": "world", "created": 2.0},
        ],
    }
    job = TrainingExportJob([chat], path, TrainingExportOptions(), ())
    summaries = []
    progress = []
    failures = []
    job.signals.finished.connect(summaries.append)
    job.signals.progress.connect(lambda done, total: progress.append((done, total)))
    job.signals.failed.connect(failures.append)

    job.run()

    assert failures == []
    assert len(summaries) == 1
    assert summaries[0].written == 1
    assert path.exists()
    assert json.loads(path.read_text(encoding="utf-8"))["messages"][1]["content"] == "world"
    assert progress[-1] == (1, 1)


def test_write_training_export_uses_injected_pool(qapp, tmp_path):
    from skynet.ui.history.export_dialog import HistoryBatchExportMixin

    class _Pool:
        def __init__(self):
            self.jobs = []

        def start(self, job):
            self.jobs.append(job)
            job.run()

    class _Harness(HistoryBatchExportMixin):
        def __init__(self, pool):
            self._host = SimpleNamespace(pool=pool)
            self.reported = []
            self.status = SimpleNamespace(show=lambda *args, **kwargs: None)
            self.toast = SimpleNamespace(show=lambda *args, **kwargs: None)

        def _export_secrets(self):
            return ()

        def _report_training_export(self, summary, path, parent):
            self.reported.append((summary, path, parent))

    pool = _Pool()
    harness = _Harness(pool)
    path = tmp_path / "export.jsonl"
    chat = {
        "id": "c1",
        "messages": [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "world"},
        ],
    }

    harness._write_training_export(
        [chat], path, TrainingExportOptions(), None)

    assert len(pool.jobs) == 1
    assert harness.reported and harness.reported[0][0].written == 1
    assert harness._training_export_job is None
    assert path.exists()

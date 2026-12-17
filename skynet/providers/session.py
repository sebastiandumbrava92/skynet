"""One shared completion primitive for chat and the operator loop.

``CompletionSession`` wraps the existing ``APIWorker`` transport rather than
adding a second streaming stack. It owns one in-flight completion, stream
coalescing, cancellation, a timeout, usage, and terminal ordering. Callers pass
a worker factory so tests can exercise the contract without a provider.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from skynet.providers.worker import APIWorker

log = logging.getLogger(__name__)


class CompletionBusy(RuntimeError):
    pass


class CompletionCancelled(RuntimeError):
    pass


@dataclass
class CompletionSpec:
    profile: Mapping
    model: str
    messages: list
    thinking: bool = True
    temperature: float = 0.7
    project_root: str = ""
    tools_enabled: bool = False
    tool_policy: Mapping = field(default_factory=dict)
    timeout: float = 180.0
    proxy_url: str = ""
    request_id: str = ""
    generation: int = 0
    mode: str = "chat"


@dataclass
class CompletionResult:
    request_id: str = ""
    generation: int = 0
    terminal: str = ""
    text: str = ""
    thinking: str = ""
    usage: Mapping = field(default_factory=dict)
    error: str = ""

class CompletionSession(QObject):
    """One-in-flight completion built on the existing provider worker."""

    content = Signal(str, str)
    thinking_delta = Signal(str, str)
    metrics = Signal(str, object)
    finished = Signal(str, object)
    failed = Signal(str, str)
    stopped = Signal(str)
    timed_out = Signal(str)

    def __init__(self, pool, *, worker_factory: Callable[..., Any] = APIWorker,
                 clock: Callable[[], float] = time.monotonic,
                 id_factory: Callable[[], str] = lambda: str(uuid.uuid4()),
                 parent: QObject | None = None):
        super().__init__(parent)
        self.pool = pool
        self.worker_factory = worker_factory
        self.clock = clock
        self.id_factory = id_factory
        self._worker = None
        self._spec: CompletionSpec | None = None
        self._result: CompletionResult | None = None
        self._text: list[str] = []
        self._thinking: list[str] = []
        self._usage: dict = {}
        self._timed_out = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timeout)

    @property
    def running(self) -> bool:
        return self._worker is not None

    @property
    def result(self) -> CompletionResult | None:
        return self._result

    @property
    def request_id(self) -> str:
        return self._spec.request_id if self._spec else ""

    @property
    def generation(self) -> int:
        return self._spec.generation if self._spec else 0

    def start(self, spec: CompletionSpec) -> str:
        if self._worker is not None:
            raise CompletionBusy("A completion is already in flight")
        request_id = spec.request_id or self.id_factory()
        self._spec = CompletionSpec(
            profile=dict(spec.profile), model=spec.model, messages=list(spec.messages),
            thinking=bool(spec.thinking), temperature=float(spec.temperature),
            project_root=spec.project_root, tools_enabled=bool(spec.tools_enabled),
            tool_policy=dict(spec.tool_policy), timeout=float(spec.timeout),
            proxy_url=spec.proxy_url, request_id=request_id,
            generation=int(spec.generation), mode=spec.mode,
        )
        self._result = None
        self._text = []
        self._thinking = []
        self._usage = {}
        self._timed_out = False
        worker = self.worker_factory(
            dict(spec.profile), spec.mode, request_id, spec.model, list(spec.messages),
            spec.thinking, spec.temperature, project_root=spec.project_root,
            tools_enabled=spec.tools_enabled, tool_policy=dict(spec.tool_policy),
            request_timeout=int(spec.timeout), proxy_url=spec.proxy_url,
        )
        self._worker = worker
        worker.signals.content.connect(
            lambda rid, text, w=worker: self._on_content(rid, text, worker=w))
        worker.signals.thinking.connect(
            lambda rid, text, w=worker: self._on_thinking(rid, text, worker=w))
        worker.signals.metrics.connect(
            lambda rid, values, w=worker: self._on_metrics(rid, values, worker=w))
        worker.signals.finished.connect(
            lambda rid, w=worker: self._on_finished(rid, worker=w))
        worker.signals.stopped.connect(
            lambda rid, w=worker: self._on_stopped(rid, worker=w))
        worker.signals.failed.connect(
            lambda rid, error, w=worker: self._on_failed(rid, error, worker=w))
        self.pool.start(worker)
        timeout = float(self._spec.timeout)
        if timeout > 0:
            self._timer.start(max(1, int(timeout * 1000)))
        return request_id

    def cancel(self) -> None:
        worker = self._worker
        if worker is None:
            return
        self._timer.stop()
        try:
            worker.cancel()
        except Exception as exc:  # noqa: BLE001 - boundary: cancellation is best effort
            log.debug("Provider cancellation failed: %s", exc)

    def _matches(self, request_id: str, worker=None) -> bool:
        return bool(
            self._spec is not None
            and self._worker is not None
            and (worker is None or worker is self._worker)
            and str(request_id) == self._spec.request_id
        )

    def _on_content(self, request_id: str, text: str, *, worker=None) -> None:
        if not self._matches(request_id, worker) or not text:
            return
        self._text.append(str(text))
        self.content.emit(request_id, str(text))

    def _on_thinking(self, request_id: str, text: str, *, worker=None) -> None:
        if not self._matches(request_id, worker) or not text:
            return
        self._thinking.append(str(text))
        self.thinking_delta.emit(request_id, str(text))

    def _on_metrics(self, request_id: str, values, *, worker=None) -> None:
        if not self._matches(request_id, worker) or not isinstance(values, Mapping):
            return
        self._usage.update(dict(values))
        self.metrics.emit(request_id, dict(self._usage))

    def _on_finished(self, request_id: str, *, worker=None) -> None:
        if not self._matches(request_id, worker):
            return
        self._finish("complete")

    def _on_stopped(self, request_id: str, *, worker=None) -> None:
        if not self._matches(request_id, worker) or self._timed_out:
            return
        self._finish("cancelled")

    def _on_failed(self, request_id: str, error: str, *, worker=None) -> None:
        if not self._matches(request_id, worker):
            return
        self._finish("failed", error=str(error))

    def _on_timeout(self) -> None:
        if self._worker is None:
            return
        self._timed_out = True
        request_id = self._spec.request_id if self._spec else ""
        self.cancel()
        self._finish("timeout", error="Completion timed out")
        self.timed_out.emit(request_id)

    def _finish(self, terminal: str, error: str = "") -> None:
        if self._spec is None or self._result is not None:
            return
        self._timer.stop()
        worker, self._worker = self._worker, None
        usage = dict(self._usage)
        if not usage and worker is not None:
            metrics = getattr(worker, "metrics", None)
            if isinstance(metrics, Mapping):
                usage = dict(metrics)
        result = CompletionResult(
            request_id=self._spec.request_id,
            generation=self._spec.generation,
            terminal=terminal,
            text="".join(self._text),
            thinking="".join(self._thinking),
            usage=usage,
            error=error,
        )
        self._result = result
        if terminal == "complete":
            self.finished.emit(result.request_id, result)
        elif terminal == "cancelled":
            self.stopped.emit(result.request_id)
        elif terminal == "failed":
            self.failed.emit(result.request_id, error)
        # timeout already emitted its dedicated signal.

    def reset(self) -> None:
        """Drop any workbook reference after an explicit cancel, for shutdown."""

        self._timer.stop()
        self._worker = None
        self._spec = None
        self._result = None


def completion_usage(result: CompletionResult | None) -> dict:
    """Normalize provider usage into the operator budget vocabulary."""

    usage = dict(result.usage if result else {})
    normalized = {}
    mapping = {
        "prompt_tokens": "tokens_in",
        "completion_tokens": "tokens_out",
        "input_tokens": "tokens_in",
        "output_tokens": "tokens_out",
        "total_tokens": "tokens",
        "cost": "cost_usd",
        "cost_usd": "cost_usd",
    }
    for source, target in mapping.items():
        value = usage.get(source)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            normalized[target] = value
    return normalized

"""Qt signal surface emitted by provider workers."""

from PySide6.QtCore import QObject, Signal


class WorkerSignals(QObject):
    """The worker event surface consumed by the generation controller."""

    models_ready = Signal(str, object)
    model_catalog = Signal(str, object)
    model_info_ready = Signal(str, str, object)
    session_ready = Signal(str, str)
    inbox_admitted = Signal(str, object)
    inbox_event = Signal(str, object)
    inbox_snapshot = Signal(str, object)
    form_requested = Signal(str, object)
    form_updated = Signal(str, object)
    phase = Signal(str, str)
    compaction_event = Signal(str, object)
    step = Signal(str, object)
    content = Signal(str, str)
    thinking = Signal(str, str)
    tool_activity = Signal(str, str)
    tool_event = Signal(str, object)
    subagent_event = Signal(str, object)
    approval_requested = Signal(str, object)
    protocol_update = Signal(str, object)
    request_context = Signal(str, object)
    metrics = Signal(str, object)
    finished = Signal(str)
    stopped = Signal(str)
    failed = Signal(str, str)

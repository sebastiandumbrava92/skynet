"""Chat lifecycle, queue, inbox, and orchestration."""

from __future__ import annotations

from importlib import import_module

from skynet.chat.export import export_conversation as export_conversation
from skynet.chat.export import export_conversations as export_conversations

_LAZY_EXPORTS = {
    "is_pending_queue_message": "skynet.chat.inbox",
    "is_queue_message": "skynet.chat.inbox",
    "is_cancelled_queue_message": "skynet.chat.inbox",
    "ActivityEntry": "skynet.chat.inspection",
    "ActivitySummary": "skynet.chat.inspection",
    "ActivityTurn": "skynet.chat.inspection",
    "activity_from_event": "skynet.chat.inspection",
    "activity_summary": "skynet.chat.inspection",
    "build_activity": "skynet.chat.inspection",
    "current_turn": "skynet.chat.inspection",
    "is_changed_file": "skynet.chat.inspection",
    "FileRevision": "skynet.chat.file_revisions",
    "ResolvedRevision": "skynet.chat.file_revisions",
    "apply_unified_patch": "skynet.chat.file_revisions",
    "build_file_history": "skynet.chat.file_revisions",
    "normalize_revision_path": "skynet.chat.file_revisions",
    "resolve_revision": "skynet.chat.file_revisions",
    "FileSnapshot": "skynet.chat.file_snapshot",
    "FileTarget": "skynet.chat.file_snapshot",
    "build_file_snapshot": "skynet.chat.file_snapshot",
    "prepare_file_target": "skynet.chat.file_snapshot",
    "resolve_snapshot_root": "skynet.chat.file_snapshot",
    "ChatRuntimeFeature": "skynet.chat.runtime",
    "GenerationMode": "skynet.chat.generation_view",
    "GenerationViewModel": "skynet.chat.generation_view",
    "build_generation_view": "skynet.chat.generation_view",
    "ChatSession": "skynet.chat.session",
    "ChatSessionRegistry": "skynet.chat.session",
    "ChatHandle": "skynet.chat.orchestration_bridge",
    "OrchestrationClient": "skynet.chat.orchestration_bridge",
    "OrchestrationError": "skynet.chat.orchestration",
    "Stage": "skynet.chat.orchestration",
    "ChatNotFoundError": "skynet.chat.orchestration",
    "ChatNotOwnedError": "skynet.chat.orchestration",
    "DepthLimitError": "skynet.chat.orchestration",
    "ChildLimitError": "skynet.chat.orchestration",
    "ModelRequiredError": "skynet.chat.orchestration",
    "PromptRejectedError": "skynet.chat.orchestration",
    "SessionEvent": "skynet.chat.session",
    "visible_scrollbar_width": "skynet.chat.subagent",
    "ExportSummary": "skynet.chat.training_export",
    "TrainingExportOptions": "skynet.chat.training_export",
    "training_record": "skynet.chat.training_export",
    "write_training_jsonl": "skynet.chat.training_export",
}


def __getattr__(name):
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module_name), name)
    globals()[name] = value
    return value

"""Child-feature composition that must bind before Product is published."""

from skynet.ui.file_viewer import FileViewerFeature
from skynet.ui.inspector import InspectorFeature
from skynet.ui.ports.host_adapters import HostChatActions, HostToastSink


def create_file_viewer(window, product_feature):
    chat_actions = HostChatActions(window)
    return FileViewerFeature(
        chats=window.chats,
        request_for_chat=window.workspace_feature.request_for_chat,
        active_chat_id=lambda: window.active_chat_id,
        current_project_root=window.workspace_feature.current_project_root,
        settings=window.settings,
        save=product_feature.save,
        schedule_save=product_feature.schedule_save,
        toast=HostToastSink(window),
        load_revisions=window.store.load_file_revisions,
        insert_chat_text=chat_actions.add_to_composer,
        reveal_message=chat_actions.reveal_message,
        run_read=product_feature.run_read,
        parent=window,
    )


def create_inspector(window, product_feature):
    return InspectorFeature(
        chats=window.chats, connections=window.connections, settings=window.settings,
        active_chat_id=lambda: window.active_chat_id,
        request_for_chat=window.workspace_feature.request_for_chat,
        chat_context=window.workspace_feature.chat_context,
        selected_profile=window.workspace_feature.selected_profile,
        current_project_root=window.workspace_feature.current_project_root,
        redact=product_feature.redact, save=product_feature.save,
        schedule_save=product_feature.schedule_save, run_read=product_feature.run_read,
        chat_actions=HostChatActions(window),
        open_file_viewer=product_feature.open_file_viewer,
        conversation_export=lambda chat_id, parent=None: (
            window.history_feature.export_history(
                [chat_id], scope="selected", parent=parent)),
        toast=HostToastSink(window), parent=window,
    )

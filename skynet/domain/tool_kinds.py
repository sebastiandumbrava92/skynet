"""Qt-free tool-kind classification shared by config and presentation."""

from __future__ import annotations

TOOL_EVENT_KINDS = {
    'list_files': 'list',
    'read_file': 'read',
    'search_text': 'search',
    'write_file': 'file_edit',
    'edit_file': 'file_edit',
    'run_command': 'shell',
    'directory_tree': 'list',
    'file_info': 'read',
    'skynet_list_chats': 'agent',
    'skynet_read_chat': 'agent',
    'skynet_open_chat': 'agent',
    'skynet_create_chat': 'agent',
    'skynet_send_message': 'agent',
    'skynet_wait': 'agent',
    'skynet_stop_chat': 'agent',
}


def tool_event_kind(name):
    return TOOL_EVENT_KINDS.get(name, 'tool')

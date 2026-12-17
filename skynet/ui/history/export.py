"""Private, redacted conversation exports for the History feature."""

from pathlib import Path

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from skynet.chat import export_conversation
from skynet.platform.files import write_private_text


class HistoryExportMixin:
    def _export_secrets(self):
        return [profile.get('api_key', '') for profile in self._host.connections]

    def _conversation_number(self, chat):
        """Return a natural numeric identifier for a saved conversation.

        Newer records may carry an explicit ``number``. Otherwise the
        conversation's position in history is the stable, human-scale ID.
        """
        number = chat.get('number') if isinstance(chat, dict) else None
        if isinstance(number, int) and not isinstance(number, bool) and number > 0:
            return number
        if isinstance(number, str) and number.isdigit() and int(number) > 0:
            return int(number)
        chat_id = chat.get('id') if isinstance(chat, dict) else None
        if isinstance(chat_id, str) and chat_id.isdigit() and int(chat_id) > 0:
            return int(chat_id)
        for index, item in enumerate(self.chats, start=1):
            if item is chat:
                return index
        for index, item in enumerate(self.chats, start=1):
            if isinstance(item, dict) and item.get('id') == chat_id:
                return index
        return 1

    def _export_chat(self, chat_id):
        chat = next((chat for chat in self.chats if chat['id'] == chat_id), None)
        if not chat:
            return
        filename = str(self._conversation_number(chat))
        path, selected = QFileDialog.getSaveFileName(self.parent, 'Export conversation', filename,
                                                    'Markdown (*.md);;JSON (*.json)')
        if not path:
            return
        format = 'json' if Path(path).suffix.lower() == '.json' or (not Path(path).suffix and selected.startswith('JSON')) else 'markdown'
        if not Path(path).suffix:
            path += '.json' if format == 'json' else '.md'
        try:
            write_private_text(
                path,
                export_conversation(chat, format, secrets=self._export_secrets()))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self.parent, 'Export failed', str(exc))
            return
        self.status.show(f'Conversation exported to {path}', 5000)
        self.toast.show(f'Conversation exported to {Path(path).name}')

    def _copy_chat_markdown(self, chat_id):
        chat = next((chat for chat in self.chats if chat['id'] == chat_id), None)
        if not chat:
            return
        QApplication.clipboard().setText(
            export_conversation(chat, 'markdown', secrets=self._export_secrets()))
        self.toast.show('Conversation copied as Markdown.')

"""Chat file cards and the written-files rail emit viewer requests."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from skynet.ui.shared.widgets.output_widgets import OutputEventCard
from skynet.ui.shared.widgets.tool_cards import FileEditCard
from skynet.ui.shared.widgets.written_files import WrittenFileCard, WrittenFilesPanel


def _write_event(path, event_id='e1'):
    return {
        'id': event_id,
        'kind': 'file_edit',
        'name': 'write_file',
        'state': 'completed',
        'project_root': str(Path(path).parent),
        'metadata': {
            'path': Path(path).name,
            'patch': '@@ -1 +1 @@',
            'operation': 'Edited',
        },
    }


def test_file_edit_card_emits_path_and_event_id(qtbot, tmp_path):
    target = tmp_path / 'file.py'
    target.write_text('a\n', encoding='utf-8')
    card = FileEditCard(_write_event(str(target)))
    qtbot.addWidget(card)
    opened = []
    card.open_file_requested.connect(lambda path, event_id: opened.append((path, event_id)))

    card._open_file()

    assert opened == [(str(target), 'e1')]


def test_read_card_emits_path_and_event_id(qtbot, tmp_path):
    target = tmp_path / 'file.py'
    target.write_text('a\n', encoding='utf-8')
    card = OutputEventCard({
        'id': 'r1',
        'kind': 'read',
        'name': 'read_file',
        'state': 'completed',
        'project_root': str(tmp_path),
        'metadata': {'file': 'file.py'},
        'output': 'a\n',
    }, 'read')
    qtbot.addWidget(card)
    opened = []
    card.open_file_requested.connect(lambda path, event_id: opened.append((path, event_id)))

    card._open_file()

    assert opened == [(str(target), 'r1')]


def test_written_file_card_has_a_separate_view_action(qtbot):
    card = WrittenFileCard({
        'path': 'file.py',
        'name': 'file.py',
        'event_id': 'e1',
        'operation': 'Edited',
    })
    qtbot.addWidget(card)
    viewed = []
    activated = []
    card.view_requested.connect(lambda path, event_id: viewed.append((path, event_id)))
    card.activated.connect(activated.append)

    card._view()
    card._activate()

    assert viewed == [('file.py', 'e1')]
    assert activated == ['file.py']


def test_written_file_card_left_click_opens_the_viewer(qtbot):
    card = WrittenFileCard({
        'path': 'file.py',
        'name': 'file.py',
        'event_id': 'e1',
        'operation': 'Edited',
    })
    qtbot.addWidget(card)
    card.show()
    viewed = []
    activated = []
    card.view_requested.connect(lambda path, event_id: viewed.append((path, event_id)))
    card.activated.connect(activated.append)

    QTest.mouseClick(card, Qt.MouseButton.LeftButton)

    assert viewed == [('file.py', 'e1')]
    assert activated == []


def test_written_file_stats_stay_right_aligned_without_a_directory(qtbot):
    panel = WrittenFilesPanel()
    qtbot.addWidget(panel)
    panel.resize(280, 400)
    panel.set_expanded(True)
    panel.set_entries([
        {
            'path': 'CHANGELOG.md',
            'name': 'CHANGELOG.md',
            'event_id': 'e1',
            'operation': 'Edited',
            'additions': 12,
            'deletions': 3,
            'finished': 1_700_000_000,
        },
        {
            'path': 'skynet/ui/x.py',
            'name': 'x.py',
            'event_id': 'e2',
            'operation': 'Edited',
            'additions': 1_200,
            'deletions': 300,
            'finished': 1_700_000_000,
        },
    ])
    panel.show()
    qtbot.wait(20)

    root_card = panel._cards['CHANGELOG.md']
    nested_card = panel._cards['skynet/ui/x.py']

    # A root-level file has no directory to show, but the stats/time column
    # must still line up with the other cards instead of collapsing left.
    assert not root_card.path.isVisible()
    assert nested_card.path.isVisible()
    assert root_card.time.geometry().right() == nested_card.time.geometry().right()
    assert root_card.time.geometry().left() > root_card.width() // 2


def test_written_files_panel_forwards_view_requests(qtbot):
    panel = WrittenFilesPanel()
    qtbot.addWidget(panel)
    panel.set_entries([{
        'path': 'file.py',
        'name': 'file.py',
        'event_id': 'e1',
        'operation': 'Edited',
    }])
    viewed = []
    panel.view_requested.connect(lambda path, event_id: viewed.append((path, event_id)))

    panel._cards['file.py']._view()

    assert viewed == [('file.py', 'e1')]


def test_shell_card_copy_actions_acknowledge_the_click(qtbot):
    from PySide6.QtWidgets import QApplication

    from skynet.ui.shared.widgets.output_widgets import ShellEventCard

    card = ShellEventCard({
        'id': 's1',
        'kind': 'shell',
        'name': 'run_command',
        'state': 'completed',
        'arguments': {'command': 'printf done'},
        'metadata': {'command': 'printf done', 'exit_code': 0, 'output': 'done\n'},
    })
    qtbot.addWidget(card)

    QTest.mouseClick(card.copy_command, Qt.MouseButton.LeftButton)

    assert QApplication.clipboard().text() == 'printf done'
    assert card.copy_command.is_confirmed()
    assert card.copy_command.text() == ''

    QTest.mouseClick(card.copy_output, Qt.MouseButton.LeftButton)

    assert QApplication.clipboard().text() == 'done\n'
    assert card.copy_output.is_confirmed()


def test_shell_card_copy_command_uses_a_decoupled_terminal_glyph(qtbot, monkeypatch):
    from skynet.ui.shared import theme
    from skynet.ui.shared.theme import brand_marks
    from skynet.ui.shared.widgets.output_widgets import ShellEventCard

    card = ShellEventCard({
        'id': 's2',
        'kind': 'shell',
        'name': 'run_command',
        'state': 'completed',
        'arguments': {'command': 'printf done'},
        'metadata': {'command': 'printf done', 'exit_code': 0, 'output': 'done\n'},
    })
    qtbot.addWidget(card)

    prompt = theme.icon('terminal-window', theme.color('text_faint'), 13)
    assert card.copy_command.icon().cacheKey() == prompt.cacheKey()
    # Copying the command and copying its output are different actions, so the
    # two glyphs must not be mistaken for each other side by side.
    assert card.copy_output.icon().cacheKey() != prompt.cacheKey()

    # The transcript glyph is a functional icon, not the 4 x 4 picker's brand
    # mark. Changing the picker's terminal mark must leave this action alone.
    assert 'terminal-window' not in brand_marks.BRAND_MARK_PATHS
    baseline = theme.icon_pixmap(
        'terminal-window', 13, theme.color('text_faint'))
    monkeypatch.setitem(
        brand_marks.BRAND_MARK_PATHS, 'terminal',
        '<circle cx="12" cy="12" r="9"/>')
    theme._ICON_PIXMAP_CACHE.clear()
    assert theme.icon_pixmap(
        'terminal-window', 13, theme.color('text_faint')).toImage() == baseline.toImage()


def test_output_card_copy_action_acknowledges_the_click(qtbot):
    from PySide6.QtWidgets import QApplication

    from skynet.ui.shared.widgets.output_widgets import OutputEventCard

    card = OutputEventCard({
        'id': 'r1',
        'kind': 'read',
        'name': 'read_file',
        'state': 'completed',
        'metadata': {'file': 'file.py'},
        'output': 'a\n',
    }, 'read')
    qtbot.addWidget(card)

    QTest.mouseClick(card.copy_button, Qt.MouseButton.LeftButton)

    assert QApplication.clipboard().text() == 'a\n'
    assert card.copy_button.is_confirmed()
    assert card.copy_button.text() == ''


def test_file_edit_card_copy_diff_acknowledges_the_click(qtbot):
    from PySide6.QtWidgets import QApplication

    card = FileEditCard(_write_event('file.py'))
    qtbot.addWidget(card)

    QTest.mouseClick(card.copy_button, Qt.MouseButton.LeftButton)

    assert QApplication.clipboard().text() == '@@ -1 +1 @@'
    assert card.copy_button.is_confirmed()
    assert card.copy_button.text() == ''

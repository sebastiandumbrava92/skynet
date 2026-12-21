"""Centered brain mark for an empty New chat transcript."""

from __future__ import annotations


def _open_chat_window(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.resize(1240, 820)
    window.show()
    qtbot.wait(20)
    window.shell_feature.navigate("Chat")
    qtbot.wait(20)
    return window


def _close_window(qtbot, window):
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_new_chat_shows_large_centered_brain_mark_without_caption(
        qtbot, profile_home):
    window = _open_chat_window(qtbot, profile_home)
    page = window.chat_page_feature
    try:
        mark = page.empty_chat_mark
        assert mark.isVisible()
        assert mark.mark_size == 320
        assert mark.glyph_side() == 320
        assert mark.layout() is None
        assert mark.accessibleName() == "Skynet"
        assert mark.toolTip() == ""

        geometry = mark.geometry()
        area = page.chat_area.rect()
        assert geometry == area

        image = mark.grab().toImage()
        assert image.width() == area.width()
        assert image.height() == area.height()
        xs = []
        ys = []
        for y in range(image.height()):
            for x in range(image.width()):
                if image.pixelColor(x, y).alpha() > 0:
                    xs.append(x)
                    ys.append(y)
        assert xs and ys
        width = max(xs) - min(xs) + 1
        height = max(ys) - min(ys) + 1
        assert 0.8 * mark.glyph_side() <= width <= mark.glyph_side()
        assert 0.75 * mark.glyph_side() <= height <= mark.glyph_side()
        assert abs((min(xs) + max(xs)) / 2 - area.width() / 2) <= 6
        assert abs((min(ys) + max(ys)) / 2 - area.height() / 2) <= 6

        window.resize(900, 500)
        qtbot.wait(30)
        assert 0 < mark.glyph_side() < 320
    finally:
        _close_window(qtbot, window)


def _render_mark_image(mark):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QImage, QPainter, QRegion
    from PySide6.QtWidgets import QWidget

    image = QImage(mark.width(), mark.height(),
                   QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    mark.render(painter, QPoint(0, 0), QRegion(),
                QWidget.RenderFlag.DrawChildren)
    painter.end()
    return image


def test_empty_chat_mark_animates_and_respects_motion(qtbot):
    from skynet.ui.chat.empty_mark import EmptyChatMark
    from skynet.ui.shared import theme

    original = theme.theme_name()
    theme.set_theme_name("harbor")
    try:
        mark = EmptyChatMark(size=160, settings={"motion_level": "full"})
        mark.resize(260, 260)
        qtbot.addWidget(mark)
        mark.show()
        qtbot.wait(10)
        assert mark.state == "idle"
        assert mark.toolTip() == ""
        assert not mark._fallback_timer.isActive()
        before = _render_mark_image(mark)
        qtbot.wait(50)
        assert before == _render_mark_image(mark)

        mark.set_activity_rate(45.0)
        assert mark.animation_enabled
        assert mark.state == "active"
        assert mark.toolTip() == ""
        for _ in range(24):
            mark._tick(1 / 30)
        mark.update()
        qtbot.wait(10)
        assert before != _render_mark_image(mark)

        mark.set_activity_rate(0.0)
        for _ in range(180):
            mark._tick(0.05)
        mark._sync_ticker()
        assert not mark._fallback_timer.isActive()
        assert mark.state == "idle"
        mark.hide()

        blocked = EmptyChatMark(size=160, settings={"motion_level": "off"})
        qtbot.addWidget(blocked)
        blocked.show()
        qtbot.wait(10)
        try:
            assert not blocked.animation_enabled
            blocked.set_activity_rate(30.0)
            assert not blocked._fallback_timer.isActive()
        finally:
            blocked.hide()
    finally:
        theme.set_theme_name(original)


def test_empty_chat_mark_follows_shell_brain_activity(qtbot, profile_home):
    window = _open_chat_window(qtbot, profile_home)
    page = window.chat_page_feature
    try:
        mark = page.empty_chat_mark
        sidebar = window.shell_feature.brain_mark
        window.shell_feature.set_brain_activity(35.0)
        assert mark._input_rate == 35.0
        assert sidebar._input_rate == 35.0
        assert mark._agents_active
        assert sidebar._agents_active
        assert mark.state == "active"
        assert sidebar.state == "active"
        window.shell_feature.set_brain_activity(0.0, active=True)
        assert mark._agents_active
        assert sidebar._agents_active
        assert mark.state == "active"
        window.shell_feature.finish_brain_activity()
        assert mark.state == "done"
        assert sidebar.state == "done"
        window.shell_feature.set_brain_activity(0.0, active=False)
        assert mark._input_rate == 0.0
        assert not mark._agents_active
    finally:
        _close_window(qtbot, window)


def test_empty_chat_mark_tracks_empty_and_populated_chats(
        qtbot, profile_home):
    window = _open_chat_window(qtbot, profile_home)
    page = window.chat_page_feature
    try:
        mark = page.empty_chat_mark
        window.conversations.create(
            "empty-chat", title="New chat", updated=0, messages=[],
            favorite=False, archived=False, project_root="")
        page.load_chat("empty-chat")
        qtbot.wait(20)
        assert mark.isVisible()

        window.requests["pending-watch"] = {
            "chat_id": "empty-chat", "kind": "watch",
            "content": "", "thinking": "", "execution_steps": [],
            "started_at": 0.0, "connection_id": "", "connection_name": "",
            "model": "",
        }
        page.render_chat()
        qtbot.wait(20)
        assert not mark.isVisible()
        window.requests.pop("pending-watch", None)
        page.render_chat()
        qtbot.wait(20)
        assert mark.isVisible()

        window.conversations.create(
            "filled-chat", title="Filled", updated=0, messages=[],
            favorite=False, archived=False, project_root="")
        window.conversations.append_message(
            "filled-chat", {"role": "user", "content": "Hello", "created": 0})
        page.load_chat("filled-chat")
        qtbot.wait(20)
        assert not mark.isVisible()

        window.product_feature.new_chat()
        qtbot.wait(20)
        assert mark.isVisible()
    finally:
        _close_window(qtbot, window)

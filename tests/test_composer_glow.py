"""Tests for composer typing (50%) and submit (100%) border glow."""

from PySide6.QtCore import Qt, QVariantAnimation
from PySide6.QtGui import QColor, QImage, QKeyEvent
from PySide6.QtWidgets import QVBoxLayout

from skynet.ui.shared.widgets import composer as composer_module
from skynet.ui.shared.widgets.composer import Composer, ComposerShell


def _key_press(widget, key, text="", modifiers=Qt.KeyboardModifier.NoModifier):
    event = QKeyEvent(QKeyEvent.Type.KeyPress, key, modifiers, text)
    widget.keyPressEvent(event)


def _render_shell(style, *, intensity=1.0, angle=0.0):
    shell = ComposerShell()
    shell.set_glow_style(style)
    shell.resize(240, 48)
    shell._glow_intensity = intensity
    shell._sweep_angle = angle
    image = QImage(shell.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0))
    shell.render(image)
    return shell, image.convertToFormat(QImage.Format.Format_RGB32)


def test_composer_typing_and_submit_glow(qapp):
    shell = ComposerShell()
    layout = QVBoxLayout(shell)
    composer = Composer(shell)
    layout.addWidget(composer)

    assert shell.glow_intensity == 0.0
    assert shell.glow_style == "perimeter"

    for style in ("perimeter", "halo", "sweep"):
        shell.set_glow_style(style)
        assert shell.glow_style == style

        # Typing a character targets 50% glow.
        _key_press(composer, Qt.Key.Key_A, "a")
        assert shell._glow_anim.endValue() == 0.5

        # Shift+Enter inserts a newline and stays at 50% rather than 100%.
        _key_press(
            composer,
            Qt.Key.Key_Return,
            "\r",
            Qt.KeyboardModifier.ShiftModifier,
        )
        assert shell._glow_anim.endValue() == 0.5

        # Plain Enter submits and spikes to 100%.
        _key_press(composer, Qt.Key.Key_Return, "\r")
        assert shell._glow_anim.endValue() == 1.0

    # Setting style to "off" resets intensity to 0.0 and ignores pulses.
    shell.set_glow_style("off")
    assert shell.glow_intensity == 0.0
    _key_press(composer, Qt.Key.Key_B, "b")
    assert shell.glow_intensity == 0.0


def test_glow_styles_render_distinctly(qapp):
    _, perimeter = _render_shell("perimeter")
    _, halo = _render_shell("halo")
    _, sweep = _render_shell("sweep")

    assert perimeter != halo
    assert perimeter != sweep
    assert halo != sweep


def test_legacy_radiation_style_loads_as_halo(qapp):
    shell = ComposerShell()
    shell.set_glow_style("radiation")

    assert shell.glow_style == "halo"


def test_sweep_light_travels_around_the_border(qapp):
    shell, start = _render_shell("sweep", angle=0.0)
    shell._sweep_angle = 180.0
    end = QImage(shell.size(), QImage.Format.Format_ARGB32)
    end.fill(QColor(0, 0, 0))
    shell.render(end)

    assert start != end.convertToFormat(QImage.Format.Format_RGB32)


def test_submit_does_not_restart_a_running_sweep(qtbot):
    shell = ComposerShell()
    shell.set_glow_style("sweep")
    shell.pulse_typing()
    qtbot.wait(140)

    before = shell._sweep_angle
    assert before > 0.0

    # Submit brightens the glow but must not snap the light back to zero.
    shell.pulse_submit()
    assert shell._sweep_angle >= before

    qtbot.wait(60)
    assert shell._sweep_angle > before


def test_glow_uses_theme_accent_not_selection_color(qapp, monkeypatch):
    monkeypatch.setattr(composer_module, "color", lambda _key: "#ff3300")
    _, image = _render_shell("perimeter")

    def red_glow_pixel(x, y):
        pixel = QColor(image.pixel(x, y))
        return (pixel.red() > 110
                and pixel.red() > pixel.green() + 35
                and pixel.red() > pixel.blue() + 35)

    assert any(red_glow_pixel(x, y)
               for y in range(image.height())
               for x in range(image.width()))


def test_reset_glow_stops_motion(qapp):
    shell = ComposerShell()
    shell.set_glow_style("sweep")
    shell._glow_intensity = 0.8
    shell._sweep_anim.start()

    shell.reset_glow()

    assert shell.glow_intensity == 0.0
    assert shell._glow_anim.state() != QVariantAnimation.State.Running
    assert shell._sweep_anim.state() != QVariantAnimation.State.Running


def test_sweep_loops_while_lit_and_parks_when_resting(qapp):
    shell = ComposerShell()
    shell.set_glow_style("sweep")
    assert shell._sweep_anim.loopCount() == -1

    shell._glow_intensity = 0.5
    shell._ensure_sweep()
    assert shell._sweep_anim.state() == QVariantAnimation.State.Running

    # Fading the border to rest also parks the comet instead of leaving a
    # hidden animation running forever.
    shell._glow_intensity = 0.0
    shell._on_glow_finished()
    assert shell._sweep_anim.state() != QVariantAnimation.State.Running

    # Switching away from Sweep while it is lit stops the loop immediately.
    shell._glow_intensity = 0.5
    shell._ensure_sweep()
    shell.set_glow_style("halo")
    assert shell._sweep_anim.state() != QVariantAnimation.State.Running


def test_send_button_pulses_submit_glow(qtbot, profile_home, monkeypatch):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    window.shell_feature.navigate("Chat")
    qtbot.wait(20)

    page = window.chat_page_feature
    sent = []
    monkeypatch.setattr(
        page.actions, "send_message", lambda: sent.append(True))
    page.composer.setPlainText("hello")
    qtbot.wait(10)
    assert page.send_button.isEnabled()

    page.send_button.click()

    assert sent
    assert page.composer_shell._glow_anim.endValue() == 1.0

    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)

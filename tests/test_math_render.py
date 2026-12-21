"""LaTeX math rendering stays inside Qt Markdown and leaves code untouched."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QTextDocument

from skynet.ui.shared.widgets.markdown import MarkdownView, split_markdown_chunks
from skynet.ui.shared.widgets.math_render import (
    MATH_SCHEME,
    clear_math_cache,
    math_spans,
    render_math,
)


@pytest.fixture(autouse=True)
def _clear_render_cache():
    clear_math_cache()
    yield
    clear_math_cache()


def _spans(text):
    return [(span.start, span.end, span.latex, span.display)
            for span in math_spans(text)]


def test_scans_inline_and_display_math():
    text = "Energy is $E=mc^2$ and $$\\int_0^1 x\\,dx$$."

    assert _spans(text) == [
        (10, 18, "E=mc^2", False),
        (23, 41, "\\int_0^1 x\\,dx", True),
    ]


def test_scans_backslash_delimiters():
    text = "Use \\(a+b\\) and \\[c+d\\]."

    assert _spans(text) == [
        (4, 11, "a+b", False),
        (16, 23, "c+d", True),
    ]


def test_ignores_fenced_code_inline_code_and_escaped_dollars():
    text = (
        "```\n$x$\n```\n"
        "`$y$` and \\$z\\$"
    )

    assert _spans(text) == []


def test_ignores_currency_and_unclosed_delimiters():
    assert _spans("It costs $5 and $10.") == []
    assert _spans("$10$") == []
    assert _spans("unclosed $x") == []


def test_ignores_indented_code_but_not_list_continuations():
    assert _spans("paragraph\n\n    $x$") == []
    assert _spans("- item\n    $x$") == [(11, 14, "x", False)]


def test_multiline_display_math_is_one_span():
    text = "before\n$$\n\\frac{a}{b}\n$$\nafter"

    spans = _spans(text)

    assert len(spans) == 1
    assert spans[0][2] == "\n\\frac{a}{b}\n"
    assert spans[0][3] is True


@pytest.mark.slow
def test_multiline_display_math_renders():
    image = render_math(
        "\n\\frac{a}{b}\n", display=True, color="#e8e8e8",
        font_px=14.0, font_descent=4.0)

    assert image is not None
    assert image.display is True


def test_chunk_splitter_does_not_cut_a_formula():
    formula = "$" + "x" * 120 + "$"
    text = "intro " + formula + " outro"

    chunks = split_markdown_chunks(text, limit=40)

    assert "".join(chunks) == text
    assert any(formula in chunk for chunk in chunks)


def test_renderer_produces_transparent_svg():
    image = render_math(
        "E=mc^2", display=False, color="#e8e8e8", font_px=14.0,
        font_descent=4.0)

    assert image is not None
    assert image.url.startswith(f"{MATH_SCHEME}://")
    assert image.svg.startswith(b"<?xml")
    assert b"<svg" in image.svg
    assert b"fill: #ffffff" not in image.svg
    assert image.width > 0
    assert image.height > 0
    assert b"#e8e8e8" in image.svg


def test_renderer_reuses_cached_images():
    first = render_math(
        "x^2", display=False, color="#e8e8e8", font_px=14.0,
        font_descent=4.0)
    second = render_math(
        "x^2", display=False, color="#e8e8e8", font_px=14.0,
        font_descent=4.0)

    assert first is second


def test_renderer_rejects_unsupported_environments():
    image = render_math(
        "\\begin{matrix}a&b\\\\c&d\\end{matrix}", display=True,
        color="#e8e8e8", font_px=14.0, font_descent=4.0)

    assert image is None


def test_renderer_translates_extensible_arrows():
    image = render_math(
        "\\text{Routine} \\xrightarrow{\\text{Observation}} \\text{Profile}",
        display=True, color="#e8e8e8", font_px=14.0, font_descent=4.0)

    assert image is not None


def test_renderer_translates_arrows_with_both_labels():
    image = render_math(
        "\\xrightarrow[below]{above}",
        display=True, color="#e8e8e8", font_px=14.0, font_descent=4.0)

    assert image is not None


def test_renderer_translates_stackrel():
    image = render_math(
        "\\stackrel{top}{\\sim}",
        display=True, color="#e8e8e8", font_px=14.0, font_descent=4.0)

    assert image is not None


def test_tall_inline_formula_uses_middle_alignment():
    image = render_math(
        "\\sum_{i=1}^{n} i^2", display=False, color="#e8e8e8",
        font_px=14.0, font_descent=4.0)

    assert image is not None
    assert image.alignment == "middle"


def test_short_inline_formula_uses_baseline_alignment():
    image = render_math(
        "x", display=False, color="#e8e8e8", font_px=14.0,
        font_descent=4.0)

    assert image is not None
    assert image.alignment == "baseline"


def test_markdown_view_replaces_math_with_image_resources(qtbot):
    view = MarkdownView()
    qtbot.addWidget(view)
    view.resize(600, 300)
    view.show()

    view.set_markdown("Energy is $E=mc^2$.")

    assert view._math_resources
    assert "\ufffc" in view.document().toPlainText()
    assert MATH_SCHEME in view.document().toHtml()
    url = next(iter(view._math_resources))
    resource = view.loadResource(
        QTextDocument.ResourceType.ImageResource, QUrl(url))
    assert resource is not None
    assert bytes(resource).startswith(b"<?xml")


def test_markdown_view_leaves_code_and_currency_untouched(qtbot):
    view = MarkdownView()
    qtbot.addWidget(view)

    view.set_markdown("`$x$`\n\n```\n$y$\n```\n\nIt costs $5 and $10.")

    assert view._math_resources == {}
    assert "$x$" in view.document().toPlainText()
    assert "$y$" in view.document().toPlainText()


def test_markdown_view_centers_display_math(qtbot):
    view = MarkdownView()
    qtbot.addWidget(view)
    view.resize(600, 300)
    view.show()

    view.set_markdown("$$\\int_0^1 x\\,dx$$")

    block = view.document().firstBlock()
    assert block.blockFormat().alignment() & Qt.AlignmentFlag.AlignHCenter


def test_markdown_view_keeps_inline_math_left_aligned(qtbot):
    view = MarkdownView()
    qtbot.addWidget(view)
    view.resize(600, 300)
    view.show()

    view.set_markdown("$x$")

    block = view.document().firstBlock()
    assert not (block.blockFormat().alignment()
                & Qt.AlignmentFlag.AlignHCenter)


def test_wide_display_math_scales_to_the_view_width(qtbot):
    view = MarkdownView()
    qtbot.addWidget(view)
    view.resize(220, 300)
    view.show()
    wide = " + ".join(f"x_{{{index}}}" for index in range(40))

    view.set_markdown(f"$${wide}$$")
    view.resize(220, 300)

    block = view.document().firstBlock()
    fragment = block.begin().fragment()
    image = fragment.charFormat().toImageFormat()
    assert image.width() <= view.viewport().width()


def test_markdown_view_falls_back_to_source_for_unsupported_math(qtbot):
    view = MarkdownView()
    qtbot.addWidget(view)
    view.resize(600, 300)
    view.show()

    view.set_markdown("$$\\begin{matrix}1&2\\\\3&4\\end{matrix}$$")

    assert view._math_resources == {}
    assert "begin{matrix}" in view.document().toPlainText()

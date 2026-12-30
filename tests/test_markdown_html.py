"""Bare angle-bracket placeholders must not swallow the rest of a response."""

from __future__ import annotations

from skynet.ui.shared.widgets.markdown import (
    MarkdownView,
    ResponseView,
    escape_raw_html,
    markdown_parts,
    normalize_strong_emphasis,
)
from skynet.ui.shared.widgets.math_render import MATH_SCHEME


def test_escapes_bare_placeholder_tags():
    escaped = escape_raw_html('shows "Verifies · <shell>" and "Verified by · <edit>"')

    assert escaped == 'shows "Verifies · \\<shell>" and "Verified by · \\<edit>"'


def test_leaves_code_regions_verbatim():
    text = "`<shell>`\n\n```\n<shell>\n```\n\n    <shell>\n"

    assert escape_raw_html(text) == text


def test_preserves_autolinks_and_existing_escapes():
    text = "see <https://example.com/a> and <dev@example.com> or \\<shell>"

    assert escape_raw_html(text) == text


def test_preserves_bracketed_link_destinations():
    assert escape_raw_html("[label](<a b>) tail") == "[label](<a b>) tail"
    definition = "[label]: <a b>\n"
    assert escape_raw_html(definition) == definition


def test_ignores_brackets_that_cannot_open_a_tag():
    assert escape_raw_html("a < b and 3<4") == "a < b and 3<4"


def test_escapes_a_list_item_continuation_but_not_its_code():
    text = "- item\n\n    text <shell> more\n\n        code <shell> here"

    escaped = escape_raw_html(text)

    assert "text \\<shell> more" in escaped
    assert "code <shell> here" in escaped


def test_markdown_view_keeps_prose_after_placeholder(qtbot):
    view = MarkdownView()
    qtbot.addWidget(view)
    text = (
        '- **Drawer "Related" list** (`graph_drawer.py:50`): on the edit node it '
        'shows **"Verifies · <shell>"** (outgoing branch), and on the shell node '
        'it shows **"Verified by · <edit>"** (incoming branch) — again presenting '
        'the edit as the verifier.'
    )

    view.set_markdown(text)

    plain = view.document().toPlainText()
    assert '"Verifies · <shell>"' in plain
    assert '"Verified by · <edit>"' in plain
    assert plain.rstrip().endswith("again presenting the edit as the verifier.")


def test_response_view_incremental_parts_match_full_parse(qtbot):
    view = ResponseView(MarkdownView)
    qtbot.addWidget(view)
    view.set_streaming(True)
    text = ""
    chunks = [
        "intro\n\n", "```py\n", "print(", "1)", "\n", "``", "`\n\n",
        "tail prose\n",
    ]
    for chunk in chunks:
        text += chunk
        view.set_markdown(text)
    view.set_streaming(False)

    parsed = view._parsed_parts
    assert [(kind, language, value, closed)
            for kind, language, value, closed in parsed] == markdown_parts(text)
    assert view.text() == text


def test_response_view_incremental_code_fence_split_mid_header(qtbot):
    view = ResponseView(MarkdownView)
    qtbot.addWidget(view)
    view.set_streaming(True)
    text = ""
    chunks = ["```py", "thon\nprint(1)\n", "```"]
    for chunk in chunks:
        text += chunk
        view.set_markdown(text)
        assert view._parsed_parts == markdown_parts(text)
    view.set_streaming(False)
    assert view._parsed_parts == markdown_parts(text)
    assert view.text() == text


def test_trims_spaces_inside_strong_emphasis():
    assert normalize_strong_emphasis("** text **") == "**text**"
    assert normalize_strong_emphasis("** text**") == "**text**"
    assert normalize_strong_emphasis("**text **") == "**text**"
    assert normalize_strong_emphasis("before ** text ** after") == (
        "before **text** after")


def test_emphasis_normalization_skips_code_and_escapes():
    text = "`** text **`\n\n```\n** text **\n```\n\n    ** text **\n\n\\** text **"
    assert normalize_strong_emphasis(text) == text


def test_markdown_view_renders_bold_after_display_math(qtbot):
    view = MarkdownView()
    qtbot.addWidget(view)
    view.resize(600, 300)
    view.show()

    view.set_markdown(
        "$$\\xrightarrow{\\text{step}} \\text{end}$$\n\n"
        "** text **")
    html = view.document().toHtml()

    assert MATH_SCHEME in html
    assert "**" not in view.document().toPlainText()
    assert "font-weight:600" in html or "font-weight:700" in html

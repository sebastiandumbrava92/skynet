"""Bare angle-bracket placeholders must not swallow the rest of a response."""

from __future__ import annotations

from skynet.ui.shared.widgets.markdown import MarkdownView, escape_raw_html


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

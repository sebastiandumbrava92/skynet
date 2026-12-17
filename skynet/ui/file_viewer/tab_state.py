"""Serialization for one File Viewer tab's UI and reader state."""

from __future__ import annotations


def save_tab_state(tab) -> dict:
    return {
        "mode": tab._mode,
        "wrap": tab._wrap,
        "highlight": tab._highlight,
        "side_by_side": tab._side_by_side,
        "word_diff": tab._word_diff,
        "more_context": tab._more_context,
        "ignore_ws": tab._ignore_ws,
        "all_context": tab._all_context,
        "find_case": tab.case_button.isChecked(),
        "find_word": tab.word_button.isChecked(),
        "find_regex": tab.regex_button.isChecked(),
        "find_query": tab.find_edit.text(),
        "revision": tab._current_revision_key(),
        "text_scroll": tab.text.verticalScrollBar().value(),
        "diff_scroll": tab.diff_scroll.verticalScrollBar().value(),
        "change_index": tab._diff_change_index,
        "font_size": tab.text.font_size,
        "splitter": list(tab.splitter.sizes()),
    }


def restore_tab_state(tab, state) -> None:
    state = state if isinstance(state, dict) else {}
    mode = state.get("mode")
    tab.set_mode("changes" if mode == "changes" else "file")
    tab.set_wrapped(bool(state.get("wrap", False)))
    tab.set_highlight(bool(state.get("highlight", True)))
    tab.set_side_by_side(bool(state.get("side_by_side", False)))
    tab.set_word_diff(bool(state.get("word_diff", True)))
    tab.set_more_context(bool(state.get("more_context", False)))
    tab.set_ignore_whitespace(bool(state.get("ignore_ws", False)))
    tab.set_all_context(bool(state.get("all_context", False)))
    for button, key in (
            (tab.case_button, "find_case"),
            (tab.word_button, "find_word"),
            (tab.regex_button, "find_regex")):
        button.blockSignals(True)
        button.setChecked(bool(state.get(key, False)))
        button.blockSignals(False)
    tab.text.set_font_size(state.get("font_size", tab.text.font_size))
    sizes = state.get("splitter")
    if isinstance(sizes, (list, tuple)) and len(sizes) == 2:
        try:
            values = [int(value) for value in sizes]
        except (TypeError, ValueError):
            values = []
        if values and all(value >= 0 for value in values) and sum(values) > 0:
            tab.splitter.setSizes(values)


def restore_reader_state(tab, state) -> None:
    state = state if isinstance(state, dict) else {}
    for key, widget in (
            ("text_scroll", tab.text.verticalScrollBar()),
            ("diff_scroll", tab.diff_scroll.verticalScrollBar())):
        value = state.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            widget.setValue(value)
    count = tab._diff_change_count
    index = state.get("change_index")
    if count:
        index = (index if isinstance(index, int)
                 and not isinstance(index, bool) else 0)
        tab._diff_change_index = max(0, min(count - 1, index))
    else:
        tab._diff_change_index = 0
    tab._sync_change_nav()
    query = state.get("find_query")
    if isinstance(query, str) and query:
        tab.find_edit.setText(query)
        tab._find_timer.stop()
        tab._refresh_search(move=False)
    else:
        tab.find_edit.clear()

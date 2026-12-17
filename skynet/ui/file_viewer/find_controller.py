"""Find-in-file and find-in-changes behaviour for one File Viewer tab."""

from __future__ import annotations


def _target(tab):
    return tab.diff if tab._mode == "changes" else tab.text


def query_changed(tab):
    tab._find_timer.stop()
    has_query = bool(tab.find_edit.text())
    tab.find_clear_action.setVisible(has_query)
    if has_query:
        tab._find_timer.start()
    else:
        refresh(tab)


def options_changed(tab):
    tab._find_timer.stop()
    refresh(tab)


def refresh(tab, move=True):
    query = tab.find_edit.text()
    if not query:
        tab.text.set_search("", move=False)
        tab.diff.set_search("", move=False)
        return
    _target(tab).set_search(
        query,
        case_sensitive=tab.case_button.isChecked(),
        whole_words=tab.word_button.isChecked(),
        regex=tab.regex_button.isChecked(),
        move=move,
    )


def sync_status(tab):
    target = _target(tab)
    if not tab.find_edit.text():
        tab.find_status.setText("")
    elif not target.search_valid:
        tab.find_status.setText("Invalid regex")
    elif not target.match_count:
        tab.find_status.setText("No matches")
    else:
        count = target.match_count
        total = f"{count}+" if target.match_limit_reached else str(count)
        if target.current_match:
            tab.find_status.setText(f"{target.current_match} of {total}")
        else:
            tab.find_status.setText(
                f"{total} match" + ("" if count == 1 else "es"))


def find(tab, backward=False):
    if not tab.find_edit.text():
        return
    tab._find_timer.stop()
    refresh(tab, move=False)
    _target(tab).find_next(backward=backward)


def close_find(tab):
    if tab.find_edit.text() or tab.find_edit.hasFocus():
        tab.find_edit.clear()
        _target(tab).setFocus()

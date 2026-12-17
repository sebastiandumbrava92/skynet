"""Unified and side-by-side diff rendering for edit and approval views."""
import difflib
import html
import re

from pygments import highlight, lex
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_for_filename
from pygments.lexers.special import TextLexer
from pygments.util import ClassNotFound
from PySide6.QtCore import QRegularExpression, Signal
from PySide6.QtGui import (
    QColor,
    QFontDatabase,
    QTextCursor,
    QTextDocument,
    QTextOption,
)
from PySide6.QtWidgets import QFrame, QSizePolicy, QTextBrowser, QTextEdit

from skynet.ui.shared.theme import (
    color,
    mono_font_family,
    syntax_style,
    theme_colors,
)


def _diff_rows(patch):
    rows = []
    old_line = new_line = 0
    in_hunk = False
    hunk = re.compile(r'^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@')
    for line in patch.splitlines():
        match = hunk.match(line)
        if match:
            in_hunk = True
            old_line, new_line = int(match.group(1)), int(match.group(2))
            rows.append(('hunk', None, None, line))
        elif not in_hunk and line.startswith(('--- ', '+++ ')):
            continue
        elif line.startswith('\\'):
            rows.append(('meta', None, None, line))
        elif line.startswith('+'):
            rows.append(('add', None, new_line, line[1:]))
            new_line += 1
        elif line.startswith('-'):
            rows.append(('del', old_line, None, line[1:]))
            old_line += 1
        elif line.startswith(' '):
            rows.append(('context', old_line, new_line, line[1:]))
            old_line += 1
            new_line += 1
        else:
            rows.append(('meta', None, None, line))
    return rows


def diff_changed_lines(patch):
    """Return the new-file line numbers added by a unified patch."""
    return {
        new_line
        for kind, _old_line, new_line, _text in _diff_rows(patch or '')
        if kind == 'add' and new_line is not None
    }


def diff_line_stats(patch):
    """Return ``(additions, deletions)`` represented by a unified patch."""
    additions = deletions = 0
    for kind, _old_line, _new_line, _text in _diff_rows(patch or ''):
        if kind == 'add':
            additions += 1
        elif kind == 'del':
            deletions += 1
    return additions, deletions


def _change_row_indexes(rows):
    """Return the first row of each contiguous change block."""
    indexes = []
    in_change = False
    for index, row in enumerate(rows):
        changed = row[0] in ('add', 'del')
        if changed and not in_change:
            indexes.append(index)
        in_change = changed
    if indexes:
        return indexes
    return [index for index, row in enumerate(rows) if row[0] == 'hunk']


def _line_link(markup, line):
    """Wrap diff markup in a link that asks the viewer to open ``line``."""
    if line is None:
        return markup
    return (
        f'<a href="skynet-line:{int(line)}" '
        f'style="color:inherit; text-decoration:none;">{markup}</a>')


def _diff_lexer(path):
    try:
        return get_lexer_for_filename(path or 'diff.txt')
    except ClassNotFound:
        return TextLexer()


def _token_offsets(tokens):
    """Return the character offset of each token boundary."""
    offsets = [0]
    for token in tokens:
        offsets.append(offsets[-1] + len(token))
    return offsets


def _word_ranges(old, new):
    """Return the per-side character ranges whose words changed."""
    old_tokens = re.findall(r'\w+|\s+|[^\w\s]', old)
    new_tokens = re.findall(r'\w+|\s+|[^\w\s]', new)
    matcher = difflib.SequenceMatcher(
        None, old_tokens, new_tokens, autojunk=False)
    old_offsets = _token_offsets(old_tokens)
    new_offsets = _token_offsets(new_tokens)
    old_ranges = []
    new_ranges = []
    for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if tag == 'equal':
            continue
        if old_start < old_end:
            old_ranges.append((old_offsets[old_start], old_offsets[old_end]))
        if new_start < new_end:
            new_ranges.append((new_offsets[new_start], new_offsets[new_end]))
    return old_ranges, new_ranges


def _word_map(rows):
    """Map changed-row indexes to the character ranges with changed words."""
    mapping = {}
    index = 0
    while index < len(rows):
        if rows[index][0] not in ('add', 'del'):
            index += 1
            continue
        deletions = []
        additions = []
        while index < len(rows) and rows[index][0] in ('add', 'del'):
            kind, _old, _new, text = rows[index]
            if kind == 'del':
                deletions.append((index, text))
            else:
                additions.append((index, text))
            index += 1
        for (old_index, old_text), (new_index, new_text) in zip(
                deletions, additions, strict=False):
            old_ranges, new_ranges = _word_ranges(old_text, new_text)
            if old_ranges:
                mapping[old_index] = old_ranges
            if new_ranges:
                mapping[new_index] = new_ranges
    return mapping


def _token_css(style, ttype):
    """Return the inline CSS for one Pygments token."""
    entry = style.style_for_token(ttype)
    if not entry:
        return ''
    parts = []
    if entry.get('color'):
        parts.append(f'color:#{entry["color"]}')
    if entry.get('bold'):
        parts.append('font-weight:bold')
    if entry.get('italic'):
        parts.append('font-style:italic')
    if entry.get('underline'):
        parts.append('text-decoration:underline')
    return '; '.join(parts)


def _highlight_ranges(text, lexer, style, ranges, word_bg):
    """Render ``text`` with syntax colors and changed-word backgrounds."""
    try:
        pieces = []
        position = 0
        range_index = 0
        limit = len(text)
        for ttype, value in lex(text, lexer):
            if not value or position >= limit:
                break
            if position + len(value) > limit:
                value = value[:limit - position]
            end = position + len(value)
            cursor = position
            css = _token_css(style, ttype)
            while cursor < end:
                while (range_index < len(ranges)
                       and ranges[range_index][1] <= cursor):
                    range_index += 1
                changed = False
                if (range_index < len(ranges)
                        and ranges[range_index][0] < end):
                    start, finish = ranges[range_index]
                    if start <= cursor < finish:
                        segment_end = min(end, finish)
                        changed = True
                    else:
                        segment_end = min(end, start)
                else:
                    segment_end = end
                chunk = html.escape(text[cursor:segment_end])
                segment_css = css
                if changed:
                    background = f'background:{word_bg}; border-radius:2px'
                    segment_css = f'{css}; {background}' if css else background
                pieces.append(f'<span style="{segment_css}">{chunk}</span>'
                              if segment_css else chunk)
                cursor = segment_end
            position = end
        return ''.join(pieces)
    except Exception:  # noqa: BLE001 - boundary: surface failure without crashing
        return html.escape(text)


def _diff_html(patch, path, word_level=True, line_links=False):
    rows = _diff_rows(patch)
    c = theme_colors()
    if not rows:
        return f'<pre style="margin:0;color:{c["text_muted"]};">No textual changes.</pre>', 0
    changes = {row_index: number
               for number, row_index in enumerate(_change_row_indexes(rows))}
    lexer = _diff_lexer(path)
    style = (f"margin:0; font-family:'{mono_font_family()}',monospace; "
             "white-space:pre;")
    cells = []
    style_obj = syntax_style()
    formatter = HtmlFormatter(
        nowrap=True, noclasses=True, style=style_obj)
    word_map = (_word_map(rows)
                if word_level and len(rows) <= 4000 else {})
    for row_index, (kind, old, new, text) in enumerate(rows):
        if kind == 'hunk':
            hunk = html.escape(text)
            if row_index in changes:
                hunk = (
                    f'<a name="file-change-{changes[row_index]}">{hunk}</a>')
            cells.append(
                f'<tr bgcolor="{c["hunk_bg"]}"><td colspan="4">'
                f'<pre style="{style} color:{c["hunk_text"]};">{hunk}</pre>'
                '</td></tr>')
            continue
        if kind == 'meta':
            cells.append(
                f'<tr bgcolor="{c["diff_meta_bg"]}"><td colspan="4">'
                f'<pre style="{style} color:{c["diff_meta_text"]};">{html.escape(text)}</pre>'
                '</td></tr>')
            continue
        if kind == 'add':
            background, code_color, sign_color, sign = (
                c['diff_add_bg'], c['diff_add_text'], c['success'], '+')
        elif kind == 'del':
            background, code_color, sign_color, sign = (
                c['diff_del_bg'], c['diff_del_text'], c['danger'], '-')
        else:
            background, code_color, sign_color, sign = (
                c['surface_alt'], c['text'], c['text_faint'], ' ')
        if row_index in word_map:
            word_bg = (c['diff_add_word_bg'] if kind == 'add'
                       else c['diff_del_word_bg'])
            code = _highlight_ranges(
                text, lexer, style_obj, word_map[row_index], word_bg)
        else:
            try:
                code = highlight(text, lexer, formatter).rstrip('\n')
            except Exception:  # noqa: BLE001 - boundary: surface failure without crashing
                # Fall back to escaped text when the lexer rejects the input.
                code = html.escape(text)
        link = new if line_links else None
        number = _line_link(new if new is not None else '', link)
        code = _line_link(code or '&nbsp;', link)
        sign_html = sign
        if row_index in changes:
            sign_html = (
                f'<a name="file-change-{changes[row_index]}">{sign}</a>')
        cells.append(
            f'<tr bgcolor="{background}">'
            f'<td width="34" align="right" style="color:{c["text_muted"]}; padding-right:5px;">{old if old is not None else ""}</td>'
            f'<td width="34" align="right" style="color:{c["text_muted"]}; padding-right:5px;">{number}</td>'
            f'<td width="16" style="color:{sign_color}; padding-right:5px;">{sign_html}</td>'
            f'<td width="100%"><pre style="{style} color:{code_color};">{code}</pre></td>'
            '</tr>')
    table = ('<table width="100%" cellspacing="0" cellpadding="1" '
             'style="border-collapse:collapse;">' + ''.join(cells) + '</table>')
    return table, len(rows)


def _split_html(patch, path, word_level=True, line_links=False):
    rows = _diff_rows(patch)
    c = theme_colors()
    if not rows:
        return f'<pre style="margin:0;color:{c["text_muted"]};">No textual changes.</pre>', 0
    changes = {row_index: number
               for number, row_index in enumerate(_change_row_indexes(rows))}
    lexer = _diff_lexer(path)
    style_obj = syntax_style()
    formatter = HtmlFormatter(
        nowrap=True, noclasses=True, style=style_obj)
    style = (f"margin:0; font-family:'{mono_font_family()}',monospace; "
             "white-space:pre-wrap; word-break:break-word;")
    word_map = (_word_map(rows)
                if word_level and len(rows) <= 4000 else {})
    table_open = (
        '<table width="100%" cellspacing="0" cellpadding="1" '
        'style="border-collapse:collapse;table-layout:fixed;">')
    cells = [table_open]
    height = 0

    def code_html(index, text, word_bg=None):
        if index in word_map and word_bg is not None:
            return _highlight_ranges(
                text, lexer, style_obj, word_map[index], word_bg)
        try:
            return highlight(text, lexer, formatter).rstrip('\n')
        except Exception:  # noqa: BLE001 - boundary: surface failure without crashing
            return html.escape(text)

    def code_cell(line_number, code, background, text_color,
                  sign_color='', sign='', line_link=None, anchor=''):
        number = _line_link(
            line_number if line_number is not None else '', line_link)
        code = _line_link(code or '&nbsp;', line_link)
        sign_html = (f'<a name="{anchor}">{sign}</a>' if anchor else sign)
        return (
            f'<td width="34" align="right" '
            f'style="color:{c["text_muted"]}; padding-right:5px; '
            f'background:{background};">{number}</td>'
            f'<td width="50%" style="background:{background};">'
            f'<pre style="{style} color:{text_color};">'
            f'<span style="color:{sign_color};">{sign_html}</span> {code}'
            '</pre></td>')

    index = 0
    while index < len(rows):
        kind, old, new, text = rows[index]
        if kind in ('hunk', 'meta'):
            background = c['hunk_bg'] if kind == 'hunk' else c['diff_meta_bg']
            text_color = c['hunk_text'] if kind == 'hunk' else c['diff_meta_text']
            label = html.escape(text)
            if index in changes:
                label = f'<a name="file-change-{changes[index]}">{label}</a>'
            cells.append(
                f'<tr bgcolor="{background}"><td colspan="4">'
                f'<pre style="{style} color:{text_color};">{label}</pre>'
                '</td></tr>')
            index += 1
            continue
        if kind in ('del', 'add'):
            deletions = []
            additions = []
            while index < len(rows) and rows[index][0] in ('del', 'add'):
                row_kind, row_old, row_new, row_text = rows[index]
                if row_kind == 'del':
                    deletions.append((index, row_old, row_text))
                else:
                    additions.append((index, row_new, row_text))
                index += 1
            for pair in range(max(len(deletions), len(additions))):
                old_item = deletions[pair] if pair < len(deletions) else None
                new_item = additions[pair] if pair < len(additions) else None
                old_number, old_html = (
                    (old_item[1], code_html(
                        old_item[0], old_item[2], c['diff_del_word_bg']))
                    if old_item else (None, "&nbsp;"))
                new_number, new_html = (
                    (new_item[1], code_html(
                        new_item[0], new_item[2], c['diff_add_word_bg']))
                    if new_item else (None, "&nbsp;"))
                new_link = new_number if line_links else None
                old_anchor = (
                    f"file-change-{changes[old_item[0]]}"
                    if old_item and old_item[0] in changes else '')
                new_anchor = (
                    f"file-change-{changes[new_item[0]]}"
                    if new_item and new_item[0] in changes else '')
                cells.append(
                    '<tr>'
                    + code_cell(
                        old_number, old_html, c['diff_del_bg'],
                        c['diff_del_text'], c['danger'],
                        '-' if old_item else '', anchor=old_anchor)
                    + code_cell(
                        new_number, new_html, c['diff_add_bg'],
                        c['diff_add_text'], c['success'],
                        '+' if new_item else '', line_link=new_link,
                        anchor=new_anchor)
                    + '</tr>')
                height += 1
            continue
        code = code_html(index, text)
        new_link = new if line_links else None
        cells.append(
            '<tr>'
            + code_cell(old, code, c['surface_alt'], c['text'],
                        c['text_faint'], ' ')
            + code_cell(new, code, c['surface_alt'], c['text'],
                        c['text_faint'], ' ', line_link=new_link)
            + '</tr>')
        height += 1
        index += 1
    cells.append('</table>')
    return ''.join(cells), max(1, height)


class DiffView(QTextBrowser):
    """Read-only syntax-highlighted unified diff."""

    line_clicked = Signal(int)
    search_changed = Signal()
    _MATCH_LIMIT = 2000

    def __init__(self, parent=None, expand=False, line_links=False):
        super().__init__(parent)
        self._source = None
        self._expand = bool(expand)
        self._side_by_side = False
        self._word_level = True
        self._line_links = bool(line_links)
        self._change_count = 0
        self._search_query = ''
        self._search_case = False
        self._search_word = False
        self._search_regex = False
        self._search_valid = True
        self._search_matches = []
        self._search_index = -1
        self._search_truncated = False
        self.setReadOnly(True)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.setWordWrapMode(QTextOption.WrapMode.NoWrap)
        self.setStyleSheet(
            f'QTextBrowser {{ background: {color("code_bg")}; border: none; padding: 8px; }}')
        policy = (QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
                  if self._expand else QSizePolicy.Policy.Fixed)
        self.setSizePolicy(*policy)
        self.anchorClicked.connect(self._anchor_clicked)

    @property
    def change_count(self):
        return self._change_count

    def change_offset(self, index):
        """Return the document y offset of hunk ``index``, if it exists."""
        name = f'file-change-{index}'
        block = self.document().begin()
        while block.isValid():
            iterator = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                if (fragment.isValid()
                        and name in fragment.charFormat().anchorNames()):
                    cursor = QTextCursor(self.document())
                    cursor.setPosition(fragment.position())
                    return max(0, self.cursorRect(cursor).top())
                iterator += 1
            block = block.next()
        return None

    def _anchor_clicked(self, url):
        target = url.toString()
        prefix = 'skynet-line:'
        if not target.startswith(prefix):
            return
        try:
            line = int(target[len(prefix):])
        except ValueError:
            return
        if line > 0:
            self.line_clicked.emit(line)

    @property
    def search_valid(self):
        return self._search_valid

    @property
    def match_count(self):
        return len(self._search_matches)

    @property
    def match_limit_reached(self):
        return self._search_truncated

    @property
    def current_match(self):
        if 0 <= self._search_index < len(self._search_matches):
            return self._search_index + 1
        return 0

    def set_search(self, query, *, case_sensitive=False, whole_words=False,
                   regex=False, move=True):
        self._search_query = str(query or '')
        self._search_case = bool(case_sensitive)
        self._search_word = bool(whole_words)
        self._search_regex = bool(regex)
        self._update_search(move=bool(move))

    def _update_search(self, move):
        self._search_valid = True
        self._search_matches = []
        self._search_index = -1
        self._search_truncated = False
        if self._search_query:
            matches, error, truncated = self._collect_matches()
            if error:
                self._search_valid = False
            else:
                self._search_matches = matches
                self._search_truncated = truncated
        if move and self._search_matches:
            self._search_index = self._index_from_cursor(include_current=True)
            self._select_match(self._search_index)
        self.setExtraSelections(self._search_selections())
        self.search_changed.emit()

    def _collect_matches(self):
        document = self.document()
        matches = []
        cursor = QTextCursor(document)
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        if self._search_regex:
            pattern = QRegularExpression(self._search_query)
            if not pattern.isValid():
                return [], 'Invalid regular expression', False
            options = pattern.patternOptions()
            if not self._search_case:
                options |= QRegularExpression.PatternOption.CaseInsensitiveOption
            if self._search_word:
                pattern.setPattern(f'\\b(?:{pattern.pattern()})\\b')
            pattern.setPatternOptions(options)
            finder = pattern
            flags = QTextDocument.FindFlags()
        else:
            finder = self._search_query
            flags = QTextDocument.FindFlags()
            if self._search_case:
                flags |= QTextDocument.FindFlag.FindCaseSensitively
            if self._search_word:
                flags |= QTextDocument.FindFlag.FindWholeWords
        while True:
            found = document.find(finder, cursor, flags)
            if found.isNull():
                break
            start = found.selectionStart()
            end = found.selectionEnd()
            if end <= start:
                if not cursor.movePosition(
                        QTextCursor.MoveOperation.NextCharacter):
                    break
                continue
            matches.append((start, end))
            if len(matches) >= self._MATCH_LIMIT:
                return matches, '', True
            cursor.setPosition(end)
        return matches, '', False

    def _search_selections(self):
        if not self._search_matches:
            return []
        normal = QColor(theme_colors().get('selection', color('selection')))
        current_bg = QColor(theme_colors().get('accent', color('selection')))
        current_fg = QColor(theme_colors().get('accent_text', color('text')))
        selections = []
        for index, (start, end) in enumerate(self._search_matches):
            cursor = QTextCursor(self.document())
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            if index == self._search_index:
                selection.format.setBackground(current_bg)
                selection.format.setForeground(current_fg)
            else:
                selection.format.setBackground(normal)
            selections.append(selection)
        return selections

    def _index_from_cursor(self, backward=False, include_current=False):
        if not self._search_matches:
            return -1
        cursor = self.textCursor()
        if backward:
            boundary = (cursor.selectionStart() if cursor.hasSelection()
                        else cursor.position())
            for index in range(len(self._search_matches) - 1, -1, -1):
                if self._search_matches[index][1] <= boundary:
                    return index
            return len(self._search_matches) - 1
        if cursor.hasSelection():
            boundary = (cursor.selectionStart() if include_current
                        else cursor.selectionEnd())
        else:
            boundary = cursor.position()
        for index, (start, _end) in enumerate(self._search_matches):
            if start >= boundary:
                return index
        return 0

    def _select_match(self, index):
        if not 0 <= index < len(self._search_matches):
            return
        start, end = self._search_matches[index]
        cursor = QTextCursor(self.document())
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def find_next(self, backward=False):
        if not self._search_query or not self._search_matches:
            return False
        cursor = self.textCursor()
        if self._search_index >= 0:
            start, end = self._search_matches[self._search_index]
            if (cursor.selectionStart(), cursor.selectionEnd()) != (start, end):
                self._search_index = -1
        if self._search_index < 0:
            self._search_index = self._index_from_cursor(backward=backward)
        else:
            step = -1 if backward else 1
            self._search_index = (
                self._search_index + step) % len(self._search_matches)
        self._select_match(self._search_index)
        self.setExtraSelections(self._search_selections())
        self.search_changed.emit()
        return True

    def apply_theme(self):
        self.setStyleSheet(
            f'QTextBrowser {{ background: {color("code_bg")}; border: none; padding: 8px; }}')
        source = self._source
        self._source = None
        if source:
            self.set_diff(*source)

    def set_side_by_side(self, enabled):
        enabled = bool(enabled)
        if self._side_by_side == enabled:
            return
        self._side_by_side = enabled
        source = self._source
        self._source = None
        if source:
            self.set_diff(*source)

    def set_word_level(self, enabled):
        enabled = bool(enabled)
        if self._word_level == enabled:
            return
        self._word_level = enabled
        source = self._source
        self._source = None
        if source:
            self.set_diff(*source)

    def set_diff(self, patch, path=''):
        if self._source == (patch, path):
            return
        self._source = (patch, path)
        if not patch:
            self._change_count = 0
            self.clear()
            self._search_matches = []
            self._search_index = -1
            self.setExtraSelections([])
            self.hide()
            return
        self._change_count = len(_change_row_indexes(_diff_rows(patch)))
        if self._side_by_side:
            html_text, rows = _split_html(
                patch, path, word_level=self._word_level,
                line_links=self._line_links)
        else:
            html_text, rows = _diff_html(
                patch, path, word_level=self._word_level,
                line_links=self._line_links)
        self.setHtml(html_text)
        if self._expand:
            # The inspector owns the surrounding scroll area and wants long
            # patches to grow instead of scrolling inside a 420px box.
            self.setMinimumHeight(max(80, rows * 20 + 20))
            self.setMaximumHeight(16777215)
        else:
            self.setFixedHeight(max(80, min(420, rows * 20 + 20)))
        if self._search_query:
            self._update_search(move=False)
        self.show()

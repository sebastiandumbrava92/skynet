"""Glyph regions shared by rich text streaming views."""

from __future__ import annotations

import unicodedata
from difflib import SequenceMatcher

from PySide6.QtCore import QRectF
from PySide6.QtGui import QRegion

_ZERO_WIDTH_JOINER = "\u200d"
_VARIATION_SELECTORS = frozenset("\ufe0e\ufe0f")
_MODIFIER_RANGES = ((0x1F3FB, 0x1F3FF),)
# A rewrite longer than this skips one reveal rather than diffing a long
# document on the UI thread. The next ordinary delta resumes the animation.
_REWRITE_DIFF_LIMIT = 8_000


def _is_extending(ch):
    """Return true for code points drawn inside the preceding character."""
    if ch is None:
        return True
    if unicodedata.combining(ch) or ch == _ZERO_WIDTH_JOINER:
        return True
    if ch in _VARIATION_SELECTORS:
        return True
    codepoint = ord(ch)
    if 0xFE00 <= codepoint <= 0xFE0F or 0xE0100 <= codepoint <= 0xE01EF:
        return True
    return any(low <= codepoint <= high for low, high in _MODIFIER_RANGES)


def _append_flags(old_text, new_text):
    """Map appended UTF-16 positions back to their Python characters."""
    appended = new_text[len(old_text):]
    flags = []
    for ch in appended:
        flags.append(ch)
        if ord(ch) > 0xFFFF:
            flags.append(None)
    start = len(old_text.encode("utf-16-le", errors="surrogatepass")) // 2
    return start, flags


def _is_subsequence(candidate, source):
    """Return whether every character of ``candidate`` appears in ``source``."""
    remaining = iter(source)
    return all(character in remaining for character in candidate)


def text_rewrite_append_start(old_text, new_text):
    """Return where newly appended glyphs start after a rendered rewrite.

    Closing a Markdown delimiter removes its markers from text that has
    already been painted, so ``new_text`` no longer starts with ``old_text``
    even though the source only grew. Treating the whole rewritten span as an
    append makes the top of the response animate again. Return ``None`` when
    the update only deleted or rewrote old glyphs, otherwise return the index
    in ``new_text`` from which every following glyph is new.
    """
    old_text = old_text or ""
    new_text = new_text or ""
    if not new_text:
        return None
    if new_text.startswith(old_text):
        return len(old_text)
    if old_text.startswith(new_text):
        return len(new_text)
    # The common close-delimiter case deletes markers and leaves the visible
    # text alone. A subsequence check avoids diffing the whole response.
    if _is_subsequence(new_text, old_text):
        return None
    if max(len(old_text), len(new_text)) > _REWRITE_DIFF_LIMIT:
        return None
    insert_start = None
    matcher = SequenceMatcher(None, old_text, new_text, autojunk=False)
    for tag, _old_start, _old_end, new_start, _new_end in matcher.get_opcodes():
        if tag == "insert":
            if insert_start is None:
                insert_start = new_start
            continue
        if insert_start is not None:
            # Old or rewritten glyphs follow the insertion. Do not resume the
            # reveal from the middle of already-rendered content.
            return None
    return insert_start


def layout_append_cells(block, first, last, origin, clip, flags=None,
                        flag_start=0):
    """Return per-character rectangles for one appended block segment."""
    layout = block.layout()
    cells = []
    first_line = layout.lineForTextPosition(first)
    last_line = layout.lineForTextPosition(max(first, last - 1))
    if not first_line.isValid() or not last_line.isValid():
        return cells
    for index in range(first_line.lineNumber(), last_line.lineNumber() + 1):
        line = layout.lineAt(index)
        begin = max(first, line.textStart())
        finish = min(last, line.textStart() + line.textLength())
        if finish <= begin:
            continue
        # Walk the line once: each cursor query is the previous character's
        # end, so one cursorToX call per glyph replaces two.
        start_x, _ = line.cursorToX(begin)
        for position in range(begin, finish):
            end_x, _ = line.cursorToX(position + 1)
            if flags is not None:
                offset = position - flag_start
                ch = flags[offset] if 0 <= offset < len(flags) else None
                if _is_extending(ch):
                    start_x = end_x
                    continue
            left, right = sorted((start_x, end_x))
            start_x = end_x
            if right - left <= 0.01:
                continue
            cell = QRectF(
                origin.x() + left, origin.y() + line.y(),
                right - left, line.height())
            cell = cell.intersected(QRectF(clip))
            if not cell.isEmpty():
                cells.append(cell)
    return cells


def text_append_cells(view, old_text, new_text):
    """Return one rectangle per appended character in viewport coordinates."""
    if not new_text or old_text == new_text or not new_text.startswith(old_text):
        return []
    start, flags = _append_flags(old_text, new_text)
    end = len(new_text.encode("utf-16-le", errors="surrogatepass")) // 2
    document = view.document()
    clip = view.viewport().rect()
    cells = []
    block = document.findBlock(start)
    while block.isValid() and block.position() < end:
        first = max(0, start - block.position())
        last = min(block.length() - 1, end - block.position())
        # Block layouts inside tables use coordinates relative to their cell.
        origin = document.documentLayout().blockBoundingRect(block).topLeft()
        origin.setX(origin.x() - view.horizontalScrollBar().value())
        origin.setY(origin.y() - view.verticalScrollBar().value())
        cells.extend(layout_append_cells(
            # Layout positions are relative to this block; flags are relative
            # to the appended document range. Translate the flag origin too,
            # otherwise later paragraphs read out of range and lose all cells.
            block, first, last, origin, clip, flags, start - block.position()))
        block = block.next()
    return cells


def text_document_cells(view, start=0, end=None):
    """Return one rectangle per visible character in a document range.

    ``start`` and ``end`` are UTF-16 document positions, matching Qt's text
    cursor indexing. The default range covers the whole document for one-shot
    entrances; streaming callers bound it to the active reveal window so the
    geometry pass stays constant-time as a long response grows.
    """
    document = view.document()
    clip = view.viewport().rect()
    cells = []
    block = document.findBlock(max(0, int(start)))
    limit = None if end is None else max(0, int(end))
    while block.isValid() and (limit is None or block.position() < limit):
        layout = block.layout()
        if layout is not None and block.length() > 1:
            first = max(0, int(start) - block.position())
            last = block.length() - 1
            if limit is not None:
                last = min(last, limit - block.position())
            if last > first:
                origin = document.documentLayout().blockBoundingRect(block).topLeft()
                origin.setX(origin.x() - view.horizontalScrollBar().value())
                origin.setY(origin.y() - view.verticalScrollBar().value())
                cells.extend(layout_append_cells(
                    block, first, last, origin, clip))
        block = block.next()
    return cells


def text_append_region(view, old_text, new_text):
    """Return the viewport region occupied by newly appended plain text."""
    if not new_text or old_text == new_text or not new_text.startswith(old_text):
        return None
    # QTextDocument positions count UTF-16 code units, unlike Python's
    # Unicode code points. Glyph runs also account for bidi text, combining
    # marks, ligatures and the ink extending beyond a cursor advance.
    start = len(old_text.encode("utf-16-le", errors="surrogatepass")) // 2
    end = len(new_text.encode("utf-16-le", errors="surrogatepass")) // 2
    document = view.document()
    region = QRegion()
    block = document.findBlock(start)
    while block.isValid() and block.position() < end:
        layout = block.layout()
        first = max(0, start - block.position())
        last = min(block.length() - 1, end - block.position())
        origin = document.documentLayout().blockBoundingRect(block).topLeft()
        origin.setX(origin.x() - view.horizontalScrollBar().value())
        origin.setY(origin.y() - view.verticalScrollBar().value())
        first_line = layout.lineForTextPosition(first)
        last_line = layout.lineForTextPosition(max(first, last - 1))
        if not first_line.isValid() or not last_line.isValid():
            block = block.next()
            continue
        for index in range(first_line.lineNumber(), last_line.lineNumber() + 1):
            line = layout.lineAt(index)
            begin = max(first, line.textStart())
            finish = min(last, line.textStart() + line.textLength())
            if finish <= begin:
                continue
            # Per-line bounds avoid a wrapped run's bounding rectangle
            # covering old words on the first line of an append.
            for run in line.glyphRuns(begin, finish - begin):
                rect = run.boundingRect().translated(origin).toAlignedRect()
                region |= QRegion(rect.adjusted(-1, -1, 1, 2))
        block = block.next()
    region &= QRegion(view.viewport().rect())
    return region if not region.isEmpty() else None

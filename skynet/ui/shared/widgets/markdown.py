"""Focused markdown widgets."""

import re
from functools import lru_cache
from math import ceil

from PySide6.QtCore import QByteArray, QEvent, Qt, QTimer
from PySide6.QtGui import (
    QDesktopServices,
    QFont,
    QFontMetricsF,
    QTextCharFormat,
    QTextCursor,
    QTextImageFormat,
)
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QFrame,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.shared.theme import (
    MARKDOWN_BODY_PX,
    color,
    markdown_css,
    text_scale,
)
from skynet.ui.shared.widgets.code_block import CodeBlock
from skynet.ui.shared.widgets.components import (
    release_focus_before_removal,
)
from skynet.ui.shared.widgets.math_render import (
    MATH_SCHEME,
    MathImage,
    math_spans,
    render_math,
    skip_fenced_block,
    skip_inline_code,
)
from skynet.ui.shared.widgets.stream_buffer import (
    STREAM_FLUSH_MS,
    StreamTextBuffer,
)
from skynet.ui.shared.widgets.text_regions import (
    text_append_cells,
    text_append_region,
    text_document_cells,
    text_rewrite_append_start,
)


def markdown_parts(text):
    """Split CommonMark-style fenced blocks.

    Returns ``(kind, language, value, closed)`` tuples. ``closed`` is false only
    for a code fence that is still open, which lets the streaming view avoid
    syntax-highlighting an unfinished block.
    """
    if '```' not in text and '~~~' not in text:
        return [('markdown', '', text, True)]
    parts = []
    prose = []
    lines = text.splitlines(keepends=True)
    index = 0
    while index < len(lines):
        match = _FENCE_OPEN.match(lines[index])
        if not match or (match[1][0] == '`' and '`' in match[2]):
            prose.append(lines[index]); index += 1
            continue
        if prose:
            parts.append(('markdown', '', ''.join(prose), True)); prose = []
        fence = match[1]
        language = match[2].strip().split()[0] if match[2].strip() else ''
        index += 1
        code = []
        closed = False
        closing_pattern = _fence_close_pattern(fence[0], len(fence))
        while index < len(lines):
            if closing_pattern.match(lines[index]):
                index += 1
                closed = True
                break
            code.append(lines[index]); index += 1
        parts.append(('code', language, ''.join(code), closed))
    if prose or not parts:
        parts.append(('markdown', '', ''.join(prose), True))
    return parts


_FENCE_OPEN = re.compile(r'^ {0,3}(`{3,}|~{3,})([^\r\n]*)(?:\r?\n)?$')


@lru_cache(maxsize=32)
def _fence_close_pattern(character, length):
    return re.compile(
        r'^ {0,3}' + re.escape(character) + '{' + str(length) + r',}'
        r'[ \t]*(?:\r?\n)?$')


_HTML_TAG_START = re.compile(r"</?[A-Za-z]")
_AUTOLINK = re.compile(
    r"<[A-Za-z][A-Za-z0-9+.\-]{1,31}:[^\s<>]*>"
    r"|<[A-Za-z0-9.!#$%&'*+/=?^_`{|}~\-]+@[A-Za-z0-9\-]+"
    r"(?:\.[A-Za-z0-9\-]+)*>")
_CONTAINER_LINE = re.compile(r"\s*(?:[-+*]|\d{1,9}[.)])(?:\s|$)|\s*>")


_LINK_DEFINITION = re.compile(r" {0,3}\[[^\]\n]+\]:[ \t]*<")


def _opens_container(line):
    """True when the line starts a list item or block quote."""
    return bool(_CONTAINER_LINE.match(line))


def _opens_link_destination(line, index):
    """True when ``<`` starts a bracketed link destination, not a tag."""
    cursor = index - 1
    while cursor >= 0 and line[cursor] in ' \t':
        cursor -= 1
    if cursor < 0 or line[cursor] != '(':
        return False
    cursor -= 1
    while cursor >= 0 and line[cursor] in ' \t':
        cursor -= 1
    return cursor >= 0 and line[cursor] == ']'


def _escape_inline_tags(line):
    """Escape opening brackets of tag-like tokens on one prose line."""
    if '<' not in line:
        return line
    if _LINK_DEFINITION.match(line):
        return line
    out = []
    index = 0
    length = len(line)
    while index < length:
        character = line[index]
        if character == '\\' and index + 1 < length:
            out.append(line[index:index + 2])
            index += 2
            continue
        if character == '`':
            end = skip_inline_code(line, index)
            out.append(line[index:end])
            index = end
            continue
        if character == '<' and _opens_link_destination(line, index):
            close = line.find('>', index + 1)
            end = length if close < 0 else close + 1
            out.append(line[index:end])
            index = end
            continue
        if character == '<' and _HTML_TAG_START.match(line, index):
            autolink = _AUTOLINK.match(line, index)
            if autolink is not None:
                out.append(autolink.group(0))
                index = autolink.end()
                continue
            out.append('\\<')
            index += 1
            continue
        out.append(character)
        index += 1
    return ''.join(out)


_STRONG_EMPHASIS = re.compile(r"\*\*([ \t]*)([^\n]*?)([ \t]*)\*\*")


def _is_escaped_text(text, index):
    backslashes = 0
    cursor = index - 1
    while cursor >= 0 and text[cursor] == "\\":
        backslashes += 1
        cursor -= 1
    return backslashes % 2 == 1


def _normalize_strong_segment(segment):
    if "**" not in segment:
        return segment
    out = []
    previous = 0
    for match in _STRONG_EMPHASIS.finditer(segment):
        if (_is_escaped_text(segment, match.start())
                or _is_escaped_text(segment, match.end() - 2)):
            continue
        leading, content, trailing = match.groups()
        content = content.strip(" \t")
        if not content or (not leading and not trailing):
            continue
        out.append(segment[previous:match.start()])
        out.append(f"**{content}**")
        previous = match.end()
    if not out:
        return segment
    out.append(segment[previous:])
    return "".join(out)


def _normalize_emphasis_line(line):
    if "**" not in line:
        return line
    out = []
    start = 0
    index = 0
    length = len(line)
    while index < length:
        character = line[index]
        if character == '\\' and index + 1 < length:
            index += 2
            continue
        if character == '`':
            out.append(_normalize_strong_segment(line[start:index]))
            end = skip_inline_code(line, index)
            out.append(line[index:end])
            start = end
            index = end
            continue
        index += 1
    out.append(_normalize_strong_segment(line[start:]))
    return ''.join(out)


def normalize_strong_emphasis(text):
    """Trim padding spaces inside ``** strong **`` markers on prose lines.

    Model output often leaves a space before a closing ``**``. CommonMark
    treats that as literal text rather than emphasis, so the response shows
    raw asterisks instead of bold. Inline code, fenced blocks, indented code,
    and escaped markers are left untouched.
    """
    if "**" not in text:
        return text
    out = []
    index = 0
    length = len(text)
    indented_code = False
    blank_before = True
    last_prose = ''
    while index < length:
        if index == 0 or text[index - 1] == '\n':
            fence_end = skip_fenced_block(text, index)
            if fence_end is not None:
                out.append(text[index:fence_end])
                index = fence_end
                indented_code = False
                blank_before = False
                last_prose = ''
                continue
        newline = text.find('\n', index)
        end = length if newline < 0 else newline + 1
        body = text[index:end].rstrip('\r\n')
        if not body.strip():
            out.append(text[index:end])
            blank_before = True
            index = end
            continue
        starts_indented = body.startswith(('    ', '\t'))
        if starts_indented and (
                indented_code
                or (blank_before and not _opens_container(last_prose))):
            indented_code = True
            out.append(text[index:end])
            blank_before = False
            index = end
            continue
        indented_code = False
        blank_before = False
        last_prose = body
        out.append(_normalize_emphasis_line(body))
        out.append(text[index + len(body):end])
        index = end
    return ''.join(out)


def escape_raw_html(text):
    """Make tag-like tokens literal so Qt renders them instead of eating them.

    ``QTextDocument``'s Markdown importer discards raw HTML, and an opening tag
    that never closes takes the rest of the document with it. Model output
    writes placeholders such as ``<shell>`` or ``<edit>`` as prose, so a single
    such token silently truncates the visible response. Backslash-escaping the
    opening bracket keeps the text identical on screen (Qt renders ``\\<`` as
    ``<``) while leaving nothing for the HTML importer to consume.

    Fenced blocks, indented code, inline code spans, existing escapes, and
    autolinks are copied unchanged so code stays verbatim and links stay
    clickable.
    """
    if '<' not in text:
        return text
    out = []
    index = 0
    length = len(text)
    indented_code = False
    blank_before = True
    last_prose = ''
    while index < length:
        if index == 0 or text[index - 1] == '\n':
            fence_end = skip_fenced_block(text, index)
            if fence_end is not None:
                out.append(text[index:fence_end])
                index = fence_end
                indented_code = False
                blank_before = False
                last_prose = ''
                continue
        newline = text.find('\n', index)
        end = length if newline < 0 else newline + 1
        body = text[index:end].rstrip('\r\n')
        if not body.strip():
            out.append(text[index:end])
            blank_before = True
            index = end
            continue
        starts_indented = body.startswith(('    ', '\t'))
        # An indented line is code only when no list or quote item owns it;
        # otherwise it is a paragraph continuation and must be escaped too.
        if starts_indented and (
                indented_code
                or (blank_before and not _opens_container(last_prose))):
            indented_code = True
            out.append(text[index:end])
            blank_before = False
            index = end
            continue
        indented_code = False
        blank_before = False
        last_prose = body
        out.append(_escape_inline_tags(body) + text[index + len(body):end])
        index = end
    return ''.join(out)


MARKDOWN_CHUNK_LIMIT = 3_000


def split_markdown_chunks(text, limit=MARKDOWN_CHUNK_LIMIT):
    """Split prose into deterministic, append-stable Markdown chunks.

    Boundaries prefer blank lines, then single newlines, and only fall back to
    a hard cut for an extremely long single paragraph. Because each cut is
    searched from the same starting offset, appending text cannot move an
    earlier chunk boundary.
    """
    text = text or ''
    if not text or len(text) <= limit:
        return [text]
    chunks = []
    start = 0
    length = len(text)
    math_ranges = (
        [(span.start, span.end) for span in math_spans(text)]
        if "$" in text or "\\" in text else []
    )
    while length - start > limit:
        cut = start + limit
        floor = start + limit // 2
        split = text.rfind('\n\n', floor, cut)
        if split >= 0:
            split += 2
        else:
            split = text.rfind('\n', floor, cut)
            if split >= 0:
                split += 1
            else:
                split = cut
        if split <= start:
            split = cut
        # A table needs its header and delimiter in the same document as its
        # rows. Never freeze a chunk in the middle of a pipe-table run.
        line_start = text.rfind('\n', start, split - 1) + 1
        line_end = text.find('\n', split)
        if line_end < 0:
            line_end = length
        if '|' in text[line_start:line_end]:
            table_start = line_start
            while table_start > start:
                previous_start = text.rfind('\n', start, table_start - 1) + 1
                if '|' not in text[previous_start:table_start]:
                    break
                table_start = previous_start
            if table_start > start:
                split = table_start
            else:
                split = line_end + (line_end < length)
                while split < length:
                    row_end = text.find('\n', split)
                    if row_end < 0:
                        row_end = length
                    if '|' not in text[split:row_end]:
                        break
                    split = row_end + (row_end < length)
        # A formula is one visual object. Never let a chunk boundary cut it in
        # half, even when the formula itself is wider than the chunk limit.
        for math_start, math_end in math_ranges:
            if math_start < split < math_end:
                split = math_start if math_start > start else math_end
                break
        chunks.append(text[start:split])
        start = split
    chunks.append(text[start:])
    return chunks



class MarkdownBlock(QWidget):
    """Append-stable Markdown: only the last chunk re-parses while streaming."""

    def __init__(self, markdown_factory, parent=None):
        super().__init__(parent)
        self.markdown_factory = markdown_factory
        self.views = []
        self._text = ''
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.layout = layout

    def set_markdown(self, text, *, compute_append=True):
        text = text or ''
        self._text = text
        chunks = split_markdown_chunks(text)
        while len(self.views) < len(chunks):
            view = self.markdown_factory(self)
            self.views.append(view)
            self.layout.addWidget(view)
            view.show()
        self.layout.activate()
        for view, chunk in zip(self.views, chunks, strict=False):
            if getattr(view, '_markdown_source', None) != chunk:
                view.set_markdown(chunk, compute_append=compute_append)
        while len(self.views) > len(chunks):
            view = self.views.pop()
            release_focus_before_removal(view)
            self.layout.removeWidget(view)
            view.hide()
            view.deleteLater()
        self.layout.invalidate()
        self.updateGeometry()

    def apply_theme(self):
        for view in self.views:
            view.apply_theme()



class ResponseView(QWidget):
    """Keep prose in Qt Markdown and render fenced code with its own copy action.

    Streaming responses grow with their content inside the transcript.
    """

    def __init__(self, markdown_factory, parent=None):
        super().__init__(parent)
        self.markdown_factory = markdown_factory
        self.parts = []
        self._source_text = ''
        self._parsed_parts = []
        self._streaming = False
        self._unclosed_code = False
        self._height_sync_timer = QTimer(self)
        self._height_sync_timer.setSingleShot(True)
        self._height_sync_timer.timeout.connect(self._sync_height)
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(8)
        self._parts_layout = self.layout
        self._reveal_callback = None
        self._before_update_callback = None
        self._motion_enabled = None
        self._stream_buffer = StreamTextBuffer()
        self._chunk_timer = QTimer(self)
        self._chunk_timer.setInterval(STREAM_FLUSH_MS)
        self._chunk_timer.timeout.connect(self._flush_pending_text)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def _queue_height_sync(self):
        """Re-measure after child Markdown views finish reflowing.

        A Markdown view reflows to its final height one layout pass after its
        width is assigned. Measuring immediately would keep the previous
        (often much larger) height, leaving the text centered in a mostly
        empty card. Coalesce the follow-up pass instead of measuring inline.
        """
        timer = getattr(self, '_height_sync_timer', None)
        if timer is not None:
            timer.start(0)

    def event(self, event):
        # Child parts post a LayoutRequest when their size hint changes after a
        # Markdown reflow or code highlight. Pick that up so the response view
        # can shrink or grow with its content.
        if event.type() == QEvent.Type.LayoutRequest:
            self._queue_height_sync()
        return super().event(event)

    def set_streaming(self, streaming):
        streaming = bool(streaming)
        changed = streaming != self._streaming
        if not streaming:
            self._chunk_timer.stop()
            pending = self._stream_buffer.take()
            if pending is not None:
                # Keep the streaming flag for the final queued delta so the
                # reveal callback still animates completion-only text.
                self._apply_markdown(pending)
            self._streaming = False
            if self._unclosed_code and self._source_text:
                # A still-open fenced block was rendered in streaming mode;
                # finalize it once without re-parsing closed code blocks.
                self._apply_markdown(self._source_text)
        else:
            self._streaming = True
        if changed:
            self._sync_height()
            self._queue_height_sync()

    def set_reveal_callback(self, callback, *, before_update=None, enabled=None):
        """Connect presentation callbacks without coupling rendering to motion.

        Release snapshots before changing documents or replacing child widgets.
        ``enabled`` is evaluated per update so policy changes take effect live.
        """
        self._reveal_callback = callback
        self._before_update_callback = before_update
        self._motion_enabled = enabled

    def _flush_pending_text(self):
        text = self._stream_buffer.take()
        self._chunk_timer.stop()
        if text is not None:
            self._apply_markdown(text)

    def last_part(self):
        if not self.parts:
            return None
        kind, widget = self.parts[-1]
        if kind == "markdown":
            views = getattr(widget, "views", None)
            if views:
                view = views[-1]
                viewport = getattr(view, "viewport", None)
                return kind, viewport() if callable(viewport) else view
        return kind, widget

    def text(self):
        return self._source_text

    def set_markdown(self, text, streaming=None):
        text = text or ''
        if streaming is not None:
            self.set_streaming(streaming)
        motion_enabled = self._motion_enabled is None or self._motion_enabled()
        if (self._reveal_callback is not None and self._streaming
                and self._source_text and motion_enabled):
            self._stream_buffer.queue(text)
            if not self._chunk_timer.isActive():
                self._chunk_timer.start()
            return
        self._stream_buffer.clear()
        self._chunk_timer.stop()
        self._apply_markdown(text)

    def _update_code_part(self, widget, language, value, closed, created, reveal_active):
        # Highlight only once the fence closes; an open block stays
        # plain text so Pygments does not re-tokenize every chunk.
        block_streaming = bool(self._streaming and not closed)
        if block_streaming:
            self._unclosed_code = True
        code_state = (language, value, block_streaming)
        if not created and getattr(widget, "_rendered_code_state", None) == code_state:
            return None
        old_plain = None
        if reveal_active:
            old_plain = (
                "" if created
                else getattr(widget, "_rendered_plain", None))
            if old_plain is None:
                old_plain = widget.view.document().toPlainText()
        widget.update_code(language, value, streaming=block_streaming)
        widget._rendered_code_state = code_state
        if not reveal_active:
            widget._rendered_plain = None
            return None
        new_plain = widget.view.document().toPlainText()
        widget._rendered_plain = new_plain
        if new_plain == old_plain:
            return None
        widget.view._append_region = text_append_region(
            widget.view, old_plain, new_plain)
        widget.view._append_cells = text_append_cells(
            widget.view, old_plain, new_plain)
        widget.view._append_rewritten = False
        return widget.view

    def _activate_reveal_ancestors(self):
        # Growing the document changes child heights before Qt updates
        # the containing layouts. Scope synchronous activation to the
        # enclosing scroll container rather than walking up to the window.
        ancestor = self
        while ancestor is not None:
            layout = QWidget.layout(ancestor)
            if layout is not None:
                layout.activate()
            parent = ancestor.parentWidget()
            if isinstance(parent, QAbstractScrollArea):
                break
            ancestor = parent

    def _apply_markdown(self, text):
        previous = self._source_text
        # Finalization still visits code blocks to finish syntax highlighting.
        if text == previous and self._streaming:
            return
        # A prefix append keeps the existing snapshot geometry valid: the
        # append reveal extends its clock instead of being torn down and
        # restarted at every delta boundary. Finalization may trim trailing
        # whitespace, leaving the new text as a prefix of the old snapshot;
        # that is still a continuation and must not cancel the running reveal.
        prefix_append = bool(previous) and bool(text) and text.startswith(previous)
        appended = prefix_append or (
            bool(previous) and bool(text) and previous.startswith(text))
        if self._before_update_callback is not None and not appended:
            self._before_update_callback()
        self._source_text = text
        self._unclosed_code = False
        parts = None
        if prefix_append and self._parsed_parts:
            delta = text[len(previous):]
            if (delta and '```' not in delta and '~~~' not in delta
                    and delta[0] not in '`~'):
                kind, language, value, closed = self._parsed_parts[-1]
                if kind == 'code' and not closed:
                    # Only extend the code body once the opening fence line is
                    # complete. A chunk can end mid-header (for example
                    # "```py" followed by "thon\\n..."), where deltas still
                    # belong to the language/info string, not the code body.
                    if value or previous.endswith('\n'):
                        parts = [
                            *self._parsed_parts[:-1],
                            ('code', language, value + delta, False),
                        ]
                elif kind == 'markdown':
                    parts = [
                        *self._parsed_parts[:-1],
                        ('markdown', language, value + delta, True),
                    ]
                elif previous.endswith('\n'):
                    parts = [
                        *self._parsed_parts,
                        ('markdown', '', delta, True),
                    ]
        if parts is None:
            parts = markdown_parts(text)
        self._parsed_parts = parts
        motion_enabled = self._motion_enabled is None or self._motion_enabled()
        reveal_active = bool(
            self._reveal_callback is not None
            and self._streaming
            and motion_enabled
        )
        changed_views = []
        for index, (kind, language, value, closed) in enumerate(parts):
            if index < len(self.parts) and self.parts[index][0] != kind:
                while len(self.parts) > index:
                    _, widget = self.parts.pop()
                    release_focus_before_removal(widget)
                    self._parts_layout.removeWidget(widget); widget.hide(); widget.deleteLater()
            created = index == len(self.parts)
            if created:
                widget = (CodeBlock(language, value, self) if kind == 'code'
                          else MarkdownBlock(self.markdown_factory, self))
                self.parts.append((kind, widget)); self._parts_layout.addWidget(widget)
                widget.show()
                self._parts_layout.activate()
            else:
                widget = self.parts[index][1]
            if kind == 'code':
                changed_view = self._update_code_part(
                    widget, language, value, closed, created, reveal_active)
                if changed_view is not None:
                    changed_views.append(changed_view)
            elif created or getattr(widget, "_text", None) != value:
                old_sources = (
                    {
                        id(v): getattr(v, '_markdown_source', '')
                        for v in widget.views
                    }
                    if reveal_active else None
                )
                widget.set_markdown(value, compute_append=reveal_active)
                if reveal_active and old_sources is not None:
                    changed_views.extend(
                        v for v in widget.views
                        if old_sources.get(id(v), '') != getattr(v, '_markdown_source', '')
                        and (getattr(v, '_append_cells', None)
                             or getattr(v, '_append_rewritten', False)))
        while len(self.parts) > len(parts):
            _, widget = self.parts.pop()
            release_focus_before_removal(widget)
            self._parts_layout.removeWidget(widget); widget.hide(); widget.deleteLater()
        self._parts_layout.invalidate()
        self._sync_height()
        if (reveal_active and changed_views
                and text != previous and prefix_append):
            self._activate_reveal_ancestors()
            for current_view in changed_views:
                self._reveal_callback(previous, text, current_view)
        if not self._streaming:
            # Code blocks and Markdown views finalize their heights on the next
            # layout pass; recompute once so the completed card is fully sized.
            QTimer.singleShot(0, self, self.refresh_height)

    def refresh_height(self):
        self._sync_height()

    def _sync_height(self):
        self._parts_layout.activate()
        inner = self._parts_layout.sizeHint().height()
        target = 0 if self._streaming and not self._source_text else max(1, inner)
        if self.height() != target:
            self.setFixedHeight(target)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_height()
        # The children reflow to the new width after this event, so measure
        # once more when that pass has settled.
        self._queue_height_sync()



class MarkdownView(QTextBrowser):
    """A non-scrolling, height-adjusting view for assistant Markdown."""

    def __init__(self, parent=None):
        super().__init__(parent)
        # A newly built card has not received its layout width yet. Until the
        # first resize arrives, the viewport reports Qt's small default width;
        # reflowing there would fix a wildly over-tall height that the chat
        # scroll logic briefly treats as the real document size.
        self._layout_width_ready = False
        self.setReadOnly(True)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.anchorClicked.connect(lambda url: QDesktopServices.openUrl(url) if url.scheme() in ("http", "https", "mailto") else None)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setContentsMargins(0, 0, 0, 0)
        self.setStyleSheet(
            f"QTextBrowser {{ background: transparent; border: none; "
            f"color: {color('text')}; padding: 0; }}")
        self.document().setDocumentMargin(0)
        self.document().setDefaultStyleSheet(markdown_css())
        self.document().documentLayout().documentSizeChanged.connect(self._sync_height)
        self._append_region = None
        self._append_cells = []
        self._append_plain_start = 0
        # True when this update re-rendered earlier text (for example a
        # closing delimiter), so an existing reveal must not treat the whole
        # rewritten span as newly appended glyphs.
        self._append_rewritten = False
        self._math_resources: dict[str, bytes] = {}
        self._math_images: dict[str, MathImage] = {}
        self._math_layout_width = 0

    def loadResource(self, resource_type, url):
        if url.scheme().lower() == MATH_SCHEME:
            svg = getattr(self, "_math_resources", {}).get(url.toString())
            return QByteArray(svg) if svg is not None else None
        # Model output must not pull local files or external resources into the
        # chat view (including schemeless paths that QTextBrowser resolves via QFile).
        return None

    def _render_math_source(self, text):
        """Replace supported formulas with image resources.

        Failed renders stay in the source exactly as the model wrote them.
        """
        self._math_resources = {}
        self._math_images = {}
        if "$" not in text and "\\" not in text:
            return text
        spans = list(math_spans(text))
        if not spans:
            return text

        body_px = max(8.0, MARKDOWN_BODY_PX * text_scale())
        body_font = QFont(self.font())
        body_font.setPixelSize(max(1, round(body_px)))
        descent = QFontMetricsF(body_font).descent()
        parts = []
        previous = 0
        rendered = False
        for span in spans:
            image = render_math(
                span.latex,
                display=span.display,
                color=color("text"),
                font_px=body_px,
                font_descent=descent,
            )
            if image is None:
                continue
            parts.append(text[previous:span.start])
            parts.append(f"![math]({image.url})")
            self._math_resources[image.url] = image.svg
            self._math_images[image.url] = image
            previous = span.end
            rendered = True
        if not rendered:
            return text
        parts.append(text[previous:])
        return "".join(parts)

    def _format_math_images(self):
        """Apply image dimensions and baseline alignment after Markdown parsing."""
        doc = self.document()
        targets = []
        block = doc.begin()
        while block.isValid():
            fragment = block.begin()
            while not fragment.atEnd():
                item = fragment.fragment()
                char_format = item.charFormat()
                if char_format.isImageFormat():
                    name = char_format.toImageFormat().name()
                    image = self._math_images.get(name)
                    if image is not None:
                        targets.append((item.position(), item.length(), image))
                fragment += 1
            block = block.next()

        available = float(max(1, self.viewport().width() - 2))
        for position, length, image in targets:
            cursor = QTextCursor(doc)
            cursor.setPosition(position)
            cursor.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
            width = image.width
            height = image.height
            # Qt's rich-text CSS does not reliably clamp images to the
            # viewport. Scale the vector resource instead so wide formulas are
            # readable rather than clipped.
            if self._layout_width_ready and width > available:
                scale = available / width
                width *= scale
                height *= scale
            image_format = QTextImageFormat()
            image_format.setName(image.url)
            image_format.setWidth(width)
            image_format.setHeight(height)
            image_format.setVerticalAlignment(
                QTextCharFormat.VerticalAlignment.AlignMiddle
                if image.alignment == "middle"
                else QTextCharFormat.VerticalAlignment.AlignBaseline)
            cursor.setCharFormat(image_format)

        self._center_display_math()

    def _center_display_math(self):
        doc = self.document()
        block = doc.begin()
        while block.isValid():
            only_math = True
            display = False
            found = False
            fragment = block.begin()
            while not fragment.atEnd():
                item = fragment.fragment()
                char_format = item.charFormat()
                if char_format.isImageFormat():
                    image = self._math_images.get(
                        char_format.toImageFormat().name())
                    if image is None:
                        only_math = False
                        break
                    found = True
                    display = display or image.display
                elif item.text().strip():
                    only_math = False
                    break
                fragment += 1
            if only_math and found and display:
                block_format = block.blockFormat()
                block_format.setAlignment(Qt.AlignmentFlag.AlignHCenter)
                cursor = QTextCursor(doc)
                cursor.setPosition(block.position())
                cursor.setBlockFormat(block_format)
            block = block.next()

    def set_markdown(self, text, *, force=False, compute_append=True):
        previous_source = getattr(self, '_markdown_source', '')
        if not force and text == previous_source and hasattr(self, '_cached_plain'):
            return
        cursor = self.textCursor()
        selection = (cursor.anchor(), cursor.position()) if cursor.hasSelection() else None
        need_plain = compute_append or selection is not None
        previous_plain = None
        if need_plain:
            previous_plain = getattr(self, '_cached_plain', None)
            if previous_plain is None:
                previous_plain = self.document().toPlainText()
        self._markdown_source = text
        self._height_dirty = True
        rendered = self._render_math_source(text)
        self.setMarkdown(escape_raw_html(normalize_strong_emphasis(rendered)))
        if self._math_images:
            self._format_math_images()
        self._math_layout_width = (
            self.viewport().width() if self._layout_width_ready else 0)
        if not need_plain:
            self._cached_plain = None
            self._sync_height()
            self._append_rewritten = False
            self._append_plain_start = 0
            self._append_region = None
            self._append_cells = []
            return
        new_plain = self.document().toPlainText()
        self._cached_plain = new_plain
        if selection is not None and new_plain.startswith(previous_plain):
            cursor = QTextCursor(self.document())
            cursor.setPosition(selection[0])
            cursor.setPosition(selection[1], QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(cursor)
        self._sync_height()
        self._append_rewritten = False
        if not compute_append:
            self._append_plain_start = len(new_plain)
            self._append_region = None
            self._append_cells = []
            return
        if text.startswith(previous_source) and not new_plain.startswith(previous_plain):
            # Closing Markdown delimiters rewrite already-rendered glyphs even
            # though the source only grew. Reporting that span as appended
            # restarts the reveal at the first changed character, which can be
            # the very top of the response. Animate only a genuinely new tail;
            # a pure rewrite has nothing new to reveal.
            self._append_rewritten = True
            append_start = text_rewrite_append_start(previous_plain, new_plain)
            if append_start is None or append_start <= 0:
                self._append_region = None
                self._append_cells = []
                return
            previous_plain = new_plain[:append_start]
        self._append_plain_start = len(previous_plain)
        self._append_region = self._region_for_append(
            previous_plain, new_plain)
        self._append_cells = self._cells_for_append(
            previous_plain, new_plain)

    def _region_for_append(self, old_text, new_text):
        return text_append_region(self, old_text, new_text)

    def _cells_for_append(self, old_text, new_text):
        return text_append_cells(self, old_text, new_text)

    def apply_theme(self):
        """Reapply theme colors without rebuilding the surrounding card."""
        self.setStyleSheet(
            f"QTextBrowser {{ background: transparent; border: none; "
            f"color: {color('text')}; padding: 0; }}")
        self.document().setDefaultStyleSheet(markdown_css())
        source = getattr(self, '_markdown_source', '')
        if source:
            self._height_dirty = True
            self.set_markdown(source, force=True)
        self._sync_height()

    def resizeEvent(self, event):
        self._layout_width_ready = True
        super().resizeEvent(event)
        width = self.viewport().width()
        if (getattr(self, "_math_images", None)
                and width != getattr(self, "_math_layout_width", 0)):
            self._math_layout_width = width
            self._format_math_images()
        self._height_dirty = True
        self._sync_height()

    def showEvent(self, event):
        super().showEvent(event)
        self._height_dirty = True
        QTimer.singleShot(0, self, self._sync_height)

    def append_region(self):
        return getattr(self, "_append_region", None)

    def append_cells(self):
        return getattr(self, "_append_cells", None)

    def cells(self):
        """Return character cells for the complete current document."""
        return text_document_cells(self)

    def cells_from_plain(self, start=0, end=None):
        """Return cells from ``start`` in the rendered plain-text document.

        Python character offsets are converted to Qt's UTF-16 positions so
        streaming reveals can bound their geometry pass to a trailing window.
        """
        plain = getattr(self, "_cached_plain", None)
        if plain is None:
            plain = self.document().toPlainText()
            self._cached_plain = plain
        start = max(0, min(len(plain), int(start)))
        end = len(plain) if end is None else max(start, min(len(plain), int(end)))
        start_utf16 = len(plain[:start].encode("utf-16-le", errors="surrogatepass")) // 2
        end_utf16 = start_utf16 + len(
            plain[start:end].encode("utf-16-le", errors="surrogatepass")) // 2
        return text_document_cells(self, start_utf16, end_utf16)

    def settle_layout(self):
        """Reflow now so a snapshot captures the complete wrapped document.

        A freshly assigned Markdown document can report its previous height for
        one event-loop pass. The studio waits on this before mounting a
        whole-response reveal; otherwise the snapshot covers only the first
        line of a response that is about to wrap.
        """
        width = max(1, self.viewport().width())
        self.document().setTextWidth(width)
        # adjustSize() reflows immediately but also replaces the text width
        # with the document's ideal width. Restore the viewport width so the
        # snapshot matches the wrapped layout the reader will see.
        self.document().adjustSize()
        self.document().setTextWidth(width)
        self._synced_width = width
        self._height_dirty = True
        self._sync_height()
        return self.height()

    def _sync_height(self, *_args):
        if getattr(self, '_syncing_height', False):
            return
        if not self._layout_width_ready:
            # Wait for the first real layout width. Measuring against the
            # default viewport would wrap long prose into a document thousands
            # of pixels tall, and the transcript would scroll to that phantom
            # bottom before Qt reflows it to its final width.
            self._height_dirty = True
            return
        width = max(1, self.viewport().width())
        synced_width = getattr(self, '_synced_width', None)
        # documentSizeChanged carries an argument; it can follow an async
        # reflow even when the source and width did not change.
        reflow = bool(_args)
        if not reflow and not getattr(self, '_height_dirty', True) and width == synced_width:
            return
        self._syncing_height = True
        try:
            if width != synced_width:
                self.document().setTextWidth(width)
                self._synced_width = width
            height = self.document().documentLayout().documentSize().height()
            target = max(18, ceil(height) + 4)
            if self.height() != target:
                self.setFixedHeight(target)
            self._height_dirty = False
        finally:
            self._syncing_height = False


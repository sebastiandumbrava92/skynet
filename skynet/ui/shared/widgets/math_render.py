"""Render LaTeX math as SVG resources for Qt Markdown views.

Matplotlib's mathtext keeps formula rendering inside the existing
``QTextDocument`` pipeline: no browser engine, no executable LaTeX, and no
change to the stored message text. The scanner deliberately skips code fences,
inline code spans, and escaped dollars so model output is not rewritten where
the reader expects literal source.

Mathtext supports the common formula vocabulary (fractions, roots, scripts,
sums, integrals, Greek letters, and text operators) but not full LaTeX
environments. ``render_math`` returns ``None`` for unsupported input; callers
leave that span as plain source text.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO

MATH_SCHEME = "skynet-math"
MAX_MATH_LENGTH = 4000

_SVG_ROOT = re.compile(r"<svg\b[^>]*>", re.DOTALL)
_SVG_BACKGROUND = re.compile(r'<g id="patch_1">.*?</g>', re.DOTALL)
_FENCE_START = re.compile(r" {0,3}(`{3,}|~{3,})[^\r\n]*(?:\r?\n|$)")

# Matplotlib's mathtext has no extensible arrows, but models use them for
# labelled transitions. Approximate each one with the matching fixed arrow
# plus \overset/\underset labels, which mathtext lays out correctly.
_EXTENSIBLE_ARROWS = {
    "xrightarrow": "longrightarrow",
    "xleftarrow": "longleftarrow",
    "xleftrightarrow": "longleftrightarrow",
    "xRightarrow": "Longrightarrow",
    "xLeftarrow": "Longleftarrow",
    "xLeftrightarrow": "Longleftrightarrow",
    "xmapsto": "longmapsto",
}


@dataclass(frozen=True)
class MathSpan:
    """A delimited math expression found in Markdown source."""

    start: int
    end: int
    latex: str
    display: bool


@dataclass(frozen=True)
class MathImage:
    """A rendered formula and the layout hints used by ``MarkdownView``."""

    url: str
    svg: bytes
    width: float
    height: float
    depth: float
    display: bool
    alignment: str


def _is_escaped(text: str, index: int) -> bool:
    backslashes = 0
    cursor = index - 1
    while cursor >= 0 and text[cursor] == "\\":
        backslashes += 1
        cursor -= 1
    return backslashes % 2 == 1


def _is_line_start(text: str, index: int) -> bool:
    return index == 0 or text[index - 1] in "\r\n"


def _line_start(text: str, index: int) -> int:
    return text.rfind("\n", 0, index) + 1


def is_indented_code_line(text: str, index: int) -> bool:
    if not _is_line_start(text, index):
        return False
    if not (text.startswith("    ", index) or text.startswith("\t", index)):
        return False
    line_start = _line_start(text, index)
    if line_start == 0:
        return True
    previous_end = line_start - 1
    previous_start = _line_start(text, previous_end)
    return not text[previous_start:previous_end].strip()


@lru_cache(maxsize=32)
def _closing_fence_pattern(character: str, length: int):
    return re.compile(
        r"^ {0,3}" + re.escape(character) + "{" + str(length) + r",}"
        r"[ \t]*(?:\r?\n|$)",
        re.MULTILINE,
    )


@lru_cache(maxsize=16)
def _inline_code_pattern(run: int):
    return re.compile(r"(?<!`)" + "`" * run + r"(?!`)")


def skip_fenced_block(text: str, index: int) -> int | None:
    if not _is_line_start(text, index):
        return None
    match = _FENCE_START.match(text, index)
    if match is None:
        return None
    fence = match.group(1)
    closing = _closing_fence_pattern(fence[0], len(fence))
    close = closing.search(text, match.end())
    return close.end() if close is not None else len(text)


def skip_inline_code(text: str, index: int) -> int:
    run = 0
    while index + run < len(text) and text[index + run] == "`":
        run += 1
    if run == 0:
        return index + 1
    pattern = _inline_code_pattern(run)
    match = pattern.search(text, index + run)
    return match.end() if match is not None else index + run


def _find_unescaped(text: str, needle: str, start: int) -> int:
    index = text.find(needle, start)
    while index >= 0:
        if not _is_escaped(text, index):
            return index
        index = text.find(needle, index + len(needle))
    return -1


def _find_inline_close(text: str, start: int) -> int:
    index = start
    while index < len(text):
        character = text[index]
        if character in "\r\n":
            return -1
        if character == "\\":
            index += 2
            continue
        if character == "$" and not _is_escaped(text, index):
            return index
        index += 1
    return -1


def _looks_like_inline_math(value: str) -> bool:
    """Reject currency and prose that merely happens to contain dollars."""
    if not value or value[0].isspace() or value[-1].isspace():
        return False
    if "\n" in value or "\r" in value:
        return False
    if value.isdigit():
        return False
    return any(character.isalpha() or character in "\\^_{}=<>+-*/"
               for character in value)


def math_spans(text: str) -> Iterator[MathSpan]:
    """Yield math spans in Markdown source, ignoring literal code regions."""
    index = 0
    length = len(text)
    while index < length:
        if _is_line_start(text, index):
            fence_end = skip_fenced_block(text, index)
            if fence_end is not None:
                index = fence_end
                continue
            if is_indented_code_line(text, index):
                newline = text.find("\n", index)
                index = length if newline < 0 else newline + 1
                continue

        character = text[index]
        if character == "`":
            index = skip_inline_code(text, index)
            continue

        if character == "\\":
            if index + 1 < length and not _is_escaped(text, index):
                opener = text[index + 1]
                if opener in "([":
                    closer = "\\)" if opener == "(" else "\\]"
                    close = _find_unescaped(text, closer, index + 2)
                    if close >= 0:
                        latex = text[index + 2:close]
                        if latex.strip() and len(latex) <= MAX_MATH_LENGTH:
                            yield MathSpan(
                                start=index,
                                end=close + 2,
                                latex=latex,
                                display=opener == "[",
                            )
                            index = close + 2
                            continue
            index += 2 if index + 1 < length else 1
            continue

        if character == "$" and not _is_escaped(text, index):
            if text.startswith("$$", index):
                close = _find_unescaped(text, "$$", index + 2)
                if close >= 0:
                    latex = text[index + 2:close]
                    if latex.strip() and len(latex) <= MAX_MATH_LENGTH:
                        yield MathSpan(
                            start=index,
                            end=close + 2,
                            latex=latex,
                            display=True,
                        )
                        index = close + 2
                        continue
                index += 2
                continue

            close = _find_inline_close(text, index + 1)
            if close >= 0:
                latex = text[index + 1:close]
                if (len(latex) <= MAX_MATH_LENGTH
                        and _looks_like_inline_math(latex)):
                    yield MathSpan(
                        start=index,
                        end=close + 1,
                        latex=latex,
                        display=False,
                    )
                    index = close + 1
                    continue
            index += 1
            continue

        index += 1


def _format_dimension(value: float) -> str:
    text = f"{max(0.0, float(value)):.4f}".rstrip("0").rstrip(".")
    return text or "0"


def _resize_svg(svg: bytes, width: float, height: float) -> bytes:
    """Rewrite the SVG root to CSS pixels and remove its opaque backdrop."""
    source = _SVG_BACKGROUND.sub("", svg.decode("utf-8"))

    def replace_root(match: re.Match[str]) -> str:
        tag = match.group(0)
        tag = re.sub(r'(?<![\w:-])width="[^"]*"',
                     f'width="{_format_dimension(width)}px"', tag, count=1)
        tag = re.sub(r'(?<![\w:-])height="[^"]*"',
                     f'height="{_format_dimension(height)}px"', tag, count=1)
        tag = re.sub(r'(?<![\w:-])viewBox="[^"]*"',
                     f'viewBox="0 0 {_format_dimension(width)} '
                     f'{_format_dimension(height)}"', tag, count=1)
        return tag

    return _SVG_ROOT.sub(replace_root, source, count=1).encode("utf-8")


def _matching_delimiter(text: str, start: int, opener: str, closer: str) -> int:
    """Return the index of the delimiter closing ``text[start]``."""
    depth = 0
    index = start
    length = len(text)
    while index < length:
        character = text[index]
        if character == "\\":
            index += 2
            continue
        if character == opener:
            depth += 1
        elif character == closer:
            depth -= 1
            if depth == 0:
                return index
        elif opener == "[" and character == "{":
            # Skip braced content so a "] " inside a label cannot close the
            # optional argument early.
            end = _matching_delimiter(text, index, "{", "}")
            if end < 0:
                return -1
            index = end
        index += 1
    return -1


def _read_braced_argument(text: str, index: int) -> tuple[str, int] | None:
    """Read one ``{...}`` argument starting at or after ``index``."""
    length = len(text)
    while index < length and text[index].isspace():
        index += 1
    if index >= length or text[index] != "{":
        return None
    close = _matching_delimiter(text, index, "{", "}")
    if close < 0:
        return None
    return text[index + 1:close], close + 1


def _rewrite_unsupported_commands(expression: str) -> str:
    """Translate a few common LaTeX commands mathtext does not implement."""
    out: list[str] = []
    index = 0
    length = len(expression)
    while index < length:
        if expression[index] != "\\":
            out.append(expression[index])
            index += 1
            continue

        cursor = index + 1
        if cursor < length and expression[cursor].isalpha():
            while cursor < length and expression[cursor].isalpha():
                cursor += 1
            command = expression[index + 1:cursor]
        else:
            command = ""
            step = 2 if cursor < length else 1
            out.append(expression[index:index + step])
            index += step
            continue

        if command in _EXTENSIBLE_ARROWS:
            arg_cursor = cursor
            below = None
            while arg_cursor < length and expression[arg_cursor].isspace():
                arg_cursor += 1
            if arg_cursor < length and expression[arg_cursor] == "[":
                close = _matching_delimiter(expression, arg_cursor, "[", "]")
                if close >= 0:
                    below = expression[arg_cursor + 1:close]
                    arg_cursor = close + 1
            parsed = _read_braced_argument(expression, arg_cursor)
            if parsed is not None:
                above, arg_cursor = parsed
                arrow = _EXTENSIBLE_ARROWS[command]
                top = _rewrite_unsupported_commands(above)
                if below is not None and below.strip():
                    bottom = _rewrite_unsupported_commands(below)
                    out.append(
                        f"\\overset{{{top}}}{{\\underset{{{bottom}}}"
                        f"{{\\{arrow}}}}}")
                else:
                    out.append(f"\\overset{{{top}}}{{\\{arrow}}}")
                index = arg_cursor
                continue

        if command == "stackrel":
            first = _read_braced_argument(expression, cursor)
            if first is not None:
                top, after_top = first
                second = _read_braced_argument(expression, after_top)
                if second is not None:
                    base, after_base = second
                    out.append(
                        f"\\overset{{{_rewrite_unsupported_commands(top)}}}"
                        f"{{{_rewrite_unsupported_commands(base)}}}")
                    index = after_base
                    continue

        out.append(expression[index:cursor])
        index = cursor
    return "".join(out)


@lru_cache(maxsize=512)
def render_math(latex: str, *, display: bool, color: str, font_px: float,
                font_descent: float) -> MathImage | None:
    """Render one formula to an SVG image, or return ``None`` when unsupported."""
    if not latex.strip() or len(latex) > MAX_MATH_LENGTH:
        return None
    expression = _rewrite_unsupported_commands(" ".join(latex.split()))

    try:
        import matplotlib
        from matplotlib.font_manager import FontProperties
        from matplotlib.mathtext import MathTextParser, math_to_image
    except ImportError:
        return None

    try:
        with matplotlib.rc_context({
            "mathtext.fontset": "cm",
            "figure.facecolor": "none",
            "savefig.facecolor": "none",
        }):
            parser = MathTextParser("path")
            prop = FontProperties(size=float(font_px))
            width, height, depth, _, _ = parser.parse(
                f"${expression}$", dpi=72, prop=prop)
            buffer = BytesIO()
            math_to_image(
                f"${expression}$", buffer, prop=prop, dpi=72, format="svg",
                color=color)
    except Exception:  # noqa: BLE001 - model output is untrusted input
        return None

    width = float(width)
    height = float(height)
    depth = float(depth)
    if width <= 0 or height <= 0:
        return None

    if display:
        alignment = "baseline"
        padding = 0.0
    elif depth <= font_descent:
        # Put the image baseline on the text baseline. Qt only offers
        # enumerated vertical alignments, so the transparent space below the
        # glyphs does the pixel-level correction.
        alignment = "baseline"
        padding = max(0.0, float(font_descent) - depth)
    else:
        # Tall inline constructs (sums with limits, large fractions) sit more
        # naturally when the image is centered against the text line.
        alignment = "middle"
        padding = 0.0

    rendered_height = height + padding
    digest = hashlib.sha1(
        "\0".join((
            expression,
            "1" if display else "0",
            color,
            f"{font_px:.3f}",
            f"{font_descent:.3f}",
        )).encode("utf-8")
    ).hexdigest()[:24]

    return MathImage(
        url=f"{MATH_SCHEME}://{digest}",
        svg=_resize_svg(buffer.getvalue(), width, rendered_height),
        width=width,
        height=rendered_height,
        depth=depth,
        display=display,
        alignment=alignment,
    )


def clear_math_cache() -> None:
    """Clear rendered formulas, primarily for tests and theme reloads."""
    render_math.cache_clear()

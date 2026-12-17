"""Representative transcript samples for the motion studio."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MotionSample:
    key: str
    label: str
    description: str
    markdown: str
    chunks: tuple[str, ...] = ()


def _word_chunks(text):
    words = text.split(" ")
    chunks = []
    current = ""
    for index, word in enumerate(words):
        current = word if not current else f"{current} {word}"
        if len(current) >= 18 or index == len(words) - 1:
            chunks.append(current)
            current = ""
    if current:
        chunks.append(current)
    return tuple(chunks)


_SHORT = "The build finished in 2.4 seconds, with no test failures."

_STREAMING = (
    "I checked the request path and found the delay in the stream flush. "
    "The response now paints in smaller batches, and the scroll anchor stays "
    "stable while text arrives. Try it with a long answer next."
)

_CODE = (
    "The fix is small. I moved the coalescing buffer into one helper:\n\n"
    "```python\n"
    "def flush(stream):\n"
    "    pending = stream.take()\n"
    "    if pending:\n"
    "        stream.apply(pending)\n"
    "```\n\n"
    "The same helper now drives response and reasoning output."
)

_LONG = (
    "Here is a longer answer that exercises the long-response path. "
    "The reveal should stay readable even when the response spans several "
    "paragraphs. Each paragraph keeps the same final text, and only the "
    "arrival animation changes.\n\n"
    + ("A long response is still a response: the reader should be able to "
       "scroll, select, and copy it while the reveal is running. " * 24)
    + "\n\nThe final frame is always the same document, with no residual "
      "tint, glow, or highlight over the glyphs."
)


SAMPLES = {
    "short": MotionSample(
        "short", "Short", "One sentence arrives at once.",
        _SHORT, _word_chunks(_SHORT)),
    "streaming": MotionSample(
        "streaming", "Streaming",
        "Small chunks arrive over about a second and a half.",
        _STREAMING, _word_chunks(_STREAMING)),
    "long": MotionSample(
        "long", "Long",
        "A long response that exercises compressed long-text pacing.",
        _LONG, _word_chunks(_LONG)),
    "code": MotionSample(
        "code", "Code",
        "Prose, inline code, and a fenced block.",
        _CODE, _word_chunks(_CODE)),
}

SCENARIO_CHOICES = tuple(
    (sample.label, sample.key) for sample in SAMPLES.values())
DEFAULT_SCENARIO = "streaming"

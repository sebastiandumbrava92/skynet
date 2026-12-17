"""Shared coalescing buffer for streamed rich text."""

from __future__ import annotations

STREAM_FLUSH_MS = 40


class StreamTextBuffer:
    """Hold the newest full text until the widget's flush timer fires."""

    def __init__(self):
        self.pending: str | None = None

    def queue(self, text: str) -> None:
        self.pending = text

    def take(self) -> str | None:
        text = self.pending
        self.pending = None
        return text

    def clear(self) -> None:
        self.pending = None

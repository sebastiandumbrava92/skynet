"""Presentation helpers shared by attachment chips and the attach-files dialog."""

from pathlib import Path

_CODE_SUFFIXES = {
    ".c", ".cc", ".cpp", ".cs", ".css", ".go", ".h", ".hpp", ".html",
    ".java", ".js", ".jsx", ".kt", ".lua", ".php", ".py", ".rb", ".rs",
    ".scss", ".swift", ".ts", ".tsx", ".vue", ".xml",
}
_DATA_SUFFIXES = {
    ".csv", ".db", ".ini", ".json", ".jsonl", ".ndjson", ".sqlite",
    ".sqlite3", ".toml", ".tsv", ".yaml", ".yml",
}
_SHELL_SUFFIXES = {".bat", ".cmd", ".fish", ".ps1", ".sh", ".zsh"}
_DOC_SUFFIXES = {".md", ".markdown", ".rst", ".text", ".txt"}


def attachment_icon_name(path):
    """Return the built-in glyph that best represents a file attachment."""
    suffix = Path(str(path)).suffix.casefold()
    if suffix in _CODE_SUFFIXES:
        return "code"
    if suffix in _DATA_SUFFIXES:
        return "database"
    if suffix in _SHELL_SUFFIXES:
        return "terminal"
    if suffix in _DOC_SUFFIXES:
        return "notes"
    return "file"


def attachment_kind(path):
    """Return a short uppercase type label for a file attachment."""
    return Path(str(path)).suffix.lstrip(".").upper() or "TEXT"


def format_size(size):
    """Format a byte count compactly for attachment metadata."""
    try:
        size = max(0, int(size))
    except (TypeError, ValueError, OverflowError):
        size = 0
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


def attachment_size(file):
    """Return the UTF-8 byte size of an attachment record."""
    content = file.get("content") if isinstance(file, dict) else None
    if isinstance(content, str):
        return len(content.encode("utf-8"))
    size = file.get("size") if isinstance(file, dict) else 0
    return size if isinstance(size, int) and not isinstance(size, bool) else 0

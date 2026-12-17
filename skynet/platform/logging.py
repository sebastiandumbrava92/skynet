"""Application logging setup.

The console keeps development output; the rotating file handler gives users and
support a bounded, private log under the profile directory.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import traceback as traceback_module
from collections.abc import Callable, Iterable
from logging.handlers import RotatingFileHandler
from pathlib import Path

from skynet.platform.redaction import redact, redact_text

LOGGER_NAME = "skynet"
LOG_FILENAME = "skynet.log"
MAX_BYTES = 5 * 1024 * 1024
BACKUP_COUNT = 3
LEVELS = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
}
_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_secret_provider: Callable[[], Iterable[str]] | None = None


def set_secret_provider(provider: Callable[[], Iterable[str]] | None) -> None:
    """Register a callback returning known credential values for exception logs."""
    global _secret_provider
    _secret_provider = provider


def _current_secrets() -> tuple[str, ...]:
    provider = _secret_provider
    if provider is None:
        return ()
    try:
        return tuple(item for item in provider() if isinstance(item, str) and item)
    except Exception:  # noqa: BLE001
        return ()


class _RedactingFormatter(logging.Formatter):
    """Redact known secrets and credential shapes from every log record."""

    def format(self, record):
        rendered = super().format(record)
        return redact(rendered, secrets=_current_secrets())


class _PrivateRotatingFileHandler(RotatingFileHandler):
    """Keep the log file owner-only across creation and rotation."""

    def _open(self):
        if os.name == "posix":
            flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_CLOEXEC", 0)
            if "w" in self.mode:
                flags |= os.O_TRUNC
            else:
                flags |= os.O_APPEND
            fd = os.open(self.baseFilename, flags, 0o600)
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                pass
            return os.fdopen(
                fd, self.mode, encoding=self.encoding, errors=self.errors
            )
        stream = super()._open()
        try:
            os.chmod(self.baseFilename, 0o600)
        except OSError:
            pass
        return stream


def configure_logging(log_dir: Path, level: int = logging.INFO) -> logging.Logger:
    """Attach console and rotating-file handlers to the ``skynet`` logger."""
    logger = logging.getLogger(LOGGER_NAME)
    if getattr(logger, "_skynet_configured", False):
        return logger
    try:
        log_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(log_dir, 0o700)
    except OSError:
        pass

    formatter = _RedactingFormatter(_FORMAT)
    try:
        file_handler = _PrivateRotatingFileHandler(
            log_dir / LOG_FILENAME,
            maxBytes=MAX_BYTES,
            backupCount=BACKUP_COUNT,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        pass

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    logger.addHandler(console)
    logger.setLevel(level)
    logger.propagate = False
    logger._skynet_configured = True  # type: ignore[attr-defined]
    return logger


def set_log_level(name: str) -> int:
    """Apply a named level to the application logger and return it."""
    level = LEVELS.get(str(name or "").strip().upper(), logging.INFO)
    logging.getLogger(LOGGER_NAME).setLevel(level)
    return level


def set_retention(max_bytes: int, backup_count: int) -> None:
    """Update rotating-file limits for subsequent rollovers."""
    logger = logging.getLogger(LOGGER_NAME)
    for handler in logger.handlers:
        if isinstance(handler, RotatingFileHandler):
            handler.maxBytes = max(1, int(max_bytes))
            handler.backupCount = max(0, int(backup_count))


def _redacted_traceback(exc_type, exc, traceback, *, secrets: tuple[str, ...] = ()) -> str:
    return redact(
        "".join(traceback_module.format_exception(exc_type, exc, traceback)),
        secrets=secrets or _current_secrets(),
    )


def install_excepthook() -> None:
    """Record uncaught exceptions from the main and worker threads.

    Worker threads run request streams, follow loops, and
    notification processes, so their failures must reach the same private log as
    main-thread failures.
    """
    logger = logging.getLogger(LOGGER_NAME)
    if getattr(sys, "_skynet_excepthook_installed", False):
        return
    previous = sys.excepthook

    def hook(exc_type, exc, traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            previous(exc_type, exc, traceback)
            return
        redacted = _redacted_traceback(exc_type, exc, traceback)
        logger.critical("Uncaught exception\n%s", redacted)
        if previous is sys.__excepthook__:
            if sys.stderr is not None:
                sys.stderr.write(redacted)
                sys.stderr.flush()
        else:
            previous(exc_type, exc, traceback)

    sys.excepthook = hook

    previous_thread = getattr(threading, "excepthook", None)
    if previous_thread is not None:
        default_thread_hook = getattr(threading, "__excepthook__", None)

        def thread_hook(args):
            if issubclass(args.exc_type, KeyboardInterrupt):
                previous_thread(args)
                return
            secrets = _current_secrets()
            thread = getattr(args, "thread", None)
            name = getattr(thread, "name", "") or "unknown"
            detail = redact_text(
                str(args.exc_value or args.exc_type.__name__),
                secrets=secrets,
            )
            redacted = _redacted_traceback(
                args.exc_type, args.exc_value, args.exc_traceback,
                secrets=secrets)
            logger.critical(
                "Uncaught exception in thread %s: %s\n%s",
                name,
                detail,
                redacted,
            )
            if previous_thread is default_thread_hook:
                if sys.stderr is not None:
                    sys.stderr.write(f"Exception in thread {name}:\n{redacted}")
                    sys.stderr.flush()
            else:
                previous_thread(args)

        threading.excepthook = thread_hook

    previous_unraisable = getattr(sys, "unraisablehook", None)
    if previous_unraisable is not None:
        default_unraisable_hook = getattr(sys, "__unraisablehook__", None)

        def unraisable_hook(args):
            exc_type = getattr(args, "exc_type", None)
            if exc_type is None or issubclass(exc_type, KeyboardInterrupt):
                previous_unraisable(args)
                return
            secrets = _current_secrets()
            detail = redact_text(
                str(getattr(args, "exc_value", "") or exc_type.__name__),
                secrets=secrets,
            )
            redacted = _redacted_traceback(
                exc_type, getattr(args, "exc_value", None),
                getattr(args, "exc_traceback", None),
                secrets=secrets)
            logger.error(
                "Unraisable exception in %r: %s\n%s",
                getattr(args, "object", None),
                detail,
                redacted,
            )
            if previous_unraisable is default_unraisable_hook:
                if sys.stderr is not None:
                    sys.stderr.write(
                        f"Exception ignored in: {getattr(args, 'object', None)!r}\n{redacted}"
                    )
                    sys.stderr.flush()
            else:
                previous_unraisable(args)

        sys.unraisablehook = unraisable_hook
    sys._skynet_excepthook_installed = True  # type: ignore[attr-defined]

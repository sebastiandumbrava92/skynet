"""Application data directory resolution and private filesystem helpers.

The data layer owns the on-disk contract: one private home directory per
profile, a human-readable configuration file, and a SQLite database for
conversation history. This module is intentionally free of Qt so paths and
permissions can be tested without a display or an application instance.
"""

from __future__ import annotations

import errno
import os
from dataclasses import dataclass
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

APP_DIR_NAME = ".skynet"
CONFIG_FILENAME = "config.json"
DATABASE_FILENAME = "history.db"
LAYOUT_FILENAME = "layout.json"
LOG_DIRNAME = "logs"

LAYOUT_VERSION = 1

HOME_ENV = "SKYNET_HOME"
HOME_SOURCE_ENV = "SKYNET_HOME_SOURCE"


class StorageError(RuntimeError):
    """A data directory cannot be used safely."""


class ProfileInUseError(StorageError):
    """Another authoritative process already owns this profile."""


@dataclass(frozen=True)
class StorageInfo:
    """Resolved storage locations for one profile."""

    home: Path
    source: str = "default"
    config_name: str = CONFIG_FILENAME

    @property
    def config_path(self) -> Path:
        return self.home / self.config_name

    @property
    def db_path(self) -> Path:
        return self.home / DATABASE_FILENAME

    @property
    def layout_path(self) -> Path:
        return self.home / LAYOUT_FILENAME

    @property
    def logs_dir(self) -> Path:
        return self.home / LOG_DIRNAME

    def describe_source(self) -> str:
        return {
            "cli": "selected with --data-dir",
            "env": f"selected with {HOME_ENV}",
            "override": "overridden by the caller",
            "default": "default location",
        }.get(self.source, self.source)


def _absolute(raw: str | os.PathLike[str]) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    # normpath keeps a symlinked home as written; resolve() would silently
    # rewrite the user's chosen profile path.
    return Path(os.path.normpath(str(path)))


def resolve_storage(data_dir: str | os.PathLike[str] | None = None, env=None) -> StorageInfo:
    """Resolve the profile directory using CLI > environment > default."""

    environ = os.environ if env is None else env
    if data_dir is not None and str(data_dir).strip():
        raw = data_dir
        source = "cli"
    elif environ.get(HOME_ENV):
        raw = environ[HOME_ENV]
        source = environ.get(HOME_SOURCE_ENV) or "env"
    else:
        raw = Path.home() / APP_DIR_NAME
        source = "default"
    return StorageInfo(home=_absolute(raw), source=source)


def apply_private_mode(path: Path, mode: int = 0o600) -> None:
    """Restrict a file or directory, best effort on platforms without modes."""
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def apply_private_fd(fd: int, mode: int = 0o600) -> None:
    """Apply a private mode to an already-open file descriptor."""
    try:
        os.fchmod(fd, mode)
    except (AttributeError, OSError):
        pass


def ensure_private_dir(path: Path) -> Path:
    """Create a directory with owner-only permissions and verify it is writable."""
    try:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    except FileExistsError as exc:
        raise StorageError(f"{path} exists but is not a directory.") from exc
    except OSError as exc:
        raise StorageError(f"Could not create {path}: {exc}") from exc
    if not path.is_dir():
        raise StorageError(f"{path} exists but is not a directory.")
    apply_private_mode(path, 0o700)
    if not os.access(path, os.W_OK | os.X_OK):
        raise StorageError(f"{path} is not writable.")
    return path


class ProfileLock:
    """Hold an exclusive, non-blocking lock for one profile directory."""

    def __init__(self, home: Path):
        self.home = Path(home)
        self.path = self.home / ".profile.lock"
        self._descriptor: int | None = None

    @property
    def held(self) -> bool:
        return self._descriptor is not None

    def acquire(self) -> None:
        if self._descriptor is not None:
            return
        ensure_private_dir(self.home)
        descriptor = os.open(
            self.path, os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0),
            0o600,
        )
        try:
            if fcntl is not None:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            elif msvcrt is not None:  # pragma: no cover - Windows fallback
                if os.fstat(descriptor).st_size == 0:
                    os.write(descriptor, b"\n")
                os.lseek(descriptor, 0, os.SEEK_SET)
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            else:  # pragma: no cover - unsupported platform
                raise OSError("No file-locking API is available.")
            os.ftruncate(descriptor, 0)
            os.lseek(descriptor, 0, os.SEEK_SET)
            os.write(descriptor, f"{os.getpid()}\n".encode("ascii"))
            os.lseek(descriptor, 0, os.SEEK_SET)
            apply_private_mode(self.path, 0o600)
        except OSError as exc:
            try:
                os.close(descriptor)
            except OSError:
                pass
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                raise ProfileInUseError(
                    "This Skynet profile is already open in another instance "
                    f"({self.home}). Close the other window or choose a different "
                    "profile with --data-dir."
                ) from exc
            raise
        self._descriptor = descriptor

    def release(self) -> None:
        descriptor, self._descriptor = self._descriptor, None
        if descriptor is None:
            return
        try:
            if fcntl is not None:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            elif msvcrt is not None:  # pragma: no cover - Windows fallback
                os.lseek(descriptor, 0, os.SEEK_SET)
                msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        try:
            os.close(descriptor)
        except OSError:
            pass

    def __del__(self):  # pragma: no cover - best-effort interpreter cleanup
        try:
            self.release()
        except Exception:  # noqa: S110,BLE001 - intentional best-effort
            pass


def ensure_home(storage: StorageInfo) -> Path:
    """Prepare the profile home and return it."""
    if storage.home.exists() and not storage.home.is_dir():
        raise StorageError(
            f"{storage.home} exists but is not a directory. "
            "Choose another location with --data-dir."
        )
    return ensure_private_dir(storage.home)

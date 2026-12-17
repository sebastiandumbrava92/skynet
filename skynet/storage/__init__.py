"""Qt-free storage and persistence primitives."""

from __future__ import annotations

from importlib import import_module

from skynet.storage.config_store import (
    atomic_write_json as atomic_write_json,
)
from skynet.storage.config_store import (
    atomic_write_text as atomic_write_text,
)
from skynet.storage.history_limits import HistoryLimits as HistoryLimits
from skynet.storage.paged_messages import PagedMessages as PagedMessages
from skynet.storage.paths import (
    StorageError as StorageError,
)
from skynet.storage.paths import (
    StorageInfo as StorageInfo,
)
from skynet.storage.paths import (
    apply_private_mode as apply_private_mode,
)
from skynet.storage.paths import (
    ensure_home as ensure_home,
)
from skynet.storage.paths import (
    ensure_private_dir as ensure_private_dir,
)
from skynet.storage.paths import (
    resolve_storage as resolve_storage,
)

_LAZY_EXPORTS = {
    "ConfigStore": "skynet.storage.config_store",
    "HistoryMaintenanceCancelled": "skynet.storage.history_store",
    "HistoryStore": "skynet.storage.history_store",
    "RecoveryStore": "skynet.storage.recovery_store",
    "SkynetStore": "skynet.storage.store",
    "RecentChats": "skynet.storage.recents",
}


def __getattr__(name):
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module_name), name)
    globals()[name] = value
    return value

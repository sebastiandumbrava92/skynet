"""Application profile persistence.

The store owns two independent pieces of state:

- ``config.json``: connections, settings, and the selected connection.
- ``history.db``: conversations, written incrementally by row.

It also owns keyring policy. It does not import widgets, runtime, or the
application window.
"""

import json
import logging
import os
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

from skynet.settings import (
    CONFIG_VERSION,
    is_insecure_key_transport,
    normalize_config,
    normalize_profile,
)
from skynet.storage.config_store import ConfigStore, atomic_write_json
from skynet.storage.history_limits import HistoryLimits
from skynet.storage.history_store import HistoryStore
from skynet.storage.paths import (
    LAYOUT_VERSION,
    ProfileLock,
    StorageError,
    StorageInfo,
    apply_private_mode,
    ensure_home,
    resolve_storage,
)
from skynet.storage.recovery_store import RecoveryStore
from skynet.version import __version__

try:
    import keyring
except ImportError:
    keyring = None  # type: ignore[assignment]

log = logging.getLogger(__name__)


def _combine_warning(*messages):
    return " ".join(message for message in messages if message)


class SkynetStore:
    """Persist configuration and conversation history for one profile."""

    def __init__(self, data_dir=None):
        self._saved_secrets = {}
        self._withheld_secrets = set()
        self._unreadable_secrets = set()
        self._history_cleared = False
        self.load_warning = ""
        self._load_failed = False
        self._profile_lock = None
        self._close_lock = threading.Lock()
        self._closed = False
        self._bind(resolve_storage(data_dir))

    def _bind(self, storage: StorageInfo) -> None:
        old_history = getattr(self, "_history", None)
        if old_history is not None:
            old_history.close()
        if self._profile_lock is not None:
            self._profile_lock.release()
        self._storage = storage
        self._config = ConfigStore(storage)
        self._history = HistoryStore(storage)
        self._recovery = RecoveryStore(storage)
        self._profile_lock = ProfileLock(storage.home)
        self._history_cleared = False
        self.load_warning = ""
        self._load_failed = False
        self._closed = False

    def _ensure_profile_lock(self) -> None:
        if self._profile_lock is not None and not self._profile_lock.held:
            self._profile_lock.acquire()

    @property
    def storage(self) -> StorageInfo:
        return self._storage

    @property
    def path(self) -> Path:
        return self._storage.config_path

    @path.setter
    def path(self, value) -> None:
        """Allow tests and integrations to point one store at a specific file."""
        value = Path(value)
        self._bind(
            StorageInfo(home=value.parent, source="override", config_name=value.name)
        )

    # -- loading --------------------------------------------------------------

    def load(self):
        self._ensure_profile_lock()
        # A caller reading the file immediately after a queued save (including
        # the restart path) must see the newest snapshot.
        coordinator = getattr(self, "_save_coordinator", None)
        if coordinator is not None and not coordinator.flush():
            raise StorageError("Could not finish saving the profile before loading it again.")

        ensure_home(self._storage)
        self._ensure_layout()

        layout_warning = self.load_warning
        config = self._config.load()
        self._load_failed = self._config.load_failed
        self.load_warning = _combine_warning(layout_warning, self._config.load_warning)
        self._hydrate_secrets(config)

        settings = config.get("settings")
        if isinstance(settings, dict):
            settings["inflight_requests"] = self._recovery.load()

        try:
            chats = self._history.load_all()
            secure_erased = self._history.retry_secure_delete_pending()
        finally:
            # Release the startup reader so the writer thread can run exclusive
            # maintenance such as VACUUM without contending with this connection.
            self._history.release_thread()
        self.load_warning = _combine_warning(
            self.load_warning, self._history.load_warning
        )
        if not secure_erased:
            self.load_warning = _combine_warning(
                self.load_warning,
                "Secure deletion of conversations could not be completed. "
                "Deleted data may remain on disk; it will be retried on the "
                "next save.",
            )

        data = dict(config)
        data["chats"] = chats
        log.info(
            "Loaded profile %s (%s conversations) from %s",
            self._storage.home,
            len(chats),
            self._storage.describe_source(),
        )
        return normalize_config(data)

    def _ensure_layout(self) -> None:
        path = self._storage.layout_path
        manifest = None
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                raw = None
                preserved = path.with_name(
                    f"layout.invalid-{uuid.uuid4().hex[:8]}.json"
                )
                try:
                    os.replace(path, preserved)
                    apply_private_mode(preserved, 0o600)
                except OSError:
                    pass
                self.load_warning = _combine_warning(
                    self.load_warning,
                    "The data layout manifest was unreadable and was reset.",
                )
                log.warning("Reset unreadable layout manifest at %s", path)
            except OSError as exc:
                raise StorageError(
                    f"Could not read the data layout manifest at {path}: {exc}"
                ) from exc
            if isinstance(raw, dict):
                manifest = raw

        if manifest is None:
            self._write_layout()
            return

        try:
            version = int(manifest.get("layout_version", 0))
        except (TypeError, ValueError):
            version = 0
        if version > LAYOUT_VERSION:
            raise StorageError(
                "This Skynet profile was written by a newer version "
                f"(layout {version}, supported {LAYOUT_VERSION}). "
                "Upgrade Skynet before using this profile."
            )
        if version < LAYOUT_VERSION:
            # Ordered migrations will live here once layout 2 exists. There is
            # nothing to transform for layout 1.
            log.info("Upgrading data layout from %s to %s", version, LAYOUT_VERSION)
        if version != LAYOUT_VERSION or manifest.get("app_version") != __version__:
            self._write_layout(created_at=manifest.get("created_at"))

    def _write_layout(self, created_at=None) -> None:
        manifest = {
            "layout_version": LAYOUT_VERSION,
            "config_version": CONFIG_VERSION,
            "created_at": created_at
            or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "app_version": __version__,
        }
        try:
            atomic_write_json(self._storage.layout_path, manifest)
        except OSError as exc:
            raise StorageError(
                f"Could not initialize the data layout at {self._storage.layout_path}: {exc}"
            ) from exc

    # -- saving ---------------------------------------------------------------

    def load_file_revisions(self, chat_id: str) -> list[dict]:
        """Return persisted exact file revisions for one conversation."""
        return self._history.load_file_revisions(chat_id)

    def save(self, data) -> bool:
        self._ensure_profile_lock()
        if self._load_failed:
            raise OSError(
                "Settings could not be read; refusing to overwrite the existing "
                "configuration file. Restart Skynet after fixing access to "
                f"{self.path}."
            )

        ensure_home(self._storage)
        self._ensure_layout()

        settings = data.get("settings") if isinstance(data.get("settings"), dict) else {}
        recovery = data.get("recovery")
        if not isinstance(recovery, dict):
            recovery = settings.get("inflight_requests", {})
        source_connections = data.get("connections")
        profiles = self._prepare_connections(
            source_connections if isinstance(source_connections, list) else []
        )
        safe_settings = normalize_config({"settings": settings})["settings"]
        safe_settings.pop("inflight_requests", None)
        self._config.save(
            {
                "connections": profiles,
                "settings": safe_settings,
                "selected_connection_id": data.get("selected_connection_id", ""),
            }
        )
        self._recovery.save(recovery)

        failed_ids: set[str] = set()
        secure_erased = True
        if settings.get("save_history", True):
            self._history_cleared = False
            chats = data.get("chats")
            if isinstance(chats, list):
                secure_erased = self._history.sync(
                    chats,
                    data.get("deleted_chat_ids"),
                    secure_delete=data.get("secure_delete") is True,
                    limits=HistoryLimits.from_settings(safe_settings),
                    normalized=data.get("_normalized_chats") is True,
                    append_changes=data.get("_append_changes"),
                    failed_ids=failed_ids,
                )
            else:
                secure_erased = self._history.retry_secure_delete_pending()
        elif not self._history_cleared:
            cleared = self._history.clear()
            self._history_cleared = True
            secure_erased = not self._history.has_pending_secure_delete()
            if cleared:
                log.info("Removed %s saved conversations (history saving disabled)", cleared)
        else:
            secure_erased = self._history.retry_secure_delete_pending()

        after_save = data.get("_after_save")
        if callable(after_save):
            try:
                if failed_ids:
                    try:
                        after_save(failed_ids, secure_erased=secure_erased)
                    except TypeError:
                        try:
                            after_save(failed_ids)
                        except TypeError:
                            after_save()
                else:
                    try:
                        after_save(secure_erased=secure_erased)
                    except TypeError:
                        after_save()
            except Exception:  # boundary: best-effort
                log.exception("Could not acknowledge saved conversation revisions")
        return secure_erased

    def _prepare_connections(self, source_connections):
        profiles = []
        seen_ids: set[str] = set()
        for source in source_connections:
            if not isinstance(source, dict):
                continue
            # Normalize at the write boundary too: integrations and malformed
            # callers must not be able to trigger a KeyError or persist a
            # profile without a usable ID.
            profile = normalize_profile(source, seen_ids)
            profile_id = profile["id"]
            secret = profile.pop("api_key", "")
            withheld = (
                is_insecure_key_transport({**profile, "api_key": "stored"})
                and not profile.get("allow_insecure_http")
            ) or (profile.get("location") == "local" and profile.get("provider") == "Ollama")
            if withheld:
                self._withheld_secrets.add(profile_id)
                secret = ""
            elif profile_id in self._withheld_secrets:
                # Returning to a secure endpoint is not an explicit removal.
                secret = secret or self._saved_secrets.get(profile_id, "")
                self._withheld_secrets.discard(profile_id)
            if secret:
                stored = self._saved_secrets.get(profile_id) == secret
                if not stored:
                    stored = self.set_secret(profile_id, secret)
                if stored:
                    self._saved_secrets[profile_id] = secret
                    self._unreadable_secrets.discard(profile_id)
                else:
                    if keyring is not None:
                        log.warning(
                            "OS keyring could not store secret for connection %s; "
                            "falling back to private config file.",
                            profile_id,
                        )
                    # Preserve keys across restarts even on desktops without a keyring.
                    profile["api_key"] = secret
                    self._saved_secrets.pop(profile_id, None)
            elif (self._saved_secrets.get(profile_id) and not withheld
                  and profile_id not in self._unreadable_secrets):
                self.delete_secret(profile_id)
                self._saved_secrets[profile_id] = ""
            profiles.append(profile)
        kept_ids = {profile["id"] for profile in profiles}
        removed_ids = (
            set(self._saved_secrets)
            | set(self._withheld_secrets)
            | set(self._unreadable_secrets)
        ) - kept_ids
        for profile_id in removed_ids:
            self.delete_secret(profile_id)
            self._saved_secrets.pop(profile_id, None)
            self._withheld_secrets.discard(profile_id)
            self._unreadable_secrets.discard(profile_id)
        return profiles

    def _hydrate_secrets(self, data):
        for profile in data["connections"]:
            if not profile["api_key"]:
                stored = self.get_secret(profile["id"])
                saved = stored
                if (stored and is_insecure_key_transport(
                        {**profile, "api_key": stored})
                        and not profile.get("allow_insecure_http")):
                    # Keep the key in the keyring but do not attach it to a
                    # profile that would send it over unapproved plain HTTP.
                    self._withheld_secrets.add(profile["id"])
                    stored = ""
                profile["api_key"] = stored
                if saved:
                    # Remember keys loaded from the keyring so the first save
                    # does not rewrite them and trigger an unnecessary prompt.
                    # A withheld key stays remembered so switching the profile
                    # to a secure endpoint can restore it without a restart.
                    self._saved_secrets[profile["id"]] = saved
            if profile["location"] == "local" and profile["provider"] == "Ollama":
                profile["api_key"] = ""

    def compact_history(self, limits=None, *, cancelled=None):
        """Compact every saved conversation and reclaim free pages."""
        limit_values = limits or HistoryLimits()
        rewritten = self._history.compact_all(
            limit_values, cancelled=cancelled)
        # Never start a VACUUM after shutdown asked us to stop.
        if cancelled is not None and cancelled():
            return rewritten
        self._history.vacuum()
        return rewritten

    def rebuild_history_search(self, scope="all", *, cancelled=None):
        """Rebuild the persisted conversation search index."""
        return self._history.rebuild_search_index(scope, cancelled=cancelled)

    def history_maintenance_stats(self):
        """Return size and row counts for the History storage card."""
        return self._history.maintenance_stats()

    def search_chat_ids(self, query: str, *, fields=None,
                        mode: str = "phrase") -> set[str]:
        """Search conversation projections without loading transcripts."""
        return self._history.search_chat_ids(query, fields=fields, mode=mode)

    def search_fields_for_chat(self, chat_id: str) -> dict[str, str]:
        return self._history.search_fields_for_chat(chat_id)

    def search_fields_for_chats(self, chat_ids) -> dict[str, dict[str, str]]:
        return self._history.search_fields_for_chats(chat_ids)

    def search_text_for_chat(self, chat_id: str) -> str:
        """Return one conversation's persisted search projection."""
        return self._history.search_text_for_chat(chat_id)

    # -- lifecycle and diagnostics -------------------------------------------

    def release_history_thread(self) -> None:
        """Close any thread-local history SQLite handle opened by a worker."""
        self._history.release_thread()

    def close(self) -> None:
        """Release every history connection and the profile lock once."""
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
            self._history.close()
            if self._profile_lock is not None:
                self._profile_lock.release()
                self._profile_lock = None

    def diagnostics(self) -> dict:
        return {
            "home": str(self._storage.home),
            "source": self._storage.describe_source(),
            "config": str(self._storage.config_path),
            "database": str(self._storage.db_path),
            "recovery": str(self._recovery.path),
            "layout_version": LAYOUT_VERSION,
            "config_version": CONFIG_VERSION,
            "history": self._history.diagnostics(),
            "warning": self.load_warning,
        }

    # -- secrets --------------------------------------------------------------

    def get_secret(self, profile_id):
        if keyring is None:
            self._unreadable_secrets.add(profile_id)
            return ""
        try:
            secret = keyring.get_password("skynet", profile_id) or ""
            self._unreadable_secrets.discard(profile_id)
            return secret
        except Exception:  # noqa: BLE001 - boundary: surface failure without crashing
            self._unreadable_secrets.add(profile_id)
            return ""

    def set_secret(self, profile_id, secret):
        if keyring is None:
            return False
        try:
            keyring.set_password("skynet", profile_id, secret)
            return True
        except Exception:  # noqa: BLE001 - boundary: surface failure without crashing
            return False

    def delete_secret(self, profile_id):
        if keyring is None:
            return
        try:
            keyring.delete_password("skynet", profile_id)
            self._saved_secrets[profile_id] = ""
            self._withheld_secrets.discard(profile_id)
            self._unreadable_secrets.discard(profile_id)
        except Exception:  # noqa: S110,BLE001 - intentional best-effort
            # Best-effort cleanup; a missing or locked keyring is not fatal.
            pass

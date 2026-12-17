"""Local-first JSON storage shared by Mesh and NetScope.

A :class:`Workspace` owns one application profile on disk: settings, documents,
rolling snapshots, and atomic ``0600`` writes. The on-disk layout is selected
with :class:`StoreConfig`, so the existing ``~/.mesh`` and ``~/.netscope``
profiles keep working unchanged.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .graph import Graph


class StoreError(RuntimeError):
    """Raised when a document cannot be read or written."""


def slugify(value: str, *, fallback: str = "graph") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value).lower()).strip("-")
    return slug or fallback


@dataclass(frozen=True, slots=True)
class StoreConfig:
    """Everything that differs between two local application profiles."""

    app_name: str
    env_var: str
    home_dirname: str
    maps_dirname: str
    last_key: str
    demo_filename: str
    slug_fallback: str = "graph"
    snapshot_limit: int = 40


def default_home(config: StoreConfig) -> Path:
    override = os.environ.get(config.env_var)
    if override:
        return Path(override).expanduser()
    return Path.home() / config.home_dirname


class Workspace:
    """Owns the on-disk profile: settings, documents, and snapshots."""

    def __init__(
        self,
        config: StoreConfig,
        home: Path | None = None,
        *,
        document_factory: Callable[[dict[str, Any]], Any] | None = None,
        sample_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.config = config
        self.home = Path(home) if home is not None else default_home(config)
        self.maps_dir = self.home / config.maps_dirname
        self.snapshots_dir = self.home / "snapshots"
        self.settings_path = self.home / "settings.json"
        self.settings: dict[str, Any] = {}
        self.path: Path | None = None
        self._document_factory = document_factory or Graph.from_dict
        self._sample_factory = sample_factory

    @property
    def mappings_dir(self) -> Path:
        """Alias kept for Mesh's existing naming."""
        return self.maps_dir

    # ------------------------------------------------------------------
    # Startup
    # ------------------------------------------------------------------
    def ensure_dirs(self) -> None:
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            self.maps_dir.mkdir(parents=True, exist_ok=True)
            self.snapshots_dir.mkdir(parents=True, exist_ok=True)
            os.chmod(self.home, 0o700)
            os.chmod(self.maps_dir, 0o700)
            os.chmod(self.snapshots_dir, 0o700)
        except OSError as exc:
            raise StoreError(f"Could not create data folder: {exc}") from exc

    def bootstrap(self) -> tuple[Any, Path]:
        """Open the last document, then the demo, then create a sample."""
        self.ensure_dirs()
        self.settings = self.load_settings()

        last = self.settings.get(self.config.last_key)
        if last:
            candidate = Path(str(last))
            if candidate.exists():
                try:
                    document = self.load(candidate)
                    self.path = candidate
                    return document, candidate
                except StoreError:
                    pass

        demo_path = self.maps_dir / self.config.demo_filename
        if demo_path.exists():
            try:
                document = self.load(demo_path)
                self.path = demo_path
                self.remember_path(demo_path)
                return document, demo_path
            except StoreError:
                self._quarantine(demo_path)

        if self._sample_factory is None:
            raise StoreError("No document exists and no sample factory was provided.")
        document = self._sample_factory()
        self.path = demo_path
        self.save(document, demo_path)
        self.remember_path(demo_path)
        return document, demo_path

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    def load_settings(self) -> dict[str, Any]:
        if not self.settings_path.exists():
            return {}
        try:
            raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def save_settings(self) -> None:
        self.ensure_dirs()
        self.settings["version"] = 1
        self._write_json(self.settings_path, self.settings)

    def set_setting(self, key: str, value: Any) -> None:
        self.settings[key] = value

    def aux_path(self, name: str) -> Path:
        """Path for a small auxiliary JSON file in the profile home."""
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise StoreError("Invalid auxiliary data name.")
        return self.home / f"{name}.json"

    def load_aux(self, name: str, default: Any = None) -> Any:
        """Read auxiliary data, returning ``default`` when absent or corrupt."""
        try:
            path = self.aux_path(name)
        except StoreError:
            return default
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return default

    def save_aux(self, name: str, payload: Any) -> None:
        """Atomically write auxiliary data with the profile's 0600 policy."""
        self.ensure_dirs()
        self._write_json(self.aux_path(name), payload)

    def remember_path(self, path: Path) -> None:
        self.path = Path(path)
        self.settings[self.config.last_key] = str(path)
        self.save_settings()

    # ------------------------------------------------------------------
    # Documents
    # ------------------------------------------------------------------
    def load(self, path: Path | str) -> Any:
        target = Path(path)
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise StoreError(f"Document not found: {target}") from exc
        except (OSError, ValueError) as exc:
            raise StoreError(f"Could not read document: {exc}") from exc
        try:
            return self._document_factory(raw)
        except (TypeError, ValueError) as exc:
            raise StoreError(f"Document is not valid: {exc}") from exc

    def save(self, document: Any, path: Path | str | None = None) -> Path:
        target = Path(path) if path is not None else self.path
        if target is None:
            raise StoreError("No document file is selected.")
        self.ensure_dirs()
        self._write_json(target, document.to_dict())
        self.path = target
        return target

    def save_as(self, document: Any, path: Path | str) -> Path:
        target = Path(path)
        self.save(document, target)
        self.remember_path(target)
        return target

    def suggested_path(self, name: str) -> Path:
        return self.maps_dir / f"{slugify(name, fallback=self.config.slug_fallback)}.json"

    def unique_path(self, name: str) -> Path:
        base = slugify(name, fallback=self.config.slug_fallback)
        candidate = self.maps_dir / f"{base}.json"
        counter = 2
        while candidate.exists():
            candidate = self.maps_dir / f"{base}-{counter}.json"
            counter += 1
        return candidate

    def export(self, document: Any, path: Path | str) -> Path:
        target = Path(path)
        self._write_json(target, document.to_dict())
        return target

    # ------------------------------------------------------------------
    # Rolling version snapshots
    # ------------------------------------------------------------------
    def snapshot(
        self,
        document: Any,
        *,
        label: str = "Autosave",
        minimum_interval: float = 45.0,
    ) -> Path | None:
        """Write a version snapshot when the document has changed."""
        self.ensure_dirs()
        payload = document.to_dict()
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
        if digest == self.settings.get("last_snapshot_hash"):
            return None
        last_at = float(self.settings.get("last_snapshot_at") or 0.0)
        if (minimum_interval and time.time() - last_at < minimum_interval
                and self.list_snapshots(limit=1)):
            return None
        stamp = time.strftime("%Y%m%d-%H%M%S")
        slug = slugify(label, fallback="snapshot")[:32]
        target = self.snapshots_dir / f"{stamp}-{slug}.json"
        counter = 2
        while target.exists():
            target = self.snapshots_dir / f"{stamp}-{slug}-{counter}.json"
            counter += 1
        self._write_json(target, {
            "label": label,
            "created_at": time.time(),
            "map": payload,
        })
        self.settings["last_snapshot_hash"] = digest
        self.settings["last_snapshot_at"] = time.time()
        self.save_settings()
        self._prune_snapshots()
        return target

    def list_snapshots(
        self, *, limit: int | None = None
    ) -> list[tuple[Path, str, float]]:
        if limit is None:
            limit = self.config.snapshot_limit
        if not self.snapshots_dir.exists():
            return []
        entries: list[tuple[Path, str, float]] = []
        for path in self.snapshots_dir.glob("*.json"):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(raw, dict) or not isinstance(raw.get("map"), dict):
                continue
            entries.append((
                path,
                str(raw.get("label") or path.stem),
                float(raw.get("created_at") or path.stat().st_mtime),
            ))
        entries.sort(key=lambda item: item[2], reverse=True)
        return entries[:max(1, limit)]

    def load_snapshot(self, path: Path | str) -> Any:
        target = Path(path)
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise StoreError(f"Could not read snapshot: {exc}") from exc
        if not isinstance(raw, dict) or not isinstance(raw.get("map"), dict):
            raise StoreError("Snapshot file is not valid.")
        try:
            return self._document_factory(raw["map"])
        except (TypeError, ValueError) as exc:
            raise StoreError(f"Snapshot is not valid: {exc}") from exc

    def _prune_snapshots(self) -> None:
        entries = self.list_snapshots(limit=None)
        for path, _label, _created in entries[self.config.snapshot_limit:]:
            try:
                path.unlink()
            except OSError:
                pass

    # ------------------------------------------------------------------
    # Files
    # ------------------------------------------------------------------
    def _write_json(self, path: Path, payload: dict[str, Any]) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            handle, temp_name = tempfile.mkstemp(
                prefix=f".{path.stem}-", suffix=".tmp", dir=str(path.parent))
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as stream:
                    json.dump(payload, stream, indent=2, ensure_ascii=False)
                    stream.write("\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                os.chmod(temp_name, 0o600)
                os.replace(temp_name, path)
            except BaseException:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
                raise
        except OSError as exc:
            raise StoreError(f"Could not write {path.name}: {exc}") from exc

    def _quarantine(self, path: Path) -> None:
        stamp = int(time.time())
        try:
            path.replace(path.with_suffix(f".corrupt-{stamp}.json"))
        except OSError:
            pass

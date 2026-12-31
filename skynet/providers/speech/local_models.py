"""Local Whisper model metadata, cache probing, download, and loading."""

from __future__ import annotations

import fnmatch
import logging
import os
from contextlib import contextmanager
from pathlib import Path
from threading import Condition, Event, Lock
from typing import Any

from skynet.domain.speech import pcm_to_wav
from skynet.platform.tasks import spawn

from .errors import SpeechError, WhisperPrepareCancelled

log = logging.getLogger(__name__)

class _DecodeLock:
    """One-at-a-time local decode gate with cancel-aware waiting.

    Whisper decodes must stay serialized for one cached model object. A plain
    lock would leave cancelled live previews blocked in a pool thread until
    the active decode finishes; this gate lets waiting callers observe their
    cancel event and leave immediately.
    """

    def __init__(self):
        self._condition = Condition()
        self._locked = False

    def _acquire(self, cancel_event=None):
        with self._condition:
            while self._locked:
                if cancel_event is not None and cancel_event.is_set():
                    raise InterruptedError("Local Whisper decode cancelled.")
                self._condition.wait(timeout=0.05)
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Local Whisper decode cancelled.")
            self._locked = True

    def _release(self):
        with self._condition:
            self._locked = False
            self._condition.notify()

    @contextmanager
    def guard(self, cancel_event=None):
        self._acquire(cancel_event)
        try:
            yield
        finally:
            self._release()

    def __enter__(self):
        self._acquire()
        return self

    def __exit__(self, *_exc):
        self._release()
        return False


_LOCAL_MODELS: dict[str, object] = {}
_LOCAL_WARMED: set[str] = set()
_LOCAL_MODELS_LOCK = Lock()
_LOCAL_DECODE_LOCK = _DecodeLock()
_LOCAL_MODEL_ACTIVE_LOCK = Lock()
_LOCAL_MODEL_ACTIVE: dict[str, int] = {}
_LOCAL_MODEL_DELETING: set[str] = set()
WHISPER_MODEL_SIZES = {
    "tiny": "~75 MB",
    "base": "~145 MB",
    "small": "~480 MB",
    "medium": "~1.5 GB",
    "large-v3": "~3 GB",
}
WHISPER_MODEL_REPOS = {
    "tiny": "Systran/faster-whisper-tiny",
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
    "large-v3": "Systran/faster-whisper-large-v3",
}
# Pin snapshots so a first-use download cannot silently change upstream.
WHISPER_MODEL_REVISIONS = {
    "tiny": "d90ca5fe260221311c53c58e660288d3deb8d356",
    "base": "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66",
    "small": "536b0662742c02347bc0e980a01041f333bce120",
    "medium": "08e178d48790749d25932bbc082711ddcfdfbc4f",
    "large-v3": "edaa852ec7e145841d8ffdb056a99866b5f0a478",
}
_WHISPER_ALLOW_PATTERNS = [
    "config.json",
    "preprocessor_config.json",
    "model.bin",
    "tokenizer.json",
    "vocabulary.*",
]
_WHISPER_REQUIRED_FILES = ("config.json", "model.bin", "tokenizer.json")
_HUGGINGFACE_DOWNLOAD_LOCK = Lock()
_LOCAL_MODEL_LOAD_LOCKS: dict[str, Lock] = {}
_WHISPER_CHUNK_SIZE = 256 * 1024


def _model_load_lock(name: str) -> Lock:
    with _LOCAL_MODELS_LOCK:
        lock = _LOCAL_MODEL_LOAD_LOCKS.get(name)
        if lock is None:
            lock = Lock()
            _LOCAL_MODEL_LOAD_LOCKS[name] = lock
        return lock

def hold_local_model(model: str) -> str:
    """Keep one local model protected from deletion for an active session."""
    name = str(model or "base")
    _hold_model_active(name)
    return name


def release_local_model(model: str) -> None:
    """Release one activation hold previously acquired by hold_local_model."""
    _release_model_active(str(model or "base"))


def _hold_model_active(name: str) -> None:
    with _LOCAL_MODEL_ACTIVE_LOCK:
        if name in _LOCAL_MODEL_DELETING:
            raise SpeechError(
                f"The Whisper model '{name}' is being deleted. Try again shortly.")
        _LOCAL_MODEL_ACTIVE[name] = _LOCAL_MODEL_ACTIVE.get(name, 0) + 1


def _release_model_active(name: str) -> None:
    with _LOCAL_MODEL_ACTIVE_LOCK:
        remaining = _LOCAL_MODEL_ACTIVE.get(name, 1) - 1
        if remaining > 0:
            _LOCAL_MODEL_ACTIVE[name] = remaining
        else:
            _LOCAL_MODEL_ACTIVE.pop(name, None)


def local_whisper_available() -> bool:
    """Return whether the optional faster-whisper package can be imported."""
    try:
        import faster_whisper  # noqa: F401
    except Exception:  # noqa: BLE001 - boundary: optional dependency load
        return False
    return True

def _whisper_repo_id(model: str) -> str:
    name = str(model or "")
    if name in WHISPER_MODEL_REPOS:
        return WHISPER_MODEL_REPOS[name]
    return name if "/" in name else ""


def _cached_whisper_repo(model: str):
    repo_id = _whisper_repo_id(model)
    if not repo_id:
        return None
    try:
        from huggingface_hub import scan_cache_dir
    except ImportError:
        return None
    try:
        info = scan_cache_dir()
    except Exception:  # boundary: cache inspection is optional
        log.debug("Could not inspect the Hugging Face cache", exc_info=True)
        return None
    return next((repo for repo in info.repos if repo.repo_id == repo_id), None)


def _snapshot_complete(path) -> bool:
    root = Path(path)
    if not all((root / name).is_file() for name in _WHISPER_REQUIRED_FILES):
        return False
    return any(root.glob("vocabulary.*"))


def _whisper_snapshot_path(repo, expected_revision: str = "") -> str:
    """Return a complete cached snapshot path, or an empty string."""
    if repo is None:
        return ""
    revisions = list(getattr(repo, "revisions", ()) or ())
    if not revisions:
        return ""
    for revision in revisions:
        commit_hash = getattr(revision, "commit_hash", None)
        if (expected_revision and commit_hash is not None
                and str(commit_hash).lower() != expected_revision.lower()):
            continue
        snapshot_path = getattr(revision, "snapshot_path", None)
        if snapshot_path is None:
            # Minimal cache fixtures without paths represent an available repo.
            return ""
        if _snapshot_complete(snapshot_path):
            return str(snapshot_path)
    return ""


def whisper_model_cached(model: str) -> bool:
    """Return whether a complete model snapshot is in the Hugging Face cache."""
    repo = _cached_whisper_repo(model)
    if repo is None:
        return False
    revisions = list(getattr(repo, "revisions", ()) or ())
    if revisions and all(
            getattr(revision, "snapshot_path", None) is None
            for revision in revisions):
        return True
    return bool(_whisper_snapshot_path(
        repo, WHISPER_MODEL_REVISIONS.get(model, "")))


def whisper_model_cache_size(model: str) -> int:
    """Return cached model size in bytes, or zero when it is not downloaded."""
    repo = _cached_whisper_repo(model)
    return int(getattr(repo, "size_on_disk", 0) or 0) if repo is not None else 0


def local_model_loaded(model: str) -> bool:
    """Return whether this model is already loaded in the current process."""
    return str(model or "") in _LOCAL_MODELS


def _cache_local_model(name: str, model) -> None:
    """Keep one loaded local Whisper model per process."""
    for cached_name in list(_LOCAL_MODELS):
        if cached_name != name:
            _LOCAL_MODELS.pop(cached_name, None)
            _LOCAL_WARMED.discard(cached_name)
    existing = _LOCAL_MODELS.get(name)
    if existing is not None and existing is not model:
        _LOCAL_WARMED.discard(name)
    _LOCAL_MODELS[name] = model


def _warm_local_model(name: str, model) -> None:
    """Run one tiny decode once per model so first speech is not cold."""
    if name in _LOCAL_WARMED:
        return
    transcribe = getattr(model, "transcribe", None)
    if not callable(transcribe):
        _LOCAL_WARMED.add(name)
        return
    try:
        audio = _wav_to_float32(pcm_to_wav(b"\x00\x00" * 1600))
        with _LOCAL_DECODE_LOCK:
            # Silence with VAD enabled is filtered to an empty clip, which
            # skips the encoder/decoder warm-up and leaves the first real
            # dictation slow. Decode the tiny clip directly instead.
            segments, _info = transcribe(
                audio,
                language=None,
                vad_filter=False,
                condition_on_previous_text=False,
                without_timestamps=True,
                temperature=0.0,
                beam_size=1,
                best_of=1,
            )
            for _segment in segments:
                continue
    except Exception:  # boundary: optional model warm-up must not block use
        log.debug("Local Whisper warm-up failed", exc_info=True)
    else:
        _LOCAL_WARMED.add(name)


def delete_local_model(model: str):
    """Remove one downloaded Whisper model from the Hugging Face cache.

    Returns ``(ok, message)``. Loaded model objects are released first; if the
    model is currently transcribing or the platform still holds a file handle,
    the caller gets a plain failure message.
    """
    name = str(model or "")
    repo_id = _whisper_repo_id(name)
    if not repo_id:
        return False, "Unknown Whisper model."
    with _LOCAL_MODEL_ACTIVE_LOCK:
        if _LOCAL_MODEL_ACTIVE.get(name, 0) > 0:
            return False, (
                "The Whisper model is currently in use. Stop dictation and "
                "try again.")
        if name in _LOCAL_MODEL_DELETING:
            return False, "The Whisper model is already being deleted."
        _LOCAL_MODEL_DELETING.add(name)
    try:
        with _LOCAL_MODELS_LOCK:
            _LOCAL_MODELS.pop(name, None)
            _LOCAL_WARMED.discard(name)
            import gc

            gc.collect()
            try:
                from huggingface_hub import scan_cache_dir
            except ImportError:
                return False, "huggingface_hub is not installed."
            try:
                info = scan_cache_dir()
                repo = next(
                    (item for item in info.repos if item.repo_id == repo_id),
                    None)
                if repo is None:
                    return True, "The Whisper model is not downloaded."
                revisions = [revision.commit_hash for revision in repo.revisions]
                strategy = info.delete_revisions(*revisions)
                freed = int(getattr(strategy, "expected_freed_size", 0) or 0)
                strategy.execute()
            except Exception:  # boundary: filesystem or cache failure
                log.debug("Could not delete the Whisper model", exc_info=True)
                return False, (
                    "The Whisper model could not be deleted. Stop dictation, close any "
                    "other Skynet window using it, and try again."
                )
            size = f" ({freed / 1_000_000:.0f} MB)" if freed else ""
            return True, f"Deleted the Whisper model{size}."
    finally:
        with _LOCAL_MODEL_ACTIVE_LOCK:
            _LOCAL_MODEL_DELETING.discard(name)


def prepare_local_model(
    model: str,
    *,
    status=None,
    progress=None,
    cancel_event=None,
) -> object:
    """Load or download one local Whisper model, reporting progress."""
    name = str(model or "base")
    size = WHISPER_MODEL_SIZES.get(name)
    if status is not None:
        status(
            f"Preparing Whisper '{name}'"
            + (f" ({size})" if size else "")
            + "…"
        )
    return _local_model(
        name, status=status, progress=progress, cancel_event=cancel_event)


class _WhisperDownloadProgress:
    """Report download percentage from tqdm progress and cache bytes."""

    def __init__(self, repo_id="", *, total=0, progress=None):
        self.repo_id = str(repo_id or "")
        self.total = max(0, int(total or 0))
        self.progress = progress
        self._use_disk = bool(self.repo_id and self.total)
        self._last = None
        self._lock = Lock()
        self._stop = Event()
        self._thread = None

    def start(self):
        if not self._use_disk or self.progress is None:
            return
        self._sample_disk()
        if self._stop.is_set():
            return
        self._thread = spawn(
            self._poll_disk, name="skynet-whisper-download")

    def stop(self):
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=1.0)

    def _poll_disk(self):
        while not self._stop.wait(0.12):
            self._sample_disk()

    def _sample_disk(self):
        if self.total <= 0:
            return
        done = _whisper_cache_blob_bytes(self.repo_id)
        percent = max(0, min(99, int(done * 100 / self.total)))
        self.emit(percent)

    def report_tqdm(self, done, total, *, limit=100):
        """Report Hub progress as a fraction of the expected model bytes.

        Newer huggingface_hub aggregates per-file progress through tqdm and
        knows the true sizes as files start. Prefer our full model total when
        it is known so a short first file cannot momentarily read as 100%.
        """
        bar_total = max(0, int(total or 0))
        denominator = self.total if self.total > 0 else bar_total
        if denominator <= 0:
            return
        done_bytes = max(0.0, float(done or 0))
        percent = round(done_bytes * 100.0 / float(denominator))
        if limit < 100:
            percent = min(percent, max(0, int(limit)))
        self.emit(percent)

    def emit(self, percent):
        value = max(0, min(100, int(percent)))
        with self._lock:
            if self._last is not None and value <= self._last:
                return
            self._last = value
            callback = self.progress
            if callback is None:
                return
            try:
                callback(value)
            except Exception:  # pragma: no cover - UI callback boundary
                log.debug("Whisper progress callback failed", exc_info=True)


def _whisper_cache_blob_dir(repo_id: str) -> Path:
    try:
        from huggingface_hub import constants
    except ImportError:
        return Path()
    cache = str(getattr(constants, "HF_HUB_CACHE", "") or "")
    if not cache:
        return Path()
    folder = "models--" + str(repo_id).replace("/", "--")
    return Path(cache).expanduser() / folder / "blobs"


def _whisper_cache_blob_bytes(repo_id: str) -> int:
    blobs = Path(_whisper_cache_blob_dir(repo_id))
    if not blobs.parts:
        return 0
    total = 0
    try:
        with os.scandir(blobs) as entries:
            for entry in entries:
                try:
                    # Newer huggingface_hub deduplicates Xet downloads in a
                    # shared blob store and replaces completed repo blobs with
                    # symlinks. Follow them so finished bytes stay counted, and
                    # include per-download ``.incomplete`` temporary files.
                    if entry.is_file(follow_symlinks=True):
                        total += entry.stat(follow_symlinks=True).st_size
                except OSError:
                    continue
    except OSError:
        return 0
    return total


def _whisper_download_total(name: str) -> int:
    """Return the exact byte total for the model files we download."""
    repo_id = _whisper_repo_id(name)
    if not repo_id:
        return 0
    try:
        from huggingface_hub import HfApi
        total = 0
        for entry in HfApi().list_repo_tree(repo_id, recursive=True):
            path = getattr(entry, "path", None)
            size = getattr(entry, "size", None)
            if not path or not isinstance(size, int):
                continue
            if any(fnmatch.fnmatch(path, pattern)
                   for pattern in _WHISPER_ALLOW_PATTERNS):
                total += size
        return total
    except Exception:  # boundary: metadata lookup is optional
        log.debug("Could not read Whisper repository metadata", exc_info=True)
        return 0


@contextmanager
def _small_download_chunks():
    """Keep Hugging Face HTTP writes small so progress and cancel stay responsive."""
    with _HUGGINGFACE_DOWNLOAD_LOCK:
        try:
            from huggingface_hub import constants
        except ImportError:
            yield
            return
        original = int(getattr(constants, "DOWNLOAD_CHUNK_SIZE", 0) or 0)
        try:
            if original > _WHISPER_CHUNK_SIZE:
                constants.DOWNLOAD_CHUNK_SIZE = _WHISPER_CHUNK_SIZE
            yield
        finally:
            if original:
                constants.DOWNLOAD_CHUNK_SIZE = original


def _download_progress_tqdm(progress=None, cancel_event=None):
    """Build a silent tqdm subclass that checks cancellation and reports progress.

    Hugging Face Hub uses ``tqdm_class`` for its aggregate snapshot bars. Both
    those byte updates and a cache-byte monitor feed the reporter so progress
    stays smooth while a file is still downloading, including when Hub writes
    through temporary files or a shared blob store.
    """
    try:
        from huggingface_hub.utils.tqdm import tqdm as _BaseTqdm
    except ImportError:  # pragma: no cover - older huggingface_hub layouts
        try:
            from huggingface_hub.utils import tqdm as _BaseTqdm
        except ImportError:  # pragma: no cover - minimal test environments
            from tqdm.auto import tqdm as _BaseTqdm

    reporter = (
        progress if isinstance(progress, _WhisperDownloadProgress)
        else _WhisperDownloadProgress(progress=progress)
    )
    minimum_total = 10_000_000

    def check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise WhisperPrepareCancelled()

    class _ModelDownloadTqdm(_BaseTqdm):
        def __init__(self, *args, **kwargs):
            name = kwargs.get("name")
            self._progress_name = str(name or "")
            if name is None:
                total = int(kwargs.get("total") or 0)
                self._report_download = (
                    kwargs.get("unit") == "B" and total >= minimum_total)
            else:
                self._report_download = name in (
                    "huggingface_hub.snapshot_download",
                    "huggingface_hub.snapshot_download.transfer",
                )
            kwargs["disable"] = True
            check_cancel()
            super().__init__(*args, **kwargs)

        def update(self, n=1):
            check_cancel()
            if getattr(self, "disable", False):
                if n is None:
                    n = 1
                self.n = max(0, (getattr(self, "n", 0) or 0) + n)
                result = True
            else:
                result = super().update(n)
            if self._report_download:
                self._emit_percent()
            return result

        def refresh(self, *args, **kwargs):
            check_cancel()
            return super().refresh(*args, **kwargs)

        def set_description(self, *args, **kwargs):
            check_cancel()
            return super().set_description(*args, **kwargs)

        def set_description_str(self, *args, **kwargs):
            check_cancel()
            return super().set_description_str(*args, **kwargs)

        def set_postfix_str(self, *args, **kwargs):
            check_cancel()
            return super().set_postfix_str(*args, **kwargs)

        def _emit_percent(self) -> None:
            total = float(getattr(self, "total", 0) or 0)
            if total < minimum_total:
                total = float(reporter.total or 0)
            if total < minimum_total:
                return
            done = max(0.0, float(getattr(self, "n", 0) or 0))
            # Xet reports network transfer bytes while reconstructing the file;
            # keep the final percent reserved for the completed download.
            limit = 99 if self._progress_name.endswith(".transfer") else 100
            reporter.report_tqdm(done, total, limit=limit)

    return _ModelDownloadTqdm


def _abort_whisper_download() -> None:
    """Abort an in-flight Hugging Face Xet download session."""
    try:
        from huggingface_hub.utils._xet import abort_xet_session
    except Exception:  # boundary: older hub without Xet support
        log.debug("Xet download abort is unavailable", exc_info=True)
        return
    try:
        abort_xet_session()
    except Exception:  # boundary: best-effort session abort
        log.debug("Could not abort Whisper download session", exc_info=True)


def _download_local_model(
    name: str,
    *,
    progress=None,
    cancel_event=None,
) -> str:
    repo_id = _whisper_repo_id(name)
    if not repo_id:
        return ""
    if cancel_event is not None and cancel_event.is_set():
        raise WhisperPrepareCancelled()
    try:
        import huggingface_hub
    except ImportError:
        return ""

    stop_watcher = None
    watcher = None
    reporter = None
    if cancel_event is not None:
        stop_watcher = Event()

        def watch_cancel():
            # Xet progress callbacks run inside Rust and swallow Python
            # exceptions, so cancellation must abort the whole session too.
            while not stop_watcher.is_set():
                if cancel_event.is_set():
                    _abort_whisper_download()
                    if stop_watcher.wait(0.05):
                        break
                else:
                    cancel_event.wait(0.05)

        watcher = spawn(watch_cancel, name="skynet-whisper-cancel")

    try:
        total = _whisper_download_total(name)
        if cancel_event is not None and cancel_event.is_set():
            raise WhisperPrepareCancelled()
        reporter = _WhisperDownloadProgress(
            repo_id, total=total, progress=progress)
        progress_class = _download_progress_tqdm(reporter, cancel_event)
        reporter.start()
        try:
            with _small_download_chunks():
                download_options = {
                    "allow_patterns": _WHISPER_ALLOW_PATTERNS,
                    "tqdm_class": progress_class,
                }
                revision = WHISPER_MODEL_REVISIONS.get(name)
                if revision:
                    download_options["revision"] = revision
                snapshot = huggingface_hub.snapshot_download(
                    repo_id, **download_options)
        except WhisperPrepareCancelled:
            raise
        except Exception as exc:  # boundary: network or cache failure
            if cancel_event is not None and cancel_event.is_set():
                raise WhisperPrepareCancelled() from exc
            log.debug("Local Whisper model download failed", exc_info=True)
            raise SpeechError(
                "Local Whisper could not load this model. Check the network, "
                "disk space, and the selected model size."
            ) from exc
    finally:
        if stop_watcher is not None:
            stop_watcher.set()
        if watcher is not None:
            watcher.join(timeout=0.5)
        if reporter is not None:
            reporter.stop()
    reporter.emit(100)
    return str(snapshot or "")

def _wav_to_float32(audio: bytes):
    """Decode our in-memory PCM16 WAV to mono 16 kHz float32 for Whisper.

    Passing a file-like object to faster-whisper delegates to PyAV. Some
    PyAV/faster-whisper combinations disagree about ``av.open`` keyword
    arguments, so we decode the small, known WAV shape ourselves.
    """
    import io
    import wave

    import numpy as np

    try:
        with wave.open(io.BytesIO(audio), "rb") as reader:
            channels = reader.getnchannels()
            width = reader.getsampwidth()
            rate = reader.getframerate()
            frames = reader.readframes(reader.getnframes())
    except (wave.Error, EOFError, ValueError) as exc:
        raise SpeechError("The captured audio could not be decoded.") from exc
    if width == 2:
        samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 4:
        samples = np.frombuffer(frames, dtype="<i4").astype(np.float32) / 2147483648.0
    elif width == 1:
        samples = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise SpeechError("The captured audio format is not supported.")
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    if rate != 16_000 and len(samples):
        duration = len(samples) / float(rate)
        target_length = max(1, round(duration * 16_000))
        samples = np.interp(
            np.linspace(0.0, len(samples) - 1.0, target_length),
            np.arange(len(samples), dtype=np.float32),
            samples,
        ).astype(np.float32)
    return np.ascontiguousarray(samples, dtype=np.float32)


def _local_model_candidates(cpu_threads: int):
    """Return fast local runtime options in preference order."""
    candidates: list[dict[str, Any]] = []
    try:
        import ctranslate2
        if int(ctranslate2.get_cuda_device_count()) > 0:
            candidates.append({"device": "cuda", "compute_type": "float16"})
    except Exception:  # boundary: optional accelerator probe
        log.debug("Could not probe CUDA for local Whisper", exc_info=True)
    candidates.append({"device": "cpu", "compute_type": "int8"})
    candidates.append({"device": "auto", "compute_type": "default"})
    for options in candidates:
        if cpu_threads > 1:
            options["cpu_threads"] = cpu_threads
    return candidates


def _load_local_model(WhisperModel, model_path, cpu_threads, *, check_cancel=None):
    last_error = None
    for options in _local_model_candidates(cpu_threads):
        if check_cancel is not None:
            check_cancel()
        try:
            return WhisperModel(model_path, **options)
        except TypeError:
            # Lightweight stubs and older faster-whisper versions may not
            # accept cpu_threads.
            legacy = dict(options)
            legacy.pop("cpu_threads", None)
            try:
                return WhisperModel(model_path, **legacy)
            except Exception as exc:  # boundary: runtime load attempt
                last_error = exc
                log.debug("Local Whisper load option failed", exc_info=True)
                continue
        except Exception as exc:  # boundary: runtime load attempt
            last_error = exc
            log.debug("Local Whisper load option failed", exc_info=True)
            continue
    if last_error is not None:
        raise last_error
    raise SpeechError("Local Whisper could not load this model.")


def _local_model(name: str, *, status=None, progress=None, cancel_event=None):
    def report(value):
        if progress is not None:
            try:
                progress(max(0, min(100, int(value))))
            except Exception:  # pragma: no cover - UI callback boundary
                log.debug("Whisper progress callback failed", exc_info=True)

    def check_cancel():
        if cancel_event is not None and cancel_event.is_set():
            raise WhisperPrepareCancelled()

    _hold_model_active(name)
    try:
        with _model_load_lock(name):
            with _LOCAL_MODELS_LOCK:
                check_cancel()
                cached = _LOCAL_MODELS.get(name)
            if cached is not None:
                _warm_local_model(name, cached)
                report(100)
                if status is not None:
                    status(f"Whisper '{name}' is ready.")
                return cached
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise SpeechError(
                    "Local Whisper is not installed. Install the speech extra to use it."
                ) from exc
            repo_id = _whisper_repo_id(name)
            model_path = name
            if repo_id:
                cached_snapshot = _whisper_snapshot_path(
                    _cached_whisper_repo(name),
                    WHISPER_MODEL_REVISIONS.get(name, ""))
                if cached_snapshot:
                    model_path = cached_snapshot
                    report(100)
                    if status is not None:
                        status(f"Loading Whisper '{name}'…")
                else:
                    size = WHISPER_MODEL_SIZES.get(name)
                    if status is not None:
                        status(
                            f"Downloading Whisper '{name}'"
                            + (f" ({size})" if size else "")
                            + " from Hugging Face…")
                    report(0)
                    downloaded_path = _download_local_model(
                        name, progress=report, cancel_event=cancel_event)
                    check_cancel()
                    if downloaded_path:
                        model_path = downloaded_path
                    report(100)
                    if status is not None:
                        status(f"Loading Whisper '{name}'…")
            else:
                report(100)
                if status is not None:
                    status(f"Loading Whisper '{name}'…")
            check_cancel()
            try:
                cpu_threads = max(
                    1, min(8, (os.cpu_count() or 2) - 1))
                model = _load_local_model(
                    WhisperModel, model_path, cpu_threads,
                    check_cancel=check_cancel)
            except WhisperPrepareCancelled:
                raise
            except Exception as exc:  # boundary: optional model runtime
                if cancel_event is not None and cancel_event.is_set():
                    raise WhisperPrepareCancelled() from exc
                log.debug("Local Whisper model load failed", exc_info=True)
                raise SpeechError(
                    "Local Whisper could not load this model. Check the network, "
                    "disk space, and the selected model size."
                ) from exc
            check_cancel()
            _warm_local_model(name, model)
            try:
                check_cancel()
            except WhisperPrepareCancelled:
                _LOCAL_WARMED.discard(name)
                raise
            with _LOCAL_MODELS_LOCK:
                _cache_local_model(name, model)
        if status is not None:
            status(f"Whisper '{name}' is ready.")
        return model
    finally:
        _release_model_active(name)


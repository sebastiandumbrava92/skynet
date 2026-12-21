"""Prevent system sleep during active local work.

This module is intentionally Qt-free and best-effort: unsupported platforms or
missing OS helpers make acquisition return false rather than failing the app.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from typing import Any

log = logging.getLogger(__name__)

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001


class SystemSleepInhibitor:
    """Hold one OS sleep-prevention assertion until released."""

    def __init__(self, *, platform_name: str | None = None, popen=None, which=None):
        self._platform = str(platform_name or sys.platform).lower()
        self._popen = popen or subprocess.Popen
        self._which = which or shutil.which
        self._process: Any = None
        self._stop_by_stdin = False
        self._windows_api: Any = None
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    def acquire(self) -> bool:
        if self._active:
            return True
        try:
            if self._platform.startswith("linux"):
                acquired = self._acquire_linux()
            elif self._platform == "darwin":
                acquired = self._acquire_macos()
            elif self._platform.startswith("win") or os.name == "nt":
                acquired = self._acquire_windows()
            else:
                acquired = False
        except Exception:  # boundary: OS sleep hooks are best-effort
            log.warning("Could not inhibit system sleep", exc_info=True)
            self.release()
            acquired = False
        self._active = bool(acquired)
        return self._active

    def release(self) -> None:
        if not self._active and self._process is None and self._windows_api is None:
            return
        try:
            if self._windows_api is not None:
                self._windows_api.SetThreadExecutionState(_ES_CONTINUOUS)
            process = self._process
            self._process = None
            if process is not None:
                if self._stop_by_stdin:
                    self._close_stdin(process)
                    self._wait_for_process(process)
                else:
                    self._stop_process(process, terminate_first=True)
        except Exception:  # boundary: release must never block shutdown
            log.warning("Could not release sleep inhibitor", exc_info=True)
        finally:
            self._stop_by_stdin = False
            self._windows_api = None
            self._active = False

    def _acquire_linux(self) -> bool:
        executable = self._which("systemd-inhibit")
        if not executable:
            return False
        process = self._popen(
            [
                executable,
                "--what=sleep:idle:handle-lid-switch",
                "--who=Skynet",
                "--why=Agents are running",
                "--mode=block",
                "cat",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if process is None or process.poll() is not None:
            if process is not None:
                self._close_stdin(process)
                self._wait_for_process(process)
            return False
        self._process = process
        self._stop_by_stdin = True
        return True

    def _acquire_macos(self) -> bool:
        executable = self._which("caffeinate")
        if not executable:
            return False
        process = self._popen(
            [executable, "-i", "-m", "-s", "-w", str(os.getpid())],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if process is None or process.poll() is not None:
            return False
        self._process = process
        self._stop_by_stdin = False
        return True

    def _acquire_windows(self) -> bool:
        import ctypes

        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return False
        api = windll.kernel32
        if not api.SetThreadExecutionState(
                _ES_CONTINUOUS | _ES_SYSTEM_REQUIRED):
            return False
        self._windows_api = api
        return True

    @staticmethod
    def _close_stdin(process) -> None:
        stdin = getattr(process, "stdin", None)
        if stdin is None:
            return
        try:
            stdin.close()
        except (OSError, ValueError):
            pass

    def _wait_for_process(self, process) -> None:
        try:
            process.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            self._stop_process(process, terminate_first=True)
        except OSError:
            pass

    @staticmethod
    def _stop_process(process, *, terminate_first: bool) -> None:
        if terminate_first:
            try:
                process.terminate()
            except (OSError, AttributeError):
                pass
        try:
            process.wait(timeout=2.0)
            return
        except subprocess.TimeoutExpired:
            pass
        except OSError:
            return
        for action in ("terminate", "kill"):
            try:
                getattr(process, action)()
            except (OSError, AttributeError):
                pass
            try:
                process.wait(timeout=1.0)
                return
            except subprocess.TimeoutExpired:
                continue
            except OSError:
                return

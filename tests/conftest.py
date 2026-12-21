"""Shared fixtures for headless tests.

Qt is forced to the offscreen platform before any test imports PySide6. Each
test that touches the profile gets a private temporary home, and an autouse
check fails the test if a Skynet-owned thread survives it.
"""

from __future__ import annotations

import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYTEST_QT_API", "pyside6")

import pytest

from skynet.storage.paths import StorageInfo


@pytest.fixture
def profile_home(tmp_path, monkeypatch):
    """Return an isolated profile directory selected through the public env."""
    home = tmp_path / "profile"
    monkeypatch.setenv("SKYNET_HOME", str(home))
    monkeypatch.setenv("SKYNET_HOME_SOURCE", "test")
    return home


@pytest.fixture
def storage_info(profile_home):
    return StorageInfo(home=profile_home, source="test")


@pytest.fixture
def store(profile_home):
    """Open a loaded store, then release the profile lock on teardown."""
    from skynet.storage.store import SkynetStore

    opened = SkynetStore(profile_home)
    opened.load()
    try:
        yield opened
    finally:
        opened.close()


@pytest.fixture(autouse=True)
def _disable_real_sleep_inhibitor(monkeypatch):
    """Keep headless tests from acquiring a real host sleep inhibitor."""
    from skynet.app import keep_awake as keep_awake_module

    class _DisabledInhibitor:
        active = False

        def acquire(self):
            return False

        def release(self):
            return None

    monkeypatch.setattr(
        keep_awake_module, "SystemSleepInhibitor", _DisabledInhibitor)


@pytest.fixture(autouse=True)
def _assert_no_leaked_skynet_threads():
    """Fail fast when a test leaves a Skynet thread or non-daemon worker alive."""
    before = {thread.ident for thread in threading.enumerate()}
    yield
    deadline = time.monotonic() + 1.0
    leaked = []
    while True:
        leaked = [
            thread for thread in threading.enumerate()
            if thread.ident not in before
            and thread.is_alive()
            and (thread.name.startswith("skynet") or not thread.daemon)
        ]
        if not leaked or time.monotonic() >= deadline:
            break
        time.sleep(0.01)
    assert not leaked, "leaked threads: " + ", ".join(
        f"{thread.name} ({thread.ident})" for thread in leaked)

"""Tracked background threads join on shutdown."""

import threading

from skynet.platform import tasks


def test_spawn_tracks_and_shutdown_joins(qapp):
    finished = threading.Event()

    def work():
        finished.set()

    thread = tasks.spawn(work, name="skynet-test-task")
    assert finished.wait(1.0)
    thread.join(1.0)
    assert tasks.shutdown(1.0)


def test_shutdown_reports_surviving_threads(qapp):
    release = threading.Event()

    tasks.spawn(release.wait, 2.0, name="skynet-test-slow")
    try:
        assert not tasks.shutdown(0.01)
    finally:
        release.set()
        assert tasks.shutdown(1.0)


def test_untracked_thread_is_left_to_its_owner(qapp):
    release = threading.Event()

    thread = tasks.spawn(
        release.wait, 2.0, name="skynet-test-owned", track=False)
    try:
        assert tasks.shutdown(0.01)
    finally:
        release.set()
        assert tasks.shutdown(1.0)
        thread.join(1.0)

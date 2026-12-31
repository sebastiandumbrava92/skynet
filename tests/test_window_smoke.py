"""Headless composition smoke test for the real application window."""

from skynet.storage.store import SkynetStore


def test_window_builds_closes_and_releases_the_profile(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(50)

    from skynet.app.task_runner import io_pool_threads

    assert window.shell_feature.current_page == "Dashboard"
    assert window.chat_page_feature.composer is not None
    assert window.chat_page_feature.chat_scroll is not None
    assert window.pool.max_threads == io_pool_threads()
    assert window.subagent_pool.max_threads == io_pool_threads()
    assert window.read_pool.max_threads == io_pool_threads(
        minimum=4, maximum=12)

    window._quit_requested = True
    assert window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)

    # The lock must be released so a second instance can open the same profile.
    reopened = SkynetStore(profile_home)
    reopened.load()
    reopened.close()


def test_startup_opens_only_the_main_window(qtbot, profile_home, monkeypatch):
    from skynet.ui.file_viewer.feature import FileViewerFeature

    restored = []
    monkeypatch.setattr(
        FileViewerFeature, "restore", lambda self: restored.append(self))

    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(50)

    assert window.isVisible()
    assert restored == []

    window._quit_requested = True
    assert window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_product_save_prepares_once_and_submits_once(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    prepared = []
    submitted = []
    original_prepare = window.workspace_feature.prepare_save

    def prepare():
        prepared.append(True)
        if callable(original_prepare):
            original_prepare()

    window.workspace_feature.prepare_save = prepare
    window.workspace_feature.save_coordinator.submit = submitted.append

    window.workspace_feature._save_data()
    assert len(prepared) == 1
    assert len(submitted) == 1

    window.product_feature._save_data()
    assert len(prepared) == 2
    assert len(submitted) == 2

    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)

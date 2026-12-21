"""Keep-awake policy, platform helpers, and window lifecycle wiring."""

from __future__ import annotations

from skynet.app.keep_awake import KeepAwakeController
from skynet.platform.power import SystemSleepInhibitor


class _FakeInhibitor:
    def __init__(self, succeeds=True):
        self.succeeds = succeeds
        self.acquire_calls = 0
        self.release_calls = 0
        self.active = False

    def acquire(self):
        self.acquire_calls += 1
        if self.succeeds:
            self.active = True
        return self.succeeds

    def release(self):
        self.release_calls += 1
        self.active = False


class _FakeStdin:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class _FakeProcess:
    def __init__(self, *, poll_result=None):
        self.stdin = _FakeStdin()
        self._poll_result = poll_result
        self.waits = []
        self.terminated = False
        self.killed = False

    def poll(self):
        return self._poll_result

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return 0

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True


def test_controller_locks_only_while_agents_can_make_progress():
    inhibitor = _FakeInhibitor()
    requests = {}
    followers = {}
    settings = {"keep_awake_while_running": True}
    controller = KeepAwakeController(
        settings=settings,
        requests=requests,
        subagent_followers=followers,
        inhibitor=inhibitor,
    )

    controller.sync()
    assert inhibitor.acquire_calls == 0

    requests["active"] = {"kind": "chat"}
    controller.sync()
    assert controller.held is True
    assert inhibitor.acquire_calls == 1

    requests["approval"] = {"kind": "chat", "awaiting_approval": True}
    requests.pop("active")
    controller.sync()
    assert controller.held is False
    assert inhibitor.release_calls == 1

    requests["approval"].pop("awaiting_approval")
    requests["approval"]["forms"] = {"form-1": {"id": "form-1"}}
    controller.sync()
    assert controller.held is False

    requests["approval"]["forms"] = {}
    controller.sync()
    assert controller.held is True
    assert inhibitor.acquire_calls == 2

    requests.clear()
    controller.sync()
    assert controller.held is False
    followers["follower-1"] = object()
    controller.sync()
    assert controller.held is True
    followers.clear()
    controller.sync()
    assert controller.held is False

    settings["keep_awake_while_running"] = False
    requests["active"] = {"kind": "chat"}
    controller.sync()
    assert controller.held is False
    settings["keep_awake_while_running"] = True
    controller.sync()
    assert controller.held is True

    controller.release()
    assert controller.held is False
    assert inhibitor.release_calls >= 4


def test_controller_does_not_retry_unavailable_backend_until_state_resets():
    inhibitor = _FakeInhibitor(succeeds=False)
    requests = {"active": {"kind": "chat"}}
    settings = {"keep_awake_while_running": True}
    controller = KeepAwakeController(
        settings=settings,
        requests=requests,
        subagent_followers={},
        inhibitor=inhibitor,
    )

    controller.sync()
    controller.sync()
    assert inhibitor.acquire_calls == 1
    assert controller.held is False

    requests.clear()
    controller.sync()
    requests["active"] = {"kind": "chat"}
    controller.sync()
    assert inhibitor.acquire_calls == 2


def test_controller_counts_extra_work():
    inhibitor = _FakeInhibitor()
    extra = {"active": False}
    controller = KeepAwakeController(
        settings={"keep_awake_while_running": True},
        requests={},
        subagent_followers={},
        extra_work=lambda: extra["active"],
        inhibitor=inhibitor,
    )
    controller.sync()
    assert controller.held is False
    extra["active"] = True
    controller.sync()
    assert controller.held is True
    extra["active"] = False
    controller.sync()
    assert controller.held is False


def test_linux_inhibitor_uses_logind_helper_and_releases_stdin(monkeypatch):
    process = _FakeProcess()
    calls = []

    def fake_popen(args, **kwargs):
        calls.append((args, kwargs))
        return process

    inhibitor = SystemSleepInhibitor(
        platform_name="linux",
        popen=fake_popen,
        which=lambda name: f"/usr/bin/{name}",
    )

    assert inhibitor.acquire() is True
    assert inhibitor.active is True
    args, kwargs = calls[0]
    assert args[0] == "/usr/bin/systemd-inhibit"
    assert "--what=sleep:idle:handle-lid-switch" in args
    assert "--who=Skynet" in args
    assert "--mode=block" in args
    assert args[-1] == "cat"
    assert kwargs["stdin"] is not None

    inhibitor.release()
    assert process.stdin.closed is True
    assert process.waits
    assert inhibitor.active is False


def test_macos_inhibitor_uses_caffeinate_and_terminates_on_release():
    process = _FakeProcess()
    calls = []

    def fake_popen(args, **kwargs):
        calls.append(args)
        return process

    inhibitor = SystemSleepInhibitor(
        platform_name="darwin",
        popen=fake_popen,
        which=lambda name: f"/usr/bin/{name}",
    )

    assert inhibitor.acquire() is True
    assert calls[0][:4] == ["/usr/bin/caffeinate", "-i", "-m", "-s"]
    assert calls[0][4:6] == ["-w", str(__import__("os").getpid())]

    inhibitor.release()
    assert process.terminated is True
    assert inhibitor.active is False


def test_inhibitor_is_best_effort_when_unavailable():
    missing = SystemSleepInhibitor(
        platform_name="linux",
        popen=lambda *args, **kwargs: _FakeProcess(),
        which=lambda _name: None,
    )
    assert missing.acquire() is False
    assert missing.active is False

    unsupported = SystemSleepInhibitor(
        platform_name="plan9",
        popen=lambda *args, **kwargs: _FakeProcess(),
        which=lambda _name: "/bin/true",
    )
    assert unsupported.acquire() is False
    unsupported.release()
    assert unsupported.active is False


def test_window_keep_awake_follows_work_approvals_followers_and_setting(
        qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    fake = _FakeInhibitor()
    window.keep_awake._inhibitor = fake

    window.requests["r1"] = {"kind": "chat", "chat_id": "c1"}
    window.notify_work_changed()
    qtbot.waitUntil(lambda: fake.acquire_calls == 1, timeout=1000)
    assert window.keep_awake.held is True
    assert not window._keep_awake_indicator.isHidden()

    window.requests["r1"]["awaiting_approval"] = True
    window.notify_work_changed()
    qtbot.waitUntil(lambda: fake.release_calls == 1, timeout=1000)
    assert window.keep_awake.held is False
    assert window._keep_awake_indicator.isHidden()

    window.requests["r1"]["awaiting_approval"] = False
    window.notify_work_changed()
    qtbot.waitUntil(lambda: fake.acquire_calls == 2, timeout=1000)

    window.subagent_followers["follower-1"] = object()
    window.requests.clear()
    window.notify_work_changed()
    qtbot.wait(20)
    assert window.keep_awake.held is True
    assert fake.release_calls == 1

    window.subagent_followers.clear()
    window.notify_work_changed()
    qtbot.waitUntil(lambda: fake.release_calls == 2, timeout=1000)

    window.requests["r2"] = {"kind": "chat", "chat_id": "c2"}
    window.notify_work_changed()
    qtbot.waitUntil(lambda: fake.acquire_calls == 3, timeout=1000)
    window.settings_service.set(
        "keep_awake_while_running", False, save="none")
    assert window.keep_awake.held is False
    assert fake.release_calls == 3
    window.settings_service.set(
        "keep_awake_while_running", True, save="none")
    assert window.keep_awake.held is True
    assert fake.acquire_calls == 4

    window.requests.clear()
    window._quit_requested = True
    assert window.close() is True
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
    assert window.keep_awake.held is False

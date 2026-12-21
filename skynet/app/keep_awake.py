"""Coordinate sleep inhibition with runnable agent work."""

from __future__ import annotations

from collections.abc import Mapping

from skynet.platform.power import SystemSleepInhibitor


class KeepAwakeController:
    """Keep the system awake only while an agent can make progress."""

    SETTING_KEY = "keep_awake_while_running"

    def __init__(
        self,
        *,
        settings,
        requests,
        subagent_followers,
        extra_work=None,
        inhibitor=None,
    ):
        self.settings = settings
        self.requests = requests
        self.subagent_followers = subagent_followers
        self.extra_work = extra_work or (lambda: False)
        self._inhibitor = inhibitor if inhibitor is not None else SystemSleepInhibitor()
        self._held = False
        self._unavailable = False

    @property
    def held(self) -> bool:
        return self._held

    @property
    def enabled(self) -> bool:
        getter = getattr(self.settings, "get", None)
        if not callable(getter):
            return True
        return bool(getter(self.SETTING_KEY, True))

    def has_runnable_work(self) -> bool:
        if self.subagent_followers:
            return True
        if self.extra_work():
            return True
        for request in self.requests.values():
            if not self._waiting_for_user(request):
                return True
        return False

    @staticmethod
    def _waiting_for_user(request) -> bool:
        getter = getattr(request, "get", None)
        if not callable(getter):
            return False
        if getter("awaiting_approval"):
            return True
        forms = getter("forms")
        return isinstance(forms, Mapping) and bool(forms)

    def sync(self) -> None:
        desired = self.enabled and self.has_runnable_work()
        if desired:
            if self._held or self._unavailable:
                return
            if self._inhibitor.acquire():
                self._held = True
            else:
                self._unavailable = True
            return
        self._unavailable = False
        if self._held:
            self._inhibitor.release()
            self._held = False

    def release(self) -> None:
        self._unavailable = False
        if self._held:
            self._inhibitor.release()
            self._held = False

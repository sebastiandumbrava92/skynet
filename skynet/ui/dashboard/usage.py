"""Application-only usage statistics from saved conversations."""

import uuid

from PySide6.QtCore import QObject, QRunnable, Signal

from skynet.providers import aggregate_chat_usage, quota_adapter_for
from skynet.ui.shared.widgets.dialogs import UsageDialog


class _QuotaSignals(QObject):
    ready = Signal(object)
    failed = Signal(str)
    done = Signal()


class _QuotaJob(QRunnable):
    """Fetch account quota away from the GUI event loop."""

    def __init__(self, adapter, profile, proxy_url):
        super().__init__()
        self.adapter = adapter
        self.profile = dict(profile) if isinstance(profile, dict) else profile
        self.proxy_url = str(proxy_url or "")
        self.signals = _QuotaSignals()
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        if self._cancelled:
            self.signals.done.emit()
            return
        try:
            if self.proxy_url:
                result = self.adapter.fetch(self.profile, proxy_url=self.proxy_url)
            else:
                result = self.adapter.fetch(self.profile)
        except Exception as exc:  # noqa: BLE001 - boundary: quota lookup is optional
            if not self._cancelled:
                self.signals.failed.emit(str(exc))
        else:
            if not self._cancelled:
                self.signals.ready.emit(result)
        finally:
            self.signals.done.emit()


class UsageFeature:
    """Open the local usage surface; optionally fetches account quota."""

    def __init__(
        self,
        host=None,
        *,
        chats=None,
        settings=None,
        selected_profile=None,
        parent=None,
    ):
        self.host = host
        self.chats = chats if chats is not None else getattr(host, "chats", [])
        self.settings = settings if settings is not None else getattr(host, "settings", None)
        self.selected_profile = selected_profile
        self.parent = parent or host
        self._dialog = None
        self._quota_generation = 0
        self._quota_jobs = {}

    def _account_usage_enabled(self):
        settings = self.settings
        if not isinstance(settings, dict):
            return False
        return bool(settings.get("fetch_account_usage", False))

    def _active_profile(self):
        if callable(self.selected_profile):
            return self.selected_profile()
        host = self.host
        if host is None:
            return None
        getter = getattr(host, "active_profile", None)
        if callable(getter):
            return getter()
        return getattr(host, "current_profile", None)

    def _proxy_url(self):
        if not isinstance(self.settings, dict):
            return ""
        return str(self.settings.get("proxy_url", "") or "")

    def _fetch_account_quota(self):
        if not self._account_usage_enabled():
            return None
        profile = self._active_profile()
        adapter = quota_adapter_for(profile)
        if adapter is None:
            return None
        proxy_url = self._proxy_url()
        if proxy_url:
            return adapter.fetch(profile, proxy_url=proxy_url)
        return adapter.fetch(profile)

    def _pool(self):
        host = self.host or self.parent
        return getattr(host, "pool", None)

    def _show_usage_dialog(self, stats, account_quota, account_enabled):
        if self._dialog is not None:
            refresh = getattr(self._dialog, "refresh", None)
            if callable(refresh):
                refresh(
                    device_stats=stats,
                    activity=stats.get("activity"),
                    account_quota=account_quota,
                    account_enabled=account_enabled,
                )
                self._dialog.show()
                self._dialog.raise_()
                self._dialog.activateWindow()
                return
            self._dialog.close()
            self._dialog = None
        dialog = UsageDialog(
            self.parent,
            device_stats=stats,
            activity=stats.get("activity"),
            account_quota=account_quota,
            account_enabled=account_enabled,
        )
        self._dialog = dialog

        def forget(*_args):
            if self._dialog is dialog:
                self._dialog = None

        dialog.destroyed.connect(forget)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _start_quota_fetch(self, stats, account_enabled, profile, adapter, pool):
        self._quota_generation += 1
        generation = self._quota_generation
        job = _QuotaJob(adapter, profile, self._proxy_url())
        key = uuid.uuid4().hex
        self._quota_jobs[key] = job
        self._show_usage_dialog(stats, None, account_enabled)

        def apply(result):
            if generation != self._quota_generation:
                return
            if self._dialog is None:
                return
            try:
                refresh = getattr(self._dialog, "refresh", None)
                if callable(refresh):
                    refresh(
                        device_stats=stats,
                        activity=stats.get("activity"),
                        account_quota=result,
                        account_enabled=account_enabled,
                    )
            except RuntimeError:
                # The dialog was destroyed while the background fetch ran.
                return

        def failed(_message):
            apply(None)

        job.signals.ready.connect(apply)
        job.signals.failed.connect(failed)
        job.signals.done.connect(lambda: self._quota_jobs.pop(key, None))
        pool.start(job)

    def _open_usage(self):
        stats = aggregate_chat_usage(self.chats)
        account_enabled = self._account_usage_enabled()
        profile = self._active_profile() if account_enabled else None
        adapter = quota_adapter_for(profile) if account_enabled else None
        pool = self._pool()
        if account_enabled and adapter is not None:
            if pool is not None:
                self._start_quota_fetch(stats, account_enabled, profile, adapter, pool)
                return
            proxy_url = self._proxy_url()
            if proxy_url:
                account_quota = adapter.fetch(profile, proxy_url=proxy_url)
            else:
                account_quota = adapter.fetch(profile)
        else:
            account_quota = None
        self._show_usage_dialog(stats, account_quota, account_enabled)

    def open_usage(self, *args, **kwargs):
        """Public feature API for open usage."""
        return self._open_usage(*args, **kwargs)

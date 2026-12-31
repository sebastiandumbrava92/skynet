"""Application window: explicit composition of feature objects."""

import logging
import os
import time
from collections import deque
from copy import deepcopy
from typing import ClassVar

from PySide6.QtCore import QEvent, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QMenu,
    QSystemTrayIcon,
)

from skynet.app.feature_factories import (
    init_chat_features,
    init_core_features,
    init_product_feature,
    init_shell_and_theme,
)
from skynet.app.keep_awake import KeepAwakeController
from skynet.app.task_runner import TaskRunner, io_pool_threads
from skynet.chat.lifecycle import TurnRegistry, TurnStore
from skynet.chat.queue import QueueController
from skynet.chat.requests import GenerationController
from skynet.chat.session import ChatSessionRegistry
from skynet.domain.chat_data import chat_message_count
from skynet.platform.logging import set_secret_provider
from skynet.platform.tasks import shutdown as shutdown_threads
from skynet.settings.service import SettingsMapping, SettingsService
from skynet.storage.conversations import ConversationRepository
from skynet.storage.recents import RECENT_SEED_LIMIT, RecentChats
from skynet.storage.store import SkynetStore
from skynet.ui.notifications import NotificationService
from skynet.ui.ports.host_adapters import (
    HostGenerationSurface,
)
from skynet.ui.shared.live_views import LiveViewRegistry
from skynet.ui.shared.motion import MotionDirector, NullMotionDirector
from skynet.ui.shared.state_view import WindowStateAliases
from skynet.ui.shared.theme import brain_icon
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.widgets.components import Toast
from skynet.ui.shared.widgets.dialogs import confirm_action
from skynet.ui.shared.window_chrome import install_window_chrome

# Feature methods are called through their owning feature object. The window
# keeps only explicit delegating methods for names owned by more than one
# feature; there is no name-based attribute routing.

log = logging.getLogger(__name__)


class SkynetWindow(WindowStateAliases, QMainWindow):
    PAGES: ClassVar[list[tuple[str, str]]] = [
        ("Dashboard", "home"), ("Prompts", "notes"),
        ("History", "history"), ("Settings", "settings")]

    def __init__(self, store=None):
        super().__init__()
        self._init_data(store)
        self._init_settings_service()
        self._init_core_features()
        self._init_chat_features()
        self._init_product_feature()
        self._init_shell_and_theme()
        self._init_runtime()
        self._init_generation()
        self._init_ui()
        self._init_orchestration()
        from skynet.ui.shared.theme import presentation_style
        self.shell_feature.apply_presentation_layout(presentation_style())
        shadow = getattr(self.chat_page_feature, "composer_shadow", None)
        if shadow is not None and presentation_style() == "capsule":
            shadow.setEnabled(False)
        if os.environ.get("SKYNET_NATIVE_FRAME", "").strip().lower() in (
            "1", "true", "yes", "on",
        ):
            # Escape hatch for comparing the client-side chrome with the
            # compositor-drawn frame; see skynet/ui/shared/window_chrome.py.
            self.window_chrome = None
        else:
            self.window_chrome = install_window_chrome(self)

    def _init_data(self, store):
        self.setWindowTitle("Skynet")
        self.setWindowIcon(brain_icon(theme_color("accent"), 32))
        # Leave room for the 800px reading column, the turn navigator, and both
        # side rails (260px files, 340px subagents) at the default sidebar width,
        # while clamping to the primary display so smaller screens stay usable.
        width, height = 1864, 1000
        screen = QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            if available.width() > 0 and available.height() > 0:
                width = min(width, max(900, available.width() - 24))
                height = min(height, max(500, available.height() - 24))
        self.resize(width, height)
        # Muffin/Mutter refuses edge tiling when the half-monitor client rect
        # is smaller than the window minimum. 960x540 is the half of a
        # 1920x1080 display; keep some margin below both so dragging to a side
        # or to the top edge can always arm the tile/maximize preview.
        self.setMinimumSize(900, 500)
        self.store = store if store is not None else SkynetStore()
        self.data = self.store.load()
        self.storage = getattr(self.store, "storage", None)
        self.connections = self.data["connections"]
        set_secret_provider(
            lambda: [
                profile.get("api_key", "")
                for profile in self.connections
                if isinstance(profile, dict)
            ]
        )
        for profile in self.connections:
            profile["state"] = "Not checked"
        self.chats = self.data["chats"]
        self.conversations = ConversationRepository(self.chats)
        self.conversations.ensure_last_user_submission()
        self.session_chat_ids = set()
        self.settings = SettingsMapping(self.data["settings"])
        self.data["settings"] = self.settings
        self.recents = RecentChats.from_settings(self.settings)
        # Features capture these shared mappings during construction.
        self.requests = TurnStore()
        self.workers = {}
        self.turn_registry = TurnRegistry(self.requests)
        self._inbox_submission_workers = {}
        self._opencode_inbox_event_cache = {}
        self._opencode_compactions = {}
        self._message_queues = {}
        self.queue = QueueController(self._message_queues)
        self.session_registry = ChatSessionRegistry(
            chats=self.chats, requests=self.requests, queue=self.queue,
            conversations=self.conversations)
        self._drafts = {}
        self._context_drafts = {}
        self._event_expansion = {}
        self._activity_events = []
        self._prune_recents()
        if not self.settings.get("recents_seeded"):
            self._seed_recents()

    def _init_settings_service(self):
        # Create the settings writer before features so their injected defaults
        # bind to the real service. The callbacks resolve features lazily.
        self.settings_service = SettingsService(
            self.settings,
            save=lambda: self.product_feature.save(),
            schedule=lambda delay_ms=500: self.product_feature.schedule_save(delay_ms),
            parent=self,
        )
        self.settings.attach(self.settings_service)
        if str(os.environ.get("SKYNET_MOTION", "")).lower() == "off":
            self.motion = NullMotionDirector(parent=self)
        else:
            self.motion = MotionDirector(
                self, settings=self.settings,
                settings_service=self.settings_service)

    def _init_core_features(self):
        init_core_features(self)


    def _init_chat_features(self):
        init_chat_features(self)


    def _init_product_feature(self):
        init_product_feature(self)


    def _init_shell_and_theme(self):
        init_shell_and_theme(self)


    def _init_runtime(self):
        self.pending_project_root = self.settings.get("default_project_root", "")
        # These pools are dominated by blocked network and disk work rather
        # than Python CPU time, so do not inherit Qt's core-count default.
        thread_limit = io_pool_threads()
        self.pool = TaskRunner(self, max_threads=thread_limit)
        self.subagent_pool = TaskRunner(self, max_threads=thread_limit)
        # Short UI reads (history search, file snapshots, inspector fetches)
        # need a lane isolated from long-lived chat and subagent streams.
        self.read_pool = TaskRunner(
            self, max_threads=io_pool_threads(minimum=4, maximum=12))
        self._closing = False
        self._close_confirmed = False
        self._quit_requested = False
        self._product_ready = False
        self._read_jobs = {}
        self._diagnostics = deque(maxlen=250)
        self.subagent_follows = {}
        self.subagent_followers = {}
        self.keep_awake = KeepAwakeController(
            settings=self.settings,
            requests=self.requests,
            subagent_followers=self.subagent_followers,
            extra_work=lambda: bool(self._opencode_compactions),
        )
        self._keep_awake_sync_pending = False
        self.settings_service.changed.connect(self._keep_awake_setting_changed)
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.keep_awake.release)
        self._stream_rate_timer = None
        self._inbox_cancel_workers = {}
        self._written_files_model = None
        self._app_tray = None
        self._app_tray_menu = None
        self.quiet_model_errors = set()
        self.live_views = LiveViewRegistry()

    def _init_generation(self):
        self.generation = GenerationController(
            self.requests, self.workers, chats=self.chats, connections=self.connections,
            conversations=self.conversations, surface=HostGenerationSurface(self),
            request_text=self.chat_runtime_feature.request_text,
            finalize_subagents=self.chat_runtime_feature.finalize_subagents,
            finalize_execution_steps=self.chat_runtime_feature.finalize_execution_steps,
            estimate_context=self.workspace_feature.estimate_chat_context,
            save=self.product_feature.save,
            mark_recent_unread=self.recents_feature.mark_recent_unread,
            notify_completion=lambda request, outcome: self.product_feature.notify_completion(request, outcome),
            render_chat_list=self.product_feature.render_chat_list,
            render_dashboard=self.product_feature.render_dashboard_chats,
            refresh_queue=self.chat_page_feature.refresh_queue,
            dispatch_queued=self.chat_runtime_feature.dispatch_queued,
            defer=lambda callback: QTimer.singleShot(0, self, callback),
            turn_registry=self.turn_registry,
            compaction_finished=self.chat_runtime_feature.complete_compaction,
            compaction_failed=self.chat_runtime_feature.fail_compaction,
            work_changed=self.notify_work_changed,
        )
        self._dirty_stream_ids = set()
        self._stream_render_timer = QTimer(self)
        self._stream_render_timer.setInterval(40)
        self._stream_render_timer.timeout.connect(self.chat_runtime_feature.flush_stream_updates)

    def _close_orchestration_bridge(self):
        server = getattr(self, 'control_server', None)
        if server is not None:
            server.stop()
            self.control_server = None
        bridge = getattr(self, 'orchestration_bridge', None)
        if bridge is not None:
            bridge.close()

    def _init_orchestration(self):
        from skynet.chat.control_server import ControlServer
        from skynet.chat.orchestration import Stage
        from skynet.chat.orchestration_bridge import OrchestrationBridge
        from skynet.storage.paths import resolve_storage

        self.stage = Stage(
            chats=self.chats,
            conversations=self.conversations,
            requests=self.requests,
            queue=self.queue,
            submit_prompt=self._stage_submit_prompt,
            stop_chat=self._stage_stop_chat,
            open_chat=self._stage_open_chat,
            defaults=self._stage_defaults,
            on_chat_created=self._stage_chat_created,
            save=lambda: self.product_feature.save(),
            policy=lambda: self.settings.get("agent_tool_policy", {}),
            connections=self.connections,
            set_model=self._stage_set_model,
            set_project=self._stage_set_project,
            rename_chat=self._stage_rename_chat,
            delete_chat=self._stage_delete_chat,
            on_chat_updated=self._stage_chat_updated,
            compact_chat=self._stage_compact_chat,
            resolve_approval=self._stage_resolve_approval,
            resolve_form=self._stage_resolve_form,
        )
        self.orchestration_bridge = OrchestrationBridge(self.stage, self)
        storage = getattr(self.store, "storage", None)
        home = storage.home if storage is not None else resolve_storage().home
        self.control_server = ControlServer(self.orchestration_bridge, home)
        try:
            self.control_server.start()
        except Exception:
            log.exception("Could not start the Skynet Python control API")

    def _stage_set_model(self, chat_id, connection_id, model):
        return bool(self.chat_runtime_feature.set_chat_model(
            chat_id, connection_id, model))

    def _stage_set_project(self, chat_id, project_root):
        return bool(self.chat_runtime_feature.set_chat_project(
            chat_id, project_root))

    def _stage_rename_chat(self, chat_id, title):
        return bool(self.history_feature.rename_chat(chat_id, title))

    def _stage_delete_chat(self, chat_id):
        if self.conversations.find(chat_id) is None:
            return False
        self.history_feature.delete_chats([chat_id], confirm_single=False)
        return self.conversations.find(chat_id) is None

    def _stage_chat_updated(self, _chat_id):
        self.recents_feature.render_sidebar_recent()
        self.product_feature.render_chat_list()
        self.product_feature.render_dashboard_chats()
        self.product_feature.update_chat_status()

    def _stage_compact_chat(self, chat_id):
        return bool(self.chat_runtime_feature.compact_chat_for_chat(chat_id))

    def _stage_resolve_approval(self, chat_id, call_id, allowed, always):
        request_id, request = self.chat_runtime_feature.request_for_chat(chat_id)
        if not request_id or request is None:
            return False
        if always:
            self.chat_runtime_feature.always_allow_inline(request_id, call_id)
        else:
            self.chat_runtime_feature.resolve_inline_approval(
                request_id, call_id, bool(allowed))
        return True

    def _stage_resolve_form(self, chat_id, form_id, answer, dismiss):
        request_id, request = self.chat_runtime_feature.request_for_chat(chat_id)
        if not request_id or request is None:
            return False
        if dismiss:
            return bool(self.product_feature.dismiss_form(request_id, form_id))
        return bool(self.product_feature.submit_form(request_id, form_id, answer))

    def _stage_submit_prompt(self, chat_id, text, files, origin, delivery):
        return self.chat_runtime_feature.send_prompt_for_chat(
            chat_id, text, attachments=files, origin=origin,
            delivery=delivery)

    def _stage_stop_chat(self, chat_id):
        return self.chat_runtime_feature.stop_chat(chat_id)

    def _stage_open_chat(self, chat_id):
        return self.chat_page_feature.open_recent_chat(chat_id)

    def _stage_chat_created(self, chat):
        chat_id = chat.get("id") if isinstance(chat, dict) else None
        if not chat_id:
            return
        self.session_chat_ids.add(chat_id)
        self.recents.mark_active(chat_id)
        self.recents_feature.render_sidebar_recent()
        self.product_feature.render_chat_list()
        self.product_feature.render_dashboard_chats()

    def _stage_defaults(self, origin):
        parent_id = origin.get("chat_id") if isinstance(origin, dict) else None
        parent = next(
            (chat for chat in self.chats
             if isinstance(chat, dict) and chat.get("id") == parent_id),
            None)
        if parent is not None:
            connection_id = str(parent.get("connection_id") or "")
            model = str(parent.get("model") or "")
            profile = next(
                (item for item in self.connections
                 if isinstance(item, dict)
                 and item.get("id") == connection_id), None)
            if connection_id and profile is not None and not model:
                model = str(profile.get("selected_model")
                            or profile.get("default_model") or "")
            project_root = str(
                parent.get("project_root")
                or self.settings.get("default_project_root", "") or "")
            if connection_id and profile is not None:
                return {
                    "connection_id": connection_id,
                    "connection_name": str(profile.get("name") or parent.get(
                        "connection_name") or ""),
                    "model": model,
                    "project_root": project_root,
                }
        profile = self.workspace_feature.selected_profile() or {}
        connection_id = str(profile.get("id") or "")
        combo = getattr(self.shell_feature, "model_combo", None)
        try:
            model = combo.currentText().strip() if combo is not None else ""
        except RuntimeError:
            model = ""
        if not model:
            model = str(profile.get("selected_model")
                        or profile.get("default_model") or "")
        return {
            "connection_id": connection_id,
            "connection_name": str(profile.get("name") or ""),
            "model": model,
            "project_root": str(
                (parent or {}).get("project_root")
                or self.settings.get("default_project_root", "") or ""),
        }

    def _init_ui(self):
        self.active_chat_id = None
        self.selected_connection_id = self.data.get("selected_connection_id", "")
        self.mirror_controller = None
        self.shell_feature.build_shell()
        self.shell_feature.build_pages()
        from skynet.ui.chat.mirror import MirrorController
        self.mirror_controller = MirrorController(self)
        self.mirror_controller.refresh_glyph()
        self.settings_feature.apply_send_key()
        self.toast = Toast(self)
        self.notifier = NotificationService(self)
        # Draft edits share the settings debounce so one timer coalesces every
        # non-urgent save before the canonical snapshot is submitted.
        self.chat_page_feature.composer.textChanged.connect(
            lambda: self.product_feature.schedule_save(600))
        self._recovery_save_timer = QTimer(self)
        self._recovery_save_timer.setInterval(5000)
        self._recovery_save_timer.timeout.connect(lambda: self.product_feature.save() if self.requests else None)
        self._recovery_save_timer.start()
        self.workspace_feature.refresh_connection_choices(save=False)
        self.product_feature.render_dashboard_chats()
        self.product_feature.restore_product_state()
        self.chat_page_feature.apply_chat_surface_settings()
        self.statusBar().showMessage(self.store.load_warning or "Ready")
        self._keep_awake_indicator = QLabel("Keeping computer awake")
        self._keep_awake_indicator.setToolTip(
            "Skynet is keeping this computer awake while agents have active work. "
            "The screen may still lock or turn off, and the battery drains faster.")
        self._keep_awake_indicator.setVisible(False)
        self.statusBar().addPermanentWidget(self._keep_awake_indicator)
        self.shell_feature.update_window_title()
        for profile in self.connections:
            if profile.get("location") == "local":
                self.connections_feature.test_connection(profile["id"], quiet=True)


    def notify_work_changed(self):
        """Schedule a keep-awake sync after the current event-loop turn."""
        bridge = getattr(self, "orchestration_bridge", None)
        if bridge is not None:
            bridge.notify_change()
        if self._closing or self._keep_awake_sync_pending:
            return
        self._keep_awake_sync_pending = True
        QTimer.singleShot(0, self, self._sync_keep_awake)

    def _keep_awake_setting_changed(self, _domain, key):
        if key != KeepAwakeController.SETTING_KEY or self._closing:
            return
        was_held = self.keep_awake.held
        self.keep_awake.sync()
        self._update_keep_awake_indicator()
        if self.keep_awake.held and not was_held:
            self.statusBar().showMessage(
                "Keeping computer awake while agents run.", 5000)

    def _sync_keep_awake(self):
        self._keep_awake_sync_pending = False
        if self._closing:
            return
        was_held = self.keep_awake.held
        self.keep_awake.sync()
        self._update_keep_awake_indicator()
        if self.keep_awake.held and not was_held:
            self.statusBar().showMessage(
                "Keeping computer awake while agents run.", 5000)

    def _update_keep_awake_indicator(self):
        held = bool(self.keep_awake.held)
        indicator = getattr(self, "_keep_awake_indicator", None)
        if indicator is not None:
            indicator.setVisible(held)
        if self._app_tray is not None:
            self._app_tray.setToolTip(
                "Skynet — keeping computer awake" if held else "Skynet")

    def _prune_recents(self):
        existing = {
            chat['id'] for chat in self.chats
            if not chat.get('archived')
        }
        self.recents.prune(existing)
        self.settings.update(self.recents.to_settings())

    def _seed_recents(self):
        """Give existing users a useful list on the first launch after upgrade."""
        candidates = [
            chat for chat in self.chats
            if not chat.get('archived')
            and not (not chat_message_count(chat)
                     and str(chat.get('title') or '') == 'New chat')
        ]

        def activity(chat):
            value = chat.get('last_user_submission') or chat.get('updated') or 0
            try:
                return float(value)
            except (TypeError, ValueError, OverflowError):
                return 0.0

        ordered = sorted(candidates, key=activity, reverse=True)[:RECENT_SEED_LIMIT]
        self.recents.seed([chat['id'] for chat in ordered])
        self.settings['recents_seeded'] = True
        self.settings.update(self.recents.to_settings())

    def _cancel_background_jobs(self):
        for worker in list(getattr(self, '_inbox_submission_workers', {}).values()):
            worker.cancel()
            for signal in (worker.signals.inbox_admitted, worker.signals.failed):
                try:
                    signal.disconnect()
                except (RuntimeError, TypeError):
                    pass
        getattr(self, '_inbox_submission_workers', {}).clear()
        for worker in list(getattr(self, '_inbox_cancel_workers', {}).values()):
            cancel = getattr(worker, 'cancel', None)
            if callable(cancel):
                cancel()
            for signal in (worker.signals.inbox_event, worker.signals.failed):
                try:
                    signal.disconnect()
                except (RuntimeError, TypeError):
                    pass
        getattr(self, '_inbox_cancel_workers', {}).clear()
        for job in list(self._read_jobs.values()):
            job.cancel()
            for signal in (job.signals.ready, job.signals.failed, job.signals.done):
                try:
                    signal.disconnect()
                except (RuntimeError, TypeError):
                    pass
        self._read_jobs.clear()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        toast = getattr(self, "toast", None)
        if toast is not None and toast.isVisible():
            toast._reposition()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            shell = getattr(self, "shell_feature", None)
            sync_fullscreen = getattr(shell, "sync_fullscreen_state", None)
            if callable(sync_fullscreen):
                sync_fullscreen()
        if (event.type() == QEvent.Type.WindowStateChange
                and self.isMinimized()):
            page = getattr(self, "chat_page_feature", None)
            release = getattr(page, "release_on_minimize", None)
            if callable(release):
                # Let the minimize transition finish before dropping widgets.
                QTimer.singleShot(0, release)


    def eventFilter(self, watched, event):
        page = getattr(self, "chat_page_feature", None)
        area = getattr(page, "chat_area", None)
        if area is not None and watched is area and event.type() == QEvent.Type.Resize:
            sync_lane = getattr(page, "sync_chat_side_lane", None)
            if callable(sync_lane):
                sync_lane()
            runtime = getattr(self, "chat_runtime_feature", None)
            overlay = getattr(page, "subagent_overlay", None)
            if overlay is not None and overlay.isVisible():
                resize_overlay = getattr(
                    runtime, "_resize_subagent_overlay", None)
                if callable(resize_overlay):
                    resize_overlay()
                else:
                    overlay.reposition()
            files_panel = getattr(page, "written_files_panel", None)
            if files_panel is not None and files_panel.isVisible():
                resize_panel = getattr(runtime, "_resize_written_files_panel", None)
                if callable(resize_panel):
                    resize_panel()
                else:
                    files_panel.reposition()
            minimap = getattr(page, "turn_minimap", None)
            if minimap is not None:
                minimap.schedule_reposition()
                refresh = getattr(
                    page, "_update_turn_minimap_viewport", None)
                if callable(refresh):
                    refresh()
        scroll = getattr(page, "chat_scroll", None)
        if scroll is not None and watched in (scroll, scroll.viewport(), scroll.verticalScrollBar()):
            if (watched is scroll.viewport() and event.type() == QEvent.Type.Resize
                    and self.shell_feature.current_page == 'Chat'):
                self.chat_page_feature.chat_viewport_resized()
            if event.type() == QEvent.Type.Wheel:
                self.chat_page_feature.clear_turn_focus()
                if (event.angleDelta().y() > 0 or event.pixelDelta().y() > 0):
                    self.chat_page_feature.pause_chat_follow()
            elif event.type() == QEvent.Type.KeyPress:
                self.chat_page_feature.clear_turn_focus()
        return super().eventFilter(watched, event)

    def _apply_startup_visibility(self):
        if self.settings.get("start_minimized", False):
            self.showMinimized()
        elif self.settings.get("window_maximized", False):
            self.showMaximized()

    def _ensure_app_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return False
        if self._app_tray is None:
            tray = QSystemTrayIcon(self.windowIcon(), self)
            tray.setToolTip(
                "Skynet — keeping computer awake"
                if self.keep_awake.held else "Skynet")
            menu = QMenu(self)
            menu.addAction("Show Skynet", self._show_from_tray)
            menu.addAction("Quit Skynet", self._quit_from_tray)
            tray.setContextMenu(menu)
            tray.activated.connect(self._tray_activated)
            tray.show()
            self._app_tray = tray
            self._app_tray_menu = menu
        else:
            self._app_tray.show()
        return True

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self._show_from_tray()

    def _show_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _confirm_close_while_running(self):
        """Ask before quitting while model turns are still executing."""
        running = len(self.requests)
        if not running or self._close_confirmed:
            return True
        response = "An agent is still running." if running == 1 else (
            f"{running} agents are still running.")
        self.raise_()
        self.activateWindow()
        confirmed = confirm_action(
            self,
            "Close while running?",
            f"{response} Closing Skynet now will stop the current work.",
            confirm_text="Close anyway",
            cancel_text="Keep running",
            tone="warning",
            icon_name="alert",
            default_confirm=False,
        )
        if not confirmed:
            # A quit requested from the tray must return to its normal
            # close-to-tray behavior instead of quitting on the next close.
            self._quit_requested = False
            return False
        self._close_confirmed = True
        return True

    def _quit_from_tray(self):
        self._quit_requested = True
        if self.close():
            if self._app_tray is not None:
                self._app_tray.hide()
            QApplication.quit()
        elif self._app_tray is not None:
            # The close was cancelled or deferred; keep the tray reachable.
            self._app_tray.show()

    def _task_pools(self):
        pools = [self.pool]
        for extra_pool in (getattr(self, 'subagent_pool', None),
                           getattr(self, 'read_pool', None)):
            if extra_pool is not None:
                pools.append(extra_pool)
        return pools

    def closeEvent(self, event):
        settings_feature = getattr(self, "settings_feature", None)
        cancel_speech_test = getattr(
            settings_feature, "cancel_speech_microphone_test", None)
        if callable(cancel_speech_test):
            cancel_speech_test()
        if (not self._quit_requested
                and self.settings.get("close_to_tray", False)
                and self._ensure_app_tray()):
            event.ignore()
            self.hide()
            return
        if not self._confirm_close_while_running():
            event.ignore()
            return
        if not self._closing:
            self._closing = True
            self._close_started = time.monotonic()
            controller = getattr(self, "mirror_controller", None)
            if controller is not None:
                controller.close_all()
            geometry = self.normalGeometry() if self.isMaximized() else self.geometry()
            self.settings["window_geometry"] = [
                geometry.x(), geometry.y(), geometry.width(), geometry.height()]
            self.settings["window_maximized"] = self.isMaximized()
            try:
                self.chat_page_feature.stop_speech()
            except Exception:  # noqa: BLE001,S110 - release mic before shutdown
                pass
            for worker in list(self.workers.values()):
                worker.cancel()
            for worker in list(getattr(self, 'subagent_followers', {}).values()):
                worker.cancel()
            self._close_orchestration_bridge()
            self._cancel_background_jobs()
            settings_feature = getattr(self, "settings_feature", None)
            maintenance_active = getattr(
                settings_feature, "history_maintenance_active", None)
            if callable(maintenance_active) and maintenance_active():
                cancel_maintenance = getattr(
                    settings_feature, "cancel_history_maintenance", None)
                if callable(cancel_maintenance):
                    cancel_maintenance()
            close_notifications = getattr(self, "notifier", None)
            if close_notifications is not None:
                close_notifications.close_all()
        settings_feature = getattr(self, "settings_feature", None)
        maintenance_active = getattr(
            settings_feature, "history_maintenance_active", None)
        if callable(maintenance_active) and maintenance_active():
            # Never save or close the store while maintenance still owns it.
            self.setEnabled(False)
            self.statusBar().showMessage("Stopping history maintenance…")
            event.ignore()
            QTimer.singleShot(100, self.close)
            return
        pools = self._task_pools()
        if any(pool.active_threads() for pool in pools):
            # Reads, inbox submissions, and background subagent followers are
            # best-effort. Give them a short window to finish, then detach the
            # pools so closing the window cannot destroy running QRunnables.
            started = getattr(self, '_close_started', None)
            if started is None:
                started = time.monotonic()
            if time.monotonic() - started < 2.0:
                event.ignore()
                self.setEnabled(False)
                self.statusBar().showMessage("Stopping requests before closing…")
                QTimer.singleShot(100, self.close)
                return
            for pool in pools:
                if pool.active_threads():
                    pool.clear()
                    pool.wait(500)
        shutdown_threads(1.0)
        for request_id in list(self.requests):
            worker = self.workers.get(request_id)
            if worker and worker.turn_messages:
                self.requests[request_id]["protocol_messages"] = deepcopy(worker.turn_messages)
            self.product_feature.on_chat_stopped(request_id)
        # Flush the newest snapshot (including final request states) with a
        # bounded wait before the window and process go away.
        try:
            self.product_feature.save()
        except Exception as exc:  # noqa: BLE001 - keep the window open if snapshot creation fails
            self.statusBar().showMessage(f"Could not save changes: {exc}")
            saved = False
        else:
            saved = self.workspace_feature.shutdown_saves()
        if not saved:
            self._closing = False
            self._close_confirmed = False
            self.setEnabled(True)
            event.ignore()
            if self._app_tray is not None:
                self._app_tray.show()
            self.notify_work_changed()
            return
        self.keep_awake.release()
        self._update_keep_awake_indicator()
        event.accept()

    def record_diagnostic(self, *args, **kwargs):
        """Forward diagnostics to the product feature."""
        return self.product_feature.record_diagnostic(*args, **kwargs)


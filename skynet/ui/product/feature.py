"""Minimal workspaces, session sync, inspection, and desktop integration."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QMenu,
)

from skynet.domain.contracts import FormSurface, SessionRuntime
from skynet.domain.injection import pick
from skynet.platform.redaction import redact
from skynet.providers import OpenCodeClient, ProductSessionMixin, import_session
from skynet.settings import is_opencode_agent_provider
from skynet.ui.inspector.feature import InspectorFeature
from skynet.ui.ports.host_adapters import (
    HostFormSurface,
    HostPageActions,
    HostSessionRuntime,
)
from skynet.ui.product.diagnostics import ProductDiagnosticsMixin
from skynet.ui.product.forms import ProductFormMixin
from skynet.ui.product.models import ProductModelMixin
from skynet.ui.product.notifications import ProductNotificationMixin
from skynet.ui.product.reads import ProductReadMixin
from skynet.ui.product.state import ProductStateMixin
from skynet.ui.product.surface_state import ProductState


class ProductFeature(
    ProductReadMixin, ProductModelMixin, ProductFormMixin,
    ProductNotificationMixin, ProductSessionMixin, ProductStateMixin,
    ProductDiagnosticsMixin,
):
    """Explicit product feature; the window is the host."""

    def __init__(
        self, host: ProductState | None = None, *, parent=None, actions=None,
        inspector_factory=None, file_viewer_factory=None,
        settings=None,
        settings_service=None,
        connections=None,
        chats=None,
        conversations=None,
        requests=None,
        workers=None,
        queue=None,
        recents=None,
        drafts=None,
        context_drafts=None,
        request_for_chat=None,
        active_chat=None,
        selected_profile=None,
        current_project_root=None,
        show_toast=None,
        show_status=None,
        persist_snapshot=None,
        selected_connection_id=None,
        default_chat_model=None,
        remember_project_root=None,
        load_chat=None,
        closing=None,
        form_surface: FormSurface | None = None,
        render_chat=None,
        refresh_response_activity=None,
        refresh_dashboard=None,
        refresh_history=None,
        session_runtime: SessionRuntime | None = None,
        session_client_factory=None,
        start_worker=None,
        record_activity=None,
        work_changed=None,
    ):
        self.parent = parent or host
        self.inspector_factory = inspector_factory
        self.file_viewer_factory = file_viewer_factory
        self.host = host
        self.actions = actions or HostPageActions(host)
        self._bind_collaborators(
            host,
            settings=settings,
            settings_service=settings_service,
            connections=connections,
            chats=chats,
            conversations=conversations,
            requests=requests,
            workers=workers,
            queue=queue,
            recents=recents,
            drafts=drafts,
            context_drafts=context_drafts,
            request_for_chat=request_for_chat,
            active_chat=active_chat,
            selected_profile=selected_profile,
            current_project_root=current_project_root,
            show_toast=show_toast,
            show_status=show_status,
            persist_snapshot=persist_snapshot,
            selected_connection_id=selected_connection_id,
            default_chat_model=default_chat_model,
            remember_project_root=remember_project_root,
            load_chat=load_chat,
            closing=closing,
            form_surface=form_surface,
            render_chat=render_chat,
            refresh_response_activity=refresh_response_activity,
            refresh_dashboard=refresh_dashboard,
            refresh_history=refresh_history,
            session_runtime=session_runtime,
            session_client_factory=session_client_factory,
            start_worker=start_worker,
            record_activity=record_activity,
            work_changed=work_changed,
        )
        self._make_children(host)

    def _bind_collaborators(self, host, settings, settings_service, connections,
                            chats, conversations, requests, workers, queue,
                            recents, drafts, context_drafts, request_for_chat,
                            active_chat, selected_profile, current_project_root,
                            show_toast, show_status, persist_snapshot,
                            selected_connection_id, default_chat_model,
                            remember_project_root, load_chat, closing,
                            form_surface, render_chat,
                            refresh_response_activity, refresh_dashboard,
                            refresh_history, session_runtime,
                            session_client_factory, start_worker,
                            record_activity, work_changed):
        self.settings = pick(settings, host, "settings", {})
        self.settings_service = pick(settings_service, host, "settings_service", None)
        self.connections = pick(connections, host, "connections", [])
        self.chats = pick(chats, host, "chats", [])
        self.conversations = pick(conversations, host, "conversations", None)
        self.requests = pick(requests, host, "requests", {})
        self.workers = pick(workers, host, "workers", {})
        self.queue = pick(queue, host, "queue", None)
        self.recents = pick(recents, host, "recents", None)
        self.drafts = pick(drafts, host, "drafts", {})
        self.context_drafts = pick(context_drafts, host, "context_drafts", {})
        self.request_for_chat = request_for_chat if request_for_chat is not None else (
            lambda chat_id: host.workspace_feature.request_for_chat(chat_id))
        self.active_chat = active_chat if active_chat is not None else (
            lambda: host.workspace_feature.active_chat())
        self.selected_profile = selected_profile if selected_profile is not None else (
            lambda: host.workspace_feature.selected_profile())
        self.current_project_root = current_project_root if current_project_root is not None else (
            lambda: host.workspace_feature.current_project_root())
        self.show_toast = show_toast if show_toast is not None else (
            lambda *args, **kwargs: host.shell_feature.show_toast(*args, **kwargs))
        self.show_status = show_status if show_status is not None else (
            lambda text, timeout=0: host.statusBar().showMessage(text, timeout))
        self.persist_snapshot = persist_snapshot if persist_snapshot is not None else (
            lambda: host.workspace_feature.save())
        self.selected_connection_id = selected_connection_id if selected_connection_id is not None else (
            lambda: getattr(host, "selected_connection_id", ""))
        self.default_chat_model = default_chat_model if default_chat_model is not None else (
            lambda: self.actions.default_chat_model())
        self.remember_project_root = remember_project_root if remember_project_root is not None else (
            lambda root: self.actions.remember_project_root(root))
        self.load_chat = load_chat if load_chat is not None else (
            lambda chat_id: self.actions.load_chat(chat_id))
        self.closing = closing if closing is not None else (
            lambda: host.closing)
        self.form_surface = form_surface if form_surface is not None else HostFormSurface(host)
        self.render_chat = render_chat if render_chat is not None else (
            lambda: self.actions.render_chat())
        self.refresh_response_activity = refresh_response_activity if refresh_response_activity is not None else (
            lambda request: self.actions.refresh_response_activity(request))
        self.refresh_dashboard = refresh_dashboard or self.render_dashboard_chats
        self.refresh_history = refresh_history or self.render_chat_list
        self.session_runtime = session_runtime if session_runtime is not None else HostSessionRuntime(host)
        self.session_client_factory = session_client_factory if session_client_factory is not None else OpenCodeClient
        self.start_worker = start_worker if start_worker is not None else (
            lambda worker: host.pool.start(worker))
        self.record_activity = record_activity if record_activity is not None else (
            lambda *args: host.dashboard_feature.record_activity(*args))
        self.work_changed = work_changed or (lambda: None)

    def _make_children(self, host):
        self.file_viewer = (
            self.file_viewer_factory(self)
            if self.file_viewer_factory is not None else None)
        self.inspector = self.inspector_factory(self) if self.inspector_factory else InspectorFeature(
            host, chats=self.chats, connections=self.connections, settings=self.settings,
            active_chat_id=lambda: getattr(host, "active_chat_id", ""),
            chat_context=self.actions.chat_context,
            request_for_chat=self.request_for_chat, selected_profile=self.selected_profile,
            current_project_root=self.current_project_root, redact=self.redact,
            save=self.save, schedule_save=self.schedule_save, run_read=self.run_read,
            open_file_viewer=self.open_file_viewer)

    def _system_prompt_context_menu(self, position):
        host = self.host
        item = host.agent_feature.system_prompt_list.itemAt(position)
        if item is None:
            return None
        prompt_id = item.data(Qt.ItemDataRole.UserRole)
        prompt = next((p for p in self.settings.get('system_prompts', []) if p['id'] == prompt_id), None)
        if prompt is None:
            return None
        menu = QMenu(self.parent)
        def edit():
            self.actions.render_system_prompt_manager(prompt_id)
            host.agent_feature.system_prompt_content.setFocus()
        def duplicate():
            self.actions.duplicate_system_prompt(prompt_id)
        self._context_action(menu, 'Edit prompt', edit)
        self._context_action(menu, 'Copy prompt text', lambda: self.actions.copy_text(prompt.get('content', '')))
        self._context_action(menu, 'Duplicate prompt', duplicate)
        return menu

    def _state_file_context_menu(self, position):
        host = self.host
        item = host.agent_feature.agent_state_list.itemAt(position)
        if item is None:
            return None
        filename = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self.parent)
        enabled = item.checkState() == Qt.CheckState.Checked
        self._context_action(menu, 'Disable for local chats' if enabled else 'Enable for local chats',
                             lambda: item.setCheckState(Qt.CheckState.Unchecked if enabled else Qt.CheckState.Checked))
        self._context_action(menu, 'Copy file name', lambda: self.actions.copy_text(filename))
        self._context_action(menu, 'Copy file contents',
                             lambda: self.actions.copy_text(self.settings.get('agent_state_files', {}).get(filename, '')))
        return menu

    def _install_context_menu(self, widget, factory):
        """Wire a context-menu factory to a widget or a scroll-area viewport.

        QAbstractScrollArea forwards context-menu events from its viewport to
        the scroll area itself, so installing the policy on the viewport alone
        never emits ``customContextMenuRequested``. Resolve a viewport back to
        its owning scroll area before installing the handler.
        """
        target = widget
        parent = widget.parentWidget()
        if (isinstance(parent, QAbstractScrollArea)
                and widget is parent.viewport()):
            target = parent
        target.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        def show(position):
            menu = factory(position)
            if menu is not None:
                menu.exec(widget.mapToGlobal(position))
                menu.deleteLater()

        target.customContextMenuRequested.connect(show)

    def _context_action(self, menu, text, callback, enabled=True):
        action = menu.addAction(text)
        action.setEnabled(enabled)
        action.triggered.connect(lambda checked=False: callback())
        return action

    def _conversation_menu(self, chat_id, source='', selected_ids=None):
        chat = next((c for c in self.chats if c['id'] == chat_id), None)
        if chat is None:
            return None
        menu = QMenu(self.parent)
        add = lambda text, callback, enabled=True: self._context_action(menu, text, callback, enabled)
        add('Open conversation', lambda: self.actions.load_chat(chat_id))
        add('Open action graph',
            lambda: self.actions.open_inspector_for_chat(chat_id, 'Graph'))
        if source == 'recents':
            pinned = bool(self.recents and self.recents.is_pinned(chat_id))
            add('Unpin from Recents' if pinned else 'Pin to Recents',
                lambda: self.actions.set_recent_pinned(chat_id, not pinned))
        add('Rename conversation', lambda: self.actions.rename_chat(chat_id))
        menu.addSeparator()
        add('Export conversation…', lambda: self.actions.export_chat(chat_id))
        add('Copy as Markdown', lambda: self.actions.copy_chat_markdown(chat_id))
        add('Copy title', lambda: self.actions.copy_text(chat.get('title', 'Chat')))
        menu.addSeparator()
        add('Remove from favorites' if chat.get('favorite') else 'Add to favorites',
            lambda: self._toggle_chat_favorite(chat_id))
        if source == 'recents':
            add('Hide from Recents', lambda: self.actions.remove_recent_chat(chat_id), not pinned)
        if source == 'dashboard':
            add('Dismiss from dashboard',
                lambda: self.actions.dismiss_dashboard_chat(chat_id))
        ids = list(selected_ids or [chat_id])
        running = any(self.request_for_chat(cid)[0] for cid in ids)
        menu.addSeparator()
        add(f'Delete {len(ids)} selected chats' if len(ids) > 1 else 'Delete conversation',
            lambda: self.actions.delete_chats(ids), not running)
        return menu

    def _toggle_chat_favorite(self, chat_id):
        chat = self.conversations.find(chat_id)
        if chat:
            self.conversations.update(chat_id, favorite=not chat.get('favorite', False))
            self._save_data()
            self._render_chat_list()
            self._render_dashboard_chats()

    def _conversation_list_menu(self, widget, position, source=''):
        item = widget.itemAt(position)
        if item is None:
            return None
        chat_id = item.data(Qt.ItemDataRole.UserRole)
        selected = widget.selectedItems()
        ids = [value.data(Qt.ItemDataRole.UserRole) for value in selected] if item in selected else [chat_id]
        return self._conversation_menu(chat_id, source, ids)


    def _connection_context_menu(self, profile_id):
        profile = next((p for p in self.connections if p['id'] == profile_id), None)
        if profile is None:
            return None
        menu = QMenu(self.parent)
        add = lambda text, callback: self._context_action(menu, text, callback)
        add('Select connection', lambda: self.actions.select_settings_connection(profile_id))
        add('Refresh models / test connection', lambda: self.actions.test_connection(profile_id))
        add('Edit connection…', lambda: self.actions.edit_connection(profile))
        add('Copy connection name', lambda: self.actions.copy_text(profile['name']))
        menu.addSeparator()
        add('Remove connection…', lambda: self.actions.remove_connection(profile_id))
        return menu

    def _model_context_menu(self, profile_id, model):
        profile = next((p for p in self.connections if p['id'] == profile_id), None)
        if profile is None:
            return None
        menu = QMenu(self.parent)
        add = lambda text, callback: self._context_action(menu, text, callback)
        add('Use model', lambda: self.actions.select_model(profile_id, model))
        add('Set as default for new chats', lambda: self.actions.set_default_chat_model(profile_id, model))
        add('Configure model…', lambda: self.actions.configure_model(profile, model))
        add('Copy model name', lambda: self.actions.copy_text(model))
        if profile.get('provider') == 'Ollama':
            add('Refresh model details', lambda: self.actions.detect_model_system(profile, model))
        return menu

    def _attachment_context_menu(self, file, chat_id):
        menu = QMenu(self.parent)
        self._context_action(menu, 'Preview attachment', lambda: self.actions.view_attached_files([file]))
        self._context_action(menu, 'Copy file path', lambda: self.actions.copy_text(file['path']))
        self._context_action(menu, 'Copy file contents', lambda: self.actions.copy_text(file.get('content', '')))
        menu.addSeparator()
        def remove():
            self.context_drafts[chat_id] = [value for value in self.context_drafts.get(chat_id, [])
                                            if value['path'] != file['path']]
            self._save_data()
            self._update_chat_status()
        self._context_action(menu, 'Remove attachment', remove)
        return menu


    def _redact(self, value):
        return redact(value, [p.get('api_key', '') for p in self.connections])

    def _import_session(self, profile, session, projected, activate=True,
                        follow=True, projection=None):
        return import_session(
            self.conversations, self.host.active_chat_id, self.actions,
            profile, session, projected, activate=activate, follow=follow,
            projection=projection)


    def _history_facets_active(self):
        host = self.host
        return any(getattr(host.history_feature, name).currentData() for name in
                   ('history_project', 'history_model', 'history_source') if hasattr(host.history_feature, name))

    def _history_scope_matches(self, chat):
        host = self.host
        if not chat:
            return False
        for name, key in (('history_project', 'project_root'), ('history_model', 'model')):
            combo = getattr(host.history_feature, name, None)
            selected = combo.currentData() if combo is not None else ''
            if selected and chat.get(key) != selected:
                models = chat.get('message_models')
                if (key != 'model' or not isinstance(models, list)
                        or selected not in models):
                    return False
        source = host.history_feature.history_source.currentData() if hasattr(host.history_feature, 'history_source') else ''
        if source:
            actual = 'opencode' if chat.get('opencode_session_id') else 'local'
            if source != actual:
                return False
        return True

    def _refresh_history_facets(self):
        host = self.host
        for name, key, caption in (('history_project', 'project_root', 'All projects'),
                                   ('history_model', 'model', 'All models')):
            combo = getattr(host.history_feature, name, None)
            if combo is None:
                continue
            selected = combo.currentData()
            visible_chats = [
                chat for chat in self.chats
                if not chat.get("archived")
            ]
            values = {
                chat.get(key, '') for chat in visible_chats if chat.get(key)
            }
            if key == 'model':
                # message_models is maintained without opening transcripts.
                for chat in visible_chats:
                    models = chat.get('message_models')
                    if isinstance(models, list):
                        values.update(
                            model for model in models
                            if isinstance(model, str) and model)
            values = sorted(values)
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(caption, '')
            for value in values:
                combo.addItem(Path(value).name if key == 'project_root' else value, value)
                combo.setItemData(combo.count() - 1, value, Qt.ItemDataRole.ToolTipRole)
            combo.setCurrentIndex(max(0, combo.findData(selected)))
            combo.blockSignals(False)

    def _render_chat_list(self, force=False):
        host = self.host
        if force or host.shell_feature.current_page == 'History':
            self._refresh_history_facets()
        host.history_feature.render_chat_list(force=force)
        self.actions.refresh_project_choices(self.current_project_root())

    def _history_metadata(self, chat):
        host = self.host
        compact, full = host.history_feature.history_metadata(chat)
        source = 'OpenCode' if chat.get('opencode_session_id') else 'Local'
        return compact + ' · ' + source, full + '\n' + source

    def _history_empty_action_clicked(self):
        host = self.host
        if self._history_facets_active():
            for name in ('history_project', 'history_model', 'history_source'):
                getattr(host.history_feature, name).setCurrentIndex(0)
            host.history_feature.history_search.clear()
            host.history_feature.history_filter = 'all'
            for key, button in host.history_feature.history_filter_buttons.items():
                button.setChecked(key == 'all')
            self.actions.filter_chats('')
            return
        host.history_feature.history_empty_action_clicked()

    def _update_chat_status(self):
        host = self.host
        host.dashboard_feature.update_chat_status()
        button = getattr(host, 'server_settings_button', None)
        if button is not None:
            try:
                button.setVisible(is_opencode_agent_provider(self.selected_profile()))
            except RuntimeError:
                pass
        self._refresh_settings_visibility()

    def _settings_profile(self):
        connection_id = self.settings.get('models_connection_id')
        return next((p for p in self.connections if p['id'] == connection_id), None) or self.selected_profile() or {}

    def _refresh_settings_visibility(self):
        host = self.host
        if not hasattr(host, 'settings_nav'):
            return
        profile = self._settings_profile()
        server_agent = is_opencode_agent_provider(profile)
        local_agent = profile.get('location') == 'local' and not server_agent
        current_index = host.settings_tabs.currentIndex()
        for index, (button, (title, _)) in enumerate(zip(
                host.settings_nav.nav_buttons, host.settings_nav.nav_entries, strict=False)):
            relevant = True
            if title == 'Agent':
                relevant = not server_agent
            button.setVisible(relevant)
            host.settings_tabs.setTabVisible(index, relevant)
            button.setToolTip(
                'Approval, tools, local prompts, and state files'
                if title == 'Agent' else '')
            if index == current_index and not relevant:
                host.settings_tabs.setCurrentIndex(0)
        self._refresh_agent_tab_visibility(local_agent)

    def _refresh_agent_tab_visibility(self, local_agent):
        host = self.host
        tabs = getattr(host.agent_feature, 'agent_tabs', None)
        if tabs is None:
            return
        local_only = {
            getattr(host.agent_feature, 'agent_state_page', None),
            getattr(host.agent_feature, 'agent_prompts_page', None),
            getattr(host.agent_feature, 'agent_builder_page', None),
        }
        local_only.discard(None)
        current = tabs.currentWidget()
        for index in range(tabs.count()):
            visible = True if tabs.widget(index) not in local_only else local_agent
            tabs.setTabVisible(index, visible)
        if not local_agent and current in local_only:
            tabs.setCurrentIndex(0)


    def _render_dashboard_chats(self, force=False):
        host = self.host
        if hasattr(host.dashboard_feature, 'dashboard_chat_list'):
            host.dashboard_feature.render_dashboard_chats(force=force)
        else:
            self.actions.render_sidebar_recent()
        if host.shell_feature.current_page == 'History' and hasattr(host.history_feature, 'history_list'):
            self._render_chat_list()

    def save(self, *args, **kwargs):
        """Prepare state and ask the workspace to submit the snapshot."""
        return self._save_data(*args, **kwargs)

    def schedule_save(self, *args, **kwargs):
        """Public feature API for schedule save."""
        return self._schedule_save(*args, **kwargs)

    def prepare_save(self, *args, **kwargs):
        """Public feature API for prepare save."""
        return self._prepare_save(*args, **kwargs)

    def render_chat_list(self, *args, **kwargs):
        """Public feature API for render chat list."""
        return self._render_chat_list(*args, **kwargs)

    def render_dashboard_chats(self, *args, **kwargs):
        """Public feature API for render dashboard chats."""
        return self._render_dashboard_chats(*args, **kwargs)

    def notify_needs_input(self, *args, **kwargs):
        """Public feature API for notify needs input."""
        return self._notify_needs_input(*args, **kwargs)

    def on_form_requested(self, *args, **kwargs):
        """Public feature API for on form requested."""
        return self._on_form_requested(*args, **kwargs)

    def on_form_updated(self, *args, **kwargs):
        """Public feature API for on form updated."""
        return self._on_form_updated(*args, **kwargs)

    def on_request_phase(self, *args, **kwargs):
        """Public feature API for on request phase."""
        return self._on_request_phase(*args, **kwargs)

    def notify_completion(self, *args, **kwargs):
        """Public feature API for notify completion."""
        return self._notify_completion(*args, **kwargs)

    def restore_product_state(self, *args, **kwargs):
        """Public feature API for restore product state."""
        return self._restore_product_state(*args, **kwargs)

    def on_chat_stopped(self, *args, **kwargs):
        """Public feature API for on chat stopped."""
        return self._on_chat_stopped(*args, **kwargs)

    def redact(self, *args, **kwargs):
        """Public feature API for redact."""
        return self._redact(*args, **kwargs)

    def run_read(self, *args, **kwargs):
        """Public feature API for run read."""
        return self._run_read(*args, **kwargs)

    def attachment_context_menu(self, *args, **kwargs):
        """Public feature API for attachment context menu."""
        return self._attachment_context_menu(*args, **kwargs)

    def capture_form_drafts(self, *args, **kwargs):
        """Public feature API for capture form drafts."""
        return self._capture_form_drafts(*args, **kwargs)

    def context_action(self, *args, **kwargs):
        """Public feature API for context action."""
        return self._context_action(*args, **kwargs)

    def dismiss_form(self, *args, **kwargs):
        """Public feature API for dismiss form."""
        return self._dismiss_form(*args, **kwargs)

    def follow_current_session(self, *args, **kwargs):
        """Public feature API for follow current session."""
        return self._follow_current_session(*args, **kwargs)

    def install_context_menu(self, *args, **kwargs):
        """Public feature API for install context menu."""
        return self._install_context_menu(*args, **kwargs)

    def new_chat(self, *args, **kwargs):
        """Public feature API for new chat."""
        return self._new_chat(*args, **kwargs)

    def open_file_viewer(self, path, **kwargs):
        """Open one file in the owned File Viewer."""
        if self.file_viewer is None:
            self.show_toast('The file viewer is not available.')
            return None
        # The viewer is never restored during startup, so the main window is
        # the only one that appears on launch. Rehydrate its saved tabs lazily
        # when the reader explicitly opens the viewer.
        restore = getattr(self.file_viewer, 'restore', None)
        if callable(restore):
            restore()
        return self.file_viewer.open_file(path, **kwargs)

    def open_inspector(self, *args, **kwargs):
        """Open the owned inspector through its public API."""
        return self.inspector.open_inspector(*args, **kwargs)

    def set_model_picker_selection(self, *args, **kwargs):
        """Public feature API for set model picker selection."""
        return self._set_model_picker_selection(*args, **kwargs)

    def submit_form(self, *args, **kwargs):
        """Public feature API for submit form."""
        return self._submit_form(*args, **kwargs)

    def toggle_inspector(self, *args, **kwargs):
        """Toggle the owned inspector through its public API."""
        return self.inspector.toggle_inspector(*args, **kwargs)

    def update_chat_status(self, *args, **kwargs):
        """Public feature API for update chat status."""
        return self._update_chat_status(*args, **kwargs)

    def refresh_diagnostics(self, *args, **kwargs):
        """Public feature API for refresh diagnostics."""
        return self._refresh_diagnostics(*args, **kwargs)

    def refresh_settings_visibility(self, *args, **kwargs):
        """Public feature API for refresh settings visibility."""
        return self._refresh_settings_visibility(*args, **kwargs)

    def attach_current_session(self, *args, **kwargs):
        """Public feature API for attach current session."""
        return self._attach_current_session(*args, **kwargs)

    def connection_context_menu(self, *args, **kwargs):
        """Public feature API for connection context menu."""
        return self._connection_context_menu(*args, **kwargs)

    def conversation_list_menu(self, *args, **kwargs):
        """Public feature API for conversation list menu."""
        return self._conversation_list_menu(*args, **kwargs)

    def history_facets_active(self, *args, **kwargs):
        """Public feature API for history facets active."""
        return self._history_facets_active(*args, **kwargs)

    def history_metadata(self, *args, **kwargs):
        """Public feature API for history metadata."""
        return self._history_metadata(*args, **kwargs)

    def history_scope_matches(self, *args, **kwargs):
        """Public feature API for history scope matches."""
        return self._history_scope_matches(*args, **kwargs)

    @property
    def inspector_preview_snapshot(self):
        return self._inspector_preview_snapshot

    @inspector_preview_snapshot.setter
    def inspector_preview_snapshot(self, value):
        self._inspector_preview_snapshot = value

    @property
    def inspector_request_context(self):
        return self._inspector_request_context

    @inspector_request_context.setter
    def inspector_request_context(self, value):
        self._inspector_request_context = value

    @property
    def inspector_request_turns(self):
        return self._inspector_request_turns

    @inspector_request_turns.setter
    def inspector_request_turns(self, value):
        self._inspector_request_turns = value

    def make_diagnostics_page(self, *args, **kwargs):
        """Public feature API for make diagnostics page."""
        return self._make_diagnostics_page(*args, **kwargs)

    def model_context_menu(self, *args, **kwargs):
        """Public feature API for model context menu."""
        return self._model_context_menu(*args, **kwargs)

    def model_selected(self, *args, **kwargs):
        """Public feature API for model selected."""
        return self._model_selected(*args, **kwargs)

    def projected_tool(self, *args, **kwargs):
        """Public feature API for projected tool."""
        return self._projected_tool(*args, **kwargs)

    def record_diagnostic(self, *args, **kwargs):
        """Public feature API for record diagnostic."""
        return self._record_diagnostic(*args, **kwargs)

    def save_data(self, *args, **kwargs):
        """Public feature API for save data."""
        return self._save_data(*args, **kwargs)

    def send_test_notification(self, *args, **kwargs):
        """Public feature API for send test notification."""
        return self._send_test_notification(*args, **kwargs)

    @property
    def server_context_system_messages(self):
        return self._server_context_system_messages

    @server_context_system_messages.setter
    def server_context_system_messages(self, value):
        self._server_context_system_messages = value

    def set_completion_notifications(self, *args, **kwargs):
        """Public feature API for set completion notifications."""
        return self._set_completion_notifications(*args, **kwargs)

    def set_input_notifications(self, *args, **kwargs):
        """Public feature API for set input notifications."""
        return self._set_input_notifications(*args, **kwargs)

    def set_notification_event(self, *args, **kwargs):
        """Public feature API for set notification event."""
        return self._set_notification_event(*args, **kwargs)

    def set_notification_quiet_hours(self, *args, **kwargs):
        """Public feature API for set notification quiet hours."""
        return self._set_notification_quiet_hours(*args, **kwargs)

    def set_notification_sound(self, *args, **kwargs):
        """Public feature API for set notification sound."""
        return self._set_notification_sound(*args, **kwargs)

    def settings_profile(self, *args, **kwargs):
        """Public feature API for settings profile."""
        return self._settings_profile(*args, **kwargs)

    def state_file_context_menu(self, *args, **kwargs):
        """Public feature API for state file context menu."""
        return self._state_file_context_menu(*args, **kwargs)

    def system_prompt_context_menu(self, *args, **kwargs):
        """Public feature API for system prompt context menu."""
        return self._system_prompt_context_menu(*args, **kwargs)

    def update_models(self, *args, **kwargs):
        """Public feature API for update models."""
        return self._update_models(*args, **kwargs)

    def inspector_activity_changed(self, *args, **kwargs):
        """Notify the inspector that activity changed."""
        self.inspector.inspector_activity_changed(*args, **kwargs)






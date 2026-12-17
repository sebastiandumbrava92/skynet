"""Product model picker population and selection."""

from skynet.ui.shared.chat_controls import (
    describe_model_selection,
    find_model_index,
    model_choices,
    model_choices_signature,
    populate_model_combo,
)


class ProductModelMixin:
    def _set_model_picker_selection(self, profile_id, model):
        host = self.host
        combo = host.shell_feature.model_combo
        index = find_model_index(combo, profile_id, model)
        if index < 0 and model:
            profile = next((p for p in self.connections if p['id'] == profile_id), {})
            combo.addItem(model, {'connection_id': profile_id, 'source': profile.get('name', '')})
            index = combo.count() - 1
        combo.setCurrentIndex(index)
        describe_model_selection(combo, index)

    def _update_models(self):
        host = self.host
        if not hasattr(host.shell_feature, 'model_combo'):
            return
        profile = self.selected_profile()
        previous = host.shell_feature.model_combo.currentText()
        previous_id = host.model_combo_profile_id
        desired = (previous if profile and profile['id'] == previous_id and previous
                   else (profile.get('selected_model') or profile.get('default_model', '')
                         if profile else ''))
        available = model_choices(self.connections)
        signature = model_choices_signature(profile, available, desired)
        host.shell_feature.model_combo.recent_choices = self.settings.get('recent_model_choices', [])
        changed = (signature != host.model_combo_signature
                   or host.shell_feature.model_combo.currentText() != desired)
        if changed:
            combo = host.shell_feature.model_combo
            combo.blockSignals(True)
            populate_model_combo(
                combo, available,
                lambda source, model: {
                    'connection_id': source['id'], 'source': source['name']})
            if profile:
                self._set_model_picker_selection(profile['id'], desired)
            else:
                combo.setCurrentIndex(-1)
            combo.blockSignals(False)
            combo.updateGeometry()
            host._model_combo_profile_id = profile['id'] if profile else None
            host._model_combo_signature = signature
            host.models_feature.models_dirty = True
            if self.actions.models_page_visible():
                self.actions.render_models(force=True)
        self._update_chat_status()

    def _model_selected(self, model):
        host = self.host
        entry = host.shell_feature.model_combo.currentData()
        if isinstance(entry, dict):
            pid = entry.get('connection_id')
            if pid and pid != host.selected_connection_id:
                previous = self.active_chat()
                if previous:
                    previous.pop('opencode_session_id', None)
                host.shell_feature.connection_combo.blockSignals(True)
                host.shell_feature.connection_combo.setCurrentIndex(host.shell_feature.connection_combo.findData(pid))
                host.shell_feature.connection_combo.blockSignals(False)
                self.actions.set_selected_connection(pid)
            host._model_combo_profile_id = pid
        if isinstance(entry, dict) and model:
            choice = {'connection_id': entry.get('connection_id'), 'model': model}
            recent = [choice] + [item for item in self.settings.get('recent_model_choices', [])
                                 if item != choice]
            self.settings['recent_model_choices'] = recent[:8]
            host.shell_feature.model_combo.recent_choices = recent[:8]
        host.workspace_feature.model_selected(model)
        root = self.current_project_root()
        if root and model:
            self.settings.setdefault('project_preferences', {}).setdefault(root, {}).update({
                'connection_id': host.selected_connection_id, 'model': model})
            self._save_data()

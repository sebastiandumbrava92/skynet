"""Editable model overrides with explicit inherited connection values."""

from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from skynet.providers import supports_temperature
from skynet.settings import OLLAMA_OPTION_SPECS, is_opencode_agent_provider
from skynet.ui.shared.widgets.components import label


class ModelOptionsEditor(QWidget):
    def __init__(self, profile, model, settings, parent=None):
        super().__init__(parent)
        self.configured = dict(profile.get('model_settings', {}).get(model, {}))
        self.controls = {}
        layout = QVBoxLayout(self)
        layout.addWidget(label('Unchecked options use inherited defaults.', muted=True))
        form = QFormLayout()
        self.context = None
        self.temperature = None
        self.system_prompt = None
        self.builtin = None
        local_ollama = profile.get('provider') == 'Ollama' and profile.get('location') == 'local'
        if local_ollama:
            inherited = profile.get('context_length', 32768)
            self.context = self._option(
                form, 'Context limit', self.configured.get('context_length'),
                512, 1048576, 512, inherited, f'Connection default: {inherited:,} tokens')
        if profile.get('provider') == 'Ollama':
            options = self.configured.get('ollama_options', {})
            for key, title, minimum, maximum, step, default, help_text, local_only in OLLAMA_OPTION_SPECS:
                if local_only:
                    continue
                inherited = profile.get('ollama_options', {}).get(key)
                if inherited is None and key == 'temperature':
                    inherited = settings.get('temperature', 0.7)
                    source = f'General default: {inherited}'
                elif inherited is None:
                    source = 'Using provider default'
                else:
                    source = f'Connection default: {inherited}'
                self.controls[key] = self._option(
                    form, title, options.get(key), minimum, maximum, step,
                    inherited if inherited is not None else default, source, help_text)
        elif not is_opencode_agent_provider(profile) and supports_temperature(profile, model):
            inherited = settings.get('temperature', 0.7)
            self.temperature = self._option(
                form, 'Temperature', self.configured.get('temperature'),
                0.0, 2.0, 0.05, inherited, f'General default: {inherited}')
        layout.addLayout(form)
        if profile.get('location') == 'local' and not is_opencode_agent_provider(profile):
            self.prompt_enabled = QCheckBox('Override system prompt for this model')
            self.prompt_enabled.setChecked('system_prompt' in self.configured)
            layout.addWidget(self.prompt_enabled)
            prompt_id = settings.get('default_system_prompt_id')
            inherited_prompt = next((p.get('content', '') for p in settings.get('system_prompts', [])
                                     if p.get('id') == prompt_id), '')
            layout.addWidget(label('Inherits the default Agent prompt when unchecked. Enabled state files still apply.', muted=True))
            self.system_prompt = QPlainTextEdit()
            self.system_prompt.setAccessibleName('Model system prompt')
            self.system_prompt.setPlainText(self.configured.get('system_prompt', inherited_prompt))
            self.system_prompt.setMinimumHeight(130)
            self.system_prompt.setEnabled(self.prompt_enabled.isChecked())
            self.prompt_enabled.toggled.connect(self.system_prompt.setEnabled)
            layout.addWidget(self.system_prompt)
        if local_ollama:
            self.builtin = QCheckBox('Disable the model’s built-in system prompt')
            self.builtin.setChecked(bool(profile.get('disabled_default_system_messages', {}).get(model, False)))
            layout.addWidget(self.builtin)
        layout.addStretch(1)

    @staticmethod
    def _option(form, title, value, minimum, maximum, step, inherited, source, help_text=''):
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        enabled = QCheckBox(title)
        enabled.setChecked(value is not None)
        enabled.setToolTip(help_text)
        editor = QSpinBox() if isinstance(minimum, int) else QDoubleSpinBox()
        editor.setRange(minimum, maximum)
        editor.setSingleStep(step)
        editor.setValue(value if value is not None else inherited)
        editor.setAccessibleName(title)
        editor.setEnabled(enabled.isChecked())
        enabled.toggled.connect(editor.setEnabled)
        inherited_label = label(source, muted=True)
        row.addWidget(enabled)
        row.addWidget(editor)
        row.addWidget(inherited_label, 1)
        # Adding to the owned layout must precede showing the label; otherwise
        # Qt briefly treats it as a separate application window.
        inherited_label.setVisible(not enabled.isChecked())
        enabled.toggled.connect(lambda checked: inherited_label.setVisible(not checked))
        form.addRow(container)
        return enabled, editor

    def values(self):
        values = dict(self.configured)
        for key, control in (('context_length', self.context), ('temperature', self.temperature)):
            if control is not None:
                if control[0].isChecked():
                    values[key] = control[1].value()
                else:
                    values.pop(key, None)
        if self.controls:
            options = dict(values.get('ollama_options', {}))
            for key, (enabled, editor) in self.controls.items():
                if enabled.isChecked():
                    options[key] = editor.value()
                else:
                    options.pop(key, None)
            values['ollama_options'] = options
        if self.system_prompt is not None:
            if self.prompt_enabled.isChecked():
                values['system_prompt'] = self.system_prompt.toPlainText()
            else:
                values.pop('system_prompt', None)
        return values

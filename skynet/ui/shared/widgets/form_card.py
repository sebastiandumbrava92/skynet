"""Server-provided form rendering and answer validation."""

import math
import re

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from skynet.ui.shared.widgets.components import label
from skynet.ui.shared.widgets.selectors import Dropdown


def _finite_float(value, default):
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        try:
            number = float(value)
        except (OverflowError, ValueError):
            return default
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return default
    else:
        return default
    return number if math.isfinite(number) else default


def _safe_int(value, default):
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return default
    return default


def _safe_options(field):
    options = field.get("options")
    return options if isinstance(options, list) else []


def _selected_values(default):
    if isinstance(default, (list, tuple, set)):
        return default
    return ()


class _OtherTextEdit(QPlainTextEdit):
    """Multi-line "Other" field that submits the form on Enter.

    Shift+Enter inserts a newline so a custom answer can still span several
    values.
    """

    submitted = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(76)

    def keyPressEvent(self, event):
        if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.submitted.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class FormCard(QFrame):
    submitted = Signal(str, object)
    dismissed = Signal(str)

    # A form answer is normally acknowledged in well under a second. Recover
    # the controls if the worker is gone or its update is lost, rather than
    # leaving a permanently disabled Submit button behind.
    ACTION_TIMEOUT_MS = 35_000

    def __init__(self, form, parent=None):
        super().__init__(parent)
        self.setObjectName('eventCard')
        self.form = form
        self.controls = {}
        self.custom_controls = {}
        self.descriptions = {}
        self._sending = False
        self._action_timer = QTimer(self)
        self._action_timer.setSingleShot(True)
        self._action_timer.timeout.connect(self._action_timed_out)
        raw_fields = form.get('fields')
        self.fields = raw_fields if isinstance(raw_fields, list) else []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.addWidget(label(str(form.get('title') or 'Question'), 'sectionTitle'))
        fields = QFormLayout()
        fields.setVerticalSpacing(10)
        self.rows = []
        raw_draft = form.get('_draft')
        draft = raw_draft if isinstance(raw_draft, dict) else {}
        for field in self.fields:
            if not isinstance(field, dict) or not isinstance(field.get('key'), str):
                continue
            key = field['key']
            kind = field.get('type', 'string')
            default = draft.get(key, field.get('default'))
            title = str(field.get('title') or key)
            control = self._make_field_control(field, kind, default, key, title)
            self._add_field_row(
                fields, key, title, field, kind, control, default)
        layout.addLayout(fields)
        self.error = label('', 'responseError')
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.hide()
        layout.addWidget(self.error)
        self.dismiss_hint = label(
            'The agent will continue without this answer.', 'eventMeta')
        self.dismiss_hint.setWordWrap(True)
        layout.addWidget(self.dismiss_hint)
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.dismiss_button = QPushButton('Dismiss', self)
        self.dismiss_button.setAccessibleName('Dismiss question')
        self.dismiss_button.setToolTip(
            'Dismiss this question without an answer. The agent continues.')
        self.dismiss_button.clicked.connect(self._dismiss)
        actions.addWidget(self.dismiss_button)
        self.submit_button = QPushButton('Submit', self)
        self.submit_button.setObjectName('primary')
        self.submit_button.clicked.connect(self._submit)
        actions.addWidget(self.submit_button)
        layout.addLayout(actions)
        self._conditions()
        if form.get('_submitting'):
            self._begin_action('Submitting…')

    def _make_field_control(self, field, kind, default, key, title):
        if kind == 'boolean':
            control = QCheckBox(self)
            control.setChecked(bool(default))
        elif kind == 'integer':
            control = QLineEdit(str(default) if default is not None else '', self)
            control.setInputMethodHints(Qt.InputMethodHint.ImhFormattedNumbersOnly)
        elif kind == 'number':
            control = QDoubleSpinBox(self)
            control.setDecimals(6)
            minimum = _finite_float(field.get('minimum'), -1e12)
            maximum = _finite_float(field.get('maximum'), 1e12)
            if minimum > maximum:
                minimum, maximum = maximum, minimum
            control.setRange(minimum, maximum)
            control.setValue(_finite_float(default, 0.0))
        elif kind == 'multiselect':
            control = QListWidget(self)
            control.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            control.setMaximumHeight(160)
            selected = _selected_values(default)
            for option in _safe_options(field):
                value = option.get('value', '') if isinstance(option, dict) else str(option)
                item = QListWidgetItem(
                    str(option.get('label', value)) if isinstance(option, dict) else value)
                item.setData(Qt.ItemDataRole.UserRole, value)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(
                    Qt.CheckState.Checked if value in selected else Qt.CheckState.Unchecked)
                if isinstance(option, dict) and option.get('description'):
                    item.setToolTip(str(option['description']))
                control.addItem(item)
        elif kind == 'external':
            control = QPushButton(str(field.get('title') or 'Open link'), self)
            url = QUrl(str(field.get('url', '')))
            control.clicked.connect(lambda checked=False, target=url: QDesktopServices.openUrl(target)
                                    if target.scheme() in ('http', 'https') else None)
        elif _safe_options(field):
            control = Dropdown(self)
            for option in _safe_options(field):
                value = option.get('value', '') if isinstance(option, dict) else str(option)
                control.addItem(
                    str(option.get('label', value)) if isinstance(option, dict) else value,
                    value)
                if isinstance(option, dict) and option.get('description'):
                    control.setItemData(control.count() - 1, str(option['description']),
                                        Qt.ItemDataRole.ToolTipRole)
            if default is not None:
                index = control.findData(default)
                if index >= 0:
                    control.setCurrentIndex(index)
        else:
            control = QLineEdit(str(default or ''), self)
            control.setPlaceholderText(str(field.get('placeholder') or ''))
            if re.search(r'password|secret|token|api.?key', key + ' ' + title, re.IGNORECASE):
                control.setEchoMode(QLineEdit.EchoMode.Password)
        return control

    def _add_field_row(self, fields, key, title, field, kind, control, default):
        description = field.get('description')
        control.setAccessibleName(title)
        control.setToolTip(str(description or ''))
        self.controls[key] = control
        caption = QLabel(title, self)
        fields.addRow(caption, control)
        self.rows.append((field, caption, control))
        if description and str(description) != str(title):
            note = QLabel(str(description), self)
            note.setObjectName('muted')
            note.setWordWrap(True)
            note.setTextFormat(Qt.TextFormat.PlainText)
            fields.addRow(note)
            self.descriptions[key] = note
        if kind == 'multiselect' and field.get('custom'):
            other = _OtherTextEdit(self)
            other.setAccessibleName(title + ': other values')
            other.setPlainText('\n'.join(str(value) for value in (default or [])
                                    if value not in [control.item(i).data(Qt.ItemDataRole.UserRole) for i in range(control.count())]))
            other_caption = QLabel('Other', self)
            fields.addRow(other_caption, other)
            self.custom_controls[key] = (other_caption, other)
            other.textChanged.connect(self._conditions)
            other.submitted.connect(self._submit)
        elif field.get('options') and field.get('custom'):
            other = QLineEdit(self)
            other.setPlaceholderText('Type your own answer')
            other.setAccessibleName(title + ': other answer')
            if default is not None and control.findData(default) < 0:
                other.setText(str(default))
            other_caption = QLabel('Other', self)
            fields.addRow(other_caption, other)
            self.custom_controls[key] = (other_caption, other)
            other.textChanged.connect(self._conditions)
            other.returnPressed.connect(self._submit)
        if isinstance(control, QLineEdit):
            control.textChanged.connect(self._conditions)
        elif isinstance(control, QCheckBox):
            control.toggled.connect(self._conditions)
        elif isinstance(control, QComboBox):
            control.currentIndexChanged.connect(self._conditions)
        elif isinstance(control, QListWidget):
            control.itemChanged.connect(self._conditions)
        elif isinstance(control, (QDoubleSpinBox, QSpinBox)):
            control.valueChanged.connect(self._conditions)


    def _value(self, field):
        control = self.controls[field['key']]
        if isinstance(control, QCheckBox):
            return control.isChecked()
        if isinstance(control, (QDoubleSpinBox, QSpinBox)):
            return control.value()
        if isinstance(control, QComboBox):
            custom = self.custom_controls.get(field['key'])
            if custom and isinstance(custom[1], QLineEdit):
                text = custom[1].text().strip()
                if text:
                    return text
            return control.currentData() if control.currentText() == control.itemText(control.currentIndex()) else control.currentText()
        if isinstance(control, QListWidget):
            values = [control.item(i).data(Qt.ItemDataRole.UserRole) for i in range(control.count())
                      if control.item(i).checkState() == Qt.CheckState.Checked]
            custom = self.custom_controls.get(field['key'])
            if custom:
                values.extend(value.strip() for value in custom[1].toPlainText().splitlines() if value.strip())
            return list(dict.fromkeys(values))
        if isinstance(control, QLineEdit):
            if field.get('type') == 'integer':
                try:
                    return int(control.text().strip())
                except ValueError:
                    return None
            return control.text()
        return None

    def _conditions(self, *_args):
        values = {field['key']: self._value(field) for field, _, _ in self.rows}
        for field, caption, control in self.rows:
            visible = not field.get('hidden', False)
            raw_when = field.get('when')
            when = raw_when if isinstance(raw_when, list) else ()
            for condition in when:
                if not isinstance(condition, dict):
                    continue
                equal = values.get(condition.get('key')) == condition.get('value')
                visible = visible and (not equal if condition.get('op') == 'neq' else equal)
            caption.setVisible(visible)
            control.setVisible(visible)
            note = self.descriptions.get(field['key'])
            if note is not None:
                note.setVisible(visible)
            for widget in self.custom_controls.get(field['key'], ()):
                widget.setVisible(visible)

    def _submit(self):
        if self._sending or not self.submit_button.isEnabled():
            return
        answer = {}
        for field, _, control in self.rows:
            value = self._value(field)
            if field.get('hidden'):
                value = field.get('default')
            elif control.isHidden():
                continue
            if field.get('type') == 'external':
                continue
            if field.get('type') == 'integer' and value is None and isinstance(control, QLineEdit) and control.text().strip():
                self.error.setText(f"Check {field.get('title') or field['key']}.")
                self.error.show()
                return
            if (isinstance(value, (int, float)) and not isinstance(value, bool)
                    and not _finite_float(field.get('minimum'), float('-inf')) <= value
                    <= _finite_float(field.get('maximum'), float('inf'))):
                self.error.setText(f"Check {field.get('title') or field['key']}.")
                self.error.show()
                return
            if field.get('required') and (value is None or value == '' or value == []):
                self.error.setText(f"{field.get('title') or field['key']} is required.")
                self.error.show()
                return
            if isinstance(value, str):
                pattern = field.get('pattern')
                try:
                    valid = (not isinstance(pattern, str) or not pattern
                             or re.search(pattern, value) is not None)
                except re.error:
                    valid = True  # Server patterns may use JavaScript-only syntax.
                if not valid:
                    self.error.setText(f"Check {field.get('title') or field['key']}.")
                    self.error.show()
                    return
                min_length = _safe_int(field.get('minLength'), 0)
                max_length = _safe_int(field.get('maxLength'), 1000000)
                if len(value) < min_length or len(value) > max_length:
                    self.error.setText(f"Check {field.get('title') or field['key']}.")
                    self.error.show()
                    return
            if isinstance(value, list):
                min_items = _safe_int(field.get('minItems'), 0)
                max_items = _safe_int(field.get('maxItems'), 1000000)
                if not (min_items <= len(value) <= max_items):
                    self.error.setText(f"Check {field.get('title') or field['key']}.")
                    self.error.show()
                    return
            if value is not None:
                answer[field['key']] = value
        if not self._begin_action('Submitting…'):
            return
        self.submitted.emit(str(self.form['id']), answer)

    def _dismiss(self):
        if self._sending or not self.dismiss_button.isEnabled():
            return
        if not self._begin_action('Dismissing…'):
            return
        self.dismissed.emit(str(self.form['id']))

    def _begin_action(self, status):
        """Lock the controls for one submission and guard against a lost ack."""
        if self._sending:
            return False
        self._sending = True
        self.error.hide()
        self.submit_button.setText(status)
        self.submit_button.setEnabled(False)
        self.dismiss_button.setEnabled(False)
        self._action_timer.start(self.ACTION_TIMEOUT_MS)
        return True

    def _finish_action(self):
        self._sending = False
        self._action_timer.stop()
        self.submit_button.setText('Submit')
        self.submit_button.setEnabled(True)
        self.dismiss_button.setEnabled(True)

    def _action_timed_out(self):
        if not self._sending:
            return
        self.show_error(
            'No response from the agent service. Try submitting again.')

    def show_error(self, message):
        self._finish_action()
        self.error.setText(message)
        self.error.show()

    def focus_first(self):
        """Focus the first editable control so a trace link can reach the form."""
        for field, _, control in self.rows:
            if field.get('type') == 'external':
                continue
            try:
                if control.isVisibleTo(self):
                    control.setFocus()
                    return True
            except RuntimeError:
                return False
        try:
            self.submit_button.setFocus()
        except RuntimeError:
            return False
        return True

"""Connection-scoped model management, with an independent new-chat default."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import icon
from skynet.ui.shared.widgets.components import label, scrollable, section_heading
from skynet.ui.shared.widgets.dialogs import ConnectionForm
from skynet.ui.shared.widgets.selectors import compact_dropdown


class ProvidersPage(QWidget):
    def __init__(self, connections, models, parent=None):
        super().__init__(parent)
        self.connections_feature = connections
        self.models_feature = models
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(section_heading(
            'Providers', 'Manage connections and their models.'))
        models_page = models._make_models_page(embedded=True)
        default_row = QHBoxLayout()
        default_row.addWidget(label('New chat default'))
        default_row.addWidget(models.new_chat_model_combo)
        default_row.addStretch(1)
        outer.addLayout(default_row)
        self.compact_row = QWidget()
        compact = QHBoxLayout(self.compact_row)
        compact.setContentsMargins(0, 0, 0, 0)
        compact.addWidget(label('Provider'))
        self.compact_connection = compact_dropdown(QComboBox())
        self.compact_connection.setAccessibleName('Provider to configure')
        self.compact_connection.currentIndexChanged.connect(self._compact_selected)
        compact.addWidget(self.compact_connection)
        compact_add = QPushButton('Add provider')
        compact_add.setObjectName('quiet')
        compact_add.setIcon(icon('plus', theme_color('text_muted'), 14))
        compact_add.clicked.connect(connections._add_connection)
        compact.addWidget(compact_add)
        compact.addStretch(1)
        outer.addWidget(self.compact_row)
        self.compact_row.hide()
        splitter = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        self.connection_rail = left
        rail = QVBoxLayout(left)
        rail.setContentsMargins(0, 0, 8, 0)
        rail.addWidget(label('All providers', 'sectionTitle'))
        self.connection_list = QListWidget()
        self.connection_list.setObjectName('providerList')
        self.connection_list.setAccessibleName('Provider to configure')
        self.connection_list.setMinimumWidth(180)
        self.connection_list.currentItemChanged.connect(self._selected)
        rail.addWidget(self.connection_list, 1)
        add = QPushButton('Add provider')
        add.setObjectName('quiet')
        add.setIcon(icon('plus', theme_color('text_muted'), 14))
        add.clicked.connect(connections._add_connection)
        rail.addWidget(add)
        splitter.addWidget(left)
        right = QWidget()
        detail = QVBoxLayout(right)
        detail.setContentsMargins(8, 0, 0, 0)
        self.heading = label('', 'sectionTitle')
        self.endpoint = label('', muted=True)
        self.endpoint.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.endpoint.setWordWrap(True)
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.endpoint.setTextFormat(Qt.TextFormat.PlainText)
        self.error = label('', 'inlineError')
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        detail.addWidget(self.heading)
        detail.addWidget(self.endpoint)
        detail.addWidget(self.error)
        self.tabs = QTabWidget()
        self.tabs.setObjectName('providerTabs')
        self.tabs.addTab(models_page, 'Models')
        connection_page = QWidget()
        connection_page_layout = QVBoxLayout(connection_page)
        connection_page_layout.setContentsMargins(0, 0, 0, 0)
        connection_content = QWidget()
        connection_layout = QVBoxLayout(connection_content)
        connection_layout.addWidget(label('Provider details', 'sectionTitle'))
        connection_layout.addWidget(label(
            'Save to apply changes.', muted=True))
        self.connection_form = ConnectionForm(parent=connection_content, flat=True)
        connection_layout.addWidget(self.connection_form)
        connection_layout.addStretch(1)
        connection_page_layout.addWidget(scrollable(connection_content), 1)
        connection_actions = QHBoxLayout()
        connection_actions.setSpacing(8)
        self.save_connection = QPushButton('Save changes')
        self.save_connection.setObjectName('primary')
        self.save_connection.clicked.connect(self._save)
        connection_actions.addWidget(self.save_connection)
        check = QPushButton('Test provider && refresh models')
        check.clicked.connect(self._test)
        connection_actions.addWidget(check)
        connection_actions.addStretch(1)
        remove = QPushButton('Remove provider')
        remove.setObjectName('quiet')
        remove.clicked.connect(self._remove)
        connection_actions.addWidget(remove)
        connection_page_layout.addLayout(connection_actions)
        self.tabs.addTab(connection_page, 'Provider')
        self.tabs.addTab(models._make_optimization_page(embedded=True), 'Performance')
        detail.addWidget(self.tabs, 1)
        splitter.addWidget(right)
        splitter.setChildrenCollapsible(False)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([220, 800])
        outer.addWidget(splitter, 1)
        self.empty = QLabel('Add a provider to discover models and choose a default.')
        self.empty.setWordWrap(True)
        detail.addWidget(self.empty)
        connections.provider_hub = self
        models.provider_hub = self
        self.refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 650
        self.compact_row.setVisible(compact)
        self.connection_rail.setVisible(not compact)
        self.heading.setVisible(not compact)

    def _compact_selected(self, _index):
        selected = self.compact_connection.currentData()
        if selected:
            self.connections_feature.select_settings_connection(selected)
            self.tabs.setCurrentIndex(0)

    def profile(self):
        selected = self.connections_feature.settings.get('models_connection_id')
        return next((p for p in self.connections_feature.connections if p['id'] == selected), None)

    def refresh(self):
        feature = self.connections_feature
        selected = feature.settings.get('models_connection_id')
        profiles = feature.connections
        if not any(p['id'] == selected for p in profiles):
            selected = profiles[0]['id'] if profiles else ''
            feature.settings_service.set('models_connection_id', selected, save='none')
        self.connection_list.blockSignals(True)
        self.connection_list.clear()
        for profile in profiles:
            item = QListWidgetItem(f"{profile['name']}\n{profile.get('state', 'Not checked')}")
            item.setData(Qt.ItemDataRole.UserRole, profile['id'])
            item.setToolTip(profile.get('url', ''))
            self.connection_list.addItem(item)
            if profile['id'] == selected:
                self.connection_list.setCurrentItem(item)
        self.connection_list.blockSignals(False)
        self.compact_connection.blockSignals(True)
        self.compact_connection.clear()
        for profile in profiles:
            self.compact_connection.addItem(
                f"{profile['name']} · {profile.get('state', 'Not checked')}", profile['id'])
        self.compact_connection.setCurrentIndex(self.compact_connection.findData(selected))
        self.compact_connection.blockSignals(False)
        profile = self.profile()
        self.tabs.setVisible(profile is not None)
        self.empty.setVisible(profile is None)
        if profile is not getattr(self, '_form_profile', None):
            self.connection_form.load(profile)
            self._form_profile = profile
        self.save_connection.setEnabled(profile is not None)
        self.heading.setText(f"{profile['name']} · {profile.get('state', 'Not checked')}" if profile else 'No connections yet')
        self.endpoint.setText(
            f"{profile.get('provider', '')} · {profile.get('url') or 'Auto-discovered local service'}" if profile else '')
        self.error.setText(profile.get('last_error', '') if profile else '')
        self.error.setVisible(bool(self.error.text()))
        ollama = bool(profile and profile.get('provider') == 'Ollama')
        if not ollama and self.tabs.currentIndex() == 2:
            self.tabs.setCurrentIndex(0)
        self.tabs.setTabVisible(2, ollama)
        models = self.models_feature
        models._refresh_optimization_connections()
        models.optimization_connection.setCurrentIndex(models.optimization_connection.findData(selected))
        models._optimization_connection_changed()
        models._render_models(force=True)
        feature.connections_dirty = False

    def _selected(self, current, _previous):
        if current is not None:
            self.connections_feature.select_settings_connection(current.data(Qt.ItemDataRole.UserRole))
            self.tabs.setCurrentIndex(0)

    def _save(self):
        profile = self.profile()
        if profile is None:
            return
        if not self.connection_form.confirm_submit(self):
            return
        saved = self.connections_feature.apply_connection_values(
            profile, self.connection_form.values())
        if saved is not None:
            self.connection_form.load(saved)
            self._form_profile = saved
            self.tabs.setCurrentIndex(1)

    def _test(self):
        if self.profile():
            self.connections_feature.test_connection(self.profile()['id'])

    def _remove(self):
        if self.profile():
            self.connections_feature.remove_connection(self.profile()['id'])

"""Agent tool policy, catalog, and prompt-builder pages."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout

from skynet.tools import TOOL_SCHEMAS
from skynet.ui.agent.tools import AgentToolsMixin


class _SettingsService:
    def __init__(self, values):
        self.values = values
        self.calls = []

    def set(self, key, value, save="none", **kwargs):
        self.values[key] = value
        self.calls.append(("set", key, save))

    def update(self, key, function, save="none", **kwargs):
        current = self.values.setdefault(key, [] if key == "system_prompts" else {})
        function(current)
        self.calls.append(("update", key, save))


class _Actions:
    def card_heading(self, icon_name, title):
        return QHBoxLayout()


class _Toast:
    def __init__(self):
        self.messages = []

    def show(self, message, **kwargs):
        self.messages.append(message)


class _Status:
    def __init__(self):
        self.messages = []

    def show(self, message, timeout=5000):
        self.messages.append(message)


class _Tabs:
    def __init__(self):
        self.current = None

    def setCurrentWidget(self, widget):
        self.current = widget


class _Host(AgentToolsMixin):
    def __init__(self):
        self.settings = {
            "project_tools_enabled": True,
            "agent_tool_policy": {
                "max_rounds": 8,
                "command_timeout": 60,
                "disabled_tools": ["run_command"],
            },
        }
        self.settings_service = _SettingsService(self.settings)
        self.actions = _Actions()
        self.toast = _Toast()
        self.status = _Status()
        self.agent_tabs = _Tabs()
        self.agent_prompts_page = object()
        self.rendered_prompt = ""
        self.saved_prompt = ""

    def _project_tools_changed(self, enabled):
        self.project_tools_enabled = enabled

    def _render_system_prompt_manager(self, selected_id=None):
        self.rendered_prompt = selected_id


def test_tools_page_reflects_policy_and_updates_it(qtbot):
    host = _Host()
    page = host._make_tools_page()
    qtbot.addWidget(page)

    assert host.project_tools_check.isChecked()
    assert host.tool_max_rounds.value() == 8
    assert host.tool_command_timeout.value() == 60
    assert host.tool_schema_list.count() == len(TOOL_SCHEMAS)
    disabled = {
        host.tool_schema_list.item(index).data(Qt.ItemDataRole.UserRole)
        for index in range(host.tool_schema_list.count())
        if host.tool_schema_list.item(index).checkState() != Qt.CheckState.Checked
    }
    assert disabled == {"run_command"}
    assert '"name"' in host.tool_schema_preview.toPlainText()

    host.tool_schema_list.item(0).setCheckState(Qt.CheckState.Checked)
    assert "disabled_tools" in host.settings["agent_tool_policy"]

    host.tool_max_rounds.setValue(12)
    host.tool_command_timeout.setValue(90)
    policy = host.settings["agent_tool_policy"]
    assert policy["max_rounds"] == 12
    assert policy["command_timeout"] == 90


def test_tool_builder_generates_preview_and_saves_prompt(qtbot):
    host = _Host()
    page = host._make_tool_builder_page()
    qtbot.addWidget(page)

    preview = host.tool_prompt_preview.toPlainText()
    assert "You are a Skynet agent" in preview
    assert "Configured tools:" in preview
    assert set(host.tool_prompt_sections) == {
        "workflow", "files", "approval", "limits", "schemas"}

    host.tool_prompt_instructions.setPlainText("Keep responses terse.")
    generated = host._generated_tool_prompt()
    assert "Keep responses terse." in generated

    host.tool_prompt_name.setText("Custom tool prompt")
    host.tool_prompt_preview.setPlainText("Use only read_file.")
    host._tool_prompt_preview_changed()
    host._build_tool_system_prompt()

    prompts = host.settings["system_prompts"]
    assert prompts[-1]["name"] == "Custom tool prompt"
    assert prompts[-1]["content"] == "Use only read_file."
    assert host.rendered_prompt == prompts[-1]["id"]
    assert host.agent_tabs.current is host.agent_prompts_page

    host.tool_prompt_preview.setPlainText("")
    host._tool_prompt_preview_changed()
    host._build_tool_system_prompt()
    assert host.toast.messages[-1] == "Write or generate a prompt before saving."

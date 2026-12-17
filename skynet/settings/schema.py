"""Metadata for every persisted setting.

This is the Phase 0 boundary artifact for the settings upgrade plan.  It does
not change how settings are stored, validated, or rendered; it records who owns
each key, how long it lives, what it defaults to, and whether it belongs in the
Settings UI.

Keep this module Qt-free so the registry can run without a display.  New
settings must be added here before they are read or written by application
code.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from skynet.platform.appearance import DEFAULT_THEME
from skynet.platform.brand import DEFAULT_BRAND_ICON
from skynet.settings.composer_layout import DEFAULT_COMPOSER_CONTEXT_PLACEMENT
from skynet.settings.navigation_style import DEFAULT_TURN_MINIMAP_STYLE

# Lifecycle lanes.  A key belongs to exactly one lane.
PREFERENCE = "preference"
CONTENT = "content"
SESSION = "session"
DERIVED = "derived"
LIFECYCLES = frozenset({PREFERENCE, CONTENT, SESSION, DERIVED})

# What a reset may do to a key.
RESET_DEFAULT = "default"
RESET_PRESERVE = "preserve"
RESET_NONE = "none"
RESET_POLICIES = frozenset({RESET_DEFAULT, RESET_PRESERVE, RESET_NONE})

# Domains follow the target Settings information architecture, not the current
# tab layout.  Phase 1 and Phase 2 move controls onto these boundaries.
DOMAINS = (
    "general",
    "appearance",
    "animations",
    "chat",
    "speech",
    "notifications",
    "agent",
    "workspace",
    "data",
    "models",
    "window",
    "session",
    "derived",
)

@dataclass(frozen=True)
class SettingSpec:
    """One settings key and the boundary rules that apply to it.

    ``owner`` is the single module allowed to write the key once Phase 1 and
    Phase 2 are complete.  During Phase 0 some keys still have multiple
    writers; the test suite lists those explicitly so new duplicates fail.

    ``default`` is only used for scalar kinds.  For ``list`` and ``dict`` keys
    use :func:`default_for`, which returns a fresh container.
    """

    key: str
    domain: str
    lifecycle: str
    kind: str
    owner: str
    default: object = None
    minimum: float | None = None
    maximum: float | None = None
    reset: str = RESET_DEFAULT
    secret: bool = False
    ui_surface: str | None = None
    notes: str = ""

_SPECS = (
    # Themes and accessibility.
    SettingSpec(
        "appearance", "appearance", PREFERENCE, "str", "skynet/ui/shell/feature.py",
        default=DEFAULT_THEME, reset=RESET_DEFAULT, ui_surface="Themes",
    ),
    SettingSpec(
        "presentation_style", "appearance", PREFERENCE, "str", "skynet/ui/settings/feature.py",
        default="capsule", reset=RESET_DEFAULT, ui_surface="Themes",
    ),
    SettingSpec(
        "text_scale", "appearance", PREFERENCE, "int", "skynet/ui/settings/feature.py",
        default=100, minimum=100, maximum=150, reset=RESET_DEFAULT,
        ui_surface="Themes",
    ),
    SettingSpec(
        "reduced_motion", "appearance", PREFERENCE, "bool",
        "skynet/ui/settings/animations_page.py", default=False,
        reset=RESET_DEFAULT, ui_surface="Animations",
    ),
    SettingSpec(
        "motion_level", "appearance", PREFERENCE, "str",
        "skynet/ui/settings/animations_page.py", default="full", reset=RESET_DEFAULT,
        ui_surface="Animations",
        notes="Global motion policy: full, subtle, or off.",
    ),
    SettingSpec(
        "appearance_follow_system", "appearance", PREFERENCE, "bool",
        "skynet/ui/shell/feature.py", default=False, reset=RESET_DEFAULT,
        ui_surface="Themes",
    ),
    SettingSpec(
        "font_family", "appearance", PREFERENCE, "str",
        "skynet/ui/shell/feature.py", default="", reset=RESET_DEFAULT,
        ui_surface="Themes",
        notes="Empty selects the platform UI font stack.",
    ),
    SettingSpec(
        "brand_icon", "appearance", PREFERENCE, "str",
        "skynet/ui/shell/feature.py", default=DEFAULT_BRAND_ICON,
        reset=RESET_DEFAULT,
        notes="Glyph shown in the sidebar brand mark and window icon.",
    ),
    # Chat and generation defaults.
    SettingSpec(
        "chat_show_written_files", "chat", PREFERENCE, "bool",
        "skynet/ui/settings/feature.py", default=True, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Controls the files-changed panel in the chat's left margin.",
    ),
    SettingSpec(
        "chat_written_files_start_collapsed", "chat", PREFERENCE, "bool",
        "skynet/ui/settings/chat_page.py", default=False, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Starts the files-changed panel as a count pill until opened.",
    ),
    SettingSpec(
        "chat_show_subagents", "chat", PREFERENCE, "bool",
        "skynet/ui/settings/feature.py", default=True, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Controls the spawned-subagent cards in the chat's right margin.",
    ),
    SettingSpec(
        "chat_subagents_start_collapsed", "chat", PREFERENCE, "bool",
        "skynet/ui/settings/chat_page.py", default=False, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Starts the subagent lane as a count pill until opened.",
    ),
    SettingSpec(
        "chat_show_turn_minimap", "chat", PREFERENCE, "bool",
        "skynet/ui/settings/feature.py", default=True, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Controls the turn minimap beside the chat reading column.",
    ),
    SettingSpec(
        "chat_turn_minimap_style", "chat", PREFERENCE, "str",
        "skynet/ui/settings/feature.py", default=DEFAULT_TURN_MINIMAP_STYLE,
        reset=RESET_DEFAULT, ui_surface="Chat",
        notes="Turn minimap presentation style: spine or rail.",
    ),
    SettingSpec(
        "composer_context_placement", "chat", PREFERENCE, "str",
        "skynet/ui/settings/chat_page.py",
        default=DEFAULT_COMPOSER_CONTEXT_PLACEMENT, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Places the model and project selectors above the transcript or inside the composer.",
    ),
    SettingSpec(
        "chat_hide_thinking", "chat", PREFERENCE, "bool",
        "skynet/ui/settings/feature.py", default=True, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Collapses reasoning rows in the transcript; the reasoning stays saved.",
    ),
    SettingSpec(
        "chat_hide_tool_calls", "chat", PREFERENCE, "bool",
        "skynet/ui/settings/feature.py", default=True, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Collapses non-shell tool activity in the transcript; data stays saved.",
    ),
    SettingSpec(
        "chat_hide_shell_commands", "chat", PREFERENCE, "bool",
        "skynet/ui/settings/feature.py", default=True, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Collapses shell command cards into a summary row; command history stays saved.",
    ),
    SettingSpec(
        "chat_hide_turn_summary", "chat", PREFERENCE, "bool",
        "skynet/ui/settings/feature.py", default=True, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Collapses the per-turn activity summary under one expandable row.",
    ),
    SettingSpec(
        "chat_truncate_prompts", "chat", PREFERENCE, "bool",
        "skynet/ui/chat/feature.py", default=True, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Folds long user prompts to a preview in the transcript with in-place expansion; the full prompt stays saved.",
    ),
    SettingSpec(
        "chat_collapse_work", "chat", PREFERENCE, "bool",
        "skynet/ui/settings/feature.py", default=False, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Collapses thinking and tool activity into Working/Worked rows.",
    ),
    SettingSpec(
        "chat_summarize_actions", "chat", PREFERENCE, "bool",
        "skynet/ui/settings/feature.py", default=True, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Merges consecutive exploration, command, and edit activity into one summary line.",
    ),
    SettingSpec(
        "chat_summarize_include_thinking", "chat", PREFERENCE, "bool",
        "skynet/ui/settings/feature.py", default=True, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Includes reasoning in summarized action lines instead of separate Thought rows.",
    ),
    SettingSpec(
        "chat_transcript_cache_size", "chat", PREFERENCE, "int",
        "skynet/ui/chat/feature.py", default=-1, minimum=-1, maximum=8,
        reset=RESET_DEFAULT, ui_surface="Chat",
        notes="Loaded transcripts retained; -1 keeps them until restart.",
    ),
    SettingSpec(
        "chat_view_cache_size", "chat", PREFERENCE, "int",
        "skynet/ui/chat/render.py", default=3, minimum=0, maximum=3,
        reset=RESET_DEFAULT, ui_surface="Chat",
        notes="Detached rendered chat views retained for fast switching.",
    ),
    SettingSpec(
        "chat_initial_messages", "chat", PREFERENCE, "int",
        "skynet/ui/chat/pagination.py", default=12, minimum=6, maximum=48,
        reset=RESET_DEFAULT, ui_surface="Chat",
        notes="Cards materialized when a conversation is opened.",
    ),
    SettingSpec(
        "file_viewer_restore_tabs", "chat", PREFERENCE, "bool",
        "skynet/ui/file_viewer/feature.py", default=True,
        reset=RESET_DEFAULT, ui_surface="Chat",
        notes="Restore the previous File Viewer tab set on first open.",
    ),
    SettingSpec(
        "file_viewer_wrap", "chat", PREFERENCE, "bool",
        "skynet/ui/file_viewer/feature.py", default=False,
        reset=RESET_DEFAULT, ui_surface="Chat",
        notes="Wrap long lines by default in new File Viewer tabs.",
    ),
    SettingSpec(
        "file_viewer_font_size", "chat", PREFERENCE, "int",
        "skynet/ui/file_viewer/feature.py", default=10, minimum=6, maximum=48,
        reset=RESET_DEFAULT, ui_surface="Chat",
        notes="Default font size for new File Viewer tabs.",
    ),
    SettingSpec(
        "file_viewer_recent_limit", "chat", PREFERENCE, "int",
        "skynet/ui/file_viewer/feature.py", default=10, minimum=5, maximum=20,
        reset=RESET_DEFAULT, ui_surface="Chat",
        notes="Number of recent files kept in the File Viewer menu.",
    ),
    SettingSpec(
        "file_viewer_memory_limit", "chat", PREFERENCE, "int",
        "skynet/ui/file_viewer/feature.py", default=32, minimum=8, maximum=256,
        reset=RESET_DEFAULT, ui_surface="Chat",
        notes="Approximate MiB of loaded File Viewer tab content kept in memory.",
    ),
    SettingSpec(
        "chat_release_when_hidden", "chat", PREFERENCE, "bool",
        "skynet/app/window.py", default=False, reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Release inactive transcripts and cached views when minimized.",
    ),
    SettingSpec(
        "chat_output_motion", "animations", PREFERENCE, "str",
        "skynet/ui/settings/animations_page.py", default="fade", reset=RESET_DEFAULT,
        ui_surface="Animations",
        notes="Response motion preset: off or a motion id; themes never pick motion.",
    ),
    SettingSpec(
        "chat_output_motion_intensity", "animations", PREFERENCE, "str",
        "skynet/ui/settings/animations_page.py", default="ultra_low", reset=RESET_DEFAULT,
        ui_surface="Animations",
        notes="Response motion intensity: ultra low, low, medium, high, ultra high, or max.",
    ),
    SettingSpec(
        "chat_output_motion_pace", "animations", PREFERENCE, "str",
        "skynet/ui/settings/animations_page.py", default="balanced",
        reset=RESET_DEFAULT, ui_surface="Animations",
        notes="Response motion pace: calm, balanced, or quick.",
    ),
    SettingSpec(
        "chat_output_motion_stream", "animations", PREFERENCE, "str",
        "skynet/ui/settings/animations_page.py", default="match",
        reset=RESET_DEFAULT, ui_surface="Animations",
        notes="Streaming append behavior: match the flow, soft, or off.",
    ),
    SettingSpec(
        "chat_output_highlight", "animations", PREFERENCE, "str",
        "skynet/ui/settings/animations_page.py", default="none", reset=RESET_DEFAULT,
        ui_surface="Animations",
        notes="Highlight overlay applied over the selected text motion.",
    ),
    SettingSpec(
        "chat_output_highlight_color", "animations", PREFERENCE, "str",
        "skynet/ui/settings/animations_page.py", default="accent",
        reset=RESET_DEFAULT, ui_surface="Animations",
        notes="Highlight color: accent, white, black, or a hex color.",
    ),
    SettingSpec(
        "chat_output_highlight_strength", "animations", PREFERENCE, "int",
        "skynet/ui/settings/animations_page.py", default=100,
        minimum=0, maximum=100, reset=RESET_DEFAULT,
        ui_surface="Animations",
        notes="Highlight opacity and brightness, 0-100.",
    ),
    SettingSpec(
        "chat_output_glyph_effect", "animations", PREFERENCE, "str",
        "skynet/ui/settings/animations_page.py", default="none",
        reset=RESET_DEFAULT, ui_surface="Animations",
        notes="Incoming glyph color effect: none, tint, glow, or gradient.",
    ),
    SettingSpec(
        "chat_output_glyph_color", "animations", PREFERENCE, "str",
        "skynet/ui/settings/animations_page.py", default="accent",
        reset=RESET_DEFAULT, ui_surface="Animations",
        notes="Glyph color: accent, white, black, or a hex color.",
    ),
    SettingSpec(
        "composer_typing_glow", "animations", PREFERENCE, "bool",
        "skynet/ui/settings/animations_page.py", default=True,
        reset=RESET_DEFAULT, ui_surface="Animations",
        notes="Animate the composer border glow on typing (50%) and submit (100%).",
    ),
    SettingSpec(
        "composer_glow_style", "animations", PREFERENCE, "str",
        "skynet/ui/settings/animations_page.py", default="perimeter",
        reset=RESET_DEFAULT, ui_surface="Animations",
        notes="Composer glow style: off, perimeter, halo, or sweep.",
    ),
    SettingSpec(
        "thinking", "chat", PREFERENCE, "bool", "skynet/ui/settings/feature.py",
        default=True, reset=RESET_DEFAULT, ui_surface="Chat",
        notes="The chat composer also exposes a thinking toggle; Phase 2 unifies it.",
    ),
    SettingSpec(
        "temperature", "chat", PREFERENCE, "float", "skynet/ui/settings/feature.py",
        default=0.7, minimum=0.0, maximum=2.0, reset=RESET_DEFAULT,
        ui_surface="Chat",
    ),
    SettingSpec(
        "default_chat_connection_id", "chat", PREFERENCE, "str",
        "skynet/ui/workspace/feature.py", default="", reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Connection removal also clears this key; Phase 2 routes that through the owner.",
    ),
    SettingSpec(
        "default_chat_model", "chat", PREFERENCE, "str",
        "skynet/ui/workspace/feature.py", default="", reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Connection and model removal also clear this key; Phase 2 routes that through the owner.",
    ),
    SettingSpec(
        "default_system_prompt_id", "chat", PREFERENCE, "str",
        "skynet/ui/agent/feature.py", default="", reset=RESET_DEFAULT,
        ui_surface="Chat",
    ),
    SettingSpec(
        "history_sort", "chat", PREFERENCE, "str", "skynet/ui/history/feature.py",
        default="newest", reset=RESET_DEFAULT, ui_surface="Chat",
        notes="Currently edited on the History page; Phase 1 may move the control.",
    ),
    SettingSpec(
        "send_key", "chat", PREFERENCE, "str", "skynet/ui/settings/feature.py",
        default="enter", reset=RESET_DEFAULT, ui_surface="General",
        notes="Enter submits the composer; Ctrl+Enter requires the modifier.",
    ),
    # Speech input.  Disabled by default so no microphone is offered and no
    # capture device, model, or network client is touched until enabled.
    SettingSpec(
        "speech_enabled", "speech", PREFERENCE, "bool",
        "skynet/ui/settings/speech_page.py", default=False, reset=RESET_DEFAULT,
        ui_surface="Speech",
        notes="Master switch for composer dictation; hides the mic when off.",
    ),
    SettingSpec(
        "speech_provider", "speech", PREFERENCE, "str",
        "skynet/ui/settings/speech_page.py", default="google",
        reset=RESET_DEFAULT, ui_surface="Speech",
        notes="Speech backend: google, openai, or local.",
    ),
    SettingSpec(
        "speech_connection_id", "speech", PREFERENCE, "str",
        "skynet/ui/settings/speech_page.py", default="", reset=RESET_DEFAULT,
        ui_surface="Speech",
        notes="Existing connection supplying the endpoint and keyring-backed key.",
    ),
    SettingSpec(
        "speech_model", "speech", PREFERENCE, "str",
        "skynet/ui/settings/speech_page.py",
        default="gemini-transcribe-live-1",
        reset=RESET_DEFAULT, ui_surface="Speech",
        notes="Provider-scoped model; live streaming models reduce dictation latency.",
    ),
    SettingSpec(
        "speech_dynamic_correct", "speech", PREFERENCE, "bool",
        "skynet/ui/settings/speech_page.py", default=True,
        reset=RESET_DEFAULT, ui_surface="Speech",
        notes="Strip fillers; cloud providers also resolve self-corrections and fix punctuation.",
    ),
    SettingSpec(
        "speech_final_pass", "speech", PREFERENCE, "bool",
        "skynet/ui/settings/speech_page.py", default=False,
        reset=RESET_DEFAULT, ui_surface="Speech",
        notes="Re-run completed live cloud dictation with the standard model.",
    ),
    SettingSpec(
        "speech_local_streaming", "speech", PREFERENCE, "bool",
        "skynet/ui/settings/speech_page.py", default=True,
        reset=RESET_DEFAULT, ui_surface="Speech",
        notes="Use VAD-segmented incremental local Whisper decoding.",
    ),
    SettingSpec(
        "speech_local_model", "speech", PREFERENCE, "str",
        "skynet/ui/settings/speech_page.py", default="base",
        reset=RESET_DEFAULT, ui_surface="Speech",
        notes="faster-whisper model size used by the local provider.",
    ),
    SettingSpec(
        "speech_input_device", "speech", PREFERENCE, "str",
        "skynet/ui/settings/speech_page.py", default="",
        reset=RESET_DEFAULT, ui_surface="Speech",
        notes="Stable Qt input-device key; empty uses the system default.",
    ),
    SettingSpec(
        "start_minimized", "general", PREFERENCE, "bool",
        "skynet/ui/settings/feature.py", default=False, reset=RESET_DEFAULT,
        ui_surface="General",
    ),
    SettingSpec(
        "close_to_tray", "general", PREFERENCE, "bool",
        "skynet/ui/settings/feature.py", default=False, reset=RESET_DEFAULT,
        ui_surface="General",
    ),
    SettingSpec(
        "fetch_account_usage", "general", PREFERENCE, "bool",
        "skynet/ui/settings/feature.py", default=False, reset=RESET_DEFAULT,
        ui_surface="General",
    ),
    SettingSpec(
        "language", "general", PREFERENCE, "str",
        "skynet/ui/settings/feature.py", default="", reset=RESET_DEFAULT,
        ui_surface="General",
        notes="Empty follows the system locale.",
    ),
    # Notifications.
    SettingSpec(
        "desktop_notifications", "notifications", PREFERENCE, "bool",
        "skynet/ui/product/feature.py", default=True, reset=RESET_DEFAULT,
        ui_surface="Notifications",
    ),
    SettingSpec(
        "input_notifications", "notifications", PREFERENCE, "bool",
        "skynet/ui/product/feature.py", default=False, reset=RESET_DEFAULT,
        ui_surface="Notifications",
    ),
    SettingSpec(
        "notification_events", "notifications", PREFERENCE, "dict",
        "skynet/ui/product/feature.py", reset=RESET_DEFAULT,
        ui_surface="Notifications",
        notes="Missing variants use the notification policy default.",
    ),
    SettingSpec(
        "notification_quiet_hours", "notifications", PREFERENCE, "dict",
        "skynet/ui/product/feature.py", reset=RESET_DEFAULT,
        ui_surface="Notifications",
        notes="Local-time window; an empty mapping means disabled.",
    ),
    SettingSpec(
        "notification_sound", "notifications", PREFERENCE, "bool",
        "skynet/ui/product/feature.py", default=False, reset=RESET_DEFAULT,
        ui_surface="Notifications",
    ),
    # Agent, permissions, prompts, and state files.
    SettingSpec(
        "project_tools_enabled", "agent", PREFERENCE, "bool",
        "skynet/ui/agent/feature.py", default=True, reset=RESET_DEFAULT,
        ui_surface="Agent",
    ),
    SettingSpec(
        "agent_tool_policy", "agent", PREFERENCE, "dict",
        "skynet/ui/agent/feature.py", reset=RESET_DEFAULT,
        ui_surface="Agent",
        notes="The Permissions and Tools sub-tabs edit nested policy keys.",
    ),
    SettingSpec(
        "approval_allowlist", "agent", PREFERENCE, "dict",
        "skynet/ui/agent/feature.py", reset=RESET_DEFAULT,
        ui_surface="Agent",
        notes="Approval-time rule creation also writes this key; Phase 2 routes it through the owner.",
    ),
    SettingSpec(
        "tool_prompt_builder", "agent", PREFERENCE, "dict",
        "skynet/ui/agent/feature.py", reset=RESET_DEFAULT,
        ui_surface="Agent",
    ),
    SettingSpec(
        "agent_state_enabled", "agent", PREFERENCE, "dict",
        "skynet/ui/agent/feature.py", reset=RESET_DEFAULT,
        ui_surface="Agent",
    ),
    SettingSpec(
        "system_prompts", "agent", CONTENT, "list", "skynet/ui/agent/feature.py",
        reset=RESET_PRESERVE, ui_surface="Agent",
        notes="User-authored prompts; reset preserves them. Phase 2 moves the duplicate action.",
    ),
    SettingSpec(
        "agent_state_files", "agent", CONTENT, "dict", "skynet/ui/agent/feature.py",
        reset=RESET_PRESERVE, ui_surface="Agent",
        notes="User-authored state files; reset preserves them.",
    ),
    # Workspace and project defaults.
    SettingSpec(
        "default_project_root", "workspace", PREFERENCE, "str",
        "skynet/ui/workspace/feature.py", default="", reset=RESET_DEFAULT,
        ui_surface="Chat",
        notes="Project deletion also clears this key; Phase 2 routes it through the owner.",
    ),
    SettingSpec(
        "recent_project_roots", "workspace", SESSION, "list",
        "skynet/ui/workspace/feature.py", reset=RESET_NONE,
    ),
    SettingSpec(
        "hidden_project_roots", "workspace", SESSION, "list",
        "skynet/ui/workspace/feature.py", reset=RESET_NONE,
        notes="Projects removed from the picker; their conversations stay in history.",
    ),
    SettingSpec(
        "project_preferences", "workspace", SESSION, "dict",
        "skynet/ui/product/feature.py", reset=RESET_NONE,
    ),
    # Data and privacy.
    SettingSpec(
        "save_history", "data", PREFERENCE, "bool", "skynet/ui/settings/feature.py",
        default=True, reset=RESET_DEFAULT, ui_surface="Privacy",
    ),
    SettingSpec(
        "log_level", "data", PREFERENCE, "str", "skynet/ui/settings/feature.py",
        default="INFO", reset=RESET_DEFAULT, ui_surface="Privacy",
    ),
    SettingSpec(
        "log_max_mb", "data", PREFERENCE, "int", "skynet/ui/settings/feature.py",
        default=5, minimum=1, maximum=50, reset=RESET_DEFAULT,
        ui_surface="Privacy",
    ),
    SettingSpec(
        "log_backup_count", "data", PREFERENCE, "int",
        "skynet/ui/settings/feature.py", default=3, minimum=1, maximum=10,
        reset=RESET_DEFAULT, ui_surface="Privacy",
    ),
    SettingSpec(
        "history_search_scope", "data", PREFERENCE, "str",
        "skynet/ui/settings/data_page.py", default="all", reset=RESET_DEFAULT,
        ui_surface="Privacy",
        notes="Search index scope: all, text (no tools), or messages only.",
    ),
    SettingSpec(
        "history_trace_detail", "data", PREFERENCE, "str",
        "skynet/ui/settings/data_page.py", default="compact", reset=RESET_DEFAULT,
        ui_surface="Privacy",
        notes="Persisted execution-trace detail: compact or budgeted.",
    ),
    SettingSpec(
        "history_trace_budget_kb", "data", PREFERENCE, "int",
        "skynet/ui/settings/data_page.py", default=0, minimum=0, maximum=4096,
        reset=RESET_DEFAULT, ui_surface="Privacy",
        notes="Per-response trace budget in KiB; 0 means unlimited.",
    ),
    SettingSpec(
        "history_tool_output_max_kb", "data", PREFERENCE, "int",
        "skynet/ui/settings/data_page.py", default=0, minimum=0, maximum=1024,
        reset=RESET_DEFAULT, ui_surface="Privacy",
        notes="Per-tool-call output cap in KiB; 0 means unlimited.",
    ),
    SettingSpec(
        "history_keep_reasoning", "data", PREFERENCE, "bool",
        "skynet/ui/settings/data_page.py", default=True, reset=RESET_DEFAULT,
        ui_surface="Privacy",
        notes="Persist reasoning text and thinking trace steps.",
    ),
    SettingSpec(
        "history_keep_attachment_text", "data", PREFERENCE, "bool",
        "skynet/ui/settings/data_page.py", default=True, reset=RESET_DEFAULT,
        ui_surface="Privacy",
        notes="Persist attached context-file contents; path metadata remains.",
    ),

    # Models and connections.
    SettingSpec(
        "models_connection_id", "models", PREFERENCE, "str",
        "skynet/ui/connections/feature.py", default="", reset=RESET_DEFAULT,
        ui_surface="Providers",
    ),
    SettingSpec(
        "request_timeout", "models", PREFERENCE, "int",
        "skynet/ui/connections/feature.py", default=180, minimum=0, maximum=900,
        reset=RESET_DEFAULT, ui_surface="Networking",
        notes="Zero disables the request timeout.",
    ),
    SettingSpec(
        "request_retries", "models", PREFERENCE, "int",
        "skynet/ui/connections/feature.py", default=0, minimum=0, maximum=3,
        reset=RESET_DEFAULT, ui_surface="Networking",
        notes="Retries apply only to model discovery, not chat or tool requests.",
    ),
    SettingSpec(
        "proxy_url", "models", PREFERENCE, "str",
        "skynet/ui/connections/feature.py", default="", reset=RESET_DEFAULT,
        ui_surface="Networking",
        notes="HTTP(S) proxy without credentials; empty uses the direct network.",
    ),
    # Window and shell state.
    SettingSpec(
        "window_geometry", "window", SESSION, "list", "skynet/app/window.py",
        reset=RESET_NONE,
    ),
    SettingSpec(
        "window_maximized", "window", SESSION, "bool", "skynet/app/window.py",
        default=False, reset=RESET_NONE,
    ),
    SettingSpec(
        "sidebar_width", "window", SESSION, "int", "skynet/ui/shell/feature.py",
        default=236, minimum=180, maximum=400, reset=RESET_NONE,
    ),
    SettingSpec(
        "sidebar_collapsed", "window", SESSION, "bool", "skynet/ui/shell/feature.py",
        default=False, reset=RESET_NONE,
    ),
    SettingSpec(
        "inspector_geometry", "window", SESSION, "list",
        "skynet/ui/inspector/feature.py", reset=RESET_NONE,
    ),
    SettingSpec(
        "inspector_maximized", "window", SESSION, "bool",
        "skynet/ui/inspector/feature.py", default=False, reset=RESET_NONE,
    ),
    SettingSpec(
        "inspector_tab", "window", SESSION, "str",
        "skynet/ui/inspector/feature.py", default="Activity", reset=RESET_NONE,
    ),
    SettingSpec(
        "inspector_splitters", "window", SESSION, "dict",
        "skynet/ui/inspector/feature.py", reset=RESET_NONE,
    ),
    SettingSpec(
        "inspector_search_size", "window", SESSION, "list",
        "skynet/ui/inspector/search.py", reset=RESET_NONE,
    ),
    SettingSpec(
        "inspector_activity_layout", "window", SESSION, "dict",
        "skynet/ui/inspector/feature.py", reset=RESET_NONE,
    ),
    SettingSpec(
        "file_viewer_geometry", "window", SESSION, "list",
        "skynet/ui/file_viewer/feature.py", reset=RESET_NONE,
    ),
    SettingSpec(
        "file_viewer_maximized", "window", SESSION, "bool",
        "skynet/ui/file_viewer/feature.py", default=False, reset=RESET_NONE,
    ),
    SettingSpec(
        "file_viewer_tab", "window", SESSION, "dict",
        "skynet/ui/file_viewer/feature.py", reset=RESET_NONE,
    ),
    SettingSpec(
        "file_viewer_tabs", "window", SESSION, "list",
        "skynet/ui/file_viewer/feature.py", reset=RESET_NONE,
    ),
    SettingSpec(
        "file_viewer_current", "window", SESSION, "int",
        "skynet/ui/file_viewer/feature.py", default=0, minimum=0,
        maximum=999, reset=RESET_NONE,
    ),
    SettingSpec(
        "file_viewer_recent", "window", SESSION, "list",
        "skynet/ui/file_viewer/feature.py", reset=RESET_NONE,
    ),
    # Recents and session state.
    SettingSpec(
        "recents_collapsed", "session", SESSION, "bool",
        "skynet/ui/history/recents.py", default=False, reset=RESET_NONE,
    ),
    SettingSpec(
        "recents_seeded", "session", SESSION, "bool", "skynet/app/window.py",
        default=False, reset=RESET_NONE,
    ),
    SettingSpec(
        "recent_model_choices", "session", SESSION, "list", "skynet/ui/product/models.py",
        default=[], reset=RESET_DEFAULT,
    ),
    SettingSpec(
        "recent_chat_ids", "session", SESSION, "list", "skynet/storage/recents.py",
        reset=RESET_NONE,
    ),
    SettingSpec(
        "recent_pinned_ids", "session", SESSION, "list", "skynet/storage/recents.py",
        reset=RESET_NONE,
    ),
    SettingSpec(
        "recent_hidden_ids", "session", SESSION, "list", "skynet/storage/recents.py",
        reset=RESET_NONE,
    ),
    SettingSpec(
        "recent_unread_ids", "session", SESSION, "list", "skynet/storage/recents.py",
        reset=RESET_NONE,
    ),
    SettingSpec(
        "last_chat_id", "session", SESSION, "str", "skynet/ui/product/feature.py",
        default="", reset=RESET_NONE,
    ),
    SettingSpec(
        "last_project_root", "session", SESSION, "str", "skynet/ui/product/feature.py",
        default="", reset=RESET_NONE,
    ),
    SettingSpec(
        "chat_drafts", "session", SESSION, "dict", "skynet/ui/product/feature.py",
        reset=RESET_NONE,
    ),
    SettingSpec(
        "context_drafts", "session", SESSION, "dict", "skynet/ui/product/feature.py",
        reset=RESET_NONE,
    ),
    SettingSpec(
        "project_drafts", "session", SESSION, "dict", "skynet/ui/product/feature.py",
        reset=RESET_NONE,
    ),
    SettingSpec(
        "inflight_requests", "session", SESSION, "dict", "skynet/ui/product/feature.py",
        reset=RESET_NONE,
    ),
    # User-authored content that is not a preference.
    SettingSpec(
        "saved_prompts", "agent", CONTENT, "list", "skynet/ui/chat/composer.py",
        reset=RESET_PRESERVE, notes="Composer prompt library; reset preserves it.",
    ),
    SettingSpec(
        "saved_prompts_seeded", "agent", CONTENT, "bool",
        "skynet/ui/chat/composer.py", default=False, reset=RESET_PRESERVE,
        notes="Travels with saved_prompts so a deleted default stays deleted.",
    ),
    SettingSpec(
        "prompt_library", "agent", CONTENT, "list", "skynet/ui/prompts/feature.py",
        reset=RESET_PRESERVE,
        notes="Prompt library page; separate from composer prompts.",
    ),
    SettingSpec(
        "prompt_library_seeded", "agent", CONTENT, "bool",
        "skynet/ui/prompts/feature.py", default=False, reset=RESET_PRESERVE,
        notes="Travels with prompt_library so deleted starters stay deleted.",
    ),
    # Derived state that should eventually leave the settings bucket.
    SettingSpec(
        "written_files_panels", "derived", DERIVED, "dict",
        "skynet/chat/subagent.py", reset=RESET_NONE,
        notes="Normalized by settings/config_settings.py; retained as derived UI state.",
    ),
    SettingSpec(
        "history_search_index_scope", "derived", DERIVED, "str",
        "skynet/storage/history_store.py", default="all", reset=RESET_NONE,
        notes="Scope used to build the persisted search index; compared with history_search_scope.",
    ),
)

SETTING_SPECS: dict[str, SettingSpec] = {spec.key: spec for spec in _SPECS}


def default_for(key: str):
    """Return a fresh default value for ``key``.

    List and dictionary defaults are created per call so callers cannot mutate
    the registry's shared metadata.
    """
    entry = SETTING_SPECS[key]
    if entry.kind == "list":
        return []
    if entry.kind == "dict":
        return {}
    return entry.default


class SettingsValidationError(ValueError):
    """Raised when a value does not match its registered setting kind."""


def coerce(key: str, value):
    """Validate ``value`` for ``key`` and return a normalized copy.

    Raises ``KeyError`` for an unregistered key and
    :class:`SettingsValidationError` for a wrong scalar or container type.
    Numeric bounds are clamped so writers do not duplicate registry ranges.
    """
    entry = SETTING_SPECS.get(key)
    if entry is None:
        raise KeyError(key)
    kind = entry.kind
    if kind == "bool":
        if not isinstance(value, bool):
            raise SettingsValidationError(f"{key} expects a boolean")
        return value
    if kind == "int":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise SettingsValidationError(f"{key} expects an integer")
        if isinstance(value, float) and (
                not math.isfinite(value) or not value.is_integer()):
            raise SettingsValidationError(f"{key} expects an integer")
        value = int(value)
        if entry.minimum is not None:
            value = max(int(entry.minimum), value)
        if entry.maximum is not None:
            value = min(int(entry.maximum), value)
        return value
    if kind == "float":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise SettingsValidationError(f"{key} expects a number")
        try:
            value = float(value)
        except OverflowError as exc:
            raise SettingsValidationError(f"{key} expects a finite number") from exc
        if not math.isfinite(value):
            raise SettingsValidationError(f"{key} expects a finite number")
        if entry.minimum is not None:
            value = max(float(entry.minimum), value)
        if entry.maximum is not None:
            value = min(float(entry.maximum), value)
        return value
    if kind == "str":
        if not isinstance(value, str):
            raise SettingsValidationError(f"{key} expects a string")
        return value
    if kind == "list":
        if not isinstance(value, list):
            raise SettingsValidationError(f"{key} expects a list")
        return list(value)
    if kind == "dict":
        if not isinstance(value, dict):
            raise SettingsValidationError(f"{key} expects a dictionary")
        return dict(value)
    raise SettingsValidationError(f"{key} has unknown kind {kind!r}")

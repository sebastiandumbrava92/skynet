"""Configuration normalization, defaults, and schema bounds.

This module is deliberately free of Qt and of application state. Persisted
shapes remain JSON-compatible dictionaries; these helpers only validate and
bound them. The public normalization API is assembled from focused sibling modules.
"""

from __future__ import annotations

from skynet.settings.config_constants import (
    CONFIG_VERSION as CONFIG_VERSION,
)
from skynet.settings.config_constants import (
    DEFAULT_CONTEXT_LENGTH as DEFAULT_CONTEXT_LENGTH,
)
from skynet.settings.config_constants import (
    DEFAULT_SIDEBAR_WIDTH as DEFAULT_SIDEBAR_WIDTH,
)
from skynet.settings.config_constants import (
    DEFAULT_TEMPERATURE as DEFAULT_TEMPERATURE,
)
from skynet.settings.config_constants import (
    HOSTED_PROVIDERS as HOSTED_PROVIDERS,
)
from skynet.settings.config_constants import (
    LOCALE_PATTERN as LOCALE_PATTERN,
)
from skynet.settings.config_constants import (
    LOG_LEVELS as LOG_LEVELS,
)
from skynet.settings.config_constants import (
    MAX_CONTEXT_FILES as MAX_CONTEXT_FILES,
)
from skynet.settings.config_constants import (
    MAX_EXECUTION_STEP_EVENTS as MAX_EXECUTION_STEP_EVENTS,
)
from skynet.settings.config_constants import (
    MAX_EXECUTION_STEPS as MAX_EXECUTION_STEPS,
)
from skynet.settings.config_constants import (
    MAX_EXECUTION_THINKING_CHARS as MAX_EXECUTION_THINKING_CHARS,
)
from skynet.settings.config_constants import (
    MAX_PROMPT_LIBRARY as MAX_PROMPT_LIBRARY,
)
from skynet.settings.config_constants import (
    MAX_RECOVERY_REQUESTS as MAX_RECOVERY_REQUESTS,
)
from skynet.settings.config_constants import (
    MAX_RECOVERY_TEXT_CHARS as MAX_RECOVERY_TEXT_CHARS,
)
from skynet.settings.config_constants import (
    MAX_SIDEBAR_WIDTH as MAX_SIDEBAR_WIDTH,
)
from skynet.settings.config_constants import (
    MIN_SIDEBAR_WIDTH as MIN_SIDEBAR_WIDTH,
)
from skynet.settings.config_constants import (
    OLLAMA_OPTION_SPECS as OLLAMA_OPTION_SPECS,
)
from skynet.settings.config_constants import (
    SEND_KEYS as SEND_KEYS,
)
from skynet.settings.config_constants import (
    SPEECH_DEFAULT_MODELS as SPEECH_DEFAULT_MODELS,
)
from skynet.settings.config_constants import (
    SPEECH_LOCAL_MODELS as SPEECH_LOCAL_MODELS,
)
from skynet.settings.config_constants import (
    SPEECH_PROVIDERS as SPEECH_PROVIDERS,
)
from skynet.settings.config_content import (
    _cfg_chat as _cfg_chat,
)
from skynet.settings.config_content import (
    _cfg_context_drafts as _cfg_context_drafts,
)
from skynet.settings.config_content import (
    _cfg_context_files as _cfg_context_files,
)
from skynet.settings.config_content import (
    _cfg_draft_files as _cfg_draft_files,
)
from skynet.settings.config_content import (
    _cfg_execution_steps as _cfg_execution_steps,
)
from skynet.settings.config_content import (
    _cfg_inflight_requests as _cfg_inflight_requests,
)
from skynet.settings.config_content import (
    _cfg_message as _cfg_message,
)
from skynet.settings.config_content import (
    _cfg_metrics as _cfg_metrics,
)
from skynet.settings.config_content import (
    _cfg_project_drafts as _cfg_project_drafts,
)
from skynet.settings.config_content import (
    _cfg_protocol_messages as _cfg_protocol_messages,
)
from skynet.settings.config_content import (
    _cfg_subagents as _cfg_subagents,
)
from skynet.settings.config_content import (
    _cfg_text_map as _cfg_text_map,
)
from skynet.settings.config_content import (
    _cfg_tool_events as _cfg_tool_events,
)
from skynet.settings.config_content import (
    _cfg_window_geometry as _cfg_window_geometry,
)
from skynet.settings.config_content import (
    normalize_execution_steps as normalize_execution_steps,
)
from skynet.settings.config_content import (
    normalize_recovery_requests as normalize_recovery_requests,
)
from skynet.settings.config_primitives import (
    _cfg_bool as _cfg_bool,
)
from skynet.settings.config_primitives import (
    _cfg_choice as _cfg_choice,
)
from skynet.settings.config_primitives import (
    _cfg_finite_number as _cfg_finite_number,
)
from skynet.settings.config_primitives import (
    _cfg_http_url as _cfg_http_url,
)
from skynet.settings.config_primitives import (
    _cfg_infer_location as _cfg_infer_location,
)
from skynet.settings.config_primitives import (
    _cfg_integer as _cfg_integer,
)
from skynet.settings.config_primitives import (
    _cfg_number as _cfg_number,
)
from skynet.settings.config_primitives import (
    _cfg_saved_prompts as _cfg_saved_prompts,
)
from skynet.settings.config_primitives import (
    _cfg_text as _cfg_text,
)
from skynet.settings.config_primitives import (
    _cfg_text_list as _cfg_text_list,
)
from skynet.settings.config_primitives import (
    _cfg_unique_id as _cfg_unique_id,
)
from skynet.settings.config_primitives import (
    is_insecure_key_transport as is_insecure_key_transport,
)
from skynet.settings.config_primitives import (
    is_loopback_url as is_loopback_url,
)
from skynet.settings.config_profiles import (
    _cfg_disabled_system_messages as _cfg_disabled_system_messages,
)
from skynet.settings.config_profiles import (
    _cfg_keep_alive as _cfg_keep_alive,
)
from skynet.settings.config_profiles import (
    _cfg_model_metadata as _cfg_model_metadata,
)
from skynet.settings.config_profiles import (
    _cfg_model_settings as _cfg_model_settings,
)
from skynet.settings.config_profiles import (
    _cfg_model_system_messages as _cfg_model_system_messages,
)
from skynet.settings.config_profiles import (
    _cfg_ollama_environment as _cfg_ollama_environment,
)
from skynet.settings.config_profiles import (
    _cfg_ollama_options as _cfg_ollama_options,
)
from skynet.settings.config_profiles import (
    _cfg_profile as _cfg_profile,
)
from skynet.settings.config_profiles import (
    is_ollama_provider as is_ollama_provider,
)
from skynet.settings.config_profiles import (
    is_opencode_agent_provider as is_opencode_agent_provider,
)
from skynet.settings.config_profiles import (
    is_opencode_provider as is_opencode_provider,
)
from skynet.settings.config_profiles import (
    models_endpoint as models_endpoint,
)
from skynet.settings.config_profiles import (
    normalize_config as normalize_config,
)
from skynet.settings.config_profiles import (
    normalize_profile as normalize_profile,
)
from skynet.settings.config_settings import (
    _cfg_agent_state_files as _cfg_agent_state_files,
)
from skynet.settings.config_settings import (
    _cfg_allowlist as _cfg_allowlist,
)
from skynet.settings.config_settings import (
    _cfg_locale as _cfg_locale,
)
from skynet.settings.config_settings import (
    _cfg_notification_events as _cfg_notification_events,
)
from skynet.settings.config_settings import (
    _cfg_project_preferences as _cfg_project_preferences,
)
from skynet.settings.config_settings import (
    _cfg_prompts as _cfg_prompts,
)
from skynet.settings.config_settings import (
    _cfg_quiet_hours as _cfg_quiet_hours,
)
from skynet.settings.config_settings import (
    _cfg_settings as _cfg_settings,
)
from skynet.settings.config_settings import (
    _cfg_tool_policy as _cfg_tool_policy,
)
from skynet.settings.config_settings import (
    _cfg_written_files_panels as _cfg_written_files_panels,
)

# Public aliases for helpers shared with adapters and workers.
cfg_text = _cfg_text
cfg_finite_number = _cfg_finite_number
normalize_http_url = _cfg_http_url
normalize_tool_policy = _cfg_tool_policy

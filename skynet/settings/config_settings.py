"""Normalization for application settings, prompts, and tool policy."""

from __future__ import annotations

from skynet.notifications import NOTIFICATION_EVENT_KEYS
from skynet.platform.appearance import DEFAULT_THEME, normalize_theme_name
from skynet.settings.composer_glow import normalize_composer_glow_style
from skynet.settings.composer_layout import normalize_composer_context_placement
from skynet.settings.config_constants import (
    DEFAULT_SIDEBAR_WIDTH,
    DEFAULT_TEMPERATURE,
    LOCALE_PATTERN,
    LOG_LEVELS,
    MAX_SIDEBAR_WIDTH,
    MIN_SIDEBAR_WIDTH,
    SEND_KEYS,
    SPEECH_DEFAULT_MODELS,
    SPEECH_LOCAL_MODELS,
    SPEECH_PROVIDERS,
)
from skynet.settings.config_content import (
    _cfg_context_drafts,
    _cfg_inflight_requests,
    _cfg_project_drafts,
    _cfg_text_map,
    _cfg_window_geometry,
)
from skynet.settings.config_primitives import (
    _cfg_bool,
    _cfg_choice,
    _cfg_http_url,
    _cfg_integer,
    _cfg_number,
    _cfg_saved_prompts,
    _cfg_text,
    _cfg_text_list,
    _cfg_unique_id,
)
from skynet.settings.motion_color import normalize_motion_color
from skynet.settings.motion_glyph import (
    normalize_glyph_color,
    normalize_glyph_effect,
)
from skynet.settings.motion_highlight import normalize_highlight
from skynet.settings.motion_intensity import normalize_motion_intensity
from skynet.settings.motion_pace import normalize_pace, normalize_stream
from skynet.settings.navigation_style import normalize_turn_minimap_style


def _cfg_prompts(value):
    if not isinstance(value, list):
        # Let the window install built-in defaults when the key is absent or
        # malformed; an explicit empty list still means "no prompts".
        return value
    normalized = []
    seen: set[str] = set()
    for prompt in value:
        if not isinstance(prompt, dict):
            continue
        prompt = dict(prompt)
        prompt["id"] = _cfg_unique_id(prompt.get("id"), seen)
        prompt["name"] = _cfg_text(prompt.get("name"), "Untitled prompt") or "Untitled prompt"
        prompt["content"] = _cfg_text(prompt.get("content"))
        normalized.append(prompt)
    return normalized


def _cfg_prompt_library(value):
    if not isinstance(value, list):
        return []
    prompts = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            continue
        content = _cfg_text(item.get("content")).strip()
        if not content:
            continue
        prompt = {
            "id": _cfg_unique_id(item.get("id"), seen),
            "name": _cfg_text(item.get("name")).strip() or "Untitled prompt",
            "content": content,
        }
        category = _cfg_text(item.get("category")).strip()
        if category:
            prompt["category"] = category
        prompts.append(prompt)
    return prompts


def _cfg_tool_policy(value):
    policy = dict(value) if isinstance(value, dict) else {}
    policy["require_approval"] = _cfg_bool(policy.get("require_approval"), True)
    policy["file_changes"] = _cfg_bool(policy.get("file_changes"), True)
    policy["scoped_edits"] = _cfg_bool(policy.get("scoped_edits"), True)
    policy["commands"] = _cfg_bool(policy.get("commands"), True)
    policy["disabled_tools"] = _cfg_text_list(policy.get("disabled_tools"))
    policy["max_rounds"] = _cfg_integer(policy.get("max_rounds"), 16, 1, 64)
    policy["command_timeout"] = _cfg_integer(policy.get("command_timeout"), 120, 1, 600)
    return policy


def _cfg_agent_state_files(value):
    if not isinstance(value, dict):
        return {}
    normalized = {}
    for filename, content in value.items():
        if not isinstance(filename, str):
            continue
        normalized[filename] = content if isinstance(content, str) else (
            "" if content is None else str(content))
    return normalized


def _cfg_allowlist(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    for project, tools in value.items():
        if isinstance(project, str) and project:
            normalized = _cfg_text_list(tools)
            if normalized:
                result[project] = normalized
    return result


def _cfg_notification_events(value):
    if not isinstance(value, dict):
        return {}
    return {key: flag for key, flag in value.items()
            if key in NOTIFICATION_EVENT_KEYS and isinstance(flag, bool)}


def _cfg_quiet_hours(value):
    if not isinstance(value, dict):
        return {}

    def clock(name, default):
        text = _cfg_text(value.get(name), default).strip()
        try:
            hour_text, minute_text = text.split(":", 1)
            hour, minute = int(hour_text), int(minute_text)
        except (TypeError, ValueError):
            return default
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return f"{hour:02d}:{minute:02d}"
        return default

    return {
        "enabled": _cfg_bool(value.get("enabled"), False),
        "start": clock("start", "22:00"),
        "end": clock("end", "08:00"),
    }


def _cfg_written_files_panels(value):
    if not isinstance(value, dict):
        return {}
    return {
        chat_id: expanded
        for chat_id, expanded in value.items()
        if isinstance(chat_id, str) and chat_id and isinstance(expanded, bool)
    }


def _cfg_locale(value):
    text = _cfg_text(value).strip()
    return text if LOCALE_PATTERN.fullmatch(text) else ""


def _cfg_settings(value):
    value = dict(value) if isinstance(value, dict) else {}
    _cfg_apply_general(value)
    _cfg_apply_speech(value)
    _cfg_apply_recents(value)
    _cfg_apply_connections(value)
    _cfg_apply_appearance(value)
    _cfg_apply_drafts(value)
    return value


def _cfg_apply_speech(value):
    value["speech_enabled"] = _cfg_bool(value.get("speech_enabled"), False)
    provider = _cfg_choice(
        value.get("speech_provider"), set(SPEECH_PROVIDERS), "google")
    value["speech_provider"] = provider
    value["speech_connection_id"] = _cfg_text(
        value.get("speech_connection_id")).strip()
    model = _cfg_text(
        value.get("speech_model"), SPEECH_DEFAULT_MODELS[provider]).strip()
    value["speech_model"] = model or SPEECH_DEFAULT_MODELS[provider]
    value["speech_dynamic_correct"] = _cfg_bool(
        value.get("speech_dynamic_correct"), True)
    value["speech_final_pass"] = _cfg_bool(
        value.get("speech_final_pass"), False)
    value["speech_local_streaming"] = _cfg_bool(
        value.get("speech_local_streaming"), True)
    value["speech_local_model"] = _cfg_choice(
        value.get("speech_local_model"), set(SPEECH_LOCAL_MODELS), "base")
    value["speech_input_device"] = _cfg_text(
        value.get("speech_input_device")).strip()
    # Retired: local transcripts no longer run through an Ollama cleanup model,
    # and dictation no longer exposes language or translation modes.
    value.pop("speech_correction_model", None)
    value.pop("speech_mode", None)
    value.pop("speech_language", None)


def _cfg_apply_general(value):
    value["text_scale"] = _cfg_integer(value.get("text_scale"), 100, 100, 150)
    value["reduced_motion"] = _cfg_bool(value.get("reduced_motion"), False)
    value["appearance_follow_system"] = _cfg_bool(value.get("appearance_follow_system"), False)
    value["font_family"] = _cfg_text(value.get("font_family")).strip()
    value["thinking"] = _cfg_bool(value.get("thinking"), True)
    value["chat_show_written_files"] = _cfg_bool(
        value.get("chat_show_written_files"), True)
    value["chat_written_files_start_collapsed"] = _cfg_bool(
        value.get("chat_written_files_start_collapsed"), False)
    value["chat_show_subagents"] = _cfg_bool(
        value.get("chat_show_subagents"), True)
    value["chat_subagents_start_collapsed"] = _cfg_bool(
        value.get("chat_subagents_start_collapsed"), False)
    value["chat_show_turn_minimap"] = _cfg_bool(
        value.get("chat_show_turn_minimap"), True)
    value["chat_turn_minimap_style"] = normalize_turn_minimap_style(
        value.get("chat_turn_minimap_style"))
    value["composer_context_placement"] = normalize_composer_context_placement(
        value.get("composer_context_placement"))
    value["chat_hide_thinking"] = _cfg_bool(
        value.get("chat_hide_thinking"), True)
    value["chat_hide_tool_calls"] = _cfg_bool(
        value.get("chat_hide_tool_calls"), True)
    value["chat_hide_shell_commands"] = _cfg_bool(
        value.get("chat_hide_shell_commands"), True)
    value["chat_hide_turn_summary"] = _cfg_bool(
        value.get("chat_hide_turn_summary"), True)
    value["chat_truncate_prompts"] = _cfg_bool(
        value.get("chat_truncate_prompts"), True)
    value["chat_collapse_work"] = _cfg_bool(
        value.get("chat_collapse_work"), False)
    value["chat_summarize_actions"] = _cfg_bool(
        value.get("chat_summarize_actions"), True)
    value["chat_summarize_include_thinking"] = _cfg_bool(
        value.get("chat_summarize_include_thinking"), True)
    value["chat_transcript_cache_size"] = _cfg_integer(
        value.get("chat_transcript_cache_size"), 2, 1, 8)
    value["chat_view_cache_size"] = _cfg_integer(
        value.get("chat_view_cache_size"), 1, 0, 3)
    value["chat_initial_messages"] = _cfg_integer(
        value.get("chat_initial_messages"), 12, 6, 48)
    value["file_viewer_restore_tabs"] = _cfg_bool(
        value.get("file_viewer_restore_tabs"), True)
    value["file_viewer_wrap"] = _cfg_bool(
        value.get("file_viewer_wrap"), False)
    value["file_viewer_font_size"] = _cfg_integer(
        value.get("file_viewer_font_size"), 10, 6, 48)
    value["file_viewer_recent_limit"] = _cfg_integer(
        value.get("file_viewer_recent_limit"), 10, 5, 20)
    value["file_viewer_memory_limit"] = _cfg_integer(
        value.get("file_viewer_memory_limit"), 32, 8, 256)
    value["chat_release_when_hidden"] = _cfg_bool(
        value.get("chat_release_when_hidden"), False)
    value["presentation_style"] = (
        _cfg_text(value.get("presentation_style"), "capsule").strip().casefold()
        or "capsule")
    value["motion_level"] = _cfg_choice(
        value.get("motion_level"), {"full", "subtle", "off"}, "full")
    value["chat_output_motion"] = (
        _cfg_text(value.get("chat_output_motion"), "fade").strip().casefold()
        or "fade")
    value["chat_output_motion_intensity"] = normalize_motion_intensity(
        value.get("chat_output_motion_intensity"))
    value["chat_output_motion_pace"] = normalize_pace(
        value.get("chat_output_motion_pace"))
    value["chat_output_motion_stream"] = normalize_stream(
        value.get("chat_output_motion_stream"))
    value["chat_output_highlight"] = normalize_highlight(
        value.get("chat_output_highlight"))
    value["chat_output_highlight_color"] = normalize_motion_color(
        value.get("chat_output_highlight_color"))
    value["chat_output_highlight_strength"] = _cfg_integer(
        value.get("chat_output_highlight_strength"), 100, 0, 100)
    value["chat_output_glyph_effect"] = normalize_glyph_effect(
        value.get("chat_output_glyph_effect"))
    value["chat_output_glyph_color"] = normalize_glyph_color(
        value.get("chat_output_glyph_color"))
    value["composer_typing_glow"] = _cfg_bool(
        value.get("composer_typing_glow"), True)
    value["composer_glow_style"] = normalize_composer_glow_style(
        value.get("composer_glow_style"))
    value["temperature"] = _cfg_number(value.get("temperature"), DEFAULT_TEMPERATURE, 0.0, 2.0)
    send_key = _cfg_text(value.get("send_key"), "enter").strip().casefold()
    value["send_key"] = send_key if send_key in SEND_KEYS else "enter"
    value["start_minimized"] = _cfg_bool(value.get("start_minimized"), False)
    value["close_to_tray"] = _cfg_bool(value.get("close_to_tray"), False)
    value["keep_awake_while_running"] = _cfg_bool(
        value.get("keep_awake_while_running"), True)
    value["fetch_account_usage"] = _cfg_bool(value.get("fetch_account_usage"), False)
    value["language"] = _cfg_locale(value.get("language"))
    value["save_history"] = _cfg_bool(value.get("save_history"), True)
    value["history_search_scope"] = _cfg_choice(
        value.get("history_search_scope"), {"all", "text", "messages"}, "all")
    value["history_search_index_scope"] = _cfg_choice(
        value.get("history_search_index_scope"), {"all", "text", "messages"}, "all")
    value["history_trace_detail"] = _cfg_choice(
        value.get("history_trace_detail"), {"compact", "budgeted"}, "compact")
    value["history_trace_budget_kb"] = _cfg_integer(
        value.get("history_trace_budget_kb"), 0, 0, 4096)
    value["history_tool_output_max_kb"] = _cfg_integer(
        value.get("history_tool_output_max_kb"), 0, 0, 1024)
    value["history_keep_reasoning"] = _cfg_bool(
        value.get("history_keep_reasoning"), True)
    value["history_keep_attachment_text"] = _cfg_bool(
        value.get("history_keep_attachment_text"), True)
    log_level = _cfg_text(value.get("log_level"), "INFO").strip().upper()
    value["log_level"] = log_level if log_level in LOG_LEVELS else "INFO"
    value["log_max_mb"] = _cfg_integer(value.get("log_max_mb"), 5, 1, 50)
    value["log_backup_count"] = _cfg_integer(value.get("log_backup_count"), 3, 1, 10)
    value["project_tools_enabled"] = _cfg_bool(value.get("project_tools_enabled"), True)


def _cfg_apply_recents(value):
    value["default_project_root"] = _cfg_text(value.get("default_project_root"))
    value["recent_project_roots"] = _cfg_text_list(value.get("recent_project_roots"), 12)
    value["hidden_project_roots"] = _cfg_text_list(
        value.get("hidden_project_roots"), 100)
    choices = value.get("recent_model_choices", [])
    value["recent_model_choices"] = []
    for choice in choices if isinstance(choices, list) else []:
        if not isinstance(choice, dict):
            continue
        item = {"connection_id": _cfg_text(choice.get("connection_id")),
                "model": _cfg_text(choice.get("model"))}
        if all(item.values()) and item not in value["recent_model_choices"]:
            value["recent_model_choices"].append(item)
        if len(value["recent_model_choices"]) >= 8:
            break
    value["recent_chat_ids"] = _cfg_text_list(value.get("recent_chat_ids"), 24)
    value["recent_pinned_ids"] = _cfg_text_list(value.get("recent_pinned_ids"), 24)
    value["recent_hidden_ids"] = _cfg_text_list(value.get("recent_hidden_ids"), 24)
    value["recent_unread_ids"] = _cfg_text_list(value.get("recent_unread_ids"), 24)
    value["recents_collapsed"] = _cfg_bool(value.get("recents_collapsed"), False)
    value["recents_seeded"] = _cfg_bool(value.get("recents_seeded"), False)
    value["sidebar_width"] = _cfg_integer(value.get("sidebar_width"), DEFAULT_SIDEBAR_WIDTH,
                                         MIN_SIDEBAR_WIDTH, MAX_SIDEBAR_WIDTH)


def _cfg_apply_connections(value):
    value["models_connection_id"] = _cfg_text(value.get("models_connection_id"))
    value["request_timeout"] = _cfg_integer(value.get("request_timeout"), 180, 0, 900)
    value["request_retries"] = _cfg_integer(value.get("request_retries"), 0, 0, 3)
    value["proxy_url"] = _cfg_http_url(value.get("proxy_url"))
    value["default_chat_connection_id"] = _cfg_text(value.get("default_chat_connection_id"))
    value["default_chat_model"] = _cfg_text(value.get("default_chat_model"))
    value["default_system_prompt_id"] = _cfg_text(value.get("default_system_prompt_id"))
    value["last_chat_id"] = _cfg_text(value.get("last_chat_id"))
    value["last_project_root"] = _cfg_text(value.get("last_project_root"))


def _cfg_int_list(value, length):
    if not isinstance(value, (list, tuple)) or len(value) != length:
        return None
    try:
        values = [int(item) for item in value]
    except (TypeError, ValueError):
        return None
    return values if all(item >= 0 for item in values) else None


def _cfg_inspector_splitters(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    for key in ("activity", "changes"):
        values = _cfg_int_list(value.get(key), 2)
        if values is not None and sum(values) > 0:
            result[key] = values
    return result


def _cfg_inspector_activity_layout(value):
    if not isinstance(value, dict):
        return {}
    result: dict[str, object] = {}
    widths = _cfg_int_list(value.get("widths"), 4)
    if widths is not None:
        result["widths"] = widths
    for key in ("wrap", "output_wrap"):
        if key in value:
            result[key] = _cfg_bool(value.get(key), False)
    return result


def _cfg_file_viewer_tab(value):
    if not isinstance(value, dict):
        return {}
    result: dict[str, object] = {}
    mode = _cfg_text(value.get("mode"), "file")
    result["mode"] = "changes" if mode == "changes" else "file"
    result["wrap"] = _cfg_bool(value.get("wrap"), False)
    result["highlight"] = _cfg_bool(value.get("highlight"), True)
    result["side_by_side"] = _cfg_bool(value.get("side_by_side"), False)
    result["word_diff"] = _cfg_bool(value.get("word_diff"), True)
    result["more_context"] = _cfg_bool(value.get("more_context"), False)
    result["ignore_ws"] = _cfg_bool(value.get("ignore_ws"), False)
    result["all_context"] = _cfg_bool(value.get("all_context"), False)
    result["find_case"] = _cfg_bool(value.get("find_case"), False)
    result["find_word"] = _cfg_bool(value.get("find_word"), False)
    result["find_regex"] = _cfg_bool(value.get("find_regex"), False)
    result["font_size"] = _cfg_integer(value.get("font_size"), 10, 6, 48)
    sizes = _cfg_int_list(value.get("splitter"), 2)
    if sizes is not None and sum(sizes) > 0:
        result["splitter"] = sizes
    return result


def _cfg_file_viewer_tabs(value):
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if not isinstance(item, dict):
            continue
        absolute_path = _cfg_text(item.get("absolute_path"), "")
        path = _cfg_text(item.get("path"), "")
        if not absolute_path and not path:
            continue
        entry = _cfg_file_viewer_tab(item)
        entry.update({
            "absolute_path": absolute_path,
            "path": path,
            "chat_id": _cfg_text(item.get("chat_id"), ""),
            "revision": _cfg_text(item.get("revision"), ""),
            "find_query": _cfg_text(item.get("find_query"), ""),
            "text_scroll": _cfg_integer(item.get("text_scroll"), 0, 0, 10_000_000),
            "diff_scroll": _cfg_integer(item.get("diff_scroll"), 0, 0, 10_000_000),
            "change_index": _cfg_integer(item.get("change_index"), 0, 0, 10_000),
        })
        result.append(entry)
    return result


def _cfg_file_viewer_recent(value):
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if not isinstance(item, dict):
            continue
        absolute_path = _cfg_text(item.get("absolute_path"), "")
        path = _cfg_text(item.get("path"), "")
        if not absolute_path and not path:
            continue
        result.append({
            "absolute_path": absolute_path,
            "path": path,
            "chat_id": _cfg_text(item.get("chat_id"), ""),
        })
    return result


def _cfg_apply_appearance(value):
    appearance = _cfg_text(value.get("appearance"), DEFAULT_THEME)
    value["appearance"] = normalize_theme_name(appearance)
    # Retired: the brain mark is fixed. Drop legacy brand selections.
    value.pop("brand_icon", None)
    sort = _cfg_text(value.get("history_sort"), "newest")
    value["history_sort"] = sort if sort in ("newest", "oldest", "title") else "newest"
    value["desktop_notifications"] = _cfg_bool(value.get("desktop_notifications"), True)
    value["input_notifications"] = _cfg_bool(value.get("input_notifications"), False)
    value["notification_events"] = _cfg_notification_events(value.get("notification_events"))
    value["notification_quiet_hours"] = _cfg_quiet_hours(
        value.get("notification_quiet_hours"))
    value["notification_sound"] = _cfg_bool(value.get("notification_sound"), False)
    value["sidebar_collapsed"] = _cfg_bool(value.get("sidebar_collapsed"), False)
    value["window_maximized"] = _cfg_bool(value.get("window_maximized"), False)
    geometry = _cfg_window_geometry(value.get("window_geometry"))
    if geometry is None:
        value.pop("window_geometry", None)
    else:
        value["window_geometry"] = geometry
    value["inspector_geometry"] = _cfg_window_geometry(
        value.get("inspector_geometry")) or []
    inspector_tab = _cfg_text(value.get("inspector_tab"), "Activity").strip()
    value["inspector_tab"] = (
        inspector_tab if inspector_tab in (
            "Activity", "Shell", "Graph", "Subagents", "Trace", "Request",
            "Context", "Files")
        else "Activity")
    value["inspector_maximized"] = _cfg_bool(
        value.get("inspector_maximized"), False)
    value["inspector_splitters"] = _cfg_inspector_splitters(
        value.get("inspector_splitters"))
    value["inspector_search_size"] = _cfg_int_list(
        value.get("inspector_search_size"), 2) or []
    value["inspector_activity_layout"] = _cfg_inspector_activity_layout(
        value.get("inspector_activity_layout"))
    value["file_viewer_geometry"] = _cfg_window_geometry(
        value.get("file_viewer_geometry")) or []
    value["file_viewer_maximized"] = _cfg_bool(
        value.get("file_viewer_maximized"), False)
    value["file_viewer_tab"] = _cfg_file_viewer_tab(
        value.get("file_viewer_tab"))
    value["file_viewer_tabs"] = _cfg_file_viewer_tabs(
        value.get("file_viewer_tabs"))
    value["file_viewer_current"] = _cfg_integer(
        value.get("file_viewer_current"), 0, 0, 999)
    value["file_viewer_recent"] = _cfg_file_viewer_recent(
        value.get("file_viewer_recent"))


def _cfg_apply_drafts(value):
    value["chat_drafts"] = _cfg_text_map(value.get("chat_drafts"))
    value["context_drafts"] = _cfg_context_drafts(value.get("context_drafts"))
    value["project_drafts"] = _cfg_project_drafts(value.get("project_drafts"))
    value["project_preferences"] = _cfg_project_preferences(value.get("project_preferences"))
    value["written_files_panels"] = _cfg_written_files_panels(
        value.get("written_files_panels"))
    value["inflight_requests"] = _cfg_inflight_requests(value.get("inflight_requests"))
    value["saved_prompts"] = _cfg_saved_prompts(value.get("saved_prompts"))
    value["saved_prompts_seeded"] = _cfg_bool(
        value.get("saved_prompts_seeded"), False)
    value["prompt_library"] = _cfg_prompt_library(value.get("prompt_library"))
    value["prompt_library_seeded"] = _cfg_bool(
        value.get("prompt_library_seeded"), False)
    if "system_prompts" in value:
        value["system_prompts"] = _cfg_prompts(value.get("system_prompts"))
    if "agent_tool_policy" in value:
        value["agent_tool_policy"] = _cfg_tool_policy(value.get("agent_tool_policy"))
    value["approval_allowlist"] = _cfg_allowlist(value.get("approval_allowlist"))
    builder = value.get("tool_prompt_builder")
    if isinstance(builder, dict):
        value["tool_prompt_builder"] = {key: _cfg_text(builder.get(key)) for key in ("name", "instructions")}
        if "draft" in builder:
            value["tool_prompt_builder"]["draft"] = _cfg_text(builder["draft"])
        for key in ("workflow", "files", "approval", "limits", "schemas"):
            value["tool_prompt_builder"][key] = _cfg_bool(builder.get(key), key != "schemas")
    else:
        value["tool_prompt_builder"] = {}
    enabled = value.get("agent_state_enabled")
    value["agent_state_enabled"] = {name: flag is True for name, flag in enabled.items()
                                    if isinstance(name, str)} if isinstance(enabled, dict) else {}
    if "agent_state_files" in value:
        value["agent_state_files"] = _cfg_agent_state_files(value.get("agent_state_files"))


def _cfg_project_preferences(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    for root, preference in value.items():
        if not isinstance(root, str) or not isinstance(preference, dict):
            continue
        item = {key: _cfg_text(preference.get(key))
                for key in ("connection_id", "model", "last_chat_id")
                if key in preference}
        result[root] = item
    return result

"""Normalization for connection profiles and the top-level config document."""

from __future__ import annotations

from skynet.settings.config_constants import (
    CONFIG_VERSION,
    DEFAULT_CONTEXT_LENGTH,
    HOSTED_PROVIDERS,
    LEGACY_PROVIDER_ALIASES,
    OLLAMA_OPTION_SPECS,
)
from skynet.settings.config_content import _cfg_chat
from skynet.settings.config_primitives import (
    _cfg_bool,
    _cfg_finite_number,
    _cfg_http_url,
    _cfg_infer_location,
    _cfg_integer,
    _cfg_text,
    _cfg_text_list,
    _cfg_unique_id,
    is_insecure_key_transport,
)
from skynet.settings.config_settings import _cfg_settings


def _cfg_model_settings(value):
    result: dict = {}
    if not isinstance(value, dict):
        return result
    for model, settings_value in value.items():
        if not isinstance(model, str) or not model or not isinstance(settings_value, dict):
            continue
        item = dict(settings_value)
        if "context_length" in item:
            item["context_length"] = _cfg_integer(item.get("context_length"),
                                                  DEFAULT_CONTEXT_LENGTH, 512, 1048576)
        if "ollama_options" in item:
            item["ollama_options"] = _cfg_ollama_options(item["ollama_options"])
        if "temperature" in item:
            if _cfg_finite_number(item["temperature"]) and 0 <= item["temperature"] <= 2:
                item["temperature"] = float(item["temperature"])
            else:
                item.pop("temperature")
        if "system_prompt" in item:
            item["system_prompt"] = _cfg_text(item["system_prompt"])
        result[model] = item
    return result


def _cfg_model_metadata(value):
    if not isinstance(value, dict):
        return {}
    result: dict = {}
    for model, info in value.items():
        if not isinstance(model, str) or not isinstance(info, dict):
            continue
        info = dict(info)
        if "capabilities" in info and not isinstance(info.get("capabilities"), list):
            info.pop("capabilities", None)
        result[model] = info
    return result


def _cfg_model_system_messages(value):
    if not isinstance(value, dict):
        return {}
    return {model: _cfg_text(content) for model, content in value.items()
            if isinstance(model, str)}


def _cfg_disabled_system_messages(value):
    if not isinstance(value, dict):
        return {}
    return {model: _cfg_bool(disabled, False) for model, disabled in value.items()
            if isinstance(model, str)}


_OLLAMA_OPTION_LIMITS = {
    key: (minimum, maximum)
    for key, _label, minimum, maximum, _step, _default, _help, _local_only
    in OLLAMA_OPTION_SPECS
}


def _cfg_ollama_options(value):
    if not isinstance(value, dict):
        return {}
    result: dict = {}
    for key, option in value.items():
        if key not in _OLLAMA_OPTION_LIMITS or not _cfg_finite_number(option):
            continue
        minimum, maximum = _OLLAMA_OPTION_LIMITS[key]
        if isinstance(minimum, int):
            if isinstance(option, float) and not option.is_integer():
                continue
            option = int(option)
        else:
            option = float(option)
        if minimum <= option <= maximum:
            result[key] = option
    return result


def _cfg_ollama_environment(value):
    if not isinstance(value, dict):
        return {}
    result: dict = {}
    for key, item in value.items():
        if not isinstance(key, str):
            continue
        if isinstance(item, (str, int, float)) and not isinstance(item, bool):
            result[key] = str(item)
    return result


def _cfg_keep_alive(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and _cfg_finite_number(value):
        return int(value) if float(value).is_integer() else value
    if isinstance(value, str) and value in ("5m", "15m", "30m", "1h"):
        return value
    return None


def _cfg_profile(value, seen_ids):
    value = dict(value) if isinstance(value, dict) else {}
    value["id"] = _cfg_unique_id(value.get("id"), seen_ids)
    value["name"] = _cfg_text(value.get("name"), "Unnamed connection") or "Unnamed connection"
    value["url"] = _cfg_http_url(value.get("url"))
    original_provider = _cfg_text(value.get("provider"), "OpenAI-compatible") or "OpenAI-compatible"
    value["provider"] = LEGACY_PROVIDER_ALIASES.get(original_provider, original_provider)
    if value["provider"] != original_provider and value["name"] == original_provider:
        # Upgrade connections created before the provider labels were renamed.
        value["name"] = value["provider"]
    location = _cfg_text(value.get("location")).casefold()
    if value["provider"] in HOSTED_PROVIDERS:
        location = "remote"
    elif value["provider"] == "OpenCode Local":
        location = "local"
    if location not in ("local", "remote"):
        location = _cfg_infer_location(value["url"])
    value["location"] = location
    value["api_key"] = _cfg_text(value.get("api_key"))
    value["allow_insecure_http"] = _cfg_bool(
        value.get("allow_insecure_http"), False)
    if is_insecure_key_transport(value) and not value["allow_insecure_http"]:
        # Never persist a key that would be sent in clear text to a remote
        # host. The connection dialog sets the explicit override after the
        # user confirms the transport warning.
        value["api_key"] = ""
    value["models"] = _cfg_text_list(value.get("models"))
    value["default_model"] = _cfg_text(value.get("default_model"))
    value["selected_model"] = _cfg_text(value.get("selected_model"))
    value["chat_default_model"] = _cfg_text(value.get("chat_default_model"))
    value["model_settings"] = _cfg_model_settings(value.get("model_settings"))
    value["model_metadata"] = _cfg_model_metadata(value.get("model_metadata"))
    value["model_system_messages"] = _cfg_model_system_messages(value.get("model_system_messages"))
    value["disabled_default_system_messages"] = _cfg_disabled_system_messages(
        value.get("disabled_default_system_messages"))
    value["ollama_options"] = _cfg_ollama_options(value.get("ollama_options"))
    value["ollama_keep_alive"] = _cfg_keep_alive(value.get("ollama_keep_alive"))
    value["ollama_server_environment"] = _cfg_ollama_environment(
        value.get("ollama_server_environment"))
    if ((location == "local" and value["provider"] == "Ollama")
            or "context_length" in value):
        value["context_length"] = _cfg_integer(value.get("context_length"),
                                               DEFAULT_CONTEXT_LENGTH, 512, 1048576)
    value["state"] = _cfg_text(value.get("state"), "Not checked")
    value["last_error"] = _cfg_text(value.get("last_error"))
    return value


def normalize_config(data):
    """Return a normalized configuration dict, preserving unknown keys."""
    data = dict(data) if isinstance(data, dict) else {}

    connection_ids: set[str] = set()
    connections = []
    for item in data.get("connections") if isinstance(data.get("connections"), list) else []:
        if isinstance(item, dict):
            connections.append(_cfg_profile(item, connection_ids))
    data["connections"] = connections

    chat_ids: set[str] = set()
    chats = []
    for item in data.get("chats") if isinstance(data.get("chats"), list) else []:
        normalized = _cfg_chat(item, chat_ids)
        if normalized is not None:
            chats.append(normalized)
    data["chats"] = chats

    data["settings"] = _cfg_settings(data.get("settings"))
    data["selected_connection_id"] = _cfg_text(data.get("selected_connection_id"))
    data["version"] = CONFIG_VERSION
    return data


def normalize_profile(value, seen_ids=None):
    """Normalize one connection profile, generating an ID when needed.

    ``seen_ids`` is shared across a batch so duplicate IDs are made unique at
    the persistence boundary as well as on load.
    """
    seen = seen_ids if isinstance(seen_ids, set) else set()
    return _cfg_profile(value, seen)


def is_ollama_provider(profile):
    return isinstance(profile, dict) and profile.get("provider") == "Ollama"


def is_opencode_provider(profile):
    return isinstance(profile, dict) and profile.get("provider") == "OpenCode API"


def is_opencode_agent_provider(profile):
    return isinstance(profile, dict) and profile.get("provider") == "OpenCode Local"


def models_endpoint(profile):
    return "/tags" if is_ollama_provider(profile) else "/models"

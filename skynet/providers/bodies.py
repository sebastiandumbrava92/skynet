"""Provider request-body construction.

Workers own orchestration and stream consumption; this module owns the
provider-specific payload shape. It is deliberately free of Qt and of the
application window so request snapshots stay reproducible in tests.
"""

from skynet.domain import Connection, Message
from skynet.domain.protocol import provider_messages
from skynet.settings import OLLAMA_OPTION_SPECS


def supports_temperature(profile: Connection | dict, model: str) -> bool:
    """Return whether the model metadata permits an explicit temperature."""
    profile = profile.to_dict() if isinstance(profile, Connection) else profile
    info = profile.get("model_metadata", {}).get(model, {})
    if not isinstance(info, dict):
        return True
    opencode = info.get("opencode")
    if not isinstance(opencode, dict):
        return True
    capabilities = opencode.get("capabilities")
    if not isinstance(capabilities, dict):
        return True
    return capabilities.get("temperature") is not False


def ollama_chat_body(profile: Connection | dict, model: str,
                     messages: list[Message] | list[dict], tools=None, *,
                     thinking_enabled=True, temperature=0.7,
                     supports_thinking=True):
    """Build the Ollama /api/chat payload without changing its wire shape.

    ``think`` is a request-level control: Ollama either reasons before
    answering or does not. ``supports_thinking`` is ``True``, ``False``, or
    ``None`` when the endpoint did not publish capability metadata.
    """
    profile = profile.to_dict() if isinstance(profile, Connection) else profile
    options = {"temperature": temperature}
    overrides = dict(profile.get("ollama_options", {}))
    configured = profile.get("model_settings", {}).get(model, {})
    overrides.update(configured.get("ollama_options", {}))
    for key, _label, minimum, maximum, _step, _default, _help, local_only in OLLAMA_OPTION_SPECS:
        value = overrides.get(key)
        if local_only and profile.get("location") != "local":
            continue
        if (isinstance(value, (int, float)) and not isinstance(value, bool)
                and minimum <= value <= maximum):
            options[key] = int(value) if isinstance(minimum, int) else float(value)
    if profile.get("location") == "local":
        options["num_ctx"] = int(profile.get("context_length", 32768))
    body = {
        "model": model,
        "messages": provider_messages(messages, profile["provider"]),
        "stream": True,
        "options": options,
    }
    if supports_thinking is True or (supports_thinking is None and not thinking_enabled):
        body["think"] = thinking_enabled
    # When the model cannot think, or support is unknown while thinking is
    # enabled, omit the field: Ollama rejects ``think: true`` for models
    # without thinking support, and an omitted value lets capable models use
    # their own default instead.
    keep_alive = profile.get("ollama_keep_alive")
    if (profile.get("location") == "local"
            and keep_alive in (-1, 0, "5m", "15m", "30m", "1h")):
        body["keep_alive"] = keep_alive
    if tools:
        body["tools"] = tools
    return body


def openai_chat_body(profile: Connection | dict, model: str,
                     messages: list[Message] | list[dict], tools=None, *,
                     thinking_enabled=True, temperature=0.7,
                     supports_temperature_value=None):
    """Build a Chat Completions payload for every compatible provider."""
    profile = profile.to_dict() if isinstance(profile, Connection) else profile
    body = {
        "model": model,
        "messages": provider_messages(messages, profile["provider"]),
        "stream": True,
    }
    if supports_temperature_value is None:
        supports_temperature_value = supports_temperature(profile, model)
    if supports_temperature_value:
        body["temperature"] = temperature
    provider = profile["provider"]
    if provider == "DeepSeek":
        body["thinking"] = {"type": "enabled" if thinking_enabled else "disabled"}
    if provider == "Google Gemini" and thinking_enabled:
        # ``extra_body`` is an OpenAI SDK-only wrapper. Direct JSON requests
        # must place its contents at the top level.
        body["google"] = {"thinking_config": {"include_thoughts": True}}
    if body.get("stream"):
        body["stream_options"] = {"include_usage": True}
    if tools:
        body["tools"] = tools
    return body

"""Canonical tool-call history conversion for each provider family."""

import pytest

from skynet.domain import Message
from skynet.domain.protocol import assistant_message, provider_messages


def _assistant(**extra):
    return Message.from_dict({"role": "assistant", "content": "", **extra})


def test_assistant_message_includes_reasoning_and_normalizes_arguments():
    message = _assistant(
        thinking="because",
        tool_calls=[{
            "id": "call_1",
            "function": {"name": "read_file", "arguments": {"path": "a.txt"}},
        }],
    )

    out = assistant_message(message)

    assert out["reasoning_content"] == "because"
    assert out["tool_calls"] == [{
        "id": "call_1",
        "type": "function",
        "function": {"name": "read_file", "arguments": '{"path": "a.txt"}'},
    }]


def test_assistant_message_rejects_more_than_sixteen_calls():
    calls = [{"id": f"call_{index}", "function": {"name": "x"}} for index in range(17)]

    with pytest.raises(ValueError, match="too many tools"):
        assistant_message(_assistant(tool_calls=calls))


def test_assistant_message_rejects_duplicate_ids():
    call = {"id": "same", "function": {"name": "x"}}

    with pytest.raises(ValueError, match="duplicate"):
        assistant_message(_assistant(tool_calls=[call, dict(call)]))


def test_ollama_preserves_thinking_and_parses_tool_arguments():
    message = _assistant(
        thinking="plan",
        tool_calls=[{
            "id": "call_1",
            "function": {"name": "read_file", "arguments": '{"path": "a.txt"}'},
        }],
    )

    out = provider_messages([message], "Ollama")[0]

    assert out["thinking"] == "plan"
    assert out["tool_calls"][0]["function"]["arguments"] == {"path": "a.txt"}
    assert out["tool_calls"][0]["function"]["index"] == 0


def test_openai_keeps_string_arguments_and_drops_gemini_extras():
    message = _assistant(tool_calls=[{
        "id": "call_1",
        "function": {"name": "read_file", "arguments": '{"path": "a.txt"}'},
        "extra_content": {"google": True},
    }])

    out = provider_messages([message], "OpenAI-compatible")[0]

    assert out["tool_calls"][0]["function"]["arguments"] == '{"path": "a.txt"}'
    assert "extra_content" not in out["tool_calls"][0]


def test_gemini_and_deepseek_keep_their_provider_specific_fields():
    message = _assistant(
        thinking="why",
        tool_calls=[{
            "id": "call_1",
            "function": {"name": "read_file", "arguments": "{}"},
            "extra_content": {"google": True},
        }],
    )

    gemini = provider_messages([message], "Google Gemini")[0]
    deepseek = provider_messages([message], "DeepSeek")[0]

    assert gemini["tool_calls"][0]["extra_content"] == {"google": True}
    assert deepseek["reasoning_content"] == "why"
    assert "reasoning_content" not in gemini


def test_tool_results_use_provider_specific_identifiers():
    tool = Message.from_dict({
        "role": "tool",
        "content": "done",
        "name": "read_file",
        "tool_call_id": "call_1",
    })

    assert provider_messages([tool], "Ollama")[0]["tool_name"] == "read_file"
    assert provider_messages([tool], "OpenAI-compatible")[0]["tool_call_id"] == "call_1"

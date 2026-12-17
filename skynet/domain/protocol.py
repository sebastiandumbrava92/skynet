"""Canonical tool-call history shared by native Ollama and Chat Completions."""
import json
import uuid
from copy import deepcopy

from skynet.domain import Message


def _record(message):
    return message if isinstance(message, Message) else Message.from_dict(message)


def assistant_message(message):
    record = _record(message)
    result: dict = {'role': 'assistant', 'content': record.content or ''}
    reasoning = record.extra.get('reasoning_content') or record.thinking
    if reasoning:
        result['reasoning_content'] = reasoning
    extra_content = record.extra.get('extra_content')
    if isinstance(extra_content, dict):
        result['extra_content'] = deepcopy(extra_content)
    calls = record.extra.get('tool_calls') or []
    if len(calls) > 16:
        raise ValueError('Model requested too many tools in one turn (maximum 16).')
    if calls:
        result['tool_calls'] = []
        ids = set()
        for call in calls:
            if not isinstance(call, dict):
                continue
            raw_fn = call.get('function')
            fn = raw_fn if isinstance(raw_fn, dict) else {}
            arguments = fn.get('arguments', {})
            if not isinstance(arguments, str):
                arguments = json.dumps(arguments, ensure_ascii=False)
            call_id = call.get('id') or 'call_' + uuid.uuid4().hex
            if call_id in ids:
                raise ValueError('The model returned duplicate tool call IDs.')
            ids.add(call_id)
            result['tool_calls'].append({'id': call_id, 'type': 'function',
                'function': {'name': fn.get('name', ''), 'arguments': arguments}})
            if isinstance(call.get('extra_content'), dict):
                result['tool_calls'][-1]['extra_content'] = deepcopy(call['extra_content'])
    return result


def provider_messages(messages, provider):
    result = []
    for message in messages:
        record = _record(message)
        role = record.role
        item = {'role': role, 'content': record.content or ''}
        if role == 'assistant':
            normalized = assistant_message(record)
            if provider == 'Ollama':
                if normalized.get('reasoning_content'):
                    item['thinking'] = normalized['reasoning_content']
                if normalized.get('tool_calls'):
                    calls = []
                    for index, call in enumerate(normalized['tool_calls']):
                        fn = deepcopy(call['function'])
                        try:
                            parsed_args = json.loads(fn['arguments'])
                            fn['arguments'] = parsed_args if isinstance(parsed_args, dict) else {}
                        except (ValueError, TypeError):
                            # Preserve malformed calls as reference; their paired tool result records the error.
                            fn['arguments'] = {}
                        fn['index'] = index
                        calls.append({'type': 'function', 'function': fn})
                    item['tool_calls'] = calls
            else:
                if normalized.get('tool_calls'):
                    item['tool_calls'] = deepcopy(normalized['tool_calls'])
                    if provider != 'Google Gemini':
                        for call in item['tool_calls']:
                            call.pop('extra_content', None)
                if provider == 'Google Gemini' and normalized.get('extra_content'):
                    item['extra_content'] = deepcopy(normalized['extra_content'])
                if provider == 'DeepSeek' and normalized.get('reasoning_content'):
                    item['reasoning_content'] = normalized['reasoning_content']
        elif role == 'tool':
            if provider == 'Ollama':
                item['tool_name'] = (
                    record.extra.get('name') or record.extra.get('tool_name', ''))
            else:
                item['tool_call_id'] = record.extra.get('tool_call_id', '')
        result.append(item)
    return result

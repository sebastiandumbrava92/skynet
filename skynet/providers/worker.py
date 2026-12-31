"""Provider chat/model workers and streaming buffers."""

from __future__ import annotations

import json
import logging
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import QRunnable

from skynet.domain.protocol import assistant_message
from skynet.domain.tool_kinds import tool_event_kind
from skynet.platform.redaction import provider_error_detail, redact
from skynet.providers.bodies import ollama_chat_body, openai_chat_body
from skynet.providers.opencode.client import OpenCodeClient
from skynet.providers.signals import WorkerSignals
from skynet.providers.transport import AbortableStream, iter_ndjson, iter_sse, open_safely
from skynet.providers.usage import merge_usage, usage_adapter_for
from skynet.settings import (
    cfg_finite_number,
    cfg_text,
    is_insecure_key_transport,
    is_ollama_provider,
    is_opencode_agent_provider,
    is_opencode_provider,
    models_endpoint,
)
from skynet.tools import ToolRuntime
from skynet.version import __version__

log = logging.getLogger(__name__)
MAX_CONTROL_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_PARALLEL_READ_TOOLS = 4


def _read_bounded_json(response, label):
    raw = response.read(MAX_CONTROL_RESPONSE_BYTES + 1)
    if len(raw) > MAX_CONTROL_RESPONSE_BYTES:
        raise RuntimeError(
            f"{label} response exceeded {MAX_CONTROL_RESPONSE_BYTES} bytes.")
    return json.loads(raw.decode("utf-8"))


class _StreamBuffer:
    """Coalesce token deltas and keep streamed text accumulation linear.

    Providers can emit hundreds of tiny chunks per second. Emitting one Qt
    signal (and running the UI callback) per chunk floods the GUI event loop.
    This buffer accumulates text and releases it at a bounded cadence while
    keeping the final assembled message identical.
    """

    def __init__(self, signals, request_id, *, interval=0.025,
                 chunk_chars=4096, clock=time.monotonic):
        self.signals = signals
        self.request_id = request_id
        self.interval = interval
        self.chunk_chars = chunk_chars
        self.clock = clock
        self.content_parts = []
        self.thinking_parts = []
        self.pending_content = []
        self.pending_thinking = []
        self.pending_chars = 0
        self.last_emit = clock()

    def content(self, text, *, emit=True):
        if not text:
            return
        self.content_parts.append(text)
        if emit:
            self.pending_content.append(text)
            self.pending_chars += len(text)
            self.flush()

    def thinking(self, text, *, emit=True):
        if not text:
            return
        self.thinking_parts.append(text)
        if emit:
            self.pending_thinking.append(text)
            self.pending_chars += len(text)
            self.flush()

    def flush(self, force=False):
        now = self.clock()
        if (not force and self.pending_chars < self.chunk_chars
                and now - self.last_emit < self.interval):
            return
        if self.pending_content:
            text = ''.join(self.pending_content)
            self.pending_content.clear()
            self.signals.content.emit(self.request_id, text)
        if self.pending_thinking:
            text = ''.join(self.pending_thinking)
            self.pending_thinking.clear()
            self.signals.thinking.emit(self.request_id, text)
        self.pending_chars = 0
        self.last_emit = now

    def finish(self, accumulated, *, thinking_key=None, reasoning_key=None):
        self.flush(force=True)
        accumulated['content'] = ''.join(self.content_parts)
        thinking = ''.join(self.thinking_parts)
        if thinking_key:
            accumulated[thinking_key] = thinking
        if reasoning_key:
            accumulated[reasoning_key] = thinking
        return accumulated


class APIWorker(QRunnable):
    """Fetch model names or stream one chat completion without blocking Qt."""

    def __init__(self, profile, mode, request_id="", model="", messages=None, thinking=True, temperature=0.7,
                 project_root="", tools_enabled=False, tool_policy=None, request_timeout=None,
                 proxy_url=""):
        super().__init__()
        self.profile = dict(profile)
        configured = self.profile.get("model_settings", {}).get(model, {})
        if "context_length" in configured:
            self.profile["context_length"] = configured["context_length"]
        self.mode = mode
        self.request_id = request_id
        self.model = model
        self.messages = messages or []
        self.thinking_enabled = thinking
        self.temperature = configured.get("temperature", temperature)
        if request_timeout is None:
            request_timeout = 180
        request_timeout = int(request_timeout)
        # Zero means "no timeout"; urllib and http.client take ``None``.
        self.request_timeout = request_timeout if request_timeout > 0 else None
        self.proxy_url = str(proxy_url or "")
        self.project_root = str(Path(project_root).expanduser().resolve()) if project_root else ""
        self.signals = WorkerSignals()
        self._stop_event = threading.Event()
        self._response_lock = threading.Lock()
        self._response = None
        self._connection = None
        self.tool_policy = dict(tool_policy or {})
        self._approval_condition = threading.Condition()
        self._approval_id = None
        self._approval_answer = None
        self.turn_messages = []
        self.metrics = {}
        self._usage_adapter = usage_adapter_for(self.profile)
        self.model_catalog = {}
        self._current_assistant = None
        self.tool_runtime = ToolRuntime(
            self.project_root, self._stop_event, self.tool_policy,
            approve=self._approve_tool, report=self._report_tool,
            include_project_tools=bool(self.project_root))
        info = self.profile.get("model_metadata", {}).get(model, {})
        capabilities = info.get("capabilities")
        thinking = info.get("thinking")
        # ``None`` means the endpoint did not publish capability metadata, so
        # the request builder falls back to the model's own default instead of
        # assuming that thinking is supported.
        if (is_ollama_provider(self.profile) and isinstance(thinking, dict)
                and isinstance(thinking.get("values"), list)):
            self._supports_thinking = any(
                value is True or isinstance(value, str)
                for value in thinking["values"])
        elif capabilities is None:
            self._supports_thinking = None
        else:
            self._supports_thinking = "thinking" in capabilities
        self.tools_enabled = bool(tools_enabled and self.project_root)
        if ((is_ollama_provider(self.profile) or is_opencode_provider(self.profile))
                and capabilities is not None and "tools" not in capabilities):
            self.tools_enabled = False
        if self.tools_enabled and not self.tool_runtime.definitions():
            self.tools_enabled = False


    def cancel(self):
        self._stop_event.set()
        with self._approval_condition:
            self._approval_condition.notify_all()
        self.tool_runtime.cancel_process()
        with self._response_lock:
            response = self._response
            connection = self._connection
        if connection is not None:
            abort = getattr(connection, "abort", None)
            if callable(abort):
                abort()
            else:
                cancel = getattr(connection, "cancel", None)
                if callable(cancel):
                    cancel()
        if response is not None:
            try:
                stream = getattr(response, "fp", None)
                raw_stream = getattr(stream, "raw", None)
                sock = getattr(raw_stream, "_sock", None) or getattr(response, "_sock", None)
                if sock is not None:
                    sock.shutdown(socket.SHUT_RDWR)
                else:
                    response.close()
            except (OSError, ValueError):
                # Cancellation is best-effort; the worker also observes the
                # stop event and reports a stopped terminal outcome.
                pass

    @property
    def cancelled(self):
        return self._stop_event.is_set()

    def run(self):
        stop_key = self.request_id or self.profile.get("id", "")
        try:
            if self._stop_event.is_set():
                self.signals.stopped.emit(stop_key)
                return
            if self.mode == "models":
                models = self._fetch_models()
                if self._stop_event.is_set():
                    self.signals.stopped.emit(stop_key)
                    return
                if self.model_catalog:
                    self.signals.model_catalog.emit(self.profile["id"], self.model_catalog)
                self.signals.models_ready.emit(self.profile["id"], models)
                self.signals.finished.emit(self.profile["id"])
            elif self.mode == "model_info":
                info = self._fetch_model_info()
                if self._stop_event.is_set():
                    self.signals.stopped.emit(stop_key)
                    return
                self.signals.model_info_ready.emit(self.profile["id"], self.model, info)
                self.signals.finished.emit(self.request_id)
            else:
                self._stream_chat()
                if self._stop_event.is_set():
                    self.signals.stopped.emit(stop_key)
                else:
                    self.signals.finished.emit(self.request_id)
        except Exception as exc:  # noqa: BLE001 - boundary: surface failure without crashing
            if self._stop_event.is_set():
                self.signals.stopped.emit(stop_key)
            else:
                self.signals.failed.emit(
                    stop_key,
                    redact(str(exc), secrets=(self.profile.get("api_key"),)))

    def _headers(self, accept="application/json"):
        headers = {"Accept": accept, "Content-Type": "application/json",
                   "User-Agent": f"Skynet/{__version__}"}
        if self.profile.get("api_key") and not (
            self.profile.get("location") == "local" and is_ollama_provider(self.profile)
        ):
            if (is_insecure_key_transport(self.profile)
                    and not self.profile.get("allow_insecure_http")):
                # Fail closed for profiles that bypassed the save boundary.
                log.warning(
                    "Not sending an API key to a remote plain-HTTP endpoint "
                    "without an explicit override.")
            else:
                headers["Authorization"] = "Bearer " + self.profile["api_key"]
        return headers

    def _url(self, endpoint):
        base = self.profile["url"].rstrip("/")
        if is_ollama_provider(self.profile):
            return base + (endpoint if base.endswith("/api") else "/api" + endpoint)
        return base + endpoint

    @staticmethod
    def _opencode_is_free(item):
        cost = item.get("cost")
        if not isinstance(cost, dict):
            return False
        text = cost.get("text")
        if not isinstance(text, dict):
            return False

        def price(kind):
            section = text.get(kind)
            if not isinstance(section, dict):
                return None
            value = section.get("price")
            return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None

        input_price, output_price = price("input"), price("output")
        return input_price == 0 and output_price == 0

    def _opencode_catalog(self, values):
        models = []
        catalog = {}
        for item in values if isinstance(values, list) else []:
            if not isinstance(item, dict):
                continue
            model_type = item.get("type")
            if isinstance(model_type, str) and model_type and model_type != "chat":
                continue
            api = item.get("api")
            if isinstance(api, dict) and api and "chat-completions" not in api:
                continue
            # Free-tier models are restricted to OpenCode clients and return
            # HTTP 403 to other clients, even with an API key.
            if self._opencode_is_free(item):
                continue
            model_id = item.get("id") or item.get("name")
            if not isinstance(model_id, str) or not model_id or model_id in catalog:
                continue
            raw_capabilities = item.get("capabilities")
            raw_capabilities = raw_capabilities if isinstance(raw_capabilities, dict) else {}
            capabilities = []
            tools = raw_capabilities.get("tools")
            if isinstance(tools, dict) and tools.get("supported"):
                capabilities.append("tools")
            reasoning = raw_capabilities.get("reasoning")
            if isinstance(reasoning, dict) and reasoning.get("supported"):
                capabilities.append("thinking")
            limit = item.get("limit") if isinstance(item.get("limit"), dict) else {}
            context = limit.get("context")
            model_info = {}
            if cfg_finite_number(context) and context > 0:
                model_info["opencode.context_length"] = int(context)
            family = cfg_text(item.get("family"))
            details = {"family": family, "provider": "OpenCode API",
                       "endpoint": self.profile.get("url", "")}
            details = {key: value for key, value in details.items() if value}
            opencode = {key: item.get(key) for key in (
                "id", "name", "family", "type", "limit", "cost", "capabilities",
                "api", "description", "release_date", "last_updated", "modalities",
            ) if item.get(key) not in (None, "", [], {})}
            catalog[model_id] = {
                "details": details,
                "capabilities": capabilities,
                "model_info": model_info,
                "opencode": opencode,
            }
            models.append(model_id)
        return models, catalog

    def _opencode_agent_catalog(self, values):
        models = []
        catalog = {}
        for item in values if isinstance(values, list) else []:
            if not isinstance(item, dict):
                continue
            if item.get("type") != "chat" or item.get("enabled") is False:
                continue
            provider_id = item.get("providerID")
            model_id = item.get("modelID") or item.get("id")
            if not isinstance(provider_id, str) or not provider_id:
                provider_id = "opencode"
            if not isinstance(model_id, str) or not model_id:
                continue
            value = f"{provider_id}/{model_id}"
            if value in catalog:
                continue
            capabilities = item.get("capabilities")
            capabilities = capabilities if isinstance(capabilities, dict) else {}
            caps = []
            if capabilities.get("tools"):
                caps.append("tools")
            if item.get("variants") or item.get("compatibility"):
                caps.append("thinking")
            details = {"family": cfg_text(item.get("family")),
                       "provider": provider_id, "endpoint": self.profile.get("url", "")}
            details = {key: val for key, val in details.items() if val}
            limit = item.get("limit") if isinstance(item.get("limit"), dict) else {}
            model_info = {}
            context = limit.get("context")
            if cfg_finite_number(context) and context > 0:
                model_info["opencode.context_length"] = int(context)
            safe = {key: item.get(key) for key in (
                "id", "modelID", "providerID", "type", "family", "name",
                "capabilities", "compatibility", "variants", "cost", "limit",
                "package", "status", "enabled", "time",
            ) if item.get(key) not in (None, "", [], {})}
            catalog[value] = {
                "details": details,
                "capabilities": caps,
                "model_info": model_info,
                "opencode": safe,
            }
            models.append(value)
        return models, catalog

    def _fetch_models(self):
        if is_opencode_agent_provider(self.profile):
            client = OpenCodeClient(
                self.profile.get("url") or "", self.profile.get("api_key") or "",
                proxy_url=self.proxy_url)
            with self._response_lock:
                self._connection = client
            if self.cancelled:
                client.cancel()
                raise InterruptedError("Request stopped before it was sent.")
            try:
                models, self.model_catalog = self._opencode_agent_catalog(client.models())
            finally:
                self._clear_connection(client)
            if not models and self.profile.get("default_model"):
                models.append(self.profile["default_model"])
            return models
        path = models_endpoint(self.profile)
        request = urllib.request.Request(self._url(path), headers=self._headers())
        try:
            with self._stream_response(request) as response:
                data = _read_bounded_json(response, "Provider models")
        except urllib.error.HTTPError as exc:
            detail = provider_error_detail(
                exc, secrets=(self.profile.get("api_key"),))[:1200]
            raise RuntimeError(f"HTTP {exc.code}: {detail or exc.reason}") from exc
        values = data.get("models", data.get("data", []))
        if is_opencode_provider(self.profile):
            models, self.model_catalog = self._opencode_catalog(values)
        else:
            models = []
            for item in values if isinstance(values, list) else []:
                name = item.get("name") or item.get("id")
                if name and name not in models:
                    models.append(name)
        if not models and self.profile.get("default_model"):
            models.append(self.profile["default_model"])
        return models

    def _fetch_model_info(self):
        request = urllib.request.Request(
            self._url("/show"), data=json.dumps({"model": self.model}).encode(),
            headers=self._headers(), method="POST",
        )
        try:
            with self._stream_response(request) as response:
                data = _read_bounded_json(response, "Provider model info")
        except urllib.error.HTTPError as exc:
            detail = provider_error_detail(
                exc, secrets=(self.profile.get("api_key"),))[:1200]
            raise RuntimeError(f"HTTP {exc.code}: {detail or exc.reason}") from exc
        return data

    def _stream_chat(self):
        if is_opencode_agent_provider(self.profile):
            raise RuntimeError("OpenCode Local requests must use the OpenCode worker.")
        if self.tools_enabled:
            self._chat_with_tools()
            return
        provider = self.profile["provider"]
        step_started = time.time()
        self._emit_step('started', step_started)
        try:
            if is_ollama_provider(self.profile):
                self._stream_ollama()
            else:
                response = self._stream_openai_compatible()
                if provider == "Google Gemini":
                    self.turn_messages.append(assistant_message(response))
                    self._current_assistant = None
                    self._emit_protocol()
        finally:
            self._emit_step('ended', step_started)

    def _tool_definitions(self):
        return self.tool_runtime.definitions()

    def _report_tool(self, event):
        self.signals.tool_event.emit(self.request_id, event)

    def _approve_tool(self, proposal):
        with self._approval_condition:
            self._approval_id = proposal['id']
            self._approval_answer = None
        self.signals.approval_requested.emit(self.request_id, proposal)
        with self._approval_condition:
            while self._approval_answer is None and not self._stop_event.is_set():
                self._approval_condition.wait(timeout=0.25)
            answer = self._approval_answer is True and not self._stop_event.is_set()
            self._approval_id = None
            return answer

    def resolve_approval(self, call_id, allowed):
        with self._approval_condition:
            if self._approval_id == call_id:
                self._approval_answer = bool(allowed)
                self._approval_condition.notify_all()

    def _emit_protocol(self):
        # Messages appended to ``turn_messages`` are never mutated in place, so
        # a list snapshot avoids deep-copying the growing transcript per round.
        self.signals.protocol_update.emit(self.request_id, list(self.turn_messages))

    def _emit_step(self, phase, started=None):
        data = {'phase': phase}
        if isinstance(started, (int, float)) and not isinstance(started, bool):
            data['started'] = started
        if phase == 'ended':
            data['finished'] = time.time()
        self.signals.step.emit(self.request_id, data)

    def _seal_pending_tools(self, reason):
        completed = {m.get('tool_call_id') for m in self.turn_messages if m.get('role') == 'tool'}
        for message in list(self.turn_messages):
            for call in message.get('tool_calls') or []:
                if call['id'] not in completed:
                    self.turn_messages.append({'role': 'tool', 'tool_call_id': call['id'],
                        'name': call['function']['name'], 'content': json.dumps({'error': reason})})

    def _execute_read_batch(self, batch):
        """Run validated read-only calls concurrently, preserving result order."""
        if not batch:
            return []
        if len(batch) == 1:
            name, arguments, call_id = batch[0]
            return [self.tool_runtime.execute(name, arguments, call_id)]
        workers = min(MAX_PARALLEL_READ_TOOLS, len(batch))
        with ThreadPoolExecutor(
                max_workers=workers, thread_name_prefix="skynet-tool") as pool:
            futures = [
                pool.submit(self.tool_runtime.execute, name, arguments, call_id)
                for name, arguments, call_id in batch
            ]
            return [future.result() for future in futures]

    def _chat_with_tools(self):
        """Stream a bounded agent loop and retain every call/result for continuation."""
        definitions = self._tool_definitions()
        limit = max(1, min(64, int(self.tool_policy.get('max_rounds', 16))))
        call_count = 0
        output_size = 0
        try:
            for _ in range(limit):
                if self._stop_event.is_set():
                    return
                step_started = time.time()
                self._emit_step('started', step_started)
                try:
                    messages = list(self.messages) + self.turn_messages
                    if is_ollama_provider(self.profile):
                        response = self._stream_ollama(messages, definitions)
                    else:
                        response = self._stream_openai_compatible(messages, definitions)
                    message = assistant_message(response)
                    self._current_assistant = None
                    self.turn_messages.append(message)
                    self._emit_protocol()
                    calls = message.get('tool_calls') or []
                    if not calls or self._stop_event.is_set():
                        return
                    if message.get('content'):
                        self.signals.content.emit(self.request_id, '\n\n')

                    def consume_result(name, call, output):
                        nonlocal output_size
                        self.turn_messages.append({
                            'role': 'tool', 'tool_call_id': call['id'],
                            'name': name, 'content': output,
                        })
                        self._emit_protocol()
                        output_size += len(output.encode('utf-8'))
                        if output_size > 1048576:
                            raise RuntimeError(
                                'Tool output budget reached (1 MiB per response). '
                                'Narrow the task and continue.')

                    batch = []

                    def flush_batch(pending):
                        if not pending:
                            return
                        entries = list(pending)
                        pending.clear()
                        if self._stop_event.is_set():
                            return
                        outputs = self._execute_read_batch(
                            [(item_name, item_args, item_call['id'])
                             for item_name, item_args, item_call in entries])
                        for (item_name, _item_args, item_call), output in zip(
                                entries, outputs, strict=True):
                            consume_result(item_name, item_call, output)

                    for call in calls:
                        if self._stop_event.is_set():
                            return
                        call_count += 1
                        if call_count > 64:
                            flush_batch(batch)
                            raise RuntimeError('Tool call limit reached (64 calls per response).')
                        fn = call['function']; name = fn['name']
                        self.signals.tool_activity.emit(self.request_id, name or 'tool')
                        try:
                            arguments = json.loads(fn.get('arguments') or '{}')
                        except (ValueError, TypeError):
                            flush_batch(batch)
                            output = json.dumps({'error': 'Invalid JSON tool arguments. Supply a JSON object.'})
                            self._report_tool({
                                'version': 1, 'kind': tool_event_kind(name),
                                'id': call['id'], 'name': name,
                                'arguments': fn['arguments'], 'state': 'failed',
                                'output': output, 'project_root': self.project_root,
                                'metadata': {},
                            })
                            consume_result(name, call, output)
                            continue
                        if self.tool_runtime.is_read_only(name):
                            batch.append((name, arguments, call))
                            continue
                        flush_batch(batch)
                        output = self.tool_runtime.execute(name, arguments, call['id'])
                        consume_result(name, call, output)
                    flush_batch(batch)
                finally:
                    self._emit_step('ended', step_started)
            raise RuntimeError(f'Tool call limit reached ({limit} rounds). Ask the agent to continue.')
        finally:
            current = self._current_assistant
            if current and (current.get('content') or current.get('thinking') or current.get('reasoning_content') or current.get('tool_calls')):
                try:
                    self.turn_messages.append(assistant_message(current))
                except ValueError:
                    if current.get('content'):
                        self.turn_messages.append({'role': 'assistant', 'content': current['content']})
            self._current_assistant = None
            self._seal_pending_tools('Execution stopped before this call completed; no further action was taken.')
            self._emit_protocol()

    def _stream_ollama(self, messages=None, tools=None):
        body = ollama_chat_body(
            self.profile, self.model,
            self.messages if messages is None else messages,
            tools, thinking_enabled=self.thinking_enabled,
            temperature=self.temperature,
            supports_thinking=self._supports_thinking,
        )
        accumulated = {"role": "assistant", "content": ""}
        self._current_assistant = accumulated
        calls = []
        buffer = _StreamBuffer(self.signals, self.request_id)
        request = urllib.request.Request(
            self._url("/chat"), data=json.dumps(body).encode(), headers=self._headers("application/x-ndjson"), method="POST"
        )
        round_metrics = {}
        completed = False
        try:
            with self._stream_response(request, payload=body) as response:
                for event in iter_ndjson(response):
                    if not isinstance(event, dict):
                        continue
                    if event.get("error"):
                        raise RuntimeError(event["error"])
                    self._record_round_metrics(round_metrics, self._usage_adapter.parse(event))
                    raw_message = event.get("message")
                    message = raw_message if isinstance(raw_message, dict) else {}
                    calls.extend(message.get("tool_calls") or [])
                    thinking = message.get("thinking") or ""
                    if thinking:
                        buffer.thinking(thinking)
                    content = message.get("content") or ""
                    if content:
                        buffer.content(content)
                    if event.get("done") is True:
                        completed = True
                        if event.get("done_reason") == "length":
                            raise RuntimeError("Response reached the provider output-token limit.")
                        break
                    if self._stop_event.is_set():
                        break
                if not completed and not self.cancelled:
                    raise RuntimeError("Provider disconnected before completion. Partial output was preserved.")
        finally:
            buffer.finish(accumulated, thinking_key="thinking")
            if calls:
                accumulated["tool_calls"] = calls
        return accumulated

    def _stream_openai_compatible(self, messages=None, tools=None):
        body = openai_chat_body(
            self.profile, self.model,
            self.messages if messages is None else messages,
            tools, thinking_enabled=self.thinking_enabled,
            temperature=self.temperature,
        )
        accumulated = {"role": "assistant", "content": ""}
        self._current_assistant = accumulated
        calls = {}
        buffer = _StreamBuffer(self.signals, self.request_id)
        request = urllib.request.Request(
            self._url("/chat/completions"), data=json.dumps(body).encode(), headers=self._headers("text/event-stream"), method="POST"
        )
        round_usage = {}
        completed = False
        try:
            with self._stream_response(request, payload=body) as response:
                for payload in iter_sse(response):
                    if payload == "[DONE]":
                        completed = True
                        break
                    event = json.loads(payload)
                    if not isinstance(event, dict):
                        continue
                    if event.get("error"):
                        raise RuntimeError(str(event["error"]))
                    self._record_round_metrics(round_usage, self._usage_adapter.parse(event))
                    choices = event.get("choices") or []
                    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                        continue
                    finish = choices[0].get("finish_reason")
                    if finish in {"stop", "tool_calls", "function_call"}:
                        completed = True
                    if finish in {"content_filter", "safety", "recitation"}:
                        raise RuntimeError(f"Provider blocked the response ({finish}).")
                    raw_delta = choices[0].get("delta")
                    delta = raw_delta if isinstance(raw_delta, dict) else {}
                    if delta.get("refusal"):
                        buffer.content(delta["refusal"])
                    if isinstance(delta.get("extra_content"), dict):
                        self._merge_metadata(accumulated.setdefault("extra_content", {}), delta["extra_content"])
                    for position, chunk in enumerate(delta.get("tool_calls") or []):
                        index = self._tool_call_index(calls, chunk, position)
                        call = calls.setdefault(index, {
                            "id": "", "type": "function",
                            "function": {"name": "", "arguments": ""},
                            "_argument_parts": [],
                        })
                        incoming_id = chunk.get("id") or ""
                        if incoming_id:
                            if not call["id"]:
                                call["id"] = incoming_id
                            elif incoming_id != call["id"] and not call["id"].endswith(incoming_id):
                                call["id"] += incoming_id
                        if isinstance(chunk.get("extra_content"), dict):
                            self._merge_metadata(call.setdefault("extra_content", {}), chunk["extra_content"])
                        fn = chunk.get("function") or {}
                        incoming_name = fn.get("name") or ""
                        if incoming_name:
                            if not call["function"]["name"]:
                                call["function"]["name"] = incoming_name
                            elif (incoming_name != call["function"]["name"]
                                  and not call["function"]["name"].endswith(incoming_name)):
                                call["function"]["name"] += incoming_name
                        fragment = fn.get("arguments")
                        call["_argument_parts"].append(
                            fragment if isinstance(fragment, str)
                            else json.dumps(fragment) if fragment is not None else "")
                    thought = delta.get("reasoning_content") or delta.get("reasoning")
                    if thought:
                        buffer.thinking(thought)
                    content = delta.get("content")
                    if isinstance(content, list):
                        content = "".join(part.get("text", "") for part in content
                                          if isinstance(part, dict) and part.get("type") == "text")
                    if isinstance(content, str) and content:
                        buffer.content(content)
                    if finish == "length":
                        raise RuntimeError("Response reached the provider output-token limit. Partial output has been preserved.")
                    if self._stop_event.is_set():
                        break
                if not completed and not self.cancelled:
                    raise RuntimeError("Provider disconnected before completion. Partial output was preserved.")
        finally:
            buffer.finish(accumulated, reasoning_key="reasoning_content")
            self._finish_tool_calls(accumulated, calls)
        return accumulated

    @staticmethod
    def _tool_call_index(calls, chunk, position):
        index = chunk.get("index")
        if index is not None:
            return index
        incoming_id = chunk.get("id")
        for key, item in calls.items():
            if incoming_id and item["id"] == incoming_id:
                return key
        if incoming_id and position in calls and calls[position]["id"] != incoming_id:
            return max(calls, default=-1) + 1
        return position

    @staticmethod
    def _finish_tool_calls(accumulated, calls):
        if not calls:
            return
        for call in calls.values():
            parts = call.pop("_argument_parts", None)
            if parts is not None:
                call["function"]["arguments"] = "".join(parts)
        accumulated["tool_calls"] = [calls[index] for index in sorted(calls)]

    def _record_round_metrics(self, current, values):
        """Provider counts are cumulative within one round; aggregate rounds once."""
        if not values:
            return
        merge_usage(self.metrics, values, round_values=current)
        self.signals.metrics.emit(self.request_id, dict(self.metrics))

    @staticmethod
    def _merge_metadata(target, incoming):
        """Keep opaque provider metadata intact, including metadata-only stream chunks."""
        for key, value in incoming.items():
            if isinstance(value, dict) and isinstance(target.get(key), dict):
                APIWorker._merge_metadata(target[key], value)
            else:
                target[key] = deepcopy(value)

    def _open(self, request):
        timeout = 30 if self.mode in ("models", "model_info") else self.request_timeout
        if (self.mode == "chat" and is_ollama_provider(self.profile)
                and not self.proxy_url
                and not (urllib.request.getproxies().get(urllib.parse.urlsplit(request.full_url).scheme)
                         and not urllib.request.proxy_bypass(urllib.parse.urlsplit(request.full_url).hostname))):
            return self._open_abortable(request, timeout)
        return self._open_safely(request, timeout)

    def _release_tracked_connection(self, connection=None):
        with self._response_lock:
            if connection is None:
                connection, self._connection = self._connection, None
            elif self._connection is connection:
                self._connection = None
        if connection is not None:
            try:
                connection.close()
            except OSError:
                pass

    def _open_safely(self, request, timeout):
        try:
            return open_safely(request, timeout=timeout, proxy_url=self.proxy_url,
                               on_connection=self._track_connection)
        except urllib.error.HTTPError as exc:
            try:
                detail = provider_error_detail(
                    exc, secrets=(self.profile.get("api_key"),))[:1600]
            finally:
                try:
                    exc.close()
                except (OSError, ValueError):  # boundary: response cleanup
                    pass
                self._release_tracked_connection()
            raise RuntimeError(f"HTTP {exc.code}: {detail or exc.reason}") from exc
        except Exception:  # boundary: cleanup on provider failure
            self._release_tracked_connection()
            raise

    def _track_connection(self, connection):
        with self._response_lock:
            self._connection = connection
        if self.cancelled:
            connection.abort()
            raise InterruptedError("Request stopped before it was sent.")

    def _open_abortable(self, request, timeout):
        """Open an Ollama stream with a socket that cancel() can reach.

        Ollama sends no response headers until the first generated token, so a
        worker can spend minutes blocked in getresponse() while the model
        loads or ingests a prompt. Keeping AbortableStream here lets cancel()
        close the connection during that window; Ollama treats the disconnect
        as a cancellation.
        """
        try:
            connection = AbortableStream(
                request.full_url, request.headers, request.data, timeout,
                method=request.get_method())
        except ValueError as exc:
            raise RuntimeError(str(exc)) from exc
        with self._response_lock:
            self._connection = connection
        if self._stop_event.is_set():
            self._clear_connection(connection)
            connection.abort()
            raise InterruptedError("Request stopped before it was sent.")
        try:
            response = connection.open()
        except Exception:  # boundary: best-effort
            self._clear_connection(connection)
            connection.close()
            raise
        if response.status in AbortableStream.REDIRECT_STATUSES:
            # Let the shared opener resolve redirects with its credential and
            # downgrade policy. The abortable path only owns the initial
            # connection.
            self._clear_connection(connection)
            connection.close()
            return self._open_safely(request, timeout)
        if response.status >= 400:
            detail = provider_error_detail(
                response, default="", secrets=(self.profile.get("api_key"),))
            self._clear_connection(connection)
            connection.close()
            raise RuntimeError(f"HTTP {response.status}: {detail or 'Request failed'}")
        return response

    def _clear_connection(self, connection):
        with self._response_lock:
            if self._connection is connection:
                self._connection = None

    @contextmanager
    def _stream_response(self, request, *, payload=None):
        if self.mode == 'chat' and request.data:
            if payload is None:
                payload = json.loads(request.data)
            if isinstance(payload, dict) and isinstance(payload.get('messages'), list):
                self.signals.request_context.emit(self.request_id, {
                    'source': 'request_payload', 'request_id': self.request_id,
                    'provider': self.profile.get('provider', ''), 'model': payload.get('model', self.model),
                    'captured_at': time.time(),
                    'tools': list(payload.get('tools') or []),
                    'system_messages': [message for message in payload['messages']
                                        if message.get('role') in ('system', 'developer')],
                })
        try:
            response = self._open(request)
        except RuntimeError as exc:
            if not isinstance(payload, dict):
                payload = json.loads(request.data) if request.data else {}
            detail = str(exc).lower()
            if ("stream_options" not in payload or "stream_options" not in detail
                    or not any(code in detail for code in ("http 400", "http 422"))):
                self._release_tracked_connection()
                raise
            self._release_tracked_connection()
            payload.pop("stream_options")
            request.data = json.dumps(payload).encode()
            response = self._open(request)
        with self._response_lock:
            self._response = response
            already_stopped = self._stop_event.is_set()
        if already_stopped:
            response.close()
        try:
            with response:
                yield response
        finally:
            with self._response_lock:
                if self._response is response:
                    self._response = None
                connection = self._connection
                self._connection = None
            if connection is not None:
                connection.close()

"""Turn-store access and terminal-transition ownership.

Live requests are canonical ``TurnRecord`` values in a shared ``TurnStore``.
``GenerationController`` is the only place that ends a turn.
"""

import time
from copy import deepcopy
from dataclasses import dataclass
from typing import Literal

from skynet.chat.lifecycle import (
    TurnKind,
    TurnOutcome,
    TurnRecord,
    TurnRegistry,
    TurnStore,
    event_for_outcome,
)
from skynet.domain import Message
from skynet.domain.chat_data import compact_message_for_storage
from skynet.domain.contracts import GenerationSurface
from skynet.domain.status import TOOL_ACTIVE_STATES
from skynet.providers import WorkerSignals as WorkerSignals
from skynet.settings import is_opencode_agent_provider


@dataclass(frozen=True)
class TerminalOutcome:
    kind: Literal["completed", "empty", "stopped", "failed", "disconnected"] = "completed"
    error: str = ""


class GenerationController:
    """Own terminal transitions with explicit state, view, and service ports."""

    def __init__(
        self, turns=None, workers=None, *, chats, connections, conversations,
        surface: GenerationSurface, request_text, finalize_subagents,
        finalize_execution_steps, estimate_context, save, mark_recent_unread,
        notify_completion, render_chat_list, render_dashboard, refresh_queue,
        dispatch_queued, defer,
        turn_registry=None, compaction_finished=None, compaction_failed=None,
        work_changed=None,
    ):
        self.requests = turns if turns is not None else TurnStore()
        self.workers = workers if workers is not None else {}
        self.chats = chats
        self.connections = connections
        self.conversations = conversations
        self.surface = surface
        self.request_text = request_text
        self.finalize_subagents = finalize_subagents
        self.finalize_execution_steps = finalize_execution_steps
        self.estimate_context = estimate_context
        self.save = save
        self.mark_recent_unread = mark_recent_unread
        self.notify_completion = notify_completion
        self.render_chat_list = render_chat_list
        self.render_dashboard = render_dashboard
        self.refresh_queue = refresh_queue
        self.dispatch_queued = dispatch_queued
        self.defer = defer
        self.turns = turn_registry if turn_registry is not None else TurnRegistry()
        self.compaction_finished = compaction_finished
        self.compaction_failed = compaction_failed
        self.work_changed = work_changed or (lambda: None)

    def finish(self, request_id, outcome=None):
        outcome = outcome or TerminalOutcome()
        request = self.requests.get(request_id)
        self.surface.dismiss_prompts(request_id)
        dismiss_notifications = getattr(self.surface, "dismiss_notifications", None)
        if callable(dismiss_notifications):
            dismiss_notifications(request_id)
        if request is None:
            self.turns.pop(request_id)
            self.workers.pop(request_id, None)
            self.surface.discard_stream(request_id)
            self.surface.release_request(request_id)
            self.work_changed()
            return TurnOutcome.DISCARDED

        turn = self.turns.get(request_id)
        if turn is None or not turn.terminal:
            fresh = TurnRecord.from_request(request_id, request)
            if turn is not None:
                fresh.phase = turn.phase
                fresh.outcome = turn.outcome
                fresh.error = turn.error
            turn = self.turns.add(fresh)
        transition = self.turns.dispatch(request_id, event_for_outcome(outcome))
        if not transition.terminal:
            self.requests.pop(request_id, None)
            self.workers.pop(request_id, None)
            self.surface.discard_stream(request_id)
            self.surface.release_request(request_id)
            self.work_changed()
            return TurnOutcome.DISCARDED

        command = transition.commands[0]
        resolved = command.outcome
        if resolved is TurnOutcome.DISCARDED:
            self.turns.pop(request_id)
            self.requests.pop(request_id, None)
            self.workers.pop(request_id, None)
            self.surface.discard_stream(request_id)
            self.surface.release_request(request_id)
            self.save()
            if self.surface.active_chat_id() == request.get("chat_id"):
                self.surface.render_chat()
            self.work_changed()
            return resolved

        status = "" if resolved is TurnOutcome.COMPLETED else resolved.value
        if command.turn.kind is TurnKind.COMPACT:
            self.turns.pop(request_id)
            self.surface.discard_stream(request_id)
            self.surface.release_request(request_id)
            if resolved is TurnOutcome.FAILED:
                if callable(self.compaction_failed):
                    self.compaction_failed(request_id, command.error, request)
                else:
                    self._drop_turn(request_id)
            elif resolved in (
                    TurnOutcome.COMPLETED, TurnOutcome.EMPTY, TurnOutcome.STOPPED):
                if callable(self.compaction_finished):
                    self.compaction_finished(
                        request_id, request,
                        stopped=resolved is TurnOutcome.STOPPED)
                else:
                    self._drop_turn(request_id)
            elif callable(self.compaction_failed):
                self.compaction_failed(
                    request_id,
                    command.error or "Compaction disconnected.",
                    request)
            else:
                self._drop_turn(request_id)
            chat_id = command.turn.chat_id or (request or {}).get("chat_id", "")
            if chat_id:
                self.defer(lambda cid=chat_id: self.dispatch_queued(cid))
            self.refresh_queue()
            self.work_changed()
            return resolved
        final_outcome = TerminalOutcome(
            kind=resolved.value, error=command.error)
        self.finalize_subagents(request, status)
        self._dismiss_open_forms(
            request, self.workers.get(request_id), status or resolved.value)
        request = self.requests.pop(request_id, None)
        self.workers.pop(request_id, None)
        self.turns.pop(request_id)
        self.surface.discard_stream(request_id)
        if not request:
            self.work_changed()
            return resolved
        self._finish_tools(request, status)
        self.finalize_execution_steps(request)
        chat = next((item for item in self.chats if item["id"] == request["chat_id"]), None)
        if not chat:
            self.work_changed()
            return resolved
        message, profile = self._message_for_request(
            request, final_outcome, status, request_id=request_id)
        queued_after_assistant = self._append_message(
            chat, message, steering_saved=bool(request.get("steering_saved")))
        if self.surface.active_chat_id() == chat["id"]:
            self.surface.sync_written_files()
        # Retain the completed turn's live context estimate after finalization.
        if not is_opencode_agent_provider(profile):
            message["context_estimate_tokens"] = max(
                self.estimate_context(chat), request.get("live_context_estimate", 0))
        self.conversations.update(chat["id"], updated=time.time())
        self._finish_view(request_id, chat, message, queued_after_assistant)
        self.surface.release_request(request_id)
        self.surface.inspector_changed()
        # Let the final frame paint before saving and refreshing other surfaces.
        self.defer(lambda: self._refresh_after_completion(request, final_outcome))
        if request.get("kind") == "chat":
            self.defer(lambda cid=chat["id"]: self.dispatch_queued(cid))
        self.refresh_queue()
        self.work_changed()
        return resolved

    @staticmethod
    def _dismiss_open_forms(request, worker, reason=""):
        """Record and best-effort dismiss questions still open at turn end."""
        if request is None:
            return
        forms = request.get('forms')
        if not isinstance(forms, dict) or not forms:
            return
        observe_only = bool(
            worker is not None and getattr(worker, 'observe_only', False))
        if not observe_only:
            cancel = getattr(worker, 'cancel_pending_forms', None) if worker else None
            if callable(cancel):
                try:
                    cancel()
                except Exception:  # noqa: BLE001,S110 - best-effort server cleanup
                    pass
        results = request.setdefault('form_results', [])
        known = {
            item.get('id') for item in results
            if isinstance(item, dict) and item.get('id')
        }
        for form_id, form in forms.items():
            if form_id in known:
                continue
            title = form.get('title', 'Question') if isinstance(form, dict) else 'Question'
            results.append({
                'id': form_id,
                'title': title,
                'state': 'unavailable' if observe_only else 'cancelled',
                'reason': 'detached' if observe_only else str(reason or 'turn-ended'),
            })

    def _drop_turn(self, request_id):
        self.requests.pop(request_id, None)
        self.workers.pop(request_id, None)

    @staticmethod
    def _finish_tools(request, status):
        for event in request.get('tool_events', []):
            if event.get('state') in TOOL_ACTIVE_STATES:
                event['state'] = ('disconnected' if status in ('failed', 'disconnected')
                                  else 'cancelled' if status == 'stopped'
                                  else 'background' if (
                                      (event.get('metadata') or {}).get('shell_id')
                                      or (event.get('metadata') or {}).get('shellID'))
                                  else 'completed')
                event['finished'] = time.time()

    def _message_for_request(self, request, outcome, status, request_id=None):
        error = outcome.error
        assistant_message = {
            "role": "assistant", "content": self.request_text(request),
            "thinking": self.request_text(request, "thinking"),
            "connection_id": request["connection_id"],
            "connection_name": request["connection_name"],
            "model": request["model"], "created": time.time(),
        }
        if request_id:
            # Keeps per-turn transcript expansion stable from live to saved.
            assistant_message["request_id"] = str(request_id)
        seed_server_id = request.get("seed_server_message_id")
        if (request.get("kind") == "watch"
                and isinstance(seed_server_id, str) and seed_server_id):
            # The watch continued a server message that was briefly removed
            # from the local transcript. Keep a non-destructive identity so the
            # post-watch import can merge this final text with that message.
            assistant_message["resume_server_message_id"] = seed_server_id
        profile = next((item for item in self.connections
                        if item.get("id") == request.get("connection_id")), None)
        if is_opencode_agent_provider(profile):
            observed = (self.request_text(request)
                        + self.request_text(request, "thinking"))
            observed_chars = request.get('observed_stream_chars') or len(observed)
            observed_tokens = (observed_chars + 3) // 4
            if observed_tokens:
                assistant_message["observed_output_tokens"] = observed_tokens
                started = request.get("started_at") or time.monotonic()
                elapsed = max(0.001, time.monotonic() - started)
                assistant_message["observed_output_tps"] = round(observed_tokens / elapsed, 1)
        metrics = dict(request.get("metrics", {}))
        started = request.get("started_at")
        if started:
            metrics["elapsed_seconds"] = max(0, time.monotonic() - started)
        for key in ("first_token_seconds", "queue_wait_seconds"):
            value = request.get(key)
            if (isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and key not in metrics):
                metrics[key] = round(max(0.0, float(value)), 3)
        if (is_opencode_agent_provider(profile)
                and "context_tokens" not in metrics):
            seeded = request.get("context_seed_tokens")
            if isinstance(seeded, int) and not isinstance(seeded, bool) and seeded >= 0:
                metrics["context_tokens"] = seeded
        if metrics:
            assistant_message["metrics"] = metrics
        if request.get("protocol_messages"):
            assistant_message["protocol_messages"] = request["protocol_messages"]
        if request.get('request_context'):
            assistant_message['request_context'] = deepcopy(request['request_context'])
        if request.get('form_results'):
            assistant_message['form_results'] = deepcopy(request['form_results'])
        if request.get("tool_events"):
            assistant_message["tool_events"] = request["tool_events"]
        if request.get("execution_steps"):
            assistant_message["execution_steps"] = deepcopy(request["execution_steps"])
        visible_at = request.get("text_visible_at")
        if isinstance(visible_at, (int, float)) \
                and not isinstance(visible_at, bool):
            assistant_message["content_started_at"] = visible_at
        if status:
            assistant_message["status"] = status
        if error:
            assistant_message["error"] = error
        compact_message_for_storage(assistant_message)
        return Message.from_dict(assistant_message).to_dict(), profile

    def _append_message(self, chat, assistant_message, steering_saved=False):
        # A steering split already saved the turn's output as its own segment.
        # If nothing followed the steer, do not add a blank assistant card (or
        # an "empty" status) below the prompt; just rebuild the transcript so
        # the live card is removed.
        if (steering_saved
                and assistant_message.get("status") in (None, "", "empty")
                and not assistant_message.get("error")
                and not any(assistant_message.get(key) for key in (
                    "content", "thinking", "tool_events",
                    "execution_steps", "form_results"))):
            return True
        # Queued inputs are optimistically appended to the transcript when they
        # are submitted. The assistant turn they were queued behind must be
        # stored before them, not after.
        messages = chat.get("messages", [])
        queued_tail = []
        while messages and (messages[-1].get("role", "user") == "user"
                            and messages[-1].get("inbox_delivery") == "queue"):
            queued_tail.insert(0, messages.pop())
        self.conversations.append_message(chat["id"], assistant_message)
        if queued_tail:
            messages.extend(queued_tail)
        return bool(queued_tail)

    def _finish_view(self, request_id, chat, message, queued_after_assistant):
        finish_view = getattr(self.surface, "finish_view", None)
        if callable(finish_view):
            finish_view(request_id, chat, message, queued_after_assistant)
            return
        replaced = False
        if self.surface.active_chat_id() == chat["id"]:
            if not queued_after_assistant:
                replaced = self.surface.finalize_card(request_id, chat, message)
                if not replaced:
                    replaced = self.surface.replace_card(request_id, chat, message)
            if not replaced:
                # Queued prompt reordering changes indexes and scroll anchors.
                self.surface.render_chat()

    def _refresh_after_completion(self, request, outcome):
        if self.surface.closing():
            return
        if outcome.kind != "stopped":
            self.mark_recent_unread(request.get("chat_id"))
        self.notify_completion(request, outcome)
        self.save()
        self.render_chat_list()
        self.render_dashboard()

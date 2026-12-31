"""Chat stream rendering, context tracking, and execution timelines."""

import math
import time
import zlib
from collections.abc import Mapping
from contextlib import nullcontext

from PySide6.QtCore import QTimer

from skynet.chat.lifecycle import (
    ApprovalRequested,
    ApprovalResolved,
    OutputReceived,
)
from skynet.domain.chat_data import (
    final_message_text,
    model_context_limit,
    transcript_display_policy,
    transcript_display_steps,
)
from skynet.domain.status import TOOL_ACTIVE_STATES
from skynet.settings import (
    MAX_EXECUTION_STEP_EVENTS,
    MAX_EXECUTION_STEPS,
    MAX_EXECUTION_THINKING_CHARS,
    is_opencode_agent_provider,
)

# Exponential-kernel estimator used to turn streamed chunk sizes into a
# smooth aggregate output tokens/second signal for the brain animation.
# Each chunk contributes tokens/tau * exp(-age/tau); the sum approximates the
# current token rate without hard window edges and chunk-arrival ripple.
BRAIN_RATE_TAU = 0.75
BRAIN_RATE_RETENTION = BRAIN_RATE_TAU * 3.5


def _timeline_steps_digest(steps):
    """Fingerprint execution steps so unchanged traces skip resummarizing."""
    digest = zlib.crc32(b"")
    if not isinstance(steps, list):
        return digest
    for step in steps:
        if not isinstance(step, dict):
            continue
        text = step.get("text")
        text = text if isinstance(text, str) else ""
        digest = zlib.crc32(repr((
            step.get("kind"),
            step.get("started"),
            step.get("finished"),
            len(text),
            zlib.crc32(text.encode("utf-8", "replace")),
            step.get("step_id"),
            step.get("hidden"),
        )).encode("utf-8", "replace"), digest)
        events = step.get("events")
        if not isinstance(events, list):
            continue
        for event in events:
            if not isinstance(event, dict):
                continue
            output = event.get("output")
            output = output if isinstance(output, str) else ""
            metadata = event.get("metadata")
            metadata = metadata if isinstance(metadata, dict) else {}
            metadata_output = metadata.get("output")
            metadata_output = (
                metadata_output if isinstance(metadata_output, str) else "")
            meta_rest = {
                key: value for key, value in metadata.items()
                if key != "output"
            }
            digest = zlib.crc32(repr((
                event.get("id"),
                event.get("call_id"),
                event.get("name"),
                event.get("kind"),
                event.get("state"),
                event.get("started"),
                event.get("finished"),
                event.get("target"),
                event.get("error"),
                len(output),
                zlib.crc32(output.encode("utf-8", "replace")),
                len(metadata_output),
                zlib.crc32(metadata_output.encode("utf-8", "replace")),
                zlib.crc32(repr(event.get("arguments")).encode(
                    "utf-8", "replace")),
                zlib.crc32(repr(meta_rest).encode("utf-8", "replace")),
            )).encode("utf-8", "replace"), digest)
    return digest


class ChatStreamMixin:
    def _publish_session(self, chat_id, kind, **payload):
        """Publish one ordered conversation event; safe in minimal harnesses."""
        registry = getattr(self, "sessions", None)
        if registry is None or not chat_id:
            return None
        return registry.publish(chat_id, kind, payload)

    def _view_bindings(self, chat_id):
        registry = getattr(self, "sessions", None)
        if registry is None or not chat_id:
            return ()
        return registry.views_for(chat_id)

    def _notify_views_turn_started(self, chat_id, request_id, *, force_bottom=True):
        for view in self._view_bindings(chat_id):
            handler = getattr(view, "on_turn_started", None)
            if not callable(handler):
                continue
            try:
                handler(request_id, self.requests.get(request_id),
                        force_bottom=force_bottom)
            except RuntimeError:
                continue

    def _notify_views_turn_finished(self, chat_id, request_id, chat, message,
                                    queued_after_assistant=False):
        for view in self._view_bindings(chat_id):
            handler = getattr(view, "finish_turn", None)
            if not callable(handler):
                continue
            try:
                handler(request_id, chat, message,
                        queued_after_assistant=queued_after_assistant)
            except RuntimeError:
                continue

    def render_request_to_view(self, view, request_id, *, force=False):
        """Render the latest canonical request state into one bound view."""
        request = self.requests.get(request_id)
        if request is None:
            return False
        handler = getattr(view, "render_stream", None)
        if not callable(handler):
            return False
        text, steps = self._timeline_view(request)
        trace_dirty = bool(request.get("trace_dirty")) or bool(force)
        try:
            return handler(request_id, request, text, steps, trace_dirty)
        except RuntimeError:
            return False

    def _queue_stream_render(self, request_id):
        host = self.host
        host.dirty_stream_ids.add(request_id)
        request = self.requests.get(request_id) or {}
        length = (self._request_text_length(request)
                  + self._request_text_length(request, "thinking"))
        # A full Markdown re-layout gets progressively more expensive as a
        # response grows. Coalesce more aggressively once it is large so the
        # event loop keeps servicing input between updates.
        interval = (40 if length < 4_000 else 80 if length < 16_000
                    else 140 if length < 64_000 else 220)
        if host.stream_render_timer.interval() != interval:
            host.stream_render_timer.setInterval(interval)
        if not host.stream_render_timer.isActive():
            host.stream_render_timer.start()

    @staticmethod
    def _set_trace_dirty(request, value):
        if request is None:
            return
        try:
            request["trace_dirty"] = bool(value)
        except (TypeError, AttributeError):
            pass

    def _flush_stream_updates(self):
        host = self.host
        dirty = host.dirty_stream_ids
        host.dirty_stream_ids = set()
        host.stream_render_timer.stop()
        updated = False
        for request_id in dirty:
            request = self.requests.get(request_id)
            if not request:
                continue
            chat_id = request.get("chat_id")
            main_active = chat_id == host.active_chat_id
            views = self._view_bindings(chat_id)
            if not main_active and not views:
                # No rendered view for this conversation is active; a later
                # render rebuilds from canonical state, so stale dirty work
                # must not survive for the next flush.
                self._set_trace_dirty(request, False)
                continue
            touched_main = False
            try:
                text, steps = self._timeline_view(request)
                trace_dirty = bool(request.get("trace_dirty"))
                if main_active:
                    answer_widget = host.live_views.get(request_id, "answer_widget")
                    trace = host.live_views.get(request_id, "trace_widget")
                    # One repaint batch per view around every synchronous widget
                    # mutation; follow is scheduled only after the batch exits.
                    # The batch callable is injected through the actions surface
                    # (this layer must not import the UI layer that owns it).
                    batch = getattr(self.actions, "scroll_repaint_batch", None)
                    with batch(answer_widget or trace) if callable(batch) else nullcontext():
                        if answer_widget is not None:
                            answer_widget.set_markdown(text)
                            touched_main = True
                        if trace is not None:
                            if trace_dirty:
                                trace.set_steps(steps, live=True)
                            else:
                                trace.refresh_live(steps)
                            touched_main = True
                for view in views:
                    handler = getattr(view, "render_stream", None)
                    if not callable(handler):
                        continue
                    try:
                        touched_view = handler(
                            request_id, request, text, steps, trace_dirty)
                    except RuntimeError:
                        touched_view = False
                    if touched_view is not False:
                        updated = True
                if touched_main:
                    updated = True
            except (KeyError, RuntimeError):
                pass
            finally:
                # Clear on every processed path (incl. deleted widgets) so a
                # failed frame cannot re-run the same trace update.
                self._set_trace_dirty(request, False)
        if updated:
            self.actions.schedule_scroll_to_bottom()
        if dirty:
            # Streaming prose and reasoning do not emit tool events, but the
            # Inspector's provisional graph hub should still follow them.
            # One notification per coalesced render keeps the graph live
            # without rebuilding once per token.
            self.inspector_changed()

    @classmethod
    def _response_activity(cls, request):
        if request.get('forms'):
            return 'Waiting for your answer…'
        if request.get("awaiting_approval"):
            return "Awaiting approval…"
        for event in reversed(request.get("tool_events", [])):
            if event.get("state") in ("running", "awaiting_approval"):
                return f"Running {event.get('name', 'tool')}…"
        if request.get("kind") == "compact":
            return "Compacting conversation…"
        if request.get('phase') and request['phase'] not in ('Working', 'Starting'):
            return request['phase']
        return ("Answering…" if cls._request_text(request)
                else "Thinking…" if cls._request_text(request, "thinking")
                else "Waiting for model…")

    def _observed_stream_rate(self, request):
        # A one-second window measures current streaming, including thinking.
        now = time.monotonic()
        cutoff = now - 1.0
        retention_cutoff = now - BRAIN_RATE_RETENTION
        samples = request.get('stream_rate_samples', [])
        samples[:] = [
            (stamp, size) for stamp, size in samples
            if stamp > retention_cutoff
        ]
        return sum(
            size for stamp, size in samples if stamp > cutoff) / 4.0

    @staticmethod
    def _mark_first_output(request):
        if request.get("first_output_at") is not None:
            return False
        now = time.monotonic()
        request["first_output_at"] = now
        started = request.get("started_at")
        if isinstance(started, (int, float)) and not isinstance(started, bool):
            request["first_token_seconds"] = max(0.0, now - float(started))
        return True

    def _record_observed_stream(self, request, text):
        host = self.host
        if not text:
            return
        request.setdefault('stream_rate_samples', []).append((time.monotonic(), len(text)))
        # Pruning and brain-rate aggregation are coalesced onto the 100ms
        # stream_rate_timer instead of running per streamed delta.
        timer = host.stream_rate_timer
        if timer is None:
            timer = QTimer(self.parent)
            host.stream_rate_timer = timer
            timer.setInterval(100)
            timer.timeout.connect(self._refresh_stream_rates)
        if not timer.isActive():
            timer.start()

    def _refresh_stream_rates(self):
        host = self.host
        pending = False
        for request in list(self.requests.values()):
            if not request.get('stream_rate_samples'):
                continue
            self._observed_stream_rate(request)
            self._refresh_response_activity(request)
            pending = pending or bool(request.get('stream_rate_samples'))
        self._sync_brain_activity()
        if not pending:
            host.stream_rate_timer.stop()

    def _request_id_for(self, request, request_id=None):
        """Resolve a live request without relying on object identity alone.

        Lifecycle dispatch stores a new immutable turn snapshot, so callers
        that still hold the previous record would fail an ``is`` lookup after
        an event such as an approval request. Prefer the known request ID, then
        the record's own ID, and fall back to identity for plain dictionaries.
        """
        if isinstance(request_id, str) and request_id in self.requests:
            return request_id
        candidate = getattr(request, "request_id", None)
        if isinstance(candidate, str) and candidate in self.requests:
            return candidate
        return next(
            (rid for rid, item in self.requests.items() if item is request), None)

    def _aggregate_stream_rate(self, requests=None, fallback=None):
        """Return aggregate output tokens/second for the brain animation.

        Uses an exponential event kernel over recent chunks so irregular
        network chunk sizes average smoothly instead of stepping at a hard
        window boundary.
        """
        if requests is None:
            store = getattr(self, "requests", None)
            candidates = list(store.values()) if hasattr(store, "values") else []
        else:
            candidates = list(requests)
        if fallback is not None and not candidates:
            candidates = [fallback]
        now = time.monotonic()
        cutoff = now - BRAIN_RATE_RETENTION
        normalizer = max(
            1e-6, 1.0 - math.exp(-BRAIN_RATE_RETENTION / BRAIN_RATE_TAU))
        total = 0.0
        for request in candidates:
            if not isinstance(request, Mapping):
                continue
            samples = request.get("stream_rate_samples")
            if not samples:
                continue
            for stamp, size in samples:
                if stamp <= cutoff:
                    continue
                try:
                    tokens = max(0, int(size)) / 4.0
                except (TypeError, ValueError):
                    continue
                age = max(0.0, now - stamp)
                total += (
                    tokens / BRAIN_RATE_TAU
                    * math.exp(-age / BRAIN_RATE_TAU)
                )
        return total / normalizer

    def _sync_brain_activity(self, request=None):
        host = getattr(self, "host", None)
        if host is None:
            return
        store = getattr(self, "requests", None)
        requests = list(store.values()) if hasattr(store, "values") else []
        rate = self._aggregate_stream_rate(fallback=request)
        active = bool(requests) or request is not None
        actions = getattr(self, "actions", None)
        setter = getattr(actions, "set_brain_activity", None)
        if callable(setter):
            try:
                setter(rate, active=active)
            except TypeError:
                setter(rate)

    def _refresh_response_activity(self, request, request_id=None):
        host = self.host
        request_id = self._request_id_for(request, request_id)
        # Bound views (such as a Mirror pinned to this chat) update their own
        # activity indicator even when main is showing another page or chat.
        for view in self._view_bindings(request.get("chat_id")):
            handler = getattr(view, "on_response_activity", None)
            if not callable(handler):
                continue
            try:
                handler(request_id, request)
            except RuntimeError:
                continue
        if host.shell_feature.current_page not in ("Chat", "Dashboard"):
            return
        if (host.shell_feature.current_page == "Chat"
                and request.get("chat_id") != host.active_chat_id):
            return
        self.actions.note_turn_minimap_activity(request)
        if host.shell_feature.current_page == "Chat":
            widget = getattr(host.chat_page_feature, "chat_activity", None)
            if widget is not None:
                try:
                    started = request.get("started_at")
                    if (isinstance(started, (int, float))
                            and not isinstance(started, bool)):
                        widget.started = started
                    widget.setText(self._response_activity(request))
                    widget.show()
                except RuntimeError:
                    pass
        keys = ("context_tracker", "dashboard_context_tracker", "dashboard_active_context_tracker")
        trackers = {key: tracker for key in keys
                    if (tracker := host.live_views.get(request_id, key)) is not None}
        if not trackers:
            return
        values = self._context_usage_values(request)
        for key, tracker in trackers.items():
            display_values = values
            if key == "dashboard_active_context_tracker" and values is not None:
                display_values = (f"Context {values[0]}", *values[1:])
            elif key == "dashboard_context_tracker":
                chat = next((chat for chat in self.chats
                             if chat.get('id') == request.get('chat_id')), None)
                display_values = (host.dashboard_feature.dashboard_context_values(chat, request)
                                  if chat is not None else None)
            self._apply_context_tracker(tracker, display_values)

    @staticmethod
    def _apply_context_tracker(tracker, values):
        """Apply one context snapshot to a live label/meter pair.

        Dashboard trackers include their container as a third entry so they can
        keep the row visible while an agent is starting up.
        """
        try:
            text_widget, meter = tracker[0], tracker[1]
            row = tracker[2] if len(tracker) > 2 else None
            if values is None:
                if row is not None:
                    text_widget.setText("Context usage starting…")
                    text_widget.setToolTip("Waiting for the first context report from this agent.")
                    text_widget.show()
                    meter.hide()
                    row.show()
                else:
                    text_widget.hide()
                    meter.hide()
                return
            text, percent, show_meter, tooltip, meter_tooltip = values
            text_widget.setText(text)
            text_widget.setToolTip(tooltip)
            text_widget.show()
            meter.setValue(percent if percent is not None else 0)
            meter.setToolTip(meter_tooltip)
            meter.setVisible(bool(show_meter))
            if row is not None:
                row.show()
        except RuntimeError:
            # The card may have been removed from the dashboard mid-stream.
            pass

    @staticmethod
    def _request_text_has_visible(request, key="content"):
        """Return whether streamed text has non-whitespace without joining parts."""
        try:
            parts = request.get(key + "_parts")
        except AttributeError:
            return False
        if isinstance(parts, list):
            for part in parts:
                if isinstance(part, str) and part.strip():
                    return True
            if parts:
                return False
        value = request.get(key)
        return isinstance(value, str) and bool(value.strip())

    def _context_usage_values(self, request):
        """Return ``(text, percent, show_meter, tooltip, meter_tooltip)``.

        ``percent`` is ``None`` when the model has no known context limit, and
        the whole result is ``None`` when the request's chat is unavailable.
        """
        chat = next((item for item in self.chats if item.get("id") == request.get("chat_id")), None)
        profile = next((item for item in self.connections
                        if item.get("id") == request.get("connection_id")), None)
        if not chat:
            return None
        metrics = request.get("metrics", {})
        reported = metrics.get("context_tokens") if isinstance(metrics, dict) else None
        has_reported = (isinstance(reported, int) and not isinstance(reported, bool)
                        and reported >= 0)
        if is_opencode_agent_provider(profile) or has_reported:
            observed_chars = request.get(
                "observed_stream_chars",
                self._request_text_length(request)
                + self._request_text_length(request, "thinking"))
            estimate = (observed_chars + 3) // 4
            limit = model_context_limit(profile, request.get("model", ""))
            rate = self._observed_stream_rate(request)
            if has_reported:
                # A seeded request carries the previous turn's reported context
                # without a marker for how much of this turn's stream it covers.
                # Treat the whole current stream as pending until the provider
                # reports the first completed step.
                pending_chars = max(0, observed_chars - request.get('context_observed_chars', 0))
                pending_tokens = (pending_chars + 3) // 4
                current_tokens = reported + pending_tokens
                prefix = '~' if pending_tokens else ''
                tooltip = (
                    "Context usage reported by the provider from the latest completed model step. "
                    "New streamed text and thinking are estimated until the next usage report. "
                    f"Observed output rate: {rate:.1f} tokens per second."
                )
                if limit:
                    percent = max(0, min(100, round(current_tokens / max(1, limit) * 100)))
                    return (f"{prefix}{current_tokens:,} tokens ({percent}%) · {rate:.1f} tps",
                            percent, True, tooltip,
                            f"Reported context usage relative to the model's {limit:,}-token context limit.")
                return (f"{prefix}{current_tokens:,} tokens · {rate:.1f} tps",
                        None, False, tooltip, "This model has no published context limit.")
            tooltip = (
                f"Observed output estimate: ~{estimate:,} tokens at {rate:.1f} tokens per second, "
                "based on streamed assistant text and thinking. This does not represent OpenCode's "
                "total session context."
            )
            if limit:
                percent = max(0, min(100, round(estimate / max(1, limit) * 100)))
                return (f"Observed output ~{estimate:,} tokens · {rate:.1f} tps",
                        percent, True, tooltip,
                        (f"Observed output relative to the model's {limit:,}-token context limit; "
                        "not total session context."))
            return (f"Observed output ~{estimate:,} tokens · {rate:.1f} tps",
                    None, False, tooltip, "")
        # Estimate live context from a cached base transcript estimate plus
        # the streamed delta. Rebuilding the whole prompt every few hundred
        # milliseconds is expensive and would also force paged transcripts to
        # materialize completely.
        observed_chars = (
            self._request_text_length(request)
            + self._request_text_length(request, "thinking"))
        now = time.monotonic()
        base_key = (
            id(chat),
            len(chat.get("messages", ()) or ()),
            chat.get("content_chars"),
            chat.get("message_count"),
            chat.get("updated"),
        )
        base = request.get("live_context_base_estimate")
        if (request.get("live_context_base_key") != base_key
                or not isinstance(base, int) or isinstance(base, bool)):
            messages = chat.get("messages", ())
            lazy = bool(
                getattr(messages, "_lazy_messages", False)
                and not getattr(messages, "loaded", False))
            if lazy:
                chars = chat.get("content_chars")
                count = len(messages) if isinstance(messages, (list, tuple)) else 0
                if isinstance(chars, int) and not isinstance(chars, bool) and chars >= 0:
                    overhead_chat = dict(chat)
                    overhead_chat["messages"] = []
                    overhead = self.estimate_context(overhead_chat)
                    if not isinstance(overhead, int) or isinstance(overhead, bool):
                        overhead = 0
                    base = overhead + math.ceil(chars / 4) + 4 * count
                else:
                    window = getattr(messages, "window", None)
                    if callable(window):
                        total = len(messages)
                        recent = window(max(0, total - 32), total)
                    else:
                        recent = []
                    recent_chat = dict(chat)
                    recent_chat["messages"] = recent
                    base = self.estimate_context(recent_chat)
            else:
                base = self.estimate_context(chat)
            if not isinstance(base, int) or isinstance(base, bool):
                base = 0
            request["live_context_base_key"] = base_key
            request["live_context_base_estimate"] = base
        estimate = base + math.ceil((observed_chars + 35) / 4) + 4
        request["live_context_estimate"] = estimate
        request["live_context_estimate_chars"] = observed_chars
        request["live_context_estimate_at"] = now
        limit = model_context_limit(profile, request.get("model", ""))
        rate = self._observed_stream_rate(request)
        tooltip = (
            f"Estimated context: ~{estimate:,} tokens. "
            f"Observed output rate: ~{rate:.1f} tokens per second over the last second, "
            "estimated from streamed assistant text and thinking at four characters per token."
        )
        if limit:
            percent = max(0, min(100, round(estimate / max(1, limit) * 100)))
            return (f"~{estimate:,} tokens ({percent}%) · {rate:.1f} tps", percent, True,
                    tooltip, f"Estimated context: ~{estimate:,} of {limit:,} tokens ({percent}%).")
        return (f"~{estimate:,} tokens · {rate:.1f} tps", None, False, tooltip,
                f"Estimated context: ~{estimate:,} tokens. This model has no published context limit.")

    @staticmethod
    def _timeline_steps(request):
        steps = request.get("execution_steps")
        if not isinstance(steps, list):
            steps = []
            request["execution_steps"] = steps
        return steps

    def _timeline_view(self, request):
        """Return the live response text and steps without stranded prose.

        Prose that precedes a terminal question is promoted into the response
        area while the form is open. Once later output (for example the
        post-answer reasoning) arrives, it belongs in the ordered timeline
        instead, ahead of the question rather than after the visible answer.
        """
        content, steps = final_message_text({
            "content": self._request_text(request),
            "execution_steps": request.get("execution_steps", []),
        })
        closed_at = request.get("text_visible_at")
        policy = transcript_display_policy(self.settings)
        cache_key = (
            _timeline_steps_digest(steps),
            closed_at,
            tuple(sorted(policy.items())),
        )
        try:
            cached = request.get("live_display_steps_cache")
        except (AttributeError, TypeError):
            cached = None
        if cached is not None and cached[0] == cache_key:
            return content, cached[1]
        display = transcript_display_steps(
            steps, self.settings, closed_at=closed_at)
        try:
            request["live_display_steps_cache"] = (cache_key, display)
        except (TypeError, AttributeError):
            pass
        return content, display

    @staticmethod
    def _timeline_event_finished(events):
        if any(event.get("state") in TOOL_ACTIVE_STATES
               for event in events if isinstance(event, dict)):
            return None
        finished = [event.get("finished") for event in events
                    if isinstance(event, dict)
                    and isinstance(event.get("finished"), (int, float))
                    and not isinstance(event.get("finished"), bool)]
        return max(finished) if finished else None

    @classmethod
    def _close_timeline_step(cls, steps, at=None):
        if not steps or not isinstance(steps[-1], dict):
            return
        step = steps[-1]
        if step.get("finished") is None:
            step["finished"] = (at if isinstance(at, (int, float))
                                and not isinstance(at, bool) else time.time())

    def _sync_trace(self, request, request_id=None, *, immediate=False):
        """Route a trace refresh through the dirty-stream coalescer.

        By default this only marks the canonical (re-read) request dirty and
        queues a coalesced render; ``_flush_stream_updates`` then performs a
        single ``set_steps``. Approval transitions pass ``immediate=True`` so
        approval controls never wait for the coalescer. Returns whether the
        trace widget was rendered synchronously.
        """
        host = self.host
        request_id = self._request_id_for(request, request_id)
        canonical = self.requests.get(request_id) if request_id else None
        target = canonical if canonical is not None else request
        trace = host.live_views.get(request_id, "trace_widget") if request_id else None
        if trace is None:
            # Nothing to render into yet; do not accumulate dirty state that
            # a later flush would replay against a rebuilt trace.
            return False
        _content, steps = self._timeline_view(target)
        if immediate:
            rendered = True
            batch = getattr(self.actions, "scroll_repaint_batch", None)
            try:
                with batch(trace) if callable(batch) else nullcontext():
                    trace.set_steps(steps, live=True)
            except RuntimeError:
                rendered = False
            self._set_trace_dirty(target, False)
            if request is not target:
                self._set_trace_dirty(request, False)
            return rendered
        self._set_trace_dirty(target, True)
        if request is not target:
            self._set_trace_dirty(request, True)
        if request_id:
            self._queue_stream_render(request_id)
        return False

    def _follow_live_output(self, request):
        host = self.host
        if (request and host.shell_feature.current_page == "Chat"
                and request.get("chat_id") == host.active_chat_id):
            self.actions.schedule_scroll_to_bottom()

    def _on_request_step(self, request_id, data):
        request = self.requests.get(request_id)
        if not request or not isinstance(data, dict):
            return
        phase = data.get('phase')
        steps = self._timeline_steps(request)
        step_id = data.get('step_id')
        if isinstance(step_id, str) and step_id:
            request['active_step_id'] = step_id
        if phase == 'started':
            started = data.get('started')
            started = started if isinstance(started, (int, float)) else time.time()
            if steps and steps[-1].get('finished') is None:
                self._close_timeline_step(steps, started)
            request['active_step_started'] = started
        elif phase == 'ended':
            finished = data.get('finished')
            finished = finished if isinstance(finished, (int, float)) else time.time()
            if steps and steps[-1].get('finished') is None:
                self._close_timeline_step(steps, finished)
            request.pop('active_step_started', None)
            request.pop('active_step_id', None)
            # Deferred through the dirty-stream path; the coalesced flush
            # schedules follow-to-bottom after its repaint batch instead of
            # racing the deferred trace update here.
            self._sync_trace(request, request_id)
        self._publish_session(
            request.get("chat_id"), "turn_updated",
            request_id=request_id, stream="step", phase=str(phase or ""))

    def _capture_intermediate_text(self, request_id, request, event=None):
        """Move streamed prose into the timeline before a tool call.

        Question tools are included: prose before a question is not the final
        answer. Keeping it in the timeline ahead of the question prevents
        output produced after the operator answers from rendering above it.
        When a turn really does end on a question, ``final_message_text``
        promotes that prose back into the response area.
        """
        content = self._request_text(request)
        if not content.strip():
            self._clear_request_text(request, "content")
            return False
        steps = self._timeline_steps(request)
        self._close_timeline_step(steps)
        started = request.get('text_visible_at')
        if not (isinstance(started, (int, float))
                and not isinstance(started, bool)):
            started = time.time()
        step = {"kind": "text", "text": content.strip(),
                "started": started, "finished": time.time()}
        if request.get("active_step_id"):
            step["step_id"] = request["active_step_id"]
        steps.append(step)
        self._clear_request_text(request, "content")
        request.pop('text_visible_at', None)
        self._queue_stream_render(request_id)
        return True

    def _timeline_add_tool(self, request, event, request_id=None, *, immediate=False):
        steps = self._timeline_steps(request)
        call_id = event.get("id")
        found = False
        for step in steps:
            if not isinstance(step, dict) or step.get("kind") != "tools":
                continue
            events = step.get("events")
            if not isinstance(events, list):
                events = []
                step["events"] = events
            for index, existing in enumerate(events):
                if isinstance(existing, dict) and existing.get("id") == call_id:
                    events[index] = event
                    found = True
                    break
            if found:
                step["finished"] = self._timeline_event_finished(events)
                break
        if not found:
            started = event.get("started")
            if not isinstance(started, (int, float)) or isinstance(started, bool):
                started = time.time()
            request.pop('text_visible_at', None)
            if steps and isinstance(steps[-1], dict) and steps[-1].get("kind") == "tools":
                step = steps[-1]
                events = step.setdefault("events", [])
                if not isinstance(events, list):
                    events = []
                    step["events"] = events
                events.append(event)
                step.setdefault("started", started)
                if request.get('active_step_id'):
                    step.setdefault('step_id', request['active_step_id'])
            else:
                self._close_timeline_step(steps, started)
                step = {"kind": "tools", "events": [event],
                        "started": started, "finished": None}
                if request.get('active_step_id'):
                    step['step_id'] = request['active_step_id']
                steps.append(step)
            step["finished"] = self._timeline_event_finished(step.get("events") or [])
        self._sync_trace(request, request_id, immediate=immediate)

    def _finalize_execution_steps(self, request, at=None):
        steps = self._timeline_steps(request)
        finished = at if isinstance(at, (int, float)) and not isinstance(at, bool) else time.time()
        clean = []
        for step in steps:
            if not isinstance(step, dict):
                continue
            kind = step.get("kind")
            if kind in ("thinking", "text"):
                text = step.get("text")
                if not isinstance(text, str) or not text:
                    continue
                step["version"] = 1
                if len(text) > MAX_EXECUTION_THINKING_CHARS:
                    step["text"] = text[:MAX_EXECUTION_THINKING_CHARS]
                    step["truncated"] = True
                if step.get("finished") is None:
                    step["finished"] = finished
                clean.append(step)
            elif kind == "tools":
                events = step.get("events")
                events = [event for event in events if isinstance(event, dict)] \
                    if isinstance(events, list) else []
                if not events:
                    continue
                step["version"] = 1
                # Marks transcripts recorded with approval-wait timing, so
                # older history can omit Worked durations instead of
                # accidentally counting approval time.
                step["approval_tracked"] = True
                if len(events) > MAX_EXECUTION_STEP_EVENTS:
                    step["events"] = events[-MAX_EXECUTION_STEP_EVENTS:]
                    step["truncated"] = True
                else:
                    step["events"] = events
                if step.get("finished") is None:
                    step["finished"] = self._timeline_event_finished(step["events"]) or finished
                clean.append(step)
        clean = clean[-MAX_EXECUTION_STEPS:]
        existing_content = self._request_text(request)
        content, clean = final_message_text({
            "content": existing_content,
            "execution_steps": clean,
        })
        if content != existing_content:
            request["content"] = content
            for key in ("content_parts", "content_dirty", "content_length"):
                request.pop(key, None)
        request["execution_steps"] = clean
        return clean

    def _on_content(self, request_id, text):
        host = self.host
        request = self.requests.get(request_id)
        if request:
            self._turn_event(request_id, OutputReceived())
            request = self.requests[request_id]
            if self._mark_first_output(request):
                self.actions.mark_connection_available(
                    request.get("connection_id", ""))
            self._record_observed_stream(request, text)
            request['observed_stream_chars'] = request.get(
                'observed_stream_chars',
                self._request_text_length(request)
                + self._request_text_length(request, 'thinking')) + len(text)
            visible_chunk = bool(text.strip())
            previously_visible = (
                self._request_text_has_visible(request, "content")
                if visible_chunk else False)
            self._append_request_text(request, "content", text)
            if visible_chunk and not previously_visible:
                request['text_visible_at'] = time.time()
            steps = self._timeline_steps(request)
            if visible_chunk and steps and isinstance(steps[-1], dict):
                last = steps[-1]
                active_tool = (
                    last.get("kind") == "tools"
                    and any(event.get("state") in TOOL_ACTIVE_STATES
                            for event in last.get("events") or []
                            if isinstance(event, dict))
                )
                if last.get("kind") in ("thinking", "tools") \
                        and last.get("finished") is None and not active_tool:
                    self._close_timeline_step(steps)
            # A background conversation must never flag the conversation the
            # reader is currently viewing. The scroll intent belongs to the
            # active chat, so only its own output may turn "Latest reply" into
            # "New reply".
            if (request.get("chat_id") == host.active_chat_id
                    and not host.chat_page_feature.scroll_following()):
                host.chat_page_feature.mark_scroll_unread()
            self._queue_stream_render(request_id)
            self._publish_session(
                request.get("chat_id"), "turn_updated",
                request_id=request_id, stream="content", text=text)

    def _on_thinking(self, request_id, text):
        request = self.requests.get(request_id)
        if request:
            self._turn_event(request_id, OutputReceived())
            request = self.requests[request_id]
            text = text if isinstance(text, str) else str(text or "")
            if self._mark_first_output(request):
                self.actions.mark_connection_available(
                    request.get("connection_id", ""))
            self._record_observed_stream(request, text)
            request['observed_stream_chars'] = request.get(
                'observed_stream_chars',
                self._request_text_length(request)
                + self._request_text_length(request, 'thinking')) + len(text)
            self._append_request_text(request, "thinking", text)
            steps = self._timeline_steps(request)
            if steps and isinstance(steps[-1], dict) and steps[-1].get("kind") == "thinking":
                step = steps[-1]
                if step.get("finished") is not None:
                    request.pop('text_visible_at', None)
                existing = step.get("text")
                existing = existing if isinstance(existing, str) else ""
                if len(existing) < MAX_EXECUTION_THINKING_CHARS:
                    remaining = MAX_EXECUTION_THINKING_CHARS - len(existing)
                    step["text"] = existing + text[:remaining]
                    if len(text) > remaining:
                        step["truncated"] = True
                elif text:
                    step["truncated"] = True
                step["finished"] = None
            else:
                self._close_timeline_step(steps)
                request.pop('text_visible_at', None)
                step = {"kind": "thinking", "text": text[:MAX_EXECUTION_THINKING_CHARS],
                        "started": time.time(), "finished": None}
                if len(text) > MAX_EXECUTION_THINKING_CHARS:
                    step["truncated"] = True
                if request.get('active_step_id'):
                    step['step_id'] = request['active_step_id']
                steps.append(step)
            self._queue_stream_render(request_id)
            self._publish_session(
                request.get("chat_id"), "turn_updated",
                request_id=request_id, stream="thinking", text=text)

    def _on_tool_activity(self, request_id, tool_name):
        request = self.requests.get(request_id)
        if request:
            self.show_status(f"{request.get('model', 'Model')} is using project tool: {tool_name}")

    @staticmethod
    def _track_approval_wait(event, previous):
        """Record how long an approval prompt was open on the tool event."""
        if not isinstance(event, dict):
            return event
        original = event.get('metadata')
        metadata = dict(original) if isinstance(original, dict) else {}
        previous_metadata = (
            previous.get('metadata') if isinstance(previous, dict) else None)
        previous_metadata = (
            previous_metadata if isinstance(previous_metadata, dict) else {})
        prior_wait = previous_metadata.get('approval_wait_seconds')
        if (isinstance(prior_wait, (int, float))
                and not isinstance(prior_wait, bool)
                and 'approval_wait_seconds' not in metadata):
            metadata['approval_wait_seconds'] = max(0.0, float(prior_wait))
        now = time.time()
        if event.get('state') == 'awaiting_approval':
            requested = metadata.get('approval_requested_at')
            if not (isinstance(requested, (int, float))
                    and not isinstance(requested, bool)):
                prev_requested = previous_metadata.get('approval_requested_at')
                if (isinstance(prev_requested, (int, float))
                        and not isinstance(prev_requested, bool)):
                    metadata['approval_requested_at'] = float(prev_requested)
                else:
                    metadata['approval_requested_at'] = now
        elif isinstance(previous, dict) \
                and previous.get('state') == 'awaiting_approval':
            requested = previous_metadata.get('approval_requested_at')
            if not (isinstance(requested, (int, float))
                    and not isinstance(requested, bool)):
                requested = previous.get('started')
            if isinstance(requested, (int, float)) \
                    and not isinstance(requested, bool):
                base_wait = metadata.get('approval_wait_seconds', 0.0)
                if not (isinstance(base_wait, (int, float))
                        and not isinstance(base_wait, bool)):
                    base_wait = 0.0
                metadata['approval_wait_seconds'] = (
                    max(0.0, float(base_wait)) + max(0.0, now - float(requested)))
        if metadata == (original if isinstance(original, dict) else {}):
            return event
        return dict(event, metadata=metadata)

    def _on_tool_event(self, request_id, event):
        host = self.host
        request = self.requests.get(request_id)
        if not request:
            return
        events = request.setdefault("tool_events", [])
        previous = next((i for i, value in enumerate(events) if value.get("id") == event.get("id")), None)
        previous_event = events[previous] if previous is not None else None
        previous_state = previous_event.get("state") if isinstance(previous_event, dict) else None
        event = self._track_approval_wait(event, previous_event)
        state = event.get("state")
        if (previous_state in ("completed", "failed", "denied", "cancelled")
                and state in ("streaming", "running", "awaiting_approval")):
            return
        if previous is None:
            self._capture_intermediate_text(request_id, request, event)
            events.append(event)
        else:
            events[previous] = event
        was_awaiting = bool(request.get("awaiting_approval"))
        request["awaiting_approval"] = any(item.get("state") == "awaiting_approval" for item in events)
        awaiting_changed = bool(request["awaiting_approval"]) != was_awaiting
        if request["awaiting_approval"]:
            self._turn_event(request_id, ApprovalRequested())
        elif previous_state == "awaiting_approval":
            self._turn_event(request_id, ApprovalResolved())
        else:
            self._turn_event(request_id, OutputReceived())
            request = self.requests[request_id]
        # Lifecycle dispatch stores a fresh record, so re-read the canonical
        # request before rendering. Holding the previous object would make the
        # trace lookup (and the approval prompt) silently miss this event.
        request = self.requests.get(request_id) or request
        if awaiting_changed:
            notify = getattr(self, "notify_work_changed", None)
            if callable(notify):
                notify()
        self._refresh_response_activity(request, request_id)
        toast = getattr(host, "toast", None)
        if not request["awaiting_approval"]:
            if (toast is not None
                    and getattr(toast, "approval_request_id", None) == request_id):
                toast.hide()
                toast.approval_request_id = None
            dismiss_notifications = getattr(
                self.actions, "dismiss_request_notifications", None)
            if callable(dismiss_notifications):
                dismiss_notifications(request_id)
        # Approval transitions (entering or leaving ``awaiting_approval``)
        # render immediately so controls appear/disappear without waiting
        # for the coalescer; ordinary progress is deferred to the flush,
        # which also schedules follow-to-bottom after its batch.
        approval_transition = (
            state == "awaiting_approval" or previous_state == "awaiting_approval")
        self._timeline_add_tool(request, event, request_id,
                                immediate=approval_transition)
        if approval_transition:
            self._follow_live_output(request)
        self._on_written_file_event(request, event)
        if (state != previous_state
                and 'awaiting_approval' in (state, previous_state)):
            self.render_dashboard()
        kind = ("approval_changed" if approval_transition
                else "turn_updated")
        self._publish_session(
            request.get("chat_id"), kind,
            request_id=request_id, event_id=event.get("id"),
            state=state, awaiting=bool(request.get("awaiting_approval")),
            call_id=event.get("id"))
        self.inspector_changed()


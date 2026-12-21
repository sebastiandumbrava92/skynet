"""Chat tool approvals, terminal outcomes, and queued dispatch."""

from contextlib import nullcontext

from skynet.chat.requests import TerminalOutcome


class ChatFinalizationMixin:
    def _open_chat_at_bottom(self, chat_id):
        """Open the conversation at its live request, not an old scroll."""
        actions = getattr(self, "actions", None)
        loader = getattr(actions, "load_chat_at_bottom", None)
        if callable(loader):
            loader(chat_id)
            return
        self.load_chat(chat_id)

    def _remember_always_allow(self, request_id, call_id, name="", project_root=""):
        request = self.requests.get(request_id) or {}
        event = next((item for item in request.get("tool_events", [])
                      if isinstance(item, dict) and str(item.get("id")) == str(call_id)), None)
        if event:
            if (event.get("metadata") or {}).get("external"):
                return False
            name = event.get("name") or name
            project_root = event.get("project_root") or project_root
        if not project_root:
            chat = next((item for item in self.chats
                         if item.get("id") == request.get("chat_id")), None)
            project_root = (chat or {}).get("project_root", "")
        project_root = self.actions.normalize_project_root(project_root)
        name = name if isinstance(name, str) else ""
        if not name or not project_root:
            return False
        self.actions.add_approval_rule(project_root, name)
        worker = self.workers.get(request_id)
        runtime = getattr(worker, "tool_runtime", None)
        if runtime is not None:
            allowed = runtime.policy.get("allowed_tools")
            if not isinstance(allowed, list):
                allowed = []
                runtime.policy["allowed_tools"] = allowed
            if name not in allowed:
                allowed.append(name)
        return True

    def _always_allow_inline(self, request_id, call_id):
        worker = self.workers.get(request_id)
        remote = bool(getattr(worker, "always_managed_remotely", False))
        if not remote:
            self._remember_always_allow(request_id, call_id)
        if worker is not None:
            if hasattr(worker, "resolve_approval_always"):
                worker.resolve_approval_always(call_id)
            else:
                worker.resolve_approval(call_id, True)

    def _resolve_inline_approval(self, request_id, call_id, allowed):
        worker = self.workers.get(request_id)
        if worker is not None:
            worker.resolve_approval(call_id, allowed)

    def _on_tool_approval_requested(self, request_id, proposal):
        host = self.host
        worker = self.workers.get(request_id)
        if not worker:
            return
        if host.closing or worker.cancelled or request_id not in self.requests:
            worker.resolve_approval(proposal["id"], False)
            return
        request = self.requests.get(request_id)
        if request is not None:
            self._publish_session(
                request.get("chat_id"), "approval_changed",
                request_id=request_id, call_id=proposal.get("id"),
                awaiting=True)
        if (host.shell_feature.current_page == "Chat" and request
                and request.get("chat_id") == host.active_chat_id):
            attention = getattr(self.actions, "attention", None)
            if callable(attention):
                attention(request_id)
            details = host.live_views.get(request_id, "trace_widget") or request.get("tool_details")
            # The generic worker may emit approval_requested without a
            # preceding tool_event, so refresh the trace synchronously (and
            # clear any coalesced dirty state) before revealing controls.
            # OpenCode ordering (tool_event first) makes this a no-op repeat
            # of the card that is already there.
            shown = False
            if details is not None:
                batch = getattr(self.actions, "scroll_repaint_batch", None)
                with batch(details) if callable(batch) else nullcontext():
                    sync_trace = getattr(self, "_sync_trace", None)
                    if callable(sync_trace):
                        sync_trace(request, request_id, immediate=True)
                    shown = bool(details.show_approval(proposal["id"]))
            if shown:
                self._follow_live_output(request)
                # The approval card is already visible, but the OS alert still
                # matters when the window is in the background.
                if not (hasattr(host, "isActiveWindow") and host.isActiveWindow()):
                    self.notify_needs_input(request, "approval")
                return
        if request is not None:
            request["awaiting_approval"] = True
            notify = getattr(self, "notify_work_changed", None)
            if callable(notify):
                notify()
            self.render_dashboard()
            self.show_toast(
                "An agent action needs your approval.", "Review",
                lambda cid=request["chat_id"]: self._open_chat_at_bottom(cid),
                timeout=0)
            if hasattr(host, "toast"):
                host.toast.approval_request_id = request_id
            self.notify_needs_input(request, "approval")

    def _on_chat_finished(self, request_id):
        request = self.requests.get(request_id)
        if not request:
            return
        self.actions.mark_connection_available(request.get("connection_id", ""))
        compact = request.get("kind") == "compact"
        status = "" if compact else ("empty" if not (
            self._request_text(request) or self._request_text(request, "thinking")
            or request.get("tool_events") or request.get("steering_saved")) else "")
        self._finalize_generation(request_id, status=status)
        self._set_request_idle()
        if not compact:
            self.show_status(
                "Response complete" if not status else "Model returned no text",
                4000)

    def _on_chat_stopped(self, request_id):
        request = self.requests.get(request_id)
        if not request:
            return
        compact = request.get("kind") == "compact"
        pending_form = bool(request.get("forms"))
        self._finalize_generation(request_id, status="stopped")
        self._set_request_idle()
        if not compact:
            self.show_status(
                "Generation stopped · partial response saved · question dismissed"
                if pending_form else
                "Generation stopped · partial response saved", 5000)

    def _on_chat_failed(self, request_id, error):
        host = self.host
        request = self.requests.get(request_id)
        if not request or host.closing:
            return
        compact = request.get("kind") == "compact"
        if not compact:
            self.actions.record_diagnostic(
                'Request failed', {'model': request.get('model'), 'error': error})
        self._finalize_generation(request_id, status="failed", error=error)
        self._set_request_idle()
        if not compact:
            self.show_status(
                "Request failed · details are saved in the conversation", 8000)
            self.show_toast("Request failed. See the conversation for details.")

    @staticmethod
    def _brain_terminal_state(status, error, resolved):
        kind = getattr(resolved, "value", None)
        if not isinstance(kind, str):
            kind = resolved if isinstance(resolved, str) else None
        if kind is None:
            # Compatibility fallback for injected finish_generation stubs.
            if status == "failed":
                return "error"
            if status in ("", "completed"):
                return "done"
            return "idle"
        if kind == "failed":
            return "error"
        if kind == "completed":
            return "done"
        # Empty/stopped/disconnected/discarded turns return to idle without
        # flashing the failure or completion animation.
        return "idle"

    def _finalize_generation(self, request_id, status="", error=""):
        request = self.requests.get(request_id)
        chat_id = request.get("chat_id") if request is not None else None
        result = self.finish_generation(
            request_id, TerminalOutcome(kind=status or "completed", error=error))
        terminal_state = self._brain_terminal_state(status, error, result)
        # Token-rate activity is updated from remaining requests. The finish
        # flourish only plays when no other background work remains.
        actions = getattr(self, "actions", None)
        if not getattr(self, "requests", None):
            if terminal_state == "error":
                setter = getattr(actions, "error_brain_activity", None)
                if callable(setter):
                    setter()
            elif terminal_state == "done":
                setter = getattr(actions, "finish_brain_activity", None)
                if callable(setter):
                    setter()
        sync_activity = getattr(self, "_sync_brain_activity", None)
        if callable(sync_activity):
            sync_activity()
        if chat_id:
            self._publish_session(
                chat_id, "turn_finalized",
                request_id=request_id, status=status, error=error)
        return result

    def _dispatch_queued(self, chat_id):
        host = self.host
        if host.closing or self.request_for_chat(chat_id)[0]:
            return
        item = self.queue.peek(chat_id)
        if item is None or not any(c["id"] == chat_id for c in self.chats):
            return
        chat = next(c for c in self.chats if c["id"] == chat_id)
        if item.get("project_root", chat.get("project_root", "")) != chat.get("project_root", ""):
            self.show_status("Queued message paused: restore its original project or remove it.", 7000)
            return
        if not any(p["id"] == item["connection_id"] for p in self.connections):
            self.show_status("Queued message paused: its connection is unavailable.", 7000)
            return
        if not item.get("model"):
            self.show_status("Queued message paused: choose a model before resuming.", 7000)
            return
        self.queue.pop_next(chat_id)
        accepted = self._send_message(queued=item)
        if not accepted:
            self.queue.prepend(chat_id, item)
        self.refresh_queue()

    def _set_request_idle(self):
        self._set_generation_active(False)


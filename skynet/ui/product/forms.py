"""Server form lifecycle, phase updates, and draft capture."""

from copy import deepcopy


class ProductFormMixin:
    def _publish_form_event(self, request, kind, **payload):
        if request is None:
            return
        chat_id = request.get("chat_id")
        if not chat_id:
            return
        host = getattr(self, "host", None)
        registry = getattr(host, "session_registry", None)
        if registry is None:
            window = getattr(host, "window", None)
            registry = getattr(window, "session_registry", None)
        if registry is None:
            runtime = getattr(self, "session_runtime", None)
            registry = getattr(runtime, "sessions", None)
        if registry is not None:
            registry.publish(chat_id, kind, payload)

    @staticmethod
    def _resolved_form_ids(request):
        results = request.get('form_results') if request is not None else None
        if not isinstance(results, list):
            return set()
        return {
            item.get('id') for item in results
            if isinstance(item, dict) and item.get('id')
        }

    def _on_form_requested(self, request_id, form):
        request = self.requests.get(request_id)
        worker = self.workers.get(request_id)
        if not request or (worker and worker.cancelled):
            return
        if not isinstance(form, dict) or not form.get('id'):
            return
        form_id = form['id']
        if form_id in self._resolved_form_ids(request):
            return
        forms = request.get('forms')
        if not isinstance(forms, dict):
            forms = {}
            request['forms'] = forms
        existing = forms.get(form_id)
        is_new = not isinstance(existing, dict)
        if not is_new:
            if existing.get('_submitting'):
                if worker is not None and not getattr(worker, 'cancelled', False):
                    return
                # The owning worker is gone. No update can arrive, so rebuild
                # the card as enabled instead of stranding a disabled form.
                existing['_submitting'] = False
                existing.pop('_pending_action', None)
            merged = deepcopy(form)
            if existing.get('_draft') is not None:
                merged['_draft'] = deepcopy(existing['_draft'])
            action = existing.get('_pending_action')
            if action:
                merged['_pending_action'] = action
            forms[form_id] = merged
        else:
            forms[form_id] = deepcopy(form)
        request['phase'] = 'Waiting for your answer'
        callback = getattr(self, 'work_changed', None)
        if callable(callback):
            callback()
        if request.get('chat_id') == self.form_surface.active_chat_id():
            self.render_chat()
        elif is_new:
            self.show_toast('An agent needs an answer.', 'Open',
                            lambda: self._open_chat_at_bottom(request['chat_id']),
                            timeout=0)
            self.form_surface.mark_prompt(request_id)
        self.refresh_dashboard()
        if is_new:
            self._notify_needs_input(request, 'form')
        self._publish_form_event(
            request, "form_changed", request_id=request_id,
            form_id=form_id, event="requested")

    def _on_form_updated(self, request_id, update):
        request = self.requests.get(request_id)
        if not request:
            return
        form_id = update.get('id')
        forms = request.get('forms')
        forms = forms if isinstance(forms, dict) else {}
        if update.get('error'):
            form = forms.get(form_id)
            if isinstance(form, dict):
                form['_submitting'] = False
                form.pop('_pending_action', None)
                form.pop('_cancelled', None)
            error = self._redact(update['error'])
            shown = self.form_surface.show_error(request_id, form_id, error)
            if not shown:
                self.show_toast('Could not send the answer: ' + error, timeout=8000)
            self.refresh_dashboard()
            return
        form = forms.pop(form_id, None)
        if isinstance(form, dict):
            action = form.get('_pending_action')
            state = update.get('state') or (
                'cancelled' if action == 'dismiss'
                or form.get('_cancelled') else 'answered')
            result = {
                'id': form_id,
                'title': form.get('title', 'Question'),
                'state': state,
            }
            reason = update.get('reason')
            if isinstance(reason, str) and reason:
                result['reason'] = reason
            results = request.setdefault('form_results', [])
            if not any(
                    isinstance(item, dict) and item.get('id') == form_id
                    for item in results):
                results.append(result)
        if not forms:
            request['phase'] = ''
            self.form_surface.dismiss_prompt(request_id)
            self._dismiss_request_notifications(request_id)
        callback = getattr(self, 'work_changed', None)
        if callable(callback):
            callback()
        # The sidebar "needs answer" marker is derived from ``forms``. Refresh
        # it here as well; otherwise the attention dot survives until some
        # unrelated action rebuilds the recents list.
        self.refresh_dashboard()
        if request.get('chat_id') == self.form_surface.active_chat_id():
            self.render_chat()
        self._publish_form_event(
            request, "form_changed", request_id=request_id,
            form_id=form_id, event="updated")

    def _open_chat_at_bottom(self, chat_id):
        loader = getattr(getattr(self, 'actions', None),
                         'load_chat_at_bottom', None)
        if callable(loader):
            loader(chat_id)
            return
        self.load_chat(chat_id)

    def _form_action_failed(self, request_id, form_id, message):
        """Re-enable the answer form and explain why it did not go out."""
        request = self.requests.get(request_id)
        forms = request.get('forms') if request is not None else None
        form = forms.get(form_id) if isinstance(forms, dict) else None
        if isinstance(form, dict):
            form['_submitting'] = False
            form.pop('_pending_action', None)
        shown = self.form_surface.show_error(request_id, form_id, message)
        if not shown:
            self.show_toast(message, timeout=8000)
        diagnostic = getattr(self, 'record_diagnostic', None)
        if callable(diagnostic):
            diagnostic('Form answer not sent', {
                'request': request_id,
                'form': form_id,
                'error': message,
            })

    def _promote_recent_for_prompt(self, request):
        """Move a conversation to the top after the user answers the agent."""
        chat_id = request.get('chat_id') if request is not None else None
        recents = getattr(self, 'recents', None)
        if not chat_id or recents is None:
            return
        host = getattr(self, "host", None)
        controller = getattr(host, "mirror_controller", None)
        if controller is None:
            window = getattr(host, "window", None)
            controller = getattr(window, "mirror_controller", None)
        if controller is not None and controller.has_mirror(chat_id):
            # Mirrored activity updates conversation state without reordering
            # or selecting main's sidebar.
            return
        recents.mark_active(chat_id)
        save = getattr(self, 'save', None)
        if callable(save):
            save()
        actions = getattr(self, 'actions', None)
        render = getattr(actions, 'render_sidebar_recent', None)
        if callable(render):
            render()

    def _submit_form(self, request_id, form_id, answer):
        # Live turns are TurnRecord values (mapping-compatible, but not dicts).
        request = self.requests.get(request_id)
        forms = request.get('forms') if request is not None else None
        form = forms.get(form_id) if isinstance(forms, dict) else None
        worker = self.workers.get(request_id)
        if not isinstance(form, dict):
            self._form_action_failed(
                request_id, form_id,
                'This question is no longer available. Stop the response or '
                'wait for the agent to continue.')
            return False
        if form.get('_submitting'):
            return False
        if worker is None or not hasattr(worker, 'reply_form'):
            self._form_action_failed(
                request_id, form_id,
                'The agent is no longer waiting for this answer.')
            return False
        if getattr(worker, 'cancelled', False):
            self._form_action_failed(
                request_id, form_id,
                'The response was stopped before the answer was sent.')
            return False
        form['_submitting'] = True
        form['_pending_action'] = 'submit'
        form.pop('_cancelled', None)
        try:
            worker.reply_form(form_id, answer)
        except Exception as exc:  # noqa: BLE001 - boundary: keep the form usable
            self._form_action_failed(
                request_id, form_id,
                'Could not send the answer: ' + self._redact(str(exc)))
            return False
        self._promote_recent_for_prompt(request)
        return True

    def _dismiss_form(self, request_id, form_id):
        request = self.requests.get(request_id)
        forms = request.get('forms') if request is not None else None
        form = forms.get(form_id) if isinstance(forms, dict) else None
        worker = self.workers.get(request_id)
        if not isinstance(form, dict):
            self._form_action_failed(
                request_id, form_id,
                'This question is no longer available. Stop the response or '
                'wait for the agent to continue.')
            return False
        if form.get('_submitting'):
            return False
        if worker is None or not hasattr(worker, 'cancel_form'):
            self._form_action_failed(
                request_id, form_id,
                'The agent is no longer waiting for this answer.')
            return False
        if getattr(worker, 'cancelled', False):
            self._form_action_failed(
                request_id, form_id,
                'The response was stopped before the question was dismissed.')
            return False
        form['_submitting'] = True
        form['_pending_action'] = 'dismiss'
        try:
            worker.cancel_form(form_id)
        except Exception as exc:  # noqa: BLE001 - boundary: keep the form usable
            self._form_action_failed(
                request_id, form_id,
                'Could not dismiss the question: ' + self._redact(str(exc)))
            return False
        return True

    def _dismiss_request_notifications(self, request_id):
        notifier = getattr(getattr(self, 'host', None), 'notifier', None)
        close = getattr(notifier, 'close_for_request', None)
        if callable(close):
            close(request_id, 'form')

    def _on_request_phase(self, request_id, phase):
        request = self.requests.get(request_id)
        if not request:
            return
        previous = request.get('phase')
        request['phase'] = phase
        self.refresh_response_activity(request)
        if phase == previous:
            return
        self.refresh_dashboard()
        if self.form_surface.current_page() == 'History':
            self.refresh_history()


    def _capture_form_drafts(self):
        for request_id, request in self.requests.items():
            forms = request.get('forms')
            if not isinstance(forms, dict) or not forms:
                continue
            for form_id, draft in self.form_surface.drafts(
                    request_id, set(forms)).items():
                form = forms.get(form_id)
                if isinstance(form, dict):
                    form['_draft'] = draft

"""Product form lifecycle: never strand an answer form without feedback."""

from __future__ import annotations

from skynet.ui.product.forms import ProductFormMixin

CHAT_ID = "chat-1"
REQUEST_ID = "request-1"
FORM_ID = "frm_1"


class FakeFormSurface:
    def __init__(self):
        self.active = CHAT_ID
        self.errors = []

    def active_chat_id(self):
        return self.active

    def current_page(self):
        return "Chat"

    def mark_prompt(self, request_id):
        pass

    def dismiss_prompt(self, request_id):
        pass

    def show_error(self, request_id, form_id, message):
        self.errors.append((request_id, form_id, message))
        return True

    def drafts(self, request_id, form_ids):
        return {}


class FakeWorker:
    cancelled = False

    def __init__(self, error=None):
        self.error = error
        self.replies = []
        self.cancels = []

    def reply_form(self, form_id, answer):
        if self.error is not None:
            raise self.error
        self.replies.append((form_id, answer))

    def cancel_form(self, form_id):
        if self.error is not None:
            raise self.error
        self.cancels.append(form_id)


class FakeRecents:
    def __init__(self):
        self.promoted = []

    def mark_active(self, chat_id):
        self.promoted.append(chat_id)


class FakeActions:
    def __init__(self):
        self.rendered = 0

    def render_sidebar_recent(self):
        self.rendered += 1


class FormOwner(ProductFormMixin):
    def __init__(self, worker=None):
        self.requests = {
            REQUEST_ID: {
                "chat_id": CHAT_ID,
                "phase": "Waiting for your answer",
                "forms": {FORM_ID: _form()},
            },
        }
        self.workers = {REQUEST_ID: worker} if worker is not None else {}
        self.form_surface = FakeFormSurface()
        self.rendered = []
        self.toasts = []
        self.notified = []
        self.diagnostics = []

    def render_chat(self):
        self.rendered.append(True)

    def refresh_dashboard(self):
        pass

    def load_chat(self, chat_id):
        pass

    def show_toast(self, *args, **kwargs):
        self.toasts.append((args, kwargs))

    def _notify_needs_input(self, request, kind):
        self.notified.append((request, kind))

    def _redact(self, value):
        return value

    def record_diagnostic(self, *args):
        self.diagnostics.append(args)

    def form(self):
        return self.requests[REQUEST_ID]["forms"][FORM_ID]


def _form(**overrides):
    form = {
        "id": FORM_ID,
        "title": "Questions",
        "fields": [{
            "key": "q0",
            "title": "Choice",
            "type": "string",
            "options": ["One", "Two"],
        }],
    }
    form.update(overrides)
    return form


def test_submit_starting_the_worker_marks_the_form_submitting():
    worker = FakeWorker()
    owner = FormOwner(worker)

    assert owner._submit_form(REQUEST_ID, FORM_ID, {"q0": "One"}) is True
    assert worker.replies == [(FORM_ID, {"q0": "One"})]
    assert owner.form()["_submitting"] is True
    assert owner.form()["_pending_action"] == "submit"
    assert owner.form_surface.errors == []


def test_answering_a_question_promotes_the_conversation():
    owner = FormOwner(FakeWorker())
    owner.recents = FakeRecents()
    owner.actions = FakeActions()
    saved = []
    owner.save = lambda: saved.append(True)

    assert owner._submit_form(REQUEST_ID, FORM_ID, {"q0": "One"}) is True

    assert owner.recents.promoted == [CHAT_ID]
    assert owner.actions.rendered == 1
    assert saved == [True]


def test_dismissing_a_question_does_not_promote_the_conversation():
    owner = FormOwner(FakeWorker())
    owner.recents = FakeRecents()

    assert owner._dismiss_form(REQUEST_ID, FORM_ID) is True

    assert owner.recents.promoted == []


def test_a_failed_answer_does_not_promote_the_conversation():
    owner = FormOwner(FakeWorker(error=RuntimeError("spawn failed")))
    owner.recents = FakeRecents()

    assert owner._submit_form(REQUEST_ID, FORM_ID, {"q0": "One"}) is False

    assert owner.recents.promoted == []


def test_submit_without_a_worker_reenables_the_form_and_explains():
    owner = FormOwner()

    assert owner._submit_form(REQUEST_ID, FORM_ID, {"q0": "One"}) is False
    assert owner.form()["_submitting"] is False
    assert owner.form_surface.errors
    assert "no longer waiting" in owner.form_surface.errors[0][2]
    assert owner.diagnostics


def test_submit_with_a_cancelled_worker_reenables_the_form():
    worker = FakeWorker()
    worker.cancelled = True
    owner = FormOwner(worker)

    assert owner._submit_form(REQUEST_ID, FORM_ID, {"q0": "One"}) is False
    assert worker.replies == []
    assert owner.form()["_submitting"] is False
    assert "stopped" in owner.form_surface.errors[0][2]


def test_a_synchronous_reply_failure_resets_the_submitting_state():
    owner = FormOwner(FakeWorker(error=RuntimeError("spawn failed")))

    assert owner._submit_form(REQUEST_ID, FORM_ID, {"q0": "One"}) is False
    assert owner.form()["_submitting"] is False
    assert "_pending_action" not in owner.form()
    assert "Could not send" in owner.form_surface.errors[0][2]


def test_a_missing_form_is_reported_instead_of_disabling_the_card():
    owner = FormOwner(FakeWorker())
    owner.requests[REQUEST_ID]["forms"].clear()

    assert owner._submit_form(REQUEST_ID, FORM_ID, {"q0": "One"}) is False
    assert owner.form_surface.errors
    assert "no longer available" in owner.form_surface.errors[0][2]


def test_dismiss_without_a_worker_reenables_the_form():
    owner = FormOwner()

    assert owner._dismiss_form(REQUEST_ID, FORM_ID) is False
    assert owner.form()["_submitting"] is False
    assert owner.form_surface.errors


def test_form_requested_recovers_a_submitting_form_when_its_worker_is_gone():
    owner = FormOwner()
    form = owner.form()
    form["_submitting"] = True
    form["_pending_action"] = "submit"

    owner._on_form_requested(REQUEST_ID, _form())

    assert form["_submitting"] is False
    assert "_pending_action" not in form
    assert owner.rendered


def test_form_requested_keeps_an_inflight_submission_locked():
    owner = FormOwner(FakeWorker())
    form = owner.form()
    form["_submitting"] = True
    form["_pending_action"] = "submit"

    owner._on_form_requested(REQUEST_ID, _form())

    assert form["_submitting"] is True
    assert form["_pending_action"] == "submit"
    assert owner.rendered == []

"""Pure generation-control projection from turn state.

The presenter in ``ChatGenerationMixin`` applies this value to widgets. Keeping
the decisions here makes idle/generating/steering/queueing/compacting behavior
table-testable without constructing a window.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from skynet.settings import is_opencode_agent_provider


class GenerationMode(StrEnum):
    IDLE = "idle"
    GENERATING = "generating"
    STEERING = "steering"
    QUEUEING = "queueing"
    WATCHING = "watching"
    COMPACTING = "compacting"


@dataclass(frozen=True, slots=True)
class GenerationViewModel:
    mode: GenerationMode
    active: bool
    executing: bool
    opencode_active: bool
    queueing: bool
    compacting: bool
    following: bool
    send_accessible_name: str
    send_tooltip: str
    queue_button_visible: bool
    stop_visible: bool
    stop_enabled: bool
    stop_label: str
    stop_tooltip: str
    stop_accessible_name: str
    composer_enabled: bool
    composer_placeholder: str
    queue_shortcut_enabled: bool
    controls_enabled: bool
    compact_enabled: bool
    compact_text: str
    compact_status_text: str
    compact_status_visible: bool
    status_activity_text: str
    status_activity_tooltip: str
    status_activity_visible: bool
    activity_visible: bool
    activity_text: str
    activity_started: float | None


def build_generation_view(
    request,
    *,
    chat,
    queue_has: bool,
    profile,
    shortcut: str,
    request_count: int,
    request_models,
    activity_text: str = "",
    activity_started=None,
) -> GenerationViewModel:
    """Resolve every generation-control decision for one active chat."""
    active = request is not None
    kind = str(request.get("kind", "")) if request is not None else ""
    executing = bool(active and kind in ("chat", "watch"))
    opencode_active = bool(
        active and chat and chat.get("opencode_session_id")
        and profile and _is_opencode(profile))
    queueing = bool(active or queue_has)
    following = bool(active and kind == "watch")
    compacting = bool(active and kind == "compact")
    forms_pending = bool(active and request.get("forms"))
    opencode = _is_opencode(profile)
    compact_enabled = bool(
        not active and chat and (
            (opencode and chat.get("opencode_session_id"))
            or (not opencode and chat.get("messages"))))
    models = sorted({str(model or "model") for model in request_models})
    if request_count:
        status_text = f"{request_count} response{'s' if request_count != 1 else ''} running"
        status_tooltip = f"Active: {', '.join(models)}"
    else:
        status_text = ""
        status_tooltip = ""
    if isinstance(activity_started, (int, float)) and not isinstance(activity_started, bool):
        started = float(activity_started)
    else:
        started = None

    if compacting:
        mode = GenerationMode.COMPACTING
    elif following:
        mode = GenerationMode.WATCHING
    elif not active:
        mode = GenerationMode.IDLE
    elif opencode_active:
        mode = GenerationMode.STEERING
    elif queueing:
        mode = GenerationMode.QUEUEING
    else:
        mode = GenerationMode.GENERATING

    send_name = ("Steer message" if opencode_active
                 else "Queue message" if queueing else "Send message")
    return GenerationViewModel(
        mode=mode,
        active=active,
        executing=executing,
        opencode_active=opencode_active,
        queueing=queueing,
        compacting=compacting,
        following=following,
        send_accessible_name=send_name,
        send_tooltip=f"{send_name} · {shortcut}" if shortcut else send_name,
        queue_button_visible=executing,
        stop_visible=active,
        stop_enabled=active,
        stop_label="",
        stop_tooltip=("Stop following; server work continues" if following
                      else "Stop response; the pending question will be dismissed"
                      if forms_pending else "Stop response"),
        stop_accessible_name="Stop following" if following else "Stop response",
        composer_enabled=True,
        composer_placeholder="Next message…" if active else "Message…",
        queue_shortcut_enabled=executing,
        controls_enabled=not active,
        compact_enabled=compact_enabled,
        compact_text=("Compacting…" if compacting
                      else "Compact session" if opencode
                      else "Compact chat"),
        compact_status_text=(
            f"Creating a summary with {request.get('model', 'model')}"
            if compacting else ""),
        compact_status_visible=compacting,
        status_activity_text=status_text,
        status_activity_tooltip=status_tooltip,
        status_activity_visible=bool(request_count),
        activity_visible=active,
        activity_text=activity_text if active else "",
        activity_started=started,
    )


def _is_opencode(profile) -> bool:
    return bool(profile and is_opencode_agent_provider(profile))

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


ACTION_STATE_TOPIC = "/tfg/hri/action_state"

ACTION_PHASES = {
    "accepted",
    "dispatching",
    "observing",
    "navigating",
    "dwell",
    "awaiting_choice",
    "completed",
    "failed",
    "blocked",
    "preempting",
    "canceled",
    "emergency_stopped",
    "idle",
    # Visible simulation affordances publish their physical timeline so the
    # Control Center can show reaching, contact and release instead of turning
    # an unknown intermediate phase into a misleading failure.
    "interacting",
    "reaching",
    "pushing",
    "pressing",
    "releasing_button",
    "closing_gripper",
    "lifting",
    "holding",
    "lowering",
    "opening_gripper",
    "retracting",
}

BUSY_PHASES = {
    "accepted",
    "dispatching",
    "observing",
    "navigating",
    "dwell",
    "preempting",
    "interacting",
    "reaching",
    "pushing",
    "pressing",
    "releasing_button",
    "closing_gripper",
    "lifting",
    "holding",
    "lowering",
    "opening_gripper",
    "retracting",
}

PRIORITY_COMMANDS = [
    "report_status",
    "stop",
    "emergency_stop",
    "emergency_abort_to_safe_zone",
    "cancel",
    "interrupt",
]

DEFAULT_NEXT_ACTIONS = {
    "awaiting_choice": ["take_snapshot", "report_status", "continue_guided_route"],
    "completed": ["report_status", "take_snapshot", "return_home", "new_task"],
    "failed": ["report_status", "return_home", "retry_safe", "stop"],
    "blocked": ["report_status", "safe_alternatives", "return_home", "stop"],
    "emergency_stopped": ["report_status", "reset_session"],
    "idle": ["ask_goal", "report_status"],
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def normalize_action_phase(phase: str) -> str:
    normalized = str(phase or "idle").strip().lower()
    return normalized if normalized in ACTION_PHASES else "failed"


def action_state_payload(
    *,
    action_id: str,
    action: str | None,
    target: str | None,
    phase: str,
    command_id: str | None = None,
    message: str,
    goal_label: str | None = None,
    nav2_status: int | str | None = None,
    started_at: str | None = None,
    updated_at: str | None = None,
    suggested_next_actions: list[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_phase = normalize_action_phase(phase)
    can_accept_normal = (
        normalized_phase not in BUSY_PHASES and normalized_phase != "emergency_stopped"
    )
    payload: dict[str, Any] = {
        "schema": "tfg.hri.action_state.v1",
        "action_id": str(action_id or "none"),
        "command_id": str(command_id) if command_id else None,
        "action": str(action or "none"),
        "target": str(target or "system"),
        "phase": normalized_phase,
        "message": str(message or ""),
        "goal_label": str(goal_label) if goal_label else None,
        "nav2_status": nav2_status,
        "started_at": started_at or utc_now_iso(),
        "updated_at": updated_at or utc_now_iso(),
        "can_accept_normal_command": can_accept_normal,
        "allowed_priority_commands": list(PRIORITY_COMMANDS),
        "suggested_next_actions": (
            suggested_next_actions
            if suggested_next_actions is not None
            else list(
                DEFAULT_NEXT_ACTIONS.get(normalized_phase, ["report_status", "stop"])
            )
        ),
    }
    if extra:
        payload["extra"] = dict(extra)
    return payload

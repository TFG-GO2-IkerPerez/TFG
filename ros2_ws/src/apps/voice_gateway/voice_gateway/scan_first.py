from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from typing import Any

from perception_bridge.scan_gate import (
    ScanGateDecision,
    gate_action,
    scan_inputs_from_inventory,
)

from .perception_events import (
    hardware_inventory_motion_policy,
    is_hardware_target_mode,
    perception_health_ready_for_target,
)

MAX_INVENTORY_FUTURE_SKEW_S = 1.0


def _parse_timestamp(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def inventory_age_seconds(
    inventory: dict[str, Any] | None,
    *,
    now: datetime | None = None,
) -> float | None:
    data = inventory if isinstance(inventory, dict) else {}
    updated_at = _parse_timestamp(data.get("updated_at"))
    if updated_at is None:
        return None
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    age_s = (current.astimezone(timezone.utc) - updated_at).total_seconds()
    if age_s < -MAX_INVENTORY_FUTURE_SKEW_S:
        return None
    return max(0.0, age_s)


def scan_gate_enabled(*, target_mode: str, scenario: str | None = None) -> bool:
    mode = (target_mode or "").strip().upper()
    active_scenario = (
        (scenario or os.environ.get("TFG_SIM_SCENARIO", "")).strip().lower()
    )
    if active_scenario == "lab_discovery":
        return True
    if not is_hardware_target_mode(mode):
        return False
    explicit = os.environ.get("TFG_SCAN_FIRST_REQUIRED")
    if explicit is None:
        return True
    return explicit.strip().lower() not in {"0", "false", "no", "off"}


def scan_gate_decision(
    action: str,
    *,
    inventory: dict[str, Any] | None,
    health: dict[str, Any] | None,
    target_mode: str,
    scenario: str | None = None,
    scan_in_progress: bool = False,
    scan_coverage_complete: bool | None = None,
    operator_accepted: bool | None = None,
    must_rescan: bool = False,
) -> ScanGateDecision | None:
    data = inventory if isinstance(inventory, dict) else {}
    resolved_scenario = str(scenario or data.get("scenario") or "")
    if not scan_gate_enabled(target_mode=target_mode, scenario=resolved_scenario):
        return None

    mode = (target_mode or "").strip().upper()
    hardware = is_hardware_target_mode(mode)
    health_data = health if isinstance(health, dict) else {}
    policy_reason: str | None = None
    inventory_for_gate = data
    if hardware:
        motion_ready_count, policy_reason = hardware_inventory_motion_policy(
            data, target_mode=mode
        )
        raw_summary = data.get("summary")
        summary = dict(raw_summary) if isinstance(raw_summary, dict) else {}
        summary["motion_ready_count"] = motion_ready_count
        inventory_for_gate = {**data, "summary": summary}
        perception_healthy = perception_health_ready_for_target(
            health_data,
            target_mode=mode,
        )
        coverage = bool(scan_coverage_complete)
        accepted = bool(operator_accepted)
        max_age_s = 5.0
    else:
        perception_healthy = True
        coverage = True if scan_coverage_complete is None else scan_coverage_complete
        accepted = True if operator_accepted is None else operator_accepted
        # La verdad semantica simulada se publica al terminar el giro, no en cada
        # frame. Mantenerla cinco minutos permite una sesion HRI sin ocultar stale.
        max_age_s = 300.0

    inputs = scan_inputs_from_inventory(
        inventory_for_gate,
        inventory_age_s=inventory_age_seconds(data),
        scan_in_progress=scan_in_progress,
        must_rescan=must_rescan,
        require_localized=hardware,
        max_inventory_age_s=max_age_s,
        perception_healthy=perception_healthy,
        scan_coverage_complete=coverage,
        operator_accepted=accepted,
    )
    decision = gate_action(action, inputs)
    if policy_reason is None:
        return decision
    reason = policy_reason
    if decision.allowed:
        reason = f"{decision.reason} Movimiento bloqueado: {policy_reason}"
    return ScanGateDecision(
        allowed=decision.allowed,
        phase=decision.phase,
        scan_ready=False,
        reason=reason,
        suggested_action=decision.suggested_action,
        blocked_actions_hint=decision.blocked_actions_hint,
    )


def decision_payload(decision: ScanGateDecision | None) -> dict[str, Any]:
    if decision is None:
        return {
            "enabled": False,
            "allowed": True,
            "phase": "not_required",
            "scan_ready": True,
            "reason": "El escenario activo usa un mapa conocido y no exige scan-first.",
            "suggested_action": None,
            "blocked_actions_hint": [],
        }
    return {"enabled": True, **decision.to_dict()}


class ScanReviewStore:
    """Revision humana efimera del barrido real.

    Un reinicio del gateway vuelve deliberadamente a fail-closed. La evidencia
    persistente pertenece al rosbag/bundle de sesion, no a este estado operativo.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._coverage_complete = False
        self._operator_accepted = False
        self._must_rescan = True
        self._inventory_updated_at: str | None = None
        self._reason = "El barrido real aun no ha sido revisado."

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "scan_coverage_complete": self._coverage_complete,
                "operator_accepted": self._operator_accepted,
                "must_rescan": self._must_rescan,
                "inventory_updated_at": self._inventory_updated_at,
                "reason": self._reason,
            }

    def review(
        self,
        *,
        scan_coverage_complete: bool,
        operator_accepted: bool,
        inventory_updated_at: str,
        reason: str = "",
    ) -> dict[str, Any]:
        inventory_revision = inventory_updated_at.strip()
        if not inventory_revision:
            raise ValueError("La revision debe identificar el inventario revisado.")
        with self._lock:
            self._coverage_complete = bool(scan_coverage_complete)
            self._operator_accepted = bool(operator_accepted)
            self._must_rescan = not (
                self._coverage_complete and self._operator_accepted
            )
            self._inventory_updated_at = inventory_revision
            self._reason = reason.strip() or (
                "Barrido revisado y aceptado."
                if not self._must_rescan
                else "Barrido rechazado o incompleto; debe repetirse."
            )
            return self.snapshot()

    def invalidate(self, reason: str) -> dict[str, Any]:
        with self._lock:
            self._coverage_complete = False
            self._operator_accepted = False
            self._must_rescan = True
            self._reason = reason.strip() or "El entorno debe volver a reconocerse."
            return self.snapshot()

    def invalidate_if_inventory_changed(
        self, inventory_updated_at: object
    ) -> dict[str, Any]:
        """Fail closed when the currently published inventory is not reviewed."""

        inventory_revision = str(inventory_updated_at or "").strip()
        with self._lock:
            if (
                self._inventory_updated_at is not None
                and self._inventory_updated_at != inventory_revision
            ):
                self._coverage_complete = False
                self._operator_accepted = False
                self._must_rescan = True
                self._reason = (
                    "El inventario cambio despues de la revision; debe revisarse "
                    "el nuevo barrido."
                )
            return self.snapshot()

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
from copy import deepcopy
from datetime import datetime, timedelta, timezone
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
HARDWARE_SCAN_YAW_TOLERANCE_RAD = 0.35
MAX_HARDWARE_SCAN_SEGMENTS = 48
_UNCORRELATED_IDS = {"", "none", "null", "unknown", "n/a"}
_SCAN_ACTIVE_PHASES = {"accepted", "dispatching", "navigating", "dwell"}


class ScanEvidenceError(ValueError):
    """One server-owned input cannot prove the reviewed hardware scan."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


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


def _parse_evidence_timestamp(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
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


def inventory_evidence_id(inventory: object) -> str | None:
    """Return a stable identity for the inventory evidence reviewed by HRI.

    ``updated_at`` is a revision marker, but a producer can accidentally reuse it
    while changing detections.  Bind scan acceptance to both the declared
    revision and the material inventory so that this contract violation fails
    closed instead of reusing evidence for a different environment.
    """

    if not isinstance(inventory, dict):
        return None
    revision = str(inventory.get("updated_at") or "").strip()
    if not revision:
        return None
    detections = inventory.get("detections")
    if not isinstance(detections, list) or any(
        not isinstance(item, dict) for item in detections
    ):
        return None
    try:
        canonical_detections = sorted(
            json.dumps(
                item,
                allow_nan=False,
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            )
            for item in detections
        )
    except (TypeError, ValueError, OverflowError, RecursionError):
        return None
    evidence = {
        "updated_at": revision,
        "available": inventory.get("available") is True,
        "mode": str(inventory.get("mode") or ""),
        "source": str(inventory.get("source") or ""),
        "scan_state": str(inventory.get("scan_state") or ""),
        "requires_real_perception_replacement": bool(
            inventory.get("requires_real_perception_replacement", False)
        ),
        "detections": canonical_detections,
    }
    payload = json.dumps(
        evidence, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _scan_evidence_error(code: str, reason: str) -> None:
    raise ScanEvidenceError(code, reason)


def _correlated_id(value: object) -> str:
    candidate = str(value or "").strip()
    return "" if candidate.lower() in _UNCORRELATED_IDS else candidate


def _finite_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    parsed = float(value)
    return parsed if math.isfinite(parsed) else None


def _positive_integer(value: object, *, maximum: int | None = None) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    if maximum is not None and value > maximum:
        return None
    return value


def _utc_from_epoch_ns(value: object) -> tuple[int, datetime] | None:
    nanoseconds = _positive_integer(value)
    if nanoseconds is None:
        return None
    try:
        timestamp = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(
            microseconds=nanoseconds // 1_000
        )
    except OverflowError:
        return None
    return nanoseconds, timestamp


def _sha256_digest(value: object) -> str | None:
    digest = str(value or "").strip()
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        return None
    return digest


def _runtime_scan_timeline(
    runtime: dict[str, Any], runtime_events: object
) -> tuple[str, str, datetime, datetime]:
    if (
        runtime.get("available") is not True
        or str(runtime.get("action") or "") != "explore_environment"
        or str(runtime.get("phase") or "") != "completed"
    ):
        _scan_evidence_error(
            "scan_review_runtime_not_completed",
            (
                "El servidor no confirma un explore_environment completado para "
                "el inventario que se intenta aceptar."
            ),
        )

    action_id = _correlated_id(runtime.get("action_id"))
    command_id = _correlated_id(runtime.get("command_id"))
    if not action_id or not command_id:
        _scan_evidence_error(
            "scan_review_uncorrelated_action",
            (
                "El explore_environment completado debe incluir command_id y "
                "action_id correlacionados."
            ),
        )

    started_at = _parse_evidence_timestamp(runtime.get("started_at"))
    terminal_at = _parse_evidence_timestamp(runtime.get("updated_at"))
    if started_at is None or terminal_at is None or terminal_at <= started_at:
        _scan_evidence_error(
            "scan_review_timeline_unverified",
            "El action_state no aporta tiempos de inicio y fin validos y ordenados.",
        )

    events = runtime_events if isinstance(runtime_events, list) else []
    matching_states = [
        event.get("state")
        for event in events
        if isinstance(event, dict) and isinstance(event.get("state"), dict)
    ]
    matching_states = [
        state
        for state in matching_states
        if _correlated_id(state.get("command_id")) == command_id
        and _correlated_id(state.get("action_id")) == action_id
        and str(state.get("action") or "") == "explore_environment"
    ]
    active_states = [
        state
        for state in matching_states
        if str(state.get("phase") or "") in _SCAN_ACTIVE_PHASES
        and _parse_evidence_timestamp(state.get("started_at")) == started_at
        and (
            (event_time := _parse_evidence_timestamp(state.get("updated_at")))
            is not None
            and started_at <= event_time < terminal_at
        )
    ]
    terminal_states = [
        state
        for state in matching_states
        if str(state.get("phase") or "") == "completed"
        and _parse_evidence_timestamp(state.get("started_at")) == started_at
        and _parse_evidence_timestamp(state.get("updated_at")) == terminal_at
    ]
    if not active_states or not terminal_states:
        _scan_evidence_error(
            "scan_review_timeline_unverified",
            (
                "No existe un ciclo action_state activo -> completed con los mismos "
                "command_id, action_id y started_at."
            ),
        )
    return command_id, action_id, started_at, terminal_at


def _ledger_scan_binding(
    ledger_entries: object, *, command_id: str, action_id: str
) -> dict[str, Any]:
    entries = ledger_entries if isinstance(ledger_entries, list) else []
    binding = next(
        (
            entry
            for entry in entries
            if isinstance(entry, dict)
            and str(entry.get("command_id") or "") == command_id
            and str(entry.get("linked_action_id") or "") == action_id
            and str(entry.get("action") or "") == "explore_environment"
            and str(entry.get("state") or "") == "completed"
        ),
        None,
    )
    if binding is None:
        _scan_evidence_error(
            "scan_review_command_not_bound",
            (
                "El ledger HRI no vincula el command_id del barrido con el "
                "action_id completado."
            ),
        )
    return binding


def _scan_command_execution(
    command_event: object,
    *,
    command_id: str,
    started_at: datetime,
    terminal_at: datetime,
) -> dict[str, Any]:
    event = command_event if isinstance(command_event, dict) else {}
    activity_event_id = str(event.get("event_id") or "").strip()
    command = event.get("command")
    outcome = event.get("outcome")
    if (
        not activity_event_id
        or not isinstance(command, dict)
        or not isinstance(outcome, dict)
    ):
        _scan_evidence_error(
            "scan_review_command_not_bound",
            "No existe actividad ejecutada para el command_id del barrido.",
        )
    if (
        str(event.get("command_id") or "") != command_id
        or str(command.get("command_id") or "") != command_id
        or str(command.get("action") or "") != "explore_environment"
        or outcome.get("accepted") is not True
        or outcome.get("executed") is not True
    ):
        _scan_evidence_error(
            "scan_review_command_not_bound",
            (
                "La actividad no demuestra que el command_id correlacionado ejecuto "
                "explore_environment."
            ),
        )

    execution = outcome.get("execution")
    if (
        not isinstance(execution, dict)
        or str(execution.get("command_id") or "") != command_id
        or str(execution.get("action") or "") != "explore_environment"
    ):
        _scan_evidence_error(
            "scan_review_command_not_bound",
            "El resultado fisico no pertenece al comando de exploracion revisado.",
        )

    parameters = execution.get("parameters")
    if not isinstance(parameters, dict):
        _scan_evidence_error(
            "scan_review_coverage_unverified",
            "El comando de barrido no conserva su plan segmentado.",
        )
    segment_count = _positive_integer(
        parameters.get("segment_count"), maximum=MAX_HARDWARE_SCAN_SEGMENTS
    )
    planned_yaw = _finite_number(parameters.get("total_yaw_rad"))
    absolute_planned_yaw = _finite_number(parameters.get("absolute_total_yaw_rad"))
    segment_yaw = _finite_number(parameters.get("segment_yaw_rad"))
    if (
        segment_count is None
        or planned_yaw is None
        or absolute_planned_yaw is None
        or segment_yaw is None
        or parameters.get("scan_pattern") != "in_place_360"
        or parameters.get("bounded") is not True
        or parameters.get("stop_after") is not True
        or parameters.get("stop_after_each_segment") is not True
        or parameters.get("perception_expected") is not True
        or abs(absolute_planned_yaw - math.tau) > 0.05
        or abs(abs(planned_yaw) - math.tau) > 0.05
        or abs((segment_yaw * segment_count) - planned_yaw) > 0.05
    ):
        _scan_evidence_error(
            "scan_review_coverage_unverified",
            "El plan fisico no demuestra un barrido 360 finito y segmentado.",
        )

    terminal = execution.get("hardware_completion_evidence")
    if not isinstance(terminal, dict):
        _scan_evidence_error(
            "scan_review_coverage_unverified",
            "Falta la finalizacion fisica autenticada del barrido.",
        )
    generated_at = _utc_from_epoch_ns(terminal.get("generated_at_ns"))
    generated_at_ns = generated_at[0] if generated_at is not None else None
    bridge_terminal_at = generated_at[1] if generated_at is not None else None
    authority = terminal.get("authority")
    evidence = terminal.get("evidence")
    if (
        terminal.get("schema") != "tfg.go2.command_bridge.status.v1"
        or str(terminal.get("command_id") or "") != command_id
        or terminal.get("state") != "completed"
        or terminal.get("api_name") != "Move"
        or terminal.get("is_stop") is not False
        or generated_at_ns is None
        or not isinstance(authority, dict)
        or authority.get("schema") != "tfg.go2.physical-completion-authority.v1"
        or authority.get("algorithm") != "HMAC-SHA256"
        or str(authority.get("command_id") or "") != command_id
        or authority.get("generated_at_ns") != generated_at_ns
        or _positive_integer(authority.get("sequence")) is None
        or not isinstance(evidence, dict)
    ):
        _scan_evidence_error(
            "scan_review_coverage_unverified",
            "La finalizacion fisica no esta autenticada y ligada al comando.",
        )

    if (
        bridge_terminal_at is None
        or not started_at <= bridge_terminal_at <= terminal_at
    ):
        _scan_evidence_error(
            "scan_review_timeline_unverified",
            "La finalizacion fisica queda fuera del ciclo temporal del action_state.",
        )

    binding = evidence.get("command_binding")
    physical = evidence.get("physical_completion")
    executed_steps = _positive_integer(evidence.get("executed_steps"))
    envelope_sha256 = (
        _sha256_digest(binding.get("envelope_sha256"))
        if isinstance(binding, dict)
        else None
    )
    if (
        not isinstance(binding, dict)
        or str(binding.get("command_id") or "") != command_id
        or binding.get("api_name") != "Move"
        or binding.get("api_id") != 1008
        or binding.get("is_stop") is not False
        or binding.get("target_profile") not in {"micro_lab", "mapped_lab", "full_lab"}
        or binding.get("command_set") != "go2_sport_mode_2026_06"
        or envelope_sha256 is None
        or not isinstance(physical, dict)
        or physical.get("predicate") != "signed_odometry_relative_completion_v1"
        or str(physical.get("command_id") or "") != command_id
        or physical.get("command_kind") != "scan_360"
        or executed_steps != segment_count * 2
    ):
        _scan_evidence_error(
            "scan_review_coverage_unverified",
            "La cobertura de segmentos no coincide con el plan fisico del barrido.",
        )

    observed_yaw = _finite_number(physical.get("observed_accumulated_yaw_rad"))
    source_start_ns = _positive_integer(physical.get("source_stamp_start_ns"))
    source_end_ns = _positive_integer(physical.get("source_stamp_end_ns"))
    if (
        observed_yaw is None
        or source_start_ns is None
        or source_end_ns is None
        or source_end_ns <= source_start_ns
        or observed_yaw * planned_yaw <= 0.0
        or abs(abs(observed_yaw) - math.tau) > HARDWARE_SCAN_YAW_TOLERANCE_RAD
    ):
        _scan_evidence_error(
            "scan_review_coverage_unverified",
            "La odometria no demuestra cobertura angular completa y dirigida.",
        )

    return {
        "activity_event_id": activity_event_id,
        "bridge_terminal_at": bridge_terminal_at.isoformat(),
        "physical_completion_predicate": str(physical["predicate"]),
        "command_envelope_sha256": envelope_sha256,
        "segment_coverage": {
            "planned_segments": segment_count,
            "completed_segments": executed_steps // 2,
            "executed_steps": executed_steps,
            "complete": True,
        },
        "yaw_coverage": {
            "planned_yaw_rad": planned_yaw,
            "observed_accumulated_yaw_rad": observed_yaw,
            "absolute_observed_yaw_rad": abs(observed_yaw),
            "maximum_error_rad": HARDWARE_SCAN_YAW_TOLERANCE_RAD,
            "complete": True,
        },
    }


def correlate_hardware_scan_evidence(
    *,
    runtime: object,
    runtime_events: object,
    command_event: object,
    ledger_entries: object,
    inventory: object,
) -> dict[str, Any]:
    """Bind one hardware review to a complete, measured scan lifecycle."""

    runtime_data = runtime if isinstance(runtime, dict) else {}
    command_id, action_id, started_at, terminal_at = _runtime_scan_timeline(
        runtime_data, runtime_events
    )
    ledger = _ledger_scan_binding(
        ledger_entries, command_id=command_id, action_id=action_id
    )
    execution = _scan_command_execution(
        command_event,
        command_id=command_id,
        started_at=started_at,
        terminal_at=terminal_at,
    )

    inventory_data = inventory if isinstance(inventory, dict) else {}
    inventory_revision = str(inventory_data.get("updated_at") or "").strip()
    inventory_id = inventory_evidence_id(inventory_data)
    inventory_at = _parse_evidence_timestamp(inventory_revision)
    if (
        inventory_data.get("available") is not True
        or not inventory_revision
        or inventory_id is None
        or inventory_at is None
    ):
        _scan_evidence_error(
            "scan_review_inventory_unavailable",
            "No hay un inventario actual disponible para revisar.",
        )
    if inventory_at <= terminal_at:
        _scan_evidence_error(
            "scan_review_inventory_not_after_scan",
            (
                "El inventario revisado no fue publicado despues de terminar el "
                "barrido correlacionado."
            ),
        )

    return {
        "command_id": command_id,
        "action_id": action_id,
        "action_started_at": started_at.isoformat(),
        "action_terminal_at": terminal_at.isoformat(),
        "action_updated_at": terminal_at.isoformat(),
        "inventory_revision": inventory_revision,
        "inventory_evidence_id": inventory_id,
        "ledger_entry_id": ledger.get("entry_id"),
        **execution,
    }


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
        self._inventory_evidence_id: str | None = None
        self._scan_evidence: dict[str, Any] | None = None
        self._reason = "El barrido real aun no ha sido revisado."

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "scan_coverage_complete": self._coverage_complete,
                "operator_accepted": self._operator_accepted,
                "must_rescan": self._must_rescan,
                "inventory_updated_at": self._inventory_updated_at,
                "inventory_evidence_id": self._inventory_evidence_id,
                "scan_evidence": deepcopy(self._scan_evidence),
                "reason": self._reason,
            }

    def review(
        self,
        *,
        scan_coverage_complete: bool,
        operator_accepted: bool,
        inventory_updated_at: str,
        inventory_evidence_id: str | None = None,
        scan_evidence: dict[str, Any] | None = None,
        reason: str = "",
    ) -> dict[str, Any]:
        inventory_revision = inventory_updated_at.strip()
        if not inventory_revision:
            raise ValueError("La revision debe identificar el inventario revisado.")
        evidence_id = str(inventory_evidence_id or "").strip()
        if not evidence_id:
            raise ValueError("La revision debe vincular la evidencia del inventario.")
        with self._lock:
            self._coverage_complete = bool(scan_coverage_complete)
            self._operator_accepted = bool(operator_accepted)
            self._must_rescan = not (
                self._coverage_complete and self._operator_accepted
            )
            self._inventory_updated_at = inventory_revision
            self._inventory_evidence_id = evidence_id
            self._scan_evidence = (
                deepcopy(scan_evidence) if isinstance(scan_evidence, dict) else None
            )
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

    def invalidate_if_inventory_changed(self, inventory: object) -> dict[str, Any]:
        """Fail closed when the currently published inventory is not reviewed."""

        evidence_id = inventory_evidence_id(inventory)
        with self._lock:
            if (
                self._inventory_evidence_id is not None
                and self._inventory_evidence_id != evidence_id
            ):
                self._coverage_complete = False
                self._operator_accepted = False
                self._must_rescan = True
                self._reason = (
                    "El contenido o la revision del inventario cambio despues de la "
                    "revision; debe repetirse el barrido y revisar la nueva evidencia."
                )
            return self.snapshot()


class SimulationInventoryRevisionStore:
    """Reject unversioned inventory changes in the scan-first simulation path."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._revision: str | None = None
        self._evidence_id: str | None = None
        self._must_rescan = False
        self._reason = "Sin inventario de simulacion observado todavia."

    def observe(self, inventory: object) -> dict[str, Any]:
        data = inventory if isinstance(inventory, dict) else {}
        revision = str(data.get("updated_at") or "").strip()
        evidence_id = inventory_evidence_id(data)
        available = data.get("available") is True
        with self._lock:
            if not revision or evidence_id is None or not available:
                self._revision = revision or self._revision
                self._evidence_id = evidence_id or self._evidence_id
                self._must_rescan = True
                self._reason = (
                    "No hay un inventario de simulacion util para el barrido."
                )
            elif self._revision is None:
                self._revision = revision
                self._evidence_id = evidence_id
                self._must_rescan = False
                self._reason = "Inventario de simulacion asociado al barrido actual."
            elif revision != self._revision:
                self._revision = revision
                self._evidence_id = evidence_id
                self._must_rescan = False
                self._reason = "Nueva revision de inventario de simulacion recibida."
            elif evidence_id != self._evidence_id:
                self._must_rescan = True
                self._reason = (
                    "El inventario de simulacion cambio sin una nueva revision; "
                    "debe repetirse el barrido."
                )
            return {
                "must_rescan": self._must_rescan,
                "inventory_updated_at": revision or None,
                "inventory_evidence_id": evidence_id,
                "reason": self._reason,
            }

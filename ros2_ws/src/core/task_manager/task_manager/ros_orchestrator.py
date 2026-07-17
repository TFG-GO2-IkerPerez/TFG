from __future__ import annotations

import json
import math
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from intent_parser import CommandAction, HighLevelCommand, RuleIntentParser
from perception_bridge.scan_gate import (
    PERCEPTION_HEALTH_SCHEMA,
    evaluate_orbital_target_evidence,
    evaluate_spatial_health_evidence,
)
from safety_supervisor import SafetyDecision
from std_msgs.msg import String

from .live_motion_safety import LiveMotionSafetyState
from .manager import CommandOutcome, TaskManager
from .ros_adapter import build_outcome_message, dump_execution, dump_parameters
from .runtime import UnitreeRealRuntime

try:
    import rclpy
    from go2_d1_interfaces.msg import (
        ExecutionResult,
        HighLevelCommand as HighLevelCommandMsg,
    )
    from go2_d1_interfaces.srv import SubmitHighLevelCommand
    from nav_msgs.msg import Odometry
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import LaserScan
    from std_msgs.msg import Float32
except ImportError as exc:  # pragma: no cover - exercised only in ROS-capable envs
    rclpy = None
    Node = object  # type: ignore[assignment]
    _ROS_IMPORT_ERROR = exc
else:
    _ROS_IMPORT_ERROR = None


PERCEPTION_INVENTORY_SCHEMA = "tfg.perception.inventory.v1"
PERCEPTION_INVENTORY_TOPIC = "/tfg/perception/detections"
PERCEPTION_HEALTH_TOPIC = "/tfg/perception/health"
SCAN_REVIEW_TOPIC = "/tfg/hri/scan_review"
MOTION_SAFETY_STATE_TOPIC = "/tfg/go2/motion_safety_state"
TELEMETRY_STATUS_TOPIC = "/tfg/go2/telemetry_status"
LIVE_SAFETY_AUTHORITY_REASON = "live_safety_authority_unavailable"
MAX_OPERATOR_AUTHORIZATION_JSON_BYTES = 16_384
OPERATOR_AUTHORIZATION_REQUIRED_REASON = (
    "Se requiere autorizacion fisica verificada para este comando hardware."
)
TELEMETRY_SOURCE_NAMES = frozenset(
    {"low_state", "sport_mode", "odometry", "point_cloud"}
)
TELEMETRY_SOURCE_TYPES = {
    "low_state": "unitree_go/msg/LowState",
    "sport_mode": "unitree_go/msg/SportModeState",
    "odometry": "nav_msgs/msg/Odometry",
    "point_cloud": "sensor_msgs/msg/PointCloud2",
}
MAX_TELEMETRY_AUTHORITY_HIGH_WATER = 8
OBJECT_MOTION_ACTIONS = frozenset(
    {
        CommandAction.FIND_VISUAL_TARGET,
        CommandAction.PUSH_OBJECT,
        CommandAction.GRASP_OBJECT,
        CommandAction.PRESS_BUTTON,
    }
)
SIMULATION_ONLY_SPATIAL_SOURCES = frozenset(
    {
        "semantic_discovery_ground_truth",
        "simulated_orbital_camera_ground_truth",
    }
)
TRUSTED_SPATIAL_SOURCES = frozenset(
    {
        "depth_camera_info_tf",
        "depth_tf",
        "yolo26_depth_camera_info_tf",
        "yolo26_external_rgbd_map",
        "lidar_fusion",
        "pointcloud_fusion",
        "scan_fusion",
        "yolo26_lidar_fusion",
        *SIMULATION_ONLY_SPATIAL_SOURCES,
    }
)


def perception_inventory_qos():
    from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy

    qos = QoSProfile(depth=1)
    qos.reliability = ReliabilityPolicy.RELIABLE
    qos.durability = DurabilityPolicy.TRANSIENT_LOCAL
    return qos


def normalize_perception_inventory_ingress(
    payload: dict[str, object], *, target_mode: str
) -> dict[str, object]:
    """Canonicalize the schema-less simulator inventory at the ROS ingress."""

    if payload.get("schema") is not None:
        return dict(payload)
    if not (
        payload.get("mode")
        in {"semantic_discovery_ground_truth", "orbital_simulated_inventory"}
        and payload.get("requires_real_perception_replacement") is True
    ):
        return dict(payload)
    try:
        from voice_gateway.perception_events import normalize_inventory
    except ImportError as exc:
        raise ValueError("normalizador de inventario HRI no disponible") from exc
    return normalize_inventory(payload, target_mode=target_mode)


def load_live_safety_authority_signer(
    environment: Mapping[str, str] | None = None,
) -> tuple[object | None, str | None]:
    """Load the application-level signer without exposing key material in errors."""

    try:
        from go2_bridge.authority import (
            LiveSafetyAuthoritySigner,
            load_authority_key_from_env,
            load_authority_producer_id,
        )

        key = load_authority_key_from_env(environment, required=True)
        producer_id = load_authority_producer_id(environment, required=True)
        assert key is not None
        assert producer_id is not None
        return LiveSafetyAuthoritySigner(key, producer_id=producer_id), None
    except (ImportError, ValueError) as exc:
        return None, str(exc)


def load_telemetry_authority_verifier(
    environment: Mapping[str, str] | None = None,
) -> tuple[object | None, str | None]:
    """Load rotating verification keys for read-only telemetry attestations."""

    try:
        from go2_bridge.authority import (
            TelemetryAuthorityVerifier,
            load_authority_keyring_from_env,
        )

        keys = load_authority_keyring_from_env(environment, required=True)
        return TelemetryAuthorityVerifier(keys), None
    except (ImportError, ValueError) as exc:
        return None, str(exc)


def load_operator_authorization_verifier(
    environment: Mapping[str, str] | None = None,
) -> tuple[object | None, str | None]:
    """Load rotating command-authority keys without exposing configuration data."""

    try:
        from go2_bridge.authority import load_authority_keyring_from_env
        from go2_bridge.operator_authorization import OperatorAuthorizationVerifier

        keys = load_authority_keyring_from_env(environment, required=True)
        return OperatorAuthorizationVerifier(keys), None
    except (ImportError, ValueError):
        return None, "operator_authority_unavailable"


def parse_operator_authorization_json(raw_json: str) -> dict[str, object]:
    """Parse one bounded JSON object while rejecting extensions and duplicate keys."""

    if not isinstance(raw_json, str) or not raw_json:
        raise ValueError("operator authorization is missing")
    try:
        encoded_size = len(raw_json.encode("utf-8"))
    except UnicodeError as exc:
        raise ValueError("operator authorization encoding is invalid") from exc
    if encoded_size > MAX_OPERATOR_AUTHORIZATION_JSON_BYTES:
        raise ValueError("operator authorization is too large")

    def reject_constant(_value: str) -> object:
        raise ValueError("operator authorization contains invalid JSON constants")

    def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
        payload: dict[str, object] = {}
        for key, value in pairs:
            if key in payload:
                raise ValueError("operator authorization contains duplicate keys")
            payload[key] = value
        return payload

    try:
        payload = json.loads(
            raw_json,
            object_pairs_hook=unique_object,
            parse_constant=reject_constant,
        )
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("operator authorization is not strict JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("operator authorization must be a JSON object")
    return payload


@dataclass(frozen=True)
class ValidatedTelemetryStatus:
    authority_identity: dict[str, str]
    generated_at_ns: int
    sequence: int
    remaining_ttl_s: float
    battery_soc: float
    motor_temp_c: float
    fault: bool
    mode: str

    @property
    def authority_id(self) -> tuple[str, str, str]:
        return (
            self.authority_identity["producer_id"],
            self.authority_identity["key_id"],
            self.authority_identity["key_version"],
        )


def _telemetry_number(
    value: object,
    field_name: str,
    *,
    minimum: float,
    maximum: float,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} is not numeric")
    parsed = float(value)
    if not math.isfinite(parsed) or not minimum <= parsed <= maximum:
        raise ValueError(f"{field_name} is outside the accepted range")
    return parsed


def validate_telemetry_status_payload(
    payload: Mapping[str, object],
    identity: Mapping[str, object],
    *,
    expected_outputs: Mapping[str, str],
    expected_sources: Mapping[str, Mapping[str, str]],
    now_ros_ns: int,
    max_age_s: float,
    previous_sequence: int | None,
) -> ValidatedTelemetryStatus:
    """Validate provenance-neutral fields after cryptographic verification."""

    if not math.isfinite(max_age_s) or not 0.2 <= max_age_s <= 5.0:
        raise ValueError("telemetry max_age_s must be in 0.2..5.0")
    if isinstance(now_ros_ns, bool) or not isinstance(now_ros_ns, int):
        raise ValueError("telemetry validation clock is invalid")
    generated_at_ns = payload.get("generated_at_ns")
    sequence = identity.get("sequence")
    if (
        isinstance(generated_at_ns, bool)
        or not isinstance(generated_at_ns, int)
        or generated_at_ns < 1
        or identity.get("generated_at_ns") != generated_at_ns
        or isinstance(sequence, bool)
        or not isinstance(sequence, int)
        or sequence < 1
    ):
        raise ValueError("telemetry replay fields are invalid")
    if previous_sequence is not None and sequence <= previous_sequence:
        raise ValueError("telemetry sequence did not advance")
    age_s = (now_ros_ns - generated_at_ns) / 1_000_000_000
    if not -0.1 <= age_s <= max_age_s:
        raise ValueError(f"telemetry status is stale or future: age_s={age_s:.3f}")
    transport_age_s = max(0.0, age_s)

    exact = {
        "schema": payload.get("schema") == "tfg.go2.telemetry-status.v1",
        "clock": payload.get("clock") == "ros_clock",
        "read_only": payload.get("read_only") is True,
        "control_capable": payload.get("control_capable") is False,
        "decision_authority": (
            payload.get("decision_authority") == "observation_and_motion_safety_only"
        ),
        "authority_ready": payload.get("authority_ready") is True,
        "inputs_ready": payload.get("motion_safety_inputs_ready") is True,
        "outputs": payload.get("outputs") == dict(expected_outputs),
    }
    failed = [name for name, passed in exact.items() if not passed]
    if failed:
        raise ValueError(f"telemetry status contract failed: {failed}")
    sources = payload.get("sources")
    if not isinstance(sources, dict) or set(sources) != TELEMETRY_SOURCE_NAMES:
        raise ValueError("telemetry status sources are not the closed expected set")
    if set(expected_sources) != TELEMETRY_SOURCE_NAMES:
        raise ValueError("expected telemetry sources are not the closed expected set")

    source_manifest: dict[str, dict[str, object]] = {}
    remaining_ttls = [max_age_s - transport_age_s]
    for name in sorted(TELEMETRY_SOURCE_NAMES):
        source = sources.get(name)
        expected_source = expected_sources[name]
        if not isinstance(source, dict):
            raise ValueError(f"telemetry source {name} is not an object")
        receive = source.get("receive")
        source_timing = source.get("source")
        if not isinstance(receive, dict) or not isinstance(source_timing, dict):
            raise ValueError(f"telemetry source {name} timing is invalid")
        source_manifest[name] = {
            "topic": source.get("topic"),
            "message_type": source.get("message_type"),
            "ready": source.get("ready"),
            "receive_freshness": receive.get("freshness"),
            "source_freshness": source_timing.get("freshness"),
        }
        expected_manifest = {
            "topic": expected_source.get("topic"),
            "message_type": expected_source.get("message_type"),
            "ready": True,
            "receive_freshness": "fresh",
            "source_freshness": "fresh",
        }
        if source_manifest[name] != expected_manifest:
            raise ValueError(f"telemetry source manifest mismatch: {name}")
        if not (
            source.get("supported") is True
            and source.get("seen") is True
            and source.get("valid") is True
        ):
            raise ValueError(f"telemetry source is not positively validated: {name}")
        receive_age_s = _telemetry_number(
            receive.get("age_s"),
            f"sources.{name}.receive.age_s",
            minimum=0.0,
            maximum=5.0,
        )
        receive_max_age_s = _telemetry_number(
            receive.get("max_age_s"),
            f"sources.{name}.receive.max_age_s",
            minimum=0.001,
            maximum=5.0,
        )
        source_age_s = _telemetry_number(
            source_timing.get("age_s"),
            f"sources.{name}.source.age_s",
            minimum=-0.1,
            maximum=5.0,
        )
        source_max_age_s = _telemetry_number(
            source_timing.get("max_age_s"),
            f"sources.{name}.source.max_age_s",
            minimum=0.001,
            maximum=5.0,
        )
        remaining_ttls.extend(
            (
                receive_max_age_s - receive_age_s - transport_age_s,
                source_max_age_s - max(0.0, source_age_s) - transport_age_s,
            )
        )

    if payload.get("source_manifest") != source_manifest:
        raise ValueError("telemetry source manifest is not bound to source details")

    safety_snapshot = payload.get("safety_snapshot")
    if not isinstance(safety_snapshot, dict) or set(safety_snapshot) != {
        "health",
        "motion_mode",
    }:
        raise ValueError("telemetry safety snapshot is invalid")
    health = safety_snapshot.get("health")
    motion_mode = safety_snapshot.get("motion_mode")
    if not isinstance(health, dict) or set(health) != {
        "battery_soc",
        "motor_temp_c",
        "fault",
    }:
        raise ValueError("telemetry health snapshot is invalid")
    if not isinstance(motion_mode, dict) or set(motion_mode) != {"mode", "fault"}:
        raise ValueError("telemetry motion mode snapshot is invalid")
    if health.get("fault") is not False or motion_mode.get("fault") is not False:
        raise ValueError("telemetry safety snapshot is not ready")
    battery_soc = _telemetry_number(
        health.get("battery_soc"),
        "safety_snapshot.health.battery_soc",
        minimum=0.0,
        maximum=1.0,
    )
    motor_temp_c = _telemetry_number(
        health.get("motor_temp_c"),
        "safety_snapshot.health.motor_temp_c",
        minimum=-40.0,
        maximum=150.0,
    )
    mode = motion_mode.get("mode")
    if not isinstance(mode, str) or not mode.strip() or mode != mode.strip().lower():
        raise ValueError("telemetry motion mode value is invalid")

    remaining_ttl_s = min(remaining_ttls)
    if not math.isfinite(remaining_ttl_s) or remaining_ttl_s <= 0.0:
        raise ValueError("telemetry status or source expired before acceptance")

    authority_identity: dict[str, str] = {}
    for field_name in ("producer_id", "key_id", "key_version", "nonce"):
        value = identity.get(field_name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"telemetry authority identity is missing {field_name}")
        authority_identity[field_name] = value
    return ValidatedTelemetryStatus(
        authority_identity=authority_identity,
        generated_at_ns=generated_at_ns,
        sequence=sequence,
        remaining_ttl_s=remaining_ttl_s,
        battery_soc=battery_soc,
        motor_temp_c=motor_temp_c,
        fault=False,
        mode=mode,
    )


def blocking_live_safety_payload(
    payload: dict[str, object], *, error: str
) -> dict[str, object]:
    blocked = dict(payload)
    reasons = blocked.get("blocking_reasons")
    normalized = (
        [str(reason) for reason in reasons] if isinstance(reasons, list) else []
    )
    if LIVE_SAFETY_AUTHORITY_REASON not in normalized:
        normalized.append(LIVE_SAFETY_AUTHORITY_REASON)
    blocked["movement_allowed"] = False
    blocked["navigation_allowed"] = False
    blocked["blocking_reasons"] = normalized
    blocked["navigation_blocking_reasons"] = list(normalized)
    blocked["authority_error"] = error
    blocked.pop("authority", None)
    return blocked


REQUIRED_AFFORDANCE = {
    CommandAction.FIND_VISUAL_TARGET: "approach",
    CommandAction.PUSH_OBJECT: "push_object",
    CommandAction.GRASP_OBJECT: "grasp_object",
    CommandAction.PRESS_BUTTON: "press_button",
}
AUTHORITATIVE_PARAMETER_KEYS = frozenset(
    {
        "object_id",
        "target_name",
        "object_class",
        "color",
        "perception_source",
        "perception_confidence",
        "perception_validated",
        "x_m",
        "y_m",
        "yaw_deg",
        "approach_goal",
    }
)


@dataclass(frozen=True)
class TargetResolution:
    parameters: dict[str, object] | None
    reason: str | None = None

    @property
    def allowed(self) -> bool:
        return self.parameters is not None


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


def _float_or_none(value: object) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _authoritative_parameters(item: dict[str, object]) -> dict[str, object]:
    object_id = str(item.get("object_id") or "").strip()
    parameters: dict[str, object] = {
        "object_id": object_id,
        "target_name": object_id,
        "object_class": str(item.get("object_class") or "unknown"),
        "color": str(item.get("color") or ""),
        "perception_source": str(item.get("source") or ""),
        "perception_confidence": max(
            0.0, min(1.0, _float_or_none(item.get("confidence")) or 0.0)
        ),
        "perception_validated": True,
    }
    approach_goal = item.get("approach_goal")
    if isinstance(approach_goal, dict):
        for key in ("x_m", "y_m", "yaw_deg"):
            value = _float_or_none(approach_goal.get(key))
            if value is not None:
                parameters[key] = value
    for key in ("x_m", "y_m"):
        if key not in parameters:
            value = _float_or_none(item.get(key))
            if value is not None:
                parameters[key] = value
    return parameters


def _simulation_catalog_parameters(
    command: HighLevelCommand, selectors: dict[str, object]
) -> dict[str, object] | None:
    """Return non-spatial selectors for the deterministic simulator catalog."""

    if str(selectors.get("object_id") or "").strip():
        return None
    object_class = (
        str(
            command.parameters.get("object_class")
            or selectors.get("object_class")
            or ""
        )
        .strip()
        .lower()
    )
    target_name = str(command.parameters.get("target_name") or "").strip()
    color = (
        str(command.parameters.get("color") or selectors.get("color") or "")
        .strip()
        .lower()
    )
    if not object_class or not target_name:
        return None
    return {
        "target_name": target_name,
        "object_class": object_class,
        "color": color,
        "perception_source": "deterministic_simulation_catalog",
        "perception_validated": False,
    }


def resolve_authoritative_target(
    command: HighLevelCommand,
    selectors: dict[str, object],
    inventory: dict[str, object] | None,
    *,
    received_age_s: float | None,
    max_age_s: float,
    target_mode: str,
    allow_simulation_catalog_fallback: bool = False,
    health: dict[str, object] | None = None,
    health_received_age_s: float | None = None,
    now: datetime | None = None,
) -> TargetResolution:
    if command.action not in OBJECT_MOTION_ACTIONS:
        return TargetResolution(parameters={})
    if not isinstance(inventory, dict):
        if allow_simulation_catalog_fallback and not target_mode.upper().startswith(
            "HARDWARE"
        ):
            fallback = _simulation_catalog_parameters(command, selectors)
            if fallback is not None:
                return TargetResolution(parameters=fallback)
        return TargetResolution(
            parameters=None,
            reason="No hay inventario perceptivo local; actualiza la observacion orbital.",
        )
    if (
        inventory.get("schema") != PERCEPTION_INVENTORY_SCHEMA
        or inventory.get("available") is not True
    ):
        if allow_simulation_catalog_fallback and not target_mode.upper().startswith(
            "HARDWARE"
        ):
            fallback = _simulation_catalog_parameters(command, selectors)
            if fallback is not None:
                return TargetResolution(parameters=fallback)
        return TargetResolution(
            parameters=None,
            reason="El inventario perceptivo local no esta disponible; actualiza la observacion orbital.",
        )

    updated_at = _parse_timestamp(inventory.get("updated_at"))
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    inventory_age_s = (
        (current.astimezone(timezone.utc) - updated_at).total_seconds()
        if updated_at is not None
        else None
    )
    if (
        inventory_age_s is None
        or inventory_age_s < -5.0
        or inventory_age_s > max_age_s
        or received_age_s is None
        or received_age_s < 0.0
        or received_age_s > max_age_s
    ):
        return TargetResolution(
            parameters=None,
            reason="El inventario perceptivo local esta caducado; actualiza la observacion espacial.",
        )
    hardware = target_mode.strip().upper().startswith("HARDWARE")
    if hardware and bool(inventory.get("requires_real_perception_replacement")):
        return TargetResolution(
            parameters=None,
            reason="El inventario simulado no autoriza movimiento real; ejecuta percepcion espacial real.",
        )
    raw_detections = inventory.get("detections")
    detections = (
        [dict(item) for item in raw_detections if isinstance(item, dict)]
        if isinstance(raw_detections, list)
        else []
    )
    requested_id = str(selectors.get("object_id") or "").strip()
    command_class = str(command.parameters.get("object_class") or "").strip().lower()
    requested_class = str(selectors.get("object_class") or "").strip().lower()
    object_class = command_class or requested_class
    command_color = str(command.parameters.get("color") or "").strip().lower()
    requested_color = str(selectors.get("color") or "").strip().lower()
    color = command_color or requested_color

    if requested_id:
        matches = [
            item
            for item in detections
            if str(item.get("object_id") or "").strip() == requested_id
        ]
        if not matches:
            return TargetResolution(
                parameters=None,
                reason="El object_id solicitado no existe en el inventario local; actualiza la observacion espacial.",
            )
    else:
        matches = detections
        if object_class:
            matches = [
                item
                for item in matches
                if str(item.get("object_class") or "").strip().lower() == object_class
            ]
        if color:
            matches = [
                item
                for item in matches
                if str(item.get("color") or "").strip().lower() == color
            ]
        if not object_class and not color:
            return TargetResolution(
                parameters=None,
                reason=(
                    "La orden no identifica un objeto verificable; actualiza la "
                    "observacion y selecciona un objetivo concreto."
                ),
            )

    if len(matches) != 1:
        reason = (
            "No hay un objeto local que coincida con la orden; actualiza la observacion espacial."
            if not matches
            else (
                "El objetivo es ambiguo en el inventario local; selecciona una "
                "instancia concreta tras actualizar la observacion."
            )
        )
        return TargetResolution(parameters=None, reason=reason)

    selected = matches[0]
    if not str(selected.get("object_id") or "").strip():
        return TargetResolution(
            parameters=None,
            reason="La deteccion local no tiene object_id estable; actualiza la observacion antes de actuar.",
        )
    selected_class = str(selected.get("object_class") or "").strip().lower()
    selected_color = str(selected.get("color") or "").strip().lower()
    if (object_class and selected_class != object_class) or (
        color and selected_color != color
    ):
        return TargetResolution(
            parameters=None,
            reason=(
                "El object_id no coincide con la clase o color solicitados; "
                "actualiza el inventario antes de actuar."
            ),
        )
    if bool(selected.get("ambiguous")) or (
        hardware and selected.get("ambiguous") is not False
    ):
        return TargetResolution(
            parameters=None,
            reason=(
                "La deteccion local sigue marcada como ambigua; actualiza la "
                "observacion y desambigua antes de mover el robot."
            ),
        )
    object_age_s = _float_or_none(selected.get("last_seen_age_s"))
    object_fresh = (
        selected.get("stale") is False
        and selected.get("observed_in_current_frame") is True
        and object_age_s is not None
        and 0.0 <= object_age_s <= max_age_s
    )
    if (hardware and not object_fresh) or (
        not hardware
        and (
            bool(selected.get("stale", False))
            or selected.get("observed_in_current_frame") is False
            or (
                object_age_s is not None
                and (object_age_s < 0.0 or object_age_s > max_age_s)
            )
        )
    ):
        return TargetResolution(
            parameters=None,
            reason="El objeto ya no esta observado con frescura suficiente; actualiza la observacion espacial.",
        )

    health_updated_at = _parse_timestamp(
        health.get("updated_at") if isinstance(health, dict) else None
    )
    health_payload_age_s = (
        (current.astimezone(timezone.utc) - health_updated_at).total_seconds()
        if health_updated_at is not None
        else None
    )
    effective_health_age_s = (
        max(health_payload_age_s, health_received_age_s)
        if health_payload_age_s is not None
        and health_payload_age_s >= 0.0
        and health_received_age_s is not None
        and health_received_age_s >= 0.0
        else None
    )
    spatial_health = evaluate_spatial_health_evidence(
        health,
        health_age_s=effective_health_age_s,
        max_age_s=max_age_s,
        target_mode=target_mode,
    )
    if hardware and not spatial_health.authoritative:
        missing = ", ".join(spatial_health.missing)
        return TargetResolution(
            parameters=None,
            reason=(
                "La salud espacial ROS no autoriza preparar el objetivo "
                f"({missing}); actualiza calibracion/TF/depth."
            ),
        )
    orbital_evidence = evaluate_orbital_target_evidence(
        selected,
        health,
        inventory_age_s=(
            max(inventory_age_s, received_age_s) if inventory_age_s >= 0.0 else None
        ),
        health_age_s=effective_health_age_s,
        max_age_s=max_age_s,
        target_mode=target_mode,
    )
    scan_review_ready = bool(
        inventory.get("scan_coverage_complete")
        and inventory.get("operator_accepted")
        and not bool(inventory.get("must_rescan", True))
    )
    if hardware and not (orbital_evidence.authoritative or scan_review_ready):
        missing = ", ".join(orbital_evidence.missing)
        return TargetResolution(
            parameters=None,
            reason=(
                "No hay evidencia orbital RGB-D autoritativa para el objetivo "
                f"({missing}) ni una recuperacion de cobertura vigente; actualiza "
                "la observacion espacial antes de mover el robot."
            ),
        )

    source = str(selected.get("source") or "").strip().lower()
    trusted_source = source in TRUSTED_SPATIAL_SOURCES and not (
        hardware and source in SIMULATION_ONLY_SPATIAL_SOURCES
    )
    has_pose = (
        _float_or_none(selected.get("x_m")) is not None
        and _float_or_none(selected.get("y_m")) is not None
    )
    approach_goal = selected.get("approach_goal")
    if isinstance(approach_goal, dict):
        has_pose = has_pose or (
            _float_or_none(approach_goal.get("x_m")) is not None
            and _float_or_none(approach_goal.get("y_m")) is not None
        )
    spatial_validation = selected.get("spatial_validation")
    spatial_validation_ready = bool(
        isinstance(spatial_validation, dict)
        and str(spatial_validation.get("source") or "").strip().lower() == source
        and spatial_validation.get("status") == "validated"
        and spatial_validation.get("motion_target_ready") is True
        and str(spatial_validation.get("modality") or "").strip().lower()
        not in {"", "none"}
    )
    motion_ready = (
        selected.get("localized") is True
        and selected.get("validated") is True
        and selected.get("motion_target_ready") is True
        and trusted_source
        and has_pose
        and (
            not hardware
            or (
                bool(str(selected.get("frame_id") or "").strip())
                and spatial_validation_ready
            )
        )
    )
    if not motion_ready:
        return TargetResolution(
            parameters=None,
            reason=(
                "El objetivo local no tiene localizacion espacial validada; "
                "actualiza la observacion antes de mover el robot."
            ),
        )

    required_affordance = REQUIRED_AFFORDANCE[command.action]
    affordances = selected.get("affordances")
    if not isinstance(affordances, list) or required_affordance not in {
        str(value) for value in affordances
    }:
        return TargetResolution(
            parameters=None,
            reason="El inventario local no autoriza esa accion para el objeto seleccionado.",
        )
    return TargetResolution(parameters=_authoritative_parameters(selected))


class VoiceOrchestratorNode(
    Node
):  # pragma: no cover - integration-tested only in ROS-capable envs
    def __init__(self) -> None:
        super().__init__("voice_orchestrator")

        default_log_path = os.getenv(
            "TFG_COMMAND_LOG_PATH", "/tmp/tfg_command_log.jsonl"
        )
        self.declare_parameter("command_log_path", default_log_path)
        self.declare_parameter("command_topic", "/hri/high_level_command")
        self.declare_parameter("result_topic", "/hri/execution_result")
        self.declare_parameter("status_topic", "/hri/state_snapshot")
        self.declare_parameter("service_name", "/hri/submit_high_level_command")
        self.declare_parameter("perception_inventory_topic", PERCEPTION_INVENTORY_TOPIC)
        self.declare_parameter("perception_health_topic", PERCEPTION_HEALTH_TOPIC)
        self.declare_parameter("scan_review_topic", SCAN_REVIEW_TOPIC)
        self.declare_parameter("scan_topic", "/tfg/go2/safety_scan")
        self.declare_parameter("low_state_topic", "/lowstate")
        self.declare_parameter("sport_mode_state_topic", "/sportmodestate")
        self.declare_parameter("odom_source_topic", "/utlidar/robot_odom")
        self.declare_parameter("cloud_source_topic", "/utlidar/cloud")
        self.declare_parameter("odom_topic", "/tfg/go2/odom")
        self.declare_parameter("health_topic", "/tfg/go2/health")
        self.declare_parameter("motion_mode_topic", "/tfg/go2/motion_mode")
        self.declare_parameter("cloud_topic", "/tfg/go2/cloud")
        self.declare_parameter("telemetry_status_topic", TELEMETRY_STATUS_TOPIC)
        self.declare_parameter(
            "localization_quality_topic", "/tfg/go2/localization_quality"
        )
        self.declare_parameter("safety_ack_topic", "/tfg/go2/safety_ack")
        self.declare_parameter("motion_safety_state_topic", MOTION_SAFETY_STATE_TOPIC)

        self.parser = RuleIntentParser()
        log_path = Path(self.get_parameter("command_log_path").value)
        target_mode = os.getenv("TFG_TARGET_MODE", "SIMULATION").strip().upper()
        self.target_mode = target_mode
        self.simulation_catalog_fallback = bool(
            target_mode == "SIMULATION"
            and os.getenv("TFG_SIM_PERMISSIVE", "").strip().lower()
            in {"1", "true", "yes", "on"}
        )
        self.live_motion_safety = (
            LiveMotionSafetyState(
                odom_max_age_s=float(os.getenv("TFG_GO2_ODOM_MAX_AGE_S", "0.5")),
                require_telemetry_attestation=True,
                telemetry_attestation_max_age_s=float(
                    os.getenv("TFG_GO2_TELEMETRY_STATUS_MAX_AGE_S", "1.5")
                ),
            )
            if target_mode.startswith("HARDWARE")
            else None
        )
        self._motion_safety_signer: object | None = None
        self._motion_safety_authority_error: str | None = None
        self._motion_safety_sequence = max(1, time.time_ns())
        self._telemetry_authority_verifier: object | None = None
        self._telemetry_authority_error: str | None = None
        self._telemetry_sequence_high_water: dict[tuple[str, str, str], int] = {}
        self._telemetry_lock = threading.RLock()
        self._operator_authorization_verifier: object | None = None
        self._operator_authorization_error: str | None = None
        if self.live_motion_safety is not None:
            (
                self._motion_safety_signer,
                self._motion_safety_authority_error,
            ) = load_live_safety_authority_signer()
            (
                self._telemetry_authority_verifier,
                self._telemetry_authority_error,
            ) = load_telemetry_authority_verifier()
            (
                self._operator_authorization_verifier,
                self._operator_authorization_error,
            ) = load_operator_authorization_verifier()
            if self._telemetry_authority_verifier is None:
                self.live_motion_safety.invalidate_telemetry_attestation(
                    "telemetry_authority_unavailable"
                )
        hardware_runtime = (
            UnitreeRealRuntime(
                odom_freshness_provider=self.live_motion_safety.odom_age_s,
                odom_pose_provider=self.live_motion_safety.pose,
                motion_safety_gate=self.live_motion_safety.gate,
            )
            if self.live_motion_safety is not None
            else None
        )
        self.task_manager = TaskManager(
            log_path=log_path,
            hardware_runtime=hardware_runtime,
        )

        command_topic = self.get_parameter("command_topic").value
        result_topic = self.get_parameter("result_topic").value
        status_topic = self.get_parameter("status_topic").value
        service_name = self.get_parameter("service_name").value
        perception_inventory_topic = self.get_parameter(
            "perception_inventory_topic"
        ).value
        perception_health_topic = self.get_parameter("perception_health_topic").value
        scan_review_topic = self.get_parameter("scan_review_topic").value
        default_inventory_max_age_s = (
            5.0 if target_mode.startswith("HARDWARE") else 300.0
        )
        self.perception_inventory_max_age_s = float(
            os.getenv(
                "TFG_PERCEPTION_INVENTORY_MAX_AGE_S",
                str(default_inventory_max_age_s),
            )
        )
        self._perception_lock = threading.RLock()
        self._perception_inventory: dict[str, object] | None = None
        self._perception_received_monotonic: float | None = None
        self._perception_health: dict[str, object] | None = None
        self._perception_health_received_monotonic: float | None = None
        self._scan_review: dict[str, object] = {
            "scan_coverage_complete": False,
            "operator_accepted": False,
            "must_rescan": True,
            "inventory_updated_at": None,
        }

        self.command_publisher = self.create_publisher(
            HighLevelCommandMsg, command_topic, 10
        )
        self.result_publisher = self.create_publisher(ExecutionResult, result_topic, 10)
        self.status_publisher = self.create_publisher(String, status_topic, 10)
        self.perception_inventory_subscription = self.create_subscription(
            String,
            perception_inventory_topic,
            self._handle_perception_inventory,
            perception_inventory_qos(),
        )
        self.perception_health_subscription = self.create_subscription(
            String,
            perception_health_topic,
            self._handle_perception_health,
            perception_inventory_qos(),
        )
        self.scan_review_subscription = self.create_subscription(
            String,
            scan_review_topic,
            self._handle_scan_review,
            10,
        )
        self.live_safety_subscriptions: list[object] = []
        self.motion_safety_publisher = None
        self.motion_safety_timer = None
        if self.live_motion_safety is not None:
            self._telemetry_expected_outputs = {
                "health": str(self.get_parameter("health_topic").value),
                "motion_mode": str(self.get_parameter("motion_mode_topic").value),
                "odometry": str(self.get_parameter("odom_topic").value),
                "point_cloud": str(self.get_parameter("cloud_topic").value),
                "telemetry_status": str(
                    self.get_parameter("telemetry_status_topic").value
                ),
            }
            self._telemetry_expected_sources = {
                "low_state": {
                    "topic": str(self.get_parameter("low_state_topic").value),
                    "message_type": TELEMETRY_SOURCE_TYPES["low_state"],
                },
                "sport_mode": {
                    "topic": str(self.get_parameter("sport_mode_state_topic").value),
                    "message_type": TELEMETRY_SOURCE_TYPES["sport_mode"],
                },
                "odometry": {
                    "topic": str(self.get_parameter("odom_source_topic").value),
                    "message_type": TELEMETRY_SOURCE_TYPES["odometry"],
                },
                "point_cloud": {
                    "topic": str(self.get_parameter("cloud_source_topic").value),
                    "message_type": TELEMETRY_SOURCE_TYPES["point_cloud"],
                },
            }
            self.motion_safety_publisher = self.create_publisher(
                String,
                self.get_parameter("motion_safety_state_topic").value,
                10,
            )
            self.motion_safety_timer = self.create_timer(
                0.2, self._publish_motion_safety_state
            )
            self.live_safety_subscriptions.extend(
                [
                    self.create_subscription(
                        LaserScan,
                        self.get_parameter("scan_topic").value,
                        self._handle_safety_scan,
                        qos_profile_sensor_data,
                    ),
                    self.create_subscription(
                        Odometry,
                        self.get_parameter("odom_topic").value,
                        self._handle_safety_odom,
                        qos_profile_sensor_data,
                    ),
                    self.create_subscription(
                        String,
                        self.get_parameter("health_topic").value,
                        self._handle_safety_health,
                        10,
                    ),
                    self.create_subscription(
                        String,
                        self.get_parameter("motion_mode_topic").value,
                        self._handle_motion_mode,
                        10,
                    ),
                    self.create_subscription(
                        String,
                        self.get_parameter("telemetry_status_topic").value,
                        self._handle_telemetry_status,
                        10,
                    ),
                    self.create_subscription(
                        Float32,
                        self.get_parameter("localization_quality_topic").value,
                        self._handle_localization_quality,
                        10,
                    ),
                    self.create_subscription(
                        String,
                        self.get_parameter("safety_ack_topic").value,
                        self._handle_safety_ack,
                        10,
                    ),
                ]
            )
        self.service = self.create_service(
            SubmitHighLevelCommand,
            service_name,
            self._handle_submit_high_level_command,
        )

        self.get_logger().info(
            f"Voice orchestrator ready on {service_name} publishing to {command_topic} and {result_topic}"
        )

    def _handle_submit_high_level_command(self, request, response):
        source = request.source or "ros_service"
        command = self.parser.parse(request.text, source=source)
        command.command_id = str(getattr(request, "command_id", "") or "") or None
        parameter_overrides = self._safe_parameter_overrides(
            str(getattr(request, "parameter_overrides_json", "") or "")
        )
        resolution = self._resolve_command_target(command, parameter_overrides)
        if resolution.allowed and resolution.parameters:
            command.parameters = {
                key: value
                for key, value in command.parameters.items()
                if key not in AUTHORITATIVE_PARAMETER_KEYS
            }
            command.parameters = {
                **command.parameters,
                **resolution.parameters,
            }

        auto_confirm = bool(request.auto_confirm)
        confirmation_count = (
            request.confirmation_count if request.confirmation_count > 0 else None
        )
        hardware_profile = self.target_mode.startswith("HARDWARE")
        if hardware_profile:
            # Caller-supplied counters are display state, never physical authority.
            auto_confirm = False
            confirmation_count = None
            command.operator_authorization = None

        authorization_outcome = None
        if (
            resolution.allowed
            and hardware_profile
            and command.action
            not in {CommandAction.STOP, CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE}
        ):
            boundary_decision = self.task_manager.safety_supervisor.evaluate(command)
            if boundary_decision.requires_confirmation:
                try:
                    authorization, confirmation_count = (
                        self._verify_operator_authorization(
                            str(
                                getattr(request, "operator_authorization_json", "")
                                or ""
                            ),
                            command,
                        )
                    )
                    command.operator_authorization = authorization
                except Exception:  # Proof failures are intentionally indistinguishable.
                    authorization_outcome = self._blocked_outcome(
                        OPERATOR_AUTHORIZATION_REQUIRED_REASON,
                        auto_confirm=False,
                        confirmation_count=None,
                        requires_confirmation=True,
                        required_confirmations=max(
                            1, int(boundary_decision.required_confirmations)
                        ),
                    )

        if authorization_outcome is not None:
            outcome = authorization_outcome
        elif resolution.allowed:
            outcome = self.task_manager.handle_command(
                command,
                auto_confirm=auto_confirm,
                confirmation_count=confirmation_count,
            )
        else:
            outcome = self._blocked_outcome(
                resolution.reason or "Objetivo perceptivo no autorizado.",
                auto_confirm=auto_confirm,
                confirmation_count=confirmation_count,
            )
        if outcome.executed:
            command_msg = self._command_to_msg(command)
            if hasattr(command_msg, "command_id"):
                command_msg.command_id = str(command.command_id or "")
            self.command_publisher.publish(command_msg)
        self.result_publisher.publish(
            self._outcome_to_msg(outcome, command_id=str(command.command_id or ""))
        )
        self.status_publisher.publish(
            String(
                data=json.dumps(
                    self.task_manager.snapshot(), ensure_ascii=False, sort_keys=True
                )
            )
        )

        response.accepted = outcome.accepted
        response.executed = outcome.executed
        response.requires_confirmation = outcome.requires_confirmation
        response.required_confirmations = outcome.required_confirmations
        response.confirmations_provided = outcome.confirmations_provided
        response.action = command.action.value
        response.target = command.target.value
        response.normalized_text = command.normalized_text
        response.parameters_json = dump_parameters(command)
        response.message = build_outcome_message(command, outcome)
        return response

    def _verify_operator_authorization(
        self,
        raw_json: str,
        command: HighLevelCommand,
    ) -> tuple[dict[str, object], int]:
        authorization = parse_operator_authorization_json(raw_json)
        verifier = self._operator_authorization_verifier
        verify = getattr(verifier, "verify", None)
        if verifier is None or not callable(verify):
            raise ValueError(
                self._operator_authorization_error
                or "operator authorization verifier is unavailable"
            )
        identity = verify(
            authorization,
            command_id=str(command.command_id or ""),
            action=command.action.value,
            target=command.target.value,
            parameters=dict(command.parameters),
            target_profile=self.target_mode,
        )
        if not isinstance(identity, dict):
            raise ValueError("operator authorization verifier returned invalid data")
        confirmation_count = authorization.get("confirmation_count")
        if confirmation_count != 2:
            raise ValueError("operator authorization confirmation count is invalid")
        return authorization, confirmation_count

    def _safe_parameter_overrides(self, raw_json: str) -> dict[str, object]:
        if not raw_json:
            return {}
        try:
            payload = json.loads(raw_json)
        except json.JSONDecodeError:
            self.get_logger().warning("parameter_overrides_json invalido; se ignora.")
            return {}
        if not isinstance(payload, dict):
            return {}
        allowed_keys = {
            "object_id",
            "object_class",
            "color",
        }
        return {
            str(key): value
            for key, value in payload.items()
            if str(key) in allowed_keys
        }

    def _handle_perception_inventory(self, message: String) -> None:
        try:
            payload = json.loads(message.data)
            if not isinstance(payload, dict):
                raise ValueError("el inventario no es un objeto JSON")
            payload = normalize_perception_inventory_ingress(
                payload,
                target_mode=self.target_mode,
            )
        except (json.JSONDecodeError, ValueError) as exc:
            with self._perception_lock:
                self._perception_inventory = None
                self._perception_received_monotonic = None
            self.get_logger().warning(f"Inventario perceptivo invalido: {exc}")
            return
        with self._perception_lock:
            self._perception_inventory = dict(payload)
            self._perception_received_monotonic = time.monotonic()

    def _handle_perception_health(self, message: String) -> None:
        try:
            payload = json.loads(message.data)
            if not isinstance(payload, dict):
                raise ValueError("la salud no es un objeto JSON")
            if payload.get("schema") != PERCEPTION_HEALTH_SCHEMA:
                raise ValueError("schema de salud no soportado")
        except (json.JSONDecodeError, ValueError) as exc:
            with self._perception_lock:
                self._perception_health = None
                self._perception_health_received_monotonic = None
            self.get_logger().warning(f"Salud perceptiva invalida: {exc}")
            return
        with self._perception_lock:
            self._perception_health = dict(payload)
            self._perception_health_received_monotonic = time.monotonic()

    def _handle_scan_review(self, message: String) -> None:
        try:
            payload = json.loads(message.data)
            if not isinstance(payload, dict):
                raise ValueError("la revision no es un objeto JSON")
            inventory_updated_at = str(
                payload.get("inventory_updated_at") or ""
            ).strip()
            if not inventory_updated_at:
                raise ValueError("falta inventory_updated_at")
            coverage = payload.get("scan_coverage_complete") is True
            accepted = payload.get("operator_accepted") is True
        except (json.JSONDecodeError, ValueError) as exc:
            with self._perception_lock:
                self._scan_review = {
                    "scan_coverage_complete": False,
                    "operator_accepted": False,
                    "must_rescan": True,
                    "inventory_updated_at": None,
                }
            self.get_logger().warning(f"Revision de barrido invalida: {exc}")
            return
        with self._perception_lock:
            self._scan_review = {
                "scan_coverage_complete": coverage,
                "operator_accepted": accepted,
                "must_rescan": not (coverage and accepted),
                "inventory_updated_at": inventory_updated_at,
            }

    def _handle_safety_scan(self, message: LaserScan) -> None:
        if self.live_motion_safety is None:
            return
        self.live_motion_safety.update_scan(
            message.ranges,
            angle_min=float(message.angle_min),
            angle_increment=float(message.angle_increment),
            range_min=float(message.range_min),
            range_max=float(message.range_max),
        )

    def _handle_safety_odom(self, message: Odometry) -> None:
        if self.live_motion_safety is None:
            return
        position = message.pose.pose.position
        self.live_motion_safety.update_odom(
            x_m=float(position.x),
            y_m=float(position.y),
        )

    def _handle_safety_health(self, message: String) -> None:
        if self.live_motion_safety is None:
            return
        try:
            payload = json.loads(message.data)
            if not isinstance(payload, dict):
                raise ValueError("health no es un objeto")
        except (json.JSONDecodeError, ValueError) as exc:
            self.live_motion_safety.close_health_from_raw(
                battery_soc=None,
                motor_temp_c=None,
                fault=True,
            )
            self.get_logger().warning(f"Estado Go2 invalido: {exc}")
            return
        battery = _float_or_none(payload.get("battery_soc"))
        temperature = _float_or_none(payload.get("motor_temp_c"))
        temperatures = payload.get("motor_temperatures_c")
        if temperature is None and isinstance(temperatures, list):
            parsed = [_float_or_none(value) for value in temperatures]
            valid = [value for value in parsed if value is not None]
            temperature = max(valid) if valid else None
        contract_invalid = not (
            payload.get("schema") == "tfg.go2.health.v1"
            and isinstance(payload.get("fault"), bool)
            and battery is not None
            and 0.0 <= battery <= 1.0
            and temperature is not None
            and -40.0 <= temperature <= 150.0
        )
        self.live_motion_safety.close_health_from_raw(
            battery_soc=battery,
            motor_temp_c=temperature,
            fault=contract_invalid or payload.get("fault") is True,
        )

    def _handle_motion_mode(self, message: String) -> None:
        if self.live_motion_safety is None:
            return
        mode: str | None = None
        fault = True
        try:
            payload = json.loads(message.data)
            if isinstance(payload, dict):
                raw_mode = payload.get("mode")
                if isinstance(raw_mode, str):
                    mode = raw_mode
                fault = not (
                    payload.get("schema") == "tfg.go2.motion-mode.v1"
                    and payload.get("fault") is False
                )
            else:
                raise ValueError("motion mode no es un objeto")
        except json.JSONDecodeError:
            fault = True
        except ValueError:
            fault = True
        self.live_motion_safety.close_motion_mode_from_raw(None if fault else mode)

    def _close_from_authenticated_telemetry(
        self, payload: Mapping[str, object]
    ) -> None:
        state = self.live_motion_safety
        if state is None:
            return
        snapshot = payload.get("safety_snapshot")
        health = snapshot.get("health") if isinstance(snapshot, dict) else None
        motion_mode = (
            snapshot.get("motion_mode") if isinstance(snapshot, dict) else None
        )
        if isinstance(health, dict):
            battery_soc = _float_or_none(health.get("battery_soc"))
            motor_temp_c = _float_or_none(health.get("motor_temp_c"))
            health_invalid = not (
                set(health) == {"battery_soc", "motor_temp_c", "fault"}
                and isinstance(health.get("fault"), bool)
                and battery_soc is not None
                and 0.0 <= battery_soc <= 1.0
                and motor_temp_c is not None
                and -40.0 <= motor_temp_c <= 150.0
            )
            state.close_health_from_raw(
                battery_soc=battery_soc,
                motor_temp_c=motor_temp_c,
                fault=health_invalid or health.get("fault") is True,
            )
        else:
            state.close_health_from_raw(
                battery_soc=None,
                motor_temp_c=None,
                fault=True,
            )
        if isinstance(motion_mode, dict):
            mode = motion_mode.get("mode")
            mode_invalid = not (
                set(motion_mode) == {"mode", "fault"}
                and isinstance(mode, str)
                and motion_mode.get("fault") is False
            )
            state.close_motion_mode_from_raw(None if mode_invalid else mode)
        else:
            state.close_motion_mode_from_raw(None)

    def _handle_telemetry_status(self, message: String) -> None:
        state = self.live_motion_safety
        if state is None:
            return
        try:
            payload = json.loads(message.data)
            if not isinstance(payload, dict):
                raise ValueError("telemetry status is not an object")
            verifier = self._telemetry_authority_verifier
            verify = getattr(verifier, "verify", None)
            if not callable(verify):
                raise ValueError(
                    self._telemetry_authority_error
                    or "telemetry authority verifier is unavailable"
                )
            with self._telemetry_lock:
                identity = verify(payload)
                if not isinstance(identity, dict):
                    raise ValueError("telemetry authority identity is invalid")
                self._close_from_authenticated_telemetry(payload)
                preliminary_authority_id = tuple(
                    str(identity.get(field_name) or "")
                    for field_name in ("producer_id", "key_id", "key_version")
                )
                previous_sequence = self._telemetry_sequence_high_water.get(
                    preliminary_authority_id
                )
                now_ros_ns = int(self.get_clock().now().nanoseconds)
                accepted = validate_telemetry_status_payload(
                    payload,
                    identity,
                    expected_outputs=self._telemetry_expected_outputs,
                    expected_sources=self._telemetry_expected_sources,
                    now_ros_ns=now_ros_ns,
                    max_age_s=state.telemetry_attestation_max_age_s,
                    previous_sequence=previous_sequence,
                )
                if (
                    accepted.authority_id not in self._telemetry_sequence_high_water
                    and len(self._telemetry_sequence_high_water)
                    >= MAX_TELEMETRY_AUTHORITY_HIGH_WATER
                ):
                    raise ValueError("telemetry authority high-water set is full")
                if not state.accept_signed_telemetry(
                    identity=accepted.authority_identity,
                    sequence=accepted.sequence,
                    generated_at_ns=accepted.generated_at_ns,
                    remaining_ttl_s=accepted.remaining_ttl_s,
                    battery_soc=accepted.battery_soc,
                    motor_temp_c=accepted.motor_temp_c,
                    fault=accepted.fault,
                    mode=accepted.mode,
                ):
                    raise ValueError("telemetry live safety state rejected acceptance")
                self._telemetry_sequence_high_water[accepted.authority_id] = (
                    accepted.sequence
                )
            self._telemetry_authority_error = None
        except Exception as exc:
            self._telemetry_authority_error = str(exc)
            state.invalidate_telemetry_attestation("telemetry_attestation_invalid")
            self.get_logger().warning(f"Telemetria Go2 no acreditada: {exc}")

    def _handle_localization_quality(self, message: Float32) -> None:
        if self.live_motion_safety is not None:
            self.live_motion_safety.update_localization_quality(float(message.data))

    def _handle_safety_ack(self, message: String) -> None:
        if self.live_motion_safety is None:
            return
        try:
            payload = json.loads(message.data)
            if not isinstance(payload, dict):
                raise ValueError("ack no es un objeto")
        except (json.JSONDecodeError, ValueError) as exc:
            self.get_logger().warning(f"Reconocimiento de seguridad invalido: {exc}")
            return
        result = self.live_motion_safety.acknowledge(
            link=payload.get("link") is True,
            obstacle=payload.get("obstacle") is True,
            health=payload.get("health") is True,
        )
        self.get_logger().info(f"Reconocimiento de seguridad: {result}")

    def _publish_motion_safety_state(self) -> None:
        if self.live_motion_safety is None or self.motion_safety_publisher is None:
            return
        payload = self.live_motion_safety.readiness(target_mode=self.target_mode)
        signer = self._motion_safety_signer
        if signer is None:
            payload = blocking_live_safety_payload(
                payload,
                error=(
                    self._motion_safety_authority_error
                    or "live safety authority signer is not configured"
                ),
            )
        else:
            self._motion_safety_sequence += 1
            sign = getattr(signer, "sign", None)
            try:
                if not callable(sign):
                    raise TypeError("live safety authority signer is invalid")
                signed = sign(payload, sequence=self._motion_safety_sequence)
                if not isinstance(signed, dict):
                    raise TypeError(
                        "live safety authority signer returned invalid data"
                    )
                payload = signed
                self._motion_safety_authority_error = None
            except Exception as exc:  # A failed signer can only downgrade to blocking.
                self._motion_safety_authority_error = str(exc)
                payload = blocking_live_safety_payload(payload, error=str(exc))
        self.motion_safety_publisher.publish(
            String(data=json.dumps(payload, ensure_ascii=True, sort_keys=True))
        )

    def _resolve_command_target(
        self,
        command: HighLevelCommand,
        selectors: dict[str, object],
    ) -> TargetResolution:
        if command.action not in OBJECT_MOTION_ACTIONS:
            return TargetResolution(parameters={})
        with self._perception_lock:
            inventory = (
                dict(self._perception_inventory)
                if self._perception_inventory is not None
                else None
            )
            received_at = self._perception_received_monotonic
            health = (
                dict(self._perception_health)
                if getattr(self, "_perception_health", None) is not None
                else None
            )
            health_received_at = getattr(
                self, "_perception_health_received_monotonic", None
            )
            review = dict(self._scan_review)
        if inventory is not None:
            reviewed_inventory = str(review.get("inventory_updated_at") or "")
            current_inventory = str(inventory.get("updated_at") or "")
            review_matches = (
                bool(reviewed_inventory) and reviewed_inventory == current_inventory
            )
            inventory.update(
                {
                    "scan_coverage_complete": bool(
                        review.get("scan_coverage_complete") and review_matches
                    ),
                    "operator_accepted": bool(
                        review.get("operator_accepted") and review_matches
                    ),
                    "must_rescan": bool(review.get("must_rescan", True))
                    or not review_matches,
                }
            )
        received_age_s = (
            max(0.0, time.monotonic() - received_at)
            if received_at is not None
            else None
        )
        health_received_age_s = (
            max(0.0, time.monotonic() - health_received_at)
            if health_received_at is not None
            else None
        )
        return resolve_authoritative_target(
            command,
            selectors,
            inventory,
            received_age_s=received_age_s,
            max_age_s=self.perception_inventory_max_age_s,
            target_mode=self.target_mode,
            allow_simulation_catalog_fallback=bool(
                getattr(self, "simulation_catalog_fallback", False)
            ),
            health=health,
            health_received_age_s=health_received_age_s,
        )

    def _blocked_outcome(
        self,
        reason: str,
        *,
        auto_confirm: bool,
        confirmation_count: int | None,
        requires_confirmation: bool = False,
        required_confirmations: int = 0,
    ) -> CommandOutcome:
        confirmations_provided = (
            int(confirmation_count)
            if confirmation_count is not None
            else (1 if auto_confirm else 0)
        )
        outcome = CommandOutcome(
            accepted=False,
            executed=False,
            requires_confirmation=requires_confirmation,
            required_confirmations=required_confirmations,
            confirmations_provided=confirmations_provided,
            state_before=self.task_manager.state,
            state_after=self.task_manager.state,
            safety=SafetyDecision(
                allowed=False,
                requires_confirmation=requires_confirmation,
                required_confirmations=required_confirmations,
                safety_level="blocked",
                reason=reason,
            ),
        )
        self.task_manager.last_outcome = outcome
        return outcome

    def _command_to_msg(self, command: HighLevelCommand) -> HighLevelCommandMsg:
        msg = HighLevelCommandMsg()
        msg.stamp = self.get_clock().now().to_msg()
        msg.source = command.source
        msg.raw_text = command.raw_text
        msg.normalized_text = command.normalized_text
        msg.action = command.action.value
        msg.target = command.target.value
        msg.parameters_json = dump_parameters(command)
        msg.confidence = float(command.confidence)
        msg.requires_confirmation = bool(command.requires_confirmation)
        return msg

    def _outcome_to_msg(self, outcome, *, command_id: str = "") -> ExecutionResult:
        msg = ExecutionResult()
        msg.stamp = self.get_clock().now().to_msg()
        msg.command_id = str(command_id)
        msg.accepted = outcome.accepted
        msg.executed = outcome.executed
        msg.requires_confirmation = outcome.requires_confirmation
        msg.required_confirmations = outcome.required_confirmations
        msg.confirmations_provided = outcome.confirmations_provided
        msg.safety_level = outcome.safety.safety_level
        msg.reason = outcome.safety.reason or ""
        msg.state_before = outcome.state_before
        msg.state_after = outcome.state_after
        msg.execution_json = dump_execution(outcome)
        return msg


def main() -> None:  # pragma: no cover - integration-tested only in ROS-capable envs
    if rclpy is None:
        raise RuntimeError(
            "rclpy and go2_d1_interfaces are required to run voice_orchestrator."
        ) from _ROS_IMPORT_ERROR

    rclpy.init()
    node = VoiceOrchestratorNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()

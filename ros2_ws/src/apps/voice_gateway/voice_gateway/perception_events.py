from __future__ import annotations

import json
import math
import os
import threading
import time
from collections import Counter, deque
from datetime import datetime, timezone
from typing import Any, Callable

from .operator_objects import OperatorObjectRegistry

PERCEPTION_INVENTORY_TOPIC = "/tfg/perception/detections"
PERCEPTION_HEALTH_TOPIC = "/tfg/perception/health"
PERCEPTION_HEALTH_SCHEMA = "tfg.perception.health.v1"
PERCEPTION_HEALTH_TTL_S = 5.0
MAX_PERCEPTION_HEALTH_FUTURE_SKEW_S = 1.0

# Deliberately mirrors perception_bridge.contracts without importing across the
# package boundary. Only the gateway adds simulation-only sources below.
REAL_SPATIAL_VALIDATION_SOURCES: dict[str, str] = {
    "depth_camera_info_tf": "depth_tf",
    "depth_tf": "depth_tf",
    "yolo26_depth_camera_info_tf": "depth_tf",
    "yolo26_external_rgbd_map": "external_rgbd_map",
    "lidar_fusion": "lidar",
    "pointcloud_fusion": "lidar",
    "scan_fusion": "lidar",
    "yolo26_lidar_fusion": "lidar",
}

SIMULATION_ONLY_SPATIAL_SOURCES: dict[str, str] = {
    "semantic_discovery_ground_truth": "sim_ground_truth",
    "simulated_orbital_camera_ground_truth": "sim_ground_truth",
}

SIMULATION_CATALOG_SOURCES = frozenset(SIMULATION_ONLY_SPATIAL_SOURCES)

SPATIAL_VALIDATION_SOURCES: dict[str, str] = {
    **REAL_SPATIAL_VALIDATION_SOURCES,
    **SIMULATION_ONLY_SPATIAL_SOURCES,
}

HARDWARE_REPLACEMENT_BLOCK_REASON = (
    "El inventario requiere percepcion real "
    "(requires_real_perception_replacement=true); la evidencia simulada no "
    "autoriza movimiento en hardware."
)
HARDWARE_INVENTORY_UNAVAILABLE_REASON = (
    "El inventario perceptivo no esta disponible y no autoriza movimiento "
    "en hardware."
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _aware_utc_timestamp(value: object) -> datetime | None:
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
        return None
    return parsed.astimezone(timezone.utc)


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _effective_health_profile(target_mode: str | None) -> str:
    mode = str(target_mode or "").strip().upper()
    if mode != "HARDWARE":
        return mode
    configured = os.environ.get("TFG_TARGET_MODE", "").strip().upper()
    return configured if is_hardware_target_mode(configured) else mode


def normalize_perception_health(
    payload: dict[str, Any] | None,
    *,
    target_mode: str | None,
    now: datetime | None = None,
    ttl_seconds: float = PERCEPTION_HEALTH_TTL_S,
    received_age_s: float | None = None,
) -> dict[str, Any]:
    """Validate health evidence and force unsafe claims to a closed state."""

    if not math.isfinite(ttl_seconds) or ttl_seconds <= 0.0:
        raise ValueError("Perception health TTL must be finite and positive.")
    data = dict(payload) if isinstance(payload, dict) else {}
    current = _utc_datetime(now or datetime.now(timezone.utc))
    errors: list[str] = []
    stale_reasons: list[str] = []

    if data.get("schema") != PERCEPTION_HEALTH_SCHEMA:
        errors.append("Schema de salud de percepcion no valido.")

    updated_at = _aware_utc_timestamp(data.get("updated_at"))
    received_at = _aware_utc_timestamp(data.get("received_at"))
    updated_age_s: float | None = None
    received_wall_age_s: float | None = None
    if updated_at is None:
        errors.append("updated_at ausente o no valido.")
    else:
        updated_age_s = (current - updated_at).total_seconds()
        if updated_age_s < -MAX_PERCEPTION_HEALTH_FUTURE_SKEW_S:
            errors.append("updated_at esta en el futuro.")
        else:
            updated_age_s = max(0.0, updated_age_s)
            if updated_age_s > ttl_seconds:
                stale_reasons.append(
                    "La salud de percepcion esta obsoleta por updated_at."
                )

    if received_at is None:
        errors.append("received_at ausente o no valido.")
    else:
        received_wall_age_s = (current - received_at).total_seconds()
        if received_wall_age_s < -MAX_PERCEPTION_HEALTH_FUTURE_SKEW_S:
            errors.append("received_at esta en el futuro.")
        else:
            received_wall_age_s = max(0.0, received_wall_age_s)
            if received_wall_age_s > ttl_seconds:
                stale_reasons.append(
                    "La salud de percepcion esta obsoleta desde su recepcion."
                )
    if (
        updated_at is not None
        and received_at is not None
        and (updated_at - received_at).total_seconds()
        > MAX_PERCEPTION_HEALTH_FUTURE_SKEW_S
    ):
        errors.append("updated_at es posterior a received_at.")
    if received_age_s is not None and received_age_s > ttl_seconds:
        stale_reasons.append(
            "La salud de percepcion supero el TTL desde su recepcion local."
        )

    state = data.get("state")
    motion_ready = data.get("motion_target_ready")
    perception_not_ready = data.get("perception_not_ready")
    reasons = data.get("reasons")
    if not isinstance(state, str) or not state.strip():
        errors.append("state ausente o no valido.")
    if not isinstance(motion_ready, bool):
        errors.append("motion_target_ready debe ser booleano.")
    if not isinstance(perception_not_ready, bool):
        errors.append("perception_not_ready debe ser booleano.")
    if not isinstance(reasons, list) or not all(
        isinstance(reason, str) for reason in reasons
    ):
        errors.append("reasons debe ser una lista de texto.")

    reported_ready = isinstance(state, str) and state.strip().lower() == "ready"
    readiness_flags = motion_ready is True and perception_not_ready is False
    if reported_ready != readiness_flags:
        errors.append("El estado y los flags de readiness son incoherentes.")

    expected_profile = _effective_health_profile(target_mode)
    reported_profile = str(data.get("profile") or "").strip().upper()
    profile_consistent = bool(expected_profile) and reported_profile == expected_profile
    if not profile_consistent:
        errors.append("El perfil de salud no coincide con el target activo.")

    stale = bool(stale_reasons)
    valid = not errors and not stale
    normalized_reasons = (
        [str(reason) for reason in reasons] if isinstance(reasons, list) else []
    )
    for reason in [*errors, *stale_reasons]:
        if reason not in normalized_reasons:
            normalized_reasons.append(reason)

    normalized = {
        **data,
        "state": str(state).strip().lower() if isinstance(state, str) else state,
        "valid": valid,
        "stale": stale,
        "target_profile_consistent": profile_consistent,
        "age_seconds": updated_age_s,
        "received_age_seconds": (
            received_age_s if received_age_s is not None else received_wall_age_s
        ),
        "reasons": normalized_reasons,
    }
    if valid:
        return normalized

    normalized["reported_state"] = state
    normalized["state"] = (
        str(state).strip().lower()
        if isinstance(state, str) and state.strip().lower() != "ready"
        else "unavailable"
    )
    normalized["motion_target_ready"] = False
    normalized["perception_not_ready"] = True
    return normalized


def perception_health_ready_for_target(
    payload: dict[str, Any] | None,
    *,
    target_mode: str,
    now: datetime | None = None,
    ttl_seconds: float = PERCEPTION_HEALTH_TTL_S,
) -> bool:
    health = normalize_perception_health(
        payload,
        target_mode=target_mode,
        now=now,
        ttl_seconds=ttl_seconds,
    )
    return (
        health.get("valid") is True
        and health.get("state") == "ready"
        and health.get("motion_target_ready") is True
        and health.get("perception_not_ready") is False
    )


def _float_or_none(value: Any) -> float | None:
    try:
        return round(float(value), 3)
    except (TypeError, ValueError):
        return None


def _relative_position_from_bearing(bearing_deg: float | None) -> str | None:
    """Classify a current bearing for dialogue without using object identifiers."""

    if bearing_deg is None or not math.isfinite(bearing_deg):
        return None
    normalized = (bearing_deg + 180.0) % 360.0 - 180.0
    if abs(normalized) <= 45.0:
        return "front"
    if normalized >= 135.0 or normalized <= -135.0:
        return "behind"
    return "left" if normalized > 0.0 else "right"


def _scan_origin(payload: object) -> tuple[float, float, float] | None:
    if not isinstance(payload, dict):
        return None
    x_m = _float_or_none(payload.get("x_m"))
    y_m = _float_or_none(payload.get("y_m"))
    yaw_deg = _float_or_none(payload.get("yaw_deg"))
    if x_m is None or y_m is None or yaw_deg is None:
        return None
    return x_m, y_m, yaw_deg


def _is_simulation_catalog_evidence(raw: dict[str, Any], source: str) -> bool:
    if _normalized_source(source) in SIMULATION_CATALOG_SOURCES:
        return True
    evidence = raw.get("evidence")
    return isinstance(evidence, dict) and evidence.get("kind") == "simulation_catalog"


def _runtime_relative_geometry(
    *,
    x_m: float | None,
    y_m: float | None,
    scan_origin: tuple[float, float, float] | None,
) -> tuple[float, float] | None:
    """Derive distance and bearing from the current pose in the simulation map."""

    if x_m is None or y_m is None or scan_origin is None:
        return None
    origin_x, origin_y, origin_yaw_deg = scan_origin
    dx = x_m - origin_x
    dy = y_m - origin_y
    distance_m = math.hypot(dx, dy)
    bearing_deg = math.degrees(math.atan2(dy, dx)) - origin_yaw_deg
    bearing_deg = (bearing_deg + 180.0) % 360.0 - 180.0
    return round(distance_m, 3), round(bearing_deg, 1)


def _runtime_approach_goal(
    *,
    x_m: float | None,
    y_m: float | None,
    scan_origin: tuple[float, float, float] | None,
    stand_off_m: float = 0.55,
) -> dict[str, float] | None:
    """Refresh a moved simulated object's 2D approach pose from its current pose."""

    if x_m is None or y_m is None or scan_origin is None:
        return None
    robot_x, robot_y, _robot_yaw_deg = scan_origin
    dx = x_m - robot_x
    dy = y_m - robot_y
    distance_m = math.hypot(dx, dy)
    if distance_m <= 1e-6:
        return None
    travel_m = max(0.0, distance_m - max(0.0, stand_off_m))
    return {
        "x_m": round(robot_x + dx / distance_m * travel_m, 3),
        "y_m": round(robot_y + dy / distance_m * travel_m, 3),
        "yaw_deg": round(math.degrees(math.atan2(dy, dx)), 1),
    }


def _catalog_pose_changed(
    raw: dict[str, Any], x_m: float | None, y_m: float | None
) -> bool:
    catalog_pose = raw.get("catalog_pose")
    if not isinstance(catalog_pose, dict) or x_m is None or y_m is None:
        return False
    catalog_x = _float_or_none(catalog_pose.get("x_m"))
    catalog_y = _float_or_none(catalog_pose.get("y_m"))
    return (
        catalog_x is not None
        and catalog_y is not None
        and math.hypot(x_m - catalog_x, y_m - catalog_y) > 0.01
    )


def _normalized_evidence(raw: dict[str, Any], source: str) -> dict[str, Any]:
    evidence = raw.get("evidence")
    normalized = dict(evidence) if isinstance(evidence, dict) else {}
    if _is_simulation_catalog_evidence(raw, source):
        normalized.update(
            {
                "kind": "simulation_catalog",
                "detector": "catalog_ground_truth",
                "yolo_inference": False,
                "spatial_authority": "simulation_only",
            }
        )
    elif _normalized_source(source).startswith("yolo"):
        normalized.setdefault("kind", "yolo_inference")
        normalized.setdefault("yolo_inference", True)
    else:
        normalized.setdefault("kind", "reported_perception")
        normalized.setdefault("yolo_inference", False)
    return normalized


def _clamp_confidence(value: Any) -> float:
    try:
        raw = float(value)
    except (TypeError, ValueError):
        raw = 0.0
    return round(max(0.0, min(1.0, raw)), 3)


def _string_list(value: Any) -> list[str] | None:
    if not isinstance(value, (list, tuple)):
        return None
    items = [str(item) for item in value if isinstance(item, str)]
    return items if len(items) == len(value) else None


def is_hardware_target_mode(target_mode: str | None) -> bool:
    return str(target_mode or "").strip().upper().startswith("HARDWARE")


def _normalized_source(source: str) -> str:
    return (source or "").strip().lower()


def _declared_spatial_validation_modality(source: str) -> str | None:
    return SPATIAL_VALIDATION_SOURCES.get(_normalized_source(source))


def _spatial_validation_modality(
    source: str, *, target_mode: str | None = None
) -> str | None:
    sources = (
        REAL_SPATIAL_VALIDATION_SOURCES
        if is_hardware_target_mode(target_mode)
        else SPATIAL_VALIDATION_SOURCES
    )
    return sources.get(_normalized_source(source))


def inventory_requires_real_perception_replacement(
    inventory: dict[str, Any],
) -> bool:
    if bool(inventory.get("requires_real_perception_replacement", False)):
        return True
    summary = inventory.get("summary")
    if isinstance(summary, dict) and bool(
        summary.get("requires_real_perception_replacement", False)
    ):
        return True
    detections = inventory.get("detections")
    return isinstance(detections, list) and any(
        isinstance(item, dict)
        and bool(item.get("requires_real_perception_replacement", False))
        for item in detections
    )


def _has_spatial_pose(item: dict[str, Any]) -> bool:
    if (
        _float_or_none(item.get("x_m")) is not None
        and _float_or_none(item.get("y_m")) is not None
    ):
        return True
    approach_goal = item.get("approach_goal")
    return (
        isinstance(approach_goal, dict)
        and _float_or_none(approach_goal.get("x_m")) is not None
        and _float_or_none(approach_goal.get("y_m")) is not None
    )


def _motion_target_ready_for_mode(
    *,
    source: str,
    localized: bool,
    validated: bool,
    stale: bool,
    producer_ready: object,
    robot_pose_ready: object,
    requires_real_perception_replacement: bool,
    target_mode: str | None,
) -> bool:
    if robot_pose_ready is False:
        return False
    if producer_ready is False and is_hardware_target_mode(target_mode):
        return False
    if is_hardware_target_mode(target_mode) and requires_real_perception_replacement:
        return False
    return bool(
        localized
        and validated
        and not stale
        and _spatial_validation_modality(source, target_mode=target_mode) is not None
    )


def _spatial_validation_record(
    *,
    source: str,
    localized: bool,
    validated: bool,
    motion_target_ready: bool,
    robot_pose_ready: object,
    requires_real_perception_replacement: bool,
    target_mode: str | None,
) -> dict[str, Any]:
    declared_modality = _declared_spatial_validation_modality(source)
    trusted_modality = _spatial_validation_modality(source, target_mode=target_mode)
    if not localized:
        status = "not_localized"
        reason = "deteccion 2D: informa, pero no autoriza coordenadas"
    elif is_hardware_target_mode(target_mode) and requires_real_perception_replacement:
        status = "requires_real_perception_replacement"
        reason = HARDWARE_REPLACEMENT_BLOCK_REASON
    elif (
        is_hardware_target_mode(target_mode)
        and _normalized_source(source) in SIMULATION_ONLY_SPATIAL_SOURCES
    ):
        status = "simulation_only_source"
        reason = (
            "fuente espacial solo de simulacion: no autoriza movimiento en "
            "hardware; usa depth/TF calibrado o lidar"
        )
    elif trusted_modality is None:
        status = "untrusted_spatial_source"
        reason = "la fuente espacial no esta declarada como valida"
    elif not validated:
        status = "not_validated"
        reason = "confianza insuficiente o validacion espacial fallida"
    elif robot_pose_ready is False:
        status = "robot_pose_unavailable"
        reason = (
            "objeto localizado en el mapa; falta una pose fresca del Go2 para "
            "calcular una aproximacion"
        )
    else:
        status = "validated"
        reason = "fuente espacial fiable y confianza suficiente"
    return {
        "source": source,
        "modality": declared_modality or "none",
        "status": status,
        "motion_target_ready": motion_target_ready,
        "robot_pose_ready": robot_pose_ready,
        "reason": reason,
    }


def normalize_detection(
    raw: dict[str, Any],
    *,
    source: str,
    target_mode: str | None = None,
    requires_real_perception_replacement: bool = False,
    scan_origin: tuple[float, float, float] | None = None,
) -> dict[str, Any]:
    object_id = str(raw.get("object_id") or raw.get("name") or "unknown_object")
    label = str(raw.get("label") or object_id)
    item_source = str(raw.get("source") or source)
    confidence = _clamp_confidence(raw.get("confidence", 0.0))
    ambiguous = bool(raw.get("ambiguous", False))
    robot_pose_ready = raw.get("robot_pose_ready")
    if not isinstance(robot_pose_ready, bool):
        robot_pose_ready = None
    approach_goal_ready = raw.get("approach_goal_ready")
    if not isinstance(approach_goal_ready, bool):
        approach_goal_ready = None
    x_m = _float_or_none(raw.get("x_m"))
    y_m = _float_or_none(raw.get("y_m"))
    simulation_catalog = _is_simulation_catalog_evidence(raw, item_source)
    runtime_geometry = (
        _runtime_relative_geometry(x_m=x_m, y_m=y_m, scan_origin=scan_origin)
        if simulation_catalog
        else None
    )
    approach_goal = raw.get("approach_goal")
    approach_has_pose = (
        isinstance(approach_goal, dict)
        and _float_or_none(approach_goal.get("x_m")) is not None
        and _float_or_none(approach_goal.get("y_m")) is not None
    )
    localized = (
        bool(raw.get("localized", False))
        or (x_m is not None and y_m is not None)
        or approach_has_pose
    )
    if "validated" in raw:
        candidate_validated = bool(raw.get("validated"))
    else:
        candidate_validated = confidence >= 0.5 and localized
    observed_in_current_frame = raw.get("observed_in_current_frame")
    stale = bool(raw.get("stale", False)) or observed_in_current_frame is False
    last_seen_age_s = _float_or_none(raw.get("last_seen_age_s"))
    if last_seen_age_s is not None and last_seen_age_s < 0.0:
        stale = True
    item_requires_real_perception = requires_real_perception_replacement or bool(
        raw.get("requires_real_perception_replacement", False)
    )
    trusted_modality = _spatial_validation_modality(
        item_source, target_mode=target_mode
    )
    replacement_blocks_hardware = (
        is_hardware_target_mode(target_mode) and item_requires_real_perception
    )
    semantic_validated = bool(
        raw.get("semantic_validated", confidence >= 0.5)
        and not stale
        and not replacement_blocks_hardware
    )
    validated = bool(
        candidate_validated
        and localized
        and trusted_modality is not None
        and not stale
        and not replacement_blocks_hardware
    )
    motion_target_ready = _motion_target_ready_for_mode(
        source=item_source,
        localized=localized,
        validated=validated,
        stale=stale,
        producer_ready=raw.get("motion_target_ready"),
        robot_pose_ready=robot_pose_ready,
        requires_real_perception_replacement=item_requires_real_perception,
        target_mode=target_mode,
    )
    record: dict[str, Any] = {
        "name": object_id,
        "object_id": object_id,
        "label": label,
        "kind": "perceived_object",
        "source": item_source,
        "confidence": confidence,
        "semantic_validated": semantic_validated,
        "localized": localized,
        "validated": validated,
        "motion_target_ready": motion_target_ready,
        "robot_pose_ready": robot_pose_ready,
        "approach_goal_ready": approach_goal_ready,
        "requires_real_perception_replacement": item_requires_real_perception,
        "spatial_validation": _spatial_validation_record(
            source=item_source,
            localized=localized,
            validated=validated,
            motion_target_ready=motion_target_ready,
            robot_pose_ready=robot_pose_ready,
            requires_real_perception_replacement=item_requires_real_perception,
            target_mode=target_mode,
        ),
        "ambiguous": ambiguous,
        "stale": stale,
        "evidence": _normalized_evidence(raw, item_source),
    }
    if observed_in_current_frame is not None:
        record["observed_in_current_frame"] = bool(observed_in_current_frame)
    if last_seen_age_s is not None:
        record["last_seen_age_s"] = last_seen_age_s
    for key in ("captured_at", "last_seen_at"):
        if key in raw:
            value = raw.get(key)
            record[key] = str(value) if value is not None else None
    for key in (
        "object_class",
        "color",
        "risk",
        "approach_goal",
        "confidence_scope",
        "presence_confirmed",
        "registered_at",
        "provenance",
        "catalog_label",
        "natural_label",
        "catalog_pose",
        "pose_revision",
    ):
        if key in raw:
            record[key] = raw[key]
    if "aliases" in raw:
        aliases = _string_list(raw.get("aliases"))
        if aliases is not None:
            record["aliases"] = aliases
    if "affordances" in raw:
        affordances = _string_list(raw.get("affordances"))
        if affordances is not None:
            record["affordances"] = affordances
    for key in ("distance_m", "bearing_deg"):
        value = _float_or_none(raw.get(key))
        if value is not None:
            record[key] = value
    if runtime_geometry is not None:
        record["distance_m"], record["bearing_deg"] = runtime_geometry
        record["relative_position"] = _relative_position_from_bearing(
            runtime_geometry[1]
        )
        if _catalog_pose_changed(raw, x_m, y_m):
            goal = _runtime_approach_goal(
                x_m=x_m,
                y_m=y_m,
                scan_origin=scan_origin,
            )
            if goal is not None:
                record["approach_goal"] = goal
                record["approach_goal_source"] = "runtime_relative_pose"
    elif "bearing_deg" in record:
        record["relative_position"] = _relative_position_from_bearing(
            _float_or_none(record.get("bearing_deg"))
        )
    if x_m is not None:
        record["x_m"] = x_m
    if y_m is not None:
        record["y_m"] = y_m
    return record


def default_perception_inventory() -> dict[str, Any]:
    now = utc_now_iso()
    return {
        "schema": "tfg.perception.inventory.v1",
        "topic": PERCEPTION_INVENTORY_TOPIC,
        "scenario": None,
        "mode": "none",
        "source": "gateway_fallback",
        "updated_at": now,
        "available": False,
        "semantic_available": False,
        "requires_real_perception_replacement": False,
        "detection_count": 0,
        "detections": [],
        "summary": {
            "classes": {},
            "colors": {},
            "ambiguous_count": 0,
            "validated_count": 0,
            "semantic_validated_count": 0,
            "operator_declared_count": 0,
            "motion_ready_count": 0,
            "localized_count": 0,
            "fresh_count": 0,
            "simulation_catalog_count": 0,
            "yolo_inference_count": 0,
        },
    }


def normalize_inventory(
    payload: dict[str, Any], *, target_mode: str | None = None
) -> dict[str, Any]:
    source = str(payload.get("source") or payload.get("mode") or "ros_topic")
    scan_origin = _scan_origin(payload.get("scan_origin"))
    available = True if "available" not in payload else payload.get("available") is True
    semantic_available = (
        available
        if "semantic_available" not in payload
        else payload.get("semantic_available") is True
    )
    requires_real_perception_replacement = (
        inventory_requires_real_perception_replacement(payload)
    )
    raw_detections = payload.get("detections", [])
    if not isinstance(raw_detections, list):
        raw_detections = []
    detections = [
        normalize_detection(
            item,
            source=source,
            target_mode=target_mode,
            requires_real_perception_replacement=requires_real_perception_replacement,
            scan_origin=scan_origin,
        )
        for item in raw_detections
        if isinstance(item, dict)
    ]
    detections.sort(
        key=lambda item: (
            float(item.get("distance_m", 999.0)),
            str(item.get("object_id", "")),
        )
    )
    classes = Counter(str(item.get("object_class") or "unknown") for item in detections)
    colors = Counter(str(item.get("color") or "unknown") for item in detections)
    now = utc_now_iso()
    return {
        **default_perception_inventory(),
        "scenario": payload.get("scenario"),
        "mode": str(payload.get("mode") or "semantic_inventory"),
        "source": source,
        "scan_origin": (
            {"x_m": scan_origin[0], "y_m": scan_origin[1], "yaw_deg": scan_origin[2]}
            if scan_origin is not None
            else None
        ),
        "updated_at": str(payload.get("updated_at") or now),
        "available": available,
        "semantic_available": semantic_available,
        "requires_real_perception_replacement": requires_real_perception_replacement,
        "detection_count": len(detections),
        "detections": detections,
        "summary": {
            "classes": dict(sorted(classes.items())),
            "colors": dict(sorted(colors.items())),
            "ambiguous_count": sum(
                1 for item in detections if bool(item.get("ambiguous"))
            ),
            "validated_count": sum(
                1 for item in detections if bool(item.get("validated"))
            ),
            "semantic_validated_count": sum(
                1 for item in detections if bool(item.get("semantic_validated"))
            ),
            "operator_declared_count": sum(
                1 for item in detections if item.get("source") == "operator_declared"
            ),
            "motion_ready_count": sum(
                1 for item in detections if bool(item.get("motion_target_ready"))
            ),
            "robot_pose_ready_count": sum(
                1 for item in detections if item.get("robot_pose_ready") is True
            ),
            "localized_count": sum(
                1 for item in detections if bool(item.get("localized"))
            ),
            "fresh_count": sum(1 for item in detections if not bool(item.get("stale"))),
            "simulation_catalog_count": sum(
                1
                for item in detections
                if isinstance(item.get("evidence"), dict)
                and item["evidence"].get("kind") == "simulation_catalog"
            ),
            "yolo_inference_count": sum(
                1
                for item in detections
                if isinstance(item.get("evidence"), dict)
                and item["evidence"].get("yolo_inference") is True
            ),
        },
    }


def hardware_inventory_motion_policy(
    inventory: dict[str, Any], *, target_mode: str
) -> tuple[int, str | None]:
    """Recompute hardware readiness from objects, never from a claimed summary."""

    if not is_hardware_target_mode(target_mode):
        summary = inventory.get("summary")
        if isinstance(summary, dict):
            try:
                return max(0, int(summary.get("motion_ready_count", 0))), None
            except (TypeError, ValueError):
                pass
        return 0, None

    if inventory.get("available") is not True:
        return 0, HARDWARE_INVENTORY_UNAVAILABLE_REASON
    if inventory_requires_real_perception_replacement(inventory):
        return 0, HARDWARE_REPLACEMENT_BLOCK_REASON

    raw_detections = inventory.get("detections")
    detections = (
        [item for item in raw_detections if isinstance(item, dict)]
        if isinstance(raw_detections, list)
        else []
    )
    default_source = str(inventory.get("source") or inventory.get("mode") or "")
    ready_count = 0
    blocked_sources: set[str] = set()
    simulation_sources: set[str] = set()
    robot_pose_unavailable: set[str] = set()
    for item in detections:
        item_source = str(item.get("source") or default_source)
        localized = bool(item.get("localized", False)) or _has_spatial_pose(item)
        stale = bool(item.get("stale", False)) or (
            item.get("observed_in_current_frame") is False
        )
        ready = _motion_target_ready_for_mode(
            source=item_source,
            localized=localized,
            validated=item.get("validated") is True,
            stale=stale,
            producer_ready=item.get("motion_target_ready"),
            robot_pose_ready=item.get("robot_pose_ready"),
            requires_real_perception_replacement=bool(
                item.get("requires_real_perception_replacement", False)
            ),
            target_mode=target_mode,
        )
        if ready:
            ready_count += 1
            continue
        if not localized:
            continue
        normalized_source = _normalized_source(item_source)
        if normalized_source in SIMULATION_ONLY_SPATIAL_SOURCES:
            simulation_sources.add(normalized_source)
        elif item.get("validated") is True and item.get("robot_pose_ready") is False:
            robot_pose_unavailable.add(normalized_source or "unknown")
        elif normalized_source not in REAL_SPATIAL_VALIDATION_SOURCES:
            blocked_sources.add(normalized_source or "unknown")

    if ready_count > 0:
        return ready_count, None
    if simulation_sources:
        sources = ", ".join(sorted(simulation_sources))
        return 0, (
            f"La fuente espacial {sources} es solo de simulacion y no autoriza "
            "movimiento en hardware; usa depth/TF calibrado o lidar."
        )
    if robot_pose_unavailable:
        sources = ", ".join(sorted(robot_pose_unavailable))
        return 0, (
            f"El inventario {sources} localiza objetos en map, pero falta una "
            "pose fresca del Go2 para calcular una aproximacion segura."
        )
    if blocked_sources:
        sources = ", ".join(sorted(blocked_sources))
        return 0, (
            f"La fuente espacial {sources} no es fiable para movimiento en "
            "hardware; usa depth/TF calibrado o lidar."
        )
    return 0, None


class PerceptionInventoryStore:
    def __init__(
        self, max_events: int = 200, *, target_mode: str | None = None
    ) -> None:
        self._lock = threading.RLock()
        self._inventory = default_perception_inventory()
        self._events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._counter = 0
        self._target_mode = target_mode
        self._operator_objects = OperatorObjectRegistry()

    def _target_mode_value(self) -> str:
        if self._target_mode is not None:
            return self._target_mode
        return os.environ.get("TFG_TARGET_MODE", "")

    def _merged_inventory_locked(self) -> dict[str, Any]:
        operator_objects = self._operator_objects.snapshot()
        if not operator_objects:
            return dict(self._inventory)
        live = dict(self._inventory)
        live_detections = live.get("detections")
        live_detections = (
            [dict(item) for item in live_detections if isinstance(item, dict)]
            if isinstance(live_detections, list)
            else []
        )
        operator_ids = {str(item["object_id"]) for item in operator_objects}
        detections = [
            item
            for item in live_detections
            if str(item.get("object_id") or "") not in operator_ids
        ]
        detections.extend(operator_objects)
        live_available = bool(live.get("available"))
        payload = {
            **live,
            "available": live_available,
            "semantic_available": True,
            "mode": (
                "mixed_operator_perception" if live_available else "operator_declared"
            ),
            "source": (
                f"{live.get('source') or 'ros_topic'}+operator_declared"
                if live_available
                else "operator_declared"
            ),
            "updated_at": max(
                str(live.get("updated_at") or ""),
                *(str(item.get("registered_at") or "") for item in operator_objects),
            ),
            "detections": detections,
        }
        return normalize_inventory(payload, target_mode=self._target_mode_value())

    def _append_event_locked(
        self, event_type: str, inventory: dict[str, Any], **extra: Any
    ) -> dict[str, Any]:
        self._counter += 1
        event = {
            "id": self._counter,
            "time": utc_now_iso(),
            "type": event_type,
            "inventory": inventory,
            **extra,
        }
        self._events.append(event)
        return dict(event)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._merged_inventory_locked()

    def update(self, payload: dict[str, Any]) -> dict[str, Any]:
        inventory = normalize_inventory(payload, target_mode=self._target_mode_value())
        with self._lock:
            self._inventory = inventory
            merged = self._merged_inventory_locked()
            return self._append_event_locked("perception_inventory", merged)

    def register_operator_object(
        self,
        *,
        object_class: str,
        label: str,
        color: str | None,
        aliases: list[str] | tuple[str, ...],
        affordances: list[str] | tuple[str, ...],
        risk: str,
    ) -> dict[str, Any]:
        with self._lock:
            item = self._operator_objects.register(
                object_class=object_class,
                label=label,
                color=color,
                aliases=aliases,
                affordances=affordances,
                risk=risk,
            )
            inventory = self._merged_inventory_locked()
            event = self._append_event_locked(
                "operator_object_registered", inventory, object=dict(item)
            )
            return {"object": dict(item), "inventory": inventory, "event": event}

    def remove_operator_object(self, object_id: str) -> dict[str, Any]:
        with self._lock:
            removed = self._operator_objects.remove(object_id)
            inventory = self._merged_inventory_locked()
            event = self._append_event_locked(
                "operator_object_removed", inventory, object=dict(removed)
            )
            return {"object": removed, "inventory": inventory, "event": event}

    def operator_objects_snapshot(self) -> dict[str, Any]:
        objects = self._operator_objects.snapshot()
        return {
            "schema": "tfg.operator_objects.v1",
            "volatile": True,
            "spatial_authority": False,
            "object_count": len(objects),
            "objects": objects,
        }

    def events_after(self, last_id: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            return [
                dict(event) for event in self._events if int(event["id"]) > int(last_id)
            ]


class PerceptionHealthStore:
    def __init__(
        self,
        *,
        ttl_seconds: float = PERCEPTION_HEALTH_TTL_S,
        target_mode: str | None = None,
        clock: Callable[[], float] | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if not math.isfinite(ttl_seconds) or ttl_seconds <= 0.0:
            raise ValueError("Perception health TTL must be finite and positive.")
        self._lock = threading.RLock()
        self._ttl_seconds = float(ttl_seconds)
        self._target_mode = target_mode
        self._clock = clock or time.monotonic
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._received_monotonic: float | None = None
        initial_now = _utc_datetime(self._now())
        self._payload: dict[str, Any] = {
            "schema": PERCEPTION_HEALTH_SCHEMA,
            "updated_at": initial_now.isoformat(),
            "received_at": None,
            "profile": None,
            "state": "unavailable",
            "motion_target_ready": False,
            "perception_not_ready": True,
            "reasons": ["Sin telemetria de salud de percepcion."],
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            received_age_s = (
                None
                if self._received_monotonic is None
                else max(0.0, self._clock() - self._received_monotonic)
            )
            target_mode = self._target_mode
            if target_mode is None:
                target_mode = os.environ.get("TFG_TARGET_MODE", "SIMULATION")
            return normalize_perception_health(
                self._payload,
                target_mode=target_mode,
                now=self._now(),
                ttl_seconds=self._ttl_seconds,
                received_age_s=received_age_s,
            )

    def update(self, payload: dict[str, Any]) -> dict[str, Any]:
        received_at = _utc_datetime(self._now())
        with self._lock:
            self._received_monotonic = self._clock()
            self._payload = {**dict(payload), "received_at": received_at.isoformat()}
            target_mode = self._target_mode
            if target_mode is None:
                target_mode = os.environ.get("TFG_TARGET_MODE", "SIMULATION")
            return normalize_perception_health(
                self._payload,
                target_mode=target_mode,
                now=received_at,
                ttl_seconds=self._ttl_seconds,
                received_age_s=0.0,
            )


class PerceptionInventoryMonitor:
    def __init__(
        self,
        store: PerceptionInventoryStore,
        *,
        topic: str = PERCEPTION_INVENTORY_TOPIC,
        node_name: str = "voice_gateway_perception_inventory_monitor",
    ) -> None:
        self.store = store
        self.topic = topic
        self.node_name = node_name
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.available = False
        self.error: str | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._run, name="perception-inventory-monitor", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=4.0)

    def _run(self) -> None:
        try:
            import rclpy  # type: ignore  # noqa: F401
        except Exception as exc:  # pragma: no cover - depends on ROS env.
            self.error = f"ROS no disponible para perception inventory: {exc}"
            return
        while not self._stop.is_set():
            try:
                self._spin_session()
            except Exception as exc:  # pragma: no cover - depends on DDS runtime.
                self.error = f"Monitor perception inventory detenido: {exc}"
                self.available = False
            if self._stop.is_set():
                return
            time.sleep(2.0)

    def _spin_session(self) -> None:
        import rclpy  # type: ignore
        from rclpy.executors import SingleThreadedExecutor  # type: ignore
        from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy  # type: ignore
        from std_msgs.msg import String  # type: ignore

        context = rclpy.Context()
        rclpy.init(context=context)
        node = None
        executor = None
        try:
            node = rclpy.create_node(self.node_name, context=context)
            executor = SingleThreadedExecutor(context=context)
            executor.add_node(node)
            qos = QoSProfile(depth=1)
            qos.reliability = ReliabilityPolicy.RELIABLE
            qos.durability = DurabilityPolicy.TRANSIENT_LOCAL
            node.create_subscription(String, self.topic, self._handle_msg, qos)
            self.available = True
            self.error = None
            while not self._stop.is_set():
                executor.spin_once(timeout_sec=0.2)
        finally:
            self.available = False
            try:
                if executor is not None and node is not None:
                    executor.remove_node(node)
                if node is not None:
                    node.destroy_node()
            except Exception:
                pass
            try:
                if context.ok():
                    rclpy.shutdown(context=context)
            except Exception:
                pass

    def _handle_msg(self, msg: Any) -> None:
        try:
            payload = json.loads(str(msg.data or "{}"))
        except json.JSONDecodeError:
            return
        if isinstance(payload, dict):
            self.store.update(payload)


class PerceptionHealthMonitor(PerceptionInventoryMonitor):
    def __init__(
        self,
        store: PerceptionHealthStore,
        *,
        topic: str = PERCEPTION_HEALTH_TOPIC,
    ) -> None:
        super().__init__(
            store,  # type: ignore[arg-type]
            topic=topic,
            node_name="voice_gateway_perception_health_monitor",
        )

    def _handle_msg(self, msg: Any) -> None:
        try:
            payload = json.loads(str(msg.data or "{}"))
        except json.JSONDecodeError:
            return
        if isinstance(payload, dict):
            self.store.update(payload)

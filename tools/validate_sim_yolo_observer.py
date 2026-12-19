#!/usr/bin/env python3
"""Validate the non-actuating YOLO observer used in Gazebo simulation.

The tool has two bounded, read-only modes:

* Offline: validate a previously captured JSON snapshot.
* ROS: subscribe to the rendered orbital image and the isolated YOLO outputs,
  write a reproducible snapshot, then validate it.

It never publishes ROS messages and never calls robot, navigation, task, or
actuation services. A successful report proves only that the observer consumed
rendered 2D images and produced fresh diagnostic outputs. Simulation catalog
geometry remains authoritative; YOLO bounding boxes never become 3D goals.

Examples:

  .venv/bin/python tools/validate_sim_yolo_observer.py \
    --snapshot var/evidence/yolo-sim-snapshot.json \
    --annotated required --require-detections \
    --output var/evidence/yolo-sim-validation.json

  source /opt/ros/humble/setup.bash
  source ros2_ws/install/setup.bash
  /usr/bin/python3 tools/validate_sim_yolo_observer.py \
    --ros --timeout-seconds 15 --annotated required --require-detections \
    --snapshot-output var/evidence/yolo-sim-snapshot.json \
    --output var/evidence/yolo-sim-validation.json

Exit status is 0 on success, 1 when evidence fails closed, and 2 for invalid
arguments, unreadable files, or unavailable ROS dependencies.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONTRACT = ROOT / "config/perception/yolo26_sim_observer_contract.json"
SNAPSHOT_SCHEMA = "tfg.simulation.yolo-observer-snapshot.v1"
REPORT_SCHEMA = "tfg.simulation.yolo-observer-validation.v1"
HEALTH_SCHEMA = "tfg.perception.health.v1"
INVENTORY_SCHEMA = "tfg.perception.inventory.v1"
EXPECTED_CONTRACT_SCHEMA = "tfg.simulation.yolo-observer-contract.v1"
EXPECTED_GEOMETRY_SOURCE = "simulated_orbital_camera_ground_truth"
EXPECTED_IDENTITY = "yolo_inference"
EXPECTED_MODE = "real_gazebo_frames_2d_diagnostic"
FORBIDDEN_SPATIAL_FIELDS = frozenset(
    {
        "x_m",
        "y_m",
        "z_m",
        "distance_m",
        "bearing_deg",
        "approach_goal",
    }
)


class ValidationInputError(ValueError):
    """Raised when evidence cannot be parsed safely."""


@dataclass(frozen=True)
class ValidationPolicy:
    max_age_seconds: float = 3.0
    annotated: str = "optional"
    require_detections: bool = False

    def __post_init__(self) -> None:
        if not math.isfinite(self.max_age_seconds) or self.max_age_seconds <= 0.0:
            raise ValidationInputError("max_age_seconds must be finite and positive")
        if self.annotated not in {"optional", "required"}:
            raise ValidationInputError("annotated must be optional or required")


class _Checks:
    def __init__(self) -> None:
        self.checks: dict[str, bool] = {}
        self.failures: list[dict[str, str]] = []

    def require(self, name: str, condition: bool, message: str) -> bool:
        passed = bool(condition)
        self.checks[name] = passed
        if not passed:
            self.failures.append({"code": name, "message": message})
        return passed


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None = None) -> str:
    return (value or _utc_now()).astimezone(timezone.utc).isoformat()


def _parse_aware_iso(value: object, *, name: str) -> datetime:
    text = str(value or "").strip()
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValidationInputError(f"{name} must be ISO-8601") from exc
    if parsed.tzinfo is None:
        raise ValidationInputError(f"{name} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _mapping(value: object, *, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValidationInputError(f"{name} must be an object")
    return value


def _load_json(path: Path, *, name: str) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationInputError(f"{name} is not readable JSON: {path}") from exc
    if not isinstance(payload, dict):
        raise ValidationInputError(f"{name} must contain a JSON object")
    return payload


def _canonical_sha256(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _is_sha256(value: object) -> bool:
    text = str(value or "")
    return len(text) == 64 and all(char in "0123456789abcdef" for char in text)


def _finite_number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _sample(
    topics: Mapping[str, Any],
    name: str,
    checks: _Checks,
    *,
    required: bool = True,
) -> Mapping[str, Any] | None:
    value = topics.get(name)
    present = isinstance(value, Mapping)
    if required:
        checks.require(
            f"{name}_sample_present",
            present,
            f"snapshot is missing the {name} sample",
        )
    if not present:
        return None
    return value


def _check_fresh_timestamp(
    checks: _Checks,
    *,
    name: str,
    value: object,
    reference: datetime,
    max_age_seconds: float,
) -> None:
    try:
        observed = _parse_aware_iso(value, name=name)
    except ValidationInputError as exc:
        checks.require(f"{name}_valid", False, str(exc))
        return
    age = (reference - observed).total_seconds()
    checks.require(
        f"{name}_not_from_future",
        age >= -0.25,
        f"{name} is in the future relative to snapshot capture",
    )
    checks.require(
        f"{name}_fresh",
        age <= max_age_seconds,
        f"{name} is stale ({age:.3f}s > {max_age_seconds:.3f}s)",
    )


def _check_image_sample(
    checks: _Checks,
    *,
    name: str,
    sample: Mapping[str, Any],
    expected_topic: str,
    expected_frame: str | None,
    reference: datetime,
    max_age_seconds: float,
) -> None:
    checks.require(
        f"{name}_topic",
        sample.get("topic") == expected_topic,
        f"{name} topic does not match the observer contract",
    )
    _check_fresh_timestamp(
        checks,
        name=f"{name}_received_at",
        value=sample.get("received_at"),
        reference=reference,
        max_age_seconds=max_age_seconds,
    )
    stamp_ns = sample.get("header_stamp_ns")
    checks.require(
        f"{name}_sensor_stamp",
        isinstance(stamp_ns, int) and not isinstance(stamp_ns, bool) and stamp_ns > 0,
        f"{name} has no valid sensor timestamp",
    )
    checks.require(
        f"{name}_frame",
        not expected_frame or sample.get("frame_id") == expected_frame,
        f"{name} frame_id does not match the observer contract",
    )
    width = sample.get("width")
    height = sample.get("height")
    checks.require(
        f"{name}_dimensions",
        isinstance(width, int)
        and not isinstance(width, bool)
        and width > 0
        and isinstance(height, int)
        and not isinstance(height, bool)
        and height > 0,
        f"{name} dimensions are invalid",
    )
    checks.require(
        f"{name}_payload",
        isinstance(sample.get("data_size"), int)
        and sample.get("data_size", 0) > 0
        and _is_sha256(sample.get("data_sha256")),
        f"{name} has no reproducible payload size/hash",
    )


def _check_contract(contract: Mapping[str, Any], checks: _Checks) -> None:
    camera = contract.get("camera")
    outputs = contract.get("outputs")
    authority = contract.get("authority")
    reconciliation = contract.get("reconciliation")
    fallback = contract.get("fallback")
    checks.require(
        "contract_schema",
        contract.get("schema") == EXPECTED_CONTRACT_SCHEMA,
        "unsupported simulation observer contract schema",
    )
    checks.require(
        "observer_identity",
        contract.get("identity") == EXPECTED_IDENTITY,
        "contract identity is not the isolated YOLO observer",
    )
    checks.require(
        "observer_mode",
        contract.get("mode") == EXPECTED_MODE,
        "observer is not declared as rendered-frame 2D diagnostics",
    )
    checks.require(
        "camera_contract", isinstance(camera, Mapping), "camera contract missing"
    )
    checks.require(
        "output_contract", isinstance(outputs, Mapping), "output contract missing"
    )
    checks.require(
        "authority_contract",
        isinstance(authority, Mapping),
        "authority contract missing",
    )
    checks.require(
        "reconciliation_contract",
        isinstance(reconciliation, Mapping),
        "reconciliation contract missing",
    )
    checks.require(
        "fallback_contract", isinstance(fallback, Mapping), "fallback contract missing"
    )
    if isinstance(authority, Mapping):
        checks.require(
            "observer_movement_authority_none",
            authority.get("movement_authorization") == "none",
            "YOLO observer claims movement authority",
        )
        checks.require(
            "catalog_geometry_authoritative",
            authority.get("geometry") == EXPECTED_GEOMETRY_SOURCE
            and authority.get("object_ids") == EXPECTED_GEOMETRY_SOURCE,
            "geometry/object identity must remain simulation ground truth",
        )
    if isinstance(reconciliation, Mapping):
        forbidden = reconciliation.get("forbidden_fields")
        checks.require(
            "spatial_fields_forbidden",
            isinstance(forbidden, list)
            and FORBIDDEN_SPATIAL_FIELDS.issubset(set(forbidden)),
            "contract does not forbid every spatial field from YOLO reconciliation",
        )
        checks.require(
            "reconciliation_observation_only",
            reconciliation.get("strategy") == "class_color_observability_only",
            "reconciliation strategy is not observation-only",
        )
    if isinstance(fallback, Mapping):
        checks.require(
            "catalog_fallback_declared",
            fallback.get("label") == "catalog_geometry_fallback"
            and fallback.get("source") == EXPECTED_GEOMETRY_SOURCE,
            "catalog geometry fallback is not explicit",
        )


def _check_model_identity(health: Mapping[str, Any], checks: _Checks) -> None:
    identity = health.get("model_identity")
    present = checks.require(
        "model_identity_present",
        isinstance(identity, Mapping),
        "health is missing model_identity",
    )
    if not present or not isinstance(identity, Mapping):
        return
    profile = str(identity.get("model_profile") or "").strip()
    filename = str(identity.get("weights_filename") or "").strip()
    device = str(identity.get("device") or "").strip()
    image_size = identity.get("image_size")
    checks.require(
        "model_profile_present",
        bool(profile),
        "model_identity.model_profile is empty",
    )
    checks.require(
        "weights_filename_present",
        bool(filename) and Path(filename).name == filename,
        "model identity must expose a filename, not a missing or absolute path",
    )
    checks.require(
        "weights_sha256_present",
        _is_sha256(identity.get("weights_sha256")),
        "model identity has no valid lowercase SHA-256",
    )
    checks.require("model_device_present", bool(device), "model device is missing")
    checks.require(
        "model_image_size_valid",
        isinstance(image_size, int)
        and not isinstance(image_size, bool)
        and 320 <= image_size <= 2048
        and image_size % 32 == 0,
        "model image size must be a valid multiple of 32",
    )
    checks.require(
        "health_backend_matches_model",
        health.get("backend") == profile,
        "health backend does not match model identity",
    )


def _check_health(
    sample: Mapping[str, Any],
    checks: _Checks,
    *,
    expected_topic: str,
    annotated_topic: str,
    reference: datetime,
    policy: ValidationPolicy,
    annotated_present: bool,
) -> None:
    checks.require(
        "health_topic",
        sample.get("topic") == expected_topic,
        "health topic does not match the isolated observer contract",
    )
    _check_fresh_timestamp(
        checks,
        name="health_received_at",
        value=sample.get("received_at"),
        reference=reference,
        max_age_seconds=policy.max_age_seconds,
    )
    health = sample.get("payload")
    valid_payload = checks.require(
        "health_payload_object",
        isinstance(health, Mapping),
        "health payload is not an object",
    )
    if not valid_payload or not isinstance(health, Mapping):
        return
    checks.require(
        "health_schema",
        health.get("schema") == HEALTH_SCHEMA,
        "health schema is unsupported",
    )
    _check_fresh_timestamp(
        checks,
        name="health_updated_at",
        value=health.get("updated_at"),
        reference=reference,
        max_age_seconds=policy.max_age_seconds,
    )
    checks.require(
        "simulation_profile",
        health.get("profile") == "SIMULATION",
        "health does not identify the simulation observer profile",
    )
    checks.require(
        "health_motion_authority_none",
        health.get("motion_target_ready") is False,
        "health claims a motion-ready target",
    )
    signals = health.get("signals")
    valid_signals = checks.require(
        "health_signals_present",
        isinstance(signals, Mapping),
        "health signals are missing",
    )
    if valid_signals and isinstance(signals, Mapping):
        frame_age = _finite_number(signals.get("last_frame_age_s"))
        fps = _finite_number(signals.get("fps"))
        checks.require(
            "model_loaded",
            signals.get("model_loaded") is True,
            "model is not loaded",
        )
        checks.require(
            "detector_alive",
            signals.get("detector_alive") is True,
            "detector is not alive",
        )
        checks.require(
            "health_frame_fresh",
            frame_age is not None and 0.0 <= frame_age <= policy.max_age_seconds,
            "health reports a missing or stale rendered frame",
        )
        checks.require(
            "inference_rate_positive",
            fps is not None and fps > 0.0,
            "health does not prove repeated inference",
        )
        checks.require(
            "no_spatial_readiness",
            signals.get("calibration_valid") is False
            and signals.get("depth_valid") is False,
            "simulation YOLO observer claims spatial calibration or depth",
        )
    _check_model_identity(health, checks)
    visualization = health.get("visualization")
    visualization_ok = checks.require(
        "visualization_health_present",
        isinstance(visualization, Mapping),
        "health has no visualization declaration",
    )
    if visualization_ok and isinstance(visualization, Mapping):
        checks.require(
            "annotated_topic_declared",
            visualization.get("annotated_topic") == annotated_topic,
            "health annotated topic does not match the contract",
        )
        checks.require(
            "annotated_pipeline_no_error",
            visualization.get("last_error") in {None, ""},
            "health reports an annotated-image error",
        )
        if policy.annotated == "required":
            checks.require(
                "annotated_pipeline_enabled",
                visualization.get("annotated_enabled") is True,
                "annotated stream is required but disabled",
            )
    checks.require(
        "annotated_presence_policy",
        policy.annotated == "optional" or annotated_present,
        "annotated stream is required but no sample was captured",
    )
    spatial = health.get("spatial_sources")
    if isinstance(spatial, Mapping):
        depth = spatial.get("depth")
        lidar = spatial.get("lidar")
        checks.require(
            "depth_spatial_authority_absent",
            isinstance(depth, Mapping)
            and depth.get("fresh") is False
            and depth.get("external_calibration_valid") is False,
            "observer claims fresh/calibrated depth geometry",
        )
        checks.require(
            "lidar_spatial_authority_absent",
            isinstance(lidar, Mapping)
            and lidar.get("enabled") is False
            and lidar.get("calibration_validated") is False
            and lidar.get("fresh") is False,
            "observer claims LiDAR geometry",
        )


def _check_detection(
    item: Mapping[str, Any],
    checks: _Checks,
    *,
    index: int,
) -> None:
    prefix = f"detection_{index}"
    leaked = sorted(FORBIDDEN_SPATIAL_FIELDS.intersection(item))
    checks.require(
        f"{prefix}_no_spatial_fields",
        not leaked,
        f"detection {index} leaks spatial fields: {', '.join(leaked)}",
    )
    checks.require(
        f"{prefix}_observation_only",
        item.get("localized") is False
        and item.get("validated") is False
        and item.get("motion_target_ready") is False,
        f"detection {index} claims localization, validation, or motion readiness",
    )
    checks.require(
        f"{prefix}_source_2d",
        str(item.get("source") or "").startswith("yolo")
        or str(item.get("source") or "").endswith("perception_2d"),
        f"detection {index} is not identified as YOLO/perception 2D",
    )
    spatial = item.get("spatial_validation")
    checks.require(
        f"{prefix}_spatial_validation_closed",
        isinstance(spatial, Mapping)
        and spatial.get("modality") == "none"
        and spatial.get("status") == "not_localized"
        and spatial.get("motion_target_ready") is False,
        f"detection {index} spatial validation is not fail-closed",
    )
    bbox = item.get("bbox")
    checks.require(
        f"{prefix}_bbox_present",
        isinstance(bbox, Mapping),
        f"detection {index} has no 2D bounding box",
    )


def _check_inventory(
    sample: Mapping[str, Any],
    checks: _Checks,
    *,
    expected_topic: str,
    reference: datetime,
    policy: ValidationPolicy,
) -> int:
    checks.require(
        "inventory_topic",
        sample.get("topic") == expected_topic,
        "inventory topic does not match the isolated observer contract",
    )
    _check_fresh_timestamp(
        checks,
        name="inventory_received_at",
        value=sample.get("received_at"),
        reference=reference,
        max_age_seconds=policy.max_age_seconds,
    )
    inventory = sample.get("payload")
    valid_payload = checks.require(
        "inventory_payload_object",
        isinstance(inventory, Mapping),
        "inventory payload is not an object",
    )
    if not valid_payload or not isinstance(inventory, Mapping):
        return 0
    checks.require(
        "inventory_schema",
        inventory.get("schema") == INVENTORY_SCHEMA,
        "inventory schema is unsupported",
    )
    _check_fresh_timestamp(
        checks,
        name="inventory_updated_at",
        value=inventory.get("updated_at"),
        reference=reference,
        max_age_seconds=policy.max_age_seconds,
    )
    checks.require(
        "inventory_mode_2d",
        inventory.get("mode") == "detecting_2d",
        "YOLO inventory is not explicitly 2D",
    )
    checks.require(
        "inventory_source_yolo",
        str(inventory.get("source") or "").startswith("yolo"),
        "inventory source is not YOLO",
    )
    checks.require(
        "inventory_available",
        inventory.get("available") is True,
        "inventory is unavailable",
    )
    detections = inventory.get("detections")
    valid_detections = checks.require(
        "detections_list",
        isinstance(detections, list),
        "inventory detections is not a list",
    )
    if not valid_detections or not isinstance(detections, list):
        return 0
    checks.require(
        "detection_count_consistent",
        inventory.get("detection_count") == len(detections),
        "inventory detection_count does not match detections",
    )
    checks.require(
        "detections_presence_policy",
        not policy.require_detections or bool(detections),
        "at least one real detection was required",
    )
    for index, item in enumerate(detections):
        if not isinstance(item, Mapping):
            checks.require(
                f"detection_{index}_object",
                False,
                f"detection {index} is not an object",
            )
            continue
        _check_detection(item, checks, index=index)
    summary = inventory.get("summary")
    checks.require(
        "inventory_summary_closed",
        isinstance(summary, Mapping)
        and summary.get("localized_count") == 0
        and summary.get("validated_count") == 0
        and summary.get("motion_ready_count") == 0,
        "inventory summary claims spatial or movement-ready detections",
    )
    return len(detections)


def validate_snapshot(
    snapshot: Mapping[str, Any],
    contract: Mapping[str, Any],
    *,
    policy: ValidationPolicy,
    contract_path: str | None = None,
) -> dict[str, Any]:
    """Return a deterministic validation report for one captured snapshot."""

    checks = _Checks()
    checks.require(
        "snapshot_schema",
        snapshot.get("schema") == SNAPSHOT_SCHEMA,
        "unsupported snapshot schema",
    )
    try:
        reference = _parse_aware_iso(snapshot.get("captured_at"), name="captured_at")
    except ValidationInputError as exc:
        checks.require("captured_at_valid", False, str(exc))
        reference = _utc_now()
    _check_contract(contract, checks)
    contract_hash = _canonical_sha256(contract)
    checks.require(
        "contract_hash_bound",
        snapshot.get("contract_sha256") == contract_hash,
        "snapshot is not bound to the supplied observer contract",
    )
    topics_raw = snapshot.get("topics")
    topics_valid = checks.require(
        "topics_object",
        isinstance(topics_raw, Mapping),
        "snapshot topics must be an object",
    )
    topics: Mapping[str, Any] = topics_raw if isinstance(topics_raw, Mapping) else {}
    camera = contract.get("camera")
    outputs = contract.get("outputs")
    camera_map = camera if isinstance(camera, Mapping) else {}
    output_map = outputs if isinstance(outputs, Mapping) else {}

    input_image = _sample(topics, "input_image", checks)
    health = _sample(topics, "health", checks)
    inventory = _sample(topics, "inventory", checks)
    annotated = _sample(
        topics,
        "annotated_image",
        checks,
        required=policy.annotated == "required",
    )
    if input_image is not None:
        _check_image_sample(
            checks,
            name="input_image",
            sample=input_image,
            expected_topic=str(camera_map.get("image_topic") or ""),
            expected_frame=str(camera_map.get("frame_id") or "") or None,
            reference=reference,
            max_age_seconds=policy.max_age_seconds,
        )
    if annotated is not None:
        _check_image_sample(
            checks,
            name="annotated_image",
            sample=annotated,
            expected_topic=str(output_map.get("annotated_image_topic") or ""),
            expected_frame=str(camera_map.get("frame_id") or "") or None,
            reference=reference,
            max_age_seconds=policy.max_age_seconds,
        )
        if input_image is not None:
            checks.require(
                "annotated_correlates_to_orbital_frame",
                annotated.get("header_stamp_ns") == input_image.get("header_stamp_ns")
                and annotated.get("frame_id") == input_image.get("frame_id")
                and annotated.get("width") == input_image.get("width")
                and annotated.get("height") == input_image.get("height"),
                "annotated image is not correlated to the captured orbital frame",
            )
    detection_count = 0
    if health is not None:
        _check_health(
            health,
            checks,
            expected_topic=str(output_map.get("health_topic") or ""),
            annotated_topic=str(output_map.get("annotated_image_topic") or ""),
            reference=reference,
            policy=policy,
            annotated_present=annotated is not None,
        )
    if inventory is not None:
        detection_count = _check_inventory(
            inventory,
            checks,
            expected_topic=str(output_map.get("inventory_topic") or ""),
            reference=reference,
            policy=policy,
        )
    if not topics_valid:
        detection_count = 0

    health_payload = (
        health.get("payload")
        if isinstance(health, Mapping) and isinstance(health.get("payload"), Mapping)
        else {}
    )
    identity = (
        health_payload.get("model_identity")
        if isinstance(health_payload, Mapping)
        and isinstance(health_payload.get("model_identity"), Mapping)
        else {}
    )
    return {
        "schema": REPORT_SCHEMA,
        "validated_at": _iso(),
        "snapshot_captured_at": snapshot.get("captured_at"),
        "ok": not checks.failures,
        "mode": "non_actuating_simulation_observer",
        "policy": {
            "max_age_seconds": policy.max_age_seconds,
            "annotated": policy.annotated,
            "require_detections": policy.require_detections,
        },
        "contract": {
            "path": contract_path,
            "schema": contract.get("schema"),
            "sha256": contract_hash,
        },
        "camera": {
            "topic": camera_map.get("image_topic"),
            "frame_id": camera_map.get("frame_id"),
            "rendered_gazebo_frames_observed": bool(
                checks.checks.get("input_image_topic")
                and checks.checks.get("input_image_sensor_stamp")
                and (
                    policy.annotated == "optional"
                    or checks.checks.get("annotated_correlates_to_orbital_frame")
                )
            ),
        },
        "model_identity": dict(identity) if isinstance(identity, Mapping) else {},
        "outputs": {
            "inventory_topic": output_map.get("inventory_topic"),
            "health_topic": output_map.get("health_topic"),
            "annotated_image_topic": output_map.get("annotated_image_topic"),
            "detection_count": detection_count,
            "annotated_captured": annotated is not None,
        },
        "authority": {
            "observer": "observation_only_2d",
            "observer_movement_authority": "none",
            "geometry_authoritative_source": EXPECTED_GEOMETRY_SOURCE,
            "catalog_geometry_authoritative": bool(
                checks.checks.get("catalog_geometry_authoritative")
                and checks.checks.get("catalog_fallback_declared")
            ),
            "bbox_to_3d_inference": False,
        },
        "checks": checks.checks,
        "failures": checks.failures,
    }


def _image_summary(msg: Any, *, topic: str, received_at: str) -> dict[str, Any]:
    stamp = msg.header.stamp
    stamp_ns = int(stamp.sec) * 1_000_000_000 + int(stamp.nanosec)
    data = bytes(msg.data)
    return {
        "topic": topic,
        "received_at": received_at,
        "header_stamp_ns": stamp_ns,
        "frame_id": str(msg.header.frame_id),
        "width": int(msg.width),
        "height": int(msg.height),
        "encoding": str(msg.encoding),
        "step": int(msg.step),
        "data_size": len(data),
        "data_sha256": hashlib.sha256(data).hexdigest(),
    }


def _json_string_summary(
    msg: Any,
    *,
    topic: str,
    received_at: str,
) -> dict[str, Any]:
    try:
        payload = json.loads(str(msg.data))
    except json.JSONDecodeError as exc:
        raise ValidationInputError(f"{topic} did not publish JSON") from exc
    if not isinstance(payload, dict):
        raise ValidationInputError(f"{topic} payload must be an object")
    return {"topic": topic, "received_at": received_at, "payload": payload}


def collect_ros_snapshot(
    contract: Mapping[str, Any],
    *,
    policy: ValidationPolicy,
    timeout_seconds: float,
) -> dict[str, Any]:
    """Capture bounded read-only ROS evidence. This function never publishes."""

    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0.0:
        raise ValidationInputError("timeout_seconds must be finite and positive")
    try:
        import rclpy
        from rclpy.node import Node
        from rclpy.qos import (
            DurabilityPolicy,
            HistoryPolicy,
            QoSProfile,
            ReliabilityPolicy,
            qos_profile_sensor_data,
        )
        from sensor_msgs.msg import Image
        from std_msgs.msg import String
    except ImportError as exc:
        raise ValidationInputError(
            "ROS mode requires sourced ROS 2, rclpy, sensor_msgs, and std_msgs"
        ) from exc

    camera = _mapping(contract.get("camera"), name="contract.camera")
    outputs = _mapping(contract.get("outputs"), name="contract.outputs")
    image_topic = str(camera.get("image_topic") or "")
    inventory_topic = str(outputs.get("inventory_topic") or "")
    health_topic = str(outputs.get("health_topic") or "")
    annotated_topic = str(outputs.get("annotated_image_topic") or "")
    if not all((image_topic, inventory_topic, health_topic, annotated_topic)):
        raise ValidationInputError("contract topics must not be empty")

    class CaptureNode(Node):
        def __init__(self) -> None:
            super().__init__(
                f"validate_sim_yolo_observer_{os.getpid()}",
                enable_rosout=False,
                start_parameter_services=False,
            )
            self.images: list[dict[str, Any]] = []
            self.annotated: list[dict[str, Any]] = []
            self.health: dict[str, Any] | None = None
            self.inventory: dict[str, Any] | None = None
            string_qos = QoSProfile(
                history=HistoryPolicy.KEEP_LAST,
                depth=10,
                reliability=ReliabilityPolicy.RELIABLE,
                durability=DurabilityPolicy.TRANSIENT_LOCAL,
            )
            self.create_subscription(
                Image,
                image_topic,
                lambda msg: self._on_image(msg, annotated=False),
                qos_profile_sensor_data,
            )
            self.create_subscription(
                Image,
                annotated_topic,
                lambda msg: self._on_image(msg, annotated=True),
                qos_profile_sensor_data,
            )
            self.create_subscription(
                String,
                health_topic,
                lambda msg: self._on_string(msg, health=True),
                string_qos,
            )
            self.create_subscription(
                String,
                inventory_topic,
                lambda msg: self._on_string(msg, health=False),
                string_qos,
            )

        def _on_image(self, msg: Any, *, annotated: bool) -> None:
            destination = self.annotated if annotated else self.images
            topic = annotated_topic if annotated else image_topic
            destination.append(_image_summary(msg, topic=topic, received_at=_iso()))
            del destination[:-32]

        def _on_string(self, msg: Any, *, health: bool) -> None:
            topic = health_topic if health else inventory_topic
            summary = _json_string_summary(msg, topic=topic, received_at=_iso())
            if health:
                self.health = summary
            else:
                self.inventory = summary

        def has_candidate(self) -> bool:
            if not self.images or self.health is None or self.inventory is None:
                return False
            if policy.require_detections:
                payload = self.inventory.get("payload")
                if not isinstance(payload, Mapping) or not payload.get("detections"):
                    return False
            if policy.annotated == "required":
                input_stamps = {item["header_stamp_ns"] for item in self.images}
                return any(
                    item["header_stamp_ns"] in input_stamps for item in self.annotated
                )
            return True

    already_initialized = rclpy.ok()
    if not already_initialized:
        rclpy.init(args=None)
    node = CaptureNode()
    started_at = _iso()
    deadline = time.monotonic() + timeout_seconds
    candidate_since: float | None = None
    try:
        while time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.1)
            if node.has_candidate():
                candidate_since = candidate_since or time.monotonic()
                if time.monotonic() - candidate_since >= 0.5:
                    break
            else:
                candidate_since = None
        matched_input: dict[str, Any] | None = None
        matched_annotated: dict[str, Any] | None = None
        if node.annotated:
            inputs_by_stamp = {item["header_stamp_ns"]: item for item in node.images}
            for item in reversed(node.annotated):
                candidate = inputs_by_stamp.get(item["header_stamp_ns"])
                if candidate is not None:
                    matched_input = candidate
                    matched_annotated = item
                    break
        if matched_input is None and node.images:
            matched_input = node.images[-1]
        topics: dict[str, Any] = {}
        if matched_input is not None:
            topics["input_image"] = matched_input
        if node.health is not None:
            topics["health"] = node.health
        if node.inventory is not None:
            topics["inventory"] = node.inventory
        if matched_annotated is not None:
            topics["annotated_image"] = matched_annotated
        return {
            "schema": SNAPSHOT_SCHEMA,
            "capture_started_at": started_at,
            "captured_at": _iso(),
            "capture_timeout_seconds": timeout_seconds,
            "capture_mode": "ros_subscriptions_read_only",
            "contract_sha256": _canonical_sha256(contract),
            "topics": topics,
        }
    finally:
        node.destroy_node()
        if not already_initialized and rclpy.ok():
            rclpy.shutdown()


def _atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
    path = path.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f"{path.suffix}.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Validate fresh, non-actuating YOLO evidence from the rendered "
            "Gazebo orbital camera."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--snapshot", type=Path, help="existing snapshot JSON")
    mode.add_argument(
        "--ros",
        action="store_true",
        help="capture bounded read-only evidence from ROS topics",
    )
    parser.add_argument(
        "--contract",
        type=Path,
        default=DEFAULT_CONTRACT,
        help=f"observer contract (default: {DEFAULT_CONTRACT})",
    )
    parser.add_argument(
        "--annotated",
        choices=("optional", "required"),
        default="optional",
        help="whether a fresh annotated image is mandatory",
    )
    parser.add_argument(
        "--require-detections",
        action="store_true",
        help="fail if the isolated 2D inventory is empty",
    )
    parser.add_argument(
        "--max-age-seconds",
        type=float,
        default=3.0,
        help="maximum sample/payload age relative to snapshot capture",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=15.0,
        help="bounded ROS capture timeout",
    )
    parser.add_argument(
        "--snapshot-output",
        type=Path,
        help="required destination for the snapshot produced by --ros",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="optional validation report destination; stdout is always concise",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.ros and args.snapshot_output is None:
        parser.error("--ros requires --snapshot-output for reproducible evidence")
    try:
        policy = ValidationPolicy(
            max_age_seconds=args.max_age_seconds,
            annotated=args.annotated,
            require_detections=args.require_detections,
        )
        contract_path = args.contract.expanduser().resolve()
        contract = _load_json(contract_path, name="contract")
        if args.ros:
            snapshot = collect_ros_snapshot(
                contract,
                policy=policy,
                timeout_seconds=args.timeout_seconds,
            )
            _atomic_json(args.snapshot_output, snapshot)
        else:
            snapshot = _load_json(args.snapshot.expanduser().resolve(), name="snapshot")
        report = validate_snapshot(
            snapshot,
            contract,
            policy=policy,
            contract_path=str(contract_path),
        )
        if args.output is not None:
            _atomic_json(args.output, report)
    except ValidationInputError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2
    if report["ok"]:
        print(
            "[PASS] YOLO sim observer: rendered orbital RGB -> fresh 2D "
            "health/inventory"
            + ("/annotated" if report["outputs"]["annotated_captured"] else "")
            + "; movement authority=none; catalog geometry authoritative."
        )
        return 0
    print("[FAIL] YOLO sim observer evidence rejected:", file=sys.stderr)
    for failure in report["failures"]:
        print(f"  - {failure['code']}: {failure['message']}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

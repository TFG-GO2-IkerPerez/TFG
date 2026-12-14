#!/usr/bin/env python3
"""Fail-closed read-only preflight for the first Go2 object mini-demo.

This tool never publishes ROS messages, starts a command bridge, initializes an
SDK transport, or changes host networking.  It records what is demonstrably
ready for three separate phases: observation, relative micro-movement, and
object-directed navigation.  Only the first phase can be assessed live here;
the latter two deliberately remain blocked until their independent physical
evidence and existing guarded launchers are approved.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "tfg.go2.micro-demo-preflight.v1"
ORBITAL_CALIBRATION_SCHEMA = "tfg.perception.orbital_camera_calibration.v1"
DEPLOYMENT_MANIFEST_SCHEMA = "tfg.yolo26.deployment-manifest.v1"
YOLOE_OBSERVATION_REPORT_SCHEMA = "tfg.perception.yoloe-lab-profile-report.v1"
YOLOE_REQUIRED_LAB_PROMPTS = ("green bottle", "orange ball", "blue ball")
CANONICAL_YOLO_CLASSES = (
    "person",
    "bottle",
    "cup",
    "backpack",
    "chair",
    "ball",
    "box",
    "button",
    "cone",
)
ARTIFACT_FORMAT_BY_SUFFIX = {".pt": "pytorch", ".onnx": "onnx", ".engine": "engine"}
DEFAULT_EVIDENCE_ROOT = REPO_ROOT / "var" / "go2_lab_safe" / "micro_demo"
DEFAULT_COLOR_TOPIC = "/tfg/orbital/color/image_raw"
DEFAULT_DEPTH_TOPIC = "/tfg/orbital/aligned_depth_to_color/image_raw"
DEFAULT_INFO_TOPIC = "/tfg/orbital/color/camera_info"
DEFAULT_FRONT_TOPIC = "/go2/front_camera/image_raw"
DEFAULT_YOLO_ANNOTATED_TOPIC = "/tfg/perception/diagnostic_annotated"
DEFAULT_YOLO_DETECTIONS_TOPIC = "/tfg/perception/diagnostic_detections"
DEFAULT_YOLO_HEALTH_TOPIC = "/tfg/perception/diagnostic_health"
STATIC_READINESS_PER_COMMAND_TIMEOUT_SECONDS = 3.0
STATIC_READINESS_AUDIT_TIMEOUT_SECONDS = 20.0
REQUIRED_ORBITAL_TOPICS = {
    "orbital_rgb": "RGB orbital",
    "orbital_aligned_depth": "profundidad orbital alineada",
    "orbital_camera_info": "CameraInfo orbital",
}
REQUIRED_YOLO_TOPICS = {
    "yolo_annotated": "imagen anotada YOLO",
    "yolo_detections": "detecciones diagnosticas YOLO",
    "yolo_health": "salud diagnostica YOLO",
}
TRUTHY = {"1", "true", "yes", "on"}
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def timestamp() -> str:
    return utc_now().strftime("%Y%m%dT%H%M%SZ")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def truthy(value: str | None) -> bool:
    return bool(value and value.strip().casefold() in TRUTHY)


def check(
    state: str, detail: str, *, evidence: str | None = None, **extra: Any
) -> dict[str, Any]:
    item: dict[str, Any] = {"state": state, "detail": detail}
    if evidence:
        item["evidence"] = evidence
    item.update(extra)
    return item


def failed_robot_graph(
    detail: str, *, evidence: str | None = None
) -> dict[str, dict[str, Any]]:
    """Return complete robot-domain checks without making claims about orbital DDS."""
    robot_graph = check("FAIL", detail, evidence=evidence)
    return {
        "robot_graph": robot_graph,
        # Compatibility alias for consumers of the v1 report.
        "ros_graph": check(
            "FAIL",
            f"alias compatible de robot_graph: {detail}",
            evidence=evidence,
            alias_of="robot_graph",
        ),
        "go2_front_auxiliary": check(
            "PENDING", "camara frontal auxiliar no evaluada en el dominio del robot"
        ),
        "tf_topics": check("PENDING", "TF del robot no evaluado"),
        "map_topic": check("PENDING", "mapa ROS del robot no evaluado"),
    }


def failed_orbital_perception(
    detail: str, *, evidence: str | None = None
) -> dict[str, dict[str, Any]]:
    """Return complete local-only perception checks without blaming robot DDS."""
    result = {
        "orbital_perception": check("FAIL", detail, evidence=evidence),
        "yolo_diagnostics": check(
            "FAIL",
            "YOLO diagnostico no evaluado porque fallo el grafo orbital local",
            evidence=evidence,
            movement_authority="none",
        ),
    }
    for key, label in REQUIRED_ORBITAL_TOPICS.items():
        result[key] = check(
            "FAIL",
            f"{label} no evaluado porque fallo el grafo orbital local",
        )
    for key, label in REQUIRED_YOLO_TOPICS.items():
        result[key] = check(
            "FAIL",
            f"{label} no evaluado porque fallo el grafo orbital local",
            movement_authority="none",
        )
    result["orbital_map_tf"] = check(
        "PENDING", "TF orbital-map no evaluado en el dominio orbital"
    )
    return result


def failed_live_observation(
    detail: str, *, evidence: str | None = None
) -> dict[str, dict[str, Any]]:
    """Compatibility helper returning both independent domains fail-closed."""
    return {
        **failed_robot_graph(detail, evidence=evidence),
        **failed_orbital_perception(detail, evidence=evidence),
    }


def parse_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def environment_value(environment: Mapping[str, str] | None, name: str) -> str:
    return (environment or os.environ).get(name, "").strip()


def required_mapping(value: object, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must be an object")
    return value


def require_exact_keys(value: Mapping[str, Any], expected: set[str], name: str) -> None:
    if set(value) != expected:
        missing = sorted(expected - set(value))
        extra = sorted(set(value) - expected)
        raise ValueError(f"{name} fields mismatch; missing={missing} extra={extra}")


def require_sha256(value: object, name: str) -> str:
    parsed = str(value or "").strip().lower()
    if not SHA256_RE.fullmatch(parsed):
        raise ValueError(f"{name} must be a lowercase SHA-256")
    return parsed


def require_finite(value: object, name: str, *, minimum: float | None = None) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be numeric")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be numeric") from exc
    if not math.isfinite(parsed) or (minimum is not None and parsed < minimum):
        raise ValueError(f"{name} is out of range")
    return parsed


def require_integer(value: object, name: str, *, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an integer in range")
    return value


def require_vector(value: object, name: str, size: int) -> tuple[float, ...]:
    if not isinstance(value, list) or len(value) != size:
        raise ValueError(f"{name} must contain exactly {size} values")
    return tuple(
        require_finite(item, f"{name}[{index}]") for index, item in enumerate(value)
    )


def validate_orbital_calibration(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the complete private D455 calibration contract without ROS."""

    require_exact_keys(
        payload,
        {"schema", "camera", "image", "map", "validation", "enabled"},
        "calibration",
    )
    if payload.get("schema") != ORBITAL_CALIBRATION_SCHEMA:
        raise ValueError("unsupported orbital calibration schema")
    if payload.get("enabled") is not True:
        raise ValueError("orbital calibration is not explicitly enabled")
    camera = required_mapping(payload.get("camera"), "camera")
    image = required_mapping(payload.get("image"), "image")
    map_config = required_mapping(payload.get("map"), "map")
    validation = required_mapping(payload.get("validation"), "validation")
    require_exact_keys(camera, {"alias", "frame_id"}, "camera")
    require_exact_keys(image, {"width", "height", "intrinsics_sha256"}, "image")
    require_exact_keys(map_config, {"frame_id", "revision", "map_T_camera"}, "map")
    require_exact_keys(
        validation,
        {
            "calibrated_at",
            "reprojection_rmse_px",
            "position_rmse_m",
            "valid_polygon_px",
            "depth_range_m",
        },
        "validation",
    )
    camera_alias = str(camera.get("alias") or "").strip()
    camera_frame = str(camera.get("frame_id") or "").strip()
    map_frame = str(map_config.get("frame_id") or "").strip()
    map_revision = str(map_config.get("revision") or "").strip()
    if not all((camera_alias, camera_frame, map_frame, map_revision)):
        raise ValueError("camera and map identifiers must not be empty")
    width = require_integer(image.get("width"), "image.width")
    height = require_integer(image.get("height"), "image.height")
    intrinsics_sha256 = require_sha256(
        image.get("intrinsics_sha256"), "image.intrinsics_sha256"
    )
    transform = required_mapping(map_config.get("map_T_camera"), "map.map_T_camera")
    require_exact_keys(
        transform, {"translation_m", "rotation_xyzw"}, "map.map_T_camera"
    )
    translation = require_vector(transform.get("translation_m"), "translation_m", 3)
    rotation = require_vector(transform.get("rotation_xyzw"), "rotation_xyzw", 4)
    if abs(math.sqrt(sum(value * value for value in rotation)) - 1.0) > 1e-3:
        raise ValueError("rotation_xyzw must be a unit quaternion")
    calibrated_at = parse_utc(str(validation.get("calibrated_at") or ""))
    if calibrated_at is None:
        raise ValueError("validation.calibrated_at must be a timezone-aware timestamp")
    reprojection_rmse_px = require_finite(
        validation.get("reprojection_rmse_px"),
        "validation.reprojection_rmse_px",
        minimum=0,
    )
    position_rmse_m = require_finite(
        validation.get("position_rmse_m"), "validation.position_rmse_m", minimum=0
    )
    polygon = validation.get("valid_polygon_px")
    if not isinstance(polygon, list) or len(polygon) < 3:
        raise ValueError("validation.valid_polygon_px requires at least three vertices")
    for index, point in enumerate(polygon):
        require_vector(point, f"valid_polygon_px[{index}]", 2)
    depth_range = required_mapping(
        validation.get("depth_range_m"), "validation.depth_range_m"
    )
    require_exact_keys(depth_range, {"min", "max"}, "validation.depth_range_m")
    min_depth_m = require_finite(depth_range.get("min"), "depth_range_m.min", minimum=0)
    max_depth_m = require_finite(depth_range.get("max"), "depth_range_m.max", minimum=0)
    if max_depth_m <= min_depth_m:
        raise ValueError("depth_range_m.max must exceed depth_range_m.min")
    return {
        "camera_alias": camera_alias,
        "camera_frame": camera_frame,
        "map_frame": map_frame,
        "map_revision": map_revision,
        "width": width,
        "height": height,
        "intrinsics_sha256": intrinsics_sha256,
        "translation_m": translation,
        "rotation_xyzw": rotation,
        "calibrated_at": calibrated_at,
        "reprojection_rmse_px": reprojection_rmse_px,
        "position_rmse_m": position_rmse_m,
        "min_depth_m": min_depth_m,
        "max_depth_m": max_depth_m,
    }


def validate_deployment_manifest(
    payload: Mapping[str, Any], weights: Path
) -> dict[str, Any]:
    """Verify the same accepted artifact binding required by the hardware runner."""

    if (
        payload.get("schema") != DEPLOYMENT_MANIFEST_SCHEMA
        or payload.get("accepted") is not True
    ):
        raise ValueError("deployment manifest is not accepted")
    if tuple(payload.get("classes") or ()) != CANONICAL_YOLO_CLASSES:
        raise ValueError("deployment manifest class order is not canonical")
    source = required_mapping(payload.get("source"), "deployment source")
    if source.get("hash_algorithm") != "sha256":
        raise ValueError("deployment source hash algorithm is invalid")
    for key in (
        "weights_sha256",
        "config_sha256",
        "dataset_yaml_sha256",
        "dataset_manifest_sha256",
        "dataset_sha256",
        "evaluation_report_sha256",
        "acceptance_report_sha256",
    ):
        require_sha256(source.get(key), f"deployment source.{key}")
    artifact_format = ARTIFACT_FORMAT_BY_SUFFIX.get(weights.suffix.lower())
    if artifact_format is None:
        raise ValueError(f"unsupported deployment artifact suffix: {weights.suffix}")
    artifacts = required_mapping(payload.get("artifacts"), "deployment artifacts")
    record = required_mapping(
        artifacts.get(artifact_format), f"deployment {artifact_format} artifact"
    )
    if (
        record.get("format") != artifact_format
        or record.get("filename") != weights.name
    ):
        raise ValueError("deployment artifact does not match configured weights")
    if require_sha256(record.get("sha256"), "deployment artifact sha256") != sha256(
        weights
    ):
        raise ValueError("deployment artifact hash does not match configured weights")
    if record.get("bytes") != weights.stat().st_size:
        raise ValueError("deployment artifact size does not match configured weights")
    pytorch = required_mapping(artifacts.get("pytorch"), "deployment pytorch artifact")
    if (
        pytorch.get("format") != "pytorch"
        or pytorch.get("filename") != "yolo26_lab.pt"
        or require_sha256(pytorch.get("sha256"), "deployment pytorch sha256")
        != source["weights_sha256"]
        or isinstance(pytorch.get("bytes"), bool)
        or not isinstance(pytorch.get("bytes"), int)
        or pytorch["bytes"] <= 0
    ):
        raise ValueError("accepted source weights are not bound to the deployment")
    bundled = weights.parent / str(pytorch["filename"])
    if (
        not bundled.is_file()
        or sha256(bundled) != source["weights_sha256"]
        or bundled.stat().st_size != pytorch["bytes"]
    ):
        raise ValueError("bundled accepted source weights are missing or stale")
    return {"format": artifact_format, "weights_sha256": sha256(weights)}


def validate_yoloe_observation_report(
    payload: Mapping[str, Any], weights: Path
) -> dict[str, Any]:
    """Verify a quality-accepted YOLOE observer without granting spatial authority."""

    if payload.get("schema") != YOLOE_OBSERVATION_REPORT_SCHEMA:
        raise ValueError("unsupported YOLOE observation report schema")
    for field in ("ok", "runtime_valid", "quality_accepted"):
        if payload.get(field) is not True:
            raise ValueError(f"YOLOE observation report {field} is not true")

    quality = required_mapping(payload.get("quality"), "YOLOE quality")
    if (
        quality.get("evaluated") is not True
        or quality.get("quality_accepted") is not True
    ):
        raise ValueError("YOLOE private quality evaluation is not accepted")
    if (
        quality.get("authority") != "observation_only"
        or quality.get("movement_authority") != "none"
    ):
        raise ValueError("YOLOE report exceeds observation-only authority")
    gates = required_mapping(quality.get("gates"), "YOLOE quality gates")
    if not gates or any(value is not True for value in gates.values()):
        raise ValueError("YOLOE quality report contains a failed or invalid gate")
    rejection_reasons = quality.get("rejection_reasons")
    if not isinstance(rejection_reasons, list) or rejection_reasons:
        raise ValueError("YOLOE quality report contains rejection reasons")

    prepared_model = required_mapping(
        payload.get("prepared_model"), "YOLOE prepared model"
    )
    if prepared_model.get("model_type") != "YOLOE":
        raise ValueError("prepared observation model is not YOLOE")
    labels = prepared_model.get("labels")
    if (
        not isinstance(labels, list)
        or not all(isinstance(label, str) for label in labels)
        or not set(YOLOE_REQUIRED_LAB_PROMPTS).issubset(labels)
    ):
        raise ValueError("YOLOE prepared model lacks required laboratory prompts")
    prepared_weights = required_mapping(
        prepared_model.get("weights"), "YOLOE prepared weights"
    )
    actual_weights_hash = sha256(weights)
    if (
        require_sha256(prepared_weights.get("sha256"), "YOLOE prepared weights sha256")
        != actual_weights_hash
        or prepared_weights.get("bytes") != weights.stat().st_size
    ):
        raise ValueError("YOLOE quality report is not bound to configured weights")

    clean_reload = required_mapping(
        payload.get("clean_process_reload"), "YOLOE clean-process reload"
    )
    clean_model = required_mapping(
        clean_reload.get("model"), "YOLOE clean-process model"
    )
    clean_weights = required_mapping(
        clean_model.get("weights"), "YOLOE clean-process weights"
    )
    if (
        clean_reload.get("schema") != YOLOE_OBSERVATION_REPORT_SCHEMA
        or clean_reload.get("ok") is not True
        or clean_reload.get("runtime_valid") is not True
        or clean_reload.get("clean_process") is not True
        or clean_model.get("model_type") != "YOLOE"
        or clean_model.get("labels") != labels
        or require_sha256(
            clean_weights.get("sha256"), "YOLOE clean-process weights sha256"
        )
        != actual_weights_hash
        or clean_weights.get("bytes") != weights.stat().st_size
    ):
        raise ValueError("YOLOE clean-process reload is missing or stale")

    image_audit = required_mapping(payload.get("image_audit"), "YOLOE image audit")
    audit_fps = require_finite(image_audit.get("fps"), "YOLOE audit fps", minimum=0)
    image_count = require_integer(
        image_audit.get("image_count"), "YOLOE audit image_count"
    )
    if audit_fps <= 0:
        raise ValueError("YOLOE audit FPS must be positive")
    return {
        "authority": "observation_only",
        "movement_authority": "none",
        "weights_sha256": actual_weights_hash,
        "model_type": "YOLOE",
        "required_prompts": list(YOLOE_REQUIRED_LAB_PROMPTS),
        "quality_gates": sorted(gates),
        "quality_images": image_count,
        "audit_fps": audit_fps,
    }


def run(
    command: list[str],
    *,
    timeout_seconds: float,
    environment: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=REPO_ROOT,
        env=environment,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
        timeout=timeout_seconds,
    )


def json_object(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def check_non_actuating_environment(
    environment: Mapping[str, str] | None = None
) -> dict[str, Any]:
    selected_environment = environment or os.environ
    unsafe: list[str] = []
    for name, value in selected_environment.items():
        if (
            name.startswith("TFG_GO2_REAL_")
            and name.endswith("_ENABLE")
            and truthy(value)
        ):
            unsafe.append(name)
    for name in ("TFG_GO2_ALLOW_SUPERVISED_PUBLISH", "TFG_GO2_BRIDGE_ARMED"):
        if truthy(selected_environment.get(name)):
            unsafe.append(name)
    transport = selected_environment.get("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    if transport != "audit_log":
        unsafe.append("TFG_GO2_COMMAND_TRANSPORT")
    if unsafe:
        return check(
            "FAIL", "entorno potencialmente actuante: " + ", ".join(sorted(unsafe))
        )
    return check("PASS", "publish supervisado deshabilitado y transporte audit_log")


def check_active_command_processes() -> dict[str, Any]:
    completed = subprocess.run(
        ["ps", "-eo", "user=,pid=,args="],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if completed.returncode != 0:
        return check("PENDING", "no se pudo auditar procesos del usuario")
    matches = [
        line.strip()
        for line in completed.stdout.splitlines()
        if "run_go2_command_bridge.sh" in line or "go2_bridge.command_bridge" in line
    ]
    if matches:
        return check(
            "FAIL", "bridge de comandos activo detectado: " + " | ".join(matches[:3])
        )
    return check(
        "PASS", "no hay bridge de comandos Go2 activo en la tabla de procesos visible"
    )


def check_contract_files() -> dict[str, dict[str, Any]]:
    contract = REPO_ROOT / "config" / "lab" / "go2_real_adapter_contract.json"
    stop_protocol = REPO_ROOT / "config" / "lab" / "go2_physical_stop_protocol.json"
    micro_area = REPO_ROOT / "config" / "lab" / "go2_lab_micro_area.yaml"
    camera_contract = REPO_ROOT / "config" / "lab" / "primary_camera_contract.yaml"
    result: dict[str, dict[str, str]] = {}
    for label, path in {
        "adapter_contract": contract,
        "physical_stop_protocol": stop_protocol,
        "micro_area": micro_area,
        "primary_camera_contract": camera_contract,
    }.items():
        result[label] = (
            check("PASS", "archivo versionado presente", evidence=str(path))
            if path.is_file()
            else check("FAIL", "archivo requerido ausente", evidence=str(path))
        )
    payload = json_object(stop_protocol)
    if payload is None or payload.get("activation_effect") not in {None, "none"}:
        result["physical_stop_protocol"] = check(
            "FAIL",
            "protocolo de parada no es una especificacion no actuante",
            evidence=str(stop_protocol),
        )
    return result


def check_stop_route(
    args: argparse.Namespace | None = None,
) -> dict[str, dict[str, Any]]:
    host_stop = REPO_ROOT / "scripts" / "tfg_emergency_stop.sh"
    checklist = REPO_ROOT / "scripts" / "prepare_go2_physical_stop_protocol.sh"
    route = (
        check("PASS", "ruta de abortado host y checklist presencial disponibles")
        if host_stop.is_file() and checklist.is_file()
        else check("FAIL", "falta script de parada o checklist presencial")
    )
    attestation = bool(args and args.attest_physical_stop and args.attest_vendor_stop)
    operator = args.attestation_operator if args else ""
    return {
        "route_documented": route,
        "physical_stop_verified": check(
            "ATTESTED" if attestation else "PENDING",
            (
                "atestacion presencial registrada; no es una prueba tecnica ni habilita movimiento"
                if attestation
                else "solo un supervisor presencial puede validar la parada vendor/fisica; este preflight no la inventa"
            ),
            operator=operator or None,
        ),
        "host_abort_scope": check(
            "PASS",
            "el abortado host no se considera parada fisica ni autoriza micro-movimiento",
        ),
    }


def check_disk(evidence_root: Path, minimum_gib: float) -> dict[str, Any]:
    usage = shutil.disk_usage(evidence_root)
    free_gib = usage.free / (1024**3)
    if free_gib < minimum_gib:
        return check(
            "FAIL", f"espacio libre {free_gib:.2f} GiB, minimo {minimum_gib:.2f} GiB"
        )
    return check(
        "PASS", f"espacio libre {free_gib:.2f} GiB", evidence=str(evidence_root)
    )


def check_calibration(environment: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Validate a fully bound orbital calibration, never an illustrative template."""

    validated = (
        environment_value(environment, "TFG_PRIMARY_CAMERA_CALIBRATION_VALIDATED")
        == "1"
    )
    raw_path = environment_value(environment, "TFG_PRIMARY_CAMERA_CALIBRATION_PATH")
    expected_hash = environment_value(
        environment, "TFG_PRIMARY_CAMERA_CALIBRATION_SHA256"
    )
    captured_at = parse_utc(
        environment_value(environment, "TFG_PRIMARY_CAMERA_CALIBRATION_CAPTURED_AT")
    )
    try:
        max_age = int(
            environment_value(
                environment, "TFG_PRIMARY_CAMERA_CALIBRATION_MAX_AGE_SECONDS"
            )
            or "86400"
        )
    except ValueError:
        return check("FAIL", "edad maxima de calibracion no es un entero")
    path = Path(raw_path).expanduser() if raw_path else None
    if not raw_path:
        return check("PENDING", "calibracion orbital privada validada incompleta")
    if (
        not validated
        or path is None
        or not path.is_file()
        or not expected_hash
        or captured_at is None
    ):
        return check(
            "FAIL",
            "calibracion orbital declarada sin bandera, archivo, hash o timestamp completos",
            evidence=str(path),
        )
    if not 1 <= max_age <= 30 * 24 * 60 * 60:
        return check(
            "FAIL",
            "edad maxima de calibracion fuera del limite permitido",
            evidence=str(path),
        )
    if not SHA256_RE.fullmatch(expected_hash):
        return check(
            "FAIL",
            "hash esperado de calibracion no es SHA-256 minusculo",
            evidence=str(path),
        )
    if sha256(path) != expected_hash:
        return check(
            "FAIL", "hash de calibracion orbital no coincide", evidence=str(path)
        )
    payload = json_object(path)
    if payload is None:
        return check(
            "FAIL", "manifiesto de calibracion no es JSON objeto", evidence=str(path)
        )
    try:
        calibration = validate_orbital_calibration(payload)
    except ValueError as exc:
        return check(
            "FAIL", f"esquema de calibracion invalido: {exc}", evidence=str(path)
        )
    manifest_captured_at = calibration["calibrated_at"]
    if abs((manifest_captured_at - captured_at).total_seconds()) > 1.0:
        return check(
            "FAIL",
            "timestamp de entorno no coincide con el manifiesto de calibracion",
            evidence=str(path),
        )
    age = max(0.0, (utc_now() - manifest_captured_at).total_seconds())
    if age > max_age:
        return check(
            "FAIL",
            f"calibracion orbital caducada: {age:.0f}s > {max_age}s",
            evidence=str(path),
        )
    serialized_calibration = dict(calibration)
    serialized_calibration["calibrated_at"] = manifest_captured_at.isoformat()
    return check(
        "PASS",
        f"calibracion orbital aceptada; antiguedad {age:.0f}s",
        evidence=str(path),
        calibration=serialized_calibration,
        calibration_sha256=expected_hash,
    )


def check_perception_artifacts(
    environment: Mapping[str, str] | None = None
) -> dict[str, dict[str, Any]]:
    raw_weights = environment_value(
        environment, "TFG_GO2_PERCEPTION_WEIGHTS"
    ) or environment_value(environment, "TFG_YOLO26_WEIGHTS")
    raw_manifest = environment_value(
        environment, "TFG_GO2_PERCEPTION_MANIFEST_PATH"
    ) or environment_value(environment, "TFG_YOLO26_DEPLOYMENT_MANIFEST")
    manifest_hash = environment_value(
        environment, "TFG_GO2_PERCEPTION_MANIFEST_SHA256"
    ) or environment_value(environment, "TFG_YOLO26_DEPLOYMENT_MANIFEST_SHA256")
    raw_observation_report = environment_value(
        environment, "TFG_GO2_PERCEPTION_OBSERVATION_REPORT"
    ) or environment_value(environment, "TFG_YOLOE_PROFILE_REPORT")
    observation_report_hash = environment_value(
        environment, "TFG_GO2_PERCEPTION_OBSERVATION_REPORT_SHA256"
    ) or environment_value(environment, "TFG_YOLOE_PROFILE_REPORT_SHA256")
    result: dict[str, dict[str, Any]] = {}
    if raw_weights:
        weights = Path(raw_weights).expanduser()
        result["weights"] = (
            check(
                "PASS", f"pesos locales SHA256={sha256(weights)}", evidence=str(weights)
            )
            if weights.is_file()
            else check(
                "FAIL", "pesos configurados no encontrados", evidence=str(weights)
            )
        )
    else:
        result["weights"] = check(
            "PENDING", "define TFG_GO2_PERCEPTION_WEIGHTS para identificar los pesos"
        )
    if raw_manifest:
        manifest = Path(raw_manifest).expanduser()
        payload = json_object(manifest)
        if not manifest.is_file():
            result["deployment_manifest"] = check(
                "FAIL",
                "manifiesto de despliegue configurado no encontrado",
                evidence=str(manifest),
            )
        elif not raw_weights or not Path(raw_weights).expanduser().is_file():
            result["deployment_manifest"] = check(
                "FAIL",
                "manifiesto de despliegue requiere pesos locales existentes para verificar su binding",
                evidence=str(manifest),
            )
        elif not SHA256_RE.fullmatch(manifest_hash):
            result["deployment_manifest"] = check(
                "FAIL",
                "manifiesto de despliegue requiere TFG_*_DEPLOYMENT_MANIFEST_SHA256",
                evidence=str(manifest),
            )
        elif sha256(manifest) != manifest_hash:
            result["deployment_manifest"] = check(
                "FAIL",
                "hash del manifiesto de despliegue no coincide",
                evidence=str(manifest),
            )
        elif payload is None:
            result["deployment_manifest"] = check(
                "FAIL", "manifiesto de despliegue invalido", evidence=str(manifest)
            )
        else:
            try:
                binding = validate_deployment_manifest(
                    payload, Path(raw_weights).expanduser()
                )
            except (OSError, ValueError) as exc:
                result["deployment_manifest"] = check(
                    "FAIL",
                    f"manifiesto de despliegue no aceptado: {exc}",
                    evidence=str(manifest),
                )
            else:
                result["deployment_manifest"] = check(
                    "PASS",
                    "manifiesto de despliegue accepted y artefacto verificados",
                    evidence=str(manifest),
                    **binding,
                )
    else:
        result["deployment_manifest"] = check(
            "PENDING",
            "sin manifiesto de despliegue aceptado: solo observacion 2D puede considerarse",
        )
    if raw_observation_report:
        report = Path(raw_observation_report).expanduser()
        payload = json_object(report)
        if not report.is_file():
            result["observation_quality_report"] = check(
                "FAIL",
                "informe YOLOE configurado no encontrado",
                evidence=str(report),
            )
        elif not raw_weights or not Path(raw_weights).expanduser().is_file():
            result["observation_quality_report"] = check(
                "FAIL",
                "informe YOLOE requiere pesos locales existentes para verificar su binding",
                evidence=str(report),
            )
        elif not SHA256_RE.fullmatch(observation_report_hash):
            result["observation_quality_report"] = check(
                "FAIL",
                "informe YOLOE requiere TFG_*_OBSERVATION_REPORT_SHA256",
                evidence=str(report),
            )
        elif sha256(report) != observation_report_hash:
            result["observation_quality_report"] = check(
                "FAIL",
                "hash del informe YOLOE no coincide",
                evidence=str(report),
            )
        elif payload is None:
            result["observation_quality_report"] = check(
                "FAIL", "informe YOLOE invalido", evidence=str(report)
            )
        else:
            try:
                binding = validate_yoloe_observation_report(
                    payload, Path(raw_weights).expanduser()
                )
            except (OSError, ValueError) as exc:
                result["observation_quality_report"] = check(
                    "FAIL",
                    f"informe YOLOE no aceptado: {exc}",
                    evidence=str(report),
                )
            else:
                result["observation_quality_report"] = check(
                    "PASS",
                    "perfil YOLOE validado para observacion 2D; no autoriza movimiento",
                    evidence=str(report),
                    report_sha256=observation_report_hash,
                    **binding,
                )
    else:
        result["observation_quality_report"] = check(
            "PENDING",
            "sin informe YOLOE firmado: la camara puede observar, pero el detector no queda acreditado",
        )
    return result


def check_physical_completion_evidence(
    environment: Mapping[str, str] | None, evidence_dir: Path, timeout_seconds: float
) -> dict[str, Any]:
    """Verify an existing signed micro-motion calibration without invoking a bridge."""

    calibration = environment_value(
        environment, "TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH"
    )
    manifest = environment_value(
        environment, "TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH"
    )
    key_file = environment_value(
        environment, "TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_KEY_FILE"
    )
    expected_profile = (
        environment_value(environment, "TFG_GO2_PHYSICAL_COMPLETION_EXPECTED_PROFILE")
        or "micro_lab"
    )
    robot_identity = environment_value(
        environment, "TFG_GO2_PHYSICAL_COMPLETION_ROBOT_IDENTITY"
    )
    values = (calibration, manifest, key_file, robot_identity)
    if not any(values):
        return check(
            "PENDING",
            "sin calibracion firmada de completion; micromovimiento permanece bloqueado",
        )
    if not all(values):
        return check(
            "FAIL", "calibracion fisica declarada con rutas o identidad incompletas"
        )
    if expected_profile != "micro_lab":
        return check(
            "FAIL",
            "preflight mini-demo solo admite evidencia physical-completion micro_lab",
        )
    report_path = evidence_dir / "physical_completion_verification.json"
    command = [
        sys.executable,
        str(REPO_ROOT / "tools" / "go2_physical_completion_calibration.py"),
        "verify",
        "--calibration",
        calibration,
        "--manifest",
        manifest,
        "--key-file",
        key_file,
        "--expected-profile",
        expected_profile,
        "--expected-robot-identity",
        robot_identity,
    ]
    try:
        completed = run(command, timeout_seconds=timeout_seconds)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return check(
            "FAIL", f"no se pudo verificar calibration physical-completion: {exc}"
        )
    report_path.write_text(completed.stdout, encoding="utf-8")
    if completed.returncode != 0:
        return check(
            "FAIL",
            "calibracion physical-completion no supera verificacion read-only",
            evidence=str(report_path),
        )
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return check(
            "FAIL",
            "verificador physical-completion no produjo JSON",
            evidence=str(report_path),
        )
    if (
        not isinstance(payload, dict)
        or payload.get("ok") is not True
        or payload.get("activation_effect") != "none"
    ):
        return check(
            "FAIL",
            "verificacion physical-completion no acredita modo no actuante",
            evidence=str(report_path),
        )
    return check(
        "PASS",
        "calibracion physical-completion firmada verificada localmente",
        evidence=str(report_path),
    )


def check_map_and_geofence(
    args: argparse.Namespace | None = None,
) -> dict[str, dict[str, Any]]:
    micro_area = REPO_ROOT / "config" / "lab" / "go2_lab_micro_area.yaml"
    content = micro_area.read_text(encoding="utf-8") if micro_area.is_file() else ""
    map_revision = os.getenv("TFG_GO2_MAP_REVISION_PATH", "").strip()
    result = {
        "manual_micro_geofence": (
            check(
                "PASS",
                "geofence manual 3x3 m y subzona inicial versionadas",
                evidence=str(micro_area),
            )
            if "geofence:" in content and "initial_active_subzone_m:" in content
            else check("FAIL", "geofence manual incompleto", evidence=str(micro_area))
        ),
        "mapped_navigation_revision": check(
            "PENDING",
            "define TFG_GO2_MAP_REVISION_PATH tras crear y revisar el mapa real",
        ),
        "map_to_base_tf": check(
            "PENDING",
            "requiere TF map->odom->base fresco en sesion real; no se infiere de este host",
        ),
    }
    if map_revision:
        path = Path(map_revision).expanduser()
        result["mapped_navigation_revision"] = (
            check("PASS", "revision privada de mapa presente", evidence=str(path))
            if path.is_file()
            else check(
                "FAIL", "revision de mapa configurada no encontrada", evidence=str(path)
            )
        )
    safe_area_attested = bool(args and args.attest_safe_area and args.attest_supervisor)
    result["physical_micro_area"] = check(
        "ATTESTED" if safe_area_attested else "PENDING",
        (
            "zona marcada y supervisor atestados; permanece pendiente evidencia tecnica y no habilita movimiento"
            if safe_area_attested
            else "la geofence versionada no prueba que la zona fisica este marcada ni que exista supervisor"
        ),
        operator=args.attestation_operator if args else None,
    )
    return result


def run_static_readiness(
    args: argparse.Namespace, evidence_dir: Path
) -> dict[str, Any]:
    """Run the optional static audit without allowing host-network changes."""

    command = [
        str(REPO_ROOT / "scripts" / "go2_lab_static_readiness.sh"),
        "--interface",
        args.interface,
        "--domain",
        str(args.domain),
        "--timeout",
        str(min(args.timeout, STATIC_READINESS_PER_COMMAND_TIMEOUT_SECONDS)),
        "--no-preflight",
        "--no-open-ufw",
        "--no-ping",
        "--no-probe",
    ]
    try:
        completed = run(command, timeout_seconds=STATIC_READINESS_AUDIT_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout or ""
        if isinstance(output, bytes):
            output = output.decode("utf-8", errors="replace")
        (evidence_dir / "static_readiness.log").write_text(output, encoding="utf-8")
        return check(
            "PENDING",
            "WARN: readiness estatica excedio su limite de auditoria; "
            "la observacion sigue dependiendo de los grafos robot y orbital independientes",
            diagnostic="timeout",
            observation_blocking=False,
        )
    except OSError as exc:
        return check("FAIL", f"readiness estatica no ejecutable: {exc}")
    (evidence_dir / "static_readiness.log").write_text(
        completed.stdout, encoding="utf-8"
    )
    latest = REPO_ROOT / "var" / "go2_lab_safe" / "static_readiness_latest.json"
    payload = json_object(latest)
    if completed.returncode != 0:
        return check(
            "FAIL",
            f"readiness estatica fallo con codigo {completed.returncode}",
            evidence=str(latest),
        )
    if payload is None or payload.get("activation_effect") != "none":
        return check(
            "FAIL",
            "readiness estatica no produjo evidencia no actuante valida",
            evidence=str(latest),
        )
    return check(
        "PASS",
        "red, identidad/telemetria y grafo ROS auditados en solo lectura",
        evidence=str(latest),
    )


def static_readiness_blocks_observation(result: Mapping[str, Any]) -> bool:
    """Return whether the static audit is a hard blocker for observation only."""

    return result.get("observation_blocking") is not False


def parse_topic_type(info: str) -> str | None:
    match = re.search(r"^Type:\s*([^\s]+)\s*$", info, flags=re.MULTILINE)
    return match.group(1) if match else None


def parse_average_rate(output: str) -> float | None:
    matches = re.findall(r"average rate:\s*([0-9]+(?:\.[0-9]+)?)", output)
    return float(matches[-1]) if matches else None


def parse_echo_field(output: str) -> str | None:
    """Extract a scalar field while ignoring CycloneDDS notices and YAML markers."""
    values = []
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line or line == "---" or re.match(r"^\d+\.\d+\s+\[\d+\]\s+\S+:", line):
            continue
        values.append(line)
    return values[-1] if values else None


def quaternion_distance_degrees(
    left: tuple[float, ...], right: tuple[float, ...]
) -> float:
    dot = min(1.0, max(-1.0, abs(sum(a * b for a, b in zip(left, right)))))
    return math.degrees(2.0 * math.acos(dot))


def run_tf_probe(
    args: argparse.Namespace,
    evidence_dir: Path,
    environment: Mapping[str, str],
    calibration_check: Mapping[str, Any],
) -> dict[str, Any]:
    calibration = calibration_check.get("calibration")
    if calibration_check.get("state") != "PASS" or not isinstance(calibration, Mapping):
        return check(
            "PENDING",
            "TF orbital no se consulta hasta disponer de calibracion orbital aceptada",
        )
    target_frame = str(calibration["map_frame"])
    source_frame = str(calibration["camera_frame"])
    output_path = evidence_dir / "tf_map_to_orbital_camera.txt"
    command = [
        "timeout",
        "--signal=INT",
        "--kill-after=2s",
        f"{args.tf_timeout:.1f}s",
        "ros2",
        "run",
        "tf2_ros",
        "tf2_echo",
        target_frame,
        source_frame,
    ]
    try:
        completed = run(
            command,
            timeout_seconds=args.tf_timeout + 3.0,
            environment=dict(environment),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return check("FAIL", f"sonda TF map->camera no disponible: {exc}")
    output_path.write_text(completed.stdout, encoding="utf-8")
    translation_match = re.findall(
        r"Translation:\s*\[\s*([-+0-9.eE]+),\s*([-+0-9.eE]+),\s*([-+0-9.eE]+)\s*\]",
        completed.stdout,
    )
    rotation_match = re.findall(
        r"Quaternion\s*\[\s*([-+0-9.eE]+),\s*([-+0-9.eE]+),\s*([-+0-9.eE]+),\s*([-+0-9.eE]+)\s*\]",
        completed.stdout,
    )
    if not translation_match or not rotation_match:
        return check(
            "FAIL",
            "TF map->camera no produjo una transformacion analizable",
            evidence=str(output_path),
        )
    observed_translation = tuple(float(item) for item in translation_match[-1])
    observed_rotation = tuple(float(item) for item in rotation_match[-1])
    translation_error_m = math.dist(
        observed_translation, tuple(calibration["translation_m"])
    )
    rotation_error_deg = quaternion_distance_degrees(
        observed_rotation, tuple(calibration["rotation_xyzw"])
    )
    if (
        translation_error_m > args.max_tf_translation_error_m
        or rotation_error_deg > args.max_tf_rotation_error_deg
    ):
        return check(
            "FAIL",
            "TF map->camera no coincide con la calibracion aceptada",
            evidence=str(output_path),
            translation_error_m=round(translation_error_m, 4),
            rotation_error_deg=round(rotation_error_deg, 3),
        )
    return check(
        "PASS",
        "TF map->camera coincide con calibracion orbital",
        evidence=str(output_path),
        translation_error_m=round(translation_error_m, 4),
        rotation_error_deg=round(rotation_error_deg, 3),
    )


def run_topic_observation(
    args: argparse.Namespace, evidence_dir: Path, calibration_check: Mapping[str, Any]
) -> dict[str, dict[str, Any]]:
    robot_domain = int(getattr(args, "domain", 0))
    orbital_domain = int(getattr(args, "orbital_domain", 231))
    yolo_annotated_topic = str(
        getattr(args, "yolo_annotated_topic", DEFAULT_YOLO_ANNOTATED_TOPIC)
    )
    yolo_detections_topic = str(
        getattr(args, "yolo_detections_topic", DEFAULT_YOLO_DETECTIONS_TOPIC)
    )
    yolo_health_topic = str(
        getattr(args, "yolo_health_topic", DEFAULT_YOLO_HEALTH_TOPIC)
    )

    result: dict[str, dict[str, Any]] = {}
    dds_config = evidence_dir / "cyclonedds-robot-readonly.xml"
    try:
        render = run(
            [
                sys.executable,
                str(REPO_ROOT / "tools" / "network" / "render_cyclonedds_config.py"),
                "--interface",
                args.interface,
                "--output",
                str(dds_config),
                "--overwrite",
            ],
            timeout_seconds=args.timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        result.update(
            failed_robot_graph(
                f"no se pudo preparar CycloneDDS del robot: {exc}",
                evidence=str(dds_config),
            )
        )
        render = None
    if render is not None and render.returncode != 0:
        result.update(
            failed_robot_graph(
                "no se pudo fijar CycloneDDS del robot a la interfaz seleccionada",
                evidence=str(dds_config),
            )
        )
    elif render is not None:
        robot_environment = os.environ.copy()
        robot_environment.update(
            {
                "TFG_GO2_INTERFACE": args.interface,
                "ROS_DOMAIN_ID": str(robot_domain),
                "RMW_IMPLEMENTATION": "rmw_cyclonedds_cpp",
                "CYCLONEDDS_URI": dds_config.resolve().as_uri(),
            }
        )
        robot_environment.pop("ROS_LOCALHOST_ONLY", None)
        try:
            robot_topic_list = run(
                ["ros2", "topic", "list", "--no-daemon"],
                timeout_seconds=args.timeout,
                environment=robot_environment,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            result.update(
                failed_robot_graph(f"ros2 topic list del robot no disponible: {exc}")
            )
        else:
            robot_topic_list_path = evidence_dir / "robot_ros2_topic_list.txt"
            robot_topic_list_path.write_text(robot_topic_list.stdout, encoding="utf-8")
            if robot_topic_list.returncode != 0:
                result.update(
                    failed_robot_graph(
                        "no se pudo consultar el grafo ROS del robot",
                        evidence=str(robot_topic_list_path),
                    )
                )
            else:
                robot_listed = set(robot_topic_list.stdout.splitlines())
                try:
                    robot_topic_types = run(
                        ["ros2", "topic", "list", "--no-daemon", "-t"],
                        timeout_seconds=args.timeout,
                        environment=robot_environment,
                    )
                except (OSError, subprocess.TimeoutExpired) as exc:
                    result.update(
                        failed_robot_graph(
                            f"no se pudieron registrar tipos del robot: {exc}",
                            evidence=str(robot_topic_list_path),
                        )
                    )
                else:
                    robot_types_path = evidence_dir / "robot_ros2_topic_list_types.txt"
                    robot_types_path.write_text(
                        robot_topic_types.stdout, encoding="utf-8"
                    )
                    if robot_topic_types.returncode != 0:
                        result.update(
                            failed_robot_graph(
                                "no se pudieron registrar tipos del grafo del robot",
                                evidence=str(robot_types_path),
                            )
                        )
                    else:
                        robot_graph = check(
                            "PASS",
                            "grafo ROS del robot consultado sin publicar",
                            evidence=str(robot_types_path),
                            dds={
                                "scope": "robot_graph",
                                "interface": args.interface,
                                "domain": robot_domain,
                                "local_only": False,
                                "rmw": robot_environment["RMW_IMPLEMENTATION"],
                                "cyclonedds_uri": robot_environment["CYCLONEDDS_URI"],
                                "daemon": "disabled",
                            },
                        )
                        result["robot_graph"] = robot_graph
                        result["ros_graph"] = check(
                            "PASS",
                            "alias compatible de robot_graph",
                            evidence=str(robot_types_path),
                            alias_of="robot_graph",
                        )
                        result["go2_front_auxiliary"] = (
                            check(
                                "PASS",
                                "camara frontal auxiliar disponible en el dominio del robot: "
                                f"{args.front_topic}",
                            )
                            if args.front_topic in robot_listed
                            else check(
                                "PENDING",
                                "camara frontal auxiliar no expuesta en el dominio del robot: "
                                f"{args.front_topic}",
                            )
                        )
                        result["tf_topics"] = (
                            check(
                                "PASS",
                                "topics TF del robot presentes; map->base aun requiere validacion",
                            )
                            if "/tf" in robot_listed and "/tf_static" in robot_listed
                            else check(
                                "PENDING",
                                "faltan /tf o /tf_static en el dominio del robot",
                            )
                        )
                        result["map_topic"] = (
                            check(
                                "PASS",
                                "topic /map presente en el dominio del robot; no autoriza navegacion",
                            )
                            if "/map" in robot_listed
                            else check(
                                "PENDING",
                                "topic /map no presente en el dominio del robot",
                            )
                        )

    # The orbital observer is intentionally isolated from robot DDS.  Remove
    # inherited NIC/discovery settings before enforcing localhost-only domain 231.
    orbital_environment = os.environ.copy()
    for inherited in (
        "CYCLONEDDS_URI",
        "TFG_GO2_INTERFACE",
        "ROS_DISCOVERY_SERVER",
        "FASTRTPS_DEFAULT_PROFILES_FILE",
    ):
        orbital_environment.pop(inherited, None)
    orbital_environment.update(
        {
            "ROS_DOMAIN_ID": str(orbital_domain),
            "ROS_LOCALHOST_ONLY": "1",
            "RMW_IMPLEMENTATION": "rmw_cyclonedds_cpp",
        }
    )
    try:
        orbital_topic_list = run(
            ["ros2", "topic", "list", "--no-daemon"],
            timeout_seconds=args.timeout,
            environment=orbital_environment,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        result.update(
            failed_orbital_perception(
                f"ros2 topic list orbital local no disponible: {exc}"
            )
        )
        return result
    orbital_topic_list_path = evidence_dir / "orbital_ros2_topic_list.txt"
    orbital_topic_list_path.write_text(orbital_topic_list.stdout, encoding="utf-8")
    if orbital_topic_list.returncode != 0:
        result.update(
            failed_orbital_perception(
                "no se pudo consultar el grafo orbital local-only",
                evidence=str(orbital_topic_list_path),
            )
        )
        return result
    orbital_listed = set(orbital_topic_list.stdout.splitlines())
    try:
        orbital_topic_types = run(
            ["ros2", "topic", "list", "--no-daemon", "-t"],
            timeout_seconds=args.timeout,
            environment=orbital_environment,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        result.update(
            failed_orbital_perception(
                f"no se pudieron registrar tipos del grafo orbital: {exc}",
                evidence=str(orbital_topic_list_path),
            )
        )
        return result
    orbital_types_path = evidence_dir / "orbital_ros2_topic_list_types.txt"
    orbital_types_path.write_text(orbital_topic_types.stdout, encoding="utf-8")
    if orbital_topic_types.returncode != 0:
        result.update(
            failed_orbital_perception(
                "no se pudieron registrar tipos del grafo orbital local-only",
                evidence=str(orbital_types_path),
            )
        )
        return result

    required_orbital = {
        "orbital_rgb": (args.color_topic, "sensor_msgs/msg/Image"),
        "orbital_aligned_depth": (args.depth_topic, "sensor_msgs/msg/Image"),
        "orbital_camera_info": (args.info_topic, "sensor_msgs/msg/CameraInfo"),
    }
    required_yolo = {
        # Humble's `ros2 topic hz` cannot request BEST_EFFORT QoS.  The
        # annotated publisher uses BEST_EFFORT, so require a real sample while
        # RGB-D cadence and YOLO health/detections prove the observer is live.
        "yolo_annotated": (yolo_annotated_topic, "sensor_msgs/msg/Image", False),
        "yolo_detections": (
            yolo_detections_topic,
            "std_msgs/msg/String",
            False,
        ),
        "yolo_health": (yolo_health_topic, "std_msgs/msg/String", False),
    }
    result["orbital_perception"] = check(
        "PASS",
        "grafo orbital local-only consultado; pendientes muestras RGB-D",
        evidence=str(orbital_types_path),
        dds={
            "scope": "orbital_perception",
            "interface": "loopback",
            "domain": orbital_domain,
            "local_only": True,
            "rmw": orbital_environment["RMW_IMPLEMENTATION"],
            "daemon": "disabled",
        },
        movement_authority="none",
    )

    def observe_topic(
        label: str,
        topic: str,
        message_type: str,
        *,
        image_header: bool,
        measure_cadence: bool,
    ) -> dict[str, Any]:
        if topic not in orbital_listed:
            result[label] = check("FAIL", f"topic obligatorio ausente: {topic}")
            return result[label]
        info_path = evidence_dir / f"{label}_info.txt"
        try:
            info = run(
                ["ros2", "topic", "info", "--no-daemon", "-v", topic],
                timeout_seconds=args.timeout,
                environment=orbital_environment,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            result[label] = check("FAIL", f"no se pudo registrar tipo ROS: {exc}")
            return result[label]
        info_path.write_text(info.stdout, encoding="utf-8")
        actual_type = parse_topic_type(info.stdout)
        if info.returncode != 0 or actual_type != message_type:
            result[label] = check(
                "FAIL",
                f"tipo ROS no coincide para {topic}: esperado={message_type} observado={actual_type or 'unknown'}",
                evidence=str(info_path),
            )
            return result[label]
        field = "header.frame_id" if image_header else "data"
        try:
            sample = run(
                [
                    "ros2",
                    "topic",
                    "echo",
                    "--no-daemon",
                    "--once",
                    "--field",
                    field,
                    topic,
                    message_type,
                ],
                timeout_seconds=args.timeout,
                environment=orbital_environment,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            result[label] = check(
                "FAIL", f"no llego muestra antes del timeout: {topic} ({exc})"
            )
            return result[label]
        sample_path = evidence_dir / f"{label}.txt"
        sample_path.write_text(sample.stdout, encoding="utf-8")
        sample_value = parse_echo_field(sample.stdout)
        if sample.returncode != 0 or not sample_value:
            result[label] = check(
                "FAIL", f"topic sin muestra util: {topic}", evidence=str(sample_path)
            )
            return result[label]
        if not measure_cadence:
            result[label] = check(
                "PASS",
                f"muestra diagnostica valida: {topic}",
                evidence=str(sample_path),
                topic=topic,
                message_type=actual_type,
                movement_authority="none",
                topic_info_evidence=str(info_path),
            )
            return result[label]
        cadence_path = evidence_dir / f"{label}_cadence.txt"
        try:
            cadence = run(
                [
                    "timeout",
                    "--signal=INT",
                    "--kill-after=2s",
                    f"{args.cadence_seconds:.1f}s",
                    "ros2",
                    "topic",
                    "hz",
                    "--window",
                    "10",
                    topic,
                ],
                timeout_seconds=args.cadence_seconds + 3.0,
                environment=orbital_environment,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            result[label] = check(
                "FAIL", f"no se pudo medir cadencia: {exc}", evidence=str(sample_path)
            )
            return result[label]
        cadence_path.write_text(cadence.stdout, encoding="utf-8")
        hz = parse_average_rate(cadence.stdout)
        if hz is None or hz < args.min_camera_hz:
            result[label] = check(
                "FAIL",
                f"cadencia insuficiente para {topic}: {hz if hz is not None else 'sin medida'} Hz",
                evidence=str(cadence_path),
            )
            return result[label]
        extra: dict[str, Any] = {}
        if label.startswith("yolo_"):
            extra["movement_authority"] = "none"
        result[label] = check(
            "PASS",
            f"muestra y cadencia validas: {topic}",
            evidence=str(sample_path),
            topic=topic,
            message_type=actual_type,
            frame_id=sample_value,
            cadence_hz=round(hz, 3),
            cadence_evidence=str(cadence_path),
            topic_info_evidence=str(info_path),
            **extra,
        )
        return result[label]

    for label, (topic, message_type) in required_orbital.items():
        observe_topic(
            label,
            topic,
            message_type,
            image_header=True,
            measure_cadence=True,
        )
    result["orbital_perception"] = (
        check(
            "PASS",
            "RGB, profundidad alineada y CameraInfo observados en el dominio orbital local-only",
            evidence=str(orbital_types_path),
            dds=result["orbital_perception"]["dds"],
            movement_authority="none",
        )
        if states_pass([result[key] for key in required_orbital])
        else check(
            "FAIL",
            "el grafo orbital existe, pero RGB-D no supera todas las comprobaciones",
            evidence=str(orbital_types_path),
            dds=result["orbital_perception"]["dds"],
            movement_authority="none",
        )
    )

    for label, (topic, message_type, measure_cadence) in required_yolo.items():
        observe_topic(
            label,
            topic,
            message_type,
            image_header=message_type == "sensor_msgs/msg/Image",
            measure_cadence=measure_cadence,
        )
        result[label]["movement_authority"] = "none"
    result["yolo_diagnostics"] = (
        check(
            "PASS",
            "salidas YOLO diagnosticas observadas; no conceden autoridad de movimiento",
            evidence=str(orbital_types_path),
            domain=orbital_domain,
            local_only=True,
            movement_authority="none",
        )
        if states_pass([result[key] for key in required_yolo])
        else check(
            "FAIL",
            "YOLO local no supera todas las comprobaciones diagnosticas",
            evidence=str(orbital_types_path),
            domain=orbital_domain,
            local_only=True,
            movement_authority="none",
        )
    )
    result["orbital_map_tf"] = run_tf_probe(
        args, evidence_dir, orbital_environment, calibration_check
    )
    return result


def states_pass(items: list[dict[str, str]]) -> bool:
    return all(item.get("state") == "PASS" for item in items)


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Preflight Go2 mini-demo",
        "",
        f"- Session: `{report['session_id']}`",
        f"- Timestamp UTC: `{report['generated_at']}`",
        "- Activation effect: `none`",
        "- The report never authorizes movement by itself.",
        "",
        "## Phase verdicts",
        "",
    ]
    for name, verdict in report["phase_verdicts"].items():
        lines.append(f"- `{name}`: **{verdict['state']}** - {verdict['detail']}")
    lines.extend(["", "## Checks", ""])
    for section, values in report["checks"].items():
        lines.append(f"### {section}")
        for name, value in values.items():
            evidence = f" (`{value['evidence']}`)" if value.get("evidence") else ""
            lines.append(
                f"- `{name}`: **{value['state']}** - {value['detail']}{evidence}"
            )
        lines.append("")
    lines.extend(
        [
            "## Next action",
            "",
            report["next_action"],
            "",
        ]
    )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run", action="store_true", help="solo valida contratos y rutas locales"
    )
    mode.add_argument(
        "--live-read-only",
        action="store_true",
        help="consulta ROS/Go2 sin publicar ni iniciar bridges",
    )
    parser.add_argument("--interface", default=os.getenv("TFG_GO2_INTERFACE", ""))
    parser.add_argument(
        "--domain",
        "--robot-domain",
        dest="domain",
        type=int,
        default=int(os.getenv("ROS_DOMAIN_ID", "0")),
        help="dominio DDS del robot; --domain se conserva por compatibilidad",
    )
    parser.add_argument(
        "--orbital-domain",
        type=int,
        default=int(os.getenv("TFG_ORBITAL_ROS_DOMAIN_ID", "231")),
        help="dominio DDS local-only de la D455 y YOLO diagnostico",
    )
    parser.add_argument("--timeout", type=float, default=6.0)
    parser.add_argument("--session", default=f"go2-mini-demo-{timestamp().lower()}")
    parser.add_argument("--evidence-root", type=Path, default=DEFAULT_EVIDENCE_ROOT)
    parser.add_argument("--min-evidence-gib", type=float, default=5.0)
    parser.add_argument(
        "--color-topic",
        default=os.getenv("TFG_PRIMARY_CAMERA_IMAGE_TOPIC", DEFAULT_COLOR_TOPIC),
    )
    parser.add_argument(
        "--depth-topic",
        default=os.getenv("TFG_PRIMARY_CAMERA_DEPTH_TOPIC", DEFAULT_DEPTH_TOPIC),
    )
    parser.add_argument(
        "--info-topic",
        default=os.getenv("TFG_PRIMARY_CAMERA_INFO_TOPIC", DEFAULT_INFO_TOPIC),
    )
    parser.add_argument(
        "--front-topic",
        default=os.getenv("TFG_GO2_FRONT_CAMERA_TOPIC", DEFAULT_FRONT_TOPIC),
    )
    parser.add_argument(
        "--yolo-annotated-topic",
        default=os.getenv(
            "TFG_YOLO_DIAGNOSTIC_ANNOTATED_TOPIC", DEFAULT_YOLO_ANNOTATED_TOPIC
        ),
    )
    parser.add_argument(
        "--yolo-detections-topic",
        default=os.getenv(
            "TFG_YOLO_DIAGNOSTIC_DETECTIONS_TOPIC", DEFAULT_YOLO_DETECTIONS_TOPIC
        ),
    )
    parser.add_argument(
        "--yolo-health-topic",
        default=os.getenv(
            "TFG_YOLO_DIAGNOSTIC_HEALTH_TOPIC", DEFAULT_YOLO_HEALTH_TOPIC
        ),
    )
    parser.add_argument("--cadence-seconds", type=float, default=4.0)
    parser.add_argument("--min-camera-hz", type=float, default=1.0)
    parser.add_argument("--tf-timeout", type=float, default=4.0)
    parser.add_argument("--max-tf-translation-error-m", type=float, default=0.03)
    parser.add_argument("--max-tf-rotation-error-deg", type=float, default=1.0)
    parser.add_argument("--attestation-operator", default="")
    parser.add_argument("--attest-physical-stop", action="store_true")
    parser.add_argument("--attest-vendor-stop", action="store_true")
    parser.add_argument("--attest-safe-area", action="store_true")
    parser.add_argument("--attest-supervisor", action="store_true")
    parser.add_argument("--require-observation-ready", action="store_true")
    parser.add_argument("--require-yolo-observation-ready", action="store_true")
    parser.add_argument(
        "--observation-weights",
        default="",
        help="Pesos YOLOE locales que deben coincidir con el informe de calidad.",
    )
    parser.add_argument(
        "--observation-report",
        default="",
        help="Informe YOLOE observation-only aceptado y firmado por hash.",
    )
    parser.add_argument(
        "--observation-report-sha256",
        default="",
        help="SHA-256 esperado del informe YOLOE.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.dry_run and not args.live_read_only:
        args.dry_run = True
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{2,80}", args.session):
        print("invalid --session", file=sys.stderr)
        return 2
    if (
        not 0 <= args.domain <= 232
        or not 0 <= args.orbital_domain <= 232
        or args.timeout <= 0
        or args.min_evidence_gib <= 0
        or args.cadence_seconds < 2.0
        or args.min_camera_hz <= 0
        or args.tf_timeout <= 0
        or args.max_tf_translation_error_m <= 0
        or args.max_tf_rotation_error_deg <= 0
    ):
        print("invalid domain, timeout, or evidence threshold", file=sys.stderr)
        return 2
    if args.live_read_only and not args.interface:
        print(
            "--live-read-only requires --interface or TFG_GO2_INTERFACE",
            file=sys.stderr,
        )
        return 2
    attestations = (
        args.attest_physical_stop,
        args.attest_vendor_stop,
        args.attest_safe_area,
        args.attest_supervisor,
    )
    if any(attestations) and not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9 ._@-]{1,96}", args.attestation_operator
    ):
        print(
            "attestations require a non-sensitive --attestation-operator",
            file=sys.stderr,
        )
        return 2
    observation_arguments = (
        args.observation_weights,
        args.observation_report,
        args.observation_report_sha256,
    )
    if any(observation_arguments) and not all(observation_arguments):
        print(
            "YOLOE observation flags require weights, report and report SHA-256",
            file=sys.stderr,
        )
        return 2

    evidence_dir = args.evidence_root.expanduser().resolve() / args.session
    evidence_dir.mkdir(parents=True, exist_ok=False)
    environment = os.environ.copy()
    if all(observation_arguments):
        environment.update(
            {
                "TFG_GO2_PERCEPTION_WEIGHTS": args.observation_weights,
                "TFG_GO2_PERCEPTION_OBSERVATION_REPORT": args.observation_report,
                "TFG_GO2_PERCEPTION_OBSERVATION_REPORT_SHA256": (
                    args.observation_report_sha256
                ),
            }
        )
    calibration_check = check_calibration(environment)
    checks: dict[str, dict[str, dict[str, Any]]] = {
        "safety_boundary": {
            "non_actuating_environment": check_non_actuating_environment(environment),
            "no_active_command_bridge": check_active_command_processes(),
        },
        "versioned_contracts": check_contract_files(),
        "stop_route": check_stop_route(args),
        "evidence": {"disk_space": check_disk(evidence_dir, args.min_evidence_gib)},
        "perception": {
            "orbital_calibration": calibration_check,
            **check_perception_artifacts(environment),
        },
        "physical_completion": {
            "signed_micro_motion_calibration": check_physical_completion_evidence(
                environment, evidence_dir, args.timeout
            )
        },
        "spatial": check_map_and_geofence(args),
    }

    if args.live_read_only:
        checks["read_only_live"] = {
            "static_readiness": run_static_readiness(args, evidence_dir),
            **run_topic_observation(args, evidence_dir, calibration_check),
        }
    else:
        checks["read_only_live"] = {
            "static_readiness": check(
                "SKIPPED", "dry-run: no interfaz, red ni ROS consultados"
            ),
            "camera_topics": check(
                "SKIPPED",
                "dry-run: RGB/depth/CameraInfo se comprobaran con --live-read-only",
            ),
        }

    observation_required = [
        checks["safety_boundary"]["non_actuating_environment"],
        checks["safety_boundary"]["no_active_command_bridge"],
        checks["evidence"]["disk_space"],
    ]
    if args.live_read_only:
        static_readiness = checks["read_only_live"]["static_readiness"]
        if static_readiness_blocks_observation(static_readiness):
            observation_required.append(static_readiness)
        observation_required.extend(
            [
                checks["read_only_live"]["robot_graph"],
                checks["read_only_live"]["orbital_perception"],
            ]
        )
    observation_state = (
        "PENDING"
        if not args.live_read_only
        else "PASS" if states_pass(observation_required) else "BLOCKED"
    )
    yolo_observation_state = (
        "PASS"
        if states_pass(
            [
                checks["perception"]["weights"],
                checks["perception"]["observation_quality_report"],
                *(
                    [checks["read_only_live"]["yolo_diagnostics"]]
                    if args.live_read_only
                    else []
                ),
            ]
        )
        else "BLOCKED"
    )
    phase_verdicts = {
        "observation": check(
            observation_state,
            (
                "read-only observation may proceed"
                if observation_state == "PASS"
                else (
                    "dry-run prepared only; execute --live-read-only before claiming "
                    "a real observation"
                    if observation_state == "PENDING"
                    else "read-only observation is not ready; inspect failed checks"
                )
            ),
        ),
        "yolo_observation": check(
            yolo_observation_state,
            (
                "quality-accepted YOLOE may publish diagnostic 2D observations"
                if yolo_observation_state == "PASS"
                else "YOLOE observer is not accredited; inspect weights and signed quality report"
            ),
        ),
        "relative_micro_movement": check(
            "BLOCKED",
            "requires evidence reviewed in a separate supervised activation: physical/vendor stop, signed command-set approval, fresh telemetry, calibration and guarded SDK2 preflight. This tool never grants them.",  # noqa: E501
        ),
        "object_navigation": check(
            "BLOCKED",
            "offline by policy. Requires a separate explicit navigation-evidence session after all micro-movement gates, accepted deployment, fresh D455 calibration/TF, map, localization and geofence validation.",  # noqa: E501
        ),
    }
    next_action = (
        "Run the live read-only command from the runbook; do not start a command bridge."
        if args.dry_run
        else "Keep control publishers disabled. Review the report with the supervisor before recording an observation bag."  # noqa: E501
    )
    report: dict[str, Any] = {
        "schema": SCHEMA,
        "generated_at": utc_now().isoformat(),
        "session_id": args.session,
        "mode": "live_read_only" if args.live_read_only else "dry_run",
        "activation_effect": "none",
        "interface": args.interface or None,
        "ros_domain_id": args.domain,
        "domains": {
            "robot_graph": {
                "ros_domain_id": args.domain,
                "interface": args.interface or None,
                "local_only": False,
            },
            "orbital_perception": {
                "ros_domain_id": args.orbital_domain,
                "interface": "loopback",
                "local_only": True,
            },
        },
        "dds": {
            "interface": args.interface or None,
            "rmw": "rmw_cyclonedds_cpp" if args.live_read_only else None,
            "daemon": "disabled" if args.live_read_only else "not_started",
        },
        "topics": {
            "orbital_rgb": args.color_topic,
            "orbital_aligned_depth": args.depth_topic,
            "orbital_camera_info": args.info_topic,
            "go2_front_auxiliary": args.front_topic,
            "yolo_annotated": args.yolo_annotated_topic,
            "yolo_detections": args.yolo_detections_topic,
            "yolo_health": args.yolo_health_topic,
        },
        "objects": ["green_bottle", "orange_ball", "blue_ball"],
        "real_arm": "disabled",
        "operator_attestations": {
            "operator": args.attestation_operator or None,
            "physical_stop": args.attest_physical_stop,
            "vendor_stop": args.attest_vendor_stop,
            "safe_area": args.attest_safe_area,
            "supervisor_present": args.attest_supervisor,
            "effect": "record_only_no_motion_authorization",
        },
        "phase_verdicts": phase_verdicts,
        "checks": checks,
        "next_action": next_action,
        "record_readonly_command": [
            "./scripts/record_go2_lab_observability.sh",
            "--label",
            args.session,
            "--interface",
            args.interface or "<GO2_INTERFACE>",
            "--domain",
            str(args.domain),
        ],
    }
    report_path = evidence_dir / "preflight.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    markdown_path = evidence_dir / "preflight.md"
    markdown_path.write_text(render_markdown(report), encoding="utf-8")
    print(f"[PASS] preflight written: {report_path}")
    print(
        "[INFO] "
        f"observation={observation_state} yolo={yolo_observation_state} "
        "micro=BLOCKED navigation=BLOCKED activation=none"
    )
    if args.require_observation_ready and observation_state != "PASS":
        return 2
    if args.require_yolo_observation_ready and yolo_observation_state != "PASS":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Prepare an offline, fail-closed orbital-camera calibration manifest.

The tool consumes private 3D-to-3D correspondences and estimates map_T_camera
with a rigid Kabsch fit. It never imports ROS, publishes data, or grants motion
authority. An enabled manifest is emitted only with the explicit --accept flag.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
from typing import Any, Mapping, Sequence

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[1]
BRIDGE_ROOT = REPO_ROOT / "ros2_ws" / "src" / "bridges" / "perception_bridge"
if str(BRIDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(BRIDGE_ROOT))

from perception_bridge.orbital_calibration import (  # noqa: E402
    ORBITAL_CALIBRATION_SCHEMA,
    OrbitalCalibrationError,
    load_orbital_calibration,
)


INPUT_SCHEMA = "tfg.perception.orbital_map_correspondences.v1"
REPORT_SCHEMA = "tfg.perception.orbital_map_calibration_report.v1"
NO_MOTION_AUTHORITY = "none"
ABSOLUTE_MINIMUM_POINTS = 4
ACCEPTANCE_MINIMUM_POINTS = 6
SHA256_LENGTH = 64


class CalibrationPreparationError(ValueError):
    """Raised when evidence cannot produce a safe calibration candidate."""


@dataclass(frozen=True)
class FitThresholds:
    max_position_rmse_m: float = 0.03
    max_point_residual_m: float = 0.06
    max_reprojection_rmse_px: float = 2.0
    min_axis_spread_m: float = 0.01
    min_condition_ratio: float = 1e-3

    def validate(self) -> None:
        values = {
            "max_position_rmse_m": self.max_position_rmse_m,
            "max_point_residual_m": self.max_point_residual_m,
            "max_reprojection_rmse_px": self.max_reprojection_rmse_px,
            "min_axis_spread_m": self.min_axis_spread_m,
            "min_condition_ratio": self.min_condition_ratio,
        }
        if not all(math.isfinite(value) and value > 0.0 for value in values.values()):
            raise CalibrationPreparationError(
                "all fit thresholds must be finite and strictly positive"
            )
        if self.min_condition_ratio >= 1.0:
            raise CalibrationPreparationError("min_condition_ratio must be below 1")


@dataclass(frozen=True)
class RigidFit:
    rotation: np.ndarray
    translation: np.ndarray
    residuals_m: np.ndarray
    rmse_m: float
    source_singular_values: np.ndarray
    target_singular_values: np.ndarray
    covariance_singular_values: np.ndarray
    determinant: float


@dataclass(frozen=True)
class PreparedCalibration:
    manifest: dict[str, Any]
    report: dict[str, Any]
    manifest_sha256: str
    manifest_written: bool


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _canonical_bytes(payload: object) -> bytes:
    return (
        json.dumps(
            payload,
            ensure_ascii=True,
            indent=2,
            sort_keys=True,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise CalibrationPreparationError(
            f"cannot read input evidence: {path}"
        ) from exc
    return digest.hexdigest()


def _require_sha256(value: object, *, name: str) -> str:
    text = str(value or "").strip().lower()
    if len(text) != SHA256_LENGTH or any(
        character not in "0123456789abcdef" for character in text
    ):
        raise CalibrationPreparationError(
            f"{name} must be a lowercase SHA-256 hex digest"
        )
    return text


def _require_text(value: object, *, name: str, max_length: int | None = None) -> str:
    text = str(value or "").strip()
    if not text:
        raise CalibrationPreparationError(f"{name} must not be empty")
    if max_length is not None and len(text) > max_length:
        raise CalibrationPreparationError(
            f"{name} must contain at most {max_length} characters"
        )
    return text


def _require_mapping(value: object, *, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise CalibrationPreparationError(f"{name} must be a JSON object")
    return value


def _require_keys(
    value: Mapping[str, Any],
    *,
    name: str,
    required: set[str],
    optional: set[str] | None = None,
) -> None:
    optional = optional or set()
    missing = required - set(value)
    extra = set(value) - required - optional
    if missing:
        raise CalibrationPreparationError(
            f"{name} is missing required fields: {', '.join(sorted(missing))}"
        )
    if extra:
        raise CalibrationPreparationError(
            f"{name} contains unsupported fields: {', '.join(sorted(extra))}"
        )


def _finite_float(value: object, *, name: str) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise CalibrationPreparationError(f"{name} must be numeric") from exc
    if not math.isfinite(parsed):
        raise CalibrationPreparationError(f"{name} must be finite")
    return parsed


def _positive_integer(value: object, *, name: str) -> int:
    if isinstance(value, bool):
        raise CalibrationPreparationError(f"{name} must be an integer")
    parsed = _finite_float(value, name=name)
    integer = int(parsed)
    if parsed != integer or integer <= 0:
        raise CalibrationPreparationError(f"{name} must be a positive integer")
    return integer


def _vector(value: object, *, length: int, name: str) -> list[float]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes))
        or len(value) != length
    ):
        raise CalibrationPreparationError(f"{name} must contain {length} values")
    return [
        _finite_float(item, name=f"{name}[{index}]") for index, item in enumerate(value)
    ]


def _percentile(values: np.ndarray, percentile: float) -> float:
    return float(np.percentile(values, percentile))


def _validate_point_cloud(
    points: np.ndarray,
    *,
    name: str,
    thresholds: FitThresholds,
) -> np.ndarray:
    if points.ndim != 2 or points.shape[1] != 3:
        raise CalibrationPreparationError(f"{name} must have shape N x 3")
    if points.shape[0] < ABSOLUTE_MINIMUM_POINTS:
        raise CalibrationPreparationError(
            f"at least {ABSOLUTE_MINIMUM_POINTS} correspondences are required"
        )
    if not np.isfinite(points).all():
        raise CalibrationPreparationError(f"{name} contains non-finite values")

    centered = points - points.mean(axis=0)
    singular_values = np.linalg.svd(centered, compute_uv=False)
    axis_spread = singular_values / math.sqrt(points.shape[0])
    largest = float(singular_values[0])
    smallest = float(singular_values[-1])
    if largest <= 0.0:
        raise CalibrationPreparationError(f"{name} has zero spatial extent")
    if float(axis_spread[-1]) < thresholds.min_axis_spread_m:
        raise CalibrationPreparationError(
            f"{name} is degenerate or coplanar; collect points at varied heights"
        )
    if smallest / largest < thresholds.min_condition_ratio:
        raise CalibrationPreparationError(
            f"{name} is ill-conditioned; improve the 3D point distribution"
        )
    return singular_values


def solve_rigid_transform(
    camera_points_m: Sequence[Sequence[float]] | np.ndarray,
    map_points_m: Sequence[Sequence[float]] | np.ndarray,
    *,
    thresholds: FitThresholds | None = None,
) -> RigidFit:
    """Estimate map_T_camera without scale using a strict Kabsch/SVD fit."""

    limits = thresholds or FitThresholds()
    limits.validate()
    try:
        source = np.asarray(camera_points_m, dtype=np.float64)
        target = np.asarray(map_points_m, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise CalibrationPreparationError(
            "correspondence coordinates must be numeric"
        ) from exc
    if source.shape != target.shape:
        raise CalibrationPreparationError(
            "camera and map correspondence arrays must have identical shape"
        )

    source_singular = _validate_point_cloud(
        source, name="camera points", thresholds=limits
    )
    target_singular = _validate_point_cloud(
        target, name="map points", thresholds=limits
    )

    source_centroid = source.mean(axis=0)
    target_centroid = target.mean(axis=0)
    source_centered = source - source_centroid
    target_centered = target - target_centroid
    covariance = source_centered.T @ target_centered
    left, covariance_singular, right_transposed = np.linalg.svd(covariance)
    rotation = right_transposed.T @ left.T
    determinant = float(np.linalg.det(rotation))
    if not math.isfinite(determinant) or determinant < 0.0:
        raise CalibrationPreparationError(
            "correspondences imply a reflection; rigid calibration rejected"
        )
    if abs(determinant - 1.0) > 1e-8:
        raise CalibrationPreparationError(
            "estimated rotation is not a proper rigid transform"
        )

    translation = target_centroid - rotation @ source_centroid
    predicted = (rotation @ source.T).T + translation
    residuals = np.linalg.norm(predicted - target, axis=1)
    if not np.isfinite(residuals).all():
        raise CalibrationPreparationError("fit produced non-finite residuals")
    rmse = float(math.sqrt(float(np.mean(np.square(residuals)))))
    max_residual = float(np.max(residuals))
    if rmse > limits.max_position_rmse_m:
        raise CalibrationPreparationError(
            "position RMSE exceeds the configured acceptance threshold"
        )
    if max_residual > limits.max_point_residual_m:
        raise CalibrationPreparationError(
            "at least one correspondence is an outlier above the residual threshold"
        )

    return RigidFit(
        rotation=rotation,
        translation=translation,
        residuals_m=residuals,
        rmse_m=rmse,
        source_singular_values=source_singular,
        target_singular_values=target_singular,
        covariance_singular_values=covariance_singular,
        determinant=determinant,
    )


def rotation_matrix_to_quaternion_xyzw(rotation: np.ndarray) -> tuple[float, ...]:
    """Convert a proper 3x3 rotation matrix to a canonical unit quaternion."""

    matrix = np.asarray(rotation, dtype=np.float64)
    if matrix.shape != (3, 3) or not np.isfinite(matrix).all():
        raise CalibrationPreparationError("rotation must be a finite 3x3 matrix")
    orthogonality_error = np.linalg.norm(matrix.T @ matrix - np.eye(3))
    determinant = float(np.linalg.det(matrix))
    if orthogonality_error > 1e-8 or abs(determinant - 1.0) > 1e-8:
        raise CalibrationPreparationError("rotation matrix is not proper orthonormal")

    trace = float(np.trace(matrix))
    if trace > 0.0:
        scale = math.sqrt(trace + 1.0) * 2.0
        w = 0.25 * scale
        x = (matrix[2, 1] - matrix[1, 2]) / scale
        y = (matrix[0, 2] - matrix[2, 0]) / scale
        z = (matrix[1, 0] - matrix[0, 1]) / scale
    else:
        diagonal = np.diag(matrix)
        index = int(np.argmax(diagonal))
        if index == 0:
            scale = math.sqrt(1.0 + matrix[0, 0] - matrix[1, 1] - matrix[2, 2]) * 2.0
            w = (matrix[2, 1] - matrix[1, 2]) / scale
            x = 0.25 * scale
            y = (matrix[0, 1] + matrix[1, 0]) / scale
            z = (matrix[0, 2] + matrix[2, 0]) / scale
        elif index == 1:
            scale = math.sqrt(1.0 + matrix[1, 1] - matrix[0, 0] - matrix[2, 2]) * 2.0
            w = (matrix[0, 2] - matrix[2, 0]) / scale
            x = (matrix[0, 1] + matrix[1, 0]) / scale
            y = 0.25 * scale
            z = (matrix[1, 2] + matrix[2, 1]) / scale
        else:
            scale = math.sqrt(1.0 + matrix[2, 2] - matrix[0, 0] - matrix[1, 1]) * 2.0
            w = (matrix[1, 0] - matrix[0, 1]) / scale
            x = (matrix[0, 2] + matrix[2, 0]) / scale
            y = (matrix[1, 2] + matrix[2, 1]) / scale
            z = 0.25 * scale

    quaternion = np.asarray([x, y, z, w], dtype=np.float64)
    norm = float(np.linalg.norm(quaternion))
    if not math.isfinite(norm) or norm <= 0.0:
        raise CalibrationPreparationError("quaternion conversion failed")
    quaternion /= norm
    if quaternion[3] < 0.0:
        quaternion *= -1.0
    return tuple(float(value) for value in quaternion)


def _load_private_evidence(
    input_path: Path,
) -> tuple[dict[str, Any], str, bytes]:
    if not input_path.is_file():
        raise CalibrationPreparationError(f"input evidence is missing: {input_path}")
    input_sha256 = _sha256_file(input_path)
    try:
        raw = input_path.read_bytes()
        payload = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise CalibrationPreparationError("input evidence is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise CalibrationPreparationError("input evidence root must be a JSON object")
    return payload, input_sha256, raw


def _parse_evidence(
    payload: Mapping[str, Any],
) -> tuple[dict[str, Any], list[str], np.ndarray, np.ndarray, str]:
    _require_keys(
        payload,
        name="evidence",
        required={
            "schema",
            "camera",
            "image",
            "map",
            "validation",
            "correspondences",
        },
    )
    if payload.get("schema") != INPUT_SCHEMA:
        raise CalibrationPreparationError("unsupported input evidence schema")

    camera = _require_mapping(payload.get("camera"), name="camera")
    _require_keys(camera, name="camera", required={"alias", "frame_id"})
    image = _require_mapping(payload.get("image"), name="image")
    _require_keys(
        image,
        name="image",
        required={
            "width",
            "height",
            "intrinsics_sha256",
            "reference_image_sha256",
        },
    )
    map_config = _require_mapping(payload.get("map"), name="map")
    _require_keys(map_config, name="map", required={"frame_id", "revision"})
    validation = _require_mapping(payload.get("validation"), name="validation")
    _require_keys(
        validation,
        name="validation",
        required={
            "reprojection_rmse_px",
            "valid_polygon_px",
            "depth_range_m",
        },
    )
    depth_range = _require_mapping(
        validation.get("depth_range_m"), name="validation.depth_range_m"
    )
    _require_keys(depth_range, name="validation.depth_range_m", required={"min", "max"})

    width = _positive_integer(image.get("width"), name="image.width")
    height = _positive_integer(image.get("height"), name="image.height")
    intrinsics_sha256 = _require_sha256(
        image.get("intrinsics_sha256"), name="image.intrinsics_sha256"
    )
    reference_image_sha256 = _require_sha256(
        image.get("reference_image_sha256"),
        name="image.reference_image_sha256",
    )
    reprojection_rmse = _finite_float(
        validation.get("reprojection_rmse_px"),
        name="validation.reprojection_rmse_px",
    )
    if reprojection_rmse < 0.0:
        raise CalibrationPreparationError(
            "validation.reprojection_rmse_px must be non-negative"
        )

    raw_polygon = validation.get("valid_polygon_px")
    if not isinstance(raw_polygon, list) or len(raw_polygon) < 3:
        raise CalibrationPreparationError(
            "validation.valid_polygon_px must contain at least 3 points"
        )
    polygon: list[list[float]] = []
    for index, point in enumerate(raw_polygon):
        u, v = _vector(
            point,
            length=2,
            name=f"validation.valid_polygon_px[{index}]",
        )
        if not (0.0 <= u <= width and 0.0 <= v <= height):
            raise CalibrationPreparationError(
                "validation.valid_polygon_px lies outside image bounds"
            )
        polygon.append([u, v])

    min_depth = _finite_float(
        depth_range.get("min"), name="validation.depth_range_m.min"
    )
    max_depth = _finite_float(
        depth_range.get("max"), name="validation.depth_range_m.max"
    )
    if min_depth <= 0.0 or max_depth <= min_depth:
        raise CalibrationPreparationError(
            "validation.depth_range_m must be positive and ordered"
        )

    raw_correspondences = payload.get("correspondences")
    if not isinstance(raw_correspondences, list):
        raise CalibrationPreparationError("correspondences must be a JSON array")
    identifiers: list[str] = []
    camera_points: list[list[float]] = []
    map_points: list[list[float]] = []
    for index, raw_correspondence in enumerate(raw_correspondences):
        correspondence = _require_mapping(
            raw_correspondence, name=f"correspondences[{index}]"
        )
        _require_keys(
            correspondence,
            name=f"correspondences[{index}]",
            required={"id", "camera_point_m", "map_point_m"},
        )
        identifier = _require_text(
            correspondence.get("id"), name=f"correspondences[{index}].id"
        )
        if identifier in identifiers:
            raise CalibrationPreparationError(
                f"duplicate correspondence id: {identifier}"
            )
        identifiers.append(identifier)
        camera_points.append(
            _vector(
                correspondence.get("camera_point_m"),
                length=3,
                name=f"correspondences[{index}].camera_point_m",
            )
        )
        map_points.append(
            _vector(
                correspondence.get("map_point_m"),
                length=3,
                name=f"correspondences[{index}].map_point_m",
            )
        )

    normalized = {
        "camera": {
            "alias": _require_text(
                camera.get("alias"), name="camera.alias", max_length=128
            ),
            "frame_id": _require_text(
                camera.get("frame_id"),
                name="camera.frame_id",
                max_length=128,
            ),
        },
        "image": {
            "width": width,
            "height": height,
            "intrinsics_sha256": intrinsics_sha256,
            "reference_image_sha256": reference_image_sha256,
        },
        "map": {
            "frame_id": _require_text(
                map_config.get("frame_id"),
                name="map.frame_id",
                max_length=128,
            ),
            "revision": _require_text(
                map_config.get("revision"),
                name="map.revision",
                max_length=256,
            ),
        },
        "validation": {
            "reprojection_rmse_px": reprojection_rmse,
            "valid_polygon_px": polygon,
            "depth_range_m": {"min": min_depth, "max": max_depth},
        },
    }
    correspondence_digest = _sha256_bytes(
        _canonical_bytes(
            [
                {
                    "id": identifier,
                    "camera_point_m": camera_point,
                    "map_point_m": map_point,
                }
                for identifier, camera_point, map_point in zip(
                    identifiers, camera_points, map_points
                )
            ]
        )
    )
    return (
        normalized,
        identifiers,
        np.asarray(camera_points, dtype=np.float64),
        np.asarray(map_points, dtype=np.float64),
        correspondence_digest,
    )


def _manifest(
    evidence: Mapping[str, Any],
    fit: RigidFit,
    *,
    enabled: bool,
) -> dict[str, Any]:
    quaternion = rotation_matrix_to_quaternion_xyzw(fit.rotation)
    return {
        "schema": ORBITAL_CALIBRATION_SCHEMA,
        "camera": dict(evidence["camera"]),
        "image": {
            "width": evidence["image"]["width"],
            "height": evidence["image"]["height"],
            "intrinsics_sha256": evidence["image"]["intrinsics_sha256"],
        },
        "map": {
            "frame_id": evidence["map"]["frame_id"],
            "revision": evidence["map"]["revision"],
            "map_T_camera": {
                "translation_m": [float(value) for value in fit.translation.tolist()],
                "rotation_xyzw": list(quaternion),
            },
        },
        "validation": {
            "calibrated_at": _utc_now(),
            "reprojection_rmse_px": evidence["validation"]["reprojection_rmse_px"],
            "position_rmse_m": fit.rmse_m,
            "valid_polygon_px": evidence["validation"]["valid_polygon_px"],
            "depth_range_m": evidence["validation"]["depth_range_m"],
        },
        "enabled": bool(enabled),
    }


def _validate_manifest_compatibility(
    manifest: Mapping[str, Any], *, directory: Path
) -> None:
    candidate = dict(manifest)
    candidate["enabled"] = True
    directory.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=".orbital-calibration-",
            suffix=".json",
            dir=directory,
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            stream.write(_canonical_bytes(candidate))
        load_orbital_calibration(temporary_path)
    except (OSError, OrbitalCalibrationError) as exc:
        raise CalibrationPreparationError(
            f"generated manifest is incompatible with orbital_calibration.py: {exc}"
        ) from exc
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _write_atomic(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    try:
        temporary.write_bytes(payload)
        os.replace(temporary, path)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise CalibrationPreparationError(f"cannot write artifact: {path}") from exc


def prepare_calibration(
    *,
    input_path: Path,
    output_manifest: Path,
    report_path: Path,
    thresholds: FitThresholds | None = None,
    dry_run: bool = False,
    accept: bool = False,
    public_report: bool = False,
    expected_input_sha256: str | None = None,
) -> PreparedCalibration:
    """Prepare artifacts without contacting hardware or granting motion authority."""

    if dry_run and accept:
        raise CalibrationPreparationError(
            "--dry-run and --accept are mutually exclusive"
        )
    input_path = input_path.expanduser().resolve()
    output_manifest = output_manifest.expanduser().resolve()
    report_path = report_path.expanduser().resolve()
    artifact_paths = {
        "input evidence": input_path,
        "output manifest": output_manifest,
        "residual report": report_path,
    }
    if len(set(artifact_paths.values())) != len(artifact_paths):
        raise CalibrationPreparationError(
            "input evidence, output manifest, and residual report must use distinct paths"
        )
    limits = thresholds or FitThresholds()
    limits.validate()
    payload, input_sha256, _raw = _load_private_evidence(input_path)
    if expected_input_sha256 is not None:
        expected = _require_sha256(expected_input_sha256, name="expected input SHA-256")
        if input_sha256 != expected:
            raise CalibrationPreparationError(
                "input evidence SHA-256 does not match the pinned digest"
            )
    if accept and expected_input_sha256 is None:
        raise CalibrationPreparationError(
            "--accept requires --expect-input-sha256 to pin private evidence"
        )

    (
        evidence,
        identifiers,
        camera_points,
        map_points,
        correspondence_digest,
    ) = _parse_evidence(payload)
    if accept and len(identifiers) < ACCEPTANCE_MINIMUM_POINTS:
        raise CalibrationPreparationError(
            f"--accept requires at least {ACCEPTANCE_MINIMUM_POINTS} correspondences"
        )
    reprojection_rmse = float(evidence["validation"]["reprojection_rmse_px"])
    if reprojection_rmse > limits.max_reprojection_rmse_px:
        raise CalibrationPreparationError(
            "reprojection RMSE exceeds the configured acceptance threshold"
        )

    fit = solve_rigid_transform(
        camera_points,
        map_points,
        thresholds=limits,
    )
    manifest = _manifest(evidence, fit, enabled=accept)
    _validate_manifest_compatibility(manifest, directory=output_manifest.parent)
    manifest_bytes = _canonical_bytes(manifest)
    manifest_sha256 = _sha256_bytes(manifest_bytes)

    residual_summary = {
        "min_m": float(np.min(fit.residuals_m)),
        "median_m": _percentile(fit.residuals_m, 50.0),
        "p95_m": _percentile(fit.residuals_m, 95.0),
        "max_m": float(np.max(fit.residuals_m)),
        "rmse_m": fit.rmse_m,
    }
    fit_report: dict[str, Any] = {
        "point_count": len(identifiers),
        "determinant": fit.determinant,
        "scale_estimated": False,
        "source_singular_values": [
            float(value) for value in fit.source_singular_values
        ],
        "target_singular_values": [
            float(value) for value in fit.target_singular_values
        ],
        "covariance_singular_values": [
            float(value) for value in fit.covariance_singular_values
        ],
        "residual_summary": residual_summary,
        "thresholds": {
            "max_position_rmse_m": limits.max_position_rmse_m,
            "max_point_residual_m": limits.max_point_residual_m,
            "max_reprojection_rmse_px": limits.max_reprojection_rmse_px,
            "min_axis_spread_m": limits.min_axis_spread_m,
            "min_condition_ratio": limits.min_condition_ratio,
        },
    }
    if not public_report:
        fit_report["residuals"] = [
            {"id": identifier, "residual_m": float(residual)}
            for identifier, residual in zip(identifiers, fit.residuals_m)
        ]

    report = {
        "schema": REPORT_SCHEMA,
        "created_at": _utc_now(),
        "ok": True,
        "accepted": bool(accept),
        "dry_run": bool(dry_run),
        "movement_authority": NO_MOTION_AUTHORITY,
        "source": {
            "input_json_sha256": input_sha256,
            "correspondence_set_sha256": correspondence_digest,
            "camera_info_fingerprint_sha256": evidence["image"]["intrinsics_sha256"],
            "reference_image_sha256": evidence["image"]["reference_image_sha256"],
            "map_revision": evidence["map"]["revision"],
        },
        "fit": fit_report,
        "manifest": {
            "path": str(output_manifest),
            "sha256": manifest_sha256,
            "enabled": bool(accept),
            "written": not dry_run,
        },
        "privacy": {
            "mode": "public" if public_report else "private",
            "raw_points_included": False,
            "point_identifiers_included": not public_report,
        },
        "safety": {
            "ros_contacted": False,
            "topics_published": False,
            "motion_authorized": False,
            "note": (
                "Calibration evidence only; runtime gates and explicit physical "
                "authorization remain mandatory."
            ),
        },
    }
    report_bytes = _canonical_bytes(report)

    # Write evidence before an enabled manifest. A partial failure therefore
    # cannot leave an accepted manifest without its residual report.
    _write_atomic(report_path, report_bytes)
    if not dry_run:
        _write_atomic(output_manifest, manifest_bytes)
    return PreparedCalibration(
        manifest=manifest,
        report=report,
        manifest_sha256=manifest_sha256,
        manifest_written=not dry_run,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Offline rigid D455 orbital-to-map calibration preparation. "
            "This tool never contacts ROS or authorizes movement."
        )
    )
    parser.add_argument("input", type=Path, help="private correspondence JSON")
    parser.add_argument(
        "--output-manifest",
        type=Path,
        required=True,
        help="target orbital calibration manifest",
    )
    parser.add_argument(
        "--report",
        type=Path,
        required=True,
        help="residual and integrity report",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="validate and report without writing a calibration manifest",
    )
    mode.add_argument(
        "--accept",
        action="store_true",
        help="explicitly write enabled=true after every gate passes",
    )
    parser.add_argument(
        "--public-report",
        action="store_true",
        help="omit correspondence identifiers and all private point data",
    )
    parser.add_argument(
        "--expect-input-sha256",
        help="pin the exact private input; mandatory with --accept",
    )
    parser.add_argument("--max-position-rmse-m", type=float, default=0.03)
    parser.add_argument("--max-point-residual-m", type=float, default=0.06)
    parser.add_argument("--max-reprojection-rmse-px", type=float, default=2.0)
    parser.add_argument("--min-axis-spread-m", type=float, default=0.01)
    parser.add_argument("--min-condition-ratio", type=float, default=1e-3)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    thresholds = FitThresholds(
        max_position_rmse_m=args.max_position_rmse_m,
        max_point_residual_m=args.max_point_residual_m,
        max_reprojection_rmse_px=args.max_reprojection_rmse_px,
        min_axis_spread_m=args.min_axis_spread_m,
        min_condition_ratio=args.min_condition_ratio,
    )
    try:
        result = prepare_calibration(
            input_path=args.input.expanduser().resolve(),
            output_manifest=args.output_manifest.expanduser().resolve(),
            report_path=args.report.expanduser().resolve(),
            thresholds=thresholds,
            dry_run=args.dry_run,
            accept=args.accept,
            public_report=args.public_report,
            expected_input_sha256=args.expect_input_sha256,
        )
    except CalibrationPreparationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    mode = "dry-run" if args.dry_run else ("accepted" if args.accept else "disabled")
    print(
        json.dumps(
            {
                "ok": True,
                "mode": mode,
                "manifest_written": result.manifest_written,
                "manifest_enabled": result.manifest["enabled"],
                "manifest_sha256": result.manifest_sha256,
                "report": str(args.report.expanduser().resolve()),
                "movement_authority": NO_MOTION_AUTHORITY,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

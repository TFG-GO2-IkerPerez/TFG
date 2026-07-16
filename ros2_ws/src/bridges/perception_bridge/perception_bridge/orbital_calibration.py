"""Fail-closed calibration contract for a fixed external RGB-D camera.

The module is intentionally ROS-free. The perception node may keep publishing
2D detections when this contract is absent or stale, but it must not expose map
coordinates or approach goals until every check passes.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ORBITAL_CALIBRATION_SCHEMA = "tfg.perception.orbital_camera_calibration.v1"


class OrbitalCalibrationError(ValueError):
    """Raised when a calibration manifest is malformed or incomplete."""


def _finite_float(value: object, *, name: str) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise OrbitalCalibrationError(f"{name} must be numeric") from exc
    if not math.isfinite(parsed):
        raise OrbitalCalibrationError(f"{name} must be finite")
    return parsed


def _fixed_vector(value: object, *, length: int, name: str) -> tuple[float, ...]:
    if not isinstance(value, (list, tuple)) or len(value) != length:
        raise OrbitalCalibrationError(f"{name} must contain {length} values")
    return tuple(
        _finite_float(item, name=f"{name}[{index}]") for index, item in enumerate(value)
    )


def _required_mapping(value: object, *, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise OrbitalCalibrationError(f"{name} must be an object")
    return value


def _required_text(value: object, *, name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise OrbitalCalibrationError(f"{name} must not be empty")
    return text


def _aware_datetime(value: object, *, name: str) -> datetime:
    text = _required_text(value, name=name)
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise OrbitalCalibrationError(f"{name} must be ISO-8601") from exc
    if parsed.tzinfo is None:
        raise OrbitalCalibrationError(f"{name} must include a timezone")
    return parsed.astimezone(timezone.utc)


def camera_info_fingerprint(
    *,
    width: int,
    height: int,
    distortion_model: str,
    k: Sequence[float],
    d: Sequence[float],
) -> str:
    """Return a stable SHA-256 over geometry-bearing CameraInfo fields."""

    if int(width) <= 0 or int(height) <= 0:
        raise OrbitalCalibrationError("camera dimensions must be positive")
    if len(k) != 9:
        raise OrbitalCalibrationError("camera matrix K must contain 9 values")
    payload = {
        "d": [_finite_float(item, name="D") for item in d],
        "distortion_model": str(distortion_model or ""),
        "height": int(height),
        "k": [_finite_float(item, name="K") for item in k],
        "width": int(width),
    }
    canonical = json.dumps(
        payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


@dataclass(frozen=True)
class OrbitalCalibration:
    camera_alias: str
    camera_frame: str
    image_width: int
    image_height: int
    intrinsics_sha256: str
    map_frame: str
    map_revision: str
    translation_m: tuple[float, float, float]
    rotation_xyzw: tuple[float, float, float, float]
    calibrated_at: datetime
    reprojection_rmse_px: float
    position_rmse_m: float
    valid_polygon_px: tuple[tuple[float, float], ...]
    min_depth_m: float
    max_depth_m: float

    def contains_pixel(self, u: float, v: float) -> bool:
        """Return whether a pixel lies inside the calibrated image polygon."""

        if not (math.isfinite(u) and math.isfinite(v)):
            return False
        inside = False
        points = self.valid_polygon_px
        previous = points[-1]
        for current in points:
            x1, y1 = previous
            x2, y2 = current
            crosses = (y1 > v) != (y2 > v)
            if crosses:
                x_cross = (x2 - x1) * (v - y1) / (y2 - y1) + x1
                if u < x_cross:
                    inside = not inside
            previous = current
        return inside


def load_orbital_calibration(path: str | Path) -> OrbitalCalibration:
    """Load a validated, explicitly enabled calibration manifest."""

    manifest_path = Path(path).expanduser()
    if not manifest_path.is_file():
        raise OrbitalCalibrationError("calibration manifest is missing")
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OrbitalCalibrationError("calibration manifest is not valid JSON") from exc
    root = _required_mapping(payload, name="manifest")
    if root.get("schema") != ORBITAL_CALIBRATION_SCHEMA:
        raise OrbitalCalibrationError("unsupported calibration schema")
    if root.get("enabled") is not True:
        raise OrbitalCalibrationError("calibration is not explicitly enabled")

    camera = _required_mapping(root.get("camera"), name="camera")
    image = _required_mapping(root.get("image"), name="image")
    map_config = _required_mapping(root.get("map"), name="map")
    map_to_camera = _required_mapping(
        map_config.get("map_T_camera"), name="map.map_T_camera"
    )
    validation = _required_mapping(root.get("validation"), name="validation")
    depth_range = _required_mapping(
        validation.get("depth_range_m"), name="validation.depth_range_m"
    )

    width = int(_finite_float(image.get("width"), name="image.width"))
    height = int(_finite_float(image.get("height"), name="image.height"))
    if width <= 0 or height <= 0:
        raise OrbitalCalibrationError("image dimensions must be positive")
    fingerprint = _required_text(
        image.get("intrinsics_sha256"), name="image.intrinsics_sha256"
    ).lower()
    if len(fingerprint) != 64 or any(
        char not in "0123456789abcdef" for char in fingerprint
    ):
        raise OrbitalCalibrationError(
            "image.intrinsics_sha256 must be a SHA-256 hex digest"
        )

    rotation = _fixed_vector(
        map_to_camera.get("rotation_xyzw"), length=4, name="rotation_xyzw"
    )
    rotation_norm = math.sqrt(sum(value * value for value in rotation))
    if abs(rotation_norm - 1.0) > 1e-3:
        raise OrbitalCalibrationError("rotation_xyzw must be a unit quaternion")

    raw_polygon = validation.get("valid_polygon_px")
    if not isinstance(raw_polygon, list) or len(raw_polygon) < 3:
        raise OrbitalCalibrationError("valid_polygon_px must contain at least 3 points")
    polygon: list[tuple[float, float]] = []
    for index, point in enumerate(raw_polygon):
        u, v = _fixed_vector(point, length=2, name=f"valid_polygon_px[{index}]")
        if not (0.0 <= u <= width and 0.0 <= v <= height):
            raise OrbitalCalibrationError("valid_polygon_px lies outside image bounds")
        polygon.append((u, v))

    min_depth = _finite_float(depth_range.get("min"), name="depth_range_m.min")
    max_depth = _finite_float(depth_range.get("max"), name="depth_range_m.max")
    if min_depth <= 0.0 or max_depth <= min_depth:
        raise OrbitalCalibrationError("depth_range_m must be positive and ordered")

    reprojection_rmse = _finite_float(
        validation.get("reprojection_rmse_px"), name="reprojection_rmse_px"
    )
    position_rmse = _finite_float(
        validation.get("position_rmse_m"), name="position_rmse_m"
    )
    if reprojection_rmse < 0.0 or position_rmse < 0.0:
        raise OrbitalCalibrationError("calibration errors must be non-negative")

    translation = _fixed_vector(
        map_to_camera.get("translation_m"), length=3, name="translation_m"
    )
    return OrbitalCalibration(
        camera_alias=_required_text(camera.get("alias"), name="camera.alias"),
        camera_frame=_required_text(camera.get("frame_id"), name="camera.frame_id"),
        image_width=width,
        image_height=height,
        intrinsics_sha256=fingerprint,
        map_frame=_required_text(map_config.get("frame_id"), name="map.frame_id"),
        map_revision=_required_text(map_config.get("revision"), name="map.revision"),
        translation_m=(translation[0], translation[1], translation[2]),
        rotation_xyzw=(rotation[0], rotation[1], rotation[2], rotation[3]),
        calibrated_at=_aware_datetime(
            validation.get("calibrated_at"), name="validation.calibrated_at"
        ),
        reprojection_rmse_px=reprojection_rmse,
        position_rmse_m=position_rmse,
        valid_polygon_px=tuple(polygon),
        min_depth_m=min_depth,
        max_depth_m=max_depth,
    )


def calibration_reasons(
    calibration: OrbitalCalibration,
    *,
    camera_alias: str,
    camera_frame: str,
    target_frame: str,
    map_revision: str,
    image_width: int,
    image_height: int,
    intrinsics_sha256: str,
    max_age_days: float,
    max_reprojection_rmse_px: float,
    max_position_rmse_m: float,
    now: datetime | None = None,
) -> tuple[str, ...]:
    """Return every reason that prevents use of calibrated map geometry."""

    reasons: list[str] = []
    checks = (
        (calibration.camera_alias == camera_alias, "camera alias mismatch"),
        (calibration.camera_frame == camera_frame, "camera frame mismatch"),
        (calibration.map_frame == target_frame, "map frame mismatch"),
        (calibration.map_revision == map_revision, "map revision mismatch"),
        (calibration.image_width == image_width, "image width mismatch"),
        (calibration.image_height == image_height, "image height mismatch"),
        (
            calibration.intrinsics_sha256 == intrinsics_sha256,
            "intrinsics hash mismatch",
        ),
    )
    reasons.extend(reason for valid, reason in checks if not valid)
    current = now or datetime.now(timezone.utc)
    current = current if current.tzinfo else current.replace(tzinfo=timezone.utc)
    age_days = (
        current.astimezone(timezone.utc) - calibration.calibrated_at
    ).total_seconds() / 86400.0
    if age_days < 0.0:
        reasons.append("calibration timestamp is in the future")
    if (
        not math.isfinite(max_age_days)
        or max_age_days <= 0.0
        or age_days > max_age_days
    ):
        reasons.append("calibration is stale")
    if calibration.reprojection_rmse_px > max_reprojection_rmse_px:
        reasons.append("reprojection error exceeds limit")
    if calibration.position_rmse_m > max_position_rmse_m:
        reasons.append("position error exceeds limit")
    return tuple(reasons)


def transform_matches_calibration(
    calibration: OrbitalCalibration,
    *,
    translation_m: Iterable[float],
    rotation_xyzw: Iterable[float],
    max_translation_error_m: float,
    max_rotation_error_deg: float,
) -> bool:
    """Compare live map->camera TF with the calibrated transform."""

    try:
        translation = tuple(float(value) for value in translation_m)
        rotation = tuple(float(value) for value in rotation_xyzw)
    except (TypeError, ValueError):
        return False
    if len(translation) != 3 or len(rotation) != 4:
        return False
    if not all(math.isfinite(value) for value in (*translation, *rotation)):
        return False
    translation_error = math.sqrt(
        sum(
            (observed - expected) ** 2
            for observed, expected in zip(translation, calibration.translation_m)
        )
    )
    observed_norm = math.sqrt(sum(value * value for value in rotation))
    if observed_norm <= 0.0:
        return False
    normalized = tuple(value / observed_norm for value in rotation)
    dot = abs(sum(a * b for a, b in zip(normalized, calibration.rotation_xyzw)))
    dot = min(1.0, max(-1.0, dot))
    rotation_error_deg = math.degrees(2.0 * math.acos(dot))
    return bool(
        translation_error <= max_translation_error_m
        and rotation_error_deg <= max_rotation_error_deg
    )

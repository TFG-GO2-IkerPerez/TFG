from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from perception_bridge.contracts import is_spatially_validated_source
from perception_bridge.orbital_calibration import (
    ORBITAL_CALIBRATION_SCHEMA,
    OrbitalCalibrationError,
    calibration_reasons,
    camera_info_fingerprint,
    load_orbital_calibration,
    transform_matches_calibration,
)
from voice_gateway.perception_events import normalize_detection


def _fingerprint() -> str:
    return camera_info_fingerprint(
        width=1280,
        height=720,
        distortion_model="plumb_bob",
        k=(640.0, 0.0, 640.0, 0.0, 640.0, 360.0, 0.0, 0.0, 1.0),
        d=(0.0, 0.0, 0.0, 0.0, 0.0),
    )


def _manifest(*, enabled: bool = True) -> dict[str, object]:
    return {
        "schema": ORBITAL_CALIBRATION_SCHEMA,
        "enabled": enabled,
        "camera": {
            "alias": "primary_orbital_camera",
            "frame_id": "orbital_color_optical_frame",
        },
        "image": {
            "width": 1280,
            "height": 720,
            "intrinsics_sha256": _fingerprint(),
        },
        "map": {
            "frame_id": "map",
            "revision": "lab-map-v1",
            "map_T_camera": {
                "translation_m": [2.0, -1.0, 2.5],
                "rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
            },
        },
        "validation": {
            "calibrated_at": datetime.now(timezone.utc).isoformat(),
            "reprojection_rmse_px": 0.7,
            "position_rmse_m": 0.04,
            "valid_polygon_px": [[20, 20], [1260, 20], [1260, 700], [20, 700]],
            "depth_range_m": {"min": 0.5, "max": 8.0},
        },
    }


def _write_manifest(tmp_path: Path, payload: dict[str, object]) -> Path:
    path = tmp_path / "orbital-calibration.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_camera_info_fingerprint_is_geometry_sensitive() -> None:
    baseline = _fingerprint()
    assert baseline == _fingerprint()
    changed = camera_info_fingerprint(
        width=848,
        height=480,
        distortion_model="plumb_bob",
        k=(640.0, 0.0, 640.0, 0.0, 640.0, 360.0, 0.0, 0.0, 1.0),
        d=(0.0, 0.0, 0.0, 0.0, 0.0),
    )
    assert changed != baseline


def test_disabled_manifest_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(OrbitalCalibrationError, match="not explicitly enabled"):
        load_orbital_calibration(_write_manifest(tmp_path, _manifest(enabled=False)))


def test_valid_manifest_checks_roi_depth_and_live_tf(tmp_path: Path) -> None:
    calibration = load_orbital_calibration(_write_manifest(tmp_path, _manifest()))
    assert calibration.contains_pixel(640.0, 360.0)
    assert not calibration.contains_pixel(5.0, 5.0)
    assert calibration.min_depth_m == 0.5
    assert transform_matches_calibration(
        calibration,
        translation_m=(2.01, -1.0, 2.5),
        rotation_xyzw=(0.0, 0.0, 0.0, -1.0),
        max_translation_error_m=0.03,
        max_rotation_error_deg=1.0,
    )
    assert not transform_matches_calibration(
        calibration,
        translation_m=(2.1, -1.0, 2.5),
        rotation_xyzw=(0.0, 0.0, 0.0, 1.0),
        max_translation_error_m=0.03,
        max_rotation_error_deg=1.0,
    )


def test_calibration_reasons_report_drift_and_quality(tmp_path: Path) -> None:
    payload = _manifest()
    validation = payload["validation"]
    assert isinstance(validation, dict)
    validation["calibrated_at"] = (
        datetime.now(timezone.utc) - timedelta(days=40)
    ).isoformat()
    calibration = load_orbital_calibration(_write_manifest(tmp_path, payload))
    reasons = calibration_reasons(
        calibration,
        camera_alias="wrong-camera",
        camera_frame="orbital_color_optical_frame",
        target_frame="map",
        map_revision="lab-map-v2",
        image_width=1280,
        image_height=720,
        intrinsics_sha256="0" * 64,
        max_age_days=30.0,
        max_reprojection_rmse_px=0.5,
        max_position_rmse_m=0.03,
    )
    assert "camera alias mismatch" in reasons
    assert "map revision mismatch" in reasons
    assert "intrinsics hash mismatch" in reasons
    assert "calibration is stale" in reasons
    assert "reprojection error exceeds limit" in reasons
    assert "position error exceeds limit" in reasons


def test_external_rgbd_source_is_trusted_only_when_localized_and_validated() -> None:
    assert is_spatially_validated_source("yolo26_external_rgbd_map")
    normalized = normalize_detection(
        {
            "object_id": "ball_orange_1",
            "source": "yolo26_external_rgbd_map",
            "confidence": 0.9,
            "localized": True,
            "validated": True,
            "x_m": 1.2,
            "y_m": 0.4,
            "approach_goal": {"x_m": 0.7, "y_m": 0.4, "yaw_deg": 0.0},
        },
        source="yolo26_external_rgbd_map",
        target_mode="HARDWARE_MAPPED_LAB",
    )
    assert normalized["motion_target_ready"] is True
    assert normalized["spatial_validation"]["modality"] == "external_rgbd_map"

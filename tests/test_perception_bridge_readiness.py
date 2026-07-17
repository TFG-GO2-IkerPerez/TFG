"""Readiness/health de percepcion + limitador de tasa del nodo. Offline.

La regla dura: motion_target_ready solo en READY. Cualquier degradacion bloquea.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml
from perception_bridge.health import (
    HEALTH_SCHEMA,
    build_health_snapshot,
    health_to_json,
    is_motion_blocked,
)
from perception_bridge.readiness import (
    PerceptionInputs,
    PerceptionState,
    evaluate_readiness,
)
from perception_bridge.yolo26_perception_node import FrameRateLimiter

REPO_ROOT = Path(__file__).resolve().parents[1]

READY = dict(
    model_loaded=True,
    last_frame_age_s=0.1,
    fps=10.0,
    max_confidence=0.9,
    calibration_valid=True,
    tf_valid=True,
    depth_valid=True,
    detection_count=2,
    nearest_distance_m=1.2,
)


def _state(**overrides) -> PerceptionState:
    inputs = PerceptionInputs(**{**READY, **overrides})
    return evaluate_readiness(inputs).state


def test_ready_only_when_everything_is_healthy() -> None:
    result = evaluate_readiness(PerceptionInputs(**READY))
    assert result.state is PerceptionState.READY
    assert result.motion_target_ready is True
    assert result.reasons == ()


def test_unavailable_and_loading_states() -> None:
    assert _state(model_loaded=False) is PerceptionState.UNAVAILABLE
    assert _state(model_loaded=False, loading=True) is PerceptionState.LOADING


def test_detector_down_is_degraded() -> None:
    assert _state(detector_alive=False) is PerceptionState.DEGRADED


def test_no_frame_and_stale_frame() -> None:
    assert _state(last_frame_age_s=None) is PerceptionState.DETECTING_2D
    assert _state(last_frame_age_s=5.0) is PerceptionState.STALE


def test_missing_3d_signals_stay_2d_and_never_authorize_motion() -> None:
    for missing in ("calibration_valid", "tf_valid", "depth_valid"):
        result = evaluate_readiness(PerceptionInputs(**{**READY, missing: False}))
        assert result.state is PerceptionState.DETECTING_2D, missing
        assert result.motion_target_ready is False, missing


def test_low_fps_and_low_confidence_degrade() -> None:
    assert _state(fps=1.0) is PerceptionState.DEGRADED
    assert _state(max_confidence=0.1) is PerceptionState.DEGRADED


def test_localized_but_no_detections_is_not_ready() -> None:
    result = evaluate_readiness(PerceptionInputs(**{**READY, "detection_count": 0}))
    assert result.state is PerceptionState.LOCALIZED_3D
    assert result.motion_target_ready is False


def test_object_too_close_degrades() -> None:
    result = evaluate_readiness(
        PerceptionInputs(**{**READY, "nearest_distance_m": 0.1})
    )
    assert result.state is PerceptionState.DEGRADED
    assert result.motion_target_ready is False


def test_recovery_back_to_ready() -> None:
    # Cae a STALE y se recupera al refrescar el frame.
    assert _state(last_frame_age_s=9.0) is PerceptionState.STALE
    assert _state(last_frame_age_s=0.05) is PerceptionState.READY


def test_health_snapshot_blocks_motion_on_vision_profiles() -> None:
    not_ready = PerceptionInputs(
        model_loaded=True, last_frame_age_s=0.1, fps=10, max_confidence=0.9
    )
    snap = build_health_snapshot(
        not_ready, updated_at="t", backend_name="yolo26n", profile="HARDWARE_FULL_LAB"
    )
    assert snap["schema"] == HEALTH_SCHEMA
    assert snap["vision_dependent_profile"] is True
    assert snap["blocks_motion_preparation"] is True
    assert is_motion_blocked(snap) is True
    assert snap["reasons"], "debe explicar por que no esta listo"
    # JSON estable.
    assert health_to_json(snap) == json.dumps(snap, ensure_ascii=False, sort_keys=True)


def test_health_safe_lab_does_not_block_but_reports_not_ready() -> None:
    not_ready = PerceptionInputs(
        model_loaded=True, last_frame_age_s=0.1, fps=10, max_confidence=0.9
    )
    snap = build_health_snapshot(not_ready, updated_at="t", profile="HARDWARE_SAFE_LAB")
    # SAFE_LAB no es vision-dependent: no bloquea preparacion, pero avisa.
    assert snap["vision_dependent_profile"] is False
    assert snap["blocks_motion_preparation"] is False
    assert snap["perception_not_ready"] is True


def test_health_ready_profile_authorizes() -> None:
    snap = build_health_snapshot(
        PerceptionInputs(**READY), updated_at="t", profile="HARDWARE_FULL_LAB"
    )
    assert snap["motion_target_ready"] is True
    assert snap["blocks_motion_preparation"] is False
    assert snap["perception_not_ready"] is False


def test_frame_rate_limiter_enforces_period() -> None:
    limiter = FrameRateLimiter(max_fps=10.0)  # periodo 0.1s
    assert limiter.should_process(100.0) is True
    assert limiter.should_process(100.05) is False
    assert limiter.should_process(100.10) is True
    assert limiter.should_process(100.12) is False
    assert limiter.should_process(100.21) is True


def test_package_yolo26_config_defaults_to_external_orbital_rgbd_fail_closed() -> None:
    repo_config = yaml.safe_load(
        (REPO_ROOT / "config/perception/yolo26.yaml").read_text(encoding="utf-8")
    )
    package_config = yaml.safe_load(
        (
            REPO_ROOT / "ros2_ws/src/bridges/perception_bridge/config/yolo26.yaml"
        ).read_text(encoding="utf-8")
    )
    params = package_config["perception_bridge"]["ros__parameters"]

    assert package_config == repo_config

    assert params["topics"] == {
        "image": "/tfg/orbital/color/image_raw",
        "depth": "/tfg/orbital/aligned_depth_to_color/image_raw",
        "camera_info": "/tfg/orbital/color/camera_info",
        "scan": "/scan",
    }
    assert params["frames"] == {
        "camera": "",
        "lidar": "",
        "target": "map",
        "base": "base_link",
    }
    assert params["camera"]["source_mode"] == "external_rgbd_map"
    assert params["camera"]["calibration_manifest"] == ""
    assert params["depth_aligned_to_color"] is True
    assert params["lidar"]["enabled"] is False

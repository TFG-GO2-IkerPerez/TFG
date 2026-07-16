from __future__ import annotations

import json
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
YOLO_CONFIG = ROOT / "config/perception/yolo26.yaml"
CAMERA_CONTRACT = ROOT / "config/lab/primary_camera_contract.yaml"
CAPTURE_TEMPLATE = ROOT / "config/perception/templates/capture_session.yaml"
PHASE_MATRIX = ROOT / "config/hri/project_phase_matrix.json"


def test_yolo26_config_declares_external_d455_as_primary_vision() -> None:
    config = yaml.safe_load(YOLO_CONFIG.read_text(encoding="utf-8"))
    params = config["perception_bridge"]["ros__parameters"]
    contract = yaml.safe_load(CAMERA_CONTRACT.read_text(encoding="utf-8"))

    assert params["topics"] == {
        "image": "/tfg/orbital/color/image_raw",
        "depth": "/tfg/orbital/aligned_depth_to_color/image_raw",
        "camera_info": "/tfg/orbital/color/camera_info",
        "scan": "/scan",
    }
    assert params["lidar"]["enabled"] is False
    assert contract["schema"] == "tfg.perception.operator-camera-contract.v1"
    assert contract["primary_camera"]["default_family"] == "intel_realsense_d455"
    assert (
        contract["primary_camera"]["go2_front_camera_role"]
        == "optional_diagnostics_only"
    )
    assert contract["primary_camera"]["calibration"]["fail_closed"] is True
    assert (
        contract["go2_onboard_lidar"]["external_bbox_laserscan_association"]
        == "prohibited"
    )
    assert (
        contract["go2_onboard_lidar"]["role"] == "local_obstacle_and_safety_authority"
    )


def test_capture_template_and_phase_matrix_keep_go2_camera_diagnostic_only() -> None:
    capture = yaml.safe_load(CAPTURE_TEMPLATE.read_text(encoding="utf-8"))
    matrix = json.loads(PHASE_MATRIX.read_text(encoding="utf-8"))
    phase = next(
        item for item in matrix["phases"] if item["id"] == "F8_real_vision_aruco"
    )

    assert capture["source"]["value"] == "/tfg/orbital/color/image_raw"
    assert capture["camera_contract"]["default_family"] == "intel_realsense_d455"
    assert capture["camera_contract"]["go2_front_camera"] == "optional_diagnostics_only"
    assert "SHA-256" in phase["blocking_condition"]
    assert "diagnostics only" in phase["blocking_condition"]
    assert "never associated" in phase["blocking_condition"]

from __future__ import annotations

import json
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "scripts/orbital_realsense_adapter.sh"
PROFILE = ROOT / "config/lab/orbital_realsense_d455.yaml"
SCHEMA = ROOT / "config/lab/orbital_realsense_calibration.schema.json"
TEMPLATE = ROOT / "config/lab/orbital_realsense_calibration.template.json"


def test_adapter_help_states_private_selector_and_non_actuating_boundary() -> None:
    result = subprocess.run(
        ["bash", str(ADAPTER), "--help"], capture_output=True, text=True, check=False
    )

    assert result.returncode == 0
    assert "TFG_ORBITAL_REALSENSE_SELECTOR" in result.stdout
    assert "TFG_ORBITAL_REALSENSE_PRIVATE_CONFIG" in result.stdout
    assert "movimiento" in result.stdout


def test_adapter_only_launches_official_camera_driver_and_never_topic_publishes() -> (
    None
):
    source = ADAPTER.read_text(encoding="utf-8")

    assert "launch realsense2_camera rs_launch.py" in source
    assert "ros2 topic pub" not in source
    assert "cmd_vel" not in source
    assert "serial_no:='_${selector#_}'" in source
    assert "TFG_ORBITAL_REALSENSE_SELECTOR" in source
    assert not any(
        character.isdigit()
        for character in source.split("serial_no:='_${selector#_}'", 1)[1].split(
            "\n", 1
        )[0]
    )
    assert "exactamente una RealSense D455/D455F" in source
    assert 'selector_mode="single_d455_auto"' in source


def test_d455_profile_isolated_from_yolo_and_enables_aligned_depth() -> None:
    profile = PROFILE.read_text(encoding="utf-8")

    assert "camera_name:" not in profile
    assert "rgb_camera.color_profile: 1280x720x15" in profile
    assert "depth_module.depth_profile: 1280x720x15" in profile
    assert "align_depth.enable: true" in profile
    assert "yolo" not in profile.lower()
    assert "serial_no" not in profile
    source = ADAPTER.read_text(encoding="utf-8")
    assert 'camera_namespace="${TFG_ORBITAL_CAMERA_NAMESPACE:-tfg}"' in source
    assert 'camera_name="${TFG_ORBITAL_CAMERA_NAME:-orbital}"' in source


def test_calibration_manifest_template_is_disabled_and_complete() -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))

    assert set(schema["required"]).issubset(template)
    assert template["enabled"] is False
    assert template["schema"] == "tfg.perception.orbital_camera_calibration.v1"
    assert template["image"]["width"] == 1280
    assert template["image"]["height"] == 720
    assert template["image"]["intrinsics_sha256"] == "UNSET"
    assert (
        schema["properties"]["image"]["properties"]["intrinsics_sha256"]["anyOf"][1][
            "pattern"
        ]
        == "^[a-f0-9]{64}$"
    )
    assert set(template["camera"]) == {"alias", "frame_id"}
    assert set(template["map"]["map_T_camera"]) == {"translation_m", "rotation_xyzw"}
    assert set(template["validation"]) == {
        "calibrated_at",
        "reprojection_rmse_px",
        "position_rmse_m",
        "valid_polygon_px",
        "depth_range_m",
    }
    assert "serial" not in json.dumps(template).lower()

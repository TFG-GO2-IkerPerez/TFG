from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

import pytest

from perception_bridge.orbital_aruco_pose import OrbitalArucoPoseError
from perception_bridge.orbital_aruco_base_pose_node import (
    _health_payload,
    load_orbital_aruco_panel_config,
    rotation_matrix_to_quaternion,
    validate_output_base_frame,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
RUNNER = REPO_ROOT / "scripts" / "run_orbital_aruco_base_pose.sh"
YOLO_RUNNER = REPO_ROOT / "scripts" / "run_yolo26_perception.sh"


def _panel_payload(*, base_frame: str = "go2_orbital_base") -> dict[str, object]:
    return {
        "schema": "tfg.perception.orbital_aruco_panel.v1",
        "enabled": True,
        "map_frame": "map",
        "camera_frame": "orbital_color_optical_frame",
        "base_frame": base_frame,
        "markers": [
            {
                "id": 23,
                "marker_size_m": 0.08,
                "marker_T_base": {
                    "translation_m": [0.0, 0.0, 0.0],
                    "rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
                },
            },
            {
                "id": 32,
                "marker_size_m": 0.08,
                "marker_T_base": {
                    "translation_m": [0.08, 0.0, 0.0],
                    "rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
                },
            },
        ],
    }


def test_load_panel_config_requires_an_enabled_measured_json(tmp_path: Path) -> None:
    path = tmp_path / "panel.json"
    path.write_text(json.dumps(_panel_payload()), encoding="utf-8")

    panel = load_orbital_aruco_panel_config(path)

    assert panel.map_frame == "map"
    assert panel.camera_frame == "orbital_color_optical_frame"
    assert panel.base_frame == "go2_orbital_base"
    assert panel.marker_by_id(23) is not None


def test_output_frame_cannot_silently_replace_the_vendor_base() -> None:
    assert validate_output_base_frame("go2_orbital_base") == "go2_orbital_base"
    with pytest.raises(OrbitalArucoPoseError, match="vendor base"):
        validate_output_base_frame("base_link")
    assert (
        validate_output_base_frame("base_link", allow_vendor_base_frame=True)
        == "base_link"
    )


def test_rotation_matrix_and_health_keep_non_actuating_contract() -> None:
    quaternion = rotation_matrix_to_quaternion(
        ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0))
    )
    assert quaternion[0] == pytest.approx(0.70710678)
    assert quaternion[1] == pytest.approx(0.0)
    assert quaternion[2] == pytest.approx(0.0)
    assert quaternion[3] == pytest.approx(0.70710678)

    panel = load_orbital_aruco_panel_config_from_payload(_panel_payload())
    health = _health_payload(
        panel=panel,
        available=True,
        fresh=True,
        age_s=0.1,
        reason="fresh consensus",
        marker_ids=(23, 32),
        candidate_count=2,
        translation_spread_m=0.01,
        rotation_spread_deg=0.5,
    )
    assert health["motion_authority"] == "none"
    assert health["candidate_base_frame"] == "go2_orbital_base"


def test_runner_dry_run_validates_geometry_without_starting_ros(tmp_path: Path) -> None:
    path = tmp_path / "panel.json"
    path.write_text(json.dumps(_panel_payload()), encoding="utf-8")
    environment = {
        **os.environ,
        "PYTHONPATH": str(REPO_ROOT / "ros2_ws/src/bridges/perception_bridge"),
    }

    result = subprocess.run(
        [str(RUNNER), "--config", str(path), "--dry-run"],
        cwd=REPO_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "Panel ArUco valido para candidato read-only" in result.stdout
    assert "no se inicio ROS" in result.stdout


def test_node_source_excludes_actuator_and_navigation_clients() -> None:
    source = (
        REPO_ROOT
        / "ros2_ws/src/bridges/perception_bridge/perception_bridge/orbital_aruco_base_pose_node.py"
    ).read_text(encoding="utf-8")

    assert "create_client(" not in source
    assert "ActionClient(" not in source
    assert "cmd_vel" not in source
    assert "go2_command_bridge" not in source


def test_yolo_runner_rejects_orbital_candidate_without_its_health_topic() -> None:
    result = subprocess.run(
        [
            str(YOLO_RUNNER),
            "--profile",
            "HARDWARE_SAFE_LAB",
            "--base-frame",
            "go2_orbital_base",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2
    assert "robot-pose-health-topic" in result.stderr


def load_orbital_aruco_panel_config_from_payload(payload: dict[str, object]):
    from perception_bridge.orbital_aruco_pose import parse_orbital_aruco_panel_config

    return parse_orbital_aruco_panel_config(payload)

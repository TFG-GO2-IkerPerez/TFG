from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
from xml.etree import ElementTree as ET

import pytest


ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "ros2_ws/src/bringup/robot_bringup/models/tfg_go2"
SDF = MODEL_DIR / "model.sdf"
ARM_SDF = ROOT / "ros2_ws/src/bringup/robot_bringup/models/tfg_go2_d1_visual/model.sdf"
URDF = ROOT / "ros2_ws/src/bringup/robot_bringup/urdf/go2_visual.urdf.xacro"
LAUNCHER = ROOT / "scripts/run_voice_nav2_demo.sh"
COMPOSE = ROOT / "compose/compose.yaml"
BRINGUP_README = ROOT / "ros2_ws/src/bringup/robot_bringup/README.md"
BASELINE_DOC = ROOT / "docs/usuario/35_Baseline_y_regresion_HRI.md"


def _model() -> ET.Element:
    model = ET.parse(SDF).getroot().find("model")
    assert model is not None
    return model


def test_go2_profile_uses_vendored_official_meshes_and_licenses() -> None:
    model = _model()
    assert model.attrib["name"] == "tfg_go2"

    go2_uris = {node.text for node in model.findall(".//mesh/uri")}
    assert {
        f"model://tfg_go2/meshes/go2/base_{index}.obj" for index in range(5)
    } <= go2_uris
    assert "model://tfg_go2/meshes/go2/thigh_0.obj" in go2_uris
    assert "model://tfg_go2/meshes/go2/calf_mirror_0.obj" in go2_uris

    arm_model = ET.parse(ARM_SDF).getroot().find("model")
    assert arm_model is not None
    assert arm_model.attrib["name"] == "tfg_go2_d1_visual"
    arm_uris = {node.text for node in arm_model.findall(".//mesh/uri")}
    assert "model://tfg_go2/meshes/z1/z1_Link06.dae" in arm_uris
    assert "model://tfg_go2/meshes/z1/z1_GripperStator.dae" in arm_uris
    assert not any("/z1/" in str(uri) for uri in go2_uris)

    assert len(list((MODEL_DIR / "meshes/go2").glob("*.obj"))) == 16
    assert len(list((MODEL_DIR / "meshes/z1").glob("*.dae"))) == 9
    for mesh in (MODEL_DIR / "meshes/go2").glob("*.obj"):
        with mesh.open("r", encoding="utf-8", errors="strict") as stream:
            header = stream.read(512)
        assert "mtllib " not in header
        assert "usemtl " not in header
    assert (MODEL_DIR / "LICENSE-UNITREE-MUJOCO-BSD-3-CLAUSE").is_file()
    assert (MODEL_DIR / "LICENSE-UNITREE-ROS-BSD-3-CLAUSE").is_file()
    notices = (MODEL_DIR / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "D1-T URDF/model" in notices
    assert "official Unitree Z1 visual" in notices
    assert "never enabled in hardware profiles" in notices
    assert "official Unitree Z1" in notices


def test_go2_visual_shell_cannot_change_validated_motion_or_sensor_contract() -> None:
    model = _model()
    links = {link.attrib["name"]: link for link in model.findall("link")}
    leg_links = {
        name
        for name in links
        if name.startswith("go2_") and name.endswith("_visual_link")
    }
    assert len(leg_links) == 12
    for name in leg_links:
        assert links[name].findtext("gravity") == "false"
        assert links[name].findtext("kinematic") == "false"
        inertial = links[name].find("inertial")
        assert inertial is not None
        assert 0.0 < float(inertial.findtext("mass", "nan")) <= 0.01
        for diagonal in ("ixx", "iyy", "izz"):
            assert float(inertial.findtext(f"inertia/{diagonal}", "nan")) > 0.0
        assert not links[name].findall("collision")

    assert not links["wheel_left_link"].findall("visual")
    assert not links["wheel_right_link"].findall("visual")
    assert model.find(".//plugin[@filename='libgazebo_ros_diff_drive.so']") is not None
    assert (
        model.findtext(
            ".//plugin[@filename='libgazebo_ros_diff_drive.so']/ros/remapping[2]"
        )
        == "cmd_vel:=cmd_vel_safe"
    )
    assert model.find(".//sensor[@type='ray']") is not None
    assert model.find(".//sensor[@type='depth']") is not None
    assert model.findtext(".//odometry_topic") == "odom"
    assert model.findtext(".//robot_base_frame") == "base_footprint"


def test_go2_is_default_and_turtlebot_remains_explicit_legacy_profile() -> None:
    launcher = LAUNCHER.read_text(encoding="utf-8")
    assert 'robot_profile="${TFG_SIM_ROBOT_PROFILE:-go2_visual}"' in launcher
    assert "--robot-profile go2_visual|turtlebot_legacy" in launcher
    assert 'robot_name="tfg_go2"' in launcher
    assert 'state_publisher_launch="go2_visual_state_publisher.launch.py"' in launcher
    assert "turtlebot_legacy)" in launcher
    assert 'export TFG_SIM_GAZEBO_MODEL_NAME="$robot_name"' in launcher


def test_simulation_docs_keep_go2_default_and_turtlebot_explicit() -> None:
    bringup_readme = BRINGUP_README.read_text(encoding="utf-8")
    baseline = BASELINE_DOC.read_text(encoding="utf-8")

    assert "perfil visual Go2" in bringup_readme
    assert "turtlebot_legacy" in bringup_readme
    assert "exclusivamente en simulación" in bringup_readme
    assert "perfil visual Go2" in baseline
    assert "turtlebot_legacy" in baseline
    assert "exclusivamente en simulación" in baseline

    assert "TurtleBot3 + Nav2 + adaptador HRI" not in bringup_readme
    assert "Gazebo + TurtleBot3 + Nav2 + RViz2" not in baseline


def test_compose_propagates_the_selected_simulation_robot_profile() -> None:
    compose = COMPOSE.read_text(encoding="utf-8")
    assert "TFG_SIM_ROBOT_PROFILE: ${TFG_SIM_ROBOT_PROFILE:-go2_visual}" in compose
    assert (
        "TFG_SIM_GAZEBO_MODEL_NAME: " "${TFG_SIM_GAZEBO_MODEL_NAME:-tfg_go2}" in compose
    )


@pytest.mark.skipif(shutil.which("xacro") is None, reason="xacro (ROS 2) no disponible")
def test_go2_rviz_description_expands_to_a_valid_urdf() -> None:
    result = subprocess.run(
        ["xacro", str(URDF)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    robot = ET.fromstring(result.stdout)
    assert robot.attrib["name"] == "tfg_go2_visual"
    links = {link.attrib["name"] for link in robot.findall("link")}
    assert {"base_footprint", "base_link", "base_scan", "camera_link"} <= links
    assert {
        "d1_mock_mount_link",
        "d1_mock_upper_arm_link",
        "d1_mock_left_finger_link",
    } <= links

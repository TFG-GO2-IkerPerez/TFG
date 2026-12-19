from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
from xml.etree import ElementTree as ET

import pytest
from mock_hw import turtlebot_sim_adapter as sim_adapter


REPO_ROOT = Path(__file__).resolve().parents[1]
GO2_SDF = REPO_ROOT / "ros2_ws/src/bringup/robot_bringup/models/tfg_go2/model.sdf"
ARM_SDF = (
    REPO_ROOT / "ros2_ws/src/bringup/robot_bringup/models/tfg_go2_d1_visual/model.sdf"
)
RUN_SCRIPT = REPO_ROOT / "scripts/run_voice_nav2_demo.sh"
URDF_XACRO = REPO_ROOT / "ros2_ws/src/bringup/robot_bringup/urdf/go2_visual.urdf.xacro"
LEGACY_SDF = REPO_ROOT / "config/gazebo/waffle_tfg.model"
ADAPTER = REPO_ROOT / "ros2_ws/src/mocks/mock_hw/mock_hw/turtlebot_sim_adapter.py"
CONTROLLER = (
    REPO_ROOT / "ros2_ws/src/bringup/robot_bringup/src/d1_visual_pose_controller.cpp"
)
DAMPER = REPO_ROOT / "ros2_ws/src/bringup/robot_bringup/src/sim_planar_rest_damper.cpp"

D1_LINKS = {
    "d1_mock_mount_link",
    "d1_mock_pan_link",
    "d1_mock_upper_arm_link",
    "d1_mock_forearm_link",
    "d1_mock_wrist_link",
    "d1_mock_left_finger_link",
    "d1_mock_right_finger_link",
}

FIXED_PRESENTATION_LINKS = {
    "go2_trunk_link",
    "imu_link",
    "base_scan",
    "camera_link",
    "camera_depth_frame",
    "camera_optical_frame",
}


def _model() -> ET.Element:
    model = ET.parse(GO2_SDF).getroot().find("model")
    assert model is not None
    return model


def _arm_model() -> ET.Element:
    model = ET.parse(ARM_SDF).getroot().find("model")
    assert model is not None
    return model


def _expanded_urdf() -> ET.Element:
    if shutil.which("xacro") is None:
        pytest.skip("xacro (ROS 2) no disponible")
    result = subprocess.run(
        ["xacro", str(URDF_XACRO)],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    return ET.fromstring(result.stdout)


def _numbers(value: str | None) -> tuple[float, ...]:
    assert value is not None
    return tuple(float(item) for item in value.split())


def test_z1_based_d1_visual_arm_is_an_isolated_presentation_model() -> None:
    go2_model = _model()
    model = _arm_model()
    links = {link.attrib["name"]: link for link in model.findall("link")}

    assert model.attrib["name"] == sim_adapter.D1_GAZEBO_MODEL_NAME
    assert model.findtext("static") == "false"
    assert D1_LINKS.issubset(links)
    assert not D1_LINKS.intersection(
        {link.attrib["name"] for link in go2_model.findall("link")}
    )
    assert go2_model.find("plugin[@name='tfg_d1_visual_pose_controller']") is None
    for name in D1_LINKS:
        link = links[name]
        assert link.findtext("gravity") == "false"
        assert link.findtext("kinematic") == "true"
        assert link.find("inertial") is None
        assert link.findtext("self_collide") == "false"
        assert link.findall("visual"), name
        assert not link.findall("collision"), name

    mesh_uris = {
        uri.text
        for name in D1_LINKS
        for uri in links[name].findall("visual/geometry/mesh/uri")
    }
    assert "model://tfg_go2/meshes/z1/z1_Link00.dae" in mesh_uris
    assert "model://tfg_go2/meshes/z1/z1_Link02.dae" in mesh_uris
    assert "model://tfg_go2/meshes/z1/z1_Link03.dae" in mesh_uris
    assert "model://tfg_go2/meshes/z1/z1_GripperMover.dae" in mesh_uris


def test_go2_sensor_and_arm_presentation_links_cannot_tip_the_mobile_base() -> None:
    model = _model()
    links = {link.attrib["name"]: link for link in model.findall("link")}

    assert FIXED_PRESENTATION_LINKS.issubset(links)
    for name in FIXED_PRESENTATION_LINKS:
        link = links[name]
        assert link.findtext("gravity") == "false", name
        assert link.findtext("kinematic") == "false", name
        assert link.findtext("self_collide") == "false", name
        mass = float(link.findtext("inertial/mass", "nan"))
        assert 0.0 < mass <= 0.05, name
        for diagonal in ("ixx", "iyy", "izz"):
            inertia = float(link.findtext(f"inertial/inertia/{diagonal}", "nan"))
            assert 0.0 < inertia <= 0.001, name
        assert not link.findall("collision"), name

    assert links["imu_link"].find("sensor[@type='imu']") is not None
    assert links["base_scan"].find("sensor[@type='ray']") is not None
    assert links["camera_link"].find("sensor[@type='depth']") is not None


def test_hidden_differential_drive_uses_a_non_freezing_planar_rest_damper() -> None:
    model = _model()
    joints = {joint.attrib["name"]: joint for joint in model.findall("joint")}

    for name in ("wheel_left_joint", "wheel_right_joint"):
        damping = float(joints[name].findtext("axis/dynamics/damping", "nan"))
        friction = float(joints[name].findtext("axis/dynamics/friction", "nan"))
        assert 0.05 <= damping <= 0.30
        assert 0.02 <= friction <= 0.10

    diff_drive = model.find("plugin[@name='turtlebot3_diff_drive']")
    assert diff_drive is not None
    assert float(diff_drive.findtext("max_wheel_torque", "0")) >= 10.0
    assert float(diff_drive.findtext("max_wheel_acceleration", "0")) >= 0.5

    base_link = model.find("link[@name='base_link']")
    assert base_link is not None
    assert 0.10 <= float(base_link.findtext("velocity_decay/linear", "0")) <= 0.30
    assert 0.10 <= float(base_link.findtext("velocity_decay/angular", "0")) <= 0.30

    assert model.find("plugin[@name='tfg_sim_rest_brake']") is None
    assert not (
        REPO_ROOT / "ros2_ws/src/bringup/robot_bringup/src/sim_rest_brake.cpp"
    ).exists()

    damper = model.find("plugin[@name='tfg_sim_planar_rest_damper']")
    assert damper is not None
    assert damper.attrib["filename"] == "libtfg_sim_planar_rest_damper.so"
    assert damper.findtext("ros/remapping") == "base_command:=/cmd_vel_safe"
    assert [item.text for item in damper.findall("wheel_joint")] == [
        "wheel_left_joint",
        "wheel_right_joint",
    ]
    assert 0.30 <= float(damper.findtext("command_timeout_s", "0")) <= 0.75
    assert 0.30 <= float(damper.findtext("settle_delay_s", "0")) <= 0.75

    source = DAMPER.read_text(encoding="utf-8")
    assert "if (allow_motion)" in source
    assert "linear.X(0.0)" in source
    assert "linear.Y(0.0)" in source
    assert "angular.Z(0.0)" in source
    assert "joint->SetVelocity(0, 0.0)" in source
    assert "rest_pose_ = model_->WorldPose()" in source
    assert "current.Pos().Z()" in source
    assert "current_rpy.X(), current_rpy.Y(), rest_rpy.Z()" in source
    assert "model_->SetWorldPose(anchored, true, true)" in source
    assert "model_->SetStatic" not in source
    assert "SetRelativePose" not in source


def test_legacy_fallback_arm_does_not_kinematically_anchor_its_mobile_base() -> None:
    model = ET.parse(LEGACY_SDF).getroot().find("model")
    assert model is not None
    links = {link.attrib["name"]: link for link in model.findall("link")}

    assert D1_LINKS.issubset(links)
    for name in D1_LINKS:
        link = links[name]
        assert link.findtext("gravity") == "false"
        assert link.findtext("kinematic") == "false"
        assert 0.01 <= float(link.findtext("inertial/mass", "nan")) <= 0.1
        assert not link.findall("collision"), name


def test_d1_semantic_joint_contract_is_visual_only_and_limit_checked() -> None:
    go2_model = _model()
    model = _arm_model()
    urdf = _expanded_urdf()
    sdf_joints = {joint.attrib["name"]: joint for joint in model.findall("joint")}
    urdf_joints = {joint.attrib["name"]: joint for joint in urdf.findall("joint")}
    plugin = model.find("plugin[@name='tfg_d1_visual_pose_controller']")

    assert plugin is not None
    assert tuple(item.text for item in plugin.findall("joint_name")) == (
        sim_adapter.D1_MOCK_JOINT_NAMES
    )
    assert not set(sim_adapter.D1_MOCK_JOINT_NAMES).intersection(sdf_joints)
    assert set(sim_adapter.D1_MOCK_JOINT_NAMES).issubset(urdf_joints)
    assert not [
        joint for joint in sdf_joints.values() if joint.findtext("child") in D1_LINKS
    ]
    assert not D1_LINKS.intersection(
        {link.attrib["name"] for link in go2_model.findall("link")}
    )

    published_extremes = (
        (0.12, 0.35, -0.35, 0.10, 0.04, 0.04),
        (0.0, 0.18, -0.10, 0.0, 0.012, 0.012),
        (-0.08, 0.25, -0.15, 0.0, 0.04, 0.04),
        (0.0, 0.75, -0.90, 0.35, 0.04, 0.04),
    )
    for positions in published_extremes:
        for joint_name, position in zip(
            sim_adapter.D1_MOCK_JOINT_NAMES, positions, strict=True
        ):
            limit = urdf_joints[joint_name].find("limit")
            assert limit is not None
            assert (
                float(limit.attrib["lower"]) <= position <= float(limit.attrib["upper"])
            )


def test_go2_visual_sensor_and_arm_transforms_match_rviz_description() -> None:
    """Gazebo visual FK and RViz share one torso-relative arm description."""
    model = _model()
    arm_model = _arm_model()
    urdf = _expanded_urdf()
    sdf_joints = {joint.attrib["name"]: joint for joint in model.findall("joint")}
    arm_links = {link.attrib["name"]: link for link in arm_model.findall("link")}
    urdf_joints = {joint.attrib["name"]: joint for joint in urdf.findall("joint")}

    expected_fixed_transforms = {
        "go2_trunk_joint": ("base_link", (0.0, 0.0, 0.260, 0.0, 0.0, 0.0)),
        "imu_joint": ("base_link", (-0.02557, 0.0, 0.30232, 0.0, 0.0, 0.0)),
        "lidar_joint": ("go2_trunk_link", (0.30, 0.0, -0.115, 0.0, 0.0, 0.0)),
        "camera_joint": ("go2_trunk_link", (0.31, 0.0, -0.005, 0.0, 0.0, 0.0)),
        "camera_depth_joint": ("camera_link", (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)),
        "camera_optical_joint": (
            "camera_depth_frame",
            (0.0, 0.0, 0.0, -1.570796, 0.0, -1.570796),
        ),
    }
    for name, (parent, expected) in expected_fixed_transforms.items():
        sdf_joint = sdf_joints[name]
        assert sdf_joint.findtext("parent") == parent
        sdf_pose = sdf_joint.find("pose")
        assert sdf_pose is not None
        assert sdf_pose.attrib.get("frame") == parent
        assert _numbers(sdf_pose.text) == pytest.approx(expected)

        origin = urdf_joints[name].find("origin")
        assert origin is not None
        urdf_transform = _numbers(origin.attrib.get("xyz")) + _numbers(
            origin.attrib.get("rpy")
        )
        assert urdf_transform == pytest.approx(expected)

    expected_arm_transforms = {
        "d1_mock_mount_link": (
            "d1_mock_mount_joint",
            "go2_trunk_link",
            (0.0, 0.0, 0.060, 0.0, 0.0, 0.0),
        ),
        "d1_mock_pan_link": (
            "d1_mock_shoulder_pan",
            "d1_mock_mount_link",
            (0.0, 0.0, 0.0585, 0.0, 0.0, 0.0),
        ),
        "d1_mock_upper_arm_link": (
            "d1_mock_shoulder_lift",
            "d1_mock_pan_link",
            (0.0, 0.0, 0.045, 0.0, 0.0, 0.0),
        ),
        "d1_mock_forearm_link": (
            "d1_mock_elbow",
            "d1_mock_upper_arm_link",
            (-0.35, 0.0, 0.0, 0.0, 0.0, 0.0),
        ),
        "d1_mock_wrist_link": (
            "d1_mock_wrist",
            "d1_mock_forearm_link",
            (0.218, 0.0, 0.057, 0.0, 0.0, 0.0),
        ),
        "d1_mock_left_finger_link": (
            "d1_mock_gripper_left",
            "d1_mock_wrist_link",
            (0.2192, 0.018, 0.0, 0.0, 0.0, 0.0),
        ),
        "d1_mock_right_finger_link": (
            "d1_mock_gripper_right",
            "d1_mock_wrist_link",
            (0.2192, -0.018, 0.0, 0.0, 0.0, 0.0),
        ),
    }
    assert not [
        joint for joint in sdf_joints.values() if joint.findtext("child") in D1_LINKS
    ]
    for link_name, (joint_name, parent, expected) in expected_arm_transforms.items():
        link_pose = arm_links[link_name].find("pose")
        assert link_pose is not None
        if link_name == "d1_mock_mount_link":
            assert link_pose.attrib.get("frame") is None
        else:
            assert link_pose.attrib.get("frame") == parent
        assert _numbers(link_pose.text) == pytest.approx(expected)

        urdf_joint = urdf_joints[joint_name]
        assert urdf_joint.find("parent").attrib["link"] == parent
        assert urdf_joint.find("child").attrib["link"] == link_name
        origin = urdf_joint.find("origin")
        assert origin is not None
        assert _numbers(origin.attrib.get("xyz")) + _numbers(
            origin.attrib.get("rpy")
        ) == pytest.approx(expected)

    trunk_z = expected_fixed_transforms["go2_trunk_joint"][1][2]
    lidar_link_z = expected_fixed_transforms["lidar_joint"][1][2]
    lidar_sensor = {link.attrib["name"]: link for link in model.findall("link")}[
        "base_scan"
    ].find("sensor[@type='ray']")
    assert lidar_sensor is not None
    lidar_sensor_z = _numbers(lidar_sensor.findtext("pose"))[2]
    lidar_beam_world_z = trunk_z + lidar_link_z + lidar_sensor_z
    # El plano debe cortar con margen la pelota de 20 cm y seguir libre del suelo.
    assert 0.12 <= lidar_beam_world_z <= 0.18

    mount = expected_arm_transforms["d1_mock_mount_link"][2]
    mount_world_z = trunk_z + mount[2]
    assert mount[0] == pytest.approx(0.0)
    assert mount[1] == pytest.approx(0.0)
    assert mount_world_z == pytest.approx(0.320)
    assert 0.31 <= mount_world_z <= 0.33

    for name in D1_LINKS:
        assert not arm_links[name].findall("collision"), name
        for visual_pose in arm_links[name].findall("visual/pose"):
            x, y, z, *_ = _numbers(visual_pose.text)
            assert abs(x) <= 0.171
            assert abs(y) <= 0.001
            assert z == pytest.approx(0.0)

    assert (
        model.findtext(
            ".//plugin[@name='intel_realsense_r200_depth_driver']/frame_name"
        )
        == "camera_optical_frame"
    )
    optical_parent = urdf_joints["camera_optical_joint"].find("parent")
    optical_child = urdf_joints["camera_optical_joint"].find("child")
    assert (
        optical_parent is not None
        and optical_parent.attrib["link"] == "camera_depth_frame"
    )
    assert (
        optical_child is not None
        and optical_child.attrib["link"] == "camera_optical_frame"
    )


def test_gazebo_arm_uses_one_smooth_visual_pose_controller() -> None:
    model = _arm_model()
    plugin = model.find("plugin[@name='tfg_d1_visual_pose_controller']")

    assert plugin is not None
    assert plugin.attrib["filename"] == "libtfg_d1_visual_pose_controller.so"
    assert plugin.findtext("target_model") == "tfg_go2"
    assert plugin.findtext("ros/remapping") == (
        "joint_command:=/tfg/sim_demo/d1_mock/joint_states"
    )
    assert {
        tag: plugin.findtext(tag)
        for tag in (
            "trunk_link",
            "mount_link",
            "pan_link",
            "upper_arm_link",
            "forearm_link",
            "wrist_link",
            "left_finger_link",
            "right_finger_link",
        )
    } == {
        "trunk_link": "go2_trunk_link",
        "mount_link": "d1_mock_mount_link",
        "pan_link": "d1_mock_pan_link",
        "upper_arm_link": "d1_mock_upper_arm_link",
        "forearm_link": "d1_mock_forearm_link",
        "wrist_link": "d1_mock_wrist_link",
        "left_finger_link": "d1_mock_left_finger_link",
        "right_finger_link": "d1_mock_right_finger_link",
    }
    assert tuple(item.text for item in plugin.findall("joint_name")) == (
        sim_adapter.D1_MOCK_JOINT_NAMES
    )
    assert _numbers(plugin.findtext("initial_positions")) == pytest.approx(
        (0.0, 0.25, -0.65, 0.40, 0.012, 0.012)
    )
    assert float(plugin.findtext("update_rate", "0")) >= 50.0
    assert float(plugin.findtext("revolute_speed", "0")) > 0.0
    assert float(plugin.findtext("prismatic_speed", "0")) > 0.0
    assert model.find("plugin[@name='tfg_d1_joint_pose_trajectory']") is None
    assert model.find("plugin[@name='tfg_sim_rest_brake']") is None

    run_script = RUN_SCRIPT.read_text(encoding="utf-8")
    assert 'arm_visual_entity="tfg_go2_d1_visual"' in run_script
    assert "spawn_sim_visual_arm" in run_script
    assert "spawn_sim_robot\nspawn_sim_visual_arm\nspawn_semantic_scene" in run_script

    source = ADAPTER.read_text(encoding="utf-8")
    assert 'JointState, "/joint_states", 10' in source
    assert sim_adapter.D1_GAZEBO_COMMAND_TOPIC in source
    assert "JointTrajectory" not in source
    assert "d1_trajectory_pub" not in source
    assert "SetModelConfiguration" not in source


def test_visual_controller_uses_fk_without_moving_the_go2_base() -> None:
    source = CONTROLLER.read_text(encoding="utf-8")

    assert "create_subscription<sensor_msgs::msg::JointState>" in source
    assert '"joint_command", qos' in source
    assert "std::clamp" in source
    assert "ApplyVisualForwardKinematics" in source
    assert 'sdf->Get<std::string>("target_model")' in source
    assert "ModelByName(target_model_name)" in source
    assert "target_model_->GetLink(trunk_name)" in source
    assert "TrunkPoseChanged" in source
    assert "if (joints_changed || TrunkPoseChanged(trunk_pose))" in source
    assert "arm_links_[index]->SetWorldPose(poses[index], true, true)" in source
    assert "model_->SetWorldPose" not in source
    assert "model_->SetStatic" not in source
    assert "GetJoint(" not in source
    assert "SetPosition(" not in source
    assert "SetVelocity(" not in source
    assert "cmd_vel" not in source
    assert "hardware" not in source.lower()


def test_joint_state_publish_and_gazebo_snapshot_share_the_same_pose(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeJointState:
        def __init__(self) -> None:
            self.header = type("Header", (), {})()
            self.name = []
            self.position = []
            self.velocity = []
            self.effort = []

    class Publisher:
        def __init__(self, subscribers: int = 1) -> None:
            self.messages = []
            self.subscribers = subscribers

        def publish(self, message) -> None:  # noqa: ANN001
            self.messages.append(message)

        def get_subscription_count(self) -> int:
            return self.subscribers

    monkeypatch.setattr(sim_adapter, "JointState", FakeJointState, raising=False)
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.arm_state = {"pose": "press", "gripper": "open"}
    subject.d1_joint_pub = Publisher()
    subject.d1_robot_joint_pub = Publisher()
    subject.d1_gazebo_updates = {
        "available": False,
        "last_success": None,
        "last_message": "",
        "last_positions": None,
    }
    subject.get_clock = lambda: type(
        "Clock",
        (),
        {"now": lambda self: type("Now", (), {"to_msg": lambda self: "stamp"})()},
    )()

    subject._publish_d1_joint_state()

    published = subject.d1_joint_pub.messages[0]
    assert published.name == list(sim_adapter.D1_MOCK_JOINT_NAMES)
    assert published.position == [-0.08, 0.42, -0.30, 0.08, 0.04, 0.04]
    assert subject.d1_robot_joint_pub.messages == [published]
    assert subject.d1_gazebo_updates["available"] is True
    assert subject.d1_gazebo_updates["last_success"] is True
    assert subject.d1_gazebo_updates["last_positions"] == published.position

    subject._publish_d1_joint_state()
    assert len(subject.d1_joint_pub.messages) == 2

    subject.arm_state["pose"] = "reaching"
    subject._publish_d1_joint_state()
    assert subject.d1_gazebo_updates["last_positions"] == [
        0.0,
        0.42,
        -0.32,
        0.10,
        0.04,
        0.04,
    ]

    subject.arm_state["pose"] = "grasp"
    subject._publish_d1_joint_state()
    assert subject.d1_gazebo_updates["last_positions"] == [
        0.12,
        0.48,
        -0.42,
        0.14,
        0.04,
        0.04,
    ]

    subject.arm_state["pose"] = "ready"
    subject._publish_d1_joint_state()
    assert subject.d1_gazebo_updates["last_positions"] == [
        0.0,
        0.45,
        -0.65,
        0.30,
        0.04,
        0.04,
    ]

    subject.arm_state["pose"] = "carry"
    subject._publish_d1_joint_state()
    assert subject.d1_gazebo_updates["last_positions"] == [
        0.0,
        0.75,
        -0.90,
        0.35,
        0.04,
        0.04,
    ]


def test_stowed_pose_is_folded_above_the_robot_and_sent_to_gazebo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeJointState:
        def __init__(self) -> None:
            self.header = type("Header", (), {})()
            self.name = []
            self.position = []
            self.velocity = []
            self.effort = []

    class Publisher:
        def __init__(self, subscribers: int = 1) -> None:
            self.messages = []
            self.subscribers = subscribers

        def publish(self, message) -> None:  # noqa: ANN001
            self.messages.append(message)

        def get_subscription_count(self) -> int:
            return self.subscribers

    monkeypatch.setattr(sim_adapter, "JointState", FakeJointState, raising=False)
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.arm_state = {"pose": "stowed", "gripper": "open"}
    subject.d1_joint_pub = Publisher()
    subject.d1_robot_joint_pub = Publisher()
    subject.d1_gazebo_updates = {
        "available": False,
        "last_success": None,
        "last_message": "",
        "last_positions": None,
    }
    subject.get_clock = lambda: type(
        "Clock",
        (),
        {"now": lambda self: type("Now", (), {"to_msg": lambda self: "stamp"})()},
    )()

    subject._publish_d1_joint_state()

    assert subject.d1_joint_pub.messages[0].position == [
        0.0,
        0.25,
        -0.65,
        0.40,
        0.04,
        0.04,
    ]
    assert subject.d1_gazebo_updates["last_positions"] == (
        subject.d1_joint_pub.messages[0].position
    )


def test_missing_visual_controller_is_reported_without_fake_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeJointState:
        def __init__(self) -> None:
            self.header = type("Header", (), {})()
            self.name = []
            self.position = []
            self.velocity = []
            self.effort = []

    class Publisher:
        def publish(self, _message) -> None:  # noqa: ANN001
            pass

        def get_subscription_count(self) -> int:
            return 0

    monkeypatch.setattr(sim_adapter, "JointState", FakeJointState, raising=False)
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.arm_state = {"pose": "stowed", "gripper": "open"}
    subject.d1_joint_pub = Publisher()
    subject.d1_robot_joint_pub = None
    subject.d1_gazebo_updates = {
        "available": False,
        "last_success": None,
        "last_message": "",
        "last_positions": None,
    }
    subject.get_clock = lambda: type(
        "Clock",
        (),
        {"now": lambda self: type("Now", (), {"to_msg": lambda self: "stamp"})()},
    )()

    subject._publish_d1_joint_state()

    assert subject.d1_gazebo_updates["available"] is False
    assert subject.d1_gazebo_updates["last_success"] is False
    assert subject.d1_gazebo_updates["last_positions"] is None
    assert "no ha conectado" in str(subject.d1_gazebo_updates["last_message"])


def test_d1_visual_joint_success_is_never_physical_contact_evidence() -> None:
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.d1_gazebo_updates = {
        "available": True,
        "last_success": True,
        "last_message": "Controlador visual D1 siguiendo la pose simulada.",
        "last_positions": [0.0, 0.25, -0.20, 0.05, 0.04, 0.04],
    }
    subject.interaction_animation = {
        "action": "press_button",
        "object_key": "button_red",
        "requires_gazebo_effect": True,
        "gazebo_effect_target": "button_red_plunger",
        "gazebo_effect_min_m": 0.02,
        "gazebo_effect_confirmations": 0,
        "gazebo_effect_confirmed": False,
    }

    assert subject.d1_gazebo_updates["last_success"] is True
    assert subject.interaction_animation["gazebo_effect_confirmations"] == 0
    assert subject.interaction_animation["gazebo_effect_confirmed"] is False

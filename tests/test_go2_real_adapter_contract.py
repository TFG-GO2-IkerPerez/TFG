from __future__ import annotations

import json
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = REPO_ROOT / "config/lab/go2_real_adapter_contract.json"
MICRO_AREA_PATH = REPO_ROOT / "config/lab/go2_lab_micro_area.yaml"
RUNTIME_PATH = REPO_ROOT / "ros2_ws/src/core/task_manager/task_manager/runtime.py"
ROS_COMPLETION_ADAPTER_PATH = (
    REPO_ROOT / "ros2_ws/src/core/task_manager/task_manager/ros_physical_completion.py"
)


def load_contract() -> dict[str, object]:
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def load_micro_area() -> dict[str, object]:
    return yaml.safe_load(MICRO_AREA_PATH.read_text(encoding="utf-8"))


def test_go2_real_adapter_contract_keeps_d1_simulation_only() -> None:
    contract = load_contract()
    assert contract["version"] == "2026.07.go2-real-adapter-contract-v7"
    assert contract["status"] == "IMPLEMENTED_GATED_ADAPTER"
    assert contract["default_policy"]["publish_control"] is False
    assert contract["profiles"]["HARDWARE_SAFE_LAB"]["control_publish"] is False
    assert (
        contract["profiles"]["HARDWARE_SAFE_LAB"]["canonical_target_profile"]
        == "HARDWARE_SAFE_LAB"
    )
    assert contract["profiles"]["HARDWARE_SAFE_LAB"]["actuating"] is False
    assert (
        contract["profiles"]["HARDWARE_MICRO_LAB"]["enabled_by"]
        == "TFG_GO2_REAL_MOTION_ENABLE=1"
    )
    assert contract["profiles"]["HARDWARE_MICRO_LAB"]["actuating"] is True
    assert (
        contract["profiles"]["HARDWARE_MAPPED_LAB"]["enabled_by"]
        == "TFG_GO2_REAL_NAV_ENABLE=1"
    )
    arm_profile = contract["profiles"]["HARDWARE_ARM_LAB"]
    assert arm_profile["canonical_target_profile"] == "HARDWARE_ARM_LAB"
    assert arm_profile["enabled"] is False
    assert arm_profile["disabled"] is True
    assert arm_profile["status"] == "simulation_only_not_connected"
    assert arm_profile["simulation_only_not_connected"] is True
    assert arm_profile["actuating"] is False
    assert arm_profile["control_publish"] is False
    assert arm_profile["required_runtime_gates"] == contract["global_required_gates"]
    assert "enabled_by" not in arm_profile
    assert "direct_target_mode" not in arm_profile


def test_go2_real_adapter_contract_separates_primary_vision_and_lidar_authority() -> (
    None
):
    contract = load_contract()
    policy = contract["perception_policy"]

    assert policy["primary_vision"]["role"] == "fixed_external_orbital_lab_camera"
    assert policy["primary_vision"]["default_family"] == "intel_realsense_d455"
    assert policy["primary_vision"]["fail_closed"] is True
    assert policy["go2_front_camera"]["role"] == "optional_diagnostics_only"
    assert policy["go2_front_camera"]["may_drive_yolo26_primary_vision"] is False
    assert policy["go2_onboard_lidar"]["role"] == "local_obstacle_and_safety_authority"
    assert (
        policy["go2_onboard_lidar"]["external_camera_bbox_laserscan_association"]
        == "prohibited"
    )
    assert policy["d1_arm"]["status"] == "simulation_only_not_connected"
    assert policy["d1_arm"]["hardware_actuation"] is False
    assert policy["d1_arm"]["perception_dependency"] == "prohibited"


def test_go2_real_adapter_contract_requires_all_physical_activation_gates() -> None:
    contract = load_contract()
    gates = {item["id"]: item for item in contract["activation_gates"]}
    assert {
        "vendor_control_contract_reviewed",
        "physical_stop_path_validated",
        "rosbag_observability_active",
        "clear_micro_area_marked",
        "supervisor_present",
        "measured_lab_map_loaded",
        "map_odom_base_tf_stable",
        "conservative_costmaps_confirmed",
        "localization_quality_validated",
        "navigation_geofence_validated",
    } <= set(gates)
    assert all(item["required"] for item in gates.values())
    assert not any(item["validated"] for item in gates.values())
    assert not any(gate_id.startswith("d1_") for gate_id in gates)


def test_go2_real_adapter_contract_exposes_explicit_fail_closed_gate_sets() -> None:
    contract = load_contract()
    global_gates = contract["global_required_gates"]
    profiles = contract["profiles"]

    assert global_gates == [
        "vendor_control_contract_reviewed",
        "physical_stop_path_validated",
        "rosbag_observability_active",
        "clear_micro_area_marked",
        "supervisor_present",
    ]

    assert profiles["HARDWARE_SAFE_LAB"]["required_runtime_gates"] == global_gates
    assert profiles["HARDWARE_MICRO_LAB"]["required_runtime_gates"] == global_gates

    mapped_required = profiles["HARDWARE_MAPPED_LAB"]["required_runtime_gates"]
    assert {
        "measured_lab_map_loaded",
        "map_odom_base_tf_stable",
        "conservative_costmaps_confirmed",
        "localization_quality_validated",
        "navigation_geofence_validated",
    } <= set(mapped_required)
    assert set(global_gates) <= set(mapped_required)

    assert profiles["HARDWARE_ARM_LAB"]["required_runtime_gates"] == global_gates

    full_required = profiles["HARDWARE_FULL_LAB"]["required_runtime_gates"]
    expected_full = list(
        dict.fromkeys(
            global_gates
            + [gate for gate in mapped_required if gate not in global_gates]
        )
    )
    assert full_required == expected_full
    assert len(full_required) == len(set(full_required))


def test_go2_real_adapter_contract_is_static_readiness_source_of_truth() -> None:
    contract = load_contract()
    readonly_topics = contract["observed_read_only_topics"]
    readonly_types = contract["observed_read_only_topic_types"]
    control_candidates = contract["control_candidates_for_bridge"]
    assert len(readonly_topics) == len(set(readonly_topics))
    assert len(control_candidates) == len(set(control_candidates))
    assert set(readonly_types) == set(readonly_topics)
    assert readonly_types["/utlidar/lidar_state"] == "unitree_go/msg/LidarState"
    assert readonly_types["/utlidar/imu"] == "sensor_msgs/msg/Imu"
    assert "/go2/front_camera/image_raw" in readonly_topics
    assert "/api/videohub/request" in control_candidates
    assert "/tfg/go2/high_level_command" in control_candidates
    assert "/arm_Command" not in control_candidates
    assert "/arm_Feedback" not in readonly_topics


def test_go2_micro_area_matches_initial_3x3_adaptive_lab_policy() -> None:
    contract = load_contract()
    micro_area = load_micro_area()["physical_area"]
    assert micro_area["size_m"] == {"x": 3.0, "y": 3.0}
    assert micro_area["initial_active_subzone_m"]["x"] == 1.2
    assert micro_area["initial_active_subzone_m"]["y"] == 1.2
    assert micro_area["mapping_policy"]["mode"] == "adaptive_after_validation"
    assert (
        "3 m x 3 m"
        in contract["profiles"]["HARDWARE_MICRO_LAB"]["limits"]["physical_area"]
    )


def test_unitree_runtime_uses_gated_transport_not_direct_vendor_publishers() -> None:
    contract = load_contract()
    ros2_transport = contract["command_transport"]["options"]["ros2_topic"]
    runtime_source = RUNTIME_PATH.read_text(encoding="utf-8")
    completion_adapter_source = ROS_COMPLETION_ADAPTER_PATH.read_text(encoding="utf-8")
    assert ros2_transport["required_env"]["TFG_GO2_ALLOW_SUPERVISED_PUBLISH"] == "1"
    assert "Only /tfg/go2/high_level_command" in ros2_transport["topic_policy"]
    assert "class UnitreeRealRuntime" in runtime_source
    assert "TFG_GO2_COMMAND_TRANSPORT" in runtime_source
    assert "TFG_GO2_ALLOW_SUPERVISED_PUBLISH" in runtime_source
    assert "TFG_GO2_GATE_REPORT_PATH" in runtime_source
    assert "/tfg/go2/high_level_command" in runtime_source
    assert "rclpy" not in runtime_source
    assert "class RosPhysicalCompletionProvider" in completion_adapter_source
    assert "import rclpy" in completion_adapter_source
    assert "/api/sport/request" not in runtime_source

from __future__ import annotations

import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = REPO_ROOT / "config/lab/go2_real_adapter_contract.json"
RUNTIME_PATH = REPO_ROOT / "ros2_ws/src/core/task_manager/task_manager/runtime.py"


def load_contract() -> dict[str, object]:
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def test_go2_real_adapter_contract_defaults_to_read_only_placeholder() -> None:
    contract = load_contract()
    assert contract["version"] == "2026.05.go2-real-adapter-contract-v1"
    assert contract["status"] == "GUARDED_PLACEHOLDER"
    assert contract["default_policy"]["publish_control"] is False
    assert contract["profiles"]["HARDWARE_SAFE_LAB"]["control_publish"] is False
    assert contract["profiles"]["HARDWARE_MICRO_LAB_PENDING"]["enabled"] is False
    assert contract["profiles"]["HARDWARE_MAPPED_LAB_FUTURE"]["enabled"] is False


def test_go2_real_adapter_contract_requires_all_physical_activation_gates() -> None:
    contract = load_contract()
    gates = {item["id"]: item for item in contract["activation_gates"]}
    assert {
        "vendor_control_contract_reviewed",
        "physical_stop_path_validated",
        "rosbag_observability_active",
        "clear_micro_area_marked",
        "professor_present",
    } <= set(gates)
    assert all(item["required"] for item in gates.values())
    assert not any(item["validated"] for item in gates.values())


def test_go2_real_adapter_contract_is_static_readiness_source_of_truth() -> None:
    contract = load_contract()
    readonly_topics = contract["observed_read_only_topics"]
    control_candidates = contract["control_candidates_pending_validation"]
    assert len(readonly_topics) == len(set(readonly_topics))
    assert len(control_candidates) == len(set(control_candidates))
    assert "/go2/front_camera/image_raw" in readonly_topics
    assert "/api/videohub/request" in control_candidates


def test_unitree_placeholder_contains_no_ros_publisher() -> None:
    runtime_source = RUNTIME_PATH.read_text(encoding="utf-8")
    assert "class UnitreeRealRuntime" in runtime_source
    assert '"hardware_command_sent": False' in runtime_source
    assert "rclpy" not in runtime_source

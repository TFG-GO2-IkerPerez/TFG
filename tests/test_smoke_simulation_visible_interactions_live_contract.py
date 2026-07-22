from __future__ import annotations

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SMOKE = REPO_ROOT / "scripts" / "smoke_simulation_visible_interactions_live.sh"


def test_live_visible_interactions_smoke_is_simulation_only_and_fail_closed() -> None:
    source = SMOKE.read_text(encoding="utf-8")

    assert source.startswith("#!/usr/bin/env bash\nset -euo pipefail\n")
    assert "var/voice_nav2_demo/latest/runtime.env" in source
    assert 'source "$repo_root/scripts/source_active_simulation_env.sh"' in source
    assert '[[ "${ROS_DOMAIN_ID:-}" == "42" ]]' in source
    assert '[[ "${ROS_LOCALHOST_ONLY:-}" == "1" ]]' in source
    assert '[[ "${CYCLONEDDS_URI:-}" == file://* ]]' in source
    assert '[[ "${CYCLONEDDS_URI##*/}" == "cyclonedds-local.xml" ]]' in source
    assert "TFG_GO2_REAL_MOTION_ENABLE" in source
    assert "TFG_VISIBLE_INTERACTIONS_EXPECTED_SCENARIO" in source
    assert 'inventory.get("scenario") == EXPECTED_SCENARIO' in source
    assert 'contract.get("target_mode") == "SIMULATION"' in source
    assert 'contract.get("real_motion_enabled") is False' in source
    assert "MockHardwareRuntime/GazeboNav2Runtime" in source
    assert "timeout --foreground --kill-after=8s" in source
    assert "El smoke vivo fallo o alcanzo el timeout" in source
    assert "run_voice_nav2_demo.sh" not in source
    assert "stop_voice_nav2_demo.sh" not in source


def test_live_visible_interactions_smoke_uses_authoritative_api_and_ros_evidence() -> (
    None
):
    source = SMOKE.read_text(encoding="utf-8")

    assert "/api/perception/inventory" in source
    assert "/api/runtime/action-state" in source
    assert "/api/runtime-contract" in source
    assert "/api/text-command" in source
    assert "/tfg/hri/action_state" in source
    assert "/tfg/sim/get_entity_state" in source
    assert "GetEntityState" in source
    assert 'ROBOT_PROFILE = os.environ.get("TFG_SIM_ROBOT_PROFILE"' in source
    assert 'ROBOT_ENTITY = os.environ.get("TFG_SIM_GAZEBO_MODEL_NAME"' in source
    assert "probe.odometry_is_finite()" in source
    assert 'if ROBOT_PROFILE == "go2_visual":' in source
    assert "maximum_tilt = math.radians(3.0)" in source
    assert "robot_pose.roll" in source
    assert "robot_pose.pitch" in source
    assert "/tfg/sim_demo/snapshot_event" in source
    assert "/tfg/sim/set_entity_state" not in source
    # The public semantic intent is approach_object, while the ROS command
    # vocabulary keeps find_visual_target as its canonical approach action.
    assert 'expected_action="find_visual_target"' in source
    assert 'expected_action="push_object"' in source
    assert 'expected_action="press_button"' in source
    assert 'expected_action="grasp_object"' in source
    assert 'expected_action="gripper_open"' in source
    assert 'expected_action="take_snapshot"' in source
    assert "maximum_plunger_delta" in source
    assert "math.dist(" in source
    assert "current.x, current.y, current.z" in source
    assert "gazebo_orbital_camera" in source
    assert "can_accept_normal_command" in source
    assert "Segunda orden aceptada tras completed" in source

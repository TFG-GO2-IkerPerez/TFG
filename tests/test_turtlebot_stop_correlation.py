from __future__ import annotations

from types import SimpleNamespace

from mock_hw.turtlebot_sim_adapter import TurtleBotHriAdapter


def _adapter_with_identity(phase: str) -> TurtleBotHriAdapter:
    adapter = TurtleBotHriAdapter.__new__(TurtleBotHriAdapter)
    adapter.action_sequence = 7
    adapter.active_action_id = "sim-000007"
    adapter.active_command_id = "cmd-patrol"
    adapter.active_action_started_at = "2026-07-15T10:00:00+00:00"
    adapter.active_action = "patrol_route"
    adapter.active_target = "base"
    adapter.recovery_active = True
    adapter.recovery_fallbacks = [{"x_m": 0.0, "y_m": 0.0}]
    adapter.current_action_state = {"phase": phase}
    return adapter


def test_soft_stop_preserves_identity_of_interrupted_runtime_action() -> None:
    adapter = _adapter_with_identity("navigating")
    command = SimpleNamespace(action="stop", command_id="cmd-stop", target="system")

    preempting = adapter._prepare_action_identity(command)

    assert preempting is True
    assert adapter.action_sequence == 7
    assert adapter.active_action_id == "sim-000007"
    assert adapter.active_command_id == "cmd-patrol"
    assert adapter.active_action == "patrol_route"


def test_idle_stop_gets_its_own_correlated_identity() -> None:
    adapter = _adapter_with_identity("completed")
    command = SimpleNamespace(action="stop", command_id="cmd-stop", target="system")

    preempting = adapter._prepare_action_identity(command)

    assert preempting is False
    assert adapter.action_sequence == 8
    assert adapter.active_action_id == "sim-000008"
    assert adapter.active_command_id == "cmd-stop"
    assert adapter.active_action == "stop"
    assert adapter.active_target == "system"
    assert adapter.recovery_active is False
    assert adapter.recovery_fallbacks == []


def test_canceling_grasp_settles_object_instead_of_leaving_it_floating() -> None:
    adapter = TurtleBotHriAdapter.__new__(TurtleBotHriAdapter)
    adapter.interaction_animation = {
        "action": "grasp_object",
        "object_key": "bottle_green",
    }
    adapter.object_runtime = {
        "bottle_green": {
            "x_m": 1.0,
            "y_m": 0.5,
            "z_offset_m": 0.31,
            "held": False,
            "interaction_state": "lifting",
        }
    }
    adapter.arm_state = {
        "pose": "carry",
        "gripper": "closed",
        "held_object": None,
    }
    adapter.button_depression_m = 0.0
    synced: list[str] = []
    adapter._sync_gazebo_object = synced.append  # type: ignore[method-assign]
    adapter._sync_gazebo_button_plunger = lambda _key: None  # type: ignore[method-assign]

    adapter._cancel_interaction_animation()

    runtime = adapter.object_runtime["bottle_green"]
    assert runtime["z_offset_m"] == 0.0
    assert runtime["held"] is False
    assert runtime["interaction_state"] == "available"
    assert adapter.arm_state == {
        "pose": "ready",
        "gripper": "open",
        "held_object": None,
    }
    assert synced == ["bottle_green"]
    assert adapter.interaction_animation is None

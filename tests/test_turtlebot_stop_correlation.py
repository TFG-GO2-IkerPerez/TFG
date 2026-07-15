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

from __future__ import annotations

import math
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from task_manager.live_motion_safety import LiveMotionSafetyState
from task_manager.runtime import UnitreeRealRuntime


def _clear_scan() -> list[float]:
    return [2.0] * 181


def _prime_micro_state(state: LiveMotionSafetyState) -> None:
    state.update_scan(
        _clear_scan(),
        angle_min=-math.pi / 2,
        angle_increment=math.pi / 180,
        range_min=0.1,
        range_max=8.0,
    )
    state.update_odom(x_m=0.0, y_m=0.0)
    state.update_health(battery_soc=0.9, motor_temp_c=38.0, fault=False)
    state.update_motion_mode("ai")


def test_live_gate_starts_fail_closed_and_stop_remains_available() -> None:
    state = LiveMotionSafetyState(clock=lambda: 0.0)

    decision = state.gate.allows_move(forward=True)

    assert decision.allowed is False
    assert "obstacle interlock" in decision.reasons
    assert "enlace" in decision.reasons
    assert "modo de movimiento" in decision.reasons
    assert state.gate.allows_stop() is True


def test_recent_clear_telemetry_opens_bounded_micro_move() -> None:
    now = {"value": 10.0}
    state = LiveMotionSafetyState(clock=lambda: now["value"])
    _prime_micro_state(state)

    decision = state.gate.allows_move(
        forward=True,
        x=0.0,
        y=0.0,
        dx=0.1,
        dy=0.0,
    )

    assert decision.allowed is True


def test_obstacle_latches_until_clear_reading_and_explicit_ack() -> None:
    now = {"value": 10.0}
    state = LiveMotionSafetyState(clock=lambda: now["value"])
    _prime_micro_state(state)
    blocked = _clear_scan()
    blocked[len(blocked) // 2] = 0.2

    state.update_scan(
        blocked,
        angle_min=-math.pi / 2,
        angle_increment=math.pi / 180,
        range_min=0.1,
        range_max=8.0,
    )
    assert state.gate.allows_move(forward=True).allowed is False

    state.update_scan(
        _clear_scan(),
        angle_min=-math.pi / 2,
        angle_increment=math.pi / 180,
        range_min=0.1,
        range_max=8.0,
    )
    assert state.gate.allows_move(forward=True).allowed is False
    assert state.acknowledge(obstacle=True)["obstacle"] is True
    assert state.gate.allows_move(forward=True).allowed is True


def test_link_loss_and_stale_odom_require_recovery_before_motion() -> None:
    now = {"value": 0.0}
    state = LiveMotionSafetyState(clock=lambda: now["value"])
    _prime_micro_state(state)
    now["value"] = 2.0

    lost = state.gate.allows_move(forward=True)
    assert lost.allowed is False
    assert "sin odometria fresca" not in lost.reasons
    assert any("odometria obsoleta" in reason for reason in lost.reasons)
    assert "enlace" in lost.reasons

    state.update_odom(x_m=0.0, y_m=0.0)
    state.update_scan(
        _clear_scan(),
        angle_min=-math.pi / 2,
        angle_increment=math.pi / 180,
        range_min=0.1,
        range_max=8.0,
    )
    assert state.gate.allows_move(forward=True).allowed is False
    assert state.acknowledge(link=True)["link"] is True
    assert state.gate.allows_move(forward=True).allowed is True


def test_navigation_additionally_requires_localization_quality() -> None:
    state = LiveMotionSafetyState(clock=lambda: 0.0)
    _prime_micro_state(state)

    assert state.gate.allows_navigation().allowed is False
    state.update_localization_quality(0.8)
    assert state.gate.allows_navigation().allowed is True


def _write_micro_report(path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    contract = json.loads(
        (repo_root / "config/lab/go2_real_adapter_contract.json").read_text(
            encoding="utf-8"
        )
    )
    gates = contract["profiles"]["HARDWARE_MICRO_LAB"]["required_runtime_gates"]
    path.write_text(
        json.dumps(
            {
                "version": "2026.05.go2-gate-report-v1",
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "canonical_target_profile": "HARDWARE_MICRO_LAB",
                "all_required_evidence_passed": True,
                "control_publish_remains_disabled": True,
                "activation_effect": "none",
                "gates": [{"id": gate, "status": "PASS"} for gate in gates],
            }
        ),
        encoding="utf-8",
    )


def test_live_state_is_consulted_in_actual_ros_publish_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    report = tmp_path / "report.json"
    _write_micro_report(report)
    sent: list[list[str]] = []
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "ros2_topic")
    monkeypatch.setenv("TFG_GO2_ALLOW_SUPERVISED_PUBLISH", "1")
    monkeypatch.setenv("TFG_GO2_GATE_REPORT_PATH", str(report))
    monkeypatch.setenv("TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "commands.jsonl"))
    monkeypatch.setattr(
        "task_manager.runtime.subprocess.run",
        lambda command, **_kwargs: sent.append(command),
    )
    state = LiveMotionSafetyState(clock=lambda: 0.0)
    _prime_micro_state(state)
    runtime = UnitreeRealRuntime(
        motion_safety_gate=state.gate,
        odom_freshness_provider=state.odom_age_s,
        odom_pose_provider=state.pose,
        clock=lambda: 0.0,
    )

    result = runtime.execute_relative_move(0.1, 0.0, 0.0)

    assert result["hardware_command_sent"] is True
    assert len(sent) == 1

    blocked = _clear_scan()
    blocked[len(blocked) // 2] = 0.2
    state.update_scan(
        blocked,
        angle_min=-math.pi / 2,
        angle_increment=math.pi / 180,
        range_min=0.1,
        range_max=8.0,
    )
    with pytest.raises(RuntimeError, match="MotionSafetyGate vivo"):
        runtime.execute_relative_move(0.1, 0.0, 0.0)
    assert len(sent) == 1

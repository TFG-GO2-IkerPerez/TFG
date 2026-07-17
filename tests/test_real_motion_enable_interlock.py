from __future__ import annotations

from pathlib import Path

import pytest

from intent_parser import RuleIntentParser
from safety_supervisor import SafetySupervisor
from task_manager.runtime import UnitreeRealRuntime


@pytest.fixture(autouse=True)
def _clear_real_enable_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "TFG_GO2_REAL_MOTION_ENABLE",
        "TFG_GO2_REAL_NAV_ENABLE",
        "TFG_GO2_REAL_FULL_ENABLE",
    ):
        monkeypatch.delenv(name, raising=False)


def _runtime(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    mode: str,
) -> UnitreeRealRuntime:
    monkeypatch.setenv("TFG_TARGET_MODE", mode)
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv("TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "commands.jsonl"))
    return UnitreeRealRuntime()


def test_micro_and_mapped_profiles_do_not_replace_explicit_enable_flags(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    parser = RuleIntentParser()

    micro_supervisor = SafetySupervisor(target_mode="HARDWARE_MICRO_LAB")
    mapped_supervisor = SafetySupervisor(target_mode="HARDWARE_MAPPED_LAB")
    micro_runtime = _runtime(monkeypatch, tmp_path, mode="HARDWARE_MICRO_LAB")
    mapped_runtime = _runtime(monkeypatch, tmp_path, mode="HARDWARE_MAPPED_LAB")

    micro_decision = micro_supervisor.evaluate(
        parser.parse("robot, avanza 20 centimetros")
    )
    mapped_decision = mapped_supervisor.evaluate(parser.parse("robot, ve al punto 32"))

    assert micro_decision.allowed is False
    assert "TFG_GO2_REAL_MOTION_ENABLE=1" in str(micro_decision.reason)
    assert mapped_decision.allowed is False
    assert "TFG_GO2_REAL_NAV_ENABLE=1" in str(mapped_decision.reason)
    assert micro_runtime.real_motion_enabled is False
    assert mapped_runtime.real_navigation_enabled is False
    with pytest.raises(RuntimeError, match="TFG_GO2_REAL_MOTION_ENABLE=1"):
        micro_runtime.execute_relative_move(0.1, 0.0, 0.0)
    with pytest.raises(RuntimeError, match="TFG_GO2_REAL_NAV_ENABLE=1"):
        mapped_runtime.execute_locomotion_gait("go_to_pose", {"x_m": 1.0})


def test_motion_and_navigation_interlocks_are_independent_by_scope(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    parser = RuleIntentParser()

    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    micro_supervisor = SafetySupervisor(target_mode="HARDWARE_MICRO_LAB")
    micro_runtime = _runtime(monkeypatch, tmp_path, mode="HARDWARE_MICRO_LAB")

    assert (
        micro_supervisor.evaluate(parser.parse("robot, avanza 20 centimetros")).allowed
        is True
    )
    assert (
        micro_supervisor.evaluate(parser.parse("robot, ve al punto 32")).allowed
        is False
    )
    assert (
        micro_runtime.execute_relative_move(0.1, 0.0, 0.0)["adapter_command_accepted"]
        is True
    )
    with pytest.raises(RuntimeError, match="TFG_GO2_REAL_NAV_ENABLE=1"):
        micro_runtime.execute_locomotion_gait("go_to_pose", {"x_m": 1.0})

    monkeypatch.delenv("TFG_GO2_REAL_MOTION_ENABLE")
    monkeypatch.setenv("TFG_GO2_REAL_NAV_ENABLE", "1")
    mapped_supervisor = SafetySupervisor(target_mode="HARDWARE_MAPPED_LAB")
    mapped_runtime = _runtime(monkeypatch, tmp_path, mode="HARDWARE_MAPPED_LAB")

    assert (
        mapped_supervisor.evaluate(parser.parse("robot, ve al punto 32")).allowed
        is True
    )
    assert (
        mapped_supervisor.evaluate(parser.parse("robot, avanza 20 centimetros")).allowed
        is False
    )
    assert (
        mapped_runtime.execute_locomotion_gait("go_to_pose", {"x_m": 1.0})[
            "adapter_command_accepted"
        ]
        is True
    )
    with pytest.raises(RuntimeError, match="TFG_GO2_REAL_MOTION_ENABLE=1"):
        mapped_runtime.execute_relative_move(0.1, 0.0, 0.0)


def test_safe_profile_remains_read_only_when_flags_are_set(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_REAL_NAV_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_REAL_ARM_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_REAL_FULL_ENABLE", "1")

    supervisor = SafetySupervisor(target_mode="HARDWARE_SAFE_LAB")
    runtime = _runtime(monkeypatch, tmp_path, mode="HARDWARE_SAFE_LAB")

    assert supervisor.real_motion_enabled is False
    assert supervisor.real_navigation_enabled is False
    assert supervisor.real_arm_enabled is False
    assert supervisor.real_full_enabled is False
    assert runtime.real_motion_enabled is False
    assert runtime.real_navigation_enabled is False
    assert runtime.real_arm_enabled is False
    assert runtime.real_full_enabled is False


def test_simulation_policy_is_unchanged_by_real_enable_flags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parser = RuleIntentParser()
    move = parser.parse("robot, avanza 20 centimetros")
    navigation = parser.parse("robot, ve al punto 32")
    baseline = SafetySupervisor(target_mode="SIMULATION")

    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_REAL_NAV_ENABLE", "1")
    flagged = SafetySupervisor(target_mode="SIMULATION")

    assert flagged.evaluate(move) == baseline.evaluate(move)
    assert flagged.evaluate(navigation) == baseline.evaluate(navigation)

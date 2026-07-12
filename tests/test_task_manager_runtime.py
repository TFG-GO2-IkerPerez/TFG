from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from intent_parser import CommandAction, CommandTarget, HighLevelCommand
from task_manager import TaskManager
from task_manager.motion_safety_gate import MotionDecision


class StubRuntime:
    def __init__(self) -> None:
        self.executions: list[dict[str, object]] = []

    def execute(self, command: HighLevelCommand) -> dict[str, object]:
        record = {
            "action": command.action.value,
            "target": command.target.value,
            "parameters": dict(command.parameters),
        }
        self.executions.append(record)
        return record

    def snapshot(self) -> dict[str, object]:
        return {
            "runtime": "stub",
            "executions": list(self.executions),
        }


class _AllowingMotionGate:
    def status(self) -> dict[str, object]:
        return {"test_gate": "green"}

    def allows_move(self, **_: object) -> MotionDecision:
        return MotionDecision(allowed=True)

    def allows_navigation(self) -> MotionDecision:
        return MotionDecision(allowed=True)


def _build_command() -> HighLevelCommand:
    return HighLevelCommand(
        raw_text="robot para",
        normalized_text="robot para",
        action=CommandAction.STOP,
        target=CommandTarget.BASE,
        parameters={},
        confidence=0.9,
        source="test",
    )


def test_task_manager_accepts_runtime_protocol() -> None:
    runtime = StubRuntime()
    manager = TaskManager(hardware_runtime=runtime)

    outcome = manager.handle_command(_build_command())

    assert outcome.accepted is True
    assert outcome.executed is True
    assert outcome.execution == {
        "action": "stop",
        "target": "base",
        "parameters": {},
    }
    assert runtime.executions == [outcome.execution]


def test_snapshot_uses_runtime_snapshot() -> None:
    runtime = StubRuntime()
    manager = TaskManager(hardware_runtime=runtime)
    manager.handle_command(_build_command())

    snapshot = manager.snapshot()

    assert snapshot["state"] == "idle"
    assert snapshot["hardware"] == {
        "runtime": "stub",
        "executions": [
            {
                "action": "stop",
                "target": "base",
                "parameters": {},
            }
        ],
    }


def test_default_runtime_tracks_navigation_and_vision(tmp_path: Path) -> None:
    from intent_parser import RuleIntentParser

    parser = RuleIntentParser()
    manager = TaskManager(log_path=tmp_path / "commands.jsonl")

    nav_outcome = manager.handle_command(
        parser.parse("robot, navega a x 1 y 2"),
        auto_confirm=True,
    )
    snapshot_outcome = manager.handle_command(parser.parse("saca una foto"))

    assert nav_outcome.executed is True
    assert nav_outcome.execution["adapter_hint"] == "nav2/NavigateToPose"
    assert snapshot_outcome.executed is True
    assert snapshot_outcome.execution["vision_state"]["front_snapshots"] == 1


def test_default_runtime_tracks_mock_pick_workflow(tmp_path: Path) -> None:
    from intent_parser import RuleIntentParser

    parser = RuleIntentParser()
    manager = TaskManager(log_path=tmp_path / "commands.jsonl")

    outcome = manager.handle_command(
        parser.parse("recoge la muestra del marcador aruco 23"),
        auto_confirm=True,
    )

    assert outcome.executed is True
    assert outcome.execution["adapter_hint"] == "aruco_pose -> moveit/basic_pick_mock"
    assert outcome.execution["arm_state"]["gripper_open"] is False


def test_default_runtime_tracks_hazard_and_emergency_workflows(tmp_path: Path) -> None:
    from intent_parser import RuleIntentParser

    parser = RuleIntentParser()
    manager = TaskManager(log_path=tmp_path / "commands.jsonl")

    patrol = manager.handle_command(
        parser.parse("patrulla las zonas peligrosas"),
        auto_confirm=True,
    )
    abort = manager.handle_command(parser.parse("aborta emergencia a zona segura"))

    assert patrol.executed is True
    assert (
        patrol.execution["adapter_hint"]
        == "nav2/sequential_NavigateToPose(hazardous_zones)"
    )
    assert abort.executed is True
    assert (
        abort.execution["base_state"]["last_nav_goal"]["location_name"] == "safe_zone"
    )


def test_default_runtime_tracks_visual_search_and_exploration(tmp_path: Path) -> None:
    from intent_parser import RuleIntentParser

    parser = RuleIntentParser()
    manager = TaskManager(log_path=tmp_path / "commands.jsonl")

    visual = manager.handle_command(
        parser.parse("busca el punto amarillo"),
        auto_confirm=True,
    )
    exploration = manager.handle_command(
        parser.parse("explora el laboratorio"),
        auto_confirm=True,
    )

    assert visual.executed is True
    assert (
        visual.execution["adapter_hint"]
        == "camera/color_target_mock -> nav2/NavigateToPose"
    )
    assert exploration.executed is True
    assert (
        exploration.execution["adapter_hint"]
        == "nav2/sequential_NavigateToPose(scripted_exploration)"
    )


def test_hardware_mode_blocks_unvalidated_unitree_commands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from intent_parser import RuleIntentParser

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE")
    parser = RuleIntentParser()
    manager = TaskManager()

    outcome = manager.handle_command(
        parser.parse("robot, avanza medio metro"),
        auto_confirm=True,
    )

    assert outcome.accepted is False
    assert outcome.executed is False
    assert outcome.state_after == "idle"
    assert outcome.execution is None
    assert outcome.safety.reason is not None
    assert "hardware seguro" in outcome.safety.reason


def test_hardware_mode_allows_status_without_sending_motion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from intent_parser import RuleIntentParser

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE")
    parser = RuleIntentParser()
    manager = TaskManager()

    outcome = manager.handle_command(parser.parse("robot, estado"), auto_confirm=True)

    assert outcome.accepted is True
    assert outcome.executed is True
    assert outcome.execution is not None
    assert outcome.execution["mode"] == "hardware"
    assert outcome.execution["hardware_command_sent"] is False


def test_hardware_mode_accepts_audited_micro_motion_when_flag_is_enabled(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from intent_parser import RuleIntentParser

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )
    parser = RuleIntentParser()
    manager = TaskManager()

    outcome = manager.handle_command(
        parser.parse("robot, avanza 20 centimetros"),
        auto_confirm=True,
    )

    assert outcome.accepted is True
    assert outcome.executed is True
    assert outcome.state_after == "idle"
    assert outcome.safety.safety_level == "confirm"
    assert outcome.execution is not None
    assert outcome.execution["adapter_command_accepted"] is True
    assert outcome.execution["hardware_command_sent"] is False
    assert outcome.execution["transport"] == "audit_log"
    assert (tmp_path / "go2_commands.jsonl").exists()


def test_hardware_mode_accepts_audited_navigation_and_arm_when_flags_are_enabled(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from intent_parser import RuleIntentParser

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE")
    monkeypatch.setenv("TFG_GO2_REAL_NAV_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_REAL_ARM_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )
    parser = RuleIntentParser()
    manager = TaskManager()

    nav = manager.handle_command(
        parser.parse("robot, ve al punto 32"), auto_confirm=True
    )
    arm_single_confirm = manager.handle_command(
        parser.parse("robot, abre pinza"), auto_confirm=True
    )
    arm = manager.handle_command(
        parser.parse("robot, abre pinza"), confirmation_count=2
    )

    assert nav.executed is True
    assert nav.execution["category"] == "locomotion"
    assert nav.execution["hardware_command_sent"] is False
    assert arm_single_confirm.executed is False
    assert arm_single_confirm.requires_confirmation is True
    assert arm_single_confirm.required_confirmations == 2
    assert arm_single_confirm.confirmations_provided == 1
    assert arm.executed is True
    assert arm.execution["category"] == "arm"
    assert arm.execution["hardware_command_sent"] is False


def test_hardware_full_lab_profile_alias_accepts_audited_final_actions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from intent_parser import RuleIntentParser

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_FULL_LAB")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )
    parser = RuleIntentParser()
    manager = TaskManager()

    move = manager.handle_command(
        parser.parse("robot, avanza medio metro"), auto_confirm=True
    )
    nav = manager.handle_command(
        parser.parse("robot, ve al punto 32"), auto_confirm=True
    )
    arm = manager.handle_command(
        parser.parse("robot, abre pinza"), confirmation_count=2
    )

    assert move.executed is True
    assert move.execution["category"] == "locomotion"
    assert move.execution["armed_flags"]["full"] is True
    assert nav.executed is True
    assert nav.execution["category"] == "locomotion"
    assert arm.executed is True
    assert arm.execution["category"] == "arm"
    assert arm.execution["hardware_command_sent"] is False


def _write_complete_go2_gate_report(
    path: Path,
    *,
    profile: str = "HARDWARE_MICRO_LAB",
    generated_at: datetime | None = None,
) -> None:
    contract = json.loads(
        (
            Path(__file__).resolve().parents[1]
            / "config/lab/go2_real_adapter_contract.json"
        ).read_text(encoding="utf-8")
    )
    gate_ids = contract["profiles"][profile]["required_runtime_gates"]
    path.write_text(
        json.dumps(
            {
                "version": "2026.05.go2-gate-report-v1",
                "generated_at": (
                    generated_at or datetime.now(timezone.utc)
                ).isoformat(),
                "canonical_target_profile": profile,
                "all_required_evidence_passed": True,
                "control_publish_remains_disabled": True,
                "activation_effect": "none",
                "gates": [
                    {"id": gate_id, "required": True, "status": "PASS"}
                    for gate_id in gate_ids
                ],
            }
        ),
        encoding="utf-8",
    )


def test_hardware_ros2_topic_transport_rejects_publish_without_supervised_gate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from task_manager.runtime import UnitreeRealRuntime

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "ros2_topic")
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )
    runtime = UnitreeRealRuntime()

    with pytest.raises(RuntimeError, match="TFG_GO2_ALLOW_SUPERVISED_PUBLISH"):
        runtime.execute_locomotion_gait("move_forward", {"distance_m": 0.2})


def test_hardware_ros2_topic_transport_rejects_direct_vendor_topic(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from task_manager.runtime import UnitreeRealRuntime

    report_path = tmp_path / "report_latest.json"
    _write_complete_go2_gate_report(report_path)
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "ros2_topic")
    monkeypatch.setenv("TFG_GO2_ALLOW_SUPERVISED_PUBLISH", "1")
    monkeypatch.setenv("TFG_GO2_GATE_REPORT_PATH", str(report_path))
    monkeypatch.setenv("TFG_GO2_COMMAND_TOPIC", "/api/sport/request")
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )
    runtime = UnitreeRealRuntime()

    with pytest.raises(RuntimeError, match="bridge fijo"):
        runtime.execute_locomotion_gait("move_forward", {"distance_m": 0.2})


def test_hardware_ros2_topic_transport_accepts_fixed_bridge_after_supervised_gate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from task_manager.runtime import GO2_BRIDGE_TOPIC, UnitreeRealRuntime

    report_path = tmp_path / "report_latest.json"
    _write_complete_go2_gate_report(report_path)
    commands: list[list[str]] = []

    def fake_run(command: list[str], **_: object) -> None:
        commands.append(command)

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "ros2_topic")
    monkeypatch.setenv("TFG_GO2_ALLOW_SUPERVISED_PUBLISH", "1")
    monkeypatch.setenv("TFG_GO2_GATE_REPORT_PATH", str(report_path))
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )
    monkeypatch.setattr("task_manager.runtime.subprocess.run", fake_run)
    runtime = UnitreeRealRuntime(motion_safety_gate=_AllowingMotionGate())

    result = runtime.execute_locomotion_gait("move_forward", {"distance_m": 0.2})

    assert result["hardware_command_sent"] is True
    assert commands
    assert GO2_BRIDGE_TOPIC in commands[0]


def test_hardware_ros2_topic_transport_blocks_move_without_live_motion_gate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from task_manager.runtime import UnitreeRealRuntime

    report_path = tmp_path / "report_latest.json"
    _write_complete_go2_gate_report(report_path)
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "ros2_topic")
    monkeypatch.setenv("TFG_GO2_ALLOW_SUPERVISED_PUBLISH", "1")
    monkeypatch.setenv("TFG_GO2_GATE_REPORT_PATH", str(report_path))
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )
    monkeypatch.setattr(
        "task_manager.runtime.subprocess.run",
        lambda *_args, **_kwargs: pytest.fail("no debe publicar sin gate vivo"),
    )
    runtime = UnitreeRealRuntime()

    with pytest.raises(RuntimeError, match="falta MotionSafetyGate vivo"):
        runtime.execute_locomotion_gait("move_forward", {"distance_m": 0.2})


def test_hardware_ros2_topic_stop_does_not_depend_on_live_motion_gate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from task_manager.runtime import UnitreeRealRuntime

    commands: list[list[str]] = []
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_SAFE_LAB")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "ros2_topic")
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )
    monkeypatch.setattr(
        "task_manager.runtime.subprocess.run",
        lambda command, **_kwargs: commands.append(command),
    )

    result = UnitreeRealRuntime().trigger_emergency_stop()

    assert result["hardware_command_sent"] is True
    assert commands


def test_hardware_publish_rejects_mismatched_or_stale_profile_report(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from task_manager.runtime import UnitreeRealRuntime

    report_path = tmp_path / "report_latest.json"
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "ros2_topic")
    monkeypatch.setenv("TFG_GO2_ALLOW_SUPERVISED_PUBLISH", "1")
    monkeypatch.setenv("TFG_GO2_GATE_REPORT_PATH", str(report_path))
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )

    _write_complete_go2_gate_report(report_path, profile="HARDWARE_MAPPED_LAB")
    mismatch = UnitreeRealRuntime(motion_safety_gate=_AllowingMotionGate())
    with pytest.raises(RuntimeError, match="no coincide"):
        mismatch.execute_locomotion_gait("move_forward", {"distance_m": 0.1})

    _write_complete_go2_gate_report(
        report_path,
        generated_at=datetime.now(timezone.utc) - timedelta(hours=1),
    )
    stale = UnitreeRealRuntime(motion_safety_gate=_AllowingMotionGate())
    with pytest.raises(RuntimeError, match="caducado"):
        stale.execute_locomotion_gait("move_forward", {"distance_m": 0.1})


def test_explicit_safe_profile_cannot_be_escalated_by_capability_flags(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from task_manager.runtime import UnitreeRealRuntime

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_SAFE_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_REAL_NAV_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_REAL_ARM_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_REAL_FULL_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )

    runtime = UnitreeRealRuntime()

    assert runtime.snapshot()["status"] == "HARDWARE_SAFE_LAB_READ_ONLY"
    with pytest.raises(RuntimeError, match="Movimiento Go2 real no habilitado"):
        runtime.execute_locomotion_gait("move_forward", {"distance_m": 0.1})


def _armed_arm_runtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """UnitreeRealRuntime con el brazo armado y transporte audit_log (offline)."""
    from task_manager.runtime import UnitreeRealRuntime

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_ARM_LAB")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )
    return UnitreeRealRuntime()


def _arm_command(
    action: CommandAction,
    *,
    target: CommandTarget = CommandTarget.ARM,
    parameters: dict[str, object] | None = None,
) -> HighLevelCommand:
    return HighLevelCommand(
        raw_text="comando brazo de prueba",
        normalized_text="comando brazo de prueba",
        action=action,
        target=target,
        parameters=parameters or {},
        confidence=0.9,
        source="test",
    )


def test_real_arm_envelope_preserves_concrete_action(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """gripper_open y arm_stow no deben colapsarse en el mismo envelope.

    Antes el path del brazo emitia siempre action="set_arm_joint_positions" con
    parametros vacios, asi que un bridge D1 real no podia distinguir las acciones.
    """
    runtime = _armed_arm_runtime(monkeypatch, tmp_path)

    gripper_open = runtime.execute(_arm_command(CommandAction.GRIPPER_OPEN))
    arm_stow = runtime.execute(_arm_command(CommandAction.ARM_STOW))

    assert gripper_open["category"] == "arm"
    assert arm_stow["category"] == "arm"
    assert gripper_open["action"] == "gripper_open"
    assert arm_stow["action"] == "arm_stow"
    # El contrato debe conservar la accion concreta: gripper_open != arm_stow.
    assert gripper_open["action"] != arm_stow["action"]
    assert gripper_open["hardware_command_sent"] is False
    assert arm_stow["hardware_command_sent"] is False


def test_real_arm_envelope_preserves_parameters_for_task_pick(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """pick_marker_object llega con target="task" pero es comando de brazo.

    Debe enrutarse al contrato del brazo (category="arm") y conservar sus
    parametros (p. ej. marker_id) en el envelope de auditoria.
    """
    runtime = _armed_arm_runtime(monkeypatch, tmp_path)

    pick = runtime.execute(
        _arm_command(
            CommandAction.PICK_MARKER_OBJECT,
            target=CommandTarget.TASK,
            parameters={"marker_id": 23, "target_name": "marker"},
        )
    )

    assert pick["category"] == "arm"
    assert pick["action"] == "pick_marker_object"
    assert pick["parameters"] == {"marker_id": 23, "target_name": "marker"}


def test_real_arm_action_blocked_without_arm_flag(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """El gating real_arm_enabled/real_full_enabled se mantiene en el contrato."""
    from task_manager.runtime import UnitreeRealRuntime

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE")
    monkeypatch.delenv("TFG_GO2_REAL_ARM_ENABLE", raising=False)
    monkeypatch.delenv("TFG_GO2_REAL_FULL_ENABLE", raising=False)
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )
    runtime = UnitreeRealRuntime()

    with pytest.raises(RuntimeError, match="Brazo D1 real no habilitado"):
        runtime.execute(_arm_command(CommandAction.GRIPPER_OPEN))


def test_real_arm_set_joint_positions_keeps_backward_compatible_envelope(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """El metodo del Protocol sigue emitiendo su accion/parametros previos."""
    runtime = _armed_arm_runtime(monkeypatch, tmp_path)

    envelope = runtime.set_arm_joint_positions({"joint_1": 0.5})

    assert envelope["category"] == "arm"
    assert envelope["action"] == "set_arm_joint_positions"
    assert envelope["parameters"] == {"joints": {"joint_1": 0.5}}

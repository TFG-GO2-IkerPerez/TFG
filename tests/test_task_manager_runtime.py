from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from intent_parser import CommandAction, CommandTarget, HighLevelCommand
from task_manager import TaskManager
from task_manager.motion_safety_gate import MotionDecision
from tools.go2_command_set_approval import build_approval, write_approval_atomic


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
    assert snapshot_outcome.execution["vision_state"]["external_snapshots"] == 1
    assert snapshot_outcome.execution["vision_state"]["front_snapshots"] == 0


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


def test_hardware_mode_keeps_d1_arm_closed_without_installation_evidence(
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
    assert arm_single_confirm.requires_confirmation is False
    assert arm_single_confirm.accepted is False
    assert arm_single_confirm.safety.safety_level == "blocked"
    assert arm.executed is False
    assert arm.accepted is False
    assert arm.safety.safety_level == "blocked"


def test_hardware_full_lab_profile_keeps_d1_arm_closed_without_evidence(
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
    assert arm.executed is False
    assert arm.accepted is False
    assert arm.safety.safety_level == "blocked"


def _write_complete_go2_gate_report(
    path: Path,
    *,
    profile: str = "HARDWARE_MICRO_LAB",
    generated_at: datetime | None = None,
) -> None:
    from go2_bridge.command_bridge import _current_tracked_worktree_binding

    repo_root = Path(__file__).resolve().parents[1]
    contract = json.loads(
        (repo_root / "config/lab/go2_real_adapter_contract.json").read_text(
            encoding="utf-8"
        )
    )
    gate_ids = contract["profiles"][profile]["required_runtime_gates"]
    source_binding = _current_tracked_worktree_binding(repo_root=repo_root)
    payload = {
        "schema": "tfg.go2.gate-report.v2",
        "status": "complete",
        "complete": True,
        "generated_at": (generated_at or datetime.now(timezone.utc)).isoformat(),
        "canonical_target_profile": profile,
        "profile": {"actuating": True, "required_gate_ids": gate_ids},
        "all_required_global_gates_passed": True,
        "all_required_profile_gates_passed": True,
        "all_required_evidence_passed": True,
        "ready_for_adapter_implementation_review": True,
        "control_publish_remains_disabled": True,
        "activation_effect": "none",
        "gates": [
            {
                "id": gate_id,
                "required": True,
                "status": "PASS",
                "evidence_exists": True,
                "fresh": True,
            }
            for gate_id in gate_ids
        ],
        "git": {"branch": "test", "commit": source_binding["commit"]},
        "tracked_worktree": source_binding,
        "freshness": {"is_fresh": True, "required_records_fresh": True},
    }
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    payload["integrity"] = {
        "algorithm": "sha256",
        "canonical_payload_sha256": hashlib.sha256(canonical).hexdigest(),
        "git_commit_present": True,
        "timestamps_fresh": True,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def _configure_physical_move_authority(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Path:
    repo_root = Path(__file__).resolve().parents[1]
    allowlist_path = repo_root / "config/go2/action_allowlist.yaml"
    now = datetime.now(timezone.utc).replace(microsecond=0)

    def private_file(path: Path, payload: bytes) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        path.chmod(0o600)
        return path

    lowstate_serial = private_file(
        tmp_path / "private/lowstate_serial.json", b"[1193046,2309737967]\n"
    )
    salt = private_file(tmp_path / "private/salt", b"0123456789abcdef0123456789abcdef")
    stop_evidence = private_file(
        tmp_path / "var/evidence/stop.json", b'{"result":"confirmed"}\n'
    )
    move_evidence = private_file(
        tmp_path / "var/evidence/move.json",
        b'{"bounded":true,"result":"confirmed"}\n',
    )
    payload = build_approval(
        allowlist_path=allowlist_path,
        approval_id="pytest-runtime-approval",
        approved_by="pytest-supervisor",
        command_set="go2_sport_mode_2026_06",
        api_ids={"StopMove": 1003, "Move": 1008},
        profiles=["micro_lab"],
        firmware="pytest-firmware",
        lowstate_serial_path=lowstate_serial,
        salt_path=salt,
        identity_required_samples=2,
        identity_max_age_s=2.0,
        stopmove_evidence_path=stop_evidence,
        stopmove_confirmed_at=now - timedelta(minutes=2),
        move_evidence_path=move_evidence,
        move_confirmed_at=now - timedelta(minutes=1),
        valid_for_minutes=60,
        now=now,
        repo_root=tmp_path,
    )
    approval_path = write_approval_atomic(
        Path("var/approvals/command-set-approval.json"),
        payload,
        repo_root=tmp_path,
    )

    from go2_bridge import authority

    validator = authority.validate_command_set_approval

    def validate_test_approval(*args, **kwargs):
        kwargs.setdefault("repo_root", tmp_path)
        return validator(*args, **kwargs)

    monkeypatch.setattr(
        authority, "validate_command_set_approval", validate_test_approval
    )
    monkeypatch.setenv("TFG_GO2_COMMAND_SET_APPROVAL_PATH", str(approval_path))
    monkeypatch.setenv("TFG_GO2_AUTHORITY_KEY", "T" * 32)
    monkeypatch.delenv("TFG_GO2_AUTHORITY_KEY_FILE", raising=False)
    monkeypatch.setenv("TFG_GO2_AUTHORITY_KEY_ID", "runtime-test")
    monkeypatch.setenv("TFG_GO2_AUTHORITY_KEY_VERSION", "1")
    monkeypatch.setenv("TFG_GO2_AUTHORITY_PRODUCER_ID", "task-manager-runtime-test")
    return approval_path


def test_hardware_ros2_topic_transport_rejects_publish_without_supervised_gate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from task_manager.runtime import UnitreeRealRuntime

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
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
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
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
    from go2_bridge.authority import (
        AuthorityKey,
        PhysicalCompletionAuthoritySigner,
        PhysicalCompletionAuthorityVerifier,
    )
    from go2_bridge.operator_authorization import (
        OperatorAuthorizationSigner,
        OperatorAuthorizationVerifier,
    )
    from task_manager.runtime import (
        GO2_BRIDGE_TOPIC,
        UnitreeRealRuntime,
        _physical_completion_command_binding,
    )

    report_path = tmp_path / "report_latest.json"
    _write_complete_go2_gate_report(report_path)
    approval_path = _configure_physical_move_authority(monkeypatch, tmp_path)
    commands: list[list[str]] = []
    subprocess_envs: list[dict[str, str]] = []
    published_envelope: dict[str, object] | None = None
    from task_manager.runtime import subprocess as runtime_subprocess

    real_run = runtime_subprocess.run

    def fake_run(command: list[str], **kwargs: object) -> object:
        nonlocal published_envelope
        if command[0] != "ros2":
            return real_run(command, **kwargs)
        env = kwargs.get("env")
        assert isinstance(env, dict)
        commands.append(command)
        subprocess_envs.append(env)
        published_envelope = json.loads(json.loads(command[6])["data"])
        return None

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "ros2_topic")
    monkeypatch.setenv("TFG_GO2_ALLOW_SUPERVISED_PUBLISH", "1")
    monkeypatch.setenv("TFG_GO2_GATE_REPORT_PATH", str(report_path))
    monkeypatch.setenv("ROS_DOMAIN_ID", "17")
    monkeypatch.setenv("OPENAI_API_KEY", "api-key-sentinel")
    monkeypatch.setenv(
        "TFG_GO2_AUTHORITY_KEYRING_FILE", str(tmp_path / "private-keyring.json")
    )
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )
    monkeypatch.setattr("task_manager.runtime.subprocess.run", fake_run)
    completion_events = iter(("queued", "executing"))
    completion_key = AuthorityKey("completion-test", "1", b"C" * 32)
    completion_signer = PhysicalCompletionAuthoritySigner(
        completion_key, nonce_factory=lambda: "pytest-completion-nonce"
    )

    def completion_status_provider(command_id: str) -> dict[str, object] | None:
        if published_envelope is None:
            return None
        try:
            state = next(completion_events)
        except StopIteration:
            return completion_signer.sign(
                {
                    "schema": "tfg.go2.command_bridge.status.v1",
                    "command_id": command_id,
                    "generated_at_ns": time.time_ns(),
                    "state": "completed",
                    "api_name": "Move",
                    "is_stop": False,
                    "evidence": {
                        "command_binding": _physical_completion_command_binding(
                            published_envelope
                        )
                    },
                },
                sequence=1,
            )
        return {
            "schema": "tfg.go2.command_bridge.status.v1",
            "command_id": command_id,
            "state": state,
        }

    runtime = UnitreeRealRuntime(
        motion_safety_gate=_AllowingMotionGate(),
        completion_status_provider=completion_status_provider,
        completion_authority_verifier=PhysicalCompletionAuthorityVerifier(
            completion_key
        ),
        completion_sleep=lambda _seconds: None,
    )
    operator_authorization = OperatorAuthorizationSigner(
        AuthorityKey("runtime-test", "1", b"T" * 32)
    ).sign(
        challenge_id="pytest-confirmation",
        command_id="ros-published-unconfirmed-1",
        action="move_forward",
        target="base",
        parameters={"distance_m": 0.2},
        target_profile="HARDWARE_MICRO_LAB",
        confirmation_count=2,
    )

    result = runtime.execute_locomotion_gait(
        "move_forward",
        {"distance_m": 0.2},
        command_id="ros-published-unconfirmed-1",
        operator_authorization=operator_authorization,
    )

    assert result["hardware_command_sent"] is True
    assert result["ros_command_published"] is True
    assert result["hardware_command_state"] == "completed"
    assert result["hardware_command_reason"] == "correlated_physical_completion"
    assert [event["state"] for event in result["hardware_command_history"]] == [
        "accepted",
        "executing",
        "completed",
    ]
    assert commands
    assert subprocess_envs
    assert GO2_BRIDGE_TOPIC in commands[0]
    assert subprocess_envs[0]["ROS_DOMAIN_ID"] == "17"
    assert subprocess_envs[0]["TFG_GO2_AUTHORITY_KEY_ID"] == "runtime-test"
    assert subprocess_envs[0]["TFG_GO2_COMMAND_SET_APPROVAL_PATH"] == str(approval_path)
    assert "TFG_GO2_AUTHORITY_KEY" not in subprocess_envs[0]
    assert "TFG_GO2_AUTHORITY_KEY_FILE" not in subprocess_envs[0]
    assert "TFG_GO2_AUTHORITY_KEYRING_FILE" not in subprocess_envs[0]
    assert "OPENAI_API_KEY" not in subprocess_envs[0]
    ros_message = json.loads(commands[0][6])
    envelope = json.loads(ros_message["data"])
    assert result["command_id"] == "ros-published-unconfirmed-1"
    assert envelope["command_id"] == result["command_id"]
    assert envelope["authority"]["producer_id"] == "task-manager-runtime-test"
    assert envelope["operator_authorization"] == operator_authorization
    assert (
        envelope["vendor_routing"]["command_set_approval"]["approval_id"]
        == "pytest-runtime-approval"
    )

    from go2_bridge.authority import AuthorityKey, EnvelopeAuthorityVerifier
    from go2_bridge.command_bridge import CommandBridgeCore
    from go2_bridge.envelope_translator import DryRunBridge

    bridge_publisher = DryRunBridge()
    bridge = CommandBridgeCore(
        publisher=bridge_publisher,
        backend="sdk2",
        expected_profile="micro_lab",
        target_mode="HARDWARE_MICRO_LAB",
        gate_report_path=report_path,
        live_safety_provider=lambda: {"age_s": 0.0},
        authority_verifier=EnvelopeAuthorityVerifier(
            AuthorityKey("runtime-test", "1", b"T" * 32),
            expected_producer_id="task-manager-runtime-test",
        ),
        operator_authorization_verifier=OperatorAuthorizationVerifier(
            AuthorityKey("runtime-test", "1", b"T" * 32)
        ),
        command_set_approval_path=approval_path,
        approval_repo_root=tmp_path,
        replay_state_path=tmp_path / "var/go2_command_bridge/replay.json",
        replay_var_root=tmp_path / "var",
        start_worker=False,
        wait_fn=lambda event, _seconds: event.is_set(),
    )
    assert bridge.handle_message(json.dumps(envelope)).accepted is True
    assert bridge.executor.process_next() is True
    assert [command.api_name for command in bridge_publisher.sent] == [
        "Move",
        "StopMove",
    ]


def test_command_set_approval_must_match_bridge_profile(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from task_manager.runtime import UnitreeRealRuntime

    approval_path = _configure_physical_move_authority(monkeypatch, tmp_path)
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MAPPED_LAB")
    runtime = UnitreeRealRuntime(command_set_approval_path=approval_path)

    with pytest.raises(
        RuntimeError, match="expected_profile 'mapped_lab' is not authorized"
    ):
        runtime._require_command_set_approval()


def test_command_set_approval_fails_closed_without_actuating_bridge_profile(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from task_manager.runtime import UnitreeRealRuntime

    approval_path = _configure_physical_move_authority(monkeypatch, tmp_path)
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_ARM_LAB")
    runtime = UnitreeRealRuntime(command_set_approval_path=approval_path)

    with pytest.raises(RuntimeError, match="no tiene un perfil actuante"):
        runtime._require_command_set_approval()


def test_hardware_ros2_topic_transport_blocks_move_without_live_motion_gate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from task_manager.runtime import UnitreeRealRuntime
    from task_manager.runtime import subprocess as runtime_subprocess

    report_path = tmp_path / "report_latest.json"
    _write_complete_go2_gate_report(report_path)
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "ros2_topic")
    monkeypatch.setenv("TFG_GO2_ALLOW_SUPERVISED_PUBLISH", "1")
    monkeypatch.setenv("TFG_GO2_GATE_REPORT_PATH", str(report_path))
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )
    real_run = runtime_subprocess.run

    def reject_ros_publish(command: list[str], **kwargs: object) -> object:
        if command[0] == "ros2":
            pytest.fail("no debe publicar sin gate vivo")
        return real_run(command, **kwargs)

    monkeypatch.setattr("task_manager.runtime.subprocess.run", reject_ros_publish)
    runtime = UnitreeRealRuntime()

    with pytest.raises(RuntimeError, match="falta MotionSafetyGate vivo"):
        runtime.execute_locomotion_gait("move_forward", {"distance_m": 0.2})


def test_hardware_ros2_topic_rejects_open_loop_velocity_gait(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from task_manager.runtime import UnitreeRealRuntime

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "ros2_topic")
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )

    with pytest.raises(RuntimeError, match="limite espacial verificable"):
        UnitreeRealRuntime().execute_locomotion_gait(
            "move_forward",
            {"vx": 0.1},
        )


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

    assert result["hardware_command_sent"] is False
    assert result["ros_command_published"] is True
    assert result["hardware_command_state"] == "dispatching"
    assert (
        result["hardware_command_reason"]
        == "priority_stop_published_without_blocking_wait"
    )
    assert result["hardware_completion_wait_bypassed"] is True
    assert commands


def test_hardware_publish_rejects_mismatched_or_stale_profile_report(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from task_manager.runtime import UnitreeRealRuntime

    report_path = tmp_path / "report_latest.json"
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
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
    """Try every legacy arm switch; the runtime must still remain closed."""
    from task_manager.runtime import UnitreeRealRuntime

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_ARM_LAB")
    evidence_path = tmp_path / "d1-installation.json"
    evidence_path.write_text(
        json.dumps(
            {
                "schema": "tfg.d1.hardware-arm-installation.v1",
                "installed": True,
                "calibrated": True,
                "moveit_validated": True,
                "physical_stop_verified": True,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("TFG_D1_HARDWARE_ARM_CAPABILITY_ENABLE", "1")
    monkeypatch.setenv("TFG_D1_HARDWARE_ARM_INSTALLATION_EVIDENCE", str(evidence_path))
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


def test_real_arm_profiles_cannot_create_action_envelopes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    runtime = _armed_arm_runtime(monkeypatch, tmp_path)

    assert runtime.snapshot()["real_arm_enabled"] is False
    for action in (CommandAction.GRIPPER_OPEN, CommandAction.ARM_STOW):
        with pytest.raises(RuntimeError, match="solo en simulacion"):
            runtime.execute(_arm_command(action))


def test_real_arm_task_pick_is_blocked_even_with_complete_evidence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    runtime = _armed_arm_runtime(monkeypatch, tmp_path)

    with pytest.raises(RuntimeError, match="solo en simulacion"):
        runtime.execute(
            _arm_command(
                CommandAction.PICK_MARKER_OBJECT,
                target=CommandTarget.TASK,
                parameters={"marker_id": 23, "target_name": "marker"},
            )
        )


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

    with pytest.raises(RuntimeError, match="solo en simulacion"):
        runtime.execute(_arm_command(CommandAction.GRIPPER_OPEN))


def test_real_arm_action_blocks_before_installation_evidence_is_considered(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """No evidence can override the simulation-only project scope."""
    from task_manager.runtime import UnitreeRealRuntime

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_ARM_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_ARM_ENABLE", "1")
    monkeypatch.setenv("TFG_D1_HARDWARE_ARM_CAPABILITY_ENABLE", "1")
    monkeypatch.delenv("TFG_D1_HARDWARE_ARM_INSTALLATION_EVIDENCE", raising=False)
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )
    runtime = UnitreeRealRuntime()

    with pytest.raises(RuntimeError, match="solo en simulacion"):
        runtime.execute(_arm_command(CommandAction.GRIPPER_OPEN))


def test_real_arm_set_joint_positions_is_blocked_at_low_level_boundary(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    runtime = _armed_arm_runtime(monkeypatch, tmp_path)

    with pytest.raises(RuntimeError, match="solo en simulacion"):
        runtime.set_arm_joint_positions({"joint_1": 0.5})

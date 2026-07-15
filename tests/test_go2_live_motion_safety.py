from __future__ import annotations

import hashlib
import json
import math
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from task_manager.live_motion_safety import LiveMotionSafetyState
from task_manager.runtime import UnitreeRealRuntime
from tools.go2_command_set_approval import build_approval, write_approval_atomic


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


def _prime_spatial_state(state: LiveMotionSafetyState) -> None:
    state.update_scan(
        _clear_scan(),
        angle_min=-math.pi / 2,
        angle_increment=math.pi / 180,
        range_min=0.1,
        range_max=8.0,
    )
    state.update_odom(x_m=0.0, y_m=0.0)


def _accept_signed_telemetry(
    state: LiveMotionSafetyState,
    *,
    sequence: int,
    remaining_ttl_s: float,
    key_id: str = "telemetry-a",
    generated_at_ns: int = 100_000_000_000,
    battery_soc: float = 0.9,
    motor_temp_c: float = 38.0,
    fault: bool = False,
    mode: str = "ai",
) -> bool:
    return state.accept_signed_telemetry(
        identity={
            "producer_id": "go2-telemetry-adapter",
            "key_id": key_id,
            "key_version": "1",
            "nonce": f"nonce-{key_id}-{sequence}",
        },
        sequence=sequence,
        generated_at_ns=generated_at_ns,
        remaining_ttl_s=remaining_ttl_s,
        battery_soc=battery_soc,
        motor_temp_c=motor_temp_c,
        fault=fault,
        mode=mode,
    )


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


def test_operator_readiness_is_fresh_fail_closed_and_profile_aware() -> None:
    now = {"value": 10.0}
    state = LiveMotionSafetyState(clock=lambda: now["value"])

    initial = state.readiness(target_mode="HARDWARE_MICRO_LAB")
    assert initial["movement_allowed"] is False
    assert "scan_not_seen" in initial["blocking_reasons"]

    _prime_micro_state(state)
    micro = state.readiness(target_mode="HARDWARE_MICRO_LAB")
    assert micro["movement_allowed"] is True
    assert micro["inputs_seen"]["health"] is True

    mapped = state.readiness(target_mode="HARDWARE_MAPPED_LAB")
    assert mapped["navigation_allowed"] is False
    assert "localization_not_seen" in mapped["navigation_blocking_reasons"]
    state.update_localization_quality(0.8)
    assert (
        state.readiness(target_mode="HARDWARE_MAPPED_LAB")["navigation_allowed"] is True
    )

    now["value"] = 12.0
    stale = state.readiness(target_mode="HARDWARE_MICRO_LAB")
    assert stale["movement_allowed"] is False
    assert "odometry_not_fresh" in stale["blocking_reasons"]
    assert "scan_not_fresh" in stale["blocking_reasons"]
    assert stale["input_age_seconds"]["scan"] == pytest.approx(2.0)

    # Actualizar solo odometria no puede ocultar que LiDAR, salud y modo
    # dejaron de publicar.
    now["value"] = 13.1
    state.update_odom(x_m=0.0, y_m=0.0)
    independently_stale = state.readiness(target_mode="HARDWARE_MICRO_LAB")
    assert "scan_not_fresh" in independently_stale["blocking_reasons"]
    assert "health_not_fresh" in independently_stale["blocking_reasons"]
    assert "motion_mode_not_fresh" in independently_stale["blocking_reasons"]


def test_signed_telemetry_attestation_is_required_fresh_and_replay_safe() -> None:
    now = {"value": 20.0}
    state = LiveMotionSafetyState(
        clock=lambda: now["value"],
        require_telemetry_attestation=True,
        telemetry_attestation_max_age_s=1.0,
    )

    missing = state.readiness(target_mode="HARDWARE_MICRO_LAB")
    assert "telemetry_attestation_missing" in missing["blocking_reasons"]
    assert state.gate.allows_move().allowed is False

    assert state.update_telemetry_attestation(ready=True, sequence=5) is False
    assert (
        "telemetry_attestation_missing"
        in state.readiness(target_mode="HARDWARE_MICRO_LAB")["blocking_reasons"]
    )

    assert _accept_signed_telemetry(state, sequence=5, remaining_ttl_s=1.0)
    assert (
        "telemetry_attestation_missing"
        not in state.readiness(target_mode="HARDWARE_MICRO_LAB")["blocking_reasons"]
    )

    snapshot = state.snapshot()["telemetry_attestation"]
    assert snapshot["identity"]["key_id"] == "telemetry-a"
    assert snapshot["sequence"] == 5
    assert snapshot["generated_at_ns"] == 100_000_000_000
    assert snapshot["deadline_monotonic"] == pytest.approx(21.0)

    assert _accept_signed_telemetry(state, sequence=5, remaining_ttl_s=1.0) is False
    replay = state.readiness(target_mode="HARDWARE_MICRO_LAB")
    assert "telemetry_attestation_replay" in replay["blocking_reasons"]

    assert _accept_signed_telemetry(
        state,
        sequence=1,
        remaining_ttl_s=0.2,
        key_id="telemetry-b",
    )
    now["value"] = 20.21
    stale = state.readiness(target_mode="HARDWARE_MICRO_LAB")
    assert "telemetry_attestation_stale" in stale["blocking_reasons"]


def test_raw_health_and_mode_can_close_but_never_open_or_refresh() -> None:
    now = {"value": 30.0}
    state = LiveMotionSafetyState(
        clock=lambda: now["value"],
        require_telemetry_attestation=True,
        telemetry_attestation_max_age_s=1.0,
    )
    _prime_spatial_state(state)
    state.update_health(battery_soc=0.95, motor_temp_c=35.0, fault=False)
    state.update_motion_mode("ai")
    unsigned = state.readiness(target_mode="HARDWARE_MICRO_LAB")
    assert unsigned["inputs_seen"]["health"] is False
    assert unsigned["inputs_seen"]["motion_mode"] is False
    assert _accept_signed_telemetry(state, sequence=1, remaining_ttl_s=0.4)
    assert state.readiness(target_mode="HARDWARE_MICRO_LAB")["movement_allowed"]

    now["value"] = 30.3
    state.update_scan(
        _clear_scan(),
        angle_min=-math.pi / 2,
        angle_increment=math.pi / 180,
        range_min=0.1,
        range_max=8.0,
    )
    state.update_odom(x_m=0.0, y_m=0.0)
    assert (
        state.close_health_from_raw(
            battery_soc=0.95,
            motor_temp_c=35.0,
            fault=False,
        )
        is False
    )
    assert state.close_motion_mode_from_raw("ai") is False

    now["value"] = 30.41
    expired = state.readiness(target_mode="HARDWARE_MICRO_LAB")
    assert expired["movement_allowed"] is False
    assert "telemetry_attestation_stale" in expired["blocking_reasons"]

    assert _accept_signed_telemetry(state, sequence=2, remaining_ttl_s=0.4)
    assert state.close_motion_mode_from_raw("damping") is True
    assert (
        "motion_mode"
        in state.readiness(target_mode="HARDWARE_MICRO_LAB")["blocking_reasons"]
    )

    assert _accept_signed_telemetry(state, sequence=3, remaining_ttl_s=0.4)
    assert (
        state.close_health_from_raw(
            battery_soc=0.1,
            motor_temp_c=35.0,
            fault=False,
        )
        is True
    )
    assert _accept_signed_telemetry(state, sequence=4, remaining_ttl_s=0.4)
    blocked = state.readiness(target_mode="HARDWARE_MICRO_LAB")
    assert blocked["movement_allowed"] is False
    assert "robot_health" in blocked["blocking_reasons"]


def _write_micro_report(path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    from go2_bridge.command_bridge import _current_tracked_worktree_binding

    contract = json.loads(
        (repo_root / "config/lab/go2_real_adapter_contract.json").read_text(
            encoding="utf-8"
        )
    )
    gates = contract["profiles"]["HARDWARE_MICRO_LAB"]["required_runtime_gates"]
    source_binding = _current_tracked_worktree_binding(repo_root=repo_root)
    payload = {
        "schema": "tfg.go2.gate-report.v2",
        "status": "complete",
        "complete": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "canonical_target_profile": "HARDWARE_MICRO_LAB",
        "profile": {"actuating": True, "required_gate_ids": gates},
        "all_required_global_gates_passed": True,
        "all_required_profile_gates_passed": True,
        "all_required_evidence_passed": True,
        "ready_for_adapter_implementation_review": True,
        "control_publish_remains_disabled": True,
        "activation_effect": "none",
        "gates": [
            {
                "id": gate,
                "status": "PASS",
                "evidence_exists": True,
                "fresh": True,
            }
            for gate in gates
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


def _configure_move_authority(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    allowlist_path = repo_root / "config/go2/action_allowlist.yaml"
    now = datetime.now(timezone.utc).replace(microsecond=0)

    def private_file(path: Path, payload: bytes) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        path.chmod(0o600)
        return path

    lowstate_serial = private_file(
        tmp_path / "private/lowstate-serial.json", b"[12, 34]"
    )
    salt = private_file(tmp_path / "private/salt", b"s" * 32)
    stop_evidence = private_file(
        tmp_path / "var/evidence/stop.json", b'{"result":"confirmed"}\n'
    )
    move_evidence = private_file(
        tmp_path / "var/evidence/move.json",
        b'{"bounded":true,"result":"confirmed"}\n',
    )
    approval = build_approval(
        allowlist_path=allowlist_path,
        approval_id="pytest-live-safety-approval",
        approved_by="pytest-supervisor",
        command_set="go2_sport_mode_2026_06",
        api_ids={"StopMove": 1003, "Move": 1008},
        profiles=["micro_lab"],
        firmware="pytest-firmware",
        lowstate_serial_path=lowstate_serial,
        salt_path=salt,
        identity_required_samples=2,
        identity_max_age_s=0.5,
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
        approval,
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
    authority_key = private_file(tmp_path / "private/authority.key", b"L" * 32)
    monkeypatch.delenv("TFG_GO2_AUTHORITY_KEY", raising=False)
    monkeypatch.setenv("TFG_GO2_AUTHORITY_KEY_FILE", str(authority_key))
    monkeypatch.setenv("TFG_GO2_AUTHORITY_KEY_ID", "runtime-live-test")
    monkeypatch.setenv("TFG_GO2_AUTHORITY_KEY_VERSION", "1")
    monkeypatch.setenv("TFG_GO2_AUTHORITY_PRODUCER_ID", "task-manager-live-test")


def test_live_state_is_consulted_in_actual_ros_publish_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    report = tmp_path / "report.json"
    _write_micro_report(report)
    _configure_move_authority(monkeypatch, tmp_path)
    sent: list[list[str]] = []
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    # This test exercises the explicitly armed publish path with a fake ROS
    # publisher; production defaults remain fail-closed when the flag is absent.
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "ros2_topic")
    monkeypatch.setenv("TFG_GO2_ALLOW_SUPERVISED_PUBLISH", "1")
    monkeypatch.setenv("TFG_GO2_GATE_REPORT_PATH", str(report))
    monkeypatch.setenv("TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "commands.jsonl"))
    real_subprocess_run = subprocess.run

    def capture_ros_publish(command: object, **kwargs: object) -> object:
        if isinstance(command, list) and command and command[0] == "git":
            return real_subprocess_run(command, **kwargs)
        sent.append(command)  # type: ignore[arg-type]
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(
        "task_manager.runtime.subprocess.run",
        capture_ros_publish,
    )
    state = LiveMotionSafetyState(clock=lambda: 0.0)
    _prime_micro_state(state)
    from go2_bridge.authority import AuthorityKey
    from go2_bridge.operator_authorization import OperatorAuthorizationSigner

    move_parameters = {
        "dx_m": 0.1,
        "dy_m": 0.0,
        "dyaw_rad": 0.0,
        "vx": 0.2,
        "vy": 0.0,
        "vyaw": 0.0,
        "bounded": True,
        "stop_after": True,
        "requested": {"dx_m": 0.1, "dy_m": 0.0, "dyaw_rad": 0.0},
        "clamped_to_profile_limits": False,
    }
    operator_authorization = OperatorAuthorizationSigner(
        AuthorityKey("runtime-live-test", "1", b"O" * 32)
    ).sign(
        challenge_id="pytest-live-confirmation",
        command_id="live-ros-publish-1",
        action="move_relative",
        target="base",
        parameters=move_parameters,
        target_profile="HARDWARE_MICRO_LAB",
        confirmation_count=2,
    )

    class CompletionVerifier:
        def verify(self, payload: dict[str, object]) -> dict[str, object]:
            authority = payload["authority"]
            assert isinstance(authority, dict)
            return {
                "command_id": payload["command_id"],
                "state": payload["state"],
                "sequence": authority["sequence"],
            }

    def completion_status(_command_id: str) -> dict[str, object] | None:
        if not sent:
            return None
        ros_message = json.loads(sent[0][6])
        envelope = json.loads(ros_message["data"])
        from task_manager.runtime import _physical_completion_command_binding

        return {
            "schema": "tfg.go2.command_bridge.status.v1",
            "command_id": envelope["command_id"],
            "generated_at_ns": 100_000_000_000,
            "state": "completed",
            "api_name": "Move",
            "is_stop": False,
            "evidence": {
                "command_binding": _physical_completion_command_binding(envelope)
            },
            "authority": {
                "producer_id": "go2-bridge",
                "sequence": 1,
                "signature": "test-only",
            },
        }

    runtime = UnitreeRealRuntime(
        motion_safety_gate=state.gate,
        odom_freshness_provider=state.odom_age_s,
        odom_pose_provider=state.pose,
        clock=lambda: 0.0,
        completion_status_provider=completion_status,
        completion_authority_verifier=CompletionVerifier(),
        completion_sleep=lambda _seconds: None,
    )

    result = runtime.execute_relative_move(
        0.1,
        0.0,
        0.0,
        command_id="live-ros-publish-1",
        operator_authorization=operator_authorization,
    )

    assert result["hardware_command_sent"] is True
    assert result["ros_command_published"] is True
    assert result["hardware_command_state"] == "completed"
    assert result["hardware_command_reason"] == "correlated_physical_completion"
    assert result["command_id"] == "live-ros-publish-1"
    assert len(sent) == 1
    ros_message = json.loads(sent[0][6])
    envelope = json.loads(ros_message["data"])
    assert envelope["command_id"] == result["command_id"]
    assert envelope["authority"]["producer_id"] == "task-manager-live-test"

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

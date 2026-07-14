from __future__ import annotations

import hashlib
import json
from itertools import count
import math
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Callable

import pytest

from go2_bridge.command_bridge import (
    AUDIT_TOPIC,
    DEFAULT_REPO_ROOT,
    MOTION_SAFETY_STATE_TOPIC,
    STATUS_TOPIC,
    TELEMETRY_STATUS_TOPIC,
    BridgeRuntimeConfig,
    CommandBridgeCore,
    LiveSafetyLatch,
    PersistentCompletionSequence,
    _current_tracked_worktree_binding,
    build_authenticated_terminal_status,
    build_publisher,
    create_ros_node,
    validate_gate_report,
)
from go2_bridge.authority import (
    AuthorityKey,
    EnvelopeAuthoritySigner,
    EnvelopeAuthorityVerifier,
    LiveSafetyAuthoritySigner,
    LiveSafetyAuthorityVerifier,
    PhysicalCompletionAuthoritySigner,
    PhysicalCompletionAuthorityVerifier,
    sha256_file,
    validate_command_set_approval,
)
from go2_bridge.envelope_translator import DryRunBridge, GO2_BRIDGE_TOPIC
from go2_bridge.operator_authorization import (
    OperatorAuthorizationSigner,
    OperatorAuthorizationVerifier,
)
from go2_bridge.sdk2_publisher import Sdk2BridgePublisher


TEST_AUTHORITY_KEY = AuthorityKey("runtime-test", "1", b"T" * 32)
TEST_PRODUCER_ID = "task-manager-test"
_AUTHORITY_COUNTER = count(1)
ACTION_ALLOWLIST_PATH = (
    Path(__file__).resolve().parents[5] / "config" / "go2" / "action_allowlist.yaml"
)
_CACHED_GATE_SOURCE_BINDING: dict[str, object] | None = None


def _canonical_utc(value: datetime) -> str:
    return (
        value.astimezone(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _canonical_json(payload: dict[str, object]) -> bytes:
    return (
        json.dumps(
            payload,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        + "\n"
    ).encode("ascii")


def _envelope(
    api_name: str,
    api_id: int,
    *,
    is_stop: bool = False,
    capped_velocity: dict[str, float] | None = None,
    parameters: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "schema": "tfg.go2.real_command.v1",
        "topic": GO2_BRIDGE_TOPIC,
        "category": "safety" if is_stop else "locomotion",
        "vendor_routing": {
            "api_name": api_name,
            "api_id": api_id,
            "is_stop": is_stop,
            **(
                {"capped_velocity": capped_velocity}
                if capped_velocity is not None
                else {}
            ),
        },
        "parameters": parameters or {},
    }


def _move(vx: float = 0.1) -> dict[str, object]:
    return _envelope(
        "Move",
        1008,
        capped_velocity={"vx": vx, "vy": 0.0, "vyaw": 0.0},
        parameters={
            "dx_m": 0.1 if vx >= 0 else -0.1,
            "dy_m": 0.0,
            "dyaw_rad": 0.0,
            "bounded": True,
            "stop_after": True,
        },
    )


def _stop() -> dict[str, object]:
    return {
        "schema": "tfg.go2.real_command.v1",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "command_id": "test-stop-command",
        "mode": "hardware",
        "category": "safety",
        "action": "stop",
        "target": "system",
        "parameters": {"zero_motion": True, "clear_queue": True},
        "transport": "ros2_topic",
        "topic": GO2_BRIDGE_TOPIC,
        "msg_type": "std_msgs/msg/String",
        "armed_flags": {
            "motion": False,
            "navigation": False,
            "arm": False,
            "full": False,
        },
        "vendor_routing": {
            "command_set": "go2_sport_mode_2026_06",
            "api_name": "StopMove",
            "api_id": 1003,
            "verify_on_robot": True,
            "profile": "safe_lab",
            "is_stop": True,
            "requires_confirmation": False,
            "physical_send": True,
            "deduplicated": False,
            "rationale": "Parada enrutada a StopMove (nunca Move(0,0,0)).",
        },
    }


def _scan() -> dict[str, object]:
    return _envelope(
        "Move",
        1008,
        capped_velocity={"vx": 0.0, "vy": 0.0, "vyaw": 0.2},
        parameters={
            "scan_pattern": "in_place_360",
            "total_yaw_rad": math.tau,
            "absolute_total_yaw_rad": math.tau,
            "segment_count": 4,
            "segment_yaw_rad": math.pi / 2.0,
            "angular_speed_rad_s": 0.2,
            "segment_duration_s": (math.pi / 2.0) / 0.2,
            "dwell_after_segment_s": 0.0,
            "stop_after_each_segment": True,
            "bounded": True,
            "stop_after": True,
            "perception_expected": True,
        },
    )


def _resign_gate_report(path: Path, payload: dict[str, object]) -> None:
    canonical_payload = {
        key: value for key, value in payload.items() if key != "integrity"
    }
    canonical = json.dumps(
        canonical_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    payload["integrity"] = {
        "algorithm": "sha256",
        "canonical_payload_sha256": hashlib.sha256(canonical).hexdigest(),
        "git_commit_present": True,
        "timestamps_fresh": True,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def _gate_source_binding() -> dict[str, object]:
    global _CACHED_GATE_SOURCE_BINDING
    if _CACHED_GATE_SOURCE_BINDING is None:
        _CACHED_GATE_SOURCE_BINDING = _current_tracked_worktree_binding(
            repo_root=DEFAULT_REPO_ROOT
        )
    return dict(_CACHED_GATE_SOURCE_BINDING)


def _gate_report(
    path: Path,
    profile: str = "HARDWARE_MICRO_LAB",
    *,
    source_binding: dict[str, object] | None = None,
) -> Path:
    contract_path = (
        Path(__file__).resolve().parents[5]
        / "config"
        / "lab"
        / "go2_real_adapter_contract.json"
    )
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    required = contract["profiles"][profile]["required_runtime_gates"]
    source_binding = (
        source_binding if source_binding is not None else _gate_source_binding()
    )
    payload = {
        "schema": "tfg.go2.gate-report.v2",
        "status": "complete",
        "complete": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "canonical_target_profile": profile,
        "profile": {"actuating": True, "required_gate_ids": required},
        "gates": [
            {
                "id": gate_id,
                "required": True,
                "status": "PASS",
                "evidence_exists": True,
                "fresh": True,
            }
            for gate_id in required
        ],
        "all_required_global_gates_passed": True,
        "all_required_profile_gates_passed": True,
        "all_required_evidence_passed": True,
        "ready_for_adapter_implementation_review": True,
        "activation_effect": "none",
        "control_publish_remains_disabled": True,
        "git": {"branch": "test", "commit": source_binding["commit"]},
        "tracked_worktree": source_binding,
        "freshness": {"is_fresh": True, "required_records_fresh": True},
    }
    _resign_gate_report(path, payload)
    return path


def _authorized_move(
    approval: dict[str, object],
    *,
    command_id: str | None = None,
    timestamp: str | None = None,
    nonce: str | None = None,
    sign: bool = True,
) -> dict[str, object]:
    sequence = next(_AUTHORITY_COUNTER)
    envelope = _move()
    envelope.update(
        {
            "timestamp": timestamp or datetime.now(timezone.utc).isoformat(),
            "command_id": command_id or f"test-command-{sequence}",
            "mode": "hardware",
            "transport": "ros2_topic",
            "msg_type": "std_msgs/msg/String",
            "armed_flags": {
                "motion": True,
                "navigation": False,
                "arm": False,
                "full": False,
            },
        }
    )
    routing = envelope["vendor_routing"]
    assert isinstance(routing, dict)
    routing.update(
        {
            "profile": "micro_lab",
            "command_set": "go2_sport_mode_2026_06",
            "verify_on_robot": False,
            "physical_send": True,
            "deduplicated": False,
            "command_set_approval": approval,
        }
    )
    envelope["operator_authorization"] = OperatorAuthorizationSigner(
        TEST_AUTHORITY_KEY
    ).sign(
        challenge_id=f"test-challenge-{sequence}",
        command_id=str(envelope["command_id"]),
        action="move_forward",
        target="base",
        parameters={"distance_m": 0.1},
        target_profile="HARDWARE_MICRO_LAB",
        confirmation_count=2,
    )
    if not sign:
        return envelope
    return EnvelopeAuthoritySigner(
        TEST_AUTHORITY_KEY,
        producer_id=TEST_PRODUCER_ID,
        nonce_factory=lambda: nonce or f"test-nonce-{sequence}",
    ).sign(envelope)


def _approval(
    path: Path,
    *,
    now: datetime | None = None,
) -> tuple[Path, dict[str, object]]:
    current = (now or datetime.now(timezone.utc)).replace(microsecond=0)
    approved_at = current - timedelta(minutes=1)
    repo_root = path.parent
    evidence_dir = repo_root / "var/evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    stop_evidence = evidence_dir / "stop.json"
    move_evidence = evidence_dir / "move.json"
    stop_evidence.write_bytes(b'{"result":"confirmed"}\n')
    move_evidence.write_bytes(b'{"bounded":true,"result":"confirmed"}\n')
    stop_evidence.chmod(0o600)
    move_evidence.chmod(0o600)
    payload = {
        "schema": "tfg.go2.command-set-approval.v2",
        "approval_id": "test-lab-approval",
        "command_set": "go2_sport_mode_2026_06",
        "allowlist_sha256": sha256_file(ACTION_ALLOWLIST_PATH),
        "approved": True,
        "approved_at": _canonical_utc(approved_at),
        "expires_at": _canonical_utc(approved_at + timedelta(minutes=60)),
        "approved_by": "pytest-supervisor",
        "profiles": ["micro_lab"],
        "robot": {
            "model": "Go2",
            "identity": "sha256:" + "2" * 64,
            "identity_scheme": "sha256-salted-v1",
            "identity_version": "lowstate-u32",
            "firmware": "pytest-firmware",
        },
        "identity_observation": {"required_samples": 2, "max_age_s": 2.0},
        "api_ids": {"StopMove": 1003, "Move": 1008},
        "checks": {
            "stopmove_confirmed": True,
            "bounded_move_confirmed": True,
            "human_approval_confirmed": True,
        },
        "evidence": {
            "StopMove": {
                "api_id": 1003,
                "path": "var/evidence/stop.json",
                "sha256": sha256_file(stop_evidence),
                "confirmed_at": _canonical_utc(approved_at),
            },
            "Move": {
                "api_id": 1008,
                "path": "var/evidence/move.json",
                "sha256": sha256_file(move_evidence),
                "confirmed_at": _canonical_utc(approved_at),
                "bounded": True,
            },
        },
        "validity": {"requested_minutes": 60, "maximum_minutes": 480},
        "safety": {
            "activation_effect": "none",
            "ros_used": False,
            "movement_commanded": False,
        },
        "consumer_contract": "tfg.go2.command-set-approval-consumer.v2",
    }
    path.write_bytes(_canonical_json(payload))
    path.chmod(0o600)
    return path, validate_command_set_approval(
        path,
        allowlist_path=ACTION_ALLOWLIST_PATH,
        expected_command_set="go2_sport_mode_2026_06",
        expected_api_ids={"StopMove": 1003, "Move": 1008},
        expected_profile="micro_lab",
        now=current,
        repo_root=repo_root,
    )


def _sdk2_security(
    tmp_path: Path,
    *,
    now: datetime | None = None,
) -> tuple[dict[str, object], dict[str, object]]:
    approval_path, approval = _approval(tmp_path / "approval.json", now=now)
    return (
        {
            "authority_verifier": EnvelopeAuthorityVerifier(
                TEST_AUTHORITY_KEY,
                expected_producer_id=TEST_PRODUCER_ID,
            ),
            "operator_authorization_verifier": OperatorAuthorizationVerifier(
                TEST_AUTHORITY_KEY
            ),
            "command_set_approval_path": approval_path,
            "action_allowlist_path": ACTION_ALLOWLIST_PATH,
            "approval_repo_root": tmp_path,
            "replay_state_path": tmp_path / "var/go2_command_bridge/replay.json",
            "replay_var_root": tmp_path / "var",
        },
        approval,
    )


def _live_safety_payload(
    *,
    target_mode: str = "HARDWARE_MICRO_LAB",
    allowed: bool = True,
    updated_at: datetime | None = None,
) -> dict[str, object]:
    return {
        "schema": "tfg.go2.live-motion-safety.v1",
        "updated_at": (updated_at or datetime.now(timezone.utc)).isoformat(),
        "target_mode": target_mode,
        "movement_allowed": allowed,
        "navigation_allowed": allowed,
        "blocking_reasons": [] if allowed else ["obstacle_interlock"],
        "navigation_blocking_reasons": [] if allowed else ["obstacle_interlock"],
    }


def _signed_live_safety(
    payload: dict[str, object], *, sequence: int, now: datetime
) -> dict[str, object]:
    return LiveSafetyAuthoritySigner(
        TEST_AUTHORITY_KEY,
        producer_id=TEST_PRODUCER_ID,
        nonce_factory=lambda: f"safety-nonce-{sequence}",
        utc_clock=lambda: now,
    ).sign(payload, sequence=sequence)


def _core(
    publisher: object | None = None,
) -> tuple[CommandBridgeCore, list[dict[str, object]], list[dict[str, object]]]:
    statuses: list[dict[str, object]] = []
    audits: list[dict[str, object]] = []
    core = CommandBridgeCore(
        publisher=publisher or DryRunBridge(),  # type: ignore[arg-type]
        backend="dry_run",
        status_callback=statuses.append,
        audit_callback=audits.append,
        start_worker=False,
        wait_fn=lambda event, _seconds: event.is_set(),
    )
    return core, statuses, audits


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("{", "Expecting property name"),
        ("[]", "JSON object"),
        (json.dumps({"schema": "unknown"}), "Schema"),
    ],
)
def test_malformed_envelopes_are_rejected_and_audited(raw: str, expected: str) -> None:
    core, statuses, audits = _core()

    result = core.handle_message(raw)

    assert result.accepted is False
    assert expected in (result.error or "")
    assert statuses[-1]["state"] == "rejected"
    assert audits[-1]["outcome"] == "rejected"
    assert "raw_message" not in audits[-1]


def test_core_revalidates_fixed_input_topic_and_closed_api_set() -> None:
    core, _statuses, audits = _core()
    wrong_topic = _move()
    wrong_topic["topic"] = "/api/sport/request"

    assert not core.handle_message(json.dumps(wrong_topic)).accepted
    assert "topic fijo" in str(audits[-1]["error"])
    assert not core.handle_message(json.dumps(_envelope("Sit", 1009))).accepted
    assert "reviewed allowlist" in str(audits[-1]["error"])
    assert not core.handle_message(json.dumps(_envelope("FrontFlip", 1030))).accepted
    assert "acrobacia" in str(audits[-1]["error"])


def test_valid_command_is_queued_audited_and_executed_without_ros() -> None:
    dry_run = DryRunBridge()
    core, statuses, audits = _core(dry_run)

    result = core.handle_message(json.dumps(_move(0.12)))

    assert result.accepted is True
    assert audits[-1]["outcome"] == "accepted"
    assert statuses[-1]["state"] == "queued"
    assert core.executor.process_next() is True
    assert [command.api_name for command in dry_run.sent] == ["Move", "StopMove"]
    assert statuses[-1]["state"] == "completed"


def test_scan_executes_finite_move_stop_pairs_and_finishes_stopped() -> None:
    dry_run = DryRunBridge()
    core, statuses, _audits = _core(dry_run)

    assert core.handle_message(json.dumps(_scan())).accepted
    assert core.executor.process_next()

    assert [command.api_name for command in dry_run.sent] == [
        "Move",
        "StopMove",
        "Move",
        "StopMove",
        "Move",
        "StopMove",
        "Move",
        "StopMove",
    ]
    assert dry_run.sent[-1].is_stop is True
    assert statuses[-1]["state"] == "completed"
    assert statuses[-1]["executed_steps"] == 8


def test_stop_evicts_pending_motion_and_runs_first_even_when_queue_is_full() -> None:
    dry_run = DryRunBridge()
    statuses: list[dict[str, object]] = []
    core = CommandBridgeCore(
        publisher=dry_run,
        backend="dry_run",
        queue_size=1,
        status_callback=statuses.append,
        start_worker=False,
    )

    assert core.handle_message(json.dumps(_move())).accepted
    full = core.handle_message(json.dumps(_move(0.2)))
    assert not full.accepted and "queue is full" in (full.error or "")
    assert core.handle_message(json.dumps(_stop())).accepted
    assert any(s["state"] == "pending_commands_dropped_for_stop" for s in statuses)

    assert core.executor.process_next()
    assert [command.api_name for command in dry_run.sent] == ["StopMove"]


def test_fake_sdk_client_flows_through_ros_free_core() -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls: list[tuple[float, float, float]] = []

        def Move(self, vx: float, vy: float, vyaw: float) -> int:
            self.calls.append((vx, vy, vyaw))
            return 0

        def StopMove(self) -> int:
            self.calls.append((0.0, 0.0, 0.0))
            return 0

    client = FakeClient()
    publisher = Sdk2BridgePublisher(client=client, armed=True)  # type: ignore[arg-type]
    core, _statuses, _audits = _core(publisher)

    assert core.handle_message(json.dumps(_move(0.08))).accepted
    assert core.executor.process_next()
    assert client.calls == [(0.08, 0.0, 0.0), (0.0, 0.0, 0.0)]


def test_observability_failure_never_blocks_command_or_shutdown_stop() -> None:
    dry_run = DryRunBridge()

    def fail_observability(_payload: dict[str, object]) -> None:
        raise RuntimeError("ROS context is already closed")

    core = CommandBridgeCore(
        publisher=dry_run,
        backend="dry_run",
        status_callback=fail_observability,
        audit_callback=fail_observability,
    )

    assert core.handle_message(json.dumps(_move())).accepted
    core.shutdown()
    core.shutdown()

    assert dry_run.sent
    assert dry_run.sent[-1].api_name == "StopMove"
    assert dry_run.sent[-1].is_stop is True


def test_runtime_config_defaults_to_no_hardware(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "TFG_GO2_BRIDGE_BACKEND",
        "TFG_GO2_BRIDGE_ARMED",
        "TFG_GO2_SDK2_DOMAIN_ID",
        "TFG_GO2_SDK2_INTERFACE",
    ):
        monkeypatch.delenv(name, raising=False)

    config = BridgeRuntimeConfig.from_env()

    assert config.backend == "dry_run"
    assert config.armed is False


def test_sdk2_runtime_config_requires_armed_interface_and_domain(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    for name in (
        "TFG_GO2_AUTHORITY_KEY",
        "TFG_GO2_AUTHORITY_KEY_FILE",
        "TFG_GO2_AUTHORITY_KEY_ID",
        "TFG_GO2_AUTHORITY_KEY_VERSION",
        "TFG_GO2_AUTHORITY_KEYRING_FILE",
        "TFG_GO2_AUTHORITY_PRODUCER_ID",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TFG_GO2_BRIDGE_BACKEND", "sdk2")
    with pytest.raises(RuntimeError, match="ARMED=1"):
        BridgeRuntimeConfig.from_env()

    monkeypatch.setenv("TFG_GO2_BRIDGE_ARMED", "1")
    with pytest.raises(RuntimeError, match="INTERFACE"):
        BridgeRuntimeConfig.from_env()

    monkeypatch.setenv("TFG_GO2_SDK2_DOMAIN_ID", "0")
    monkeypatch.setenv("TFG_GO2_SDK2_INTERFACE", "enp2s0")
    with pytest.raises(RuntimeError, match="actuating TFG_TARGET_MODE"):
        BridgeRuntimeConfig.from_env()

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv(
        "TFG_GO2_GATE_REPORT_PATH", str(_gate_report(tmp_path / "gate.json"))
    )
    config = BridgeRuntimeConfig.from_env()
    assert config.sdk2_domain_id == 0
    assert config.sdk2_interface == "enp2s0"
    assert config.expected_profile == "micro_lab"
    assert config.authority_keys == ()
    assert config.authority_error is not None

    monkeypatch.setenv("TFG_GO2_AUTHORITY_KEY", "K" * 32)
    monkeypatch.setenv("TFG_GO2_AUTHORITY_KEY_ID", "runtime-test")
    monkeypatch.setenv("TFG_GO2_AUTHORITY_KEY_VERSION", "1")
    monkeypatch.setenv("TFG_GO2_AUTHORITY_PRODUCER_ID", TEST_PRODUCER_ID)
    configured = BridgeRuntimeConfig.from_env()
    assert len(configured.authority_keys) == 1
    assert configured.authority_producer_id == TEST_PRODUCER_ID
    assert configured.authority_error is None


def test_gate_report_requires_exact_contract_gate_set_and_individual_passes(
    tmp_path: Path,
) -> None:
    report_path = _gate_report(tmp_path / "gate.json")
    valid = validate_gate_report(
        report_path,
        target_mode="HARDWARE_MICRO_LAB",
    )
    assert valid["all_required_evidence_passed"] is True

    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["gates"][0]["status"] = "PENDING"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(RuntimeError, match="required_gate_statuses"):
        validate_gate_report(report_path, target_mode="HARDWARE_MICRO_LAB")

    report = json.loads(_gate_report(report_path).read_text(encoding="utf-8"))
    report["profile"]["required_gate_ids"] = report["profile"]["required_gate_ids"][:-1]
    report_path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(RuntimeError, match="required_gate_ids"):
        validate_gate_report(report_path, target_mode="HARDWARE_MICRO_LAB")

    report = json.loads(_gate_report(report_path).read_text(encoding="utf-8"))
    report["gates"].append({"id": "unknown_gate", "status": "PASS"})
    report_path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(RuntimeError, match="known_gate_ids"):
        validate_gate_report(report_path, target_mode="HARDWARE_MICRO_LAB")

    report = json.loads(_gate_report(report_path).read_text(encoding="utf-8"))
    report["gates"].append([])
    report_path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(RuntimeError, match="well_formed_gates"):
        validate_gate_report(report_path, target_mode="HARDWARE_MICRO_LAB")

    with pytest.raises(ValueError, match="1..3600"):
        validate_gate_report(
            _gate_report(report_path),
            target_mode="HARDWARE_MICRO_LAB",
            max_age_s=math.inf,
        )


def test_gate_report_rejects_duplicate_gate_rows(tmp_path: Path) -> None:
    report_path = _gate_report(tmp_path / "gate.json")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["gates"].append(dict(report["gates"][0]))
    report_path.write_text(json.dumps(report), encoding="utf-8")

    with pytest.raises(RuntimeError, match="no_duplicate_gates"):
        validate_gate_report(report_path, target_mode="HARDWARE_MICRO_LAB")


def test_gate_report_binds_exact_current_commit_content_type_and_permissions(
    tmp_path: Path,
) -> None:
    repo_root = tmp_path / "repo"
    (repo_root / "bin").mkdir(parents=True)
    (repo_root / "a.txt").write_bytes(b"alpha\n")
    (repo_root / "a.txt").chmod(0o640)
    (repo_root / "bin" / "run.sh").write_bytes(b"#!/bin/sh\n")
    (repo_root / "bin" / "run.sh").chmod(0o751)
    (repo_root / "current").symlink_to("a.txt")
    commit = "1" * 40
    current_commit = [commit]
    calls: list[list[str]] = []

    def git_runner(arguments: list[str]) -> SimpleNamespace:
        calls.append(arguments)
        assert arguments[:3] == ["git", "-C", str(repo_root)]
        if arguments[3:] == ["rev-parse", "HEAD"]:
            return SimpleNamespace(
                returncode=0,
                stdout=f"{current_commit[0]}\n".encode("ascii"),
            )
        if arguments[3:] == ["ls-files", "-z"]:
            return SimpleNamespace(
                returncode=0,
                stdout=b"current\0bin/run.sh\0a.txt\0",
            )
        raise AssertionError(f"unexpected Git command: {arguments}")

    binding = _current_tracked_worktree_binding(
        repo_root=repo_root,
        git_runner=git_runner,
    )
    assert binding == {
        "format": "tfg.go2.tracked-worktree.v1",
        "algorithm": "sha256",
        "commit": commit,
        "sha256": "81084298a0889706adf40ea273e34c5370a753deb2b1fbecec2afa824950974e",
        "tracked_file_count": 3,
    }
    report_path = _gate_report(
        tmp_path / "gate-bound.json",
        source_binding=binding,
    )
    validate_gate_report(
        report_path,
        target_mode="HARDWARE_MICRO_LAB",
        repo_root=repo_root,
        git_runner=git_runner,
    )
    assert all(isinstance(call, list) for call in calls)

    (repo_root / "a.txt").write_bytes(b"changed\n")
    with pytest.raises(RuntimeError, match="worktree rastreado actual"):
        validate_gate_report(
            report_path,
            target_mode="HARDWARE_MICRO_LAB",
            repo_root=repo_root,
            git_runner=git_runner,
        )

    (repo_root / "a.txt").write_bytes(b"alpha\n")
    current_commit[0] = "2" * 40
    with pytest.raises(RuntimeError, match="commit actual"):
        validate_gate_report(
            report_path,
            target_mode="HARDWARE_MICRO_LAB",
            repo_root=repo_root,
            git_runner=git_runner,
        )


@pytest.mark.parametrize(
    "mutation",
    [
        lambda binding: binding.pop("sha256"),
        lambda binding: binding.__setitem__("unexpected", True),
        lambda binding: binding.__setitem__("algorithm", "sha512"),
        lambda binding: binding.__setitem__("tracked_file_count", True),
    ],
)
def test_gate_report_rejects_missing_or_malformed_source_binding_fields(
    tmp_path: Path,
    mutation: Callable[[dict[str, object]], object],
) -> None:
    report_path = _gate_report(tmp_path / "gate-malformed-binding.json")
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    binding = payload["tracked_worktree"]
    assert isinstance(binding, dict)
    mutation(binding)
    _resign_gate_report(report_path, payload)

    def unexpected_git_call(_arguments: list[str]) -> object:
        raise AssertionError("malformed source binding must fail before invoking Git")

    with pytest.raises(RuntimeError, match="tracked_worktree v2"):
        validate_gate_report(
            report_path,
            target_mode="HARDWARE_MICRO_LAB",
            repo_root=tmp_path,
            git_runner=unexpected_git_call,
        )


def test_programmatic_sdk2_publisher_cannot_bypass_profile_and_gate() -> None:
    with pytest.raises(RuntimeError, match="actuating profile"):
        build_publisher(
            BridgeRuntimeConfig(
                backend="sdk2",
                armed=True,
                sdk2_domain_id=0,
                sdk2_interface="enp2s0",
            )
        )


def test_sdk2_core_requires_fresh_authorized_profile_bound_envelope(
    tmp_path: Path,
) -> None:
    report = _gate_report(tmp_path / "gate.json")
    security, approval = _sdk2_security(tmp_path)
    core = CommandBridgeCore(
        publisher=DryRunBridge(),
        backend="sdk2",
        expected_profile="micro_lab",
        target_mode="HARDWARE_MICRO_LAB",
        gate_report_path=report,
        live_safety_provider=lambda: {"age_s": 0.0},
        start_worker=False,
        **security,
    )

    assert not core.handle_message(json.dumps(_move())).accepted
    authorized = _authorized_move(approval)
    assert core.handle_message(json.dumps(authorized)).accepted

    stale = _authorized_move(
        approval,
        timestamp="2025-01-01T00:00:00+00:00",
    )
    assert not core.handle_message(json.dumps(stale)).accepted

    unverified = _authorized_move(approval, sign=False)
    routing = unverified["vendor_routing"]
    assert isinstance(routing, dict)
    routing["verify_on_robot"] = True
    unverified = EnvelopeAuthoritySigner(
        TEST_AUTHORITY_KEY,
        producer_id=TEST_PRODUCER_ID,
        nonce_factory=lambda: "test-unverified-nonce",
    ).sign(unverified)
    result = core.handle_message(json.dumps(unverified))
    assert not result.accepted
    assert "confirmar el command-set" in str(result.error)


def test_bridge_rejects_approval_that_omits_the_active_profile(tmp_path: Path) -> None:
    report = _gate_report(tmp_path / "gate-mapped.json", profile="HARDWARE_MAPPED_LAB")
    security, approval = _sdk2_security(tmp_path)
    envelope = _authorized_move(approval, sign=False)
    routing = envelope["vendor_routing"]
    flags = envelope["armed_flags"]
    assert isinstance(routing, dict)
    assert isinstance(flags, dict)
    routing["profile"] = "mapped_lab"
    flags["navigation"] = True
    envelope = EnvelopeAuthoritySigner(
        TEST_AUTHORITY_KEY,
        producer_id=TEST_PRODUCER_ID,
        nonce_factory=lambda: "mapped-profile-nonce",
    ).sign(envelope)
    core = CommandBridgeCore(
        publisher=DryRunBridge(),
        backend="sdk2",
        expected_profile="mapped_lab",
        target_mode="HARDWARE_MAPPED_LAB",
        gate_report_path=report,
        live_safety_provider=lambda: {"age_s": 0.0},
        start_worker=False,
        **security,
    )

    rejected = core.handle_message(json.dumps(envelope))

    assert rejected.accepted is False
    assert "expected_profile 'mapped_lab' is not authorized" in str(rejected.error)


def test_upstream_command_id_survives_bridge_admission_and_status(
    tmp_path: Path,
) -> None:
    report = _gate_report(tmp_path / "gate.json")
    security, approval = _sdk2_security(tmp_path)
    statuses: list[dict[str, object]] = []
    core = CommandBridgeCore(
        publisher=DryRunBridge(),
        backend="sdk2",
        expected_profile="micro_lab",
        target_mode="HARDWARE_MICRO_LAB",
        gate_report_path=report,
        live_safety_provider=lambda: {"age_s": 0.0},
        status_callback=statuses.append,
        start_worker=False,
        **security,
    )
    envelope = _authorized_move(
        approval,
        command_id="voice-20260713-001",
    )

    result = core.handle_message(json.dumps(envelope))

    assert result.accepted is True
    assert result.command_id == "voice-20260713-001"
    assert statuses[-1]["command_id"] == "voice-20260713-001"


def test_duplicate_non_stop_command_id_is_rejected(tmp_path: Path) -> None:
    report = _gate_report(tmp_path / "gate.json")
    security, approval = _sdk2_security(tmp_path)
    core = CommandBridgeCore(
        publisher=DryRunBridge(),
        backend="sdk2",
        expected_profile="micro_lab",
        target_mode="HARDWARE_MICRO_LAB",
        gate_report_path=report,
        live_safety_provider=lambda: {"age_s": 0.0},
        start_worker=False,
        **security,
    )
    envelope = _authorized_move(
        approval,
        command_id="voice-duplicate-1",
    )

    assert core.handle_message(json.dumps(envelope)).accepted is True
    duplicate = core.handle_message(json.dumps(envelope))

    assert duplicate.accepted is False
    assert "command_id duplicado" in str(duplicate.error)


def test_duplicate_nonce_is_rejected_even_with_a_new_command_id(
    tmp_path: Path,
) -> None:
    report = _gate_report(tmp_path / "gate.json")
    security, approval = _sdk2_security(tmp_path)
    core = CommandBridgeCore(
        publisher=DryRunBridge(),
        backend="sdk2",
        expected_profile="micro_lab",
        target_mode="HARDWARE_MICRO_LAB",
        gate_report_path=report,
        live_safety_provider=lambda: {"age_s": 0.0},
        start_worker=False,
        **security,
    )
    first = _authorized_move(
        approval,
        command_id="voice-nonce-1",
        nonce="shared-nonce",
    )
    second = _authorized_move(
        approval,
        command_id="voice-nonce-2",
        nonce="shared-nonce",
    )

    assert core.handle_message(json.dumps(first)).accepted is True
    replay = core.handle_message(json.dumps(second))

    assert replay.accepted is False
    assert "nonce duplicado" in str(replay.error)


def test_replay_identity_persists_across_bridge_restart(tmp_path: Path) -> None:
    report = _gate_report(tmp_path / "gate.json")
    security, approval = _sdk2_security(tmp_path)
    envelope = _authorized_move(
        approval,
        command_id="restart-replay-command",
        nonce="restart-replay-nonce",
    )
    common = {
        "backend": "sdk2",
        "expected_profile": "micro_lab",
        "target_mode": "HARDWARE_MICRO_LAB",
        "gate_report_path": report,
        "live_safety_provider": lambda: {"age_s": 0.0},
        "start_worker": False,
        **security,
    }

    first = CommandBridgeCore(publisher=DryRunBridge(), **common)
    assert first.handle_message(json.dumps(envelope)).accepted is True
    assert first.replay_status()["configured"] is True

    restarted = CommandBridgeCore(publisher=DryRunBridge(), **common)
    replay = restarted.handle_message(json.dumps(envelope))

    assert replay.accepted is False
    assert "duplicado" in str(replay.error)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload.__setitem__("unexpected", True),
        lambda payload: payload.__setitem__("category", "locomotion"),
        lambda payload: payload.__setitem__("transport", "audit_log"),
        lambda payload: payload["parameters"].__setitem__("clear_queue", False),
        lambda payload: payload["vendor_routing"].__setitem__(
            "capped_velocity", {"vx": 0.0}
        ),
    ],
)
def test_unsigned_stopmove_requires_the_exact_runtime_envelope(mutate) -> None:
    core, _statuses, _audits = _core()
    envelope = _stop()
    mutate(envelope)

    rejected = core.handle_message(json.dumps(envelope))

    assert rejected.accepted is False
    assert "StopMove estricto" in str(rejected.error)


def test_unsigned_stop_remains_available_but_unsigned_move_never_is(
    tmp_path: Path,
) -> None:
    core = CommandBridgeCore(
        publisher=DryRunBridge(),
        backend="sdk2",
        expected_profile="micro_lab",
        target_mode="HARDWARE_MICRO_LAB",
        gate_report_path=_gate_report(tmp_path / "gate.json"),
        start_worker=False,
    )

    assert core.handle_message(json.dumps(_stop())).accepted is True
    unsigned_move = _authorized_move({}, sign=False)
    rejected = core.handle_message(json.dumps(unsigned_move))

    assert rejected.accepted is False
    assert "authority verifier unavailable" in str(rejected.error)


def test_sdk2_command_clock_skew_is_bounded_after_valid_signature(
    tmp_path: Path,
) -> None:
    now = datetime.now(timezone.utc)
    report = _gate_report(tmp_path / "gate.json")
    security, approval = _sdk2_security(tmp_path, now=now)
    core = CommandBridgeCore(
        publisher=DryRunBridge(),
        backend="sdk2",
        expected_profile="micro_lab",
        target_mode="HARDWARE_MICRO_LAB",
        gate_report_path=report,
        command_max_age_s=10.0,
        command_future_skew_s=1.0,
        live_safety_provider=lambda: {"age_s": 0.0},
        utc_clock=lambda: now,
        start_worker=False,
        **security,
    )

    future = _authorized_move(
        approval,
        timestamp=(now + timedelta(seconds=2)).isoformat(),
    )
    stale = _authorized_move(
        approval,
        timestamp=(now - timedelta(seconds=11)).isoformat(),
    )

    assert "futuro" in str(core.handle_message(json.dumps(future)).error)
    assert "obsoleto" in str(core.handle_message(json.dumps(stale)).error)


def test_queued_sdk_move_revalidates_expiring_authority(tmp_path: Path) -> None:
    now = {"value": datetime.now(timezone.utc)}
    report = _gate_report(tmp_path / "gate.json")
    security, approval = _sdk2_security(tmp_path, now=now["value"])
    dry_run = DryRunBridge()
    core = CommandBridgeCore(
        publisher=dry_run,
        backend="sdk2",
        expected_profile="micro_lab",
        target_mode="HARDWARE_MICRO_LAB",
        gate_report_path=report,
        live_safety_provider=lambda: {"age_s": 0.0},
        utc_clock=lambda: now["value"],
        start_worker=False,
        **security,
    )
    envelope = _authorized_move(
        approval,
        timestamp=now["value"].isoformat(),
    )
    assert core.handle_message(json.dumps(envelope)).accepted

    now["value"] = now["value"].replace(microsecond=0) + timedelta(seconds=901)
    assert core.executor.process_next()

    assert dry_run.sent == []


def test_sdk2_status_failure_never_promotes_dispatch_to_completed(
    tmp_path: Path,
) -> None:
    class RaisingStatusPublisher(DryRunBridge):
        @staticmethod
        def status() -> dict[str, object]:
            raise RuntimeError("status unavailable")

    report = _gate_report(tmp_path / "gate.json")
    security, approval = _sdk2_security(tmp_path)
    statuses: list[dict[str, object]] = []
    publisher = RaisingStatusPublisher()
    core = CommandBridgeCore(
        publisher=publisher,
        backend="sdk2",
        expected_profile="micro_lab",
        target_mode="HARDWARE_MICRO_LAB",
        gate_report_path=report,
        live_safety_provider=lambda: {"age_s": 0.0},
        status_callback=statuses.append,
        start_worker=False,
        **security,
    )
    assert core.handle_message(json.dumps(_authorized_move(approval))).accepted

    assert core.executor.process_next()

    assert statuses[-1]["state"] == "dispatched_unconfirmed"
    assert not any(state["state"] == "completed" for state in statuses)


def test_sdk2_terminal_attestation_failure_blocks_completion_and_next_move(
    tmp_path: Path,
) -> None:
    report = _gate_report(tmp_path / "gate.json")
    security, approval = _sdk2_security(tmp_path)
    observed: list[str] = []

    def status_callback(payload: dict[str, object]) -> None:
        state = str(payload.get("state") or "")
        observed.append(state)
        if state in {"completed", "execution_error", "stop_executed", "stop_failed"}:
            raise OSError("terminal status sink unavailable")

    publisher = DryRunBridge()
    core = CommandBridgeCore(
        publisher=publisher,
        backend="sdk2",
        expected_profile="micro_lab",
        target_mode="HARDWARE_MICRO_LAB",
        gate_report_path=report,
        live_safety_provider=lambda: {"age_s": 0.0},
        status_callback=status_callback,
        physical_completion_begin=lambda _item: object(),
        physical_completion_wait=lambda _item, _baseline: {"predicate": "verified"},
        start_worker=False,
        **security,
    )
    first = core.handle_message(json.dumps(_authorized_move(approval)))
    assert first.accepted

    assert core.executor.process_next()
    health = core.executor.status()
    assert health["terminal_attestation_healthy"] is False
    assert health["movement_blocked"] is True
    assert "completed" in observed

    second = core.handle_message(json.dumps(_authorized_move(approval)))
    assert not second.accepted
    assert "terminal attestation failure" in str(second.error)


def test_sdk2_core_fails_closed_without_live_motion_safety(tmp_path: Path) -> None:
    report = _gate_report(tmp_path / "gate.json")
    security, approval = _sdk2_security(tmp_path)
    core = CommandBridgeCore(
        publisher=DryRunBridge(),
        backend="sdk2",
        expected_profile="micro_lab",
        target_mode="HARDWARE_MICRO_LAB",
        gate_report_path=report,
        start_worker=False,
        **security,
    )

    result = core.handle_message(json.dumps(_authorized_move(approval)))

    assert not result.accepted
    assert "motion_safety_state vivo" in str(result.error)


def test_queued_sdk_move_rechecks_live_safety_before_publisher_call(
    tmp_path: Path,
) -> None:
    report = _gate_report(tmp_path / "gate.json")
    security, approval = _sdk2_security(tmp_path)
    allowed = {"value": True}

    def live_gate() -> dict[str, object]:
        if not allowed["value"]:
            raise RuntimeError("live safety became blocked")
        return {"age_s": 0.0}

    dry_run = DryRunBridge()
    statuses: list[dict[str, object]] = []
    core = CommandBridgeCore(
        publisher=dry_run,
        backend="sdk2",
        expected_profile="micro_lab",
        target_mode="HARDWARE_MICRO_LAB",
        gate_report_path=report,
        live_safety_provider=live_gate,
        status_callback=statuses.append,
        start_worker=False,
        **security,
    )
    assert core.handle_message(json.dumps(_authorized_move(approval))).accepted

    allowed["value"] = False
    assert core.executor.process_next()

    assert dry_run.sent == []
    assert statuses[-1]["state"] == "execution_error"
    assert "live safety became blocked" in str(statuses[-1]["error"])


def test_safety_loss_requests_one_priority_stop_until_recovered(tmp_path: Path) -> None:
    report = _gate_report(tmp_path / "gate.json")
    allowed = {"value": False}

    def live_gate() -> dict[str, object]:
        if not allowed["value"]:
            raise RuntimeError("blocked")
        return {"age_s": 0.0}

    dry_run = DryRunBridge()
    core = CommandBridgeCore(
        publisher=dry_run,
        backend="sdk2",
        expected_profile="micro_lab",
        target_mode="HARDWARE_MICRO_LAB",
        gate_report_path=report,
        live_safety_provider=live_gate,
        start_worker=False,
    )

    assert core.enforce_safety_now() is True
    assert core.enforce_safety_now() is False
    assert core.executor.process_next()
    assert [item.api_name for item in dry_run.sent] == ["StopMove"]

    allowed["value"] = True
    assert core.enforce_safety_now() is False
    allowed["value"] = False
    assert core.enforce_safety_now() is True


def test_live_safety_latch_rejects_stale_wrong_mode_and_blocked_state() -> None:
    now = {"value": 10.0}
    utc_now = {"value": datetime.now(timezone.utc)}
    latch = LiveSafetyLatch(
        max_age_s=1.0,
        clock=lambda: now["value"],
        utc_clock=lambda: utc_now["value"],
        authority_verifier=LiveSafetyAuthorityVerifier(
            TEST_AUTHORITY_KEY,
            expected_producer_id=TEST_PRODUCER_ID,
            utc_clock=lambda: utc_now["value"],
        ),
    )

    with pytest.raises(RuntimeError, match="Falta"):
        latch.require_movement(target_mode="HARDWARE_MICRO_LAB")

    latch.update_raw(
        json.dumps(
            _signed_live_safety(
                _live_safety_payload(updated_at=utc_now["value"]),
                sequence=1,
                now=utc_now["value"],
            )
        )
    )
    assert latch.require_movement(target_mode="HARDWARE_MICRO_LAB")["age_s"] == 0.0

    with pytest.raises(RuntimeError, match="no coincide"):
        latch.require_movement(target_mode="HARDWARE_FULL_LAB")

    latch.update_raw(
        json.dumps(
            _signed_live_safety(
                _live_safety_payload(allowed=False, updated_at=utc_now["value"]),
                sequence=2,
                now=utc_now["value"],
            )
        )
    )
    with pytest.raises(RuntimeError, match="obstacle_interlock"):
        latch.require_movement(target_mode="HARDWARE_MICRO_LAB")

    latch.update_raw(
        json.dumps(
            _signed_live_safety(
                _live_safety_payload(updated_at=utc_now["value"]),
                sequence=3,
                now=utc_now["value"],
            )
        )
    )
    now["value"] = 11.1
    with pytest.raises(RuntimeError, match="obsoleto"):
        latch.require_movement(target_mode="HARDWARE_MICRO_LAB")


def test_generic_ros_publisher_cannot_forge_live_safety_allowance() -> None:
    utc_now = datetime.now(timezone.utc)
    latch = LiveSafetyLatch(
        max_age_s=1.0,
        clock=lambda: 10.0,
        utc_clock=lambda: utc_now,
        authority_verifier=LiveSafetyAuthorityVerifier(
            TEST_AUTHORITY_KEY,
            expected_producer_id=TEST_PRODUCER_ID,
            utc_clock=lambda: utc_now,
        ),
    )
    unsigned = _live_safety_payload(updated_at=utc_now)

    status = latch.update_raw(json.dumps(unsigned))

    assert status["last_payload_authenticated"] is False
    with pytest.raises(RuntimeError, match="bloqueado|autoridad HMAC"):
        latch.require_movement(target_mode="HARDWARE_MICRO_LAB")

    signed = _signed_live_safety(unsigned, sequence=1, now=utc_now)
    latch.update_raw(json.dumps(signed))
    assert (
        latch.require_movement(target_mode="HARDWARE_MICRO_LAB")[
            "authentication_boundary"
        ]
        == "application_hmac_v1"
    )


@pytest.mark.parametrize("source_offset_s", [-1.1, 1.1])
def test_live_safety_latch_rejects_replayed_or_future_source_timestamp(
    source_offset_s: float,
) -> None:
    utc_now = datetime.now(timezone.utc)
    latch = LiveSafetyLatch(
        max_age_s=1.0,
        clock=lambda: 10.0,
        utc_clock=lambda: utc_now,
        authority_verifier=LiveSafetyAuthorityVerifier(
            TEST_AUTHORITY_KEY,
            expected_producer_id=TEST_PRODUCER_ID,
            utc_clock=lambda: utc_now,
        ),
    )
    source_time = utc_now + timedelta(seconds=source_offset_s)
    latch.update_raw(
        json.dumps(
            _signed_live_safety(
                _live_safety_payload(updated_at=source_time),
                sequence=1,
                now=utc_now,
            )
        )
    )

    with pytest.raises(RuntimeError, match="timestamp obsoleto o futuro"):
        latch.require_movement(target_mode="HARDWARE_MICRO_LAB")


def test_malformed_scan_never_degrades_to_an_ordinary_move() -> None:
    dry_run = DryRunBridge()
    core, _statuses, _audits = _core(dry_run)
    malformed = _scan()
    routing = malformed["vendor_routing"]
    assert isinstance(routing, dict)
    capped = routing["capped_velocity"]
    assert isinstance(capped, dict)
    capped["vx"] = 0.1

    result = core.handle_message(json.dumps(malformed))

    assert not result.accepted
    assert "no puede incluir traslacion" in str(result.error)
    assert dry_run.sent == []


def test_priority_stop_bypasses_a_blocked_normal_sdk_call() -> None:
    class BlockingPublisher:
        def __init__(self) -> None:
            self.move_started = threading.Event()
            self.release_move = threading.Event()
            self.priority_stopped = threading.Event()
            self.events: list[str] = []

        def publish(self, command: object) -> None:
            if command.api_name == "Move":
                self.events.append("move_started")
                self.move_started.set()
                self.release_move.wait(3.0)
                self.events.append("move_returned")

        def publish_priority_stop(self, _command: object) -> None:
            self.events.append("priority_stop")
            self.priority_stopped.set()

        @staticmethod
        def status() -> dict[str, object]:
            return {"backend": "sdk2"}

    publisher = BlockingPublisher()
    statuses: list[dict[str, object]] = []
    core = CommandBridgeCore(  # type: ignore[arg-type]
        publisher=publisher,
        backend="dry_run",
        status_callback=statuses.append,
    )
    assert core.handle_message(json.dumps(_move())).accepted
    assert publisher.move_started.wait(1.0)

    stop_result = core.handle_message(json.dumps(_stop()))
    assert stop_result.accepted
    assert publisher.priority_stopped.wait(0.5)
    assert not any(
        event.get("command_id") == stop_result.command_id
        and event.get("state") == "priority_stop_dispatched"
        for event in statuses
    )

    publisher.release_move.set()
    deadline = time.monotonic() + 1.0
    while (
        not any(
            event.get("command_id") == stop_result.command_id
            and event.get("state") == "priority_stop_dispatched"
            for event in statuses
        )
        and time.monotonic() < deadline
    ):
        time.sleep(0.01)

    assert publisher.events[:4] == [
        "move_started",
        "priority_stop",
        "move_returned",
        "priority_stop",
    ]
    core.shutdown()

    assert publisher.events[-1] == "priority_stop"
    assert publisher.events.count("priority_stop") == 3


def test_failed_priority_stop_keeps_later_movement_blocked() -> None:
    class FirstStopFailsPublisher(DryRunBridge):
        def __init__(self) -> None:
            super().__init__()
            self.stop_calls = 0
            self.move_sent = threading.Event()

        def publish(self, command: object) -> None:
            if command.api_name == "Move":
                self.move_sent.set()
            super().publish(command)

        def publish_priority_stop(self, command: object) -> None:
            self.stop_calls += 1
            if self.stop_calls == 1:
                raise RuntimeError("priority stop failed")
            super().publish(command)

    publisher = FirstStopFailsPublisher()
    statuses: list[dict[str, object]] = []
    core = CommandBridgeCore(
        publisher=publisher,
        backend="dry_run",
        status_callback=statuses.append,
        priority_stop_wait_s=0.05,
    )
    stop_result = core.handle_message(json.dumps(_stop()))
    assert stop_result.accepted
    deadline = time.monotonic() + 1.0
    while (
        not any(
            event.get("command_id") == stop_result.command_id
            and event.get("state") == "priority_stop_failed"
            for event in statuses
        )
        and time.monotonic() < deadline
    ):
        time.sleep(0.01)

    move_result = core.handle_message(json.dumps(_move()))
    assert move_result.accepted
    deadline = time.monotonic() + 1.0
    while (
        not any(
            event.get("command_id") == move_result.command_id
            and event.get("state") == "execution_error"
            for event in statuses
        )
        and time.monotonic() < deadline
    ):
        time.sleep(0.01)

    assert publisher.move_sent.is_set() is False
    assert any(
        event.get("command_id") == move_result.command_id
        and "Priority StopMove pending or failed" in str(event.get("error"))
        for event in statuses
    )
    core.shutdown()


def test_timed_out_stop_is_retried_and_fresh_success_releases_later_move() -> None:
    class BlockingFirstStopPublisher(DryRunBridge):
        def __init__(self) -> None:
            super().__init__()
            self.first_stop_started = threading.Event()
            self.release_first_stop = threading.Event()
            self.move_sent = threading.Event()
            self.stop_calls = 0
            self.events: list[str] = []
            self.lock = threading.Lock()

        def publish(self, command: object) -> None:
            if command.api_name == "Move":
                self.events.append("move")
                self.move_sent.set()
            super().publish(command)

        def publish_priority_stop(self, command: object) -> None:
            with self.lock:
                self.stop_calls += 1
                call_number = self.stop_calls
            self.events.append(f"stop_{call_number}_start")
            if call_number == 1:
                self.first_stop_started.set()
                self.release_first_stop.wait(2.0)
            self.events.append(f"stop_{call_number}_end")
            super().publish(command)

    publisher = BlockingFirstStopPublisher()
    core = CommandBridgeCore(
        publisher=publisher,
        backend="dry_run",
        priority_stop_timeout_s=0.05,
        priority_stop_wait_s=1.0,
    )
    assert core.handle_message(json.dumps(_stop())).accepted
    assert publisher.first_stop_started.wait(0.5)
    second = _stop()
    second["command_id"] = "test-stop-command-2"
    assert core.handle_message(json.dumps(second)).accepted
    # The first SDK call is detached after its deadline. A fresh StopMove attempt
    # may then prove the stop without waiting for the hung call to return.
    assert core.handle_message(json.dumps(_move(0.2))).accepted

    assert publisher.move_sent.wait(1.0)
    assert publisher.stop_calls == 2
    assert publisher.events.index("stop_2_end") < publisher.events.index("move")
    publisher.release_first_stop.set()
    deadline = time.monotonic() + 1.0
    while (
        not publisher.sent or publisher.sent[-1].api_name != "StopMove"
    ) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert publisher.sent[-1].api_name == "StopMove"
    assert publisher.stop_calls == 2

    core.shutdown()
    assert publisher.stop_calls == 3


def test_shutdown_deadline_bounds_a_hung_priority_stop() -> None:
    class HungStopPublisher(DryRunBridge):
        def __init__(self) -> None:
            super().__init__()
            self.started = threading.Event()
            self.release = threading.Event()

        def publish_priority_stop(self, _command: object) -> None:
            self.started.set()
            self.release.wait(2.0)

    publisher = HungStopPublisher()
    core = CommandBridgeCore(
        publisher=publisher,
        backend="dry_run",
        priority_stop_timeout_s=0.02,
    )
    started_at = time.monotonic()
    try:
        with pytest.raises(RuntimeError, match="Final StopMove"):
            core.executor.shutdown(timeout_s=0.05)
    finally:
        publisher.release.set()

    assert publisher.started.is_set()
    assert time.monotonic() - started_at < 0.5


def test_priority_stop_does_not_poison_later_bounded_motion() -> None:
    dry_run = DryRunBridge()
    core = CommandBridgeCore(publisher=dry_run, backend="dry_run")

    assert core.handle_message(json.dumps(_stop())).accepted
    deadline = threading.Event()
    deadline.wait(0.02)
    assert core.handle_message(json.dumps(_move())).accepted
    deadline.wait(0.02)
    core.shutdown()

    api_names = [command.api_name for command in dry_run.sent]
    assert api_names.count("Move") == 1
    assert api_names[-1] == "StopMove"


def test_shutdown_surfaces_a_failed_final_stop() -> None:
    class FailingStopPublisher:
        @staticmethod
        def publish(_command: object) -> None:
            return None

        @staticmethod
        def publish_priority_stop(_command: object) -> None:
            raise RuntimeError("stop link failed")

    core = CommandBridgeCore(
        publisher=FailingStopPublisher(),  # type: ignore[arg-type]
        backend="dry_run",
    )

    with pytest.raises(RuntimeError, match="Final StopMove"):
        core.shutdown()


def test_shutdown_with_no_worker_still_requires_final_stop() -> None:
    class FailingStopPublisher:
        @staticmethod
        def publish(_command: object) -> None:
            raise RuntimeError("stop link failed")

    core = CommandBridgeCore(
        publisher=FailingStopPublisher(),  # type: ignore[arg-type]
        backend="dry_run",
        start_worker=False,
    )

    with pytest.raises(RuntimeError, match="Final StopMove"):
        core.shutdown()


@pytest.mark.parametrize(
    "state",
    ["completed", "execution_error", "interrupted_by_stop"],
)
def test_terminal_status_is_normalized_signed_and_bound_to_command(
    state: str,
) -> None:
    now = datetime.now(timezone.utc)
    signer = PhysicalCompletionAuthoritySigner(
        TEST_AUTHORITY_KEY,
        nonce_factory=lambda: f"terminal-{state}",
        utc_clock=lambda: now,
    )
    binding = {
        "command_id": "bound-command",
        "api_name": "Move",
        "api_id": 1008,
        "is_stop": False,
        "target_profile": "micro_lab",
        "command_set": "go2_sport_mode_2026_06",
        "envelope_sha256": "a" * 64,
    }

    signed = build_authenticated_terminal_status(
        {
            "schema": "tfg.go2.command_bridge.status.v1",
            "timestamp": now.isoformat(),
            "command_id": "bound-command",
            "state": state,
            "api_name": "Move",
            "is_stop": False,
            "command_binding": binding,
            "physical_completion": {"predicate": "signed_odometry"},
        },
        signer=signer,
        sequence=7,
        generated_at_ns=int(now.timestamp() * 1_000_000_000),
    )

    identity = PhysicalCompletionAuthorityVerifier(
        TEST_AUTHORITY_KEY,
        utc_clock=lambda: now,
    ).verify(signed)
    assert identity["command_id"] == "bound-command"
    assert identity["state"] == state
    assert signed["evidence"]["command_binding"] == binding
    assert set(signed) == {
        "schema",
        "command_id",
        "generated_at_ns",
        "state",
        "api_name",
        "is_stop",
        "evidence",
        "authority",
    }


def test_completion_sequence_survives_bridge_restart(tmp_path: Path) -> None:
    path = tmp_path / "bridge" / "completion_sequence.json"

    first_process = PersistentCompletionSequence(path, var_root=tmp_path)
    assert first_process.next() == 1
    second_process = PersistentCompletionSequence(path, var_root=tmp_path)
    assert second_process.next() == 2

    assert path.stat().st_mode & 0o777 == 0o600
    assert json.loads(path.read_text(encoding="ascii")) == {
        "schema": "tfg.go2.completion-sequence.v1",
        "sequence": 2,
    }


def test_completion_sequence_fails_closed_on_corrupt_state(tmp_path: Path) -> None:
    path = tmp_path / "bridge" / "completion_sequence.json"
    sequence = PersistentCompletionSequence(path, var_root=tmp_path)
    path.write_text('{"sequence":999}', encoding="ascii")
    path.chmod(0o600)

    with pytest.raises(RuntimeError, match="sequence state is invalid"):
        sequence.next()


def test_telemetry_replay_high_water_survives_bridge_restart(tmp_path: Path) -> None:
    path = tmp_path / "bridge" / "telemetry_replay_state.json"
    first = PersistentCompletionSequence(
        path,
        var_root=tmp_path,
        schema="tfg.go2.telemetry-replay-state.v1",
    )
    first.advance_to(100)

    restarted = PersistentCompletionSequence(
        path,
        var_root=tmp_path,
        schema="tfg.go2.telemetry-replay-state.v1",
    )
    with pytest.raises(RuntimeError, match="replay"):
        restarted.advance_to(100)
    restarted.advance_to(101)

    assert json.loads(path.read_text(encoding="ascii")) == {
        "schema": "tfg.go2.telemetry-replay-state.v1",
        "sequence": 101,
    }


def test_ros_node_wires_audited_command_and_read_only_safety_subscriptions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeString:
        def __init__(self, *, data: str = "") -> None:
            self.data = data

    class FakePublisher:
        def __init__(self, topic: str) -> None:
            self.topic = topic
            self.messages: list[FakeString] = []

        def publish(self, message: FakeString) -> None:
            self.messages.append(message)

    class FakeNode:
        def __init__(self, name: str) -> None:
            self.name = name
            self.publishers: list[FakePublisher] = []
            self.subscriptions: list[tuple[object, str, object, int]] = []
            self.timers: list[tuple[float, object]] = []

        def create_publisher(
            self, _message_type: object, topic: str, _depth: int
        ) -> FakePublisher:
            publisher = FakePublisher(topic)
            self.publishers.append(publisher)
            return publisher

        def create_subscription(
            self, message_type: object, topic: str, callback: object, depth: int
        ) -> object:
            subscription = (message_type, topic, callback, depth)
            self.subscriptions.append(subscription)
            return subscription

        def create_timer(self, period: float, callback: object) -> object:
            timer = (period, callback)
            self.timers.append(timer)
            return timer

        def destroy_node(self) -> bool:
            return True

    rclpy_module = ModuleType("rclpy")
    rclpy_node_module = ModuleType("rclpy.node")
    rclpy_node_module.Node = FakeNode  # type: ignore[attr-defined]
    std_msgs_module = ModuleType("std_msgs")
    std_msgs_msg_module = ModuleType("std_msgs.msg")
    std_msgs_msg_module.String = FakeString  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "rclpy", rclpy_module)
    monkeypatch.setitem(sys.modules, "rclpy.node", rclpy_node_module)
    monkeypatch.setitem(sys.modules, "std_msgs", std_msgs_module)
    monkeypatch.setitem(sys.modules, "std_msgs.msg", std_msgs_msg_module)

    node = create_ros_node(BridgeRuntimeConfig())
    try:
        assert [subscription[1] for subscription in node.subscriptions] == [
            GO2_BRIDGE_TOPIC,
            MOTION_SAFETY_STATE_TOPIC,
            TELEMETRY_STATUS_TOPIC,
        ]
        assert [publisher.topic for publisher in node.publishers] == [
            STATUS_TOPIC,
            AUDIT_TOPIC,
        ]
        assert [timer[0] for timer in node.timers] == [0.5]
        callback = node.subscriptions[0][2]
        callback(SimpleNamespace(data="{"))
        assert len(node.publishers[0].messages) >= 2
        assert len(node.publishers[1].messages) == 1
    finally:
        node.destroy_node()

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from go2_bridge.physical_completion import (
    AuthenticatedOdometryCompletion,
    EVIDENCE_MANIFEST_SCHEMA,
    PhysicalCompletionError,
    PhysicalCompletionPolicy,
    load_physical_completion_policy,
    physical_completion_evidence_digest,
)


class _Verifier:
    def verify(self, payload: dict[str, object]) -> dict[str, object]:
        authority = payload["authority"]
        assert isinstance(authority, dict)
        return {
            "sequence": authority["sequence"],
            "generated_at_ns": payload["generated_at_ns"],
        }


class _Clock:
    def __init__(self, value: float = 10.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


def _policy() -> PhysicalCompletionPolicy:
    return PhysicalCompletionPolicy(
        calibration_id="go2-lab-a",
        profile="micro_lab",
        robot_identity="sha256:" + "a" * 64,
        evidence_sha256="b" * 64,
        frame_id="odom",
        child_frame_id="base_link",
        sample_max_age_s=0.5,
        stationary_sample_count=3,
        stationary_min_span_s=0.2,
        linear_speed_max_m_s=0.02,
        angular_speed_max_rad_s=0.03,
        stationary_position_drift_max_m=0.01,
        stationary_yaw_drift_max_rad=0.02,
        position_tolerance_m=0.03,
        yaw_tolerance_rad=0.035,
        scan_yaw_tolerance_rad=0.1,
        scan_translation_drift_max_m=0.05,
        settle_timeout_s=0.5,
    )


def _payload(
    sequence: int,
    stamp_ns: int,
    *,
    x_m: float = 0.0,
    y_m: float = 0.0,
    yaw_rad: float = 0.0,
    vx: float = 0.0,
    vy: float = 0.0,
    wz: float = 0.0,
) -> dict[str, object]:
    return {
        "schema": "tfg.go2.telemetry-status.v1",
        "generated_at_ns": stamp_ns + 1,
        "sources": {
            "odometry": {
                "ready": True,
                "source": {"freshness": "fresh", "stamp_ns": stamp_ns},
            }
        },
        "odometry_sample": {
            "source_stamp_ns": stamp_ns,
            "frame_id": "odom",
            "child_frame_id": "base_link",
            "x_m": x_m,
            "y_m": y_m,
            "quaternion_xyzw": [
                0.0,
                0.0,
                math.sin(yaw_rad / 2.0),
                math.cos(yaw_rad / 2.0),
            ],
            "yaw_rad": yaw_rad,
            "linear_x_m_s": vx,
            "linear_y_m_s": vy,
            "angular_z_rad_s": wz,
            "pose_covariance_diagonal": [0.0] * 6,
            "twist_covariance_diagonal": [0.0] * 6,
        },
        "authority": {"sequence": sequence},
    }


def _update(
    completion: AuthenticatedOdometryCompletion,
    sequence: int,
    stamp_ns: int,
    **values: float,
) -> None:
    assert completion.update_raw(json.dumps(_payload(sequence, stamp_ns, **values)))


def _item(**parameters: float) -> SimpleNamespace:
    return SimpleNamespace(
        command_id="cmd-1",
        command=SimpleNamespace(is_stop=False, parameters=parameters),
        authority_envelope={
            "vendor_routing": {
                "command_set_approval": {"robot": {"identity": "sha256:" + "a" * 64}}
            }
        },
        interrupt=SimpleNamespace(is_set=lambda: False),
    )


def test_calibration_is_closed_approved_profile_and_robot_bound(tmp_path: Path) -> None:
    now = datetime(2026, 7, 15, 10, 0, 0, tzinfo=timezone.utc)
    key = b"K" * 32
    evidence = tmp_path / "odometry-calibration.jsonl"
    evidence.write_text('{"sample":"verified"}\n', encoding="ascii")
    evidence.chmod(0o600)
    evidence_files = [
        {
            "path": evidence.name,
            "size_bytes": evidence.stat().st_size,
            "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest(),
        }
    ]
    evidence_digest = physical_completion_evidence_digest(evidence_files)
    evidence_manifest = tmp_path / "evidence-manifest.json"
    evidence_manifest.write_text(
        json.dumps(
            {
                "schema": EVIDENCE_MANIFEST_SCHEMA,
                "files": evidence_files,
                "bundle_sha256": evidence_digest,
            }
        ),
        encoding="ascii",
    )
    evidence_manifest.chmod(0o600)
    payload = {
        "schema": "tfg.go2.physical-completion-odometry-calibration.v1",
        "template": False,
        "approved": True,
        "calibration_id": "go2-lab-a",
        "approved_by": "pytest-supervisor",
        "profile": "micro_lab",
        "robot_identity": "sha256:" + "a" * 64,
        "evidence_sha256": evidence_digest,
        "approved_at": "2026-07-15T09:55:00Z",
        "expires_at": "2026-07-16T10:00:00Z",
        "odometry": {
            "topic": "/utlidar/robot_odom",
            "frame_id": "odom",
            "child_frame_id": "base_link",
            "sample_count": 20,
            "sample_max_age_s": 0.5,
            "translation_error_m": 0.02,
            "yaw_error_rad": 0.03,
            "timestamp_alignment_verified": True,
        },
        "stationary": {
            "sample_count": 3,
            "min_span_s": 1.0,
            "linear_speed_max_m_s": 0.02,
            "angular_speed_max_rad_s": 0.03,
            "position_drift_max_m": 0.01,
            "yaw_drift_max_rad": 0.02,
        },
        "tolerances": {
            "position_m": 0.03,
            "yaw_rad": 0.035,
            "scan_yaw_rad": 0.1,
            "scan_translation_drift_m": 0.05,
        },
        "physical_completion": {
            "telemetry_schema": "tfg.go2.telemetry-status.v1",
            "status_schema": "tfg.go2.command_bridge.status.v1",
            "predicate": "signed_odometry_relative_completion_v1",
            "command_correlation": "exact_command_id_and_signed_envelope_sha256",
            "odometry_terminal_zero_verified": True,
            "stop_evidence_verified": True,
        },
        "settle_timeout_s": 3.0,
        "collection": {
            "kind": "controlled_physical_calibration",
            "operator_present": True,
            "emergency_stop_verified": True,
            "ros_used": True,
            "movement_commanded": True,
            "network_configuration_recorded": True,
        },
        "signature": {
            "algorithm": "hmac-sha256",
            "key_id": "pytest-calibration-key",
            "value": "",
        },
    }
    signed = dict(payload)
    signed_signature = dict(payload["signature"])
    signed_signature.pop("value")
    signed["signature"] = signed_signature
    canonical = json.dumps(
        signed, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")
    payload["signature"]["value"] = hmac.new(  # type: ignore[index]
        key, canonical, hashlib.sha256
    ).hexdigest()
    path = tmp_path / "calibration.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    path.chmod(0o600)

    policy = load_physical_completion_policy(
        path,
        expected_profile="micro_lab",
        expected_robot_identity=payload["robot_identity"],
        calibration_key=key,
        evidence_manifest_path=evidence_manifest,
        now=now,
    )
    assert policy.calibration_id == "go2-lab-a"

    evidence.write_text('{"sample":"tampered"}\n', encoding="ascii")
    with pytest.raises(ValueError, match="evidence file integrity mismatch"):
        load_physical_completion_policy(
            path,
            expected_profile="micro_lab",
            calibration_key=key,
            evidence_manifest_path=evidence_manifest,
            now=now,
        )
    evidence.write_text('{"sample":"verified"}\n', encoding="ascii")

    payload["approved"] = False
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="not approved"):
        load_physical_completion_policy(
            path,
            expected_profile="micro_lab",
            calibration_key=key,
            evidence_manifest_path=evidence_manifest,
            now=now,
        )


def test_authenticated_store_rejects_replay_wrong_frames_and_oversize() -> None:
    clock = _Clock()
    completion = AuthenticatedOdometryCompletion(
        verifier=_Verifier(), policy=_policy(), monotonic=clock
    )
    assert completion.update_raw(json.dumps(_payload(1, 1_000_000_000)))
    assert not completion.update_raw(json.dumps(_payload(1, 1_100_000_000)))
    wrong = _payload(2, 1_200_000_000)
    wrong["odometry_sample"]["frame_id"] = "map"  # type: ignore[index]
    assert not completion.update_raw(json.dumps(wrong))
    assert not completion.update_raw("x" * (256 * 1024 + 1))


def test_authenticated_store_requires_persistent_sequence_acceptance() -> None:
    accepted: list[int] = []

    def guard(sequence: int) -> None:
        if sequence == 2:
            raise RuntimeError("persistent replay state unavailable")
        accepted.append(sequence)

    completion = AuthenticatedOdometryCompletion(
        verifier=_Verifier(),
        policy=_policy(),
        monotonic=_Clock(),
        sequence_replay_guard=guard,
    )

    assert completion.update_raw(json.dumps(_payload(1, 1_000_000_000)))
    assert accepted == [1]
    assert not completion.update_raw(json.dumps(_payload(2, 1_100_000_000)))
    assert completion.last_error == "persistent replay state unavailable"


def test_authenticated_store_rejects_signed_stale_or_future_source_stamp() -> None:
    completion = AuthenticatedOdometryCompletion(
        verifier=_Verifier(), policy=_policy(), monotonic=_Clock()
    )
    stale = _payload(1, 1_000_000_000)
    stale["generated_at_ns"] = 1_600_000_001
    assert not completion.update_raw(json.dumps(stale))
    assert completion.last_error == "signed odometry source stamp is stale"

    future = _payload(2, 2_000_000_000)
    future["generated_at_ns"] = 1_899_999_999
    assert not completion.update_raw(json.dumps(future))
    assert completion.last_error == "signed odometry source stamp is in the future"


def test_relative_move_requires_target_and_stationary_window() -> None:
    clock = _Clock()
    completion = AuthenticatedOdometryCompletion(
        verifier=_Verifier(), policy=_policy(), monotonic=clock
    )
    _update(completion, 1, 1_000_000_000)
    item = _item(dx_m=0.2, dy_m=0.0, dyaw_rad=0.0)
    baseline = completion.begin(item)
    _update(completion, 2, 1_100_000_000, x_m=0.2, vx=0.01)
    _update(completion, 3, 1_250_000_000, x_m=0.201, vx=0.0)
    _update(completion, 4, 1_400_000_000, x_m=0.202, vx=0.0)

    evidence = completion.wait(item, baseline)

    assert evidence["predicate"] == "signed_odometry_relative_completion_v1"
    assert evidence["command_kind"] == "relative_move"
    assert evidence["authority_sequence_end"] == 4


def test_scan_uses_direction_aware_unwrapped_yaw_not_endpoint() -> None:
    clock = _Clock()
    completion = AuthenticatedOdometryCompletion(
        verifier=_Verifier(), policy=_policy(), monotonic=clock
    )
    start = math.pi - 0.05
    _update(completion, 1, 1_000_000_000, yaw_rad=start)
    item = _item(total_yaw_rad=math.tau)
    baseline = completion.begin(item)
    sequence = 2
    stamp = 1_050_000_000
    for index in range(1, 33):
        unwrapped = start + math.tau * index / 32.0
        wrapped = (unwrapped + math.pi) % math.tau - math.pi
        _update(completion, sequence, stamp, yaw_rad=wrapped)
        sequence += 1
        stamp += 50_000_000
    _update(completion, sequence, stamp + 100_000_000, yaw_rad=start)
    _update(completion, sequence + 1, stamp + 250_000_000, yaw_rad=start)

    evidence = completion.wait(item, baseline)

    assert evidence["command_kind"] == "scan_360"
    assert evidence["observed_accumulated_yaw_rad"] == pytest.approx(math.tau, abs=0.1)


def test_stale_baseline_and_interrupted_wait_fail_closed() -> None:
    clock = _Clock()
    completion = AuthenticatedOdometryCompletion(
        verifier=_Verifier(), policy=_policy(), monotonic=clock
    )
    _update(completion, 1, 1_000_000_000)
    clock.value += 1.0
    with pytest.raises(PhysicalCompletionError, match="stale"):
        completion.begin(_item(dx_m=0.1))

    clock.value = 10.0
    baseline = completion.begin(_item(dx_m=0.1))
    interrupted = SimpleNamespace(
        command_id="cmd-2",
        command=SimpleNamespace(is_stop=False, parameters={"dx_m": 0.1}),
        authority_envelope=_item().authority_envelope,
        interrupt=SimpleNamespace(is_set=lambda: True),
    )
    with pytest.raises(PhysicalCompletionError, match="canceled"):
        completion.wait(interrupted, baseline)

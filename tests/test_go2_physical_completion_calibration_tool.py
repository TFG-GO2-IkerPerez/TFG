from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path

import pytest

from go2_physical_completion_calibration import (
    CalibrationToolError,
    EVIDENCE_DIGEST_DOMAIN,
    EVIDENCE_MANIFEST_SCHEMA,
    SIGN_CONFIRMATION,
    build_evidence_manifest,
    prepare_calibration_evidence,
    sign_calibration,
    verify_calibration,
)


ROBOT_IDENTITY = "sha256:" + "a" * 64


def _private_file(path: Path, content: bytes) -> Path:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_bytes(content)
    path.chmod(0o600)
    return path


def _measurements() -> dict[str, object]:
    return {
        "odometry": {
            "topic": "/utlidar/robot_odom",
            "frame_id": "odom",
            "child_frame_id": "base_link",
            "sample_count": 24,
            "sample_max_age_s": 0.5,
            "translation_error_m": 0.02,
            "yaw_error_rad": 0.03,
            "timestamp_alignment_verified": True,
        },
        "stationary": {
            "sample_count": 3,
            "min_span_s": 0.5,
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
    }


def _fixture_files(tmp_path: Path) -> dict[str, Path]:
    bundle = tmp_path / "bundle"
    bundle.mkdir(mode=0o700)
    evidence = bundle / "evidence"
    evidence.mkdir(mode=0o700)
    first = _private_file(evidence / "a-odometry.jsonl", b'{"sample":1}\n')
    second = _private_file(evidence / "nested/z-stop.json", b'{"stopped":true}\n')
    measurements = _private_file(
        bundle / "measurements.json",
        (json.dumps(_measurements(), sort_keys=True) + "\n").encode("ascii"),
    )
    key = _private_file(bundle / "calibration.key", b"K" * 32)
    return {
        "bundle": bundle,
        "evidence": evidence,
        "first": first,
        "second": second,
        "measurements": measurements,
        "key": key,
        "manifest": bundle / "evidence-manifest.json",
        "draft": bundle / "calibration.draft.json",
        "calibration": bundle / "calibration.signed.json",
    }


def _prepare(files: dict[str, Path]) -> None:
    prepare_calibration_evidence(
        manifest_path=files["manifest"],
        draft_path=files["draft"],
        measurements_path=files["measurements"],
        evidence_dir=files["evidence"],
    )


def _sign(files: dict[str, Path]) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    sign_calibration(
        draft_path=files["draft"],
        manifest_path=files["manifest"],
        measurements_path=files["measurements"],
        key_path=files["key"],
        output_path=files["calibration"],
        calibration_id="pytest-calibration",
        operator="pytest-operator",
        profile="micro_lab",
        robot_identity=ROBOT_IDENTITY,
        approved_at=(now - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        expires_at=(now + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        key_id="pytest-key",
        confirmation=SIGN_CONFIRMATION,
    )


def test_manifest_digest_is_deterministic_and_uses_exact_contract(
    tmp_path: Path,
) -> None:
    files = _fixture_files(tmp_path)
    first = build_evidence_manifest(
        files["bundle"] / "one.json",
        evidence_files=[files["second"], files["first"]],
    )
    second = build_evidence_manifest(
        files["bundle"] / "two.json",
        evidence_files=[files["first"], files["second"]],
    )

    assert first == second
    assert set(first) == {"schema", "files", "bundle_sha256"}
    assert first["schema"] == EVIDENCE_MANIFEST_SCHEMA
    assert [entry["path"] for entry in first["files"]] == sorted(
        entry["path"] for entry in first["files"]
    )
    assert all(
        set(entry) == {"path", "size_bytes", "sha256"} for entry in first["files"]
    )
    canonical = json.dumps(
        {"schema": EVIDENCE_MANIFEST_SCHEMA, "files": first["files"]},
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("ascii")
    assert (
        first["bundle_sha256"]
        == hashlib.sha256(EVIDENCE_DIGEST_DOMAIN + canonical).hexdigest()
    )


def test_verify_rejects_tampered_evidence(tmp_path: Path) -> None:
    files = _fixture_files(tmp_path)
    _prepare(files)
    _sign(files)
    files["first"].write_bytes(b'{"sample":2}\n')

    with pytest.raises(CalibrationToolError, match="integrity mismatch"):
        verify_calibration(
            calibration_path=files["calibration"],
            manifest_path=files["manifest"],
            key_path=files["key"],
            expected_profile="micro_lab",
            expected_robot_identity=ROBOT_IDENTITY,
        )


def test_prepare_rejects_symlinked_evidence(tmp_path: Path) -> None:
    files = _fixture_files(tmp_path)
    (files["evidence"] / "linked.json").symlink_to(files["first"])

    with pytest.raises(CalibrationToolError, match="symlink"):
        _prepare(files)


def test_verify_rejects_wrong_profile_and_robot_identity(tmp_path: Path) -> None:
    files = _fixture_files(tmp_path)
    _prepare(files)
    _sign(files)

    with pytest.raises(CalibrationToolError, match="profile mismatch"):
        verify_calibration(
            calibration_path=files["calibration"],
            manifest_path=files["manifest"],
            key_path=files["key"],
            expected_profile="mapped_lab",
            expected_robot_identity=ROBOT_IDENTITY,
        )
    with pytest.raises(CalibrationToolError, match="identity mismatch"):
        verify_calibration(
            calibration_path=files["calibration"],
            manifest_path=files["manifest"],
            key_path=files["key"],
            expected_profile="micro_lab",
            expected_robot_identity="sha256:" + "b" * 64,
        )


def test_private_permissions_are_required_for_evidence_and_key(tmp_path: Path) -> None:
    files = _fixture_files(tmp_path)
    files["first"].chmod(0o644)
    with pytest.raises(CalibrationToolError, match="0400/0600"):
        _prepare(files)

    files["first"].chmod(0o600)
    _prepare(files)
    files["key"].chmod(0o644)
    with pytest.raises(CalibrationToolError, match="0400/0600"):
        _sign(files)


def test_prepare_never_approves_or_signs_and_verify_restores_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = _fixture_files(tmp_path)
    result = prepare_calibration_evidence(
        manifest_path=files["manifest"],
        draft_path=files["draft"],
        measurements_path=files["measurements"],
        evidence_files=[files["second"], files["first"]],
    )
    draft = json.loads(files["draft"].read_text(encoding="ascii"))

    assert result["approved"] is False
    assert result["signed"] is False
    assert draft["template"] is True
    assert draft["approved"] is False
    assert draft["signature"]["value"] == "0" * 64
    assert not files["calibration"].exists()
    assert files["draft"].stat().st_mode & 0o777 == 0o600
    assert files["manifest"].stat().st_mode & 0o777 == 0o600

    _sign(files)
    monkeypatch.setenv("TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH", "sentinel")
    verify_calibration(
        calibration_path=files["calibration"],
        manifest_path=files["manifest"],
        key_path=files["key"],
        expected_profile="micro_lab",
        expected_robot_identity=ROBOT_IDENTITY,
    )
    assert (
        os.environ["TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH"] == "sentinel"
    )

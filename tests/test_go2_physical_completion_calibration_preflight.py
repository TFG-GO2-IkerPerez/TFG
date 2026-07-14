from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
STATIC_READINESS = REPO_ROOT / "scripts" / "go2_lab_static_readiness.sh"
TEMPLATE = REPO_ROOT / "config/lab/go2_physical_completion_calibration.template.json"
EVIDENCE_MANIFEST_SCHEMA = "tfg.go2.physical-completion-evidence-manifest.v1"
EVIDENCE_DIGEST_DOMAIN = b"TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_V1\0"


def _canonical_utc(value: datetime) -> str:
    return (
        value.astimezone(timezone.utc)
        .replace(microsecond=0)
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    )


def _write_signed_calibration(tmp_path: Path) -> tuple[Path, Path, Path]:
    key = tmp_path / "physical-completion.key"
    key.write_bytes(b"P" * 32)
    key.chmod(0o600)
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
    canonical_evidence = json.dumps(
        {"schema": EVIDENCE_MANIFEST_SCHEMA, "files": evidence_files},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("ascii")
    evidence_digest = hashlib.sha256(
        EVIDENCE_DIGEST_DOMAIN + canonical_evidence
    ).hexdigest()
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
    now = datetime.now(timezone.utc).replace(microsecond=0)
    calibration: dict[str, object] = {
        "schema": "tfg.go2.physical-completion-odometry-calibration.v1",
        "template": False,
        "approved": True,
        "calibration_id": "pytest-physical-completion",
        "approved_by": "pytest-supervisor",
        "profile": "micro_lab",
        "robot_identity": "sha256:" + "a" * 64,
        "evidence_sha256": evidence_digest,
        "approved_at": _canonical_utc(now - timedelta(minutes=1)),
        "expires_at": _canonical_utc(now + timedelta(days=1)),
        "odometry": {
            "topic": "/utlidar/robot_odom",
            "frame_id": "odom",
            "child_frame_id": "base_link",
            "sample_count": 12,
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
        "signature": {
            "algorithm": "hmac-sha256",
            "key_id": "pytest-calibration-key",
            "value": "",
        },
    }
    signed = dict(calibration)
    signature = dict(calibration["signature"])
    signature.pop("value")
    signed["signature"] = signature
    canonical = json.dumps(
        signed, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    calibration["signature"]["value"] = hmac.new(
        key.read_bytes(), canonical, hashlib.sha256
    ).hexdigest()
    path = tmp_path / "physical-completion-calibration.json"
    path.write_text(json.dumps(calibration), encoding="utf-8")
    path.chmod(0o600)
    return path, key, evidence_manifest


def _run_static_preflight(
    tmp_path: Path, calibration: Path, key: Path, evidence_manifest: Path
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update(
        {
            "PYTHON": sys.executable,
            "TFG_ROS_LAB_ENV": str(tmp_path / "missing-ros-lab.env"),
            "TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_KEY_FILE": str(key),
            "TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH": str(
                evidence_manifest
            ),
        }
    )
    return subprocess.run(
        [
            str(STATIC_READINESS),
            "--bridge-preflight",
            "--target-mode",
            "HARDWARE_MICRO_LAB",
            "--interface",
            "lo",
            "--gate-report",
            str(tmp_path / "missing-gate-report.json"),
            "--physical-completion-calibration",
            str(calibration),
        ],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )


def test_static_sdk2_preflight_rejects_the_versioned_non_approved_template(
    tmp_path: Path,
) -> None:
    _calibration, key, evidence_manifest = _write_signed_calibration(tmp_path)

    result = _run_static_preflight(tmp_path, TEMPLATE, key, evidence_manifest)

    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "template debe ser false" in output
    assert "approved debe ser true" in output
    assert "run_go2_command_bridge" not in output
    assert "Este gate solo leyo archivos locales" in output


def test_static_sdk2_preflight_rejects_a_tampered_calibration_before_bridge(
    tmp_path: Path,
) -> None:
    calibration, key, evidence_manifest = _write_signed_calibration(tmp_path)
    payload = json.loads(calibration.read_text(encoding="utf-8"))
    payload["odometry"]["translation_error_m"] = 0.03
    calibration.write_text(json.dumps(payload), encoding="utf-8")

    result = _run_static_preflight(tmp_path, calibration, key, evidence_manifest)

    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "signature mismatch" in output
    assert "SDK2 exige --gate-report" not in output
    assert "Este gate solo leyo archivos locales" in output


def test_static_sdk2_preflight_accepts_signed_calibration_before_existing_bridge_gate(
    tmp_path: Path,
) -> None:
    calibration, key, evidence_manifest = _write_signed_calibration(tmp_path)

    result = _run_static_preflight(tmp_path, calibration, key, evidence_manifest)

    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "[PASS] Calibracion firmada y evidencia rehasheada" in output
    assert "SDK2 exige --gate-report" in output


def test_safe_voice_remains_non_actuating_and_does_not_consume_sdk2_calibration() -> (
    None
):
    source = (REPO_ROOT / "scripts" / "run_go2_lab_safe_voice.sh").read_text(
        encoding="utf-8"
    )

    assert "calibracion odometria/completion: no se consume" in source
    assert "run_go2_command_bridge.sh" not in source
    assert 'export TFG_GO2_REAL_MOTION_ENABLE="0"' in source

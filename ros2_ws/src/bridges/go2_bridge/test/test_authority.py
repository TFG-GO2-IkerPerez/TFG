from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

from go2_bridge.authority import (
    AuthorityConfigurationError,
    AuthorityKey,
    AuthorityVerificationError,
    CommandSetApprovalError,
    EnvelopeAuthoritySigner,
    EnvelopeAuthorityVerifier,
    LiveSafetyAuthoritySigner,
    LiveSafetyAuthorityVerifier,
    PhysicalCompletionAuthoritySigner,
    PhysicalCompletionAuthorityVerifier,
    TelemetryAuthoritySigner,
    TelemetryAuthorityVerifier,
    load_authority_key_from_env,
    load_authority_keyring_from_env,
    load_authority_producer_id,
    sha256_file,
    validate_command_set_approval,
)


KEY = AuthorityKey("runtime", "1", b"A" * 32)
PRODUCER_ID = "task-manager-primary"
COMPLETION_NOW = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
COMPLETION_GENERATED_AT_NS = int(COMPLETION_NOW.timestamp() * 1_000_000_000)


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


def _envelope() -> dict[str, object]:
    return {
        "schema": "tfg.go2.real_command.v1",
        "timestamp": "2026-07-14T10:00:00+00:00",
        "command_id": "command-1",
        "mode": "hardware",
        "category": "locomotion",
        "action": "move_relative",
        "parameters": {"dx_m": 0.1, "bounded": True},
        "vendor_routing": {"api_name": "Move", "api_id": 1008},
    }


def _completion_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "schema": "tfg.go2.command_bridge.status.v1",
        "command_id": "physical-command-1",
        "generated_at_ns": COMPLETION_GENERATED_AT_NS,
        "state": "completed",
        "api_name": "Move",
        "is_stop": False,
        "evidence": {
            "result": "completed",
            "sdk_status": "ok",
            "bounded": True,
        },
    }
    payload.update(overrides)
    return payload


def test_valid_signature_binds_key_version_nonce_command_timestamp_and_payload() -> (
    None
):
    signer = EnvelopeAuthoritySigner(
        KEY,
        producer_id=PRODUCER_ID,
        nonce_factory=lambda: "nonce-1",
    )
    signed = signer.sign(_envelope())

    identity = EnvelopeAuthorityVerifier(KEY, expected_producer_id=PRODUCER_ID).verify(
        signed
    )

    assert identity == {
        "producer_id": PRODUCER_ID,
        "key_id": "runtime",
        "key_version": "1",
        "nonce": "nonce-1",
    }
    signature = signed["authority"]["signature"]
    assert isinstance(signature, str)
    assert len(signature) == 64


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload["parameters"].__setitem__("dx_m", 0.2),
        lambda payload: payload.__setitem__("command_id", "command-2"),
        lambda payload: payload.__setitem__("timestamp", "2026-07-14T10:00:01+00:00"),
        lambda payload: payload["authority"].__setitem__("nonce", "nonce-2"),
    ],
)
def test_tampering_any_bound_field_rejects(mutate) -> None:
    signed = EnvelopeAuthoritySigner(
        KEY,
        producer_id=PRODUCER_ID,
        nonce_factory=lambda: "nonce-1",
    ).sign(_envelope())
    mutate(signed)

    with pytest.raises(AuthorityVerificationError, match="signature is invalid"):
        EnvelopeAuthorityVerifier(KEY, expected_producer_id=PRODUCER_ID).verify(signed)


def test_unsigned_and_wrong_key_reject() -> None:
    with pytest.raises(AuthorityVerificationError, match="Unsigned"):
        EnvelopeAuthorityVerifier(KEY, expected_producer_id=PRODUCER_ID).verify(
            _envelope()
        )

    signed = EnvelopeAuthoritySigner(
        KEY,
        producer_id=PRODUCER_ID,
        nonce_factory=lambda: "nonce-1",
    ).sign(_envelope())
    wrong = AuthorityKey("runtime", "1", b"B" * 32)
    with pytest.raises(AuthorityVerificationError, match="signature is invalid"):
        EnvelopeAuthorityVerifier(wrong, expected_producer_id=PRODUCER_ID).verify(
            signed
        )


def test_live_safety_signature_binds_allowance_sequence_and_producer() -> None:
    now = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
    payload = {
        "schema": "tfg.go2.live-motion-safety.v1",
        "updated_at": now.isoformat(),
        "target_mode": "HARDWARE_MICRO_LAB",
        "movement_allowed": True,
        "navigation_allowed": True,
        "blocking_reasons": [],
        "navigation_blocking_reasons": [],
    }
    signed = LiveSafetyAuthoritySigner(
        KEY,
        producer_id=PRODUCER_ID,
        nonce_factory=lambda: "safety-nonce-1",
        utc_clock=lambda: now,
    ).sign(payload, sequence=7)
    verifier = LiveSafetyAuthorityVerifier(
        KEY,
        expected_producer_id=PRODUCER_ID,
        utc_clock=lambda: now,
    )

    assert verifier.verify(signed)["sequence"] == 7
    signed["movement_allowed"] = False
    with pytest.raises(AuthorityVerificationError, match="signature is invalid"):
        verifier.verify(signed)


def test_telemetry_signature_binds_sources_timestamp_sequence_and_producer() -> None:
    now = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
    generated_at_ns = int(now.timestamp() * 1_000_000_000)
    payload = {
        "schema": "tfg.go2.telemetry-status.v1",
        "generated_at_ns": generated_at_ns,
        "clock": "ros_clock",
        "read_only": True,
        "control_capable": False,
        "motion_safety_inputs_ready": True,
        "safety_snapshot": {
            "health": {
                "battery_soc": 0.9,
                "motor_temp_c": 38.0,
                "fault": False,
            },
            "motion_mode": {"mode": "ai", "fault": False},
        },
        "source_manifest": {
            "odometry": {
                "topic": "/utlidar/robot_odom",
                "message_type": "nav_msgs/msg/Odometry",
                "ready": True,
                "receive_freshness": "fresh",
                "source_freshness": "fresh",
            }
        },
        "sources": {"odometry": {"ready": True}},
    }
    signed = TelemetryAuthoritySigner(
        KEY,
        nonce_factory=lambda: "telemetry-nonce-1",
        utc_clock=lambda: now,
    ).sign(payload, sequence=11)
    verifier = TelemetryAuthorityVerifier(KEY, utc_clock=lambda: now)

    identity = verifier.verify(signed)
    assert identity["sequence"] == 11
    assert identity["generated_at_ns"] == generated_at_ns

    signed["sources"]["odometry"]["ready"] = False
    with pytest.raises(AuthorityVerificationError, match="signature is invalid"):
        verifier.verify(signed)

    signed = TelemetryAuthoritySigner(
        KEY,
        nonce_factory=lambda: "telemetry-nonce-2",
        utc_clock=lambda: now,
    ).sign(payload, sequence=12)
    signed["safety_snapshot"]["health"]["battery_soc"] = 0.1
    with pytest.raises(AuthorityVerificationError, match="signature is invalid"):
        verifier.verify(signed)


@pytest.mark.parametrize("offset_s", [-5.1, 0.6])
def test_telemetry_authority_rejects_stale_or_future_signed_time(
    offset_s: float,
) -> None:
    now = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
    generated_at_ns = int((now + timedelta(seconds=offset_s)).timestamp() * 1e9)
    payload = {
        "schema": "tfg.go2.telemetry-status.v1",
        "generated_at_ns": generated_at_ns,
    }
    signed = TelemetryAuthoritySigner(KEY, utc_clock=lambda: now).sign(
        payload, sequence=1
    )

    with pytest.raises(AuthorityVerificationError, match="stale|future"):
        TelemetryAuthorityVerifier(KEY, utc_clock=lambda: now).verify(signed)


def test_physical_completion_signature_binds_terminal_payload_and_rotating_keys() -> (
    None
):
    now = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
    previous = AuthorityKey("completion", "1", b"P" * 32)
    current = AuthorityKey("completion", "2", b"C" * 32)
    verifier = PhysicalCompletionAuthorityVerifier(
        [previous, current],
        utc_clock=lambda: now,
    )

    signed_previous = PhysicalCompletionAuthoritySigner(
        previous,
        nonce_factory=lambda: "completion-nonce-1",
        utc_clock=lambda: now,
    ).sign(_completion_payload(command_id="physical-previous"), sequence=1)
    signed_current = PhysicalCompletionAuthoritySigner(
        current,
        nonce_factory=lambda: "completion-nonce-2",
        utc_clock=lambda: now,
    ).sign(_completion_payload(command_id="physical-current"), sequence=2)

    previous_identity = verifier.verify(signed_previous)
    current_identity = verifier.verify(signed_current)

    assert previous_identity == {
        "producer_id": "go2-command-bridge",
        "key_id": "completion",
        "key_version": "1",
        "nonce": "completion-nonce-1",
        "command_id": "physical-previous",
        "generated_at_ns": COMPLETION_GENERATED_AT_NS,
        "sequence": 1,
        "state": "completed",
    }
    assert current_identity["key_version"] == "2"
    assert current_identity["sequence"] == 2
    signature = signed_current["authority"]["signature"]
    assert isinstance(signature, str)
    assert len(signature) == 64


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload["evidence"].__setitem__("sdk_status", "fault"),
        lambda payload: payload.__setitem__("command_id", "physical-command-2"),
        lambda payload: payload.__setitem__(
            "generated_at_ns", COMPLETION_GENERATED_AT_NS + 1
        ),
        lambda payload: payload["authority"].__setitem__(
            "command_id", "physical-command-2"
        ),
        lambda payload: payload["authority"].__setitem__(
            "generated_at_ns", COMPLETION_GENERATED_AT_NS + 1
        ),
        lambda payload: payload["authority"].__setitem__("sequence", 8),
        lambda payload: payload["authority"].__setitem__("nonce", "other-nonce"),
    ],
)
def test_physical_completion_rejects_tamper_on_payload_and_replay_fields(
    mutate,
) -> None:
    now = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
    signed = PhysicalCompletionAuthoritySigner(
        KEY,
        nonce_factory=lambda: "completion-nonce-1",
        utc_clock=lambda: now,
    ).sign(_completion_payload(), sequence=7)
    tampered = json.loads(json.dumps(signed))
    mutate(tampered)

    with pytest.raises(AuthorityVerificationError):
        PhysicalCompletionAuthorityVerifier(KEY, utc_clock=lambda: now).verify(tampered)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload.pop("evidence"),
        lambda payload: payload.__setitem__("timestamp", "2026-07-14T10:00:00Z"),
        lambda payload: payload.__setitem__("schema", "tfg.go2.telemetry-status.v1"),
        lambda payload: payload.__setitem__("state", "executing"),
        lambda payload: payload.__setitem__("generated_at_ns", True),
        lambda payload: payload.__setitem__("is_stop", "false"),
        lambda payload: payload.__setitem__("evidence", {}),
    ],
)
def test_physical_completion_signer_rejects_malformed_status_payload(mutate) -> None:
    payload = _completion_payload()
    mutate(payload)

    with pytest.raises(AuthorityVerificationError):
        PhysicalCompletionAuthoritySigner(KEY).sign(payload, sequence=1)


@pytest.mark.parametrize("sequence", [0, True, "1"])
def test_physical_completion_signer_rejects_invalid_sequence(sequence: object) -> None:
    with pytest.raises(AuthorityVerificationError, match="sequence"):
        PhysicalCompletionAuthoritySigner(KEY).sign(
            _completion_payload(),
            sequence=sequence,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload["authority"].pop("signature"),
        lambda payload: payload["authority"].__setitem__("extra", "field"),
        lambda payload: payload["authority"].__setitem__("signature", "not-hex"),
        lambda payload: payload["authority"].__setitem__(
            "schema", "tfg.go2.telemetry-authority.v1"
        ),
    ],
)
def test_physical_completion_verifier_rejects_malformed_authority_metadata(
    mutate,
) -> None:
    now = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
    signed = PhysicalCompletionAuthoritySigner(
        KEY,
        nonce_factory=lambda: "completion-nonce-1",
        utc_clock=lambda: now,
    ).sign(_completion_payload(), sequence=1)
    mutate(signed)

    with pytest.raises(AuthorityVerificationError):
        PhysicalCompletionAuthorityVerifier(KEY, utc_clock=lambda: now).verify(signed)


def test_physical_completion_rejects_wrong_producer_and_wrong_key() -> None:
    now = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
    signed = PhysicalCompletionAuthoritySigner(
        KEY,
        nonce_factory=lambda: "completion-nonce-1",
        utc_clock=lambda: now,
    ).sign(_completion_payload(), sequence=1)

    with pytest.raises(AuthorityVerificationError, match="producer identity"):
        PhysicalCompletionAuthorityVerifier(
            KEY,
            expected_producer_id="unexpected-producer",
            utc_clock=lambda: now,
        ).verify(signed)

    wrong_secret = AuthorityKey(KEY.key_id, KEY.key_version, b"Z" * 32)
    with pytest.raises(AuthorityVerificationError, match="signature is invalid"):
        PhysicalCompletionAuthorityVerifier(
            wrong_secret,
            utc_clock=lambda: now,
        ).verify(signed)


def test_physical_completion_verifier_rejects_replay_by_sequence_nonce_and_command_id() -> (
    None
):
    now = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
    verifier = PhysicalCompletionAuthorityVerifier(KEY, utc_clock=lambda: now)
    signer = PhysicalCompletionAuthoritySigner(
        KEY,
        nonce_factory=lambda: "completion-nonce-1",
        utc_clock=lambda: now,
    )
    signed = signer.sign(_completion_payload(command_id="physical-1"), sequence=1)
    assert verifier.verify(signed)["command_id"] == "physical-1"

    with pytest.raises(AuthorityVerificationError, match="replay"):
        verifier.verify(signed)

    stale_sequence = PhysicalCompletionAuthoritySigner(
        KEY,
        nonce_factory=lambda: "completion-nonce-2",
        utc_clock=lambda: now,
    ).sign(_completion_payload(command_id="physical-2"), sequence=1)
    with pytest.raises(AuthorityVerificationError, match="replay"):
        verifier.verify(stale_sequence)

    duplicate_command = PhysicalCompletionAuthoritySigner(
        KEY,
        nonce_factory=lambda: "completion-nonce-3",
        utc_clock=lambda: now,
    ).sign(_completion_payload(command_id="physical-1"), sequence=2)
    with pytest.raises(AuthorityVerificationError, match="command_id replay"):
        verifier.verify(duplicate_command)

    duplicate_nonce = PhysicalCompletionAuthoritySigner(
        KEY,
        nonce_factory=lambda: "completion-nonce-1",
        utc_clock=lambda: now,
    ).sign(_completion_payload(command_id="physical-3"), sequence=3)
    with pytest.raises(AuthorityVerificationError, match="replay"):
        verifier.verify(duplicate_nonce)


@pytest.mark.parametrize("offset_s", [-30.1, 5.1])
def test_physical_completion_verifier_rejects_stale_or_future_terminal(
    offset_s: float,
) -> None:
    generated_at_ns = int(
        (COMPLETION_NOW + timedelta(seconds=offset_s)).timestamp() * 1_000_000_000
    )
    signed = PhysicalCompletionAuthoritySigner(
        KEY,
        nonce_factory=lambda: "completion-freshness",
        utc_clock=lambda: COMPLETION_NOW,
    ).sign(
        _completion_payload(generated_at_ns=generated_at_ns),
        sequence=1,
    )

    with pytest.raises(AuthorityVerificationError, match="stale or future-dated"):
        PhysicalCompletionAuthorityVerifier(
            KEY,
            utc_clock=lambda: COMPLETION_NOW,
        ).verify(signed)


def test_producer_identity_and_timezone_are_mandatory_and_bound() -> None:
    with pytest.raises(AuthorityVerificationError, match="timezone"):
        EnvelopeAuthoritySigner(KEY, producer_id=PRODUCER_ID).sign(
            {**_envelope(), "timestamp": "2026-07-14T10:00:00"}
        )

    signed = EnvelopeAuthoritySigner(
        KEY,
        producer_id=PRODUCER_ID,
        nonce_factory=lambda: "nonce-identity",
    ).sign(_envelope())
    with pytest.raises(AuthorityVerificationError, match="producer identity"):
        EnvelopeAuthorityVerifier(
            KEY, expected_producer_id="unexpected-producer"
        ).verify(signed)

    signed["authority"]["producer_id"] = "different-producer"
    with pytest.raises(AuthorityVerificationError, match="producer identity"):
        EnvelopeAuthorityVerifier(KEY, expected_producer_id=PRODUCER_ID).verify(signed)


def test_key_file_must_be_owner_private_and_secret_is_redacted(tmp_path: Path) -> None:
    key_path = tmp_path / "authority.key"
    key_path.write_bytes(b"private-authority-material-32-bytes")
    key_path.chmod(0o644)
    env = {
        "TFG_GO2_AUTHORITY_KEY_FILE": str(key_path),
        "TFG_GO2_AUTHORITY_KEY_ID": "runtime",
        "TFG_GO2_AUTHORITY_KEY_VERSION": "1",
    }

    with pytest.raises(AuthorityConfigurationError, match="0400 or 0600"):
        load_authority_key_from_env(env, required=True)

    key_path.chmod(0o600)
    loaded = load_authority_key_from_env(env, required=True)
    assert loaded is not None
    assert "private-authority-material" not in repr(loaded)


def test_private_keyring_supports_rotation_and_rejects_duplicate_identity(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
    previous = AuthorityKey("runtime", "1", b"P" * 32)
    current = AuthorityKey("runtime", "2", b"C" * 32)

    def entry(key: AuthorityKey) -> dict[str, object]:
        return {
            "key_id": key.key_id,
            "key_version": key.key_version,
            "secret_b64": base64.b64encode(key.secret).decode("ascii"),
            "not_before": _canonical_utc(now - timedelta(hours=1)),
            "expires_at": _canonical_utc(now + timedelta(hours=1)),
            "revoked": False,
        }

    keyring_path = tmp_path / "authority-keyring.json"
    keyring_path.write_text(
        json.dumps(
            {
                "schema": "tfg.go2.authority-keyring.v1",
                "keys": [
                    entry(previous),
                    entry(current),
                ],
            }
        ),
        encoding="utf-8",
    )
    keyring_path.chmod(0o600)
    env = {
        "TFG_GO2_AUTHORITY_KEYRING_FILE": str(keyring_path),
        "TFG_GO2_AUTHORITY_PRODUCER_ID": PRODUCER_ID,
    }

    accepted = load_authority_keyring_from_env(env, required=True)
    verifier = EnvelopeAuthorityVerifier(
        accepted,
        expected_producer_id=load_authority_producer_id(env, required=True),
        utc_clock=lambda: now,
    )
    for key in (previous, current):
        signed = EnvelopeAuthoritySigner(
            key,
            producer_id=PRODUCER_ID,
            nonce_factory=lambda key=key: f"nonce-{key.key_version}",
            utc_clock=lambda: now,
        ).sign(_envelope())
        assert verifier.verify(signed)["key_version"] == key.key_version

    retired = json.loads(keyring_path.read_text(encoding="utf-8"))
    retired["keys"][0]["revoked"] = True
    keyring_path.write_text(json.dumps(retired), encoding="utf-8")
    retired_verifier = EnvelopeAuthorityVerifier(
        load_authority_keyring_from_env(env, required=True),
        expected_producer_id=PRODUCER_ID,
        utc_clock=lambda: now,
    )
    retired_envelope = EnvelopeAuthoritySigner(
        previous,
        producer_id=PRODUCER_ID,
        nonce_factory=lambda: "nonce-retired",
        utc_clock=lambda: now,
    ).sign(_envelope())
    with pytest.raises(AuthorityVerificationError, match="revoked"):
        retired_verifier.verify(retired_envelope)

    retired["keys"][1]["expires_at"] = _canonical_utc(now)
    keyring_path.write_text(json.dumps(retired), encoding="utf-8")
    expired_verifier = EnvelopeAuthorityVerifier(
        load_authority_keyring_from_env(env, required=True),
        expected_producer_id=PRODUCER_ID,
        utc_clock=lambda: now,
    )
    expired_envelope = EnvelopeAuthoritySigner(
        current,
        producer_id=PRODUCER_ID,
        nonce_factory=lambda: "nonce-expired",
        utc_clock=lambda: now,
    ).sign(_envelope())
    with pytest.raises(AuthorityVerificationError, match="expired"):
        expired_verifier.verify(expired_envelope)

    duplicate = json.loads(keyring_path.read_text(encoding="utf-8"))
    duplicate["keys"].append(dict(duplicate["keys"][0]))
    keyring_path.write_text(json.dumps(duplicate), encoding="utf-8")
    with pytest.raises(AuthorityConfigurationError, match="unique"):
        load_authority_keyring_from_env(env, required=True)


def _write_approval(path: Path, allowlist_path: Path, now: datetime) -> None:
    repo_root = path.parent
    evidence_dir = repo_root / "var/evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    stop_evidence = evidence_dir / "stop.json"
    move_evidence = evidence_dir / "move.json"
    stop_evidence.write_bytes(b'{"result":"confirmed"}\n')
    move_evidence.write_bytes(b'{"bounded":true,"result":"confirmed"}\n')
    stop_evidence.chmod(0o600)
    move_evidence.chmod(0o600)
    approved_at = now.replace(microsecond=0) - timedelta(minutes=1)
    payload = {
        "schema": "tfg.go2.command-set-approval.v2",
        "approval_id": "lab-approval-1",
        "command_set": "go2_sport_mode_2026_06",
        "allowlist_sha256": sha256_file(allowlist_path),
        "approved": True,
        "approved_at": _canonical_utc(approved_at),
        "expires_at": _canonical_utc(approved_at + timedelta(minutes=60)),
        "approved_by": "physical-lab-supervisor",
        "profiles": ["micro_lab"],
        "robot": {
            "model": "Go2",
            "identity": "sha256:" + "1" * 64,
            "identity_scheme": "sha256-salted-v1",
            "identity_version": "lowstate-u32",
            "firmware": "test-firmware",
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


def test_command_set_approval_is_bound_to_exact_allowlist_sha256(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
    allowlist_path = tmp_path / "action_allowlist.yaml"
    allowlist_path.write_text("verify_on_robot: true\n", encoding="utf-8")
    approval_path = tmp_path / "approval.json"
    _write_approval(approval_path, allowlist_path, now)

    metadata = validate_command_set_approval(
        approval_path,
        allowlist_path=allowlist_path,
        expected_command_set="go2_sport_mode_2026_06",
        expected_api_ids={"StopMove": 1003, "Move": 1008},
        expected_profile="micro_lab",
        now=now,
        repo_root=tmp_path,
    )
    assert metadata["allowlist_sha256"] == sha256_file(allowlist_path)
    assert metadata["robot"]["identity_version"] == "lowstate-u32"
    assert metadata["identity_observation"] == {
        "required_samples": 2,
        "max_age_s": 2.0,
    }

    allowlist_path.write_text("verify_on_robot: false\n", encoding="utf-8")
    with pytest.raises(CommandSetApprovalError, match="allowlist_sha256"):
        validate_command_set_approval(
            approval_path,
            allowlist_path=allowlist_path,
            expected_command_set="go2_sport_mode_2026_06",
            expected_api_ids={"StopMove": 1003, "Move": 1008},
            expected_profile="micro_lab",
            now=now,
            repo_root=tmp_path,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("required_samples", 1),
        ("required_samples", True),
        ("max_age_s", 0.0),
        ("max_age_s", "inf"),
    ],
)
def test_command_set_approval_rejects_invalid_identity_observation(
    tmp_path: Path,
    field: str,
    value: object,
) -> None:
    now = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
    allowlist_path = tmp_path / "action_allowlist.yaml"
    allowlist_path.write_text("verify_on_robot: true\n", encoding="utf-8")
    approval_path = tmp_path / "approval.json"
    _write_approval(approval_path, allowlist_path, now)
    payload = json.loads(approval_path.read_text(encoding="ascii"))
    payload["identity_observation"][field] = value
    approval_path.write_bytes(_canonical_json(payload))

    with pytest.raises(CommandSetApprovalError, match="identity"):
        validate_command_set_approval(
            approval_path,
            allowlist_path=allowlist_path,
            expected_command_set="go2_sport_mode_2026_06",
            expected_api_ids={"StopMove": 1003, "Move": 1008},
            expected_profile="micro_lab",
            now=now,
            repo_root=tmp_path,
        )

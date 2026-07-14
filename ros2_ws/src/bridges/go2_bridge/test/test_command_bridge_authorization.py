from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

from go2_bridge.authority import (
    AuthorityKey,
    EnvelopeAuthoritySigner,
    EnvelopeAuthorityVerifier,
)
from go2_bridge.command_bridge import (
    OPERATOR_AUTHORIZATION_REJECTION,
    CommandBridgeCore,
)
from go2_bridge.envelope_translator import DryRunBridge
from go2_bridge.operator_authorization import (
    OperatorAuthorizationSigner,
    OperatorAuthorizationVerifier,
)
from test_command_bridge_core import (
    ACTION_ALLOWLIST_PATH,
    TEST_AUTHORITY_KEY,
    TEST_PRODUCER_ID,
    _approval,
    _authorized_move,
    _gate_report,
    _scan,
    _stop,
)


TARGET_MODE = "HARDWARE_MICRO_LAB"


def _unsigned_envelope(
    approval: dict[str, object],
    *,
    now: datetime,
    command_id: str,
    scan: bool = False,
) -> dict[str, object]:
    if not scan:
        envelope = _authorized_move(
            approval,
            command_id=command_id,
            timestamp=now.isoformat(),
            sign=False,
        )
        envelope.pop("operator_authorization", None)
        envelope.update({"action": "move_relative", "target": "base"})
        return envelope

    envelope = _scan()
    envelope.update(
        {
            "timestamp": now.isoformat(),
            "command_id": command_id,
            "mode": "hardware",
            "action": "explore_environment",
            "target": "base",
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
    return envelope


def _operator_authorization(
    envelope: dict[str, object],
    *,
    now: datetime,
    key: AuthorityKey = TEST_AUTHORITY_KEY,
    ttl_seconds: float = 15.0,
    **binding_overrides: object,
) -> dict[str, object]:
    binding = {
        "command_id": envelope["command_id"],
        "action": "move_forward",
        "target": "base",
        "parameters": {"distance_m": 0.1},
        "target_profile": TARGET_MODE,
    }
    binding.update(binding_overrides)
    return OperatorAuthorizationSigner(
        key,
        ttl_seconds=ttl_seconds,
        utc_clock=lambda: now,
        token_factory=lambda: f"authorization-{envelope['command_id']}",
    ).sign(
        challenge_id=f"challenge-{envelope['command_id']}",
        command_id=str(binding["command_id"]),
        action=str(binding["action"]),
        target=str(binding["target"]),
        parameters=binding["parameters"],  # type: ignore[arg-type]
        target_profile=str(binding["target_profile"]),
        confirmation_count=2,
    )


def _sign_outer(envelope: dict[str, object], *, now: datetime) -> dict[str, object]:
    return EnvelopeAuthoritySigner(
        TEST_AUTHORITY_KEY,
        producer_id=TEST_PRODUCER_ID,
        nonce_factory=lambda: f"nonce-{envelope['command_id']}",
        utc_clock=lambda: now,
    ).sign(envelope)


def _core(
    tmp_path: Path,
    *,
    now: datetime,
    operator_clock: list[datetime] | None = None,
    operator_key: AuthorityKey = TEST_AUTHORITY_KEY,
) -> tuple[CommandBridgeCore, DryRunBridge, dict[str, object], list[dict[str, object]]]:
    approval_path, approval = _approval(tmp_path / "approval.json", now=now)
    publisher = DryRunBridge()
    statuses: list[dict[str, object]] = []
    verification_clock = operator_clock or [now]
    core = CommandBridgeCore(
        publisher=publisher,
        backend="sdk2",
        expected_profile="micro_lab",
        target_mode=TARGET_MODE,
        gate_report_path=_gate_report(tmp_path / "gate.json", TARGET_MODE),
        live_safety_provider=lambda: {"movement_allowed": True},
        utc_clock=lambda: now,
        replay_clock=lambda: now.timestamp(),
        authority_verifier=EnvelopeAuthorityVerifier(
            TEST_AUTHORITY_KEY,
            expected_producer_id=TEST_PRODUCER_ID,
            utc_clock=lambda: now,
        ),
        operator_authorization_verifier=OperatorAuthorizationVerifier(
            operator_key,
            utc_clock=lambda: verification_clock[0],
        ),
        command_set_approval_path=approval_path,
        action_allowlist_path=ACTION_ALLOWLIST_PATH,
        approval_repo_root=tmp_path,
        replay_state_path=tmp_path / "var/go2_command_bridge/replay.json",
        replay_var_root=tmp_path / "var",
        status_callback=statuses.append,
        start_worker=False,
        wait_fn=lambda event, _seconds: event.is_set(),
    )
    return core, publisher, approval, statuses


def _authorized_raw(
    approval: dict[str, object],
    *,
    now: datetime,
    command_id: str,
    authorization: dict[str, object] | None = None,
    scan: bool = False,
) -> str:
    envelope = _unsigned_envelope(
        approval,
        now=now,
        command_id=command_id,
        scan=scan,
    )
    envelope["operator_authorization"] = (
        authorization
        if authorization is not None
        else _operator_authorization(envelope, now=now)
    )
    return json.dumps(_sign_outer(envelope, now=now))


def test_exact_operator_authorization_dispatches_bounded_move(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    core, publisher, approval, _statuses = _core(tmp_path, now=now)
    raw = _authorized_raw(
        approval,
        now=now,
        command_id="operator-authorized-move",
    )

    assert core.handle_message(raw).accepted is True
    assert core.executor.process_next() is True
    assert [command.api_name for command in publisher.sent] == ["Move", "StopMove"]


@pytest.mark.parametrize(
    ("field", "wrong_value"),
    [
        ("command_id", "another-command"),
        ("target_profile", "HARDWARE_FULL_LAB"),
    ],
)
def test_operator_authorization_rejects_bridge_owned_binding_mismatch(
    tmp_path: Path,
    field: str,
    wrong_value: object,
) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    core, publisher, approval, _statuses = _core(tmp_path, now=now)
    envelope = _unsigned_envelope(
        approval,
        now=now,
        command_id=f"mismatch-{field}",
    )
    envelope["operator_authorization"] = _operator_authorization(
        envelope,
        now=now,
        **{field: wrong_value},
    )

    result = core.handle_message(json.dumps(_sign_outer(envelope, now=now)))

    assert result.accepted is False
    assert result.error == OPERATOR_AUTHORIZATION_REJECTION
    assert publisher.sent == []


def test_semantic_binding_need_not_equal_transformed_physical_fields(
    tmp_path: Path,
) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    core, publisher, approval, _statuses = _core(tmp_path, now=now)
    envelope = _unsigned_envelope(
        approval,
        now=now,
        command_id="semantic-proof-over-transformed-move",
    )
    authorization = _operator_authorization(
        envelope,
        now=now,
        action="move_forward",
        target="base",
        parameters={"distance_m": 0.1},
    )
    semantic_command = authorization["command"]
    assert isinstance(semantic_command, dict)
    assert semantic_command["action"] != envelope["action"]
    assert semantic_command["parameters"] != envelope["parameters"]
    envelope["operator_authorization"] = authorization

    result = core.handle_message(json.dumps(_sign_outer(envelope, now=now)))

    assert result.accepted is True
    assert core.executor.process_next() is True
    assert [command.api_name for command in publisher.sent] == ["Move", "StopMove"]


def test_tampered_operator_proof_fails_with_sanitized_reason(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    core, publisher, approval, _statuses = _core(tmp_path, now=now)
    envelope = _unsigned_envelope(
        approval,
        now=now,
        command_id="tampered-proof",
    )
    authorization = _operator_authorization(envelope, now=now)
    authorization["signature"] = "0" * 64
    envelope["operator_authorization"] = authorization

    result = core.handle_message(json.dumps(_sign_outer(envelope, now=now)))

    assert result.accepted is False
    assert result.error == OPERATOR_AUTHORIZATION_REJECTION
    assert "signature" not in result.error.lower()
    assert TEST_AUTHORITY_KEY.key_id not in result.error
    assert publisher.sent == []


def test_outer_hmac_still_binds_the_transformed_physical_envelope(
    tmp_path: Path,
) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    core, publisher, approval, _statuses = _core(tmp_path, now=now)
    signed = json.loads(
        _authorized_raw(
            approval,
            now=now,
            command_id="tampered-physical-envelope",
        )
    )
    parameters = signed["parameters"]
    assert isinstance(parameters, dict)
    parameters["dx_m"] = 0.2

    result = core.handle_message(json.dumps(signed))

    assert result.accepted is False
    assert "signature" in (result.error or "").lower()
    assert publisher.sent == []


def test_client_confirmation_count_cannot_replace_operator_authority(
    tmp_path: Path,
) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    core, publisher, approval, _statuses = _core(tmp_path, now=now)
    envelope = _unsigned_envelope(
        approval,
        now=now,
        command_id="client-confirmation-only",
    )
    envelope["confirmation_count"] = 2

    result = core.handle_message(json.dumps(_sign_outer(envelope, now=now)))

    assert result.accepted is False
    assert result.error == OPERATOR_AUTHORIZATION_REJECTION
    assert publisher.sent == []


def test_stale_operator_authorization_is_rechecked_at_dispatch(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    operator_clock = [now]
    core, publisher, approval, statuses = _core(
        tmp_path,
        now=now,
        operator_clock=operator_clock,
    )
    envelope = _unsigned_envelope(
        approval,
        now=now,
        command_id="expires-before-dispatch",
    )
    authorization = _operator_authorization(
        envelope,
        now=now,
        ttl_seconds=1.0,
    )
    raw = _authorized_raw(
        approval,
        now=now,
        command_id="expires-before-dispatch",
        authorization=authorization,
    )

    assert core.handle_message(raw).accepted is True
    operator_clock[0] = now + timedelta(seconds=2)

    assert core.executor.process_next() is True
    assert publisher.sent == []
    assert statuses[-1]["state"] == "execution_error"
    assert statuses[-1]["error"] == OPERATOR_AUTHORIZATION_REJECTION


def test_inactive_operator_key_is_rejected_independently(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    signing_key = AuthorityKey("operator-only", "1", b"O" * 32)
    inactive_key = AuthorityKey("operator-only", "1", b"O" * 32, revoked=True)
    core, publisher, approval, _statuses = _core(
        tmp_path,
        now=now,
        operator_key=inactive_key,
    )
    envelope = _unsigned_envelope(
        approval,
        now=now,
        command_id="inactive-operator-key",
    )
    envelope["operator_authorization"] = _operator_authorization(
        envelope,
        now=now,
        key=signing_key,
    )

    result = core.handle_message(json.dumps(_sign_outer(envelope, now=now)))

    assert result.accepted is False
    assert result.error == OPERATOR_AUTHORIZATION_REJECTION
    assert publisher.sent == []


def test_outer_replay_cache_consumes_authorized_command_at_admission(
    tmp_path: Path,
) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    core, publisher, approval, _statuses = _core(tmp_path, now=now)
    raw = _authorized_raw(
        approval,
        now=now,
        command_id="single-use-authorized-command",
    )

    assert core.handle_message(raw).accepted is True
    replay = core.handle_message(raw)

    assert replay.accepted is False
    assert "duplicado" in (replay.error or "").lower()
    assert publisher.sent == []
    assert core.executor.process_next() is True
    assert [command.api_name for command in publisher.sent] == ["Move", "StopMove"]


def test_one_authorization_remains_valid_for_all_segments_of_one_command(
    tmp_path: Path,
) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    core, publisher, approval, _statuses = _core(tmp_path, now=now)
    raw = _authorized_raw(
        approval,
        now=now,
        command_id="authorized-segmented-scan",
        scan=True,
    )

    assert core.handle_message(raw).accepted is True
    assert core.executor.process_next() is True
    assert [command.api_name for command in publisher.sent] == [
        "Move",
        "StopMove",
        "Move",
        "StopMove",
        "Move",
        "StopMove",
        "Move",
        "StopMove",
    ]


def test_stopmove_bypasses_all_operator_authorization_requirements(
    tmp_path: Path,
) -> None:
    publisher = DryRunBridge()
    core = CommandBridgeCore(
        publisher=publisher,
        backend="sdk2",
        replay_state_path=tmp_path / "var/go2_command_bridge/replay.json",
        replay_var_root=tmp_path / "var",
        start_worker=False,
    )

    assert core.handle_message(json.dumps(_stop())).accepted is True
    assert core.executor.process_next() is True
    assert [command.api_name for command in publisher.sent] == ["StopMove"]

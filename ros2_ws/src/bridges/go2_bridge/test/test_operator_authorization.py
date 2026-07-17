from datetime import datetime, timedelta, timezone

import pytest

from go2_bridge.authority import AuthorityKey, AuthorityVerificationError
from go2_bridge.operator_authorization import (
    OperatorAuthorizationSigner,
    OperatorAuthorizationVerifier,
)


KEY = AuthorityKey("operator-test", "v1", b"o" * 32)
NOW = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)


def _signed(**overrides):
    values = {
        "challenge_id": "challenge-1",
        "command_id": "command-1",
        "action": "move_forward",
        "target": "base",
        "parameters": {"distance_m": 0.1},
        "target_profile": "HARDWARE_MICRO_LAB",
        "confirmation_count": 2,
    }
    values.update(overrides)
    return OperatorAuthorizationSigner(
        KEY,
        utc_clock=lambda: NOW,
        token_factory=lambda: "authorization-1",
    ).sign(**values)


def test_operator_authorization_binds_exact_command_and_profile() -> None:
    authorization = _signed()
    result = OperatorAuthorizationVerifier(KEY, utc_clock=lambda: NOW).verify(
        authorization,
        command_id="command-1",
        action="move_forward",
        target="base",
        parameters={"distance_m": 0.1},
        target_profile="HARDWARE_MICRO_LAB",
    )
    assert result["authorization_id"] == "authorization-1"
    assert result["challenge_id"] == "challenge-1"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("command_id", "command-2"),
        ("action", "turn_left"),
        ("target", "arm"),
        ("parameters", {"distance_m": 0.2}),
        ("target_profile", "HARDWARE_FULL_LAB"),
    ],
)
def test_operator_authorization_rejects_binding_mismatch(field, value) -> None:
    authorization = _signed()
    expected = {
        "command_id": "command-1",
        "action": "move_forward",
        "target": "base",
        "parameters": {"distance_m": 0.1},
        "target_profile": "HARDWARE_MICRO_LAB",
    }
    expected[field] = value
    with pytest.raises(AuthorityVerificationError, match="does not match"):
        OperatorAuthorizationVerifier(KEY, utc_clock=lambda: NOW).verify(
            authorization, **expected
        )


def test_operator_authorization_rejects_tamper_and_expiry() -> None:
    authorization = _signed()
    tampered = dict(authorization)
    tampered["confirmation_count"] = 1
    with pytest.raises(AuthorityVerificationError):
        OperatorAuthorizationVerifier(KEY, utc_clock=lambda: NOW).verify(tampered)
    with pytest.raises(AuthorityVerificationError, match="expired"):
        OperatorAuthorizationVerifier(
            KEY, utc_clock=lambda: NOW + timedelta(seconds=16)
        ).verify(authorization)


def test_signer_refuses_client_claimed_single_or_excess_confirmation() -> None:
    signer = OperatorAuthorizationSigner(KEY, utc_clock=lambda: NOW)
    for count in (0, 1, 3, 99):
        with pytest.raises(AuthorityVerificationError, match="exactly two"):
            signer.sign(
                challenge_id="challenge-1",
                command_id="command-1",
                action="move_forward",
                target="base",
                parameters={"distance_m": 0.1},
                target_profile="HARDWARE_MICRO_LAB",
                confirmation_count=count,
            )

from datetime import datetime, timezone

from go2_bridge.authority import AuthorityKey
from go2_bridge.operator_authorization import (
    OperatorAuthorizationSigner,
    OperatorAuthorizationVerifier,
)
from voice_gateway.hardware_confirmation import ChallengeStatus
from voice_gateway.hardware_confirmation_flow import HardwareConfirmationCoordinator


def test_coordinator_needs_create_and_two_distinct_confirm_calls() -> None:
    now = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
    key = AuthorityKey("operator-test", "v1", b"o" * 32)
    coordinator = HardwareConfirmationCoordinator(
        signer=OperatorAuthorizationSigner(
            key,
            utc_clock=lambda: now,
            token_factory=lambda: "authorization-1",
        ),
        session_token="server-session",
        operator_token="server-operator",
    )
    command = {
        "command_id": "command-final",
        "action": "move_forward",
        "target": "base",
        "parameters": {"distance_m": 0.1},
        "target_profile": "HARDWARE_MICRO_LAB",
    }
    created = coordinator.advance(challenge_id=None, confirm=False, **command)
    assert created.state.status is ChallengeStatus.PENDING
    assert created.state.confirmation_count == 0
    assert created.authorization is None

    unchanged = coordinator.advance(
        challenge_id=created.state.challenge_id, confirm=False, **command
    )
    assert unchanged.state.confirmation_count == 0

    first = coordinator.advance(
        challenge_id=created.state.challenge_id, confirm=True, **command
    )
    assert first.state.confirmation_count == 1
    assert first.authorization is None

    second = coordinator.advance(
        challenge_id=created.state.challenge_id, confirm=True, **command
    )
    assert second.authorized is True
    assert second.state.status is ChallengeStatus.CONSUMED
    OperatorAuthorizationVerifier(key, utc_clock=lambda: now).verify(
        second.authorization or {},
        command_id="command-final",
        action="move_forward",
        target="base",
        parameters={"distance_m": 0.1},
        target_profile="HARDWARE_MICRO_LAB",
    )

    replay = coordinator.advance(
        challenge_id=created.state.challenge_id, confirm=True, **command
    )
    assert replay.authorized is False
    assert replay.state.status is ChallengeStatus.CONSUMED


def test_changed_command_invalidates_pending_challenge() -> None:
    coordinator = HardwareConfirmationCoordinator(
        session_token="server-session", operator_token="server-operator"
    )
    created = coordinator.advance(
        challenge_id=None,
        confirm=False,
        command_id="command-1",
        action="move_forward",
        target="base",
        parameters={"distance_m": 0.1},
        target_profile="HARDWARE_MICRO_LAB",
    )
    changed = coordinator.advance(
        challenge_id=created.state.challenge_id,
        confirm=True,
        command_id="command-2",
        action="move_forward",
        target="base",
        parameters={"distance_m": 0.2},
        target_profile="HARDWARE_MICRO_LAB",
    )
    assert changed.state.status is ChallengeStatus.INVALIDATED
    assert changed.authorized is False

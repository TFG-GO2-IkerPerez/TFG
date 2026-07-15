from __future__ import annotations

import threading

import pytest

from voice_gateway.hardware_confirmation import (
    ChallengeStatus,
    HardwareConfirmationError,
    HardwareConfirmationLedger,
    LedgerCapacityError,
    command_fingerprint,
)


class Clock:
    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def _create(ledger: HardwareConfirmationLedger, **overrides: object):
    values: dict[str, object] = {
        "session_token": "session-secret",
        "operator_token": "operator-secret",
        "command": "move_forward",
        "parameters": {"distance_m": 0.2, "speed": 0.1},
        "hardware_profile": "HARDWARE_MICRO_LAB",
    }
    values.update(overrides)
    return ledger.create_challenge(**values)  # type: ignore[arg-type]


def _confirm(
    ledger: HardwareConfirmationLedger, challenge_id: str, **overrides: object
):
    values: dict[str, object] = {
        "challenge_id": challenge_id,
        "session_token": "session-secret",
        "operator_token": "operator-secret",
        "command": "move_forward",
        "parameters": {"distance_m": 0.2, "speed": 0.1},
        "hardware_profile": "HARDWARE_MICRO_LAB",
    }
    values.update(overrides)
    return ledger.confirm(**values)  # type: ignore[arg-type]


def _consume(
    ledger: HardwareConfirmationLedger, challenge_id: str, **overrides: object
):
    values: dict[str, object] = {
        "challenge_id": challenge_id,
        "session_token": "session-secret",
        "operator_token": "operator-secret",
        "command": "move_forward",
        "parameters": {"distance_m": 0.2, "speed": 0.1},
        "hardware_profile": "HARDWARE_MICRO_LAB",
    }
    values.update(overrides)
    return ledger.consume(**values)  # type: ignore[arg-type]


def test_fingerprint_is_canonical_and_binds_command_parameters_and_profile() -> None:
    first = command_fingerprint(
        command=" move_forward ",
        parameters={"speed": 0.1, "distance_m": 0.2},
        hardware_profile=" HARDWARE_MICRO_LAB ",
    )
    reordered = command_fingerprint(
        command="move_forward",
        parameters={"distance_m": 0.2, "speed": 0.1},
        hardware_profile="HARDWARE_MICRO_LAB",
    )
    changed = command_fingerprint(
        command="move_forward",
        parameters={"distance_m": 0.3, "speed": 0.1},
        hardware_profile="HARDWARE_MICRO_LAB",
    )

    assert first == reordered
    assert first != changed


def test_two_separate_confirmation_calls_are_required_and_limited_to_one_each() -> None:
    ledger = HardwareConfirmationLedger()
    challenge = _create(ledger)

    first = _confirm(ledger, challenge.challenge_id)
    repeated = _confirm(ledger, challenge.challenge_id)
    replay = _confirm(ledger, challenge.challenge_id)

    assert first.status is ChallengeStatus.PENDING
    assert first.confirmation_count == 1
    assert repeated.status is ChallengeStatus.APPROVED
    assert repeated.confirmation_count == 2
    assert replay.status is ChallengeStatus.APPROVED
    assert replay.confirmation_count == 2
    assert repeated.remaining_confirmations == 0


def test_client_confirmation_count_cannot_be_injected_into_the_api() -> None:
    ledger = HardwareConfirmationLedger()
    challenge = _create(ledger)

    with pytest.raises(TypeError):
        ledger.confirm(  # type: ignore[call-arg]
            challenge_id=challenge.challenge_id,
            session_token="session-secret",
            operator_token="operator-secret",
            command="move_forward",
            parameters={},
            hardware_profile="HARDWARE_MICRO_LAB",
            confirmation_count=99,
        )

    assert ledger.state(challenge.challenge_id).confirmation_count == 0


def test_identity_mismatch_does_not_advance_or_invalidate_the_owner_challenge() -> None:
    ledger = HardwareConfirmationLedger()
    challenge = _create(ledger)

    mismatch = _confirm(ledger, challenge.challenge_id, operator_token="other-operator")

    assert mismatch.status is ChallengeStatus.IDENTITY_MISMATCH
    assert ledger.state(challenge.challenge_id).status is ChallengeStatus.PENDING
    assert ledger.state(challenge.challenge_id).confirmation_count == 0


@pytest.mark.parametrize(
    "overrides",
    [
        {"command": "turn_left"},
        {"parameters": {"distance_m": 0.3, "speed": 0.1}},
        {"hardware_profile": "HARDWARE_MAPPED_LAB"},
    ],
)
def test_command_change_invalidates_the_challenge(overrides: dict[str, object]) -> None:
    ledger = HardwareConfirmationLedger()
    challenge = _create(ledger)

    result = _confirm(ledger, challenge.challenge_id, **overrides)

    assert result.status is ChallengeStatus.INVALIDATED
    assert (
        _confirm(ledger, challenge.challenge_id).status is ChallengeStatus.INVALIDATED
    )


def test_creating_a_different_command_for_the_same_identity_invalidates_the_old_one() -> (
    None
):
    ledger = HardwareConfirmationLedger()
    original = _create(ledger)
    replacement = _create(ledger, command="turn_left", parameters={"degrees": 15})

    assert original.challenge_id != replacement.challenge_id
    assert ledger.state(original.challenge_id).status is ChallengeStatus.INVALIDATED
    assert replacement.status is ChallengeStatus.PENDING


def test_expiration_uses_injected_monotonic_time_and_blocks_consume() -> None:
    clock = Clock()
    ledger = HardwareConfirmationLedger(ttl_seconds=5, clock=clock)
    challenge = _create(ledger)
    _confirm(ledger, challenge.challenge_id)
    _confirm(ledger, challenge.challenge_id)
    clock.now += 5

    expired = _consume(ledger, challenge.challenge_id)

    assert expired.authorized is False
    assert expired.state.status is ChallengeStatus.EXPIRED
    assert expired.state.expires_in_seconds == 0.0


def test_approved_challenge_is_consumed_once_and_replay_is_denied() -> None:
    ledger = HardwareConfirmationLedger()
    challenge = _create(ledger)
    _confirm(ledger, challenge.challenge_id)
    _confirm(ledger, challenge.challenge_id)

    authorized = _consume(ledger, challenge.challenge_id)
    replay = _consume(ledger, challenge.challenge_id)

    assert authorized.authorized is True
    assert authorized.state.status is ChallengeStatus.CONSUMED
    assert replay.authorized is False
    assert replay.state.status is ChallengeStatus.CONSUMED


def test_cancel_and_reset_cancel_only_owned_active_challenges() -> None:
    ledger = HardwareConfirmationLedger()
    first = _create(ledger)
    second = _create(
        ledger,
        session_token="second-session",
        operator_token="second-operator",
        command="turn_right",
        parameters={"degrees": 10},
    )

    canceled = ledger.cancel(
        challenge_id=first.challenge_id,
        session_token="session-secret",
        operator_token="operator-secret",
    )
    reset = ledger.reset(
        session_token="second-session", operator_token="second-operator"
    )

    assert canceled.status is ChallengeStatus.CANCELED
    assert reset == 1
    assert ledger.state(second.challenge_id).status is ChallengeStatus.CANCELED
    assert (
        ledger.reset(session_token="second-session", operator_token="second-operator")
        == 0
    )


def test_public_state_and_snapshot_never_disclose_tokens_hashes_or_command_payload() -> (
    None
):
    ledger = HardwareConfirmationLedger()
    challenge = _create(
        ledger,
        session_token="session-super-secret",
        operator_token="operator-super-secret",
        command="open_gripper",
        parameters={"pin": "secret-parameter"},
    )

    exposed = repr(ledger.state(challenge.challenge_id)) + repr(ledger.snapshot())

    for secret in (
        "session-super-secret",
        "operator-super-secret",
        "open_gripper",
        "secret-parameter",
    ):
        assert secret not in exposed


def test_capacity_is_bounded_and_never_evicts_an_active_challenge() -> None:
    ledger = HardwareConfirmationLedger(max_entries=1)
    active = _create(ledger)

    with pytest.raises(LedgerCapacityError):
        _create(
            ledger,
            session_token="other-session",
            operator_token="other-operator",
            command="turn_left",
            parameters={"degrees": 15},
        )

    ledger.cancel(
        challenge_id=active.challenge_id,
        session_token="session-secret",
        operator_token="operator-secret",
    )
    replacement = _create(
        ledger,
        session_token="other-session",
        operator_token="other-operator",
        command="turn_left",
        parameters={"degrees": 15},
    )

    assert len(ledger.snapshot()) == 1
    assert ledger.state(active.challenge_id).status is ChallengeStatus.UNKNOWN
    assert replacement.status is ChallengeStatus.PENDING


def test_invalid_inputs_and_non_json_parameters_are_rejected() -> None:
    with pytest.raises(HardwareConfirmationError):
        HardwareConfirmationLedger(ttl_seconds=0)
    with pytest.raises(HardwareConfirmationError):
        command_fingerprint(
            command="move_forward",
            parameters={"invalid": {1, 2}},
            hardware_profile="HARDWARE_MICRO_LAB",
        )


def test_concurrent_confirms_cannot_skip_double_confirmation_or_authorize_twice() -> (
    None
):
    ledger = HardwareConfirmationLedger()
    challenge = _create(ledger)
    barrier = threading.Barrier(17)
    states: list[ChallengeStatus] = []
    authorizations: list[bool] = []
    lock = threading.Lock()

    def confirm_worker() -> None:
        barrier.wait()
        result = _confirm(ledger, challenge.challenge_id)
        with lock:
            states.append(result.status)

    threads = [threading.Thread(target=confirm_worker) for _ in range(16)]
    for thread in threads:
        thread.start()
    barrier.wait()
    for thread in threads:
        thread.join()

    assert len(states) == 16
    assert ledger.state(challenge.challenge_id).confirmation_count == 2
    assert ledger.state(challenge.challenge_id).status is ChallengeStatus.APPROVED

    consume_barrier = threading.Barrier(17)

    def consume_worker() -> None:
        consume_barrier.wait()
        result = _consume(ledger, challenge.challenge_id)
        with lock:
            authorizations.append(result.authorized)

    consumers = [threading.Thread(target=consume_worker) for _ in range(16)]
    for thread in consumers:
        thread.start()
    consume_barrier.wait()
    for thread in consumers:
        thread.join()

    assert authorizations.count(True) == 1
    assert ledger.state(challenge.challenge_id).status is ChallengeStatus.CONSUMED

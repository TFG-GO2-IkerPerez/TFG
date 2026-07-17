from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from types import SimpleNamespace

import pytest

from go2_bridge.robot_identity import (
    LOWSTATE_IDENTITY_SCHEME,
    LOWSTATE_IDENTITY_VERSION,
    ObservedRobotIdentityLatch,
    RobotIdentityError,
    RobotIdentityNotReadyError,
    RobotIdentityRejectedError,
    canonicalize_lowstate_identity,
    pseudonymize_lowstate_serial,
)


SALT = b"private-test-salt-material-32-bytes"
SN = (3_456_789_012, 2_345_678_901)
VERSION = (1_234, 5_678)


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _low_state(
    *,
    sn: tuple[int, int] = SN,
    version: tuple[int, int] = VERSION,
    tick: int = 1,
) -> SimpleNamespace:
    return SimpleNamespace(sn=list(sn), version=list(version), tick=tick)


def _approval_robot(*, salt: bytes = SALT) -> dict[str, str]:
    observed = canonicalize_lowstate_identity(_low_state(), salt=salt)
    return observed.approval_robot(include_scheme=True)


def test_lowstate_canonicalization_is_stable_versioned_and_salted() -> None:
    first = canonicalize_lowstate_identity(_low_state(), salt=SALT)
    second = canonicalize_lowstate_identity(
        SimpleNamespace(sn=SN, version=VERSION), salt=SALT
    )

    assert first == second
    assert first.identity.startswith("sha256:")
    assert len(first.identity) == len("sha256:") + 64
    assert first.identity_version == LOWSTATE_IDENTITY_VERSION
    assert first.identity_scheme == LOWSTATE_IDENTITY_SCHEME
    assert first.firmware == "lowstate-u32:1234:5678"
    assert first.identity != pseudonymize_lowstate_serial(
        SN, salt=b"different-private-salt-material"
    )


@pytest.mark.parametrize(
    "sn,version",
    [
        ((1,), VERSION),
        ((1, 2, 3), VERSION),
        ((-1, 2), VERSION),
        ((True, 2), VERSION),
        ((1 << 32, 2), VERSION),
        (SN, (1,)),
        (SN, (1, "2")),
    ],
)
def test_malformed_lowstate_identity_is_rejected_without_value_leak(
    sn: object, version: object
) -> None:
    with pytest.raises(RobotIdentityError) as raised:
        canonicalize_lowstate_identity(
            SimpleNamespace(sn=sn, version=version), salt=SALT
        )

    rendered = str(raised.value)
    assert str(SN[0]) not in rendered
    assert str(SN[1]) not in rendered


def test_latch_requires_identical_fresh_samples_and_exact_approval() -> None:
    clock = FakeClock()
    latch = ObservedRobotIdentityLatch(
        _approval_robot(), salt=SALT, required_samples=3, max_age_s=0.5, clock=clock
    )

    assert latch.observe(_low_state(tick=10))["state"] == "sampling"
    clock.advance(0.1)
    assert latch.observe(_low_state(tick=11))["confirmed"] is False
    clock.advance(0.1)
    assert latch.observe(_low_state(tick=12))["state"] == "confirmed"
    assert latch.require_approved() == _approval_robot()


def test_latch_rejects_exact_approval_mismatch_and_identity_change() -> None:
    mismatch = _approval_robot()
    mismatch["firmware"] = "lowstate-u32:1234:5679"
    latch = ObservedRobotIdentityLatch(mismatch, salt=SALT)

    with pytest.raises(RobotIdentityRejectedError):
        latch.observe(_low_state(tick=1))
    assert latch.snapshot()["rejection_reason"] == "approval_mismatch"

    changing = ObservedRobotIdentityLatch(_approval_robot(), salt=SALT)
    changing.observe(_low_state(tick=1))
    with pytest.raises(RobotIdentityRejectedError):
        changing.observe(_low_state(sn=(SN[0], SN[1] - 1), tick=2))
    assert changing.snapshot()["rejection_reason"] == "identity_changed"


def test_latch_expires_by_monotonic_age_and_requires_new_sample_run() -> None:
    clock = FakeClock()
    latch = ObservedRobotIdentityLatch(
        _approval_robot(), salt=SALT, required_samples=2, max_age_s=0.5, clock=clock
    )
    latch.observe(_low_state(tick=1))
    latch.observe(_low_state(tick=2))
    assert latch.require_approved()

    clock.advance(0.501)
    assert latch.snapshot()["state"] == "stale"
    with pytest.raises(RobotIdentityNotReadyError):
        latch.require_approved()

    assert latch.observe(_low_state(tick=3))["consecutive_samples"] == 1
    with pytest.raises(RobotIdentityNotReadyError):
        latch.require_approved()
    latch.observe(_low_state(tick=4))
    assert latch.require_approved()


def test_latch_rejects_replay_and_malformed_samples_fail_closed() -> None:
    replay = ObservedRobotIdentityLatch(_approval_robot(), salt=SALT)
    replay.observe(_low_state(tick=10))
    with pytest.raises(RobotIdentityRejectedError):
        replay.observe(_low_state(tick=10))
    assert replay.snapshot()["rejection_reason"] == "replayed_sample"

    malformed = ObservedRobotIdentityLatch(_approval_robot(), salt=SALT)
    with pytest.raises(RobotIdentityRejectedError):
        malformed.observe(SimpleNamespace(sn=SN, version=VERSION))
    assert malformed.snapshot()["rejection_reason"] == "malformed_sample"


def test_stop_bypasses_latch_but_non_stop_fails_closed() -> None:
    latch = ObservedRobotIdentityLatch(_approval_robot(), salt=SALT)

    assert latch.require_for_command(is_stop=True) is None
    with pytest.raises(RobotIdentityNotReadyError):
        latch.require_for_command(is_stop=False)


def test_snapshots_repr_and_errors_never_disclose_serial_salt_or_pseudonym() -> None:
    approval = _approval_robot()
    latch = ObservedRobotIdentityLatch(approval, salt=SALT)
    latch.observe(_low_state(tick=1))

    rendered = "\n".join(
        (
            json.dumps(latch.snapshot(), sort_keys=True),
            repr(latch),
        )
    )
    assert str(SN[0]) not in rendered
    assert str(SN[1]) not in rendered
    assert SALT.decode("ascii") not in rendered
    assert approval["identity"] not in rendered

    with pytest.raises(RobotIdentityRejectedError) as raised:
        latch.observe(_low_state(sn=(SN[0], SN[1] - 1), tick=2))
    assert str(SN[0]) not in str(raised.value)
    assert str(SN[1] - 1) not in str(raised.value)
    assert approval["identity"] not in str(raised.value)


def test_validated_approval_shape_is_compared_exactly_without_scheme() -> None:
    approval = _approval_robot()
    approval.pop("identity_scheme")
    latch = ObservedRobotIdentityLatch(approval, salt=SALT, required_samples=2)

    latch.observe(_low_state(tick=(1 << 32) - 1))
    assert latch.observe(_low_state(tick=0))["confirmed"] is True
    assert latch.require_approved() == approval


def test_confirmed_latch_supports_concurrent_sanitized_reads() -> None:
    latch = ObservedRobotIdentityLatch(_approval_robot(), salt=SALT, required_samples=2)
    latch.observe(_low_state(tick=1))
    latch.observe(_low_state(tick=2))

    with ThreadPoolExecutor(max_workers=8) as executor:
        snapshots = list(executor.map(lambda _index: latch.snapshot(), range(64)))

    assert all(snapshot["state"] == "confirmed" for snapshot in snapshots)
    assert all(snapshot["confirmed"] is True for snapshot in snapshots)

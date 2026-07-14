from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
import math
import re
import struct
import threading
import time
from typing import Callable, Mapping, Sequence


LOWSTATE_IDENTITY_VERSION = "lowstate-u32"
LOWSTATE_IDENTITY_SCHEME = "sha256-salted-v1"
LOWSTATE_IDENTITY_HASH_DOMAIN = b"tfg.go2.robot-identity.lowstate-u32.v1\0"
ROBOT_IDENTITY_SNAPSHOT_SCHEMA = "tfg.go2.observed-robot-identity.v1"

_UINT32_MAX = (1 << 32) - 1
_UINT32_HALF_RANGE = 1 << 31
_PSEUDONYM_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
_VERSION_PATTERN = re.compile(r"^lowstate-u32:([0-9]+):([0-9]+)$")
_RAW_APPROVAL_FIELDS = frozenset(
    {"model", "identity", "identity_scheme", "identity_version", "firmware"}
)
_VALIDATED_APPROVAL_FIELDS = frozenset(
    {"model", "identity", "identity_version", "firmware"}
)


class RobotIdentityError(ValueError):
    """A robot identity input is malformed without disclosing its contents."""


class RobotIdentityRejectedError(RuntimeError):
    """The observed identity stream failed closed."""


class RobotIdentityNotReadyError(RuntimeError):
    """The observed identity has not met the movement gate."""


@dataclass(frozen=True)
class ObservedRobotIdentity:
    model: str
    identity: str
    firmware: str
    identity_scheme: str = LOWSTATE_IDENTITY_SCHEME
    identity_version: str = LOWSTATE_IDENTITY_VERSION

    def approval_robot(self, *, include_scheme: bool) -> dict[str, str]:
        robot = {
            "model": self.model,
            "identity": self.identity,
            "identity_version": self.identity_version,
            "firmware": self.firmware,
        }
        if include_scheme:
            robot["identity_scheme"] = self.identity_scheme
        return robot


def _u32_pair(values: object, *, field_name: str) -> tuple[int, int]:
    if isinstance(values, (str, bytes, bytearray)) or not isinstance(values, Sequence):
        raise RobotIdentityError(f"LowState {field_name} must be a two-item u32 array.")
    if len(values) != 2:
        raise RobotIdentityError(f"LowState {field_name} must be a two-item u32 array.")

    normalized: list[int] = []
    for value in values:
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or not 0 <= value <= _UINT32_MAX
        ):
            raise RobotIdentityError(
                f"LowState {field_name} must be a two-item u32 array."
            )
        normalized.append(value)
    return normalized[0], normalized[1]


def _private_salt(value: object) -> bytes:
    if not isinstance(value, bytes) or not 16 <= len(value) <= 1024:
        raise RobotIdentityError("Private identity salt must contain 16..1024 bytes.")
    return value


def pseudonymize_lowstate_serial(sn: object, *, salt: bytes) -> str:
    """Return a domain-separated pseudonym without rendering the LowState serial."""

    serial = _u32_pair(sn, field_name="sn")
    private_salt = _private_salt(salt)
    digest = hashlib.sha256()
    digest.update(LOWSTATE_IDENTITY_HASH_DOMAIN)
    digest.update(struct.pack(">I", len(private_salt)))
    digest.update(private_salt)
    digest.update(struct.pack(">II", *serial))
    return f"sha256:{digest.hexdigest()}"


def canonicalize_lowstate_version(version: object) -> str:
    major, minor = _u32_pair(version, field_name="version")
    return f"{LOWSTATE_IDENTITY_VERSION}:{major}:{minor}"


def canonicalize_lowstate_identity(
    low_state: object,
    *,
    salt: bytes,
) -> ObservedRobotIdentity:
    """Canonicalize only the identity fields of a LowState-like object."""

    try:
        sn = low_state.sn
        version = low_state.version
    except Exception as exc:
        raise RobotIdentityError(
            "LowState identity fields are missing or malformed."
        ) from exc
    return ObservedRobotIdentity(
        model="Go2",
        identity=pseudonymize_lowstate_serial(sn, salt=salt),
        firmware=canonicalize_lowstate_version(version),
    )


def _canonical_robot_bytes(robot: Mapping[str, object]) -> bytes:
    return json.dumps(
        dict(robot),
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("ascii")


def _validated_approval_robot(
    value: Mapping[str, object],
) -> tuple[dict[str, str], bool]:
    if not isinstance(value, Mapping):
        raise RobotIdentityError("Approval robot must be an exact identity object.")
    fields = frozenset(value)
    if fields not in {_RAW_APPROVAL_FIELDS, _VALIDATED_APPROVAL_FIELDS}:
        raise RobotIdentityError("Approval robot must be an exact identity object.")

    model = value.get("model")
    identity = value.get("identity")
    firmware = value.get("firmware")
    include_scheme = fields == _RAW_APPROVAL_FIELDS
    if (
        model != "Go2"
        or not isinstance(identity, str)
        or _PSEUDONYM_PATTERN.fullmatch(identity) is None
        or not isinstance(firmware, str)
    ):
        raise RobotIdentityError("Approval robot must be an exact identity object.")
    version_match = _VERSION_PATTERN.fullmatch(firmware)
    version_components = version_match.groups() if version_match is not None else ()
    if version_match is None or any(
        len(component) > 10 or int(component) > _UINT32_MAX
        for component in version_components
    ):
        raise RobotIdentityError("Approval robot firmware must use lowstate-u32.")
    if include_scheme and value.get("identity_scheme") != LOWSTATE_IDENTITY_SCHEME:
        raise RobotIdentityError("Approval robot must be an exact identity object.")
    if value.get("identity_version") != LOWSTATE_IDENTITY_VERSION:
        raise RobotIdentityError("Approval robot must be an exact identity object.")

    robot = {field: str(value[field]) for field in fields}
    return robot, include_scheme


def _u32_marker(value: object) -> int:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 0 <= value <= _UINT32_MAX
    ):
        raise RobotIdentityError("LowState sample marker must be u32.")
    return value


def _is_newer_u32(value: int, previous: int) -> bool:
    delta = (value - previous) & _UINT32_MAX
    return 0 < delta < _UINT32_HALF_RANGE


class ObservedRobotIdentityLatch:
    """Fail-closed, ROS-free identity gate for non-stop physical commands."""

    def __init__(
        self,
        approval_robot: Mapping[str, object],
        *,
        salt: bytes,
        required_samples: int = 3,
        max_age_s: float = 1.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if (
            not isinstance(required_samples, int)
            or isinstance(required_samples, bool)
            or not 2 <= required_samples <= 100
        ):
            raise ValueError("required_samples must be an integer in 2..100.")
        if not math.isfinite(max_age_s) or max_age_s <= 0.0:
            raise ValueError("max_age_s must be finite and positive.")

        expected_robot, include_scheme = _validated_approval_robot(approval_robot)
        self._approval_robot = expected_robot
        self._approval_bytes = _canonical_robot_bytes(expected_robot)
        self._include_scheme = include_scheme
        self._salt = _private_salt(salt)
        self.required_samples = required_samples
        self.max_age_s = float(max_age_s)
        self._clock = clock or time.monotonic
        self._lock = threading.RLock()
        self._candidate_bytes: bytes | None = None
        self._last_marker: int | None = None
        self._last_received_at: float | None = None
        self._consecutive_samples = 0
        self._approval_match: bool | None = None
        self._rejection_reason: str | None = None

    def __repr__(self) -> str:
        snapshot = self.snapshot()
        return (
            f"{type(self).__name__}(state={snapshot['state']!r}, "
            f"confirmed={snapshot['confirmed']!r}, "
            f"required_samples={self.required_samples!r})"
        )

    def _now(self) -> float:
        now = float(self._clock())
        if not math.isfinite(now):
            raise RobotIdentityError("Monotonic identity clock is invalid.")
        return now

    def _reject(self, reason: str) -> None:
        if self._rejection_reason is None:
            self._rejection_reason = reason
        self._consecutive_samples = 0

    def observe(
        self,
        low_state: object,
        *,
        sample_marker: int | None = None,
    ) -> dict[str, object]:
        """Observe one LowState sample; its marker defaults to ``low_state.tick``."""

        try:
            identity = canonicalize_lowstate_identity(low_state, salt=self._salt)
            marker_value = low_state.tick if sample_marker is None else sample_marker
            marker = _u32_marker(marker_value)
            observed_robot = identity.approval_robot(
                include_scheme=self._include_scheme
            )
            observed_bytes = _canonical_robot_bytes(observed_robot)
        except Exception as exc:
            with self._lock:
                self._reject("malformed_sample")
            raise RobotIdentityRejectedError(
                "Robot identity sample was rejected."
            ) from exc

        with self._lock:
            if self._rejection_reason is not None:
                raise RobotIdentityRejectedError("Robot identity latch is rejected.")
            try:
                now = self._now()
            except RobotIdentityError as exc:
                self._reject("monotonic_clock_invalid")
                raise RobotIdentityRejectedError(
                    "Robot identity sample was rejected."
                ) from exc
            if self._last_received_at is not None and now < self._last_received_at:
                self._reject("monotonic_clock_regressed")
                raise RobotIdentityRejectedError("Robot identity sample was rejected.")
            if self._last_marker is not None and not _is_newer_u32(
                marker, self._last_marker
            ):
                self._reject("replayed_sample")
                raise RobotIdentityRejectedError("Robot identity sample was rejected.")
            if self._candidate_bytes is not None and not hmac.compare_digest(
                observed_bytes, self._candidate_bytes
            ):
                self._reject("identity_changed")
                raise RobotIdentityRejectedError("Robot identity sample was rejected.")

            approval_match = hmac.compare_digest(observed_bytes, self._approval_bytes)
            if not approval_match:
                self._approval_match = False
                self._reject("approval_mismatch")
                raise RobotIdentityRejectedError("Robot identity sample was rejected.")

            expired_gap = (
                self._last_received_at is not None
                and now - self._last_received_at > self.max_age_s
            )
            self._candidate_bytes = observed_bytes
            self._last_marker = marker
            self._last_received_at = now
            self._approval_match = True
            self._consecutive_samples = (
                1 if expired_gap else self._consecutive_samples + 1
            )
            return self._snapshot_locked(now)

    def _snapshot_locked(self, now: float) -> dict[str, object]:
        if self._last_received_at is None:
            age_s = None
            fresh = False
        else:
            elapsed = now - self._last_received_at
            age_s = elapsed if elapsed >= 0.0 else None
            fresh = age_s is not None and age_s <= self.max_age_s

        confirmed = bool(
            self._rejection_reason is None
            and self._approval_match is True
            and self._consecutive_samples >= self.required_samples
            and fresh
        )
        if self._rejection_reason is not None:
            state = "rejected"
        elif self._last_received_at is None:
            state = "unseen"
        elif not fresh:
            state = "stale"
        elif confirmed:
            state = "confirmed"
        else:
            state = "sampling"
        return {
            "schema": ROBOT_IDENTITY_SNAPSHOT_SCHEMA,
            "identity_version": LOWSTATE_IDENTITY_VERSION,
            "state": state,
            "confirmed": confirmed,
            "fresh": fresh,
            "age_s": round(age_s, 6) if age_s is not None else None,
            "max_age_s": self.max_age_s,
            "consecutive_samples": self._consecutive_samples,
            "required_samples": self.required_samples,
            "approval_match": self._approval_match,
            "rejection_reason": self._rejection_reason,
        }

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            try:
                now = self._now()
            except RobotIdentityError:
                self._reject("monotonic_clock_invalid")
                now = (
                    self._last_received_at
                    if self._last_received_at is not None
                    else 0.0
                )
            if self._last_received_at is not None and now < self._last_received_at:
                self._reject("monotonic_clock_regressed")
            return self._snapshot_locked(now)

    def require_approved(self) -> dict[str, str]:
        with self._lock:
            try:
                now = self._now()
            except RobotIdentityError as exc:
                self._reject("monotonic_clock_invalid")
                raise RobotIdentityRejectedError(
                    "Robot identity latch is rejected."
                ) from exc
            if self._last_received_at is not None and now < self._last_received_at:
                self._reject("monotonic_clock_regressed")
            snapshot = self._snapshot_locked(now)
            if snapshot["state"] == "rejected":
                raise RobotIdentityRejectedError("Robot identity latch is rejected.")
            if snapshot["confirmed"] is not True:
                raise RobotIdentityNotReadyError("Robot identity latch is not ready.")
            return dict(self._approval_robot)

    def require_for_command(self, *, is_stop: bool) -> dict[str, str] | None:
        """Keep Stop independent; only non-stop commands require this latch."""

        if not isinstance(is_stop, bool):
            raise TypeError("is_stop must be bool.")
        if is_stop:
            return None
        return self.require_approved()

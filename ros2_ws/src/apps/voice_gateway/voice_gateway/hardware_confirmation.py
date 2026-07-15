"""Server-side, non-actuating confirmation ledger for hardware commands."""

from __future__ import annotations

import json
import math
import secrets
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
from hmac import compare_digest
from threading import RLock
from typing import Any


class ChallengeStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    CONSUMED = "consumed"
    CANCELED = "canceled"
    EXPIRED = "expired"
    INVALIDATED = "invalidated"
    UNKNOWN = "unknown"
    IDENTITY_MISMATCH = "identity_mismatch"


@dataclass(frozen=True)
class HardwareConfirmationState:
    """Public challenge state. It intentionally excludes tokens and command data."""

    challenge_id: str
    status: ChallengeStatus
    confirmation_count: int
    required_confirmations: int
    remaining_confirmations: int
    expires_in_seconds: float


@dataclass(frozen=True)
class HardwareAuthorization:
    """Result of attempting to consume an approved hardware challenge."""

    state: HardwareConfirmationState
    authorized: bool


class HardwareConfirmationError(ValueError):
    """Invalid caller input or an impossible ledger configuration."""


class LedgerCapacityError(HardwareConfirmationError):
    """The bounded ledger has no terminal entry that can be discarded."""


@dataclass
class _Challenge:
    challenge_id: str
    session_hash: bytes
    operator_hash: bytes
    fingerprint: bytes
    expires_at: float
    confirmations: int = 0
    status: ChallengeStatus = ChallengeStatus.PENDING


_ACTIVE_STATUSES = {ChallengeStatus.PENDING, ChallengeStatus.APPROVED}
_TERMINAL_STATUSES = {
    ChallengeStatus.CONSUMED,
    ChallengeStatus.CANCELED,
    ChallengeStatus.EXPIRED,
    ChallengeStatus.INVALIDATED,
}


def command_fingerprint(
    *,
    command: str,
    parameters: Mapping[str, object] | None,
    hardware_profile: str,
    max_payload_bytes: int = 16_384,
) -> bytes:
    """Return the SHA-256 fingerprint of a canonical hardware command payload."""

    command_text = _require_text(command, "command")
    profile_text = _require_text(hardware_profile, "hardware_profile")
    if not isinstance(max_payload_bytes, int) or max_payload_bytes < 1:
        raise HardwareConfirmationError("max_payload_bytes must be a positive integer.")
    if parameters is not None and not isinstance(parameters, Mapping):
        raise HardwareConfirmationError("parameters must be a mapping or None.")
    payload = {
        "command": command_text,
        "hardware_profile": profile_text,
        "parameters": _canonical_json_value(dict(parameters or {})),
    }
    try:
        encoded = json.dumps(
            payload,
            allow_nan=False,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise HardwareConfirmationError(
            "command payload is not canonical JSON."
        ) from exc
    if len(encoded) > max_payload_bytes:
        raise HardwareConfirmationError("command payload exceeds the configured limit.")
    return sha256(encoded).digest()


class HardwareConfirmationLedger:
    """Bounded, thread-safe, server-side double-confirmation ledger.

    Each challenge is bound to hashes of both session and operator tokens plus a
    canonical command fingerprint. A caller never supplies a confirmation count:
    each successful :meth:`confirm` invocation advances the count by one only.
    """

    def __init__(
        self,
        *,
        ttl_seconds: float = 30.0,
        max_entries: int = 128,
        max_payload_bytes: int = 16_384,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if not isinstance(ttl_seconds, (int, float)) or ttl_seconds <= 0:
            raise HardwareConfirmationError("ttl_seconds must be positive.")
        if not isinstance(max_entries, int) or max_entries < 1:
            raise HardwareConfirmationError("max_entries must be at least one.")
        if not isinstance(max_payload_bytes, int) or max_payload_bytes < 1:
            raise HardwareConfirmationError("max_payload_bytes must be positive.")
        self._ttl_seconds = float(ttl_seconds)
        self._max_entries = max_entries
        self._max_payload_bytes = max_payload_bytes
        self._clock = clock or time.monotonic
        self._entries: OrderedDict[str, _Challenge] = OrderedDict()
        self._active_by_identity: dict[tuple[bytes, bytes], str] = {}
        self._lock = RLock()

    def create_challenge(
        self,
        *,
        session_token: str,
        operator_token: str,
        command: str,
        parameters: Mapping[str, object] | None = None,
        hardware_profile: str,
    ) -> HardwareConfirmationState:
        """Create or return the active challenge for the exact command payload."""

        session_hash, operator_hash = self._identity_hashes(
            session_token, operator_token
        )
        fingerprint = self._fingerprint(command, parameters, hardware_profile)
        now = self._now()
        identity = (session_hash, operator_hash)
        with self._lock:
            existing_id = self._active_by_identity.get(identity)
            if existing_id:
                existing = self._entries.get(existing_id)
                if existing is not None:
                    self._expire_if_needed(existing, now)
                    if existing.status in _ACTIVE_STATUSES:
                        if compare_digest(existing.fingerprint, fingerprint):
                            return self._public_state(existing, now)
                        self._invalidate(existing)
            self._make_room()
            challenge_id = self._new_challenge_id()
            challenge = _Challenge(
                challenge_id=challenge_id,
                session_hash=session_hash,
                operator_hash=operator_hash,
                fingerprint=fingerprint,
                expires_at=now + self._ttl_seconds,
            )
            self._entries[challenge_id] = challenge
            self._active_by_identity[identity] = challenge_id
            return self._public_state(challenge, now)

    def confirm(
        self,
        *,
        challenge_id: str,
        session_token: str,
        operator_token: str,
        command: str,
        parameters: Mapping[str, object] | None = None,
        hardware_profile: str,
    ) -> HardwareConfirmationState:
        """Record exactly one confirmation for the exact, bound command."""

        session_hash, operator_hash = self._identity_hashes(
            session_token, operator_token
        )
        fingerprint = self._fingerprint(command, parameters, hardware_profile)
        now = self._now()
        with self._lock:
            challenge = self._entries.get(_require_challenge_id(challenge_id))
            if challenge is None:
                return self._unknown_state(challenge_id)
            if not self._identity_matches(challenge, session_hash, operator_hash):
                return self._identity_mismatch_state(challenge_id)
            self._expire_if_needed(challenge, now)
            if challenge.status in _ACTIVE_STATUSES and not compare_digest(
                challenge.fingerprint, fingerprint
            ):
                self._invalidate(challenge)
                return self._public_state(challenge, now)
            if challenge.status is ChallengeStatus.PENDING:
                challenge.confirmations += 1
                if challenge.confirmations == 2:
                    challenge.status = ChallengeStatus.APPROVED
            return self._public_state(challenge, now)

    def consume(
        self,
        *,
        challenge_id: str,
        session_token: str,
        operator_token: str,
        command: str,
        parameters: Mapping[str, object] | None = None,
        hardware_profile: str,
    ) -> HardwareAuthorization:
        """Consume an approved challenge exactly once for hardware authorization."""

        session_hash, operator_hash = self._identity_hashes(
            session_token, operator_token
        )
        fingerprint = self._fingerprint(command, parameters, hardware_profile)
        now = self._now()
        with self._lock:
            challenge = self._entries.get(_require_challenge_id(challenge_id))
            if challenge is None:
                return HardwareAuthorization(self._unknown_state(challenge_id), False)
            if not self._identity_matches(challenge, session_hash, operator_hash):
                return HardwareAuthorization(
                    self._identity_mismatch_state(challenge_id), False
                )
            self._expire_if_needed(challenge, now)
            if challenge.status in _ACTIVE_STATUSES and not compare_digest(
                challenge.fingerprint, fingerprint
            ):
                self._invalidate(challenge)
                return HardwareAuthorization(self._public_state(challenge, now), False)
            if challenge.status is ChallengeStatus.APPROVED:
                challenge.status = ChallengeStatus.CONSUMED
                self._clear_active_identity(challenge)
                return HardwareAuthorization(self._public_state(challenge, now), True)
            return HardwareAuthorization(self._public_state(challenge, now), False)

    def cancel(
        self,
        *,
        challenge_id: str,
        session_token: str,
        operator_token: str,
    ) -> HardwareConfirmationState:
        """Cancel a challenge owned by the supplied session and operator."""

        session_hash, operator_hash = self._identity_hashes(
            session_token, operator_token
        )
        now = self._now()
        with self._lock:
            challenge = self._entries.get(_require_challenge_id(challenge_id))
            if challenge is None:
                return self._unknown_state(challenge_id)
            if not self._identity_matches(challenge, session_hash, operator_hash):
                return self._identity_mismatch_state(challenge_id)
            self._expire_if_needed(challenge, now)
            if challenge.status in _ACTIVE_STATUSES:
                challenge.status = ChallengeStatus.CANCELED
                self._clear_active_identity(challenge)
            return self._public_state(challenge, now)

    def reset(self, *, session_token: str, operator_token: str) -> int:
        """Cancel every active challenge for one session/operator identity."""

        session_hash, operator_hash = self._identity_hashes(
            session_token, operator_token
        )
        now = self._now()
        canceled = 0
        with self._lock:
            for challenge in self._entries.values():
                if not self._identity_matches(challenge, session_hash, operator_hash):
                    continue
                self._expire_if_needed(challenge, now)
                if challenge.status in _ACTIVE_STATUSES:
                    challenge.status = ChallengeStatus.CANCELED
                    self._clear_active_identity(challenge)
                    canceled += 1
        return canceled

    def state(self, challenge_id: str) -> HardwareConfirmationState:
        """Return public state without exposing a token hash or command fingerprint."""

        now = self._now()
        with self._lock:
            challenge = self._entries.get(_require_challenge_id(challenge_id))
            if challenge is None:
                return self._unknown_state(challenge_id)
            self._expire_if_needed(challenge, now)
            return self._public_state(challenge, now)

    def snapshot(self) -> tuple[HardwareConfirmationState, ...]:
        """Return bounded public-only state for diagnostics and tests."""

        now = self._now()
        with self._lock:
            for challenge in self._entries.values():
                self._expire_if_needed(challenge, now)
            return tuple(
                self._public_state(challenge, now)
                for challenge in self._entries.values()
            )

    def _fingerprint(
        self,
        command: str,
        parameters: Mapping[str, object] | None,
        hardware_profile: str,
    ) -> bytes:
        return command_fingerprint(
            command=command,
            parameters=parameters,
            hardware_profile=hardware_profile,
            max_payload_bytes=self._max_payload_bytes,
        )

    def _identity_hashes(
        self, session_token: str, operator_token: str
    ) -> tuple[bytes, bytes]:
        return (
            _token_hash(session_token, "session_token"),
            _token_hash(operator_token, "operator_token"),
        )

    def _expire_if_needed(self, challenge: _Challenge, now: float) -> None:
        if challenge.status in _ACTIVE_STATUSES and now >= challenge.expires_at:
            challenge.status = ChallengeStatus.EXPIRED
            self._clear_active_identity(challenge)

    def _invalidate(self, challenge: _Challenge) -> None:
        challenge.status = ChallengeStatus.INVALIDATED
        self._clear_active_identity(challenge)

    def _clear_active_identity(self, challenge: _Challenge) -> None:
        identity = (challenge.session_hash, challenge.operator_hash)
        if self._active_by_identity.get(identity) == challenge.challenge_id:
            del self._active_by_identity[identity]

    def _make_room(self) -> None:
        while len(self._entries) >= self._max_entries:
            terminal_id = next(
                (
                    challenge_id
                    for challenge_id, challenge in self._entries.items()
                    if challenge.status in _TERMINAL_STATUSES
                ),
                None,
            )
            if terminal_id is None:
                raise LedgerCapacityError(
                    "ledger capacity is occupied by active challenges."
                )
            del self._entries[terminal_id]

    def _new_challenge_id(self) -> str:
        challenge_id = secrets.token_urlsafe(24)
        while challenge_id in self._entries:
            challenge_id = secrets.token_urlsafe(24)
        return challenge_id

    def _public_state(
        self, challenge: _Challenge, now: float
    ) -> HardwareConfirmationState:
        remaining = max(0, 2 - challenge.confirmations)
        expires_in = max(0.0, challenge.expires_at - now)
        return HardwareConfirmationState(
            challenge_id=challenge.challenge_id,
            status=challenge.status,
            confirmation_count=challenge.confirmations,
            required_confirmations=2,
            remaining_confirmations=remaining,
            expires_in_seconds=expires_in,
        )

    @staticmethod
    def _identity_matches(
        challenge: _Challenge, session_hash: bytes, operator_hash: bytes
    ) -> bool:
        return compare_digest(challenge.session_hash, session_hash) and compare_digest(
            challenge.operator_hash, operator_hash
        )

    @staticmethod
    def _unknown_state(challenge_id: str) -> HardwareConfirmationState:
        return HardwareConfirmationState(
            challenge_id=str(challenge_id),
            status=ChallengeStatus.UNKNOWN,
            confirmation_count=0,
            required_confirmations=2,
            remaining_confirmations=2,
            expires_in_seconds=0.0,
        )

    @staticmethod
    def _identity_mismatch_state(challenge_id: str) -> HardwareConfirmationState:
        return HardwareConfirmationState(
            challenge_id=str(challenge_id),
            status=ChallengeStatus.IDENTITY_MISMATCH,
            confirmation_count=0,
            required_confirmations=2,
            remaining_confirmations=2,
            expires_in_seconds=0.0,
        )

    def _now(self) -> float:
        value = float(self._clock())
        if not math.isfinite(value):
            raise HardwareConfirmationError("clock returned a non-finite value.")
        return value


def _require_text(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise HardwareConfirmationError(f"{field_name} must be a string.")
    normalized = value.strip()
    if not normalized:
        raise HardwareConfirmationError(f"{field_name} must not be empty.")
    if len(normalized) > 4_096:
        raise HardwareConfirmationError(f"{field_name} exceeds the configured limit.")
    return normalized


def _token_hash(value: object, field_name: str) -> bytes:
    if not isinstance(value, str) or not value or len(value) > 4_096:
        raise HardwareConfirmationError(f"{field_name} must be a non-empty token.")
    return sha256(value.encode("utf-8")).digest()


def _require_challenge_id(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 256:
        raise HardwareConfirmationError("challenge_id must be a non-empty identifier.")
    return value


def _canonical_json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise HardwareConfirmationError(
                "parameters cannot contain non-finite numbers."
            )
        return value
    if isinstance(value, Mapping):
        normalized: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise HardwareConfirmationError("parameter keys must be strings.")
            normalized[key] = _canonical_json_value(item)
        return normalized
    if isinstance(value, (list, tuple)):
        return [_canonical_json_value(item) for item in value]
    raise HardwareConfirmationError("parameters must contain JSON-compatible values.")

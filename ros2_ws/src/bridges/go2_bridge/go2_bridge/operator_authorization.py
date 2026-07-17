"""Short-lived proof that a human confirmed one exact hardware command."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import math
import secrets
from typing import Callable, Iterable, Mapping

from .authority import (
    AUTHORITY_ALGORITHM,
    MAX_ACCEPTED_KEYS,
    AuthorityConfigurationError,
    AuthorityKey,
    AuthorityVerificationError,
)


OPERATOR_AUTHORIZATION_SCHEMA = "tfg.go2.operator-authorization.v1"
OPERATOR_AUTHORIZATION_PRODUCER_ID = "voice-gateway"
OPERATOR_AUTHORIZATION_DOMAIN = b"tfg.go2.operator-authorization.v1\0"
MAX_AUTHORIZATION_TTL = timedelta(seconds=30)
_EXPECTED_FIELDS = {
    "schema",
    "algorithm",
    "producer_id",
    "key_id",
    "key_version",
    "authorization_id",
    "challenge_id",
    "issued_at",
    "expires_at",
    "confirmation_count",
    "command",
    "signature",
}


def _utc(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise AuthorityVerificationError(f"{field_name} must include a timezone.")
    return value.astimezone(timezone.utc)


def _timestamp(value: datetime) -> str:
    return _utc(value, "authorization timestamp").isoformat().replace("+00:00", "Z")


def _parse_timestamp(value: object, field_name: str) -> datetime:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise AuthorityVerificationError(f"{field_name} is not canonical UTC.")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise AuthorityVerificationError(f"{field_name} is invalid.") from exc
    return _utc(parsed, field_name)


def _token(value: object, field_name: str, *, limit: int = 256) -> str:
    if not isinstance(value, str):
        raise AuthorityVerificationError(f"{field_name} must be a string.")
    text = value.strip()
    if not text or len(text) > limit or any(ord(char) < 33 for char in text):
        raise AuthorityVerificationError(f"{field_name} is missing or invalid.")
    return text


def _json_value(value: object) -> object:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise AuthorityVerificationError(
                "Command parameters contain non-finite data."
            )
        return value
    if isinstance(value, Mapping):
        normalized: dict[str, object] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise AuthorityVerificationError(
                    "Command parameter keys must be strings."
                )
            normalized[key] = _json_value(item)
        return normalized
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    raise AuthorityVerificationError("Command parameters are not canonical JSON.")


def canonical_command(
    *,
    command_id: str,
    action: str,
    target: str,
    parameters: Mapping[str, object] | None,
    target_profile: str,
) -> dict[str, object]:
    """Build the bounded command identity shared by gateway and orchestrator."""

    return {
        "command_id": _token(command_id, "command_id", limit=128),
        "action": _token(action, "action", limit=128),
        "target": _token(target, "target", limit=128),
        "parameters": _json_value(dict(parameters or {})),
        "target_profile": _token(target_profile, "target_profile", limit=128),
    }


def _canonical_message(payload: Mapping[str, object]) -> bytes:
    unsigned = dict(payload)
    unsigned.pop("signature", None)
    try:
        body = json.dumps(
            unsigned,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise AuthorityVerificationError(
            "Operator authorization cannot be canonically authenticated."
        ) from exc
    return OPERATOR_AUTHORIZATION_DOMAIN + body


class OperatorAuthorizationSigner:
    """Issue one short-lived, command-bound proof after server-side confirmation."""

    def __init__(
        self,
        key: AuthorityKey,
        *,
        producer_id: str = OPERATOR_AUTHORIZATION_PRODUCER_ID,
        ttl_seconds: float = 15.0,
        utc_clock: Callable[[], datetime] | None = None,
        token_factory: Callable[[], str] | None = None,
    ) -> None:
        if not math.isfinite(ttl_seconds) or not 0.0 < ttl_seconds <= 30.0:
            raise AuthorityConfigurationError(
                "Operator authorization TTL must be 0..30 s."
            )
        self._key = key
        self._producer_id = _token(producer_id, "producer_id", limit=128)
        self._ttl = timedelta(seconds=float(ttl_seconds))
        self._utc_clock = utc_clock or (lambda: datetime.now(timezone.utc))
        self._token_factory = token_factory or (lambda: secrets.token_hex(16))

    def sign(
        self,
        *,
        challenge_id: str,
        command_id: str,
        action: str,
        target: str,
        parameters: Mapping[str, object] | None,
        target_profile: str,
        confirmation_count: int,
    ) -> dict[str, object]:
        if confirmation_count != 2:
            raise AuthorityVerificationError(
                "Physical operator authorization requires exactly two confirmations."
            )
        now = _utc(self._utc_clock(), "operator authorization clock")
        self._key.require_active(now)
        payload: dict[str, object] = {
            "schema": OPERATOR_AUTHORIZATION_SCHEMA,
            "algorithm": AUTHORITY_ALGORITHM,
            "producer_id": self._producer_id,
            "key_id": self._key.key_id,
            "key_version": self._key.key_version,
            "authorization_id": _token(
                self._token_factory(), "authorization_id", limit=128
            ),
            "challenge_id": _token(challenge_id, "challenge_id", limit=256),
            "issued_at": _timestamp(now),
            "expires_at": _timestamp(now + self._ttl),
            "confirmation_count": confirmation_count,
            "command": canonical_command(
                command_id=command_id,
                action=action,
                target=target,
                parameters=parameters,
                target_profile=target_profile,
            ),
        }
        payload["signature"] = hmac.new(
            self._key.secret,
            _canonical_message(payload),
            hashlib.sha256,
        ).hexdigest()
        return payload


class OperatorAuthorizationVerifier:
    """Verify freshness, signature and optional exact command binding."""

    def __init__(
        self,
        keys: AuthorityKey | Iterable[AuthorityKey],
        *,
        expected_producer_id: str = OPERATOR_AUTHORIZATION_PRODUCER_ID,
        utc_clock: Callable[[], datetime] | None = None,
        future_skew_seconds: float = 1.0,
    ) -> None:
        resolved = (keys,) if isinstance(keys, AuthorityKey) else tuple(keys)
        if not resolved or len(resolved) > MAX_ACCEPTED_KEYS:
            raise AuthorityConfigurationError(
                f"Operator verifier requires 1..{MAX_ACCEPTED_KEYS} authority keys."
            )
        identities = {(key.key_id, key.key_version) for key in resolved}
        if len(identities) != len(resolved):
            raise AuthorityConfigurationError(
                "Operator authorization keys are duplicated."
            )
        if (
            not math.isfinite(future_skew_seconds)
            or not 0.0 <= future_skew_seconds <= 5.0
        ):
            raise AuthorityConfigurationError("Operator future skew must be 0..5 s.")
        self._keys = {(key.key_id, key.key_version): key for key in resolved}
        self._producer_id = _token(
            expected_producer_id, "expected_producer_id", limit=128
        )
        self._utc_clock = utc_clock or (lambda: datetime.now(timezone.utc))
        self._future_skew = timedelta(seconds=float(future_skew_seconds))

    def verify(
        self,
        authorization: Mapping[str, object],
        *,
        command_id: str | None = None,
        action: str | None = None,
        target: str | None = None,
        parameters: Mapping[str, object] | None = None,
        target_profile: str | None = None,
    ) -> dict[str, object]:
        if set(authorization) != _EXPECTED_FIELDS:
            raise AuthorityVerificationError(
                "Operator authorization fields are invalid."
            )
        if authorization.get("schema") != OPERATOR_AUTHORIZATION_SCHEMA:
            raise AuthorityVerificationError(
                "Operator authorization schema is invalid."
            )
        if authorization.get("algorithm") != AUTHORITY_ALGORITHM:
            raise AuthorityVerificationError(
                "Operator authorization algorithm is invalid."
            )
        producer = _token(authorization.get("producer_id"), "producer_id", limit=128)
        if producer != self._producer_id:
            raise AuthorityVerificationError(
                "Operator authorization producer is not accepted."
            )
        key_identity = (
            _token(authorization.get("key_id"), "key_id", limit=128),
            _token(authorization.get("key_version"), "key_version", limit=128),
        )
        key = self._keys.get(key_identity)
        if key is None:
            raise AuthorityVerificationError(
                "Operator authorization key is not accepted."
            )
        now = _utc(self._utc_clock(), "operator verification clock")
        key.require_active(now)
        issued_at = _parse_timestamp(authorization.get("issued_at"), "issued_at")
        expires_at = _parse_timestamp(authorization.get("expires_at"), "expires_at")
        if expires_at <= issued_at or expires_at - issued_at > MAX_AUTHORIZATION_TTL:
            raise AuthorityVerificationError(
                "Operator authorization lifetime is invalid."
            )
        if issued_at > now + self._future_skew:
            raise AuthorityVerificationError(
                "Operator authorization is from the future."
            )
        if now >= expires_at:
            raise AuthorityVerificationError("Operator authorization has expired.")
        if authorization.get("confirmation_count") != 2:
            raise AuthorityVerificationError(
                "Operator authorization lacks two confirmations."
            )
        signature = authorization.get("signature")
        if not isinstance(signature, str) or len(signature) != 64:
            raise AuthorityVerificationError(
                "Operator authorization signature is invalid."
            )
        expected = hmac.new(
            key.secret,
            _canonical_message(authorization),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise AuthorityVerificationError(
                "Operator authorization signature is invalid."
            )

        embedded = authorization.get("command")
        if not isinstance(embedded, dict):
            raise AuthorityVerificationError(
                "Operator authorization command is invalid."
            )
        # Canonicalize even when the caller only requests structural verification.
        canonical_embedded = canonical_command(
            command_id=str(embedded.get("command_id") or ""),
            action=str(embedded.get("action") or ""),
            target=str(embedded.get("target") or ""),
            parameters=(
                embedded.get("parameters")
                if isinstance(embedded.get("parameters"), Mapping)
                else None
            ),
            target_profile=str(embedded.get("target_profile") or ""),
        )
        if canonical_embedded != embedded:
            raise AuthorityVerificationError("Operator command is not canonical.")
        if command_id is not None:
            expected_command = canonical_command(
                command_id=command_id,
                action=str(action or ""),
                target=str(target or ""),
                parameters=parameters,
                target_profile=str(target_profile or ""),
            )
            if canonical_embedded != expected_command:
                raise AuthorityVerificationError(
                    "Operator authorization does not match the current command."
                )
        return {
            "producer_id": producer,
            "key_id": key.key_id,
            "key_version": key.key_version,
            "authorization_id": _token(
                authorization.get("authorization_id"), "authorization_id", limit=128
            ),
            "challenge_id": _token(
                authorization.get("challenge_id"), "challenge_id", limit=256
            ),
            "expires_at": expires_at,
            "command": canonical_embedded,
        }

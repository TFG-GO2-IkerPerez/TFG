"""Cryptographic authority and command-set approval for physical Go2 commands."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
from typing import Callable, Iterable, Mapping

from .robot_identity import LOWSTATE_IDENTITY_VERSION


AUTHORITY_SCHEMA = "tfg.go2.command-authority.v1"
AUTHORITY_ALGORITHM = "HMAC-SHA256"
LIVE_SAFETY_AUTHORITY_SCHEMA = "tfg.go2.live-safety-authority.v1"
TELEMETRY_AUTHORITY_SCHEMA = "tfg.go2.telemetry-authority.v1"
TELEMETRY_STATUS_SCHEMA = "tfg.go2.telemetry-status.v1"
TELEMETRY_AUTHORITY_PRODUCER_ID = "go2-telemetry-adapter"
PHYSICAL_COMPLETION_AUTHORITY_SCHEMA = "tfg.go2.physical-completion-authority.v1"
PHYSICAL_COMPLETION_STATUS_SCHEMA = "tfg.go2.command_bridge.status.v1"
PHYSICAL_COMPLETION_AUTHORITY_PRODUCER_ID = "go2-command-bridge"
COMMAND_SET_APPROVAL_SCHEMA = "tfg.go2.command-set-approval.v2"
COMMAND_SET_CONSUMER_CONTRACT = "tfg.go2.command-set-approval-consumer.v2"
AUTHORITY_KEY_ENV = "TFG_GO2_AUTHORITY_KEY"
AUTHORITY_KEY_FILE_ENV = "TFG_GO2_AUTHORITY_KEY_FILE"
AUTHORITY_KEY_ID_ENV = "TFG_GO2_AUTHORITY_KEY_ID"
AUTHORITY_KEY_VERSION_ENV = "TFG_GO2_AUTHORITY_KEY_VERSION"
AUTHORITY_KEYRING_FILE_ENV = "TFG_GO2_AUTHORITY_KEYRING_FILE"
AUTHORITY_PRODUCER_ID_ENV = "TFG_GO2_AUTHORITY_PRODUCER_ID"
AUTHORITY_KEYRING_SCHEMA = "tfg.go2.authority-keyring.v1"
MIN_KEY_BYTES = 32
MAX_ACCEPTED_KEYS = 8
MAX_PRIVATE_FILE_BYTES = 64 * 1024
MAX_EVIDENCE_FILE_BYTES = 10 * 1024 * 1024
MAX_APPROVAL_VALIDITY = timedelta(hours=8)
MAX_EVIDENCE_AGE = timedelta(hours=24)
APPROVAL_FUTURE_SKEW = timedelta(seconds=5)
CLOSED_APPROVAL_PROFILES = frozenset({"micro_lab", "mapped_lab", "full_lab"})
MIN_IDENTITY_REQUIRED_SAMPLES = 2
MAX_IDENTITY_REQUIRED_SAMPLES = 100
DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[5]
_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_HEX_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_IDENTITY_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
_FIRMWARE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:+/-]{0,127}$")
_CANONICAL_UTC_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_PHYSICAL_COMPLETION_AUTHORITY_DOMAIN = b"TFG_GO2_PHYSICAL_COMPLETION_AUTHORITY_V1\0"
_PHYSICAL_COMPLETION_UNSIGNED_FIELDS = {
    "schema",
    "command_id",
    "generated_at_ns",
    "state",
    "api_name",
    "is_stop",
    "evidence",
}
_PHYSICAL_COMPLETION_STATUS_FIELDS = {
    *_PHYSICAL_COMPLETION_UNSIGNED_FIELDS,
    "authority",
}
_PHYSICAL_COMPLETION_AUTHORITY_FIELDS = {
    "schema",
    "algorithm",
    "producer_id",
    "key_id",
    "key_version",
    "nonce",
    "command_id",
    "generated_at_ns",
    "sequence",
    "signature",
}
_PHYSICAL_COMPLETION_TERMINAL_STATES = frozenset(
    {
        "completed",
        "execution_error",
        "canceled_by_stop",
        "canceled_by_shutdown",
        "interrupted_by_stop",
        "priority_stop_dispatched",
        "priority_stop_failed",
        "stop_executed",
        "stop_failed",
    }
)
_APPROVAL_FIELDS = {
    "schema",
    "approval_id",
    "approved",
    "approved_at",
    "expires_at",
    "approved_by",
    "command_set",
    "allowlist_sha256",
    "api_ids",
    "profiles",
    "robot",
    "identity_observation",
    "checks",
    "evidence",
    "validity",
    "safety",
    "consumer_contract",
}


class AuthorityConfigurationError(ValueError):
    """Authority material is absent or unsafe to consume."""


class AuthorityVerificationError(ValueError):
    """An envelope does not prove authority for its current contents."""


class CommandSetApprovalError(ValueError):
    """The physical command set has no matching, current approval."""


@dataclass(frozen=True)
class AuthorityKey:
    key_id: str
    key_version: str
    secret: bytes = field(repr=False)
    not_before: datetime | None = None
    expires_at: datetime | None = None
    revoked: bool = False

    def __post_init__(self) -> None:
        _require_token(self.key_id, "key_id")
        _require_token(self.key_version, "key_version")
        if not isinstance(self.secret, bytes) or len(self.secret) < MIN_KEY_BYTES:
            raise AuthorityConfigurationError(
                f"Authority key must contain at least {MIN_KEY_BYTES} bytes."
            )
        if not isinstance(self.revoked, bool):
            raise AuthorityConfigurationError("Authority key revoked must be boolean.")
        not_before = _normalize_key_time(self.not_before, "not_before")
        expires_at = _normalize_key_time(self.expires_at, "expires_at")
        if (
            not_before is not None
            and expires_at is not None
            and not_before >= expires_at
        ):
            raise AuthorityConfigurationError(
                "Authority key validity window must be strictly increasing."
            )
        object.__setattr__(self, "not_before", not_before)
        object.__setattr__(self, "expires_at", expires_at)

    def require_active(self, now: datetime | None = None) -> None:
        current = _aware_utc(now or datetime.now(timezone.utc), "key clock")
        if self.revoked:
            raise AuthorityVerificationError("Authority key has been revoked.")
        if self.not_before is not None and current < self.not_before:
            raise AuthorityVerificationError("Authority key is not active yet.")
        if self.expires_at is not None and current >= self.expires_at:
            raise AuthorityVerificationError("Authority key has expired.")


def _aware_utc(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must include a timezone.")
    return value.astimezone(timezone.utc)


def _normalize_key_time(value: datetime | None, field_name: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, datetime):
        raise AuthorityConfigurationError(
            f"Authority key {field_name} must be a datetime or null."
        )
    try:
        return _aware_utc(value, f"Authority key {field_name}")
    except ValueError as exc:
        raise AuthorityConfigurationError(str(exc)) from exc


def _require_token(value: object, field_name: str) -> str:
    text = str(value or "").strip()
    if not _TOKEN_PATTERN.fullmatch(text):
        raise ValueError(f"{field_name} is missing or contains invalid characters.")
    return text


def _parse_utc(value: object, field_name: str) -> datetime:
    if not isinstance(value, str) or not _CANONICAL_UTC_PATTERN.fullmatch(value):
        raise CommandSetApprovalError(
            f"{field_name} must be canonical UTC (YYYY-MM-DDTHH:MM:SSZ)."
        )
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise CommandSetApprovalError(f"{field_name} is missing or invalid.") from exc
    return parsed.astimezone(timezone.utc)


def _parse_keyring_utc(value: object, field_name: str) -> datetime:
    if not isinstance(value, str) or not _CANONICAL_UTC_PATTERN.fullmatch(value):
        raise AuthorityConfigurationError(
            f"Authority key {field_name} must be canonical UTC."
        )
    try:
        return datetime.fromisoformat(value[:-1] + "+00:00").astimezone(timezone.utc)
    except ValueError as exc:
        raise AuthorityConfigurationError(
            f"Authority key {field_name} is invalid."
        ) from exc


def _parse_authenticated_timestamp(value: object) -> datetime:
    text = str(value or "").strip()
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise AuthorityVerificationError(
            "Authenticated timestamp is missing or invalid."
        ) from exc
    if parsed.tzinfo is None:
        raise AuthorityVerificationError(
            "Authenticated timestamp must include a timezone."
        )
    return parsed.astimezone(timezone.utc)


def _read_private_file(
    path: Path,
    *,
    purpose: str,
    max_bytes: int = MAX_PRIVATE_FILE_BYTES,
) -> bytes:
    resolved = path.expanduser()
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(resolved, flags)
    except OSError as exc:
        raise AuthorityConfigurationError(
            f"{purpose} file is not safely readable: {resolved}"
        ) from exc
    try:
        details = os.fstat(descriptor)
        mode = stat.S_IMODE(details.st_mode)
        if not stat.S_ISREG(details.st_mode):
            raise AuthorityConfigurationError(f"{purpose} path must be a regular file.")
        if details.st_uid not in {0, os.geteuid()}:
            raise AuthorityConfigurationError(
                f"{purpose} file must be owned by root or the current user."
            )
        if mode & 0o077 or mode & 0o111 or not mode & stat.S_IRUSR:
            raise AuthorityConfigurationError(
                f"{purpose} file permissions must be owner-readable and private "
                "(0400 or 0600)."
            )
        if details.st_size > max_bytes:
            raise AuthorityConfigurationError(f"{purpose} file is unexpectedly large.")
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            payload = handle.read(max_bytes + 1)
        if len(payload) > max_bytes:
            raise AuthorityConfigurationError(f"{purpose} file is unexpectedly large.")
        return payload
    finally:
        os.close(descriptor)


def load_authority_key_from_env(
    environment: Mapping[str, str] | None = None,
    *,
    required: bool = False,
) -> AuthorityKey | None:
    """Load one explicit HMAC key without ever formatting its value in errors."""

    env = os.environ if environment is None else environment
    inline_present = bool(env.get(AUTHORITY_KEY_ENV, ""))
    file_value = env.get(AUTHORITY_KEY_FILE_ENV, "").strip()
    key_id = env.get(AUTHORITY_KEY_ID_ENV, "").strip()
    key_version = env.get(AUTHORITY_KEY_VERSION_ENV, "").strip()
    if inline_present and file_value:
        raise AuthorityConfigurationError(
            f"Set only one of {AUTHORITY_KEY_ENV} or {AUTHORITY_KEY_FILE_ENV}."
        )
    if not inline_present and not file_value:
        if key_id or key_version:
            raise AuthorityConfigurationError(
                "Authority key identity is configured without key material."
            )
        if required:
            raise AuthorityConfigurationError(
                f"Set {AUTHORITY_KEY_FILE_ENV} or {AUTHORITY_KEY_ENV} for physical Move."
            )
        return None

    if not key_id or not key_version:
        raise AuthorityConfigurationError(
            f"{AUTHORITY_KEY_ID_ENV} and {AUTHORITY_KEY_VERSION_ENV} are required."
        )
    if file_value:
        secret = _read_private_file(Path(file_value), purpose="Authority key")
        if secret.endswith(b"\r\n"):
            secret = secret[:-2]
        elif secret.endswith(b"\n"):
            secret = secret[:-1]
    else:
        secret = env[AUTHORITY_KEY_ENV].encode("utf-8")
    return AuthorityKey(key_id=key_id, key_version=key_version, secret=secret)


def load_authority_producer_id(
    environment: Mapping[str, str] | None = None,
    *,
    required: bool = False,
) -> str | None:
    env = os.environ if environment is None else environment
    value = env.get(AUTHORITY_PRODUCER_ID_ENV, "").strip()
    if not value:
        if required:
            raise AuthorityConfigurationError(
                f"{AUTHORITY_PRODUCER_ID_ENV} is required for physical Move."
            )
        return None
    try:
        return _require_token(value, "producer_id")
    except ValueError as exc:
        raise AuthorityConfigurationError(str(exc)) from exc


def _load_authority_keyring_file(path: Path) -> tuple[AuthorityKey, ...]:
    try:
        raw = _read_private_file(path, purpose="Authority keyring")
        payload = json.loads(raw.decode("utf-8"))
    except AuthorityConfigurationError:
        raise
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise AuthorityConfigurationError(
            "Authority keyring is not valid JSON."
        ) from exc
    if not isinstance(payload, dict) or set(payload) != {"schema", "keys"}:
        raise AuthorityConfigurationError("Authority keyring fields are invalid.")
    if payload.get("schema") != AUTHORITY_KEYRING_SCHEMA:
        raise AuthorityConfigurationError("Authority keyring schema is invalid.")
    items = payload.get("keys")
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ACCEPTED_KEYS:
        raise AuthorityConfigurationError(
            f"Authority keyring must contain 1..{MAX_ACCEPTED_KEYS} keys."
        )

    keys: list[AuthorityKey] = []
    for item in items:
        if not isinstance(item, dict) or set(item) != {
            "key_id",
            "key_version",
            "secret_b64",
            "not_before",
            "expires_at",
            "revoked",
        }:
            raise AuthorityConfigurationError("Authority keyring entry is invalid.")
        encoded = item.get("secret_b64")
        if not isinstance(encoded, str):
            raise AuthorityConfigurationError(
                "Authority keyring secret encoding is invalid."
            )
        try:
            secret = base64.b64decode(encoded, validate=True)
        except ValueError as exc:
            raise AuthorityConfigurationError(
                "Authority keyring secret encoding is invalid."
            ) from exc
        revoked = item.get("revoked")
        if not isinstance(revoked, bool):
            raise AuthorityConfigurationError(
                "Authority keyring revoked field must be boolean."
            )
        keys.append(
            AuthorityKey(
                key_id=str(item.get("key_id") or ""),
                key_version=str(item.get("key_version") or ""),
                secret=secret,
                not_before=_parse_keyring_utc(item.get("not_before"), "not_before"),
                expires_at=_parse_keyring_utc(item.get("expires_at"), "expires_at"),
                revoked=revoked,
            )
        )
    return tuple(keys)


def load_authority_keyring_from_env(
    environment: Mapping[str, str] | None = None,
    *,
    required: bool = False,
) -> tuple[AuthorityKey, ...]:
    """Load active and rotating verification keys from private configuration."""

    env = os.environ if environment is None else environment
    keys: list[AuthorityKey] = []
    active = load_authority_key_from_env(env, required=False)
    if active is not None:
        keys.append(active)
    keyring_value = env.get(AUTHORITY_KEYRING_FILE_ENV, "").strip()
    if keyring_value:
        keys.extend(_load_authority_keyring_file(Path(keyring_value)))
    if not keys:
        if required:
            raise AuthorityConfigurationError(
                "No authority verification keys are configured for physical Move."
            )
        return ()
    if len(keys) > MAX_ACCEPTED_KEYS:
        raise AuthorityConfigurationError(
            f"At most {MAX_ACCEPTED_KEYS} authority keys may be accepted."
        )
    identities = [(key.key_id, key.key_version) for key in keys]
    if len(identities) != len(set(identities)):
        raise AuthorityConfigurationError(
            "Authority key identities must be unique across active key and keyring."
        )
    return tuple(keys)


def _canonical_message(
    envelope: Mapping[str, object], authority_metadata: Mapping[str, object]
) -> bytes:
    unsigned_envelope = dict(envelope)
    unsigned_envelope.pop("authority", None)
    payload = {
        "authority": dict(authority_metadata),
        "envelope": unsigned_envelope,
    }
    try:
        return json.dumps(
            payload,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise AuthorityVerificationError(
            "Envelope contains values that cannot be canonically authenticated."
        ) from exc


class EnvelopeAuthoritySigner:
    def __init__(
        self,
        key: AuthorityKey,
        *,
        producer_id: str,
        nonce_factory: Callable[[], str] | None = None,
        utc_clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._key = key
        self._producer_id = _require_token(producer_id, "producer_id")
        self._nonce_factory = nonce_factory or (lambda: secrets.token_hex(16))
        self._utc_clock = utc_clock or (lambda: datetime.now(timezone.utc))

    def sign(self, envelope: Mapping[str, object]) -> dict[str, object]:
        if "authority" in envelope:
            raise AuthorityVerificationError("Envelope is already signed.")
        self._key.require_active(self._utc_clock())
        _require_token(envelope.get("command_id"), "command_id")
        _parse_authenticated_timestamp(envelope.get("timestamp"))
        nonce = _require_token(self._nonce_factory(), "nonce")
        metadata = {
            "schema": AUTHORITY_SCHEMA,
            "algorithm": AUTHORITY_ALGORITHM,
            "producer_id": self._producer_id,
            "key_id": self._key.key_id,
            "key_version": self._key.key_version,
            "nonce": nonce,
        }
        signature = hmac.new(
            self._key.secret,
            _canonical_message(envelope, metadata),
            hashlib.sha256,
        ).hexdigest()
        signed = dict(envelope)
        signed["authority"] = {**metadata, "signature": signature}
        return signed


class EnvelopeAuthorityVerifier:
    def __init__(
        self,
        keys: AuthorityKey | Iterable[AuthorityKey],
        *,
        expected_producer_id: str,
        utc_clock: Callable[[], datetime] | None = None,
    ) -> None:
        resolved = (keys,) if isinstance(keys, AuthorityKey) else tuple(keys)
        if not resolved or len(resolved) > MAX_ACCEPTED_KEYS:
            raise AuthorityConfigurationError(
                f"Verifier requires 1..{MAX_ACCEPTED_KEYS} authority keys."
            )
        identities = [(key.key_id, key.key_version) for key in resolved]
        if len(identities) != len(set(identities)):
            raise AuthorityConfigurationError(
                "Verifier authority key identities must be unique."
            )
        self._keys = {(key.key_id, key.key_version): key for key in resolved}
        self._expected_producer_id = _require_token(
            expected_producer_id, "expected_producer_id"
        )
        self._utc_clock = utc_clock or (lambda: datetime.now(timezone.utc))

    def verify(self, envelope: Mapping[str, object]) -> dict[str, str]:
        authority = envelope.get("authority")
        if not isinstance(authority, dict):
            raise AuthorityVerificationError("Unsigned SDK2 command envelope.")
        expected_fields = {
            "schema",
            "algorithm",
            "producer_id",
            "key_id",
            "key_version",
            "nonce",
            "signature",
        }
        if set(authority) != expected_fields:
            raise AuthorityVerificationError("Authority metadata fields are invalid.")
        if authority.get("schema") != AUTHORITY_SCHEMA:
            raise AuthorityVerificationError("Authority schema is invalid.")
        if authority.get("algorithm") != AUTHORITY_ALGORITHM:
            raise AuthorityVerificationError("Authority algorithm is invalid.")
        producer_id = _require_token(authority.get("producer_id"), "producer_id")
        if producer_id != self._expected_producer_id:
            raise AuthorityVerificationError(
                "Authority producer identity is not accepted."
            )
        key_id = _require_token(authority.get("key_id"), "key_id")
        key_version = _require_token(authority.get("key_version"), "key_version")
        key = self._keys.get((key_id, key_version))
        if key is None:
            raise AuthorityVerificationError("Authority key identity is not accepted.")
        key.require_active(self._utc_clock())
        nonce = _require_token(authority.get("nonce"), "nonce")
        _require_token(envelope.get("command_id"), "command_id")
        _parse_authenticated_timestamp(envelope.get("timestamp"))
        signature = str(authority.get("signature") or "")
        if not _HEX_SHA256_PATTERN.fullmatch(signature):
            raise AuthorityVerificationError("Authority signature encoding is invalid.")
        metadata = {key: authority[key] for key in expected_fields - {"signature"}}
        expected = hmac.new(
            key.secret,
            _canonical_message(envelope, metadata),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise AuthorityVerificationError("Authority signature is invalid.")
        return {
            "producer_id": producer_id,
            "key_id": key.key_id,
            "key_version": key.key_version,
            "nonce": nonce,
        }


def _canonical_live_safety_message(
    payload: Mapping[str, object], authority_metadata: Mapping[str, object]
) -> bytes:
    unsigned_payload = dict(payload)
    unsigned_payload.pop("authority", None)
    bound = {
        "authority": dict(authority_metadata),
        "safety_state": unsigned_payload,
    }
    try:
        return json.dumps(
            bound,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise AuthorityVerificationError(
            "Live safety payload cannot be canonically authenticated."
        ) from exc


class LiveSafetyAuthoritySigner:
    """Sign one live safety state with the command authority key boundary."""

    def __init__(
        self,
        key: AuthorityKey,
        *,
        producer_id: str,
        nonce_factory: Callable[[], str] | None = None,
        utc_clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._key = key
        self._producer_id = _require_token(producer_id, "producer_id")
        self._nonce_factory = nonce_factory or (lambda: secrets.token_hex(16))
        self._utc_clock = utc_clock or (lambda: datetime.now(timezone.utc))

    def sign(
        self, payload: Mapping[str, object], *, sequence: int
    ) -> dict[str, object]:
        if "authority" in payload:
            raise AuthorityVerificationError("Live safety payload is already signed.")
        if payload.get("schema") != "tfg.go2.live-motion-safety.v1":
            raise AuthorityVerificationError("Live safety payload schema is invalid.")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            raise AuthorityVerificationError(
                "Live safety authority sequence must be a positive integer."
            )
        timestamp = payload.get("updated_at")
        _parse_authenticated_timestamp(timestamp)
        self._key.require_active(self._utc_clock())
        nonce = _require_token(self._nonce_factory(), "nonce")
        metadata = {
            "schema": LIVE_SAFETY_AUTHORITY_SCHEMA,
            "algorithm": AUTHORITY_ALGORITHM,
            "producer_id": self._producer_id,
            "key_id": self._key.key_id,
            "key_version": self._key.key_version,
            "nonce": nonce,
            "timestamp": timestamp,
            "sequence": sequence,
        }
        signature = hmac.new(
            self._key.secret,
            _canonical_live_safety_message(payload, metadata),
            hashlib.sha256,
        ).hexdigest()
        return {**dict(payload), "authority": {**metadata, "signature": signature}}


class LiveSafetyAuthorityVerifier:
    """Verify HMAC identity and immutable replay fields on live safety states."""

    def __init__(
        self,
        keys: AuthorityKey | Iterable[AuthorityKey],
        *,
        expected_producer_id: str,
        utc_clock: Callable[[], datetime] | None = None,
    ) -> None:
        resolved = (keys,) if isinstance(keys, AuthorityKey) else tuple(keys)
        if not resolved or len(resolved) > MAX_ACCEPTED_KEYS:
            raise AuthorityConfigurationError(
                f"Live safety verifier requires 1..{MAX_ACCEPTED_KEYS} authority keys."
            )
        identities = [(key.key_id, key.key_version) for key in resolved]
        if len(identities) != len(set(identities)):
            raise AuthorityConfigurationError(
                "Live safety authority key identities must be unique."
            )
        self._keys = {(key.key_id, key.key_version): key for key in resolved}
        self._expected_producer_id = _require_token(
            expected_producer_id, "expected_producer_id"
        )
        self._utc_clock = utc_clock or (lambda: datetime.now(timezone.utc))

    def verify(self, payload: Mapping[str, object]) -> dict[str, object]:
        authority = payload.get("authority")
        if not isinstance(authority, dict):
            raise AuthorityVerificationError("Unsigned live safety state.")
        expected_fields = {
            "schema",
            "algorithm",
            "producer_id",
            "key_id",
            "key_version",
            "nonce",
            "timestamp",
            "sequence",
            "signature",
        }
        if set(authority) != expected_fields:
            raise AuthorityVerificationError(
                "Live safety authority metadata fields are invalid."
            )
        if authority.get("schema") != LIVE_SAFETY_AUTHORITY_SCHEMA:
            raise AuthorityVerificationError("Live safety authority schema is invalid.")
        if authority.get("algorithm") != AUTHORITY_ALGORITHM:
            raise AuthorityVerificationError(
                "Live safety authority algorithm is invalid."
            )
        producer_id = _require_token(authority.get("producer_id"), "producer_id")
        if producer_id != self._expected_producer_id:
            raise AuthorityVerificationError(
                "Live safety producer identity is not accepted."
            )
        key_id = _require_token(authority.get("key_id"), "key_id")
        key_version = _require_token(authority.get("key_version"), "key_version")
        key = self._keys.get((key_id, key_version))
        if key is None:
            raise AuthorityVerificationError(
                "Live safety authority key identity is not accepted."
            )
        key.require_active(self._utc_clock())
        nonce = _require_token(authority.get("nonce"), "nonce")
        sequence = authority.get("sequence")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            raise AuthorityVerificationError(
                "Live safety authority sequence is invalid."
            )
        timestamp = authority.get("timestamp")
        _parse_authenticated_timestamp(timestamp)
        if timestamp != payload.get("updated_at"):
            raise AuthorityVerificationError(
                "Live safety authority timestamp does not match the payload."
            )
        signature = authority.get("signature")
        if not isinstance(signature, str) or not _HEX_SHA256_PATTERN.fullmatch(
            signature
        ):
            raise AuthorityVerificationError(
                "Live safety authority signature encoding is invalid."
            )
        metadata = {name: authority[name] for name in expected_fields - {"signature"}}
        expected = hmac.new(
            key.secret,
            _canonical_live_safety_message(payload, metadata),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise AuthorityVerificationError(
                "Live safety authority signature is invalid."
            )
        return {
            "producer_id": producer_id,
            "key_id": key_id,
            "key_version": key_version,
            "nonce": nonce,
            "sequence": sequence,
        }


def _canonical_telemetry_message(
    payload: Mapping[str, object], authority_metadata: Mapping[str, object]
) -> bytes:
    unsigned_payload = dict(payload)
    unsigned_payload.pop("authority", None)
    bound = {
        "authority": dict(authority_metadata),
        "telemetry_status": unsigned_payload,
    }
    try:
        return json.dumps(
            bound,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise AuthorityVerificationError(
            "Telemetry status cannot be canonically authenticated."
        ) from exc


class TelemetryAuthoritySigner:
    """Authenticate the read-only adapter status without granting control authority."""

    def __init__(
        self,
        key: AuthorityKey,
        *,
        producer_id: str = TELEMETRY_AUTHORITY_PRODUCER_ID,
        nonce_factory: Callable[[], str] | None = None,
        utc_clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._key = key
        self._producer_id = _require_token(producer_id, "producer_id")
        self._nonce_factory = nonce_factory or (lambda: secrets.token_hex(16))
        self._utc_clock = utc_clock or (lambda: datetime.now(timezone.utc))

    def sign(
        self, payload: Mapping[str, object], *, sequence: int
    ) -> dict[str, object]:
        if "authority" in payload:
            raise AuthorityVerificationError("Telemetry status is already signed.")
        if payload.get("schema") != TELEMETRY_STATUS_SCHEMA:
            raise AuthorityVerificationError("Telemetry status schema is invalid.")
        generated_at_ns = payload.get("generated_at_ns")
        if (
            isinstance(generated_at_ns, bool)
            or not isinstance(generated_at_ns, int)
            or generated_at_ns < 1
        ):
            raise AuthorityVerificationError(
                "Telemetry generated_at_ns must be a positive integer."
            )
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            raise AuthorityVerificationError(
                "Telemetry authority sequence must be a positive integer."
            )
        self._key.require_active(self._utc_clock())
        metadata = {
            "schema": TELEMETRY_AUTHORITY_SCHEMA,
            "algorithm": AUTHORITY_ALGORITHM,
            "producer_id": self._producer_id,
            "key_id": self._key.key_id,
            "key_version": self._key.key_version,
            "nonce": _require_token(self._nonce_factory(), "nonce"),
            "generated_at_ns": generated_at_ns,
            "sequence": sequence,
        }
        signature = hmac.new(
            self._key.secret,
            _canonical_telemetry_message(payload, metadata),
            hashlib.sha256,
        ).hexdigest()
        return {**dict(payload), "authority": {**metadata, "signature": signature}}


class TelemetryAuthorityVerifier:
    """Verify adapter identity, payload integrity and immutable replay fields."""

    def __init__(
        self,
        keys: AuthorityKey | Iterable[AuthorityKey],
        *,
        expected_producer_id: str = TELEMETRY_AUTHORITY_PRODUCER_ID,
        utc_clock: Callable[[], datetime] | None = None,
        max_age_s: float = 5.0,
        max_future_skew_s: float = 0.5,
    ) -> None:
        resolved = (keys,) if isinstance(keys, AuthorityKey) else tuple(keys)
        if not resolved or len(resolved) > MAX_ACCEPTED_KEYS:
            raise AuthorityConfigurationError(
                f"Telemetry verifier requires 1..{MAX_ACCEPTED_KEYS} authority keys."
            )
        identities = [(key.key_id, key.key_version) for key in resolved]
        if len(identities) != len(set(identities)):
            raise AuthorityConfigurationError(
                "Telemetry authority key identities must be unique."
            )
        self._keys = {(key.key_id, key.key_version): key for key in resolved}
        self._expected_producer_id = _require_token(
            expected_producer_id, "expected_producer_id"
        )
        self._utc_clock = utc_clock or (lambda: datetime.now(timezone.utc))
        if not math.isfinite(max_age_s) or not 0.1 <= max_age_s <= 60.0:
            raise AuthorityConfigurationError(
                "Telemetry authority max_age_s must be in 0.1..60 seconds."
            )
        if not math.isfinite(max_future_skew_s) or not 0.0 <= max_future_skew_s <= 5.0:
            raise AuthorityConfigurationError(
                "Telemetry authority max_future_skew_s must be in 0..5 seconds."
            )
        self._max_age_ns = int(max_age_s * 1_000_000_000)
        self._max_future_skew_ns = int(max_future_skew_s * 1_000_000_000)

    def verify(self, payload: Mapping[str, object]) -> dict[str, object]:
        if payload.get("schema") != TELEMETRY_STATUS_SCHEMA:
            raise AuthorityVerificationError("Telemetry status schema is invalid.")
        authority = payload.get("authority")
        if not isinstance(authority, dict):
            raise AuthorityVerificationError("Unsigned telemetry status.")
        expected_fields = {
            "schema",
            "algorithm",
            "producer_id",
            "key_id",
            "key_version",
            "nonce",
            "generated_at_ns",
            "sequence",
            "signature",
        }
        if set(authority) != expected_fields:
            raise AuthorityVerificationError(
                "Telemetry authority metadata fields are invalid."
            )
        if authority.get("schema") != TELEMETRY_AUTHORITY_SCHEMA:
            raise AuthorityVerificationError("Telemetry authority schema is invalid.")
        if authority.get("algorithm") != AUTHORITY_ALGORITHM:
            raise AuthorityVerificationError(
                "Telemetry authority algorithm is invalid."
            )
        producer_id = _require_token(authority.get("producer_id"), "producer_id")
        if producer_id != self._expected_producer_id:
            raise AuthorityVerificationError(
                "Telemetry producer identity is not accepted."
            )
        key_id = _require_token(authority.get("key_id"), "key_id")
        key_version = _require_token(authority.get("key_version"), "key_version")
        key = self._keys.get((key_id, key_version))
        if key is None:
            raise AuthorityVerificationError(
                "Telemetry authority key identity is not accepted."
            )
        key.require_active(self._utc_clock())
        nonce = _require_token(authority.get("nonce"), "nonce")
        generated_at_ns = authority.get("generated_at_ns")
        sequence = authority.get("sequence")
        if generated_at_ns != payload.get("generated_at_ns"):
            raise AuthorityVerificationError(
                "Telemetry authority timestamp does not match the payload."
            )
        if (
            isinstance(generated_at_ns, bool)
            or not isinstance(generated_at_ns, int)
            or generated_at_ns < 1
            or isinstance(sequence, bool)
            or not isinstance(sequence, int)
            or sequence < 1
        ):
            raise AuthorityVerificationError(
                "Telemetry authority replay fields are invalid."
            )
        now = self._utc_clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise AuthorityVerificationError(
                "Telemetry authority verification clock is invalid."
            )
        now_ns = int(now.astimezone(timezone.utc).timestamp() * 1_000_000_000)
        age_ns = now_ns - generated_at_ns
        if age_ns > self._max_age_ns:
            raise AuthorityVerificationError("Telemetry authority timestamp is stale.")
        if age_ns < -self._max_future_skew_ns:
            raise AuthorityVerificationError(
                "Telemetry authority timestamp is in the future."
            )
        signature = authority.get("signature")
        if not isinstance(signature, str) or not _HEX_SHA256_PATTERN.fullmatch(
            signature
        ):
            raise AuthorityVerificationError(
                "Telemetry authority signature encoding is invalid."
            )
        metadata = {name: authority[name] for name in expected_fields - {"signature"}}
        expected = hmac.new(
            key.secret,
            _canonical_telemetry_message(payload, metadata),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise AuthorityVerificationError(
                "Telemetry authority signature is invalid."
            )
        return {
            "producer_id": producer_id,
            "key_id": key_id,
            "key_version": key_version,
            "nonce": nonce,
            "generated_at_ns": generated_at_ns,
            "sequence": sequence,
        }


def _physical_completion_token(value: object, field_name: str) -> str:
    try:
        return _require_token(value, field_name)
    except ValueError as exc:
        raise AuthorityVerificationError(
            f"Physical completion {field_name} is invalid."
        ) from exc


def _physical_completion_positive_int(value: object, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise AuthorityVerificationError(
            f"Physical completion {field_name} must be a positive integer."
        )
    return value


def _validate_physical_completion_status(
    payload: Mapping[str, object], *, signed: bool
) -> tuple[str, int, str]:
    expected_fields = (
        _PHYSICAL_COMPLETION_STATUS_FIELDS
        if signed
        else _PHYSICAL_COMPLETION_UNSIGNED_FIELDS
    )
    if set(payload) != expected_fields:
        raise AuthorityVerificationError(
            "Physical completion status fields are invalid."
        )
    if payload.get("schema") != PHYSICAL_COMPLETION_STATUS_SCHEMA:
        raise AuthorityVerificationError(
            "Physical completion status schema is invalid."
        )
    command_id = _physical_completion_token(payload.get("command_id"), "command_id")
    generated_at_ns = _physical_completion_positive_int(
        payload.get("generated_at_ns"), "generated_at_ns"
    )
    state = _physical_completion_token(payload.get("state"), "state")
    if state not in _PHYSICAL_COMPLETION_TERMINAL_STATES:
        raise AuthorityVerificationError(
            "Physical completion status is not terminal evidence."
        )
    _physical_completion_token(payload.get("api_name"), "api_name")
    if not isinstance(payload.get("is_stop"), bool):
        raise AuthorityVerificationError("Physical completion is_stop must be boolean.")
    evidence = payload.get("evidence")
    if not isinstance(evidence, dict) or not evidence:
        raise AuthorityVerificationError(
            "Physical completion evidence must be a non-empty object."
        )
    if signed and not isinstance(payload.get("authority"), dict):
        raise AuthorityVerificationError("Unsigned physical completion status.")
    return command_id, generated_at_ns, state


def _canonical_physical_completion_message(
    payload: Mapping[str, object], authority_metadata: Mapping[str, object]
) -> bytes:
    unsigned_payload = dict(payload)
    unsigned_payload.pop("authority", None)
    bound = {
        "authority": dict(authority_metadata),
        "terminal_status": unsigned_payload,
    }
    try:
        body = json.dumps(
            bound,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise AuthorityVerificationError(
            "Physical completion status cannot be canonically authenticated."
        ) from exc
    return _PHYSICAL_COMPLETION_AUTHORITY_DOMAIN + body


class PhysicalCompletionAuthoritySigner:
    """Authenticate one terminal command-bridge completion status."""

    def __init__(
        self,
        key: AuthorityKey,
        *,
        producer_id: str = PHYSICAL_COMPLETION_AUTHORITY_PRODUCER_ID,
        nonce_factory: Callable[[], str] | None = None,
        utc_clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._key = key
        self._producer_id = _physical_completion_token(producer_id, "producer_id")
        self._nonce_factory = nonce_factory or (lambda: secrets.token_hex(16))
        self._utc_clock = utc_clock or (lambda: datetime.now(timezone.utc))

    def sign(
        self, payload: Mapping[str, object], *, sequence: int
    ) -> dict[str, object]:
        if not isinstance(payload, Mapping):
            raise AuthorityVerificationError(
                "Physical completion status must be a mapping."
            )
        if "authority" in payload:
            raise AuthorityVerificationError(
                "Physical completion status is already signed."
            )
        command_id, generated_at_ns, _state = _validate_physical_completion_status(
            payload, signed=False
        )
        sequence = _physical_completion_positive_int(sequence, "sequence")
        self._key.require_active(self._utc_clock())
        metadata = {
            "schema": PHYSICAL_COMPLETION_AUTHORITY_SCHEMA,
            "algorithm": AUTHORITY_ALGORITHM,
            "producer_id": self._producer_id,
            "key_id": self._key.key_id,
            "key_version": self._key.key_version,
            "nonce": _physical_completion_token(self._nonce_factory(), "nonce"),
            "command_id": command_id,
            "generated_at_ns": generated_at_ns,
            "sequence": sequence,
        }
        signature = hmac.new(
            self._key.secret,
            _canonical_physical_completion_message(payload, metadata),
            hashlib.sha256,
        ).hexdigest()
        return {**dict(payload), "authority": {**metadata, "signature": signature}}


class PhysicalCompletionAuthorityVerifier:
    """Verify terminal completion status integrity and reject replay."""

    def __init__(
        self,
        keys: AuthorityKey | Iterable[AuthorityKey],
        *,
        expected_producer_id: str = PHYSICAL_COMPLETION_AUTHORITY_PRODUCER_ID,
        utc_clock: Callable[[], datetime] | None = None,
        max_age_s: float = 30.0,
        max_future_skew_s: float = 5.0,
    ) -> None:
        resolved = (keys,) if isinstance(keys, AuthorityKey) else tuple(keys)
        if not resolved or len(resolved) > MAX_ACCEPTED_KEYS:
            raise AuthorityConfigurationError(
                f"Physical completion verifier requires 1..{MAX_ACCEPTED_KEYS} "
                "authority keys."
            )
        identities = [(key.key_id, key.key_version) for key in resolved]
        if len(identities) != len(set(identities)):
            raise AuthorityConfigurationError(
                "Physical completion authority key identities must be unique."
            )
        self._keys = {(key.key_id, key.key_version): key for key in resolved}
        self._expected_producer_id = _physical_completion_token(
            expected_producer_id, "expected_producer_id"
        )
        self._utc_clock = utc_clock or (lambda: datetime.now(timezone.utc))
        if not math.isfinite(max_age_s) or max_age_s <= 0.0:
            raise AuthorityConfigurationError(
                "Physical completion max_age_s must be finite and positive."
            )
        if not math.isfinite(max_future_skew_s) or max_future_skew_s < 0.0:
            raise AuthorityConfigurationError(
                "Physical completion max_future_skew_s must be finite and non-negative."
            )
        self._max_age_s = float(max_age_s)
        self._max_future_skew_s = float(max_future_skew_s)
        self._highest_sequences: dict[tuple[str, str, str], int] = {}
        self._seen_nonces: set[tuple[str, str, str, str]] = set()
        self._seen_commands: set[tuple[str, str]] = set()

    def verify(self, payload: Mapping[str, object]) -> dict[str, object]:
        if not isinstance(payload, Mapping):
            raise AuthorityVerificationError(
                "Physical completion status must be a mapping."
            )
        command_id, generated_at_ns, state = _validate_physical_completion_status(
            payload, signed=True
        )
        authority = payload["authority"]
        if not isinstance(authority, dict):
            raise AuthorityVerificationError("Unsigned physical completion status.")
        if set(authority) != _PHYSICAL_COMPLETION_AUTHORITY_FIELDS:
            raise AuthorityVerificationError(
                "Physical completion authority metadata fields are invalid."
            )
        if authority.get("schema") != PHYSICAL_COMPLETION_AUTHORITY_SCHEMA:
            raise AuthorityVerificationError(
                "Physical completion authority schema is invalid."
            )
        if authority.get("algorithm") != AUTHORITY_ALGORITHM:
            raise AuthorityVerificationError(
                "Physical completion authority algorithm is invalid."
            )
        producer_id = _physical_completion_token(
            authority.get("producer_id"), "producer_id"
        )
        if producer_id != self._expected_producer_id:
            raise AuthorityVerificationError(
                "Physical completion producer identity is not accepted."
            )
        key_id = _physical_completion_token(authority.get("key_id"), "key_id")
        key_version = _physical_completion_token(
            authority.get("key_version"), "key_version"
        )
        key = self._keys.get((key_id, key_version))
        if key is None:
            raise AuthorityVerificationError(
                "Physical completion authority key identity is not accepted."
            )
        key.require_active(self._utc_clock())
        nonce = _physical_completion_token(authority.get("nonce"), "nonce")
        authority_command_id = _physical_completion_token(
            authority.get("command_id"), "command_id"
        )
        if authority_command_id != command_id:
            raise AuthorityVerificationError(
                "Physical completion authority command_id does not match the payload."
            )
        authority_generated_at_ns = _physical_completion_positive_int(
            authority.get("generated_at_ns"), "generated_at_ns"
        )
        if authority_generated_at_ns != generated_at_ns:
            raise AuthorityVerificationError(
                "Physical completion authority timestamp does not match the payload."
            )
        now = self._utc_clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise AuthorityVerificationError(
                "Physical completion verifier clock must be timezone-aware."
            )
        age_s = now.timestamp() - (generated_at_ns / 1_000_000_000.0)
        if age_s > self._max_age_s or age_s < -self._max_future_skew_s:
            raise AuthorityVerificationError(
                "Physical completion terminal evidence is stale or future-dated."
            )
        sequence = _physical_completion_positive_int(
            authority.get("sequence"), "sequence"
        )
        signature = authority.get("signature")
        if not isinstance(signature, str) or not _HEX_SHA256_PATTERN.fullmatch(
            signature
        ):
            raise AuthorityVerificationError(
                "Physical completion authority signature encoding is invalid."
            )
        metadata = {
            name: authority[name]
            for name in _PHYSICAL_COMPLETION_AUTHORITY_FIELDS - {"signature"}
        }
        expected = hmac.new(
            key.secret,
            _canonical_physical_completion_message(payload, metadata),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise AuthorityVerificationError(
                "Physical completion authority signature is invalid."
            )
        self._reject_replay(
            producer_id=producer_id,
            key_id=key_id,
            key_version=key_version,
            nonce=nonce,
            command_id=command_id,
            sequence=sequence,
        )
        return {
            "producer_id": producer_id,
            "key_id": key_id,
            "key_version": key_version,
            "nonce": nonce,
            "command_id": command_id,
            "generated_at_ns": generated_at_ns,
            "sequence": sequence,
            "state": state,
        }

    def _reject_replay(
        self,
        *,
        producer_id: str,
        key_id: str,
        key_version: str,
        nonce: str,
        command_id: str,
        sequence: int,
    ) -> None:
        sequence_key = (producer_id, key_id, key_version)
        if sequence <= self._highest_sequences.get(sequence_key, 0):
            raise AuthorityVerificationError(
                "Physical completion authority replay detected."
            )
        nonce_key = (*sequence_key, nonce)
        if nonce_key in self._seen_nonces:
            raise AuthorityVerificationError(
                "Physical completion authority replay detected."
            )
        command_key = (producer_id, command_id)
        if command_key in self._seen_commands:
            raise AuthorityVerificationError(
                "Physical completion command_id replay detected."
            )
        self._highest_sequences[sequence_key] = sequence
        self._seen_nonces.add(nonce_key)
        self._seen_commands.add(command_key)


def sha256_file(path: Path) -> str:
    try:
        payload = path.expanduser().read_bytes()
    except OSError as exc:
        raise CommandSetApprovalError(f"Allowlist is not readable: {path}") from exc
    return hashlib.sha256(payload).hexdigest()


def _canonical_approval_bytes(payload: Mapping[str, object]) -> bytes:
    try:
        rendered = json.dumps(
            payload,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise CommandSetApprovalError(
            "Command-set approval cannot be encoded as canonical JSON."
        ) from exc
    return (rendered + "\n").encode("ascii")


def _approval_mapping(
    value: object, expected_fields: set[str], field_name: str
) -> dict[str, object]:
    if not isinstance(value, dict):
        raise CommandSetApprovalError(f"{field_name} must be a JSON object.")
    if set(value) != expected_fields:
        missing = sorted(expected_fields - set(value))
        unknown = sorted(set(value) - expected_fields)
        raise CommandSetApprovalError(
            f"{field_name} fields are invalid; missing={missing}, unknown={unknown}."
        )
    return value


def _approval_int(value: object, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise CommandSetApprovalError(f"{field_name} must be an integer.")
    return value


def _approval_token(value: object, field_name: str) -> str:
    try:
        return _require_token(value, field_name)
    except ValueError as exc:
        raise CommandSetApprovalError(str(exc)) from exc


def _evidence_path(relative: object, *, repo_root: Path, field_name: str) -> Path:
    if not isinstance(relative, str):
        raise CommandSetApprovalError(f"{field_name} must be a string below var/.")
    relative_path = Path(relative)
    if (
        relative_path.is_absolute()
        or not relative_path.parts
        or relative_path.parts[0] != "var"
    ):
        raise CommandSetApprovalError(f"{field_name} must be repo-relative below var/.")
    root = repo_root.expanduser().resolve()
    var_root = (root / "var").resolve()
    candidate = root / relative_path
    cursor = root
    for part in relative_path.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise CommandSetApprovalError(f"{field_name} must not traverse symlinks.")
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(var_root)
    except ValueError as exc:
        raise CommandSetApprovalError(
            f"{field_name} escapes the private var root."
        ) from exc
    return resolved


def _validate_approval_evidence(
    evidence: object,
    *,
    expected_ids: Mapping[str, int],
    approved_at: datetime,
    repo_root: Path,
) -> dict[str, dict[str, object]]:
    records = _approval_mapping(evidence, {"StopMove", "Move"}, "evidence")
    normalized: dict[str, dict[str, object]] = {}
    for name in ("StopMove", "Move"):
        expected_fields = {"api_id", "path", "sha256", "confirmed_at"}
        if name == "Move":
            expected_fields.add("bounded")
        item = _approval_mapping(records[name], expected_fields, f"evidence.{name}")
        if (
            _approval_int(item.get("api_id"), f"evidence.{name}.api_id")
            != expected_ids[name]
        ):
            raise CommandSetApprovalError(f"evidence.{name}.api_id drifted.")
        if name == "Move" and item.get("bounded") is not True:
            raise CommandSetApprovalError("Move evidence must be explicitly bounded.")
        path = _evidence_path(
            item.get("path"), repo_root=repo_root, field_name=f"evidence.{name}.path"
        )
        try:
            raw = _read_private_file(
                path,
                purpose=f"{name} command-set evidence",
                max_bytes=MAX_EVIDENCE_FILE_BYTES,
            )
        except AuthorityConfigurationError as exc:
            raise CommandSetApprovalError(str(exc)) from exc
        if not raw:
            raise CommandSetApprovalError(f"evidence.{name} must not be empty.")
        digest = item.get("sha256")
        if not isinstance(digest, str) or not _HEX_SHA256_PATTERN.fullmatch(digest):
            raise CommandSetApprovalError(f"evidence.{name}.sha256 is invalid.")
        if not hmac.compare_digest(digest, hashlib.sha256(raw).hexdigest()):
            raise CommandSetApprovalError(f"evidence.{name} content drifted.")
        confirmed_at = _parse_utc(
            item.get("confirmed_at"), f"evidence.{name}.confirmed_at"
        )
        age = approved_at - confirmed_at
        if age < -APPROVAL_FUTURE_SKEW:
            raise CommandSetApprovalError(
                f"evidence.{name} timestamp is in the future."
            )
        if age > MAX_EVIDENCE_AGE:
            raise CommandSetApprovalError(f"evidence.{name} is older than 24 hours.")
        normalized[name] = dict(item)
    return normalized


def validate_command_set_approval(
    approval_path: Path,
    *,
    allowlist_path: Path,
    expected_command_set: str,
    expected_api_ids: Mapping[str, int],
    expected_profile: str | None = None,
    now: datetime | None = None,
    repo_root: Path = DEFAULT_REPO_ROOT,
) -> dict[str, object]:
    """Validate the canonical private approval and its local evidence fail-closed."""

    try:
        raw = _read_private_file(approval_path, purpose="Command-set approval")
        approval = json.loads(raw.decode("utf-8"))
    except AuthorityConfigurationError as exc:
        raise CommandSetApprovalError(str(exc)) from exc
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise CommandSetApprovalError(
            "Command-set approval is not valid JSON."
        ) from exc
    approval = _approval_mapping(approval, _APPROVAL_FIELDS, "approval")
    if raw != _canonical_approval_bytes(approval):
        raise CommandSetApprovalError(
            "Command-set approval bytes are not canonical JSON."
        )

    try:
        current = _aware_utc(now or datetime.now(timezone.utc), "approval clock")
    except ValueError as exc:
        raise CommandSetApprovalError(str(exc)) from exc
    approved_at = _parse_utc(approval.get("approved_at"), "approved_at")
    expires_at = _parse_utc(approval.get("expires_at"), "expires_at")
    approval_id = _approval_token(approval.get("approval_id"), "approval_id")
    _approval_token(approval.get("approved_by"), "approved_by")
    allowlist_digest = sha256_file(allowlist_path)
    expected_ids = {
        str(name): _approval_int(value, f"expected_api_ids.{name}")
        for name, value in expected_api_ids.items()
    }
    if set(expected_ids) != {"StopMove", "Move"}:
        raise CommandSetApprovalError("Expected API ids must be exactly StopMove/Move.")
    api_ids = _approval_mapping(approval.get("api_ids"), set(expected_ids), "api_ids")
    normalized_ids = {
        name: _approval_int(api_ids[name], f"api_ids.{name}") for name in expected_ids
    }

    profiles = approval.get("profiles")
    if (
        not isinstance(profiles, list)
        or not profiles
        or any(not isinstance(item, str) for item in profiles)
    ):
        raise CommandSetApprovalError("profiles must be a non-empty JSON string array.")
    if profiles != sorted(set(profiles)):
        raise CommandSetApprovalError("profiles must be unique and sorted.")
    if not set(profiles) <= CLOSED_APPROVAL_PROFILES:
        raise CommandSetApprovalError("profiles contain values outside the closed set.")
    if expected_profile is not None:
        normalized_profile = _approval_token(expected_profile, "expected_profile")
        if normalized_profile not in profiles:
            raise CommandSetApprovalError(
                f"expected_profile {normalized_profile!r} is not authorized."
            )

    lifetime = expires_at - approved_at
    if approved_at > current + APPROVAL_FUTURE_SKEW or current >= expires_at:
        raise CommandSetApprovalError(
            "Command-set approval time window is not current."
        )
    if not timedelta(0) < lifetime <= MAX_APPROVAL_VALIDITY:
        raise CommandSetApprovalError(
            "Command-set approval validity exceeds the maximum 8 hours."
        )

    robot = _approval_mapping(
        approval.get("robot"),
        {"model", "identity", "identity_scheme", "identity_version", "firmware"},
        "robot",
    )
    if (
        robot.get("model") != "Go2"
        or robot.get("identity_scheme") != "sha256-salted-v1"
        or robot.get("identity_version") != LOWSTATE_IDENTITY_VERSION
    ):
        raise CommandSetApprovalError("Command-set approval robot identity is invalid.")
    if not isinstance(robot.get("identity"), str) or not _IDENTITY_PATTERN.fullmatch(
        robot["identity"]
    ):
        raise CommandSetApprovalError(
            "Command-set approval robot identity is not pseudonymized."
        )
    if not isinstance(robot.get("firmware"), str) or not _FIRMWARE_PATTERN.fullmatch(
        robot["firmware"]
    ):
        raise CommandSetApprovalError("Command-set approval firmware is invalid.")
    identity_observation = _approval_mapping(
        approval.get("identity_observation"),
        {"required_samples", "max_age_s"},
        "identity_observation",
    )
    required_samples = identity_observation.get("required_samples")
    max_age_s = identity_observation.get("max_age_s")
    if (
        isinstance(required_samples, bool)
        or not isinstance(required_samples, int)
        or not MIN_IDENTITY_REQUIRED_SAMPLES
        <= required_samples
        <= MAX_IDENTITY_REQUIRED_SAMPLES
    ):
        raise CommandSetApprovalError(
            "Command-set approval identity sample count is invalid."
        )
    if (
        isinstance(max_age_s, bool)
        or not isinstance(max_age_s, (int, float))
        or not math.isfinite(float(max_age_s))
        or float(max_age_s) <= 0.0
    ):
        raise CommandSetApprovalError(
            "Command-set approval identity freshness window is invalid."
        )

    checks = _approval_mapping(
        approval.get("checks"),
        {"stopmove_confirmed", "bounded_move_confirmed", "human_approval_confirmed"},
        "checks",
    )
    if any(checks.get(name) is not True for name in checks):
        raise CommandSetApprovalError(
            "Command-set approval requires all human and command confirmations."
        )
    validity = _approval_mapping(
        approval.get("validity"), {"requested_minutes", "maximum_minutes"}, "validity"
    )
    requested_minutes = _approval_int(
        validity.get("requested_minutes"), "validity.requested_minutes"
    )
    maximum_minutes = _approval_int(
        validity.get("maximum_minutes"), "validity.maximum_minutes"
    )
    lifetime_seconds = int(lifetime.total_seconds())
    if (
        maximum_minutes != 480
        or lifetime_seconds % 60 != 0
        or requested_minutes != lifetime_seconds // 60
    ):
        raise CommandSetApprovalError(
            "Command-set approval validity metadata does not match timestamps."
        )
    safety = _approval_mapping(
        approval.get("safety"),
        {"activation_effect", "ros_used", "movement_commanded"},
        "safety",
    )
    if safety != {
        "activation_effect": "none",
        "ros_used": False,
        "movement_commanded": False,
    }:
        raise CommandSetApprovalError(
            "Command-set approval safety boundary is invalid."
        )
    if approval.get("consumer_contract") != COMMAND_SET_CONSUMER_CONTRACT:
        raise CommandSetApprovalError(
            "Command-set approval consumer contract is invalid."
        )
    validations = {
        "schema": approval.get("schema") == COMMAND_SET_APPROVAL_SCHEMA,
        "approved": approval.get("approved") is True,
        "command_set": approval.get("command_set") == expected_command_set,
        "allowlist_sha256": approval.get("allowlist_sha256") == allowlist_digest,
        "api_ids": normalized_ids == expected_ids,
    }
    failed = [name for name, passed in validations.items() if not passed]
    if failed:
        raise CommandSetApprovalError(
            "Command-set approval does not authorize Move: " + ", ".join(failed)
        )
    _validate_approval_evidence(
        approval.get("evidence"),
        expected_ids=expected_ids,
        approved_at=approved_at,
        repo_root=repo_root,
    )

    return {
        "schema": COMMAND_SET_APPROVAL_SCHEMA,
        "approval_id": approval_id,
        "command_set": expected_command_set,
        "allowlist_sha256": allowlist_digest,
        "approved_at": approved_at.isoformat(),
        "expires_at": expires_at.isoformat(),
        "api_ids": expected_ids,
        "profiles": list(profiles),
        "robot": {
            "model": "Go2",
            "identity": str(robot["identity"]),
            "firmware": str(robot["firmware"]),
            "identity_version": LOWSTATE_IDENTITY_VERSION,
        },
        "identity_observation": {
            "required_samples": required_samples,
            "max_age_s": float(max_age_s),
        },
        "checks": {
            "stopmove_confirmed": True,
            "bounded_move_confirmed": True,
            "human_approval_confirmed": True,
        },
    }

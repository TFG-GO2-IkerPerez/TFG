#!/usr/bin/env python3
"""Generate or verify a private, non-actuating Go2 command-set approval."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from typing import Any, Mapping, Sequence

import yaml


REPO_ROOT = Path(__file__).resolve().parents[1]
BRIDGE_SOURCE = REPO_ROOT / "ros2_ws/src/bridges/go2_bridge"
if str(BRIDGE_SOURCE) not in sys.path:
    sys.path.insert(0, str(BRIDGE_SOURCE))

from go2_bridge.robot_identity import (  # noqa: E402
    LOWSTATE_IDENTITY_SCHEME,
    LOWSTATE_IDENTITY_VERSION,
    RobotIdentityError,
    pseudonymize_lowstate_serial,
)


SCHEMA = "tfg.go2.command-set-approval.v2"
CONSUMER_CONTRACT = "tfg.go2.command-set-approval-consumer.v2"
IDENTITY_PREPARATION_SCHEMA = "tfg.go2.command-set-identity-preparation.v1"
SUPPORTED_COMMAND_SET = "go2_sport_mode_2026_06"
SUPPORTED_API_IDS = {"StopMove": 1003, "Move": 1008}
CLOSED_PROFILES = frozenset({"micro_lab", "mapped_lab", "full_lab"})
MAX_VALIDITY_MINUTES = 8 * 60
MAX_EVIDENCE_AGE = timedelta(hours=24)
FUTURE_SKEW = timedelta(seconds=5)
MAX_PRIVATE_FILE_BYTES = 10 * 1024 * 1024
MIN_IDENTITY_REQUIRED_SAMPLES = 2
MAX_IDENTITY_REQUIRED_SAMPLES = 100

HUMAN_CONFIRMATION = "I_APPROVE_THIS_GO2_COMMAND_SET"
STOPMOVE_CONFIRMATION = "STOPMOVE_1003_CONFIRMED"
MOVE_CONFIRMATION = "BOUNDED_MOVE_1008_CONFIRMED"

_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_IDENTITY_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_FIRMWARE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:+/-]{0,127}$")
_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

_TOP_LEVEL_FIELDS = {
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


class ApprovalError(ValueError):
    """Approval input or artifact violates the fail-closed contract."""


def _canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    try:
        rendered = json.dumps(
            payload,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ApprovalError("approval cannot be encoded as canonical JSON") from exc
    return (rendered + "\n").encode("ascii")


def _format_utc(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ApprovalError("timestamps must include a timezone")
    return (
        value.astimezone(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _aware_utc(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ApprovalError(f"{field} must include a timezone")
    return value.astimezone(timezone.utc)


def _parse_utc(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not _UTC_RE.fullmatch(value):
        raise ApprovalError(f"{field} must be canonical UTC (YYYY-MM-DDTHH:MM:SSZ)")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise ApprovalError(f"{field} is not a valid timestamp") from exc
    return parsed.astimezone(timezone.utc)


def _require_exact_fields(
    payload: object, expected: set[str], field: str
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ApprovalError(f"{field} must be a JSON object")
    actual = set(payload)
    if actual != expected:
        missing = sorted(expected - actual)
        unknown = sorted(actual - expected)
        raise ApprovalError(
            f"{field} fields are invalid; missing={missing}, unknown={unknown}"
        )
    return payload


def _require_token(value: object, field: str) -> str:
    if not isinstance(value, str) or not _TOKEN_RE.fullmatch(value):
        raise ApprovalError(f"{field} must match {_TOKEN_RE.pattern}")
    return value


def _require_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ApprovalError(f"{field} must be an integer")
    return value


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _resolve_under_var(path: Path, *, repo_root: Path) -> Path:
    root = (repo_root / "var").resolve()
    candidate = path.expanduser()
    if not candidate.is_absolute():
        candidate = repo_root / candidate
    if candidate.is_symlink():
        raise ApprovalError(f"path must not be a symlink: {path}")
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ApprovalError(f"path must resolve below {root}: {path}") from exc
    return resolved


def _private_file_bytes(
    path: Path,
    *,
    purpose: str,
    max_bytes: int = MAX_PRIVATE_FILE_BYTES,
) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise ApprovalError(f"{purpose} is not safely readable: {path}") from exc
    try:
        details = os.fstat(descriptor)
        mode = stat.S_IMODE(details.st_mode)
        if not stat.S_ISREG(details.st_mode):
            raise ApprovalError(f"{purpose} must be a regular file")
        if details.st_uid not in {0, os.geteuid()}:
            raise ApprovalError(f"{purpose} must be owned by root or the current user")
        if mode not in {0o400, 0o600}:
            raise ApprovalError(f"{purpose} permissions must be 0400 or 0600")
        if details.st_size > max_bytes:
            raise ApprovalError(f"{purpose} exceeds {max_bytes} bytes")
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            payload = handle.read(max_bytes + 1)
        if len(payload) > max_bytes:
            raise ApprovalError(f"{purpose} exceeds {max_bytes} bytes")
        return payload
    finally:
        os.close(descriptor)


def _load_allowlist(path: Path) -> tuple[dict[str, Any], str]:
    resolved = path.expanduser().resolve()
    try:
        raw = resolved.read_bytes()
        payload = yaml.safe_load(raw)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ApprovalError(f"allowlist is not readable YAML: {resolved}") from exc
    if not isinstance(payload, dict):
        raise ApprovalError("allowlist root must be a mapping")
    return payload, _sha256_bytes(raw)


def _validate_allowlist_expectations(
    allowlist: Mapping[str, Any],
    *,
    command_set: str,
    api_ids: Mapping[str, int],
    profiles: Sequence[str],
) -> None:
    if command_set != SUPPORTED_COMMAND_SET:
        raise ApprovalError(f"unsupported command_set: {command_set}")
    if dict(api_ids) != SUPPORTED_API_IDS:
        raise ApprovalError(f"unsupported api_ids: {dict(api_ids)}")
    command_set_data = allowlist.get("command_set")
    if not isinstance(command_set_data, dict):
        raise ApprovalError("allowlist command_set is missing")
    if command_set_data.get("id") != command_set:
        raise ApprovalError("allowlist command_set id drifted")
    allowlist_ids = command_set_data.get("api_ids")
    if not isinstance(allowlist_ids, dict):
        raise ApprovalError("allowlist command_set.api_ids is missing")
    for name, expected in api_ids.items():
        if allowlist_ids.get(name) != expected:
            raise ApprovalError(f"allowlist api id drifted for {name}")

    if not profiles:
        raise ApprovalError("at least one actuating profile is required")
    if list(profiles) != sorted(set(profiles)):
        raise ApprovalError("profiles must be unique and sorted")
    unknown = set(profiles) - CLOSED_PROFILES
    if unknown:
        raise ApprovalError(f"profiles are not in the closed set: {sorted(unknown)}")
    allowlist_profiles = allowlist.get("profiles")
    if not isinstance(allowlist_profiles, dict):
        raise ApprovalError("allowlist profiles are missing")
    for profile_name in profiles:
        profile = allowlist_profiles.get(profile_name)
        allowed = profile.get("allow") if isinstance(profile, dict) else None
        if not isinstance(allowed, list) or "Move" not in allowed:
            raise ApprovalError(f"profile does not allow bounded Move: {profile_name}")


def _lowstate_serial_pseudonym(serial_path: Path, salt_path: Path) -> str:
    raw_serial = _private_file_bytes(
        serial_path, purpose="LowState serial", max_bytes=1024
    )
    salt = _private_file_bytes(
        salt_path, purpose="identity salt", max_bytes=1024
    ).strip()
    try:
        serial = json.loads(raw_serial.decode("ascii"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ApprovalError("LowState serial must be private JSON") from exc
    try:
        return pseudonymize_lowstate_serial(serial, salt=salt)
    except RobotIdentityError as exc:
        raise ApprovalError("LowState serial or identity salt is invalid") from exc


def _identity_observation(
    required_samples: object,
    max_age_s: object,
) -> dict[str, Any]:
    if (
        isinstance(required_samples, bool)
        or not isinstance(required_samples, int)
        or not MIN_IDENTITY_REQUIRED_SAMPLES
        <= required_samples
        <= MAX_IDENTITY_REQUIRED_SAMPLES
    ):
        raise ApprovalError("identity_required_samples must be an integer in 2..100")
    if (
        isinstance(max_age_s, bool)
        or not isinstance(max_age_s, (int, float))
        or not math.isfinite(float(max_age_s))
        or float(max_age_s) <= 0.0
    ):
        raise ApprovalError("identity_max_age_s must be finite and positive")
    return {
        "required_samples": required_samples,
        "max_age_s": float(max_age_s),
    }


def _evidence_record(
    path: Path,
    *,
    api_id: int,
    confirmed_at: datetime,
    repo_root: Path,
    bounded: bool | None = None,
) -> dict[str, Any]:
    resolved = _resolve_under_var(path, repo_root=repo_root)
    raw = _private_file_bytes(resolved, purpose="command-set evidence")
    if not raw:
        raise ApprovalError("command-set evidence must not be empty")
    record: dict[str, Any] = {
        "api_id": api_id,
        "path": resolved.relative_to(repo_root.resolve()).as_posix(),
        "sha256": _sha256_bytes(raw),
        "confirmed_at": _format_utc(confirmed_at),
    }
    if bounded is not None:
        record["bounded"] = bounded
    return record


def _validate_evidence_time(
    confirmed_at: datetime, approved_at: datetime, label: str
) -> None:
    age = approved_at - confirmed_at
    if age < -FUTURE_SKEW:
        raise ApprovalError(f"{label} evidence timestamp is in the future")
    if age > MAX_EVIDENCE_AGE:
        raise ApprovalError(f"{label} evidence is older than 24 hours")


def build_approval(
    *,
    allowlist_path: Path,
    approval_id: str,
    approved_by: str,
    command_set: str,
    api_ids: Mapping[str, int],
    profiles: Sequence[str],
    firmware: str,
    lowstate_serial_path: Path,
    salt_path: Path,
    identity_required_samples: int,
    identity_max_age_s: float,
    stopmove_evidence_path: Path,
    stopmove_confirmed_at: datetime,
    move_evidence_path: Path,
    move_confirmed_at: datetime,
    valid_for_minutes: int,
    now: datetime | None = None,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    """Build a validated approval payload without writing or actuating anything."""

    approval_id = _require_token(approval_id, "approval_id")
    approved_by = _require_token(approved_by, "approved_by")
    if not _FIRMWARE_RE.fullmatch(firmware):
        raise ApprovalError("firmware has an invalid format")
    if (
        isinstance(valid_for_minutes, bool)
        or not 1 <= valid_for_minutes <= MAX_VALIDITY_MINUTES
    ):
        raise ApprovalError(f"valid_for_minutes must be in 1..{MAX_VALIDITY_MINUTES}")
    approved_at = _aware_utc(now or datetime.now(timezone.utc), "approved_at").replace(
        microsecond=0
    )
    stopmove_confirmed_at = _aware_utc(stopmove_confirmed_at, "stopmove_confirmed_at")
    move_confirmed_at = _aware_utc(move_confirmed_at, "move_confirmed_at")
    _validate_evidence_time(stopmove_confirmed_at, approved_at, "StopMove")
    _validate_evidence_time(move_confirmed_at, approved_at, "Move")

    normalized_profiles = sorted(profiles)
    allowlist, allowlist_sha256 = _load_allowlist(allowlist_path)
    _validate_allowlist_expectations(
        allowlist,
        command_set=command_set,
        api_ids=api_ids,
        profiles=normalized_profiles,
    )
    identity_observation = _identity_observation(
        identity_required_samples, identity_max_age_s
    )
    payload = {
        "schema": SCHEMA,
        "approval_id": approval_id,
        "approved": True,
        "approved_at": _format_utc(approved_at),
        "expires_at": _format_utc(approved_at + timedelta(minutes=valid_for_minutes)),
        "approved_by": approved_by,
        "command_set": command_set,
        "allowlist_sha256": allowlist_sha256,
        "api_ids": dict(api_ids),
        "profiles": normalized_profiles,
        "robot": {
            "model": "Go2",
            "identity": _lowstate_serial_pseudonym(lowstate_serial_path, salt_path),
            "identity_scheme": LOWSTATE_IDENTITY_SCHEME,
            "identity_version": LOWSTATE_IDENTITY_VERSION,
            "firmware": firmware,
        },
        "identity_observation": identity_observation,
        "checks": {
            "stopmove_confirmed": True,
            "bounded_move_confirmed": True,
            "human_approval_confirmed": True,
        },
        "evidence": {
            "StopMove": _evidence_record(
                stopmove_evidence_path,
                api_id=api_ids["StopMove"],
                confirmed_at=stopmove_confirmed_at,
                repo_root=repo_root,
            ),
            "Move": _evidence_record(
                move_evidence_path,
                api_id=api_ids["Move"],
                confirmed_at=move_confirmed_at,
                repo_root=repo_root,
                bounded=True,
            ),
        },
        "validity": {
            "requested_minutes": valid_for_minutes,
            "maximum_minutes": MAX_VALIDITY_MINUTES,
        },
        "safety": {
            "activation_effect": "none",
            "ros_used": False,
            "movement_commanded": False,
        },
        "consumer_contract": CONSUMER_CONTRACT,
    }
    validate_approval_payload(
        payload,
        allowlist_path=allowlist_path,
        expected_command_set=command_set,
        expected_api_ids=api_ids,
        expected_profiles=normalized_profiles,
        expected_lowstate_serial_path=lowstate_serial_path,
        identity_salt_path=salt_path,
        now=approved_at,
        repo_root=repo_root,
    )
    return payload


def _validate_evidence_record(
    record: object,
    *,
    name: str,
    expected_api_id: int,
    approved_at: datetime,
    repo_root: Path,
) -> None:
    expected_fields = {"api_id", "path", "sha256", "confirmed_at"}
    if name == "Move":
        expected_fields.add("bounded")
    item = _require_exact_fields(record, expected_fields, f"evidence.{name}")
    if _require_int(item["api_id"], f"evidence.{name}.api_id") != expected_api_id:
        raise ApprovalError(f"evidence.{name}.api_id drifted")
    if name == "Move" and item.get("bounded") is not True:
        raise ApprovalError("Move evidence must be explicitly bounded")
    relative = item.get("path")
    if not isinstance(relative, str) or not relative.startswith("var/"):
        raise ApprovalError(f"evidence.{name}.path must be repo-relative below var/")
    resolved = _resolve_under_var(Path(relative), repo_root=repo_root)
    raw = _private_file_bytes(resolved, purpose=f"{name} evidence")
    if not raw:
        raise ApprovalError(f"evidence.{name} must not be empty")
    digest = item.get("sha256")
    if not isinstance(digest, str) or not _SHA256_RE.fullmatch(digest):
        raise ApprovalError(f"evidence.{name}.sha256 is invalid")
    if not hmac.compare_digest(digest, _sha256_bytes(raw)):
        raise ApprovalError(f"evidence.{name} content drifted")
    confirmed_at = _parse_utc(item.get("confirmed_at"), f"evidence.{name}.confirmed_at")
    _validate_evidence_time(confirmed_at, approved_at, name)


def validate_approval_payload(
    payload: object,
    *,
    allowlist_path: Path,
    expected_command_set: str,
    expected_api_ids: Mapping[str, int],
    expected_profiles: Sequence[str],
    required_profile: str | None = None,
    expected_lowstate_serial_path: Path | None = None,
    identity_salt_path: Path | None = None,
    now: datetime | None = None,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    """Validate the full local contract and return its normalized consumer projection."""

    approval = _require_exact_fields(payload, _TOP_LEVEL_FIELDS, "approval")
    if approval.get("schema") != SCHEMA or approval.get("approved") is not True:
        raise ApprovalError("approval schema/status is invalid")
    if approval.get("consumer_contract") != CONSUMER_CONTRACT:
        raise ApprovalError("consumer_contract is invalid")
    approval_id = _require_token(approval.get("approval_id"), "approval_id")
    _require_token(approval.get("approved_by"), "approved_by")
    approved_at = _parse_utc(approval.get("approved_at"), "approved_at")
    expires_at = _parse_utc(approval.get("expires_at"), "expires_at")
    current = _aware_utc(now or datetime.now(timezone.utc), "now")
    if approved_at > current + FUTURE_SKEW:
        raise ApprovalError("approval timestamp is in the future")
    if current >= expires_at:
        raise ApprovalError("approval is expired")
    lifetime = expires_at - approved_at
    if not timedelta(0) < lifetime <= timedelta(minutes=MAX_VALIDITY_MINUTES):
        raise ApprovalError("approval validity window is invalid")

    api_ids = _require_exact_fields(
        approval.get("api_ids"), set(SUPPORTED_API_IDS), "api_ids"
    )
    normalized_ids = {
        name: _require_int(api_ids[name], f"api_ids.{name}")
        for name in SUPPORTED_API_IDS
    }
    profiles = approval.get("profiles")
    if not isinstance(profiles, list) or any(
        not isinstance(item, str) for item in profiles
    ):
        raise ApprovalError("profiles must be a JSON array of strings")
    if profiles != list(expected_profiles):
        raise ApprovalError(
            "approval profiles do not match the expected closed profiles"
        )
    if required_profile is not None:
        if required_profile not in CLOSED_PROFILES:
            raise ApprovalError("required active profile is outside the closed set")
        if required_profile not in profiles:
            raise ApprovalError(
                f"approval does not authorize active profile: {required_profile}"
            )

    allowlist, allowlist_sha256 = _load_allowlist(allowlist_path)
    _validate_allowlist_expectations(
        allowlist,
        command_set=expected_command_set,
        api_ids=expected_api_ids,
        profiles=profiles,
    )
    if approval.get("command_set") != expected_command_set:
        raise ApprovalError("approval command_set drifted")
    if normalized_ids != dict(expected_api_ids):
        raise ApprovalError("approval api_ids drifted")
    if approval.get("allowlist_sha256") != allowlist_sha256:
        raise ApprovalError("approval allowlist SHA-256 drifted")

    robot = _require_exact_fields(
        approval.get("robot"),
        {"model", "identity", "identity_scheme", "identity_version", "firmware"},
        "robot",
    )
    if (
        robot.get("model") != "Go2"
        or robot.get("identity_scheme") != LOWSTATE_IDENTITY_SCHEME
        or robot.get("identity_version") != LOWSTATE_IDENTITY_VERSION
    ):
        raise ApprovalError("robot model/identity scheme is invalid")
    if not isinstance(robot.get("identity"), str) or not _IDENTITY_RE.fullmatch(
        robot["identity"]
    ):
        raise ApprovalError("robot identity is not pseudonymized")
    if not isinstance(robot.get("firmware"), str) or not _FIRMWARE_RE.fullmatch(
        robot["firmware"]
    ):
        raise ApprovalError("robot firmware is invalid")
    observation = _require_exact_fields(
        approval.get("identity_observation"),
        {"required_samples", "max_age_s"},
        "identity_observation",
    )
    identity_observation = _identity_observation(
        observation["required_samples"], observation["max_age_s"]
    )
    if (expected_lowstate_serial_path is None) != (identity_salt_path is None):
        raise ApprovalError(
            "LowState serial and identity salt paths must be supplied together"
        )
    if expected_lowstate_serial_path is not None and identity_salt_path is not None:
        expected_identity = _lowstate_serial_pseudonym(
            expected_lowstate_serial_path, identity_salt_path
        )
        if not hmac.compare_digest(robot["identity"], expected_identity):
            raise ApprovalError(
                "approved robot identity does not match LowState serial"
            )

    checks = _require_exact_fields(
        approval.get("checks"),
        {"stopmove_confirmed", "bounded_move_confirmed", "human_approval_confirmed"},
        "checks",
    )
    if any(checks.get(name) is not True for name in checks):
        raise ApprovalError("all explicit confirmations must be true")
    safety = _require_exact_fields(
        approval.get("safety"),
        {"activation_effect", "ros_used", "movement_commanded"},
        "safety",
    )
    if safety != {
        "activation_effect": "none",
        "ros_used": False,
        "movement_commanded": False,
    }:
        raise ApprovalError("approval safety boundary is invalid")
    validity = _require_exact_fields(
        approval.get("validity"),
        {"requested_minutes", "maximum_minutes"},
        "validity",
    )
    requested = _require_int(
        validity.get("requested_minutes"), "validity.requested_minutes"
    )
    maximum = _require_int(validity.get("maximum_minutes"), "validity.maximum_minutes")
    lifetime_seconds = int(lifetime.total_seconds())
    if (
        maximum != MAX_VALIDITY_MINUTES
        or lifetime.total_seconds() != lifetime_seconds
        or lifetime_seconds % 60 != 0
        or requested != lifetime_seconds // 60
    ):
        raise ApprovalError("validity metadata does not match timestamps")

    evidence = _require_exact_fields(
        approval.get("evidence"), {"StopMove", "Move"}, "evidence"
    )
    for name in ("StopMove", "Move"):
        _validate_evidence_record(
            evidence[name],
            name=name,
            expected_api_id=normalized_ids[name],
            approved_at=approved_at,
            repo_root=repo_root,
        )

    return {
        "schema": SCHEMA,
        "approval_id": approval_id,
        "command_set": expected_command_set,
        "allowlist_sha256": allowlist_sha256,
        "approved_at": approved_at.isoformat(),
        "expires_at": expires_at.isoformat(),
        "api_ids": dict(expected_api_ids),
        "profiles": list(profiles),
        "robot": {
            "model": "Go2",
            "identity": robot["identity"],
            "firmware": robot["firmware"],
            "identity_version": LOWSTATE_IDENTITY_VERSION,
        },
        "identity_observation": identity_observation,
        "checks": {
            "stopmove_confirmed": True,
            "bounded_move_confirmed": True,
            "human_approval_confirmed": True,
        },
    }


def verify_approval_file(
    approval_path: Path,
    *,
    allowlist_path: Path,
    expected_command_set: str,
    expected_api_ids: Mapping[str, int],
    expected_profiles: Sequence[str],
    required_profile: str | None = None,
    expected_lowstate_serial_path: Path | None = None,
    identity_salt_path: Path | None = None,
    now: datetime | None = None,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    resolved = _resolve_under_var(approval_path, repo_root=repo_root)
    raw = _private_file_bytes(resolved, purpose="command-set approval")
    try:
        payload = json.loads(raw.decode("ascii"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ApprovalError("command-set approval is not canonical JSON") from exc
    if not isinstance(payload, dict) or raw != _canonical_bytes(payload):
        raise ApprovalError("command-set approval bytes are not canonical JSON")
    return validate_approval_payload(
        payload,
        allowlist_path=allowlist_path,
        expected_command_set=expected_command_set,
        expected_api_ids=expected_api_ids,
        expected_profiles=expected_profiles,
        required_profile=required_profile,
        expected_lowstate_serial_path=expected_lowstate_serial_path,
        identity_salt_path=identity_salt_path,
        now=now,
        repo_root=repo_root,
    )


def write_approval_atomic(
    output_path: Path,
    payload: Mapping[str, Any],
    *,
    replace: bool = False,
    repo_root: Path = REPO_ROOT,
) -> Path:
    destination = _resolve_under_var(output_path, repo_root=repo_root)
    if destination.suffix != ".json":
        raise ApprovalError("approval output must use a .json suffix")
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if destination.exists() and not replace:
        raise ApprovalError("approval output already exists; use --replace explicitly")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
    )
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb", closefd=True) as handle:
            handle.write(_canonical_bytes(payload))
            handle.flush()
            os.fsync(handle.fileno())
        descriptor = -1
        if replace:
            os.replace(temporary, destination)
        else:
            try:
                os.link(temporary, destination, follow_symlinks=False)
            except FileExistsError as exc:
                raise ApprovalError("approval output appeared concurrently") from exc
            temporary.unlink()
        os.chmod(destination, 0o600, follow_symlinks=False)
        directory_fd = os.open(
            destination.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        )
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        return destination
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        temporary.unlink(missing_ok=True)


def _parse_cli_timestamp(value: str) -> datetime:
    try:
        return _parse_utc(value, "confirmation timestamp")
    except ApprovalError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _profiles(values: Sequence[str]) -> list[str]:
    profiles = sorted(values)
    if profiles != sorted(set(profiles)):
        raise ApprovalError("--profile values must be unique")
    return profiles


def prepare_identity(
    *,
    lowstate_serial_path: Path,
    salt_path: Path,
    identity_required_samples: int,
    identity_max_age_s: float,
) -> dict[str, Any]:
    """Prepare a sanitized identity binding without creating an approval."""

    return {
        "schema": IDENTITY_PREPARATION_SCHEMA,
        "operation": "prepared_identity_read_only",
        "activation_effect": "none",
        "robot": {
            "model": "Go2",
            "identity": _lowstate_serial_pseudonym(lowstate_serial_path, salt_path),
            "identity_scheme": LOWSTATE_IDENTITY_SCHEME,
            "identity_version": LOWSTATE_IDENTITY_VERSION,
        },
        "identity_observation": _identity_observation(
            identity_required_samples, identity_max_age_s
        ),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    generate = subparsers.add_parser(
        "generate", help="write one private approval below var/"
    )
    generate.add_argument("--allowlist", type=Path, required=True)
    generate.add_argument("--output", type=Path, required=True)
    generate.add_argument("--approval-id", required=True)
    generate.add_argument("--approved-by", required=True)
    generate.add_argument("--command-set", required=True)
    generate.add_argument("--stopmove-api-id", type=int, required=True)
    generate.add_argument("--move-api-id", type=int, required=True)
    generate.add_argument(
        "--profile", action="append", choices=sorted(CLOSED_PROFILES), required=True
    )
    generate.add_argument("--firmware", required=True)
    generate.add_argument("--lowstate-serial-file", type=Path, required=True)
    generate.add_argument("--identity-salt-file", type=Path, required=True)
    generate.add_argument("--identity-required-samples", type=int, required=True)
    generate.add_argument("--identity-max-age-s", type=float, required=True)
    generate.add_argument("--stopmove-evidence", type=Path, required=True)
    generate.add_argument(
        "--stopmove-confirmed-at", type=_parse_cli_timestamp, required=True
    )
    generate.add_argument("--move-evidence", type=Path, required=True)
    generate.add_argument(
        "--move-confirmed-at", type=_parse_cli_timestamp, required=True
    )
    generate.add_argument("--valid-for-minutes", type=int, required=True)
    generate.add_argument(
        "--confirm-human", choices=(HUMAN_CONFIRMATION,), required=True
    )
    generate.add_argument(
        "--confirm-stopmove", choices=(STOPMOVE_CONFIRMATION,), required=True
    )
    generate.add_argument(
        "--confirm-bounded-move", choices=(MOVE_CONFIRMATION,), required=True
    )
    generate.add_argument("--replace", action="store_true")

    prepare = subparsers.add_parser(
        "prepare-identity", help="derive and print a read-only sanitized identity"
    )
    prepare.add_argument("--lowstate-serial-file", type=Path, required=True)
    prepare.add_argument("--identity-salt-file", type=Path, required=True)
    prepare.add_argument("--identity-required-samples", type=int, required=True)
    prepare.add_argument("--identity-max-age-s", type=float, required=True)

    verify = subparsers.add_parser(
        "verify", help="read and verify without modifying files"
    )
    verify.add_argument("--allowlist", type=Path, required=True)
    verify.add_argument("--approval", type=Path, required=True)
    verify.add_argument("--expected-command-set", required=True)
    verify.add_argument("--stopmove-api-id", type=int, required=True)
    verify.add_argument("--move-api-id", type=int, required=True)
    verify.add_argument(
        "--profile", action="append", choices=sorted(CLOSED_PROFILES), required=True
    )
    verify.add_argument(
        "--active-profile", choices=sorted(CLOSED_PROFILES), required=True
    )
    verify.add_argument("--lowstate-serial-file", type=Path, required=True)
    verify.add_argument("--identity-salt-file", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "generate":
            api_ids = {"StopMove": args.stopmove_api_id, "Move": args.move_api_id}
            profiles = _profiles(args.profile)
            payload = build_approval(
                allowlist_path=args.allowlist,
                approval_id=args.approval_id,
                approved_by=args.approved_by,
                command_set=args.command_set,
                api_ids=api_ids,
                profiles=profiles,
                firmware=args.firmware,
                lowstate_serial_path=args.lowstate_serial_file,
                salt_path=args.identity_salt_file,
                identity_required_samples=args.identity_required_samples,
                identity_max_age_s=args.identity_max_age_s,
                stopmove_evidence_path=args.stopmove_evidence,
                stopmove_confirmed_at=args.stopmove_confirmed_at,
                move_evidence_path=args.move_evidence,
                move_confirmed_at=args.move_confirmed_at,
                valid_for_minutes=args.valid_for_minutes,
            )
            path = write_approval_atomic(args.output, payload, replace=args.replace)
            result = {
                "schema": SCHEMA,
                "ok": True,
                "operation": "generated",
                "path": str(path),
                "activation_effect": "none",
            }
        elif args.command == "verify":
            api_ids = {"StopMove": args.stopmove_api_id, "Move": args.move_api_id}
            profiles = _profiles(args.profile)
            projection = verify_approval_file(
                args.approval,
                allowlist_path=args.allowlist,
                expected_command_set=args.expected_command_set,
                expected_api_ids=api_ids,
                expected_profiles=profiles,
                required_profile=args.active_profile,
                expected_lowstate_serial_path=args.lowstate_serial_file,
                identity_salt_path=args.identity_salt_file,
            )
            result = {
                "schema": SCHEMA,
                "ok": True,
                "operation": "verified_read_only",
                "approval_id": projection["approval_id"],
                "expires_at": projection["expires_at"],
                "active_profile": args.active_profile,
                "activation_effect": "none",
            }
        else:
            result = prepare_identity(
                lowstate_serial_path=args.lowstate_serial_file,
                salt_path=args.identity_salt_file,
                identity_required_samples=args.identity_required_samples,
                identity_max_age_s=args.identity_max_age_s,
            )
    except (ApprovalError, OSError, KeyError, ValueError) as exc:
        print(
            json.dumps(
                {"schema": SCHEMA, "ok": False, "error": str(exc)}, sort_keys=True
            ),
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

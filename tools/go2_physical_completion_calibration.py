#!/usr/bin/env python3
"""Prepare, explicitly sign, and verify private Go2 calibration evidence."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile
from typing import Any, Iterator, Mapping, Sequence


REPO_ROOT = Path(__file__).resolve().parents[1]
BRIDGE_SOURCE = REPO_ROOT / "ros2_ws/src/bridges/go2_bridge"
if str(BRIDGE_SOURCE) not in sys.path:
    sys.path.insert(0, str(BRIDGE_SOURCE))

from go2_bridge.physical_completion import (  # noqa: E402
    CALIBRATION_SCHEMA,
    EVIDENCE_DIGEST_DOMAIN,
    EVIDENCE_MANIFEST_SCHEMA,
    MAX_CALIBRATION_BYTES,
    MAX_CALIBRATION_KEY_BYTES,
    MAX_EVIDENCE_FILE_BYTES,
    MAX_EVIDENCE_FILES,
    MAX_EVIDENCE_MANIFEST_BYTES,
    MAX_EVIDENCE_TOTAL_BYTES,
    load_physical_completion_policy,
    verify_physical_completion_evidence_manifest,
)


EVIDENCE_MANIFEST_ENV = "TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH"
SIGN_CONFIRMATION = "I_CONFIRM_CONTROLLED_PHYSICAL_CALIBRATION_EVIDENCE"
_PRIVATE_FILE_MODES = frozenset({0o400, 0o600})
_PRIVATE_DIRECTORY_MODES = frozenset({0o500, 0o700})
_TOKEN = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_IDENTITY = re.compile(r"^sha256:[0-9a-f]{64}$")
_UTC_TIMESTAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_TOP_LEVEL_FIELDS = {
    "schema",
    "template",
    "approved",
    "calibration_id",
    "approved_by",
    "profile",
    "robot_identity",
    "evidence_sha256",
    "approved_at",
    "expires_at",
    "odometry",
    "stationary",
    "tolerances",
    "physical_completion",
    "settle_timeout_s",
    "collection",
    "signature",
}
_MEASUREMENT_FIELDS = {
    "odometry",
    "stationary",
    "tolerances",
    "physical_completion",
    "settle_timeout_s",
    "collection",
}
_DRAFT_TOKEN = "UNSIGNED_DRAFT"
_ZERO_SHA256 = "0" * 64


class CalibrationToolError(ValueError):
    """A local artifact violates the fail-closed calibration workflow."""


def _canonical_json_bytes(payload: Mapping[str, Any]) -> bytes:
    try:
        rendered = json.dumps(
            payload,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise CalibrationToolError(
            "artifact is not canonicalizable ASCII JSON"
        ) from exc
    return (rendered + "\n").encode("ascii")


def _strict_json_object(raw: bytes, *, label: str) -> dict[str, Any]:
    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise CalibrationToolError(f"{label} contains duplicate JSON keys")
            result[key] = value
        return result

    def reject_constant(value: str) -> object:
        raise CalibrationToolError(f"{label} contains invalid constant {value}")

    try:
        payload = json.loads(
            raw.decode("ascii"),
            object_pairs_hook=reject_duplicates,
            parse_constant=reject_constant,
        )
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise CalibrationToolError(f"{label} is not valid ASCII JSON") from exc
    if not isinstance(payload, dict):
        raise CalibrationToolError(f"{label} must be a JSON object")
    return payload


def _reject_parent_references(path: Path, *, label: str) -> None:
    if ".." in path.parts:
        raise CalibrationToolError(f"{label} must not contain path traversal")


def _absolute(path: Path) -> Path:
    expanded = path.expanduser()
    return expanded if expanded.is_absolute() else Path.cwd() / expanded


def _reject_symlink_components(path: Path, *, label: str) -> None:
    absolute = _absolute(path)
    cursor = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        cursor /= part
        if cursor.is_symlink():
            raise CalibrationToolError(f"{label} must not use symlinks: {cursor}")
        if not cursor.exists():
            break


def _require_private_directory(path: Path, *, label: str) -> Path:
    _reject_parent_references(path, label=label)
    _reject_symlink_components(path, label=label)
    absolute = _absolute(path)
    try:
        metadata = absolute.stat(follow_symlinks=False)
    except OSError as exc:
        raise CalibrationToolError(f"{label} does not exist") from exc
    if (
        not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_uid != os.geteuid()
        or stat.S_IMODE(metadata.st_mode) not in _PRIVATE_DIRECTORY_MODES
    ):
        raise CalibrationToolError(
            f"{label} must be a same-UID private directory with mode 0500/0700"
        )
    return absolute.resolve(strict=True)


def _prepare_output_parent(path: Path, *, label: str) -> Path:
    _reject_parent_references(path, label=label)
    absolute = _absolute(path)
    _reject_symlink_components(absolute, label=label)
    try:
        absolute.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError as exc:
        raise CalibrationToolError(f"cannot create private parent for {label}") from exc
    return _require_private_directory(absolute.parent, label=f"{label} parent")


def _file_descriptor(path: Path, *, label: str) -> tuple[int, os.stat_result]:
    _reject_parent_references(path, label=label)
    _reject_symlink_components(path, label=label)
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(_absolute(path), flags)
    except OSError as exc:
        raise CalibrationToolError(f"{label} cannot be opened safely") from exc
    metadata = os.fstat(descriptor)
    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_uid != os.geteuid()
        or stat.S_IMODE(metadata.st_mode) not in _PRIVATE_FILE_MODES
    ):
        os.close(descriptor)
        raise CalibrationToolError(
            f"{label} must be a same-UID regular file with mode 0400/0600"
        )
    return descriptor, metadata


def _read_private_bytes(path: Path, *, label: str, maximum_bytes: int) -> bytes:
    descriptor, before = _file_descriptor(path, label=label)
    try:
        if not 1 <= before.st_size <= maximum_bytes:
            raise CalibrationToolError(
                f"{label} size must be within 1..{maximum_bytes} bytes"
            )
        chunks: list[bytes] = []
        remaining = before.st_size
        while remaining:
            chunk = os.read(descriptor, min(1024 * 1024, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        after = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    raw = b"".join(chunks)
    stable_fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
    if remaining or any(
        getattr(before, field) != getattr(after, field) for field in stable_fields
    ):
        raise CalibrationToolError(f"{label} changed while it was being read")
    return raw


def _load_private_json(path: Path, *, label: str, maximum_bytes: int) -> dict[str, Any]:
    raw = _read_private_bytes(path, label=label, maximum_bytes=maximum_bytes)
    return _strict_json_object(raw, label=label)


def _hash_evidence_file(path: Path) -> tuple[int, str]:
    descriptor, before = _file_descriptor(path, label="evidence file")
    try:
        if not 1 <= before.st_size <= MAX_EVIDENCE_FILE_BYTES:
            raise CalibrationToolError(
                f"evidence file size must be within 1..{MAX_EVIDENCE_FILE_BYTES} bytes"
            )
        digest = hashlib.sha256()
        consumed = 0
        while consumed < before.st_size:
            chunk = os.read(descriptor, min(1024 * 1024, before.st_size - consumed))
            if not chunk:
                break
            digest.update(chunk)
            consumed += len(chunk)
        after = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    stable_fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
    if consumed != before.st_size or any(
        getattr(before, field) != getattr(after, field) for field in stable_fields
    ):
        raise CalibrationToolError("evidence file changed while it was being hashed")
    return consumed, digest.hexdigest()


def _relative_evidence_path(path: Path, *, root: Path) -> str:
    try:
        relative = path.resolve(strict=True).relative_to(root)
    except (OSError, ValueError) as exc:
        raise CalibrationToolError(
            "evidence file must be below manifest.parent"
        ) from exc
    rendered = relative.as_posix()
    pure = PurePosixPath(rendered)
    if (
        not rendered
        or "\\" in rendered
        or pure.is_absolute()
        or pure.as_posix() != rendered
        or any(part in {"", ".", ".."} for part in pure.parts)
    ):
        raise CalibrationToolError("evidence path is not normalized relative POSIX")
    return rendered


def _is_below(candidate: Path, parent: Path) -> bool:
    try:
        candidate.resolve(strict=False).relative_to(parent.resolve(strict=True))
    except (OSError, ValueError):
        return False
    return True


def _directory_files(directory: Path) -> list[Path]:
    root = _require_private_directory(directory, label="evidence directory")
    discovered: list[Path] = []
    for current, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        _require_private_directory(current_path, label="evidence directory")
        for name in sorted(dirnames):
            child = current_path / name
            if child.is_symlink():
                raise CalibrationToolError(
                    f"evidence directory contains symlink: {child}"
                )
            _require_private_directory(child, label="evidence directory")
        for name in sorted(filenames):
            child = current_path / name
            if child.is_symlink():
                raise CalibrationToolError(
                    f"evidence directory contains symlink: {child}"
                )
            discovered.append(child)
    return discovered


def build_evidence_manifest(
    manifest_path: Path,
    *,
    evidence_dir: Path | None = None,
    evidence_files: Sequence[Path] = (),
) -> dict[str, Any]:
    """Hash a closed set of private local files into the canonical manifest."""

    if (evidence_dir is None) == (len(evidence_files) == 0):
        raise CalibrationToolError(
            "supply exactly one of evidence_dir or one-or-more evidence_files"
        )
    root = _prepare_output_parent(manifest_path, label="manifest output")
    manifest_absolute = _absolute(manifest_path)
    if evidence_dir is not None:
        _reject_parent_references(evidence_dir, label="evidence directory")
        directory = _absolute(evidence_dir)
        if _is_below(manifest_absolute, directory):
            raise CalibrationToolError("manifest output must be outside evidence_dir")
        candidates = _directory_files(directory)
    else:
        candidates = []
        for path in evidence_files:
            _reject_parent_references(path, label="evidence file")
            candidates.append(_absolute(path))

    if not 1 <= len(candidates) <= MAX_EVIDENCE_FILES:
        raise CalibrationToolError(
            f"evidence file count must be within 1..{MAX_EVIDENCE_FILES}"
        )
    if len({str(path) for path in candidates}) != len(candidates):
        raise CalibrationToolError("evidence files must be unique")

    entries: list[dict[str, Any]] = []
    total_bytes = 0
    for candidate in candidates:
        relative = _relative_evidence_path(candidate, root=root)
        size_bytes, digest = _hash_evidence_file(candidate)
        total_bytes += size_bytes
        if total_bytes > MAX_EVIDENCE_TOTAL_BYTES:
            raise CalibrationToolError(
                f"evidence total must not exceed {MAX_EVIDENCE_TOTAL_BYTES} bytes"
            )
        entries.append({"path": relative, "size_bytes": size_bytes, "sha256": digest})
    entries.sort(key=lambda item: item["path"])
    if len({entry["path"] for entry in entries}) != len(entries):
        raise CalibrationToolError("normalized evidence paths must be unique")
    canonical = json.dumps(
        {"schema": EVIDENCE_MANIFEST_SCHEMA, "files": entries},
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("ascii")
    bundle_sha256 = hashlib.sha256(EVIDENCE_DIGEST_DOMAIN + canonical).hexdigest()
    return {
        "schema": EVIDENCE_MANIFEST_SCHEMA,
        "files": entries,
        "bundle_sha256": bundle_sha256,
    }


def _exact_object(value: object, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != fields:
        raise CalibrationToolError(f"{label} must contain exactly {sorted(fields)}")
    return value


def _finite(value: object, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CalibrationToolError(f"{label} must be numeric")
    result = float(value)
    if not math.isfinite(result) or not minimum <= result <= maximum:
        raise CalibrationToolError(f"{label} is outside {minimum}..{maximum}")
    return result


def _integer(value: object, label: str, minimum: int, maximum: int) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not minimum <= value <= maximum
    ):
        raise CalibrationToolError(
            f"{label} must be an integer in {minimum}..{maximum}"
        )
    return value


def _token(value: object, label: str) -> str:
    if not isinstance(value, str) or _TOKEN.fullmatch(value) is None:
        raise CalibrationToolError(f"{label} is invalid")
    return value


def validate_measurements(payload: object) -> dict[str, Any]:
    measurements = _exact_object(payload, _MEASUREMENT_FIELDS, "measurements")
    odometry = _exact_object(
        measurements["odometry"],
        {
            "topic",
            "frame_id",
            "child_frame_id",
            "sample_count",
            "sample_max_age_s",
            "translation_error_m",
            "yaw_error_rad",
            "timestamp_alignment_verified",
        },
        "measurements.odometry",
    )
    if odometry["topic"] != "/utlidar/robot_odom":
        raise CalibrationToolError("measurements.odometry.topic is invalid")
    _token(odometry["frame_id"], "measurements.odometry.frame_id")
    _token(odometry["child_frame_id"], "measurements.odometry.child_frame_id")
    _integer(
        odometry["sample_count"], "measurements.odometry.sample_count", 10, 1_000_000
    )
    _finite(
        odometry["sample_max_age_s"],
        "measurements.odometry.sample_max_age_s",
        0.05,
        2.0,
    )
    _finite(
        odometry["translation_error_m"],
        "measurements.odometry.translation_error_m",
        0.0,
        0.1,
    )
    _finite(
        odometry["yaw_error_rad"],
        "measurements.odometry.yaw_error_rad",
        0.0,
        math.radians(5.0),
    )
    if odometry["timestamp_alignment_verified"] is not True:
        raise CalibrationToolError("odometry timestamp alignment must be verified")

    stationary = _exact_object(
        measurements["stationary"],
        {
            "sample_count",
            "min_span_s",
            "linear_speed_max_m_s",
            "angular_speed_max_rad_s",
            "position_drift_max_m",
            "yaw_drift_max_rad",
        },
        "measurements.stationary",
    )
    _integer(stationary["sample_count"], "measurements.stationary.sample_count", 3, 20)
    for field, minimum, maximum in (
        ("min_span_s", 0.2, 5.0),
        ("linear_speed_max_m_s", 0.001, 0.1),
        ("angular_speed_max_rad_s", 0.001, 0.2),
        ("position_drift_max_m", 0.001, 0.1),
        ("yaw_drift_max_rad", 0.001, 0.2),
    ):
        _finite(stationary[field], f"measurements.stationary.{field}", minimum, maximum)

    tolerances = _exact_object(
        measurements["tolerances"],
        {"position_m", "yaw_rad", "scan_yaw_rad", "scan_translation_drift_m"},
        "measurements.tolerances",
    )
    for field, minimum, maximum in (
        ("position_m", 0.005, 0.2),
        ("yaw_rad", 0.005, 0.25),
        ("scan_yaw_rad", 0.01, 0.35),
        ("scan_translation_drift_m", 0.005, 0.2),
    ):
        _finite(tolerances[field], f"measurements.tolerances.{field}", minimum, maximum)

    expected_completion = {
        "telemetry_schema": "tfg.go2.telemetry-status.v1",
        "status_schema": "tfg.go2.command_bridge.status.v1",
        "predicate": "signed_odometry_relative_completion_v1",
        "command_correlation": "exact_command_id_and_signed_envelope_sha256",
        "odometry_terminal_zero_verified": True,
        "stop_evidence_verified": True,
    }
    if measurements["physical_completion"] != expected_completion:
        raise CalibrationToolError("measurements.physical_completion is not verified")
    expected_collection = {
        "kind": "controlled_physical_calibration",
        "operator_present": True,
        "emergency_stop_verified": True,
        "ros_used": True,
        "movement_commanded": True,
        "network_configuration_recorded": True,
    }
    if measurements["collection"] != expected_collection:
        raise CalibrationToolError(
            "measurements.collection is not a controlled physical calibration"
        )
    _finite(
        measurements["settle_timeout_s"], "measurements.settle_timeout_s", 0.5, 15.0
    )
    _canonical_json_bytes(measurements)
    return measurements


def _draft_payload(
    measurements: Mapping[str, Any], evidence_sha256: str
) -> dict[str, Any]:
    return {
        "schema": CALIBRATION_SCHEMA,
        "template": True,
        "approved": False,
        "calibration_id": _DRAFT_TOKEN,
        "approved_by": _DRAFT_TOKEN,
        "profile": _DRAFT_TOKEN,
        "robot_identity": "sha256:" + _ZERO_SHA256,
        "evidence_sha256": evidence_sha256,
        "approved_at": "1970-01-01T00:00:00Z",
        "expires_at": "1970-01-01T00:00:00Z",
        **{field: measurements[field] for field in _MEASUREMENT_FIELDS},
        "signature": {
            "algorithm": "hmac-sha256",
            "key_id": _DRAFT_TOKEN,
            "value": _ZERO_SHA256,
        },
    }


def _atomic_write_private(
    path: Path,
    payload: Mapping[str, Any],
    *,
    replace: bool = False,
) -> Path:
    parent = _prepare_output_parent(path, label="artifact output")
    destination = _absolute(path)
    if destination.suffix != ".json":
        raise CalibrationToolError("artifact output must use a .json suffix")
    if destination.is_symlink():
        raise CalibrationToolError("artifact output must not be a symlink")
    if destination.exists() and not replace:
        raise CalibrationToolError("artifact output exists; use --replace explicitly")
    raw = _canonical_json_bytes(payload)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=parent
    )
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb", closefd=True) as handle:
            descriptor = -1
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        if replace:
            os.replace(temporary, destination)
        else:
            try:
                os.link(temporary, destination, follow_symlinks=False)
            except FileExistsError as exc:
                raise CalibrationToolError(
                    "artifact output appeared concurrently"
                ) from exc
            temporary.unlink()
        os.chmod(destination, 0o600, follow_symlinks=False)
        directory_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        return destination
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        temporary.unlink(missing_ok=True)


def verify_evidence_manifest(
    manifest_path: Path, *, expected_sha256: str | None = None
) -> dict[str, Any]:
    manifest = _load_private_json(
        manifest_path,
        label="evidence manifest",
        maximum_bytes=MAX_EVIDENCE_MANIFEST_BYTES,
    )
    if set(manifest) != {"schema", "files", "bundle_sha256"}:
        raise CalibrationToolError("evidence manifest fields are invalid")
    if _canonical_json_bytes(manifest) != _read_private_bytes(
        manifest_path,
        label="evidence manifest",
        maximum_bytes=MAX_EVIDENCE_MANIFEST_BYTES,
    ):
        raise CalibrationToolError("evidence manifest is not canonical JSON")
    bundle_sha256 = manifest.get("bundle_sha256")
    if not isinstance(bundle_sha256, str) or _SHA256.fullmatch(bundle_sha256) is None:
        raise CalibrationToolError("evidence manifest bundle_sha256 is invalid")
    expected = expected_sha256 or bundle_sha256
    try:
        return dict(
            verify_physical_completion_evidence_manifest(
                _absolute(manifest_path), expected_sha256=expected
            )
        )
    except ValueError as exc:
        raise CalibrationToolError(str(exc)) from exc


def prepare_calibration_evidence(
    *,
    manifest_path: Path,
    draft_path: Path,
    measurements_path: Path,
    evidence_dir: Path | None = None,
    evidence_files: Sequence[Path] = (),
    replace: bool = False,
) -> dict[str, Any]:
    """Create only a manifest and an unapproved, unsigned draft."""

    if _absolute(manifest_path) == _absolute(draft_path):
        raise CalibrationToolError("manifest and draft outputs must differ")
    if evidence_dir is not None and _is_below(
        _absolute(draft_path), _absolute(evidence_dir)
    ):
        raise CalibrationToolError("draft output must be outside evidence_dir")
    measurements = validate_measurements(
        _load_private_json(
            measurements_path,
            label="measurements",
            maximum_bytes=MAX_CALIBRATION_BYTES,
        )
    )
    manifest = build_evidence_manifest(
        manifest_path, evidence_dir=evidence_dir, evidence_files=evidence_files
    )
    draft = _draft_payload(measurements, manifest["bundle_sha256"])
    _atomic_write_private(manifest_path, manifest, replace=replace)
    _atomic_write_private(draft_path, draft, replace=replace)
    return {
        "schema": CALIBRATION_SCHEMA,
        "operation": "prepared_unapproved_draft",
        "approved": False,
        "signed": False,
        "activation_effect": "none",
        "manifest_path": str(_absolute(manifest_path)),
        "draft_path": str(_absolute(draft_path)),
        "evidence_sha256": manifest["bundle_sha256"],
        "file_count": len(manifest["files"]),
    }


def _validate_draft(
    draft: object,
    *,
    measurements: Mapping[str, Any],
    evidence_sha256: str,
) -> None:
    value = _exact_object(draft, _TOP_LEVEL_FIELDS, "calibration draft")
    expected = _draft_payload(measurements, evidence_sha256)
    if value != expected:
        raise CalibrationToolError(
            "calibration draft does not match the unsigned prepared template"
        )


def _parse_utc(value: str, label: str) -> datetime:
    if _UTC_TIMESTAMP.fullmatch(value) is None:
        raise CalibrationToolError(f"{label} must be YYYY-MM-DDTHH:MM:SSZ")
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError as exc:
        raise CalibrationToolError(f"{label} is not a valid UTC timestamp") from exc


def _read_key(path: Path) -> bytes:
    key = _read_private_bytes(
        path,
        label="calibration key",
        maximum_bytes=MAX_CALIBRATION_KEY_BYTES,
    )
    if len(key) < 32:
        raise CalibrationToolError("calibration key must contain at least 32 bytes")
    return key


def _signature_payload(payload: Mapping[str, Any]) -> bytes:
    signed = dict(payload)
    signature = dict(signed["signature"])
    signature.pop("value", None)
    signed["signature"] = signature
    return _canonical_json_bytes(signed).rstrip(b"\n")


@contextmanager
def _manifest_environment(manifest_path: Path) -> Iterator[None]:
    previous = os.environ.get(EVIDENCE_MANIFEST_ENV)
    os.environ[EVIDENCE_MANIFEST_ENV] = str(_absolute(manifest_path))
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(EVIDENCE_MANIFEST_ENV, None)
        else:
            os.environ[EVIDENCE_MANIFEST_ENV] = previous


def _validate_signed_payload_with_loader(
    payload: Mapping[str, Any],
    *,
    key: bytes,
    manifest_path: Path,
    expected_profile: str,
    expected_robot_identity: str,
) -> None:
    parent = _prepare_output_parent(_absolute(manifest_path), label="manifest")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".physical-completion-calibration.", suffix=".json", dir=parent
    )
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb", closefd=True) as handle:
            descriptor = -1
            handle.write(_canonical_json_bytes(payload))
            handle.flush()
            os.fsync(handle.fileno())
        with _manifest_environment(manifest_path):
            load_physical_completion_policy(
                temporary,
                expected_profile=expected_profile,
                expected_robot_identity=expected_robot_identity,
                calibration_key=key,
            )
    except ValueError as exc:
        raise CalibrationToolError(str(exc)) from exc
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        temporary.unlink(missing_ok=True)


def sign_calibration(
    *,
    draft_path: Path,
    manifest_path: Path,
    measurements_path: Path,
    key_path: Path,
    output_path: Path,
    calibration_id: str,
    operator: str,
    profile: str,
    robot_identity: str,
    approved_at: str,
    expires_at: str,
    key_id: str,
    confirmation: str,
    replace: bool = False,
) -> dict[str, Any]:
    """Explicitly approve and sign a prepared calibration."""

    if confirmation != SIGN_CONFIRMATION:
        raise CalibrationToolError(
            "controlled physical calibration confirmation is required"
        )
    _token(calibration_id, "calibration_id")
    _token(operator, "operator")
    _token(key_id, "key_id")
    if profile not in {"micro_lab", "mapped_lab", "full_lab"}:
        raise CalibrationToolError("profile is invalid")
    if _IDENTITY.fullmatch(robot_identity) is None:
        raise CalibrationToolError("robot_identity must be a sha256 pseudonym")
    approved = _parse_utc(approved_at, "approved_at")
    expires = _parse_utc(expires_at, "expires_at")
    if expires <= approved or (expires - approved).total_seconds() > 30 * 24 * 60 * 60:
        raise CalibrationToolError(
            "calibration validity must be positive and at most 30 days"
        )

    measurements = validate_measurements(
        _load_private_json(
            measurements_path,
            label="measurements",
            maximum_bytes=MAX_CALIBRATION_BYTES,
        )
    )
    manifest_result = verify_evidence_manifest(manifest_path)
    evidence_sha256 = str(manifest_result["bundle_sha256"])
    draft = _load_private_json(
        draft_path,
        label="calibration draft",
        maximum_bytes=MAX_CALIBRATION_BYTES,
    )
    _validate_draft(draft, measurements=measurements, evidence_sha256=evidence_sha256)
    key = _read_key(key_path)
    payload: dict[str, Any] = {
        "schema": CALIBRATION_SCHEMA,
        "template": False,
        "approved": True,
        "calibration_id": calibration_id,
        "approved_by": operator,
        "profile": profile,
        "robot_identity": robot_identity,
        "evidence_sha256": evidence_sha256,
        "approved_at": approved_at,
        "expires_at": expires_at,
        **{field: measurements[field] for field in _MEASUREMENT_FIELDS},
        "signature": {
            "algorithm": "hmac-sha256",
            "key_id": key_id,
            "value": "",
        },
    }
    payload["signature"]["value"] = hmac.new(
        key, _signature_payload(payload), hashlib.sha256
    ).hexdigest()
    _validate_signed_payload_with_loader(
        payload,
        key=key,
        manifest_path=manifest_path,
        expected_profile=profile,
        expected_robot_identity=robot_identity,
    )
    destination = _atomic_write_private(output_path, payload, replace=replace)
    return {
        "schema": CALIBRATION_SCHEMA,
        "operation": "signed_explicitly",
        "approved": True,
        "activation_effect": "none",
        "calibration_path": str(destination),
        "calibration_id": calibration_id,
        "evidence_sha256": evidence_sha256,
    }


def verify_calibration(
    *,
    calibration_path: Path,
    manifest_path: Path,
    key_path: Path,
    expected_profile: str,
    expected_robot_identity: str,
) -> dict[str, Any]:
    """Recompute evidence and delegate signed policy validation to the bridge."""

    key = _read_key(key_path)
    try:
        with _manifest_environment(manifest_path):
            policy = load_physical_completion_policy(
                _absolute(calibration_path),
                expected_profile=expected_profile,
                expected_robot_identity=expected_robot_identity,
                calibration_key=key,
            )
        evidence = verify_evidence_manifest(
            manifest_path, expected_sha256=policy.evidence_sha256
        )
    except ValueError as exc:
        raise CalibrationToolError(str(exc)) from exc
    return {
        "schema": CALIBRATION_SCHEMA,
        "operation": "verified_read_only",
        "approved": True,
        "activation_effect": "none",
        "calibration_id": policy.calibration_id,
        "profile": policy.profile,
        "robot_identity": policy.robot_identity,
        "evidence_sha256": evidence["bundle_sha256"],
        "file_count": evidence["file_count"],
        "total_bytes": evidence["total_bytes"],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    prepare = commands.add_parser(
        "prepare", help="write a manifest and unapproved draft"
    )
    sources = prepare.add_mutually_exclusive_group(required=True)
    sources.add_argument("--evidence-dir", type=Path)
    sources.add_argument("--evidence-file", type=Path, action="append")
    prepare.add_argument("--manifest", type=Path, required=True)
    prepare.add_argument("--measurements", type=Path, required=True)
    prepare.add_argument("--draft", type=Path, required=True)
    prepare.add_argument("--replace", action="store_true")

    sign = commands.add_parser(
        "sign", help="explicitly approve and sign a prepared draft"
    )
    sign.add_argument("--draft", type=Path, required=True)
    sign.add_argument("--manifest", type=Path, required=True)
    sign.add_argument("--measurements", type=Path, required=True)
    sign.add_argument("--key-file", type=Path, required=True)
    sign.add_argument("--output", type=Path, required=True)
    sign.add_argument("--calibration-id", required=True)
    sign.add_argument("--operator", required=True)
    sign.add_argument(
        "--profile", choices=("micro_lab", "mapped_lab", "full_lab"), required=True
    )
    sign.add_argument("--robot-identity", required=True)
    sign.add_argument("--approved-at", required=True)
    sign.add_argument("--expires-at", required=True)
    sign.add_argument("--key-id", required=True)
    sign.add_argument(
        "--confirm-controlled-collection", choices=(SIGN_CONFIRMATION,), required=True
    )
    sign.add_argument("--replace", action="store_true")

    verify = commands.add_parser(
        "verify", help="recompute evidence and verify the signed calibration"
    )
    verify.add_argument("--calibration", type=Path, required=True)
    verify.add_argument("--manifest", type=Path, required=True)
    verify.add_argument("--key-file", type=Path, required=True)
    verify.add_argument(
        "--expected-profile",
        choices=("micro_lab", "mapped_lab", "full_lab"),
        required=True,
    )
    verify.add_argument("--expected-robot-identity", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "prepare":
            result = prepare_calibration_evidence(
                manifest_path=args.manifest,
                draft_path=args.draft,
                measurements_path=args.measurements,
                evidence_dir=args.evidence_dir,
                evidence_files=args.evidence_file or (),
                replace=args.replace,
            )
        elif args.command == "sign":
            result = sign_calibration(
                draft_path=args.draft,
                manifest_path=args.manifest,
                measurements_path=args.measurements,
                key_path=args.key_file,
                output_path=args.output,
                calibration_id=args.calibration_id,
                operator=args.operator,
                profile=args.profile,
                robot_identity=args.robot_identity,
                approved_at=args.approved_at,
                expires_at=args.expires_at,
                key_id=args.key_id,
                confirmation=args.confirm_controlled_collection,
                replace=args.replace,
            )
        else:
            result = verify_calibration(
                calibration_path=args.calibration,
                manifest_path=args.manifest,
                key_path=args.key_file,
                expected_profile=args.expected_profile,
                expected_robot_identity=args.expected_robot_identity,
            )
    except (CalibrationToolError, OSError, ValueError, KeyError) as exc:
        print(
            json.dumps(
                {"schema": CALIBRATION_SCHEMA, "ok": False, "error": str(exc)},
                sort_keys=True,
            ),
            file=sys.stderr,
        )
        return 2
    print(json.dumps({"ok": True, **result}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

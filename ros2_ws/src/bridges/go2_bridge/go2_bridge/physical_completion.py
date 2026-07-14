"""Authenticated relative-motion completion predicates for the physical Go2."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
from pathlib import PurePosixPath
import re
import stat
import threading
import time
from typing import Callable, Mapping


CALIBRATION_SCHEMA = "tfg.go2.physical-completion-odometry-calibration.v1"
COMPLETION_PREDICATE = "signed_odometry_relative_completion_v1"
PHYSICAL_STATUS_SCHEMA = "tfg.go2.command_bridge.status.v1"
TELEMETRY_STATUS_SCHEMA = "tfg.go2.telemetry-status.v1"
COMMAND_CORRELATION = "exact_command_id_and_signed_envelope_sha256"
MAX_TELEMETRY_MESSAGE_BYTES = 256 * 1024
MAX_CALIBRATION_BYTES = 64 * 1024
MAX_CALIBRATION_KEY_BYTES = 4096
EVIDENCE_MANIFEST_SCHEMA = "tfg.go2.physical-completion-evidence-manifest.v1"
EVIDENCE_DIGEST_DOMAIN = b"TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_V1\0"
MAX_EVIDENCE_MANIFEST_BYTES = 1024 * 1024
MAX_EVIDENCE_FILES = 256
MAX_EVIDENCE_FILE_BYTES = 10 * 1024 * 1024
MAX_EVIDENCE_TOTAL_BYTES = 100 * 1024 * 1024
_TOKEN = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_IDENTITY = re.compile(r"^sha256:[0-9a-f]{64}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_UTC_TIMESTAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")


class PhysicalCompletionError(RuntimeError):
    """The physical command has no trustworthy terminal evidence."""


def _finite(
    value: object,
    field: str,
    *,
    minimum: float,
    maximum: float,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be numeric")
    parsed = float(value)
    if not math.isfinite(parsed) or not minimum <= parsed <= maximum:
        raise ValueError(f"{field} is outside the accepted range")
    return parsed


def _integer(
    value: object,
    field: str,
    *,
    minimum: int,
    maximum: int,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer")
    if not minimum <= value <= maximum:
        raise ValueError(f"{field} is outside the accepted range")
    return value


def _token(value: object, field: str) -> str:
    if not isinstance(value, str) or not _TOKEN.fullmatch(value):
        raise ValueError(f"{field} is invalid")
    return value


def _strict_json_object(raw: bytes, *, label: str) -> dict[str, object]:
    def reject_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"{label} contains duplicate JSON keys")
            result[key] = value
        return result

    def reject_constant(value: str) -> object:
        raise ValueError(f"{label} contains invalid JSON constant {value}")

    try:
        payload = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=reject_duplicates,
            parse_constant=reject_constant,
        )
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label} is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"{label} must be a JSON object")
    return payload


def _read_private_file(
    path: Path,
    *,
    label: str,
    maximum_bytes: int,
) -> bytes:
    expanded = path.expanduser()
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(expanded, flags)
    except OSError as exc:
        raise ValueError(f"{label} cannot be opened safely") from exc
    try:
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_uid != os.geteuid()
            or stat.S_IMODE(metadata.st_mode) & 0o077
            or metadata.st_size < 1
            or metadata.st_size > maximum_bytes
        ):
            raise ValueError(
                f"{label} must be a same-UID private regular file with mode 0400/0600"
            )
        raw = os.read(descriptor, maximum_bytes + 1)
    finally:
        os.close(descriptor)
    if len(raw) != metadata.st_size:
        raise ValueError(f"{label} changed while it was being read")
    return raw


def load_physical_completion_calibration_key(
    environment: Mapping[str, str] | None = None,
) -> bytes:
    env = os.environ if environment is None else environment
    raw_path = str(
        env.get("TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_KEY_FILE", "")
    ).strip()
    if not raw_path:
        raise ValueError("TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_KEY_FILE is required")
    key = _read_private_file(
        Path(raw_path),
        label="physical completion calibration key",
        maximum_bytes=MAX_CALIBRATION_KEY_BYTES,
    )
    if len(key) < 32:
        raise ValueError(
            "physical completion calibration key must contain at least 32 bytes"
        )
    return key


def _utc_timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str) or _UTC_TIMESTAMP.fullmatch(value) is None:
        raise ValueError(f"{field} must be canonical UTC with second precision")
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError as exc:
        raise ValueError(f"{field} is not a valid UTC timestamp") from exc


def _canonical_calibration_signature_payload(payload: Mapping[str, object]) -> bytes:
    signed = dict(payload)
    signature = signed.get("signature")
    if not isinstance(signature, dict):
        raise ValueError("physical completion calibration signature is invalid")
    signature_without_value = dict(signature)
    signature_without_value.pop("value", None)
    signed["signature"] = signature_without_value
    try:
        return json.dumps(
            signed,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("ascii")
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "physical completion calibration is not canonicalizable"
        ) from exc


def physical_completion_evidence_digest(
    files: list[dict[str, object]],
) -> str:
    try:
        canonical = json.dumps(
            {"schema": EVIDENCE_MANIFEST_SCHEMA, "files": files},
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("ascii")
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "physical completion evidence manifest is not canonicalizable"
        ) from exc
    return hashlib.sha256(EVIDENCE_DIGEST_DOMAIN + canonical).hexdigest()


def verify_physical_completion_evidence_manifest(
    path: Path,
    *,
    expected_sha256: str,
) -> dict[str, object]:
    if _SHA256.fullmatch(expected_sha256) is None:
        raise ValueError("physical completion evidence digest is invalid")
    raw = _read_private_file(
        path,
        label="physical completion evidence manifest",
        maximum_bytes=MAX_EVIDENCE_MANIFEST_BYTES,
    )
    manifest = _strict_json_object(raw, label="physical completion evidence manifest")
    if set(manifest) != {"schema", "files", "bundle_sha256"}:
        raise ValueError("physical completion evidence manifest fields are invalid")
    if manifest.get("schema") != EVIDENCE_MANIFEST_SCHEMA:
        raise ValueError("physical completion evidence manifest schema is invalid")
    bundle_sha256 = manifest.get("bundle_sha256")
    if not isinstance(bundle_sha256, str) or _SHA256.fullmatch(bundle_sha256) is None:
        raise ValueError("physical completion evidence bundle digest is invalid")
    files = manifest.get("files")
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_EVIDENCE_FILES:
        raise ValueError("physical completion evidence file list is invalid")

    root = path.expanduser().resolve().parent
    normalized: list[dict[str, object]] = []
    total_bytes = 0
    previous_path: str | None = None
    for entry in files:
        if not isinstance(entry, dict) or set(entry) != {
            "path",
            "size_bytes",
            "sha256",
        }:
            raise ValueError("physical completion evidence file entry is invalid")
        relative = entry.get("path")
        size_bytes = entry.get("size_bytes")
        digest = entry.get("sha256")
        if not isinstance(relative, str) or not relative or "\\" in relative:
            raise ValueError("physical completion evidence path is invalid")
        pure_path = PurePosixPath(relative)
        if (
            pure_path.is_absolute()
            or pure_path.as_posix() != relative
            or any(part in {"", ".", ".."} for part in pure_path.parts)
        ):
            raise ValueError("physical completion evidence path is invalid")
        if previous_path is not None and relative <= previous_path:
            raise ValueError(
                "physical completion evidence paths must be unique and sorted"
            )
        previous_path = relative
        if (
            isinstance(size_bytes, bool)
            or not isinstance(size_bytes, int)
            or not 1 <= size_bytes <= MAX_EVIDENCE_FILE_BYTES
            or not isinstance(digest, str)
            or _SHA256.fullmatch(digest) is None
        ):
            raise ValueError("physical completion evidence file metadata is invalid")

        candidate = root.joinpath(*pure_path.parts)
        cursor = root
        for part in pure_path.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                raise ValueError(
                    "physical completion evidence paths must not use symlinks"
                )
        try:
            resolved_candidate = candidate.resolve(strict=True)
            resolved_candidate.relative_to(root)
        except (OSError, ValueError) as exc:
            raise ValueError(
                "physical completion evidence path escapes its bundle"
            ) from exc
        content = _read_private_file(
            resolved_candidate,
            label="physical completion evidence file",
            maximum_bytes=MAX_EVIDENCE_FILE_BYTES,
        )
        if len(content) != size_bytes or hashlib.sha256(content).hexdigest() != digest:
            raise ValueError("physical completion evidence file integrity mismatch")
        total_bytes += size_bytes
        if total_bytes > MAX_EVIDENCE_TOTAL_BYTES:
            raise ValueError("physical completion evidence bundle is too large")
        normalized.append(
            {"path": relative, "size_bytes": size_bytes, "sha256": digest}
        )

    recomputed = physical_completion_evidence_digest(normalized)
    if not hmac.compare_digest(bundle_sha256, recomputed):
        raise ValueError("physical completion evidence manifest digest mismatch")
    if not hmac.compare_digest(expected_sha256, recomputed):
        raise ValueError(
            "physical completion calibration is not bound to this evidence"
        )
    return {
        "schema": EVIDENCE_MANIFEST_SCHEMA,
        "bundle_sha256": recomputed,
        "file_count": len(normalized),
        "total_bytes": total_bytes,
    }


@dataclass(frozen=True)
class PhysicalCompletionPolicy:
    calibration_id: str
    profile: str
    robot_identity: str
    evidence_sha256: str
    frame_id: str
    child_frame_id: str
    sample_max_age_s: float
    stationary_sample_count: int
    stationary_min_span_s: float
    linear_speed_max_m_s: float
    angular_speed_max_rad_s: float
    stationary_position_drift_max_m: float
    stationary_yaw_drift_max_rad: float
    position_tolerance_m: float
    yaw_tolerance_rad: float
    scan_yaw_tolerance_rad: float
    scan_translation_drift_max_m: float
    settle_timeout_s: float


def load_physical_completion_policy(
    path: Path,
    *,
    expected_profile: str,
    expected_robot_identity: str | None = None,
    calibration_key: bytes | None = None,
    evidence_manifest_path: Path | None = None,
    now: datetime | None = None,
) -> PhysicalCompletionPolicy:
    """Load the one signed, expiring, robot-bound completion calibration."""

    raw = _read_private_file(
        path,
        label="physical completion calibration",
        maximum_bytes=MAX_CALIBRATION_BYTES,
    )
    payload = _strict_json_object(raw, label="physical completion calibration")
    if not isinstance(payload, dict) or set(payload) != {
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
    }:
        raise ValueError("physical completion calibration fields are invalid")
    if (
        payload.get("schema") != CALIBRATION_SCHEMA
        or payload.get("template") is not False
        or payload.get("approved") is not True
    ):
        raise ValueError("physical completion calibration is not approved")
    _token(payload.get("approved_by"), "approved_by")
    profile = _token(payload.get("profile"), "profile")
    if profile not in {"micro_lab", "mapped_lab", "full_lab"}:
        raise ValueError("physical completion calibration profile is invalid")
    if profile != expected_profile:
        raise ValueError("physical completion calibration profile mismatch")
    robot_identity = payload.get("robot_identity")
    if not isinstance(robot_identity, str) or not _IDENTITY.fullmatch(robot_identity):
        raise ValueError("physical completion robot identity is invalid")
    if (
        expected_robot_identity is not None
        and robot_identity != expected_robot_identity
    ):
        raise ValueError("physical completion robot identity mismatch")
    evidence_sha256 = payload.get("evidence_sha256")
    if not isinstance(evidence_sha256, str) or not _SHA256.fullmatch(evidence_sha256):
        raise ValueError("physical completion evidence digest is invalid")

    approved_at = _utc_timestamp(payload.get("approved_at"), "approved_at")
    expires_at = _utc_timestamp(payload.get("expires_at"), "expires_at")
    reference_time = now or datetime.now(timezone.utc)
    if reference_time.tzinfo is None or reference_time.utcoffset() is None:
        raise ValueError("physical completion validation clock must be timezone-aware")
    reference_time = reference_time.astimezone(timezone.utc)
    if approved_at > reference_time + timedelta(seconds=5):
        raise ValueError("physical completion calibration is dated in the future")
    if expires_at <= reference_time:
        raise ValueError("physical completion calibration has expired")
    if expires_at <= approved_at or expires_at - approved_at > timedelta(days=30):
        raise ValueError("physical completion calibration validity window is invalid")

    odometry = payload.get("odometry")
    stationary = payload.get("stationary")
    tolerances = payload.get("tolerances")
    if not isinstance(odometry, dict) or set(odometry) != {
        "topic",
        "frame_id",
        "child_frame_id",
        "sample_count",
        "sample_max_age_s",
        "translation_error_m",
        "yaw_error_rad",
        "timestamp_alignment_verified",
    }:
        raise ValueError("physical completion odometry policy is invalid")
    if not isinstance(stationary, dict) or set(stationary) != {
        "sample_count",
        "min_span_s",
        "linear_speed_max_m_s",
        "angular_speed_max_rad_s",
        "position_drift_max_m",
        "yaw_drift_max_rad",
    }:
        raise ValueError("physical completion stationary policy is invalid")
    if not isinstance(tolerances, dict) or set(tolerances) != {
        "position_m",
        "yaw_rad",
        "scan_yaw_rad",
        "scan_translation_drift_m",
    }:
        raise ValueError("physical completion tolerances are invalid")

    if odometry.get("topic") != "/utlidar/robot_odom":
        raise ValueError("physical completion odometry topic is invalid")
    _integer(
        odometry.get("sample_count"),
        "odometry.sample_count",
        minimum=10,
        maximum=1_000_000,
    )
    _finite(
        odometry.get("translation_error_m"),
        "odometry.translation_error_m",
        minimum=0.0,
        maximum=0.1,
    )
    _finite(
        odometry.get("yaw_error_rad"),
        "odometry.yaw_error_rad",
        minimum=0.0,
        maximum=math.radians(5.0),
    )
    if odometry.get("timestamp_alignment_verified") is not True:
        raise ValueError("physical completion timestamp alignment is not verified")

    completion = payload.get("physical_completion")
    if not isinstance(completion, dict) or completion != {
        "telemetry_schema": TELEMETRY_STATUS_SCHEMA,
        "status_schema": PHYSICAL_STATUS_SCHEMA,
        "predicate": COMPLETION_PREDICATE,
        "command_correlation": COMMAND_CORRELATION,
        "odometry_terminal_zero_verified": True,
        "stop_evidence_verified": True,
    }:
        raise ValueError("physical completion evidence contract is invalid")

    collection = payload.get("collection")
    if not isinstance(collection, dict) or collection != {
        "kind": "controlled_physical_calibration",
        "operator_present": True,
        "emergency_stop_verified": True,
        "ros_used": True,
        "movement_commanded": True,
        "network_configuration_recorded": True,
    }:
        raise ValueError("physical completion calibration collection is invalid")

    signature = payload.get("signature")
    if not isinstance(signature, dict) or set(signature) != {
        "algorithm",
        "key_id",
        "value",
    }:
        raise ValueError("physical completion calibration signature is invalid")
    if signature.get("algorithm") != "hmac-sha256":
        raise ValueError(
            "physical completion calibration signature algorithm is invalid"
        )
    _token(signature.get("key_id"), "signature.key_id")
    signature_value = signature.get("value")
    if (
        not isinstance(signature_value, str)
        or _SHA256.fullmatch(signature_value) is None
    ):
        raise ValueError("physical completion calibration signature value is invalid")
    key = calibration_key or load_physical_completion_calibration_key()
    if not isinstance(key, bytes) or len(key) < 32:
        raise ValueError("physical completion calibration key is invalid")
    expected_signature = hmac.new(
        key,
        _canonical_calibration_signature_payload(payload),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(signature_value, expected_signature):
        raise ValueError("physical completion calibration signature mismatch")

    manifest_path = evidence_manifest_path
    if manifest_path is None:
        raw_manifest_path = os.environ.get(
            "TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH", ""
        ).strip()
        if not raw_manifest_path:
            raise ValueError(
                "TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH is required"
            )
        manifest_path = Path(raw_manifest_path)
    verify_physical_completion_evidence_manifest(
        manifest_path,
        expected_sha256=evidence_sha256,
    )

    return PhysicalCompletionPolicy(
        calibration_id=_token(payload.get("calibration_id"), "calibration_id"),
        profile=profile,
        robot_identity=robot_identity,
        evidence_sha256=evidence_sha256,
        frame_id=_token(odometry.get("frame_id"), "odometry.frame_id"),
        child_frame_id=_token(
            odometry.get("child_frame_id"), "odometry.child_frame_id"
        ),
        sample_max_age_s=_finite(
            odometry.get("sample_max_age_s"),
            "odometry.sample_max_age_s",
            minimum=0.05,
            maximum=2.0,
        ),
        stationary_sample_count=_integer(
            stationary.get("sample_count"),
            "stationary.sample_count",
            minimum=3,
            maximum=20,
        ),
        stationary_min_span_s=_finite(
            stationary.get("min_span_s"),
            "stationary.min_span_s",
            minimum=0.2,
            maximum=5.0,
        ),
        linear_speed_max_m_s=_finite(
            stationary.get("linear_speed_max_m_s"),
            "stationary.linear_speed_max_m_s",
            minimum=0.001,
            maximum=0.1,
        ),
        angular_speed_max_rad_s=_finite(
            stationary.get("angular_speed_max_rad_s"),
            "stationary.angular_speed_max_rad_s",
            minimum=0.001,
            maximum=0.2,
        ),
        stationary_position_drift_max_m=_finite(
            stationary.get("position_drift_max_m"),
            "stationary.position_drift_max_m",
            minimum=0.001,
            maximum=0.1,
        ),
        stationary_yaw_drift_max_rad=_finite(
            stationary.get("yaw_drift_max_rad"),
            "stationary.yaw_drift_max_rad",
            minimum=0.001,
            maximum=0.2,
        ),
        position_tolerance_m=_finite(
            tolerances.get("position_m"),
            "tolerances.position_m",
            minimum=0.005,
            maximum=0.2,
        ),
        yaw_tolerance_rad=_finite(
            tolerances.get("yaw_rad"),
            "tolerances.yaw_rad",
            minimum=0.005,
            maximum=0.25,
        ),
        scan_yaw_tolerance_rad=_finite(
            tolerances.get("scan_yaw_rad"),
            "tolerances.scan_yaw_rad",
            minimum=0.01,
            maximum=0.35,
        ),
        scan_translation_drift_max_m=_finite(
            tolerances.get("scan_translation_drift_m"),
            "tolerances.scan_translation_drift_m",
            minimum=0.005,
            maximum=0.2,
        ),
        settle_timeout_s=_finite(
            payload.get("settle_timeout_s"),
            "settle_timeout_s",
            minimum=0.5,
            maximum=15.0,
        ),
    )


@dataclass(frozen=True)
class AuthenticatedOdometrySample:
    authority_sequence: int
    generated_at_ns: int
    source_stamp_ns: int
    frame_id: str
    child_frame_id: str
    x_m: float
    y_m: float
    yaw_rad: float
    linear_x_m_s: float
    linear_y_m_s: float
    angular_z_rad_s: float
    received_monotonic_s: float


def _parse_sample(
    payload: Mapping[str, object],
    identity: Mapping[str, object],
    *,
    received_monotonic_s: float,
    sample_max_age_s: float,
) -> AuthenticatedOdometrySample:
    if payload.get("schema") != "tfg.go2.telemetry-status.v1":
        raise ValueError("telemetry status schema is invalid")
    sample = payload.get("odometry_sample")
    if not isinstance(sample, dict) or set(sample) != {
        "source_stamp_ns",
        "frame_id",
        "child_frame_id",
        "x_m",
        "y_m",
        "quaternion_xyzw",
        "yaw_rad",
        "linear_x_m_s",
        "linear_y_m_s",
        "angular_z_rad_s",
        "pose_covariance_diagonal",
        "twist_covariance_diagonal",
    }:
        raise ValueError("signed odometry sample fields are invalid")
    sources = payload.get("sources")
    odometry = sources.get("odometry") if isinstance(sources, dict) else None
    source = odometry.get("source") if isinstance(odometry, dict) else None
    if (
        not isinstance(odometry, dict)
        or odometry.get("ready") is not True
        or not isinstance(source, dict)
        or source.get("freshness") != "fresh"
        or source.get("stamp_ns") != sample.get("source_stamp_ns")
    ):
        raise ValueError("signed odometry sample is not bound to a fresh source")
    generated_at_ns = _integer(
        payload.get("generated_at_ns"),
        "generated_at_ns",
        minimum=1,
        maximum=2**63 - 1,
    )
    sequence = _integer(
        identity.get("sequence"),
        "authority.sequence",
        minimum=1,
        maximum=2**63 - 1,
    )
    if identity.get("generated_at_ns") != generated_at_ns:
        raise ValueError("telemetry authority timestamp mismatch")
    source_stamp_ns = _integer(
        sample.get("source_stamp_ns"),
        "odometry_sample.source_stamp_ns",
        minimum=1,
        maximum=2**63 - 1,
    )
    signed_source_age_ns = generated_at_ns - source_stamp_ns
    if signed_source_age_ns > int(sample_max_age_s * 1_000_000_000):
        raise ValueError("signed odometry source stamp is stale")
    if signed_source_age_ns < -100_000_000:
        raise ValueError("signed odometry source stamp is in the future")
    quaternion = sample.get("quaternion_xyzw")
    if not isinstance(quaternion, list) or len(quaternion) != 4:
        raise ValueError("odometry quaternion is invalid")
    parsed_quaternion = [
        _finite(value, "odometry quaternion", minimum=-1.0, maximum=1.0)
        for value in quaternion
    ]
    if not 0.99 <= math.sqrt(sum(value * value for value in parsed_quaternion)) <= 1.01:
        raise ValueError("odometry quaternion is not normalized")
    for name in ("pose_covariance_diagonal", "twist_covariance_diagonal"):
        covariance = sample.get(name)
        if not isinstance(covariance, list) or len(covariance) != 6:
            raise ValueError(f"{name} is invalid")
        for value in covariance:
            _finite(value, name, minimum=-1.0, maximum=1_000_000.0)
    return AuthenticatedOdometrySample(
        authority_sequence=sequence,
        generated_at_ns=generated_at_ns,
        source_stamp_ns=source_stamp_ns,
        frame_id=_token(sample.get("frame_id"), "odometry_sample.frame_id"),
        child_frame_id=_token(
            sample.get("child_frame_id"), "odometry_sample.child_frame_id"
        ),
        x_m=_finite(
            sample.get("x_m"), "odometry_sample.x_m", minimum=-1e6, maximum=1e6
        ),
        y_m=_finite(
            sample.get("y_m"), "odometry_sample.y_m", minimum=-1e6, maximum=1e6
        ),
        yaw_rad=_finite(
            sample.get("yaw_rad"),
            "odometry_sample.yaw_rad",
            minimum=-math.pi,
            maximum=math.pi,
        ),
        linear_x_m_s=_finite(
            sample.get("linear_x_m_s"),
            "odometry_sample.linear_x_m_s",
            minimum=-20.0,
            maximum=20.0,
        ),
        linear_y_m_s=_finite(
            sample.get("linear_y_m_s"),
            "odometry_sample.linear_y_m_s",
            minimum=-20.0,
            maximum=20.0,
        ),
        angular_z_rad_s=_finite(
            sample.get("angular_z_rad_s"),
            "odometry_sample.angular_z_rad_s",
            minimum=-20.0,
            maximum=20.0,
        ),
        received_monotonic_s=received_monotonic_s,
    )


def _wrapped_delta(current: float, previous: float) -> float:
    return (current - previous + math.pi) % (2.0 * math.pi) - math.pi


class AuthenticatedOdometryCompletion:
    """Bounded sample store and relative-motion completion evaluator."""

    def __init__(
        self,
        *,
        verifier: object,
        policy: PhysicalCompletionPolicy,
        monotonic: Callable[[], float] | None = None,
        sequence_replay_guard: Callable[[int], None] | None = None,
        max_samples: int = 512,
    ) -> None:
        if not 32 <= max_samples <= 4096:
            raise ValueError("max_samples must be in 32..4096")
        self._verifier = verifier
        self.policy = policy
        self._monotonic = monotonic or time.monotonic
        self._sequence_replay_guard = sequence_replay_guard
        self._samples: deque[AuthenticatedOdometrySample] = deque(maxlen=max_samples)
        self._sequence_high_water = 0
        self._source_stamp_high_water = 0
        self._condition = threading.Condition()
        self.last_error: str | None = None

    def update_raw(self, raw_message: str) -> bool:
        if len(raw_message.encode("utf-8")) > MAX_TELEMETRY_MESSAGE_BYTES:
            self.last_error = "telemetry message exceeds byte limit"
            return False
        try:
            payload = json.loads(raw_message)
            if not isinstance(payload, dict):
                raise ValueError("telemetry payload must be an object")
            verify = getattr(self._verifier, "verify", None)
            if not callable(verify):
                raise ValueError("telemetry verifier is unavailable")
            identity = verify(payload)
            if not isinstance(identity, Mapping):
                raise ValueError("telemetry verifier returned invalid identity")
            sample = _parse_sample(
                payload,
                identity,
                received_monotonic_s=self._monotonic(),
                sample_max_age_s=self.policy.sample_max_age_s,
            )
            if (
                sample.frame_id != self.policy.frame_id
                or sample.child_frame_id != self.policy.child_frame_id
            ):
                raise ValueError("odometry frames do not match calibration")
            with self._condition:
                if sample.authority_sequence <= self._sequence_high_water:
                    raise ValueError("telemetry authority sequence replay")
                if self._sequence_replay_guard is not None:
                    self._sequence_replay_guard(sample.authority_sequence)
                self._sequence_high_water = sample.authority_sequence
                if sample.source_stamp_ns <= self._source_stamp_high_water:
                    raise ValueError("odometry source stamp did not advance")
                self._source_stamp_high_water = sample.source_stamp_ns
                self._samples.append(sample)
                self.last_error = None
                self._condition.notify_all()
            return True
        except (json.JSONDecodeError, TypeError, ValueError, RuntimeError) as exc:
            self.last_error = str(exc)
            return False

    def begin(self, item: object) -> AuthenticatedOdometrySample:
        command = getattr(item, "command", None)
        if command is None or bool(getattr(command, "is_stop", False)):
            raise PhysicalCompletionError(
                "relative completion requires a non-stop command"
            )
        envelope = getattr(item, "authority_envelope", None)
        routing = envelope.get("vendor_routing") if isinstance(envelope, dict) else None
        approval = (
            routing.get("command_set_approval") if isinstance(routing, dict) else None
        )
        robot = approval.get("robot") if isinstance(approval, dict) else None
        if (
            not isinstance(robot, dict)
            or robot.get("identity") != self.policy.robot_identity
        ):
            raise PhysicalCompletionError(
                "physical completion calibration is not bound to the approved robot"
            )
        with self._condition:
            if not self._samples:
                raise PhysicalCompletionError(
                    "fresh authenticated odometry is unavailable"
                )
            baseline = self._samples[-1]
        age_s = self._monotonic() - baseline.received_monotonic_s
        if age_s < 0.0 or age_s > self.policy.sample_max_age_s:
            raise PhysicalCompletionError("authenticated odometry baseline is stale")
        return baseline

    def wait(
        self,
        item: object,
        baseline: AuthenticatedOdometrySample,
    ) -> dict[str, object]:
        deadline = self._monotonic() + self.policy.settle_timeout_s
        while True:
            interrupt = getattr(item, "interrupt", None)
            if interrupt is not None and bool(interrupt.is_set()):
                raise PhysicalCompletionError(
                    "physical completion canceled by StopMove"
                )
            with self._condition:
                samples = [
                    sample
                    for sample in self._samples
                    if sample.authority_sequence > baseline.authority_sequence
                ]
                evidence = self._evaluate(item, baseline, samples)
                if evidence is not None:
                    return evidence
                remaining = deadline - self._monotonic()
                if remaining <= 0.0:
                    break
                self._condition.wait(min(0.1, remaining))
        raise PhysicalCompletionError(
            "authenticated odometry did not prove target and stationary completion"
        )

    def _evaluate(
        self,
        item: object,
        baseline: AuthenticatedOdometrySample,
        samples: list[AuthenticatedOdometrySample],
    ) -> dict[str, object] | None:
        count = self.policy.stationary_sample_count
        if len(samples) < count:
            return None
        if any(
            sample.frame_id != baseline.frame_id
            or sample.child_frame_id != baseline.child_frame_id
            for sample in samples
        ):
            return None
        stationary = samples[-count:]
        span_s = (
            stationary[-1].source_stamp_ns - stationary[0].source_stamp_ns
        ) / 1_000_000_000
        if span_s < self.policy.stationary_min_span_s:
            return None
        if any(
            math.hypot(sample.linear_x_m_s, sample.linear_y_m_s)
            > self.policy.linear_speed_max_m_s
            or abs(sample.angular_z_rad_s) > self.policy.angular_speed_max_rad_s
            for sample in stationary
        ):
            return None
        stationary_position_drift = math.hypot(
            stationary[-1].x_m - stationary[0].x_m,
            stationary[-1].y_m - stationary[0].y_m,
        )
        stationary_yaw_drift = abs(
            _wrapped_delta(stationary[-1].yaw_rad, stationary[0].yaw_rad)
        )
        if (
            stationary_position_drift > self.policy.stationary_position_drift_max_m
            or stationary_yaw_drift > self.policy.stationary_yaw_drift_max_rad
        ):
            return None

        series = [baseline, *samples]
        accumulated_yaw = sum(
            _wrapped_delta(current.yaw_rad, previous.yaw_rad)
            for previous, current in zip(series, series[1:])
        )
        final = samples[-1]
        world_dx = final.x_m - baseline.x_m
        world_dy = final.y_m - baseline.y_m
        cosine = math.cos(baseline.yaw_rad)
        sine = math.sin(baseline.yaw_rad)
        body_dx = cosine * world_dx + sine * world_dy
        body_dy = -sine * world_dx + cosine * world_dy

        command = getattr(item, "command", None)
        parameters = getattr(command, "parameters", None)
        if not isinstance(parameters, dict):
            raise PhysicalCompletionError("physical command parameters are unavailable")
        scan_target = parameters.get("total_yaw_rad")
        if isinstance(scan_target, (int, float)) and not isinstance(scan_target, bool):
            target_yaw = float(scan_target)
            target_met = (
                abs(accumulated_yaw - target_yaw) <= self.policy.scan_yaw_tolerance_rad
                and math.hypot(world_dx, world_dy)
                <= self.policy.scan_translation_drift_max_m
            )
            command_kind = "scan_360"
        else:
            target_dx = float(parameters.get("dx_m", 0.0))
            target_dy = float(parameters.get("dy_m", 0.0))
            target_yaw = float(parameters.get("dyaw_rad", 0.0))
            target_met = (
                abs(body_dx - target_dx) <= self.policy.position_tolerance_m
                and abs(body_dy - target_dy) <= self.policy.position_tolerance_m
                and abs(accumulated_yaw - target_yaw) <= self.policy.yaw_tolerance_rad
            )
            command_kind = "relative_move"
        if not target_met:
            return None
        command_id = str(getattr(item, "command_id", "") or "")
        return {
            "predicate": COMPLETION_PREDICATE,
            "command_id": command_id,
            "command_kind": command_kind,
            "calibration_id": self.policy.calibration_id,
            "calibration_evidence_sha256": self.policy.evidence_sha256,
            "robot_identity": self.policy.robot_identity,
            "authority_sequence_start": baseline.authority_sequence,
            "authority_sequence_end": final.authority_sequence,
            "source_stamp_start_ns": baseline.source_stamp_ns,
            "source_stamp_end_ns": final.source_stamp_ns,
            "frame_id": final.frame_id,
            "child_frame_id": final.child_frame_id,
            "observed_body_dx_m": round(body_dx, 6),
            "observed_body_dy_m": round(body_dy, 6),
            "observed_accumulated_yaw_rad": round(accumulated_yaw, 6),
            "stationary_sample_count": count,
            "stationary_span_s": round(span_s, 6),
            "stationary_position_drift_m": round(stationary_position_drift, 6),
            "stationary_yaw_drift_rad": round(stationary_yaw_drift, 6),
        }

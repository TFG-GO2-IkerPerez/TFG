"""Capture raw laboratory images for the local YOLO26 dataset pipeline.

The tool is intentionally read-only with respect to robot control. A ROS source
creates one ``sensor_msgs/msg/Image`` subscription and never publishes, calls a
service, or sends an action. A directory source only reads image files. Captures
are rate/duration bounded, staged atomically and accompanied by provenance
hashes. Every captured frame is private diagnostic evidence: an RGB image can
contain a person even when ``person`` is not a target class. The tool never
authorizes sharing or external use. Capturing ``person`` as a target class
requires an explicit consent record.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

import yaml

CAPTURE_SCHEMA = "tfg.yolo26.lab-capture.v1"
SESSION_SCHEMA = "tfg.yolo26.capture-session.v1"
CONSENT_SCHEMA = "tfg.yolo26.person-consent.v1"
CANONICAL_CLASSES = (
    "person",
    "bottle",
    "cup",
    "backpack",
    "chair",
    "ball",
    "box",
    "button",
    "cone",
)
IMAGE_SUFFIXES = {
    ".bmp",
    ".jpeg",
    ".jpg",
    ".png",
    ".ppm",
    ".pgm",
    ".tif",
    ".tiff",
    ".webp",
}
DEFAULT_FPS = 2.0
DEFAULT_DURATION_SECONDS = 60.0
MAX_FPS = 30.0
MAX_DURATION_SECONDS = 3600.0
MAX_FRAMES = 50000
_SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
_FORBIDDEN_TOPIC_TOKENS = ("cmd_vel", "command", "control", "action", "trajectory")
QOS_RELIABILITY_CHOICES = {"auto", "reliable", "best_effort"}


class CaptureError(ValueError):
    """Raised when a capture request violates the offline safety contract."""


@dataclass(frozen=True)
class CaptureRequest:
    output: Path
    classes: tuple[str, ...]
    fps: float = DEFAULT_FPS
    duration_seconds: float = DEFAULT_DURATION_SECONDS
    session_id: str = ""
    input_dir: Path | None = None
    ros_topic: str | None = None
    session_config: Path | None = None
    person_consent: Path | None = None
    qos_reliability: str = "auto"

    @property
    def source_kind(self) -> str:
        return "ros" if self.ros_topic is not None else "directory"

    @property
    def frame_limit(self) -> int:
        return min(MAX_FRAMES, max(1, math.ceil(self.fps * self.duration_seconds)))


@dataclass(frozen=True)
class StoredFrame:
    sequence: int
    relative_path: str
    size_bytes: int
    sha256: str
    source_name: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "sequence": self.sequence,
            "path": self.relative_path,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "source_name": self.source_name,
        }


class RosCapturedFrames(list[StoredFrame]):
    """Read-only ROS frames with the subscription QoS used to receive them."""

    def __init__(self, frames: Iterable[StoredFrame], *, qos_reliability: str) -> None:
        super().__init__(frames)
        self.qos_reliability = qos_reliability


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_text(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _stable_frames_hash(frames: Iterable[StoredFrame]) -> str:
    digest = hashlib.sha256()
    for frame in sorted(frames, key=lambda item: item.relative_path):
        digest.update(frame.relative_path.encode("utf-8"))
        digest.update(b"\0")
        digest.update(frame.sha256.encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest()


def _json_hash(payload: dict[str, Any]) -> str:
    rendered = json.dumps(
        payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return _sha256_bytes(rendered)


def _load_yaml(path: Path, label: str) -> dict[str, Any]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise CaptureError(f"{label} does not exist: {resolved}")
    try:
        payload = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise CaptureError(f"cannot parse {label}: {exc}") from exc
    if not isinstance(payload, dict):
        raise CaptureError(f"{label} root must be a mapping")
    return payload


def _parse_classes(raw: object) -> tuple[str, ...]:
    if isinstance(raw, str):
        values = [part.strip().lower() for part in raw.split(",")]
    elif isinstance(raw, Sequence) and not isinstance(raw, (bytes, bytearray)):
        values = [str(item).strip().lower() for item in raw]
    else:
        raise CaptureError("target classes must be a list or comma-separated string")
    classes = tuple(dict.fromkeys(value for value in values if value))
    if not classes:
        raise CaptureError("at least one target class is required")
    unknown = sorted(set(classes) - set(CANONICAL_CLASSES))
    if unknown:
        raise CaptureError(f"unknown target classes: {unknown}")
    return classes


def validate_limits(fps: float, duration_seconds: float) -> tuple[float, float]:
    if not math.isfinite(fps) or not 0.0 < fps <= MAX_FPS:
        raise CaptureError(f"fps must be in (0, {MAX_FPS}]")
    if (
        not math.isfinite(duration_seconds)
        or not 0.0 < duration_seconds <= MAX_DURATION_SECONDS
    ):
        raise CaptureError(f"duration_seconds must be in (0, {MAX_DURATION_SECONDS}]")
    if math.ceil(fps * duration_seconds) > MAX_FRAMES:
        raise CaptureError(f"capture cannot exceed {MAX_FRAMES} frames")
    return float(fps), float(duration_seconds)


def validate_ros_topic(topic: str) -> str:
    normalized = topic.strip()
    if not normalized.startswith("/") or any(char.isspace() for char in normalized):
        raise CaptureError("ROS image topic must be an absolute topic without spaces")
    lowered = normalized.lower()
    if any(token in lowered for token in _FORBIDDEN_TOPIC_TOKENS):
        raise CaptureError(
            "ROS source must be a camera/image topic, not a control topic"
        )
    return normalized


def validate_qos_reliability(value: str) -> str:
    normalized = value.strip().lower()
    if normalized not in QOS_RELIABILITY_CHOICES:
        raise CaptureError("qos_reliability must be auto, reliable or best_effort")
    return normalized


def _default_session_id(now: datetime | None = None) -> str:
    value = now or _utc_now()
    return value.astimezone(timezone.utc).strftime("yolo26-lab-%Y%m%dT%H%M%SZ")


def validate_session_id(value: str) -> str:
    normalized = value.strip()
    if not _SESSION_ID_PATTERN.fullmatch(normalized):
        raise CaptureError(
            "session_id must use 1-80 letters, numbers, dot, underscore or hyphen"
        )
    return normalized


def validate_person_consent(
    consent_path: Path | None, *, session_id: str
) -> dict[str, Any] | None:
    if consent_path is None:
        return None
    resolved = consent_path.expanduser().resolve()
    payload = _load_yaml(resolved, "person consent file")
    if payload.get("schema") != CONSENT_SCHEMA:
        raise CaptureError(f"person consent schema must be {CONSENT_SCHEMA}")
    if payload.get("explicit_consent") is not True:
        raise CaptureError("person capture requires explicit_consent: true")
    if payload.get("withdrawn") is not False:
        raise CaptureError("person consent must explicitly set withdrawn: false")
    consent_session = str(payload.get("session_id", "")).strip()
    if consent_session != session_id:
        raise CaptureError("person consent session_id does not match capture session")
    participant_reference = str(payload.get("participant_reference", "")).strip()
    signed_at = str(payload.get("signed_at_utc", "")).strip()
    purpose = payload.get("authorized_purpose")
    if (
        not participant_reference
        or not signed_at
        or not isinstance(purpose, list)
        or not purpose
    ):
        raise CaptureError(
            "person consent requires participant_reference, signed_at_utc and authorized_purpose"
        )
    try:
        signed_at_value = datetime.fromisoformat(signed_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CaptureError(
            "person consent signed_at_utc must be an ISO-8601 timestamp"
        ) from exc
    if signed_at_value.tzinfo is None:
        raise CaptureError("person consent signed_at_utc must include a timezone")
    return {
        "verified": True,
        "consent_schema": CONSENT_SCHEMA,
        "consent_sha256": _sha256_file(resolved),
        "consent_file_name": resolved.name,
        "session_id": consent_session,
    }


def build_request(
    *,
    output: Path,
    input_dir: Path | None = None,
    ros_topic: str | None = None,
    classes: object | None = None,
    fps: float | None = None,
    duration_seconds: float | None = None,
    session_id: str | None = None,
    session_config: Path | None = None,
    person_consent: Path | None = None,
    qos_reliability: str | None = None,
) -> CaptureRequest:
    config: dict[str, Any] = {}
    if session_config is not None:
        config = _load_yaml(session_config, "capture session config")
        if config.get("schema") != SESSION_SCHEMA:
            raise CaptureError(f"capture session schema must be {SESSION_SCHEMA}")

    config_source = config.get("source", {})
    if config_source and not isinstance(config_source, dict):
        raise CaptureError("capture session source must be a mapping")
    source_input = input_dir
    source_topic = ros_topic
    if source_input is None and source_topic is None and config_source:
        kind = str(config_source.get("kind", "")).strip().lower()
        raw_value = str(config_source.get("value", "")).strip()
        if kind == "directory" and raw_value:
            base = session_config.expanduser().resolve().parent  # type: ignore[union-attr]
            candidate = Path(raw_value).expanduser()
            source_input = candidate if candidate.is_absolute() else base / candidate
        elif kind == "ros" and raw_value:
            source_topic = raw_value

    if (source_input is None) == (source_topic is None):
        raise CaptureError("select exactly one source: input_dir or ros_topic")

    requested_classes = classes if classes is not None else config.get("target_classes")
    parsed_classes = _parse_classes(requested_classes)
    capture_config = config.get("capture", {})
    if capture_config and not isinstance(capture_config, dict):
        raise CaptureError("capture session capture block must be a mapping")
    effective_fps = float(
        fps if fps is not None else capture_config.get("fps", DEFAULT_FPS)
    )
    effective_duration = float(
        duration_seconds
        if duration_seconds is not None
        else capture_config.get("duration_seconds", DEFAULT_DURATION_SECONDS)
    )
    configured_qos = capture_config.get("qos_reliability", "auto")
    effective_qos = validate_qos_reliability(
        qos_reliability if qos_reliability is not None else str(configured_qos)
    )
    validate_limits(effective_fps, effective_duration)
    effective_session_id = validate_session_id(
        session_id or str(config.get("session_id", "")).strip() or _default_session_id()
    )
    effective_topic = validate_ros_topic(source_topic) if source_topic else None
    effective_input = source_input.expanduser().resolve() if source_input else None
    if effective_input is not None and not effective_input.is_dir():
        raise CaptureError(f"input directory does not exist: {effective_input}")

    request = CaptureRequest(
        output=output.expanduser().resolve(),
        input_dir=effective_input,
        ros_topic=effective_topic,
        classes=parsed_classes,
        fps=effective_fps,
        duration_seconds=effective_duration,
        session_id=effective_session_id,
        session_config=(
            session_config.expanduser().resolve() if session_config else None
        ),
        person_consent=(
            person_consent.expanduser().resolve() if person_consent else None
        ),
        qos_reliability=effective_qos,
    )
    if request.output.exists():
        raise CaptureError(f"output path must not already exist: {request.output}")
    if request.input_dir is not None:
        try:
            request.output.relative_to(request.input_dir)
        except ValueError:
            pass
        else:
            raise CaptureError("output cannot be inside the read-only input directory")
    if "person" in request.classes:
        if request.person_consent is None:
            raise CaptureError(
                "capturing person requires --person-consent with explicit consent"
            )
        validate_person_consent(request.person_consent, session_id=request.session_id)
    return request


def _safe_source_name(path: Path) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", path.name).strip("._")
    return safe or "frame"


def _store_bytes(
    image_root: Path,
    *,
    sequence: int,
    content: bytes,
    suffix: str,
    source_name: str,
) -> StoredFrame:
    stem = Path(source_name).stem
    safe_stem = _safe_source_name(Path(stem))[:60]
    filename = f"frame_{sequence:06d}_{safe_stem}{suffix.lower()}"
    destination = image_root / filename
    destination.write_bytes(content)
    return StoredFrame(
        sequence=sequence,
        relative_path=f"images/{filename}",
        size_bytes=len(content),
        sha256=_sha256_bytes(content),
        source_name=source_name,
    )


def capture_directory(request: CaptureRequest, image_root: Path) -> list[StoredFrame]:
    if request.input_dir is None:
        raise CaptureError("directory capture requires input_dir")
    candidates = sorted(
        path
        for path in request.input_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )
    if len(candidates) <= request.frame_limit:
        selected = candidates
    elif request.frame_limit == 1:
        selected = [candidates[0]]
    else:
        # Local files have no reliable capture clock. Spread the bounded sample
        # over the sequence instead of biasing it toward the first seconds.
        selected = [
            candidates[round(index * (len(candidates) - 1) / (request.frame_limit - 1))]
            for index in range(request.frame_limit)
        ]
    if not selected:
        raise CaptureError("input directory contains no supported images")
    frames: list[StoredFrame] = []
    for sequence, source in enumerate(selected, start=1):
        content = source.read_bytes()
        if not content:
            raise CaptureError(f"input image is empty: {source}")
        frames.append(
            _store_bytes(
                image_root,
                sequence=sequence,
                content=content,
                suffix=source.suffix,
                source_name=source.relative_to(request.input_dir).as_posix(),
            )
        )
    return frames


def ros_image_to_portable_bytes(message: Any) -> tuple[bytes, str]:
    width = int(message.width)
    height = int(message.height)
    step = int(message.step)
    encoding = str(message.encoding).lower()
    if width <= 0 or height <= 0:
        raise CaptureError("ROS image dimensions must be positive")
    raw = bytes(message.data)
    channels = {"mono8": 1, "rgb8": 3, "bgr8": 3, "rgba8": 4, "bgra8": 4}.get(encoding)
    if channels is None:
        raise CaptureError(f"unsupported ROS image encoding: {encoding}")
    row_bytes = width * channels
    if step < row_bytes or len(raw) < step * height:
        raise CaptureError("ROS image buffer is shorter than its dimensions/step")

    packed = bytearray()
    for row_index in range(height):
        row = raw[row_index * step : row_index * step + row_bytes]
        if encoding == "mono8":
            packed.extend(row)
            continue
        for offset in range(0, len(row), channels):
            pixel = row[offset : offset + channels]
            if encoding in ("bgr8", "bgra8"):
                packed.extend((pixel[2], pixel[1], pixel[0]))
            else:
                packed.extend(pixel[:3])
    if encoding == "mono8":
        return f"P5\n{width} {height}\n255\n".encode("ascii") + bytes(packed), ".pgm"
    return f"P6\n{width} {height}\n255\n".encode("ascii") + bytes(packed), ".ppm"


def capture_ros_topic(
    request: CaptureRequest,
    image_root: Path,
    *,
    clock: Callable[[], float] = time.monotonic,
) -> list[StoredFrame]:
    if request.ros_topic is None:
        raise CaptureError("ROS capture requires ros_topic")
    try:
        import rclpy
        from rclpy.qos import (
            DurabilityPolicy,
            HistoryPolicy,
            QoSProfile,
            ReliabilityPolicy,
            qos_profile_sensor_data,
        )
        from sensor_msgs.msg import Image
    except ImportError as exc:
        raise CaptureError(
            "ROS capture requires rclpy and sensor_msgs in the current environment"
        ) from exc

    frames: list[StoredFrame] = []
    callback_errors: list[Exception] = []
    initialized_here = not rclpy.ok()
    if initialized_here:
        rclpy.init(args=None)
    node = rclpy.create_node("tfg_yolo26_dataset_capture")

    resolved_qos_reliability = request.qos_reliability
    if resolved_qos_reliability == "auto":
        discovery_deadline = clock() + min(1.0, request.duration_seconds * 0.25)
        publisher_infos: list[Any] = []
        while clock() < discovery_deadline:
            publisher_infos = list(node.get_publishers_info_by_topic(request.ros_topic))
            if publisher_infos:
                break
            rclpy.spin_once(node, timeout_sec=0.05)
        if publisher_infos and all(
            info.qos_profile.reliability == ReliabilityPolicy.RELIABLE
            for info in publisher_infos
        ):
            resolved_qos_reliability = "reliable"
        else:
            resolved_qos_reliability = "best_effort"

    if resolved_qos_reliability == "reliable":
        subscription_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.VOLATILE,
        )
    else:
        subscription_qos = qos_profile_sensor_data

    interval = 1.0 / request.fps
    started = clock()
    last_capture = started - interval

    def on_image(message: Any) -> None:
        nonlocal last_capture
        now = clock()
        if callback_errors or len(frames) >= request.frame_limit:
            return
        if now - last_capture + 1e-9 < interval:
            return
        try:
            content, suffix = ros_image_to_portable_bytes(message)
            frames.append(
                _store_bytes(
                    image_root,
                    sequence=len(frames) + 1,
                    content=content,
                    suffix=suffix,
                    source_name=request.ros_topic or "ros-image",
                )
            )
            last_capture = now
        except (CaptureError, OSError) as exc:
            callback_errors.append(exc)

    subscription = node.create_subscription(
        Image, request.ros_topic, on_image, subscription_qos
    )
    try:
        while (
            clock() - started < request.duration_seconds
            and len(frames) < request.frame_limit
            and not callback_errors
        ):
            remaining = request.duration_seconds - (clock() - started)
            rclpy.spin_once(node, timeout_sec=max(0.0, min(0.1, remaining)))
    finally:
        node.destroy_subscription(subscription)
        node.destroy_node()
        if initialized_here and rclpy.ok():
            rclpy.shutdown()
    if callback_errors:
        raise CaptureError(str(callback_errors[0]))
    if not frames:
        raise CaptureError(
            f"no sensor_msgs/Image messages received from {request.ros_topic}"
        )
    return RosCapturedFrames(frames, qos_reliability=resolved_qos_reliability)


def _source_manifest(request: CaptureRequest) -> dict[str, Any]:
    if request.input_dir is not None:
        return {"kind": "directory", "path": str(request.input_dir)}
    return {
        "kind": "ros",
        "topic": request.ros_topic,
        "message_type": "sensor_msgs/msg/Image",
        "access": "subscribe_only",
        "qos_reliability_requested": request.qos_reliability,
    }


def capture_dataset(
    request: CaptureRequest,
    *,
    ros_capture: Callable[
        [CaptureRequest, Path], list[StoredFrame]
    ] = capture_ros_topic,
    now: Callable[[], datetime] = _utc_now,
) -> dict[str, Any]:
    request.output.parent.mkdir(parents=True, exist_ok=True)
    if request.output.exists():
        raise CaptureError(f"output path must not already exist: {request.output}")
    consent = (
        validate_person_consent(request.person_consent, session_id=request.session_id)
        if "person" in request.classes
        else None
    )
    started_at = now()
    staging = Path(
        tempfile.mkdtemp(
            prefix=f".{request.output.name}.partial-", dir=str(request.output.parent)
        )
    )
    try:
        image_root = staging / "images"
        image_root.mkdir()
        frames = (
            capture_directory(request, image_root)
            if request.input_dir is not None
            else ros_capture(request, image_root)
        )
        source = _source_manifest(request)
        if request.ros_topic is not None:
            source["qos_reliability_resolved"] = getattr(
                frames, "qos_reliability", request.qos_reliability
            )
        completed_at = now()
        manifest: dict[str, Any] = {
            "schema": CAPTURE_SCHEMA,
            "ok": True,
            "session_id": request.session_id,
            "started_at_utc": _utc_text(started_at),
            "completed_at_utc": _utc_text(completed_at),
            "source": source,
            "limits": {
                "fps": request.fps,
                "duration_seconds": request.duration_seconds,
                "frame_limit": request.frame_limit,
            },
            "target_classes": list(request.classes),
            "captured_frames": len(frames),
            "frames": [frame.to_dict() for frame in frames],
            "person_consent": consent
            or {
                "verified": False,
                "not_required_for_private_capture": True,
                "required_for_person_target_or_external_use": True,
            },
            "privacy": {
                "classification": "private_evidence",
                "external_use_authorized": False,
                "sharing": {
                    "status": "blocked_pending_visual_review",
                    "requires_person_bystander_review": True,
                    "reason": (
                        "RGB evidence may contain people or bystanders even when "
                        "person is not a target class"
                    ),
                },
                "person_target": {
                    "requested": "person" in request.classes,
                    "explicit_consent_verified": consent is not None,
                },
            },
            "safety": {
                "ros_motion_access": "none",
                "ros_access": "subscribe_only" if request.ros_topic else "none",
                "models_downloaded": False,
                "source_modified": False,
            },
            "hashes": {"frames_sha256": _stable_frames_hash(frames)},
        }
        if request.session_config is not None:
            manifest["session_config"] = {
                "file_name": request.session_config.name,
                "sha256": _sha256_file(request.session_config),
            }
        manifest["hashes"]["manifest_core_sha256"] = _json_hash(manifest)
        (staging / "capture_manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
            encoding="utf-8",
        )
        staging.replace(request.output)
        return manifest
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=False)
    source.add_argument("--input-dir", type=Path)
    source.add_argument("--ros-topic")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--classes", help="Comma-separated canonical target classes")
    parser.add_argument("--fps", type=float, default=None)
    parser.add_argument("--duration-seconds", type=float, default=None)
    parser.add_argument("--session-id")
    parser.add_argument("--session-config", type=Path)
    parser.add_argument("--person-consent", type=Path)
    parser.add_argument(
        "--qos-reliability",
        choices=sorted(QOS_RELIABILITY_CHOICES),
        default=None,
        help="ROS image subscription reliability; auto mirrors reliable publishers.",
    )
    parser.add_argument("--report", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        request = build_request(
            output=args.output,
            input_dir=args.input_dir,
            ros_topic=args.ros_topic,
            classes=args.classes,
            fps=args.fps,
            duration_seconds=args.duration_seconds,
            session_id=args.session_id,
            session_config=args.session_config,
            person_consent=args.person_consent,
            qos_reliability=args.qos_reliability,
        )
        report = capture_dataset(request)
    except (CaptureError, OSError, ValueError) as exc:
        print(
            json.dumps(
                {"schema": CAPTURE_SCHEMA, "ok": False, "error": str(exc)},
                ensure_ascii=True,
                sort_keys=True,
            ),
            file=sys.stderr,
        )
        return 2
    rendered = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    if args.report is None:
        print(rendered, end="")
    else:
        report_path = args.report.expanduser().resolve()
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

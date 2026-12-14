"""Capture one diagnostic ROS image without any robot-control capability.

The tool subscribes to exactly one ``sensor_msgs/msg/Image`` topic.  In auto
mode it mirrors the publisher reliability so large reliable RealSense frames
are not silently lost.  It never creates publishers, clients, services or
actions.  The resulting PNG is evidence only: it is not an observation source
for navigation or motion authority.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np


EVIDENCE_SCHEMA = "tfg.ros-image-evidence.v1"
DIAGNOSTIC_PURPOSE = "diagnostic_photo_only"
MOVEMENT_AUTHORITY = "none"
SUPPORTED_ENCODINGS = {"bgr8": 3, "rgb8": 3, "mono8": 1}
MAX_IMAGE_WIDTH = 8192
MAX_IMAGE_HEIGHT = 8192
MAX_IMAGE_BYTES = 128 * 1024 * 1024
_TOPIC_PATTERN = re.compile(r"^/[A-Za-z0-9_/]+$")
_FORBIDDEN_TOPIC_TOKENS = ("cmd_vel", "command", "control", "action", "trajectory")
QOS_RELIABILITY_CHOICES = {"auto", "reliable", "best_effort"}
RESOLVED_QOS_RELIABILITY_CHOICES = {"reliable", "best_effort"}
PRIVACY_CLASSIFICATION = "private_evidence"
PERSON_REVIEW_STATUS = "required_before_external_sharing"
BYSTANDER_REVIEW_STATUS = "required_before_external_sharing"


class CaptureError(RuntimeError):
    """Raised when a requested evidence capture cannot be completed safely."""


@dataclass(frozen=True)
class ImageEvidenceRequest:
    topic: str
    output: Path
    manifest: Path
    timeout_seconds: float = 10.0
    max_acquisition_age_seconds: float = 2.0
    require_acquisition_stamp: bool = False
    qos_reliability: str = "auto"
    resolved_qos_reliability: str | None = None


@dataclass(frozen=True)
class CapturedImage:
    bgr8: np.ndarray
    width: int
    height: int
    source_encoding: str
    frame_id: str
    acquisition_stamp_ns: int | None


@dataclass(frozen=True)
class InjectedCapture:
    """A passive test/integration capture with its actual subscription QoS."""

    image: CapturedImage
    resolved_qos_reliability: str
    received_at: datetime | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_text(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def validate_topic(topic: str) -> str:
    normalized = topic.strip()
    if not _TOPIC_PATTERN.fullmatch(normalized):
        raise CaptureError("topic must be an absolute ROS topic without spaces")
    lowered = normalized.lower()
    if any(token in lowered for token in _FORBIDDEN_TOPIC_TOKENS):
        raise CaptureError("topic must be an image topic, never a control topic")
    return normalized


def _validate_output_paths(output: Path, manifest: Path) -> tuple[Path, Path]:
    resolved_output = output.expanduser().resolve()
    resolved_manifest = manifest.expanduser().resolve()
    if resolved_output == resolved_manifest:
        raise CaptureError("output PNG and manifest JSON must be different paths")
    if resolved_output.suffix.lower() != ".png":
        raise CaptureError("output must use a .png extension")
    if resolved_manifest.suffix.lower() != ".json":
        raise CaptureError("manifest must use a .json extension")
    if resolved_output.name in {".", ".."} or resolved_manifest.name in {".", ".."}:
        raise CaptureError("output and manifest must be file paths")
    if resolved_output.is_dir() or resolved_manifest.is_dir():
        raise CaptureError("output and manifest must be file paths, not directories")
    if resolved_output.exists() or resolved_manifest.exists():
        raise CaptureError("output and manifest must not overwrite existing evidence")
    return resolved_output, resolved_manifest


def build_request(
    *,
    topic: str,
    output: Path,
    manifest: Path | None = None,
    timeout_seconds: float = 10.0,
    max_acquisition_age_seconds: float = 2.0,
    require_acquisition_stamp: bool = False,
    qos_reliability: str = "auto",
) -> ImageEvidenceRequest:
    if timeout_seconds <= 0.0 or not np.isfinite(timeout_seconds):
        raise CaptureError("timeout_seconds must be finite and positive")
    if max_acquisition_age_seconds <= 0.0 or not np.isfinite(
        max_acquisition_age_seconds
    ):
        raise CaptureError("max_acquisition_age_seconds must be finite and positive")
    normalized_qos = qos_reliability.strip().lower()
    if normalized_qos not in QOS_RELIABILITY_CHOICES:
        raise CaptureError("qos_reliability must be auto, reliable or best_effort")
    destination = output.expanduser()
    manifest_path = (
        manifest.expanduser() if manifest else destination.with_suffix(".json")
    )
    resolved_output, resolved_manifest = _validate_output_paths(
        destination, manifest_path
    )
    return ImageEvidenceRequest(
        topic=validate_topic(topic),
        output=resolved_output,
        manifest=resolved_manifest,
        timeout_seconds=float(timeout_seconds),
        max_acquisition_age_seconds=float(max_acquisition_age_seconds),
        require_acquisition_stamp=bool(require_acquisition_stamp),
        qos_reliability=normalized_qos,
    )


def _header_stamp_ns(message: Any) -> int | None:
    header = getattr(message, "header", None)
    stamp = getattr(header, "stamp", None)
    sec = getattr(stamp, "sec", None)
    nanosec = getattr(stamp, "nanosec", None)
    if not isinstance(sec, int) or not isinstance(nanosec, int):
        return None
    if sec < 0 or not 0 <= nanosec < 1_000_000_000:
        return None
    stamp_ns = sec * 1_000_000_000 + nanosec
    return stamp_ns if stamp_ns > 0 else None


def _frame_id(message: Any) -> str:
    header = getattr(message, "header", None)
    frame_id = str(getattr(header, "frame_id", "") or "").strip()
    if not frame_id:
        raise CaptureError("ROS image frame_id must be non-empty")
    return frame_id


def image_message_to_bgr8(message: Any) -> CapturedImage:
    """Validate a ROS image payload and normalize bgr8/rgb8/mono8 to BGR8."""

    try:
        width = int(message.width)
        height = int(message.height)
        step = int(message.step)
    except (AttributeError, TypeError, ValueError) as exc:
        raise CaptureError(
            "ROS image must define integer width, height and step"
        ) from exc
    encoding = str(getattr(message, "encoding", "") or "").strip().lower()
    channels = SUPPORTED_ENCODINGS.get(encoding)
    if channels is None:
        raise CaptureError(
            "unsupported ROS image encoding; expected bgr8, rgb8 or mono8"
        )
    if not 0 < width <= MAX_IMAGE_WIDTH or not 0 < height <= MAX_IMAGE_HEIGHT:
        raise CaptureError("ROS image dimensions exceed safe bounds")
    row_bytes = width * channels
    if step < row_bytes or step * height > MAX_IMAGE_BYTES:
        raise CaptureError("ROS image step or payload size exceeds safe bounds")
    try:
        raw = bytes(message.data)
    except (AttributeError, TypeError, ValueError) as exc:
        raise CaptureError("ROS image data must be byte-addressable") from exc
    if not raw:
        raise CaptureError("ROS image data is empty")
    if len(raw) < step * height:
        raise CaptureError("ROS image buffer is shorter than width, height and step")

    packed = np.empty((height, width, channels), dtype=np.uint8)
    for row_index in range(height):
        offset = row_index * step
        packed[row_index] = np.frombuffer(
            raw[offset : offset + row_bytes], dtype=np.uint8
        ).reshape((width, channels))
    if encoding == "bgr8":
        bgr8 = packed
    elif encoding == "rgb8":
        bgr8 = packed[:, :, ::-1].copy()
    else:
        bgr8 = cv2.cvtColor(packed[:, :, 0], cv2.COLOR_GRAY2BGR)
    return CapturedImage(
        bgr8=np.ascontiguousarray(bgr8),
        width=width,
        height=height,
        source_encoding=encoding,
        frame_id=_frame_id(message),
        acquisition_stamp_ns=_header_stamp_ns(message),
    )


def _encode_png(image: CapturedImage) -> bytes:
    success, encoded = cv2.imencode(".png", image.bgr8)
    if not success or encoded is None:
        raise CaptureError("OpenCV could not encode evidence image as PNG")
    content = bytes(encoded)
    if not content:
        raise CaptureError("encoded PNG is empty")
    return content


def _write_temporary_bytes(path: Path, content: bytes) -> Path:
    """Durably stage content beside its final destination without publishing it."""

    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".partial", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        return Path(temporary_name)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def _remove_if_same_file(path: Path, expected: os.stat_result) -> None:
    """Remove only a file this process published; never unlink a replacement."""

    try:
        current = path.stat()
    except FileNotFoundError:
        return
    if (current.st_dev, current.st_ino) == (expected.st_dev, expected.st_ino):
        path.unlink()


def _publish_without_replacing(temporary: Path, final: Path) -> os.stat_result:
    """Publish one staged file atomically, failing rather than replacing a peer file."""

    try:
        os.link(temporary, final)
    except FileExistsError as exc:
        raise CaptureError(
            f"refusing to overwrite concurrently created evidence: {final}"
        ) from exc
    return final.stat()


def _commit_evidence_pair(
    *,
    output: Path,
    png_content: bytes,
    manifest: Path,
    manifest_content: bytes,
) -> None:
    """Publish PNG and JSON as an all-or-cleaned-up, non-clobbering pair.

    POSIX cannot atomically rename two independent paths.  Both final names are
    therefore published with ``link`` (which never replaces an existing file).
    If the second publication loses a race, the first is removed only after
    verifying its inode, so a concurrent replacement is never deleted.
    """

    temporaries: list[Path] = []
    published_png: os.stat_result | None = None
    try:
        png_temporary = _write_temporary_bytes(output, png_content)
        temporaries.append(png_temporary)
        manifest_temporary = _write_temporary_bytes(manifest, manifest_content)
        temporaries.append(manifest_temporary)
        published_png = _publish_without_replacing(png_temporary, output)
        _publish_without_replacing(manifest_temporary, manifest)
    except Exception:
        if published_png is not None:
            _remove_if_same_file(output, published_png)
        raise
    finally:
        for temporary in temporaries:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass


def _stamp_metadata(stamp_ns: int | None) -> dict[str, Any]:
    return {
        "valid": stamp_ns is not None,
        "ros_time_ns": stamp_ns,
        "clock": "ros_header" if stamp_ns is not None else None,
    }


def build_manifest(
    *,
    request: ImageEvidenceRequest,
    image: CapturedImage,
    png_content: bytes,
    received_at: datetime,
    freshness_basis: str,
) -> dict[str, Any]:
    return {
        "schema": EVIDENCE_SCHEMA,
        "ok": True,
        "purpose": DIAGNOSTIC_PURPOSE,
        "movement_authority": MOVEMENT_AUTHORITY,
        "privacy": {
            "privacy_classification": PRIVACY_CLASSIFICATION,
            "contains_potentially_identifiable_imagery": True,
            "person_review_status": PERSON_REVIEW_STATUS,
            "bystander_review_status": BYSTANDER_REVIEW_STATUS,
            "external_sharing_allowed": False,
        },
        "source": {
            "kind": "ros_topic",
            "topic": request.topic,
            "message_type": "sensor_msgs/msg/Image",
            "access": "subscribe_only",
            "qos_reliability_requested": request.qos_reliability,
            "qos_reliability_resolved": request.resolved_qos_reliability,
        },
        "image": {
            "path": request.output.name,
            "sha256": _sha256(png_content),
            "size_bytes": len(png_content),
            "width": image.width,
            "height": image.height,
            "source_encoding": image.source_encoding,
            "stored_encoding": "bgr8_png",
            "frame_id": image.frame_id,
            "acquisition_stamp": _stamp_metadata(image.acquisition_stamp_ns),
            "received_at_utc": _utc_text(received_at),
            "freshness_basis": freshness_basis,
        },
        "safety": {
            "publishes": False,
            "services_called": False,
            "actions_called": False,
            "rpc_opened": False,
            "network_configuration_modified": False,
            "movement_authority": MOVEMENT_AUTHORITY,
        },
    }


def store_evidence(
    *,
    request: ImageEvidenceRequest,
    image: CapturedImage,
    received_at: datetime | None = None,
    freshness_basis: str = "received_after_subscription",
) -> dict[str, Any]:
    """Store a normalized PNG and manifest without replacing concurrent evidence."""

    output, manifest_path = _validate_output_paths(request.output, request.manifest)
    request = replace(request, output=output, manifest=manifest_path)
    png_content = _encode_png(image)
    manifest = build_manifest(
        request=request,
        image=image,
        png_content=png_content,
        received_at=received_at or _utc_now(),
        freshness_basis=freshness_basis,
    )
    manifest_content = (
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    ).encode("utf-8")
    _commit_evidence_pair(
        output=request.output,
        png_content=png_content,
        manifest=request.manifest,
        manifest_content=manifest_content,
    )
    return manifest


def _validate_resolved_qos(value: str) -> str:
    normalized = value.strip().lower()
    if normalized not in RESOLVED_QOS_RELIABILITY_CHOICES:
        raise CaptureError("resolved QoS reliability must be reliable or best_effort")
    return normalized


def capture_ros_image(
    request: ImageEvidenceRequest,
    *,
    utc_now: Callable[[], datetime] = _utc_now,
    capturer: Callable[[ImageEvidenceRequest], InjectedCapture] | None = None,
) -> dict[str, Any]:
    """Subscribe once and store the first fresh, valid camera image.

    A valid ROS header timestamp is checked against the node clock.  Some Go2
    front-camera relays do not expose capture time, so the default accepts an
    absent header timestamp only when the image arrives after subscription.
    """

    if capturer is not None:
        injected = capturer(request)
        if not isinstance(injected, InjectedCapture):
            raise CaptureError("injected capturer must return InjectedCapture")
        resolved_qos = _validate_resolved_qos(injected.resolved_qos_reliability)
        return store_evidence(
            request=replace(request, resolved_qos_reliability=resolved_qos),
            image=injected.image,
            received_at=injected.received_at or utc_now(),
            freshness_basis="injected_capture",
        )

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

    received: CapturedImage | None = None
    received_at: datetime | None = None
    callback_error: CaptureError | None = None
    initialized_here = not rclpy.ok()
    if initialized_here:
        rclpy.init(args=None)
    node = rclpy.create_node("tfg_ros_image_evidence_capture")

    resolved_qos_reliability = request.qos_reliability
    if resolved_qos_reliability == "auto":
        discovery_deadline = time.monotonic() + min(1.0, request.timeout_seconds * 0.25)
        publisher_infos: list[Any] = []
        while time.monotonic() < discovery_deadline:
            publisher_infos = list(node.get_publishers_info_by_topic(request.topic))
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
    subscribed_at_monotonic = time.monotonic()

    def on_image(message: Any) -> None:
        nonlocal received, received_at, callback_error
        if received is not None or callback_error is not None:
            return
        try:
            if time.monotonic() < subscribed_at_monotonic:
                raise CaptureError("received an image before subscription was active")
            captured = image_message_to_bgr8(message)
            stamp_ns = captured.acquisition_stamp_ns
            if request.require_acquisition_stamp and stamp_ns is None:
                raise CaptureError("a valid acquisition stamp is required")
            if stamp_ns is not None:
                now_ns = int(node.get_clock().now().nanoseconds)
                age_seconds = (now_ns - stamp_ns) / 1_000_000_000
                if age_seconds < -0.1:
                    raise CaptureError("ROS image acquisition stamp is in the future")
                if age_seconds > request.max_acquisition_age_seconds:
                    raise CaptureError("ROS image acquisition stamp is stale")
            received = captured
            received_at = utc_now()
        except CaptureError as exc:
            callback_error = exc

    subscription = node.create_subscription(
        Image, request.topic, on_image, subscription_qos
    )
    deadline = time.monotonic() + request.timeout_seconds
    try:
        while (
            received is None and callback_error is None and time.monotonic() < deadline
        ):
            rclpy.spin_once(
                node, timeout_sec=min(0.1, max(0.0, deadline - time.monotonic()))
            )
    finally:
        node.destroy_subscription(subscription)
        node.destroy_node()
        if initialized_here and rclpy.ok():
            rclpy.shutdown()
    if callback_error is not None:
        raise callback_error
    if received is None or received_at is None:
        raise CaptureError(
            f"timed out waiting for a fresh sensor_msgs/Image on {request.topic}"
        )
    return store_evidence(
        request=replace(
            request,
            resolved_qos_reliability=_validate_resolved_qos(resolved_qos_reliability),
        ),
        image=received,
        received_at=received_at,
        freshness_basis=(
            "ros_header_and_received_after_subscription"
            if received.acquisition_stamp_ns is not None
            else "received_after_subscription"
        ),
    )


def _self_test_message() -> Any:
    class _Stamp:
        sec = 1
        nanosec = 1

    class _Header:
        frame_id = "self_test_camera"
        stamp = _Stamp()

    class _Image:
        width = 2
        height = 1
        step = 6
        encoding = "rgb8"
        data = bytes((255, 0, 0, 0, 255, 0))
        header = _Header()

    return _Image()


def run_self_test(output: Path, manifest: Path | None = None) -> dict[str, Any]:
    """Run conversion and atomic-manifest validation without importing ROS."""

    request = build_request(
        topic="/self_test/image_raw",
        output=output,
        manifest=manifest,
        timeout_seconds=1.0,
    )
    image = image_message_to_bgr8(_self_test_message())
    return store_evidence(
        request=request,
        image=image,
        received_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        freshness_basis="self_test",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", default="/go2/front_camera/image_raw")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--max-acquisition-age", type=float, default=2.0)
    parser.add_argument("--require-acquisition-stamp", action="store_true")
    parser.add_argument(
        "--qos-reliability",
        choices=sorted(QOS_RELIABILITY_CHOICES),
        default="auto",
    )
    parser.add_argument("--self-test", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.self_test:
            report = run_self_test(args.output, args.manifest)
        else:
            request = build_request(
                topic=args.topic,
                output=args.output,
                manifest=args.manifest,
                timeout_seconds=args.timeout,
                max_acquisition_age_seconds=args.max_acquisition_age,
                require_acquisition_stamp=args.require_acquisition_stamp,
                qos_reliability=args.qos_reliability,
            )
            report = capture_ros_image(request)
    except CaptureError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

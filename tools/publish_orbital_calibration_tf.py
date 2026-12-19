#!/usr/bin/env python3
"""Publish an accepted orbital RGB-D calibration as a static TF only.

This process has no actuator clients, services, command topics, or control
publishers. It only publishes the validated ``map -> camera`` transform
represented by an accepted orbital-calibration manifest.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sys
from typing import Sequence

from perception_bridge.orbital_calibration import (
    OrbitalCalibration,
    OrbitalCalibrationError,
    load_orbital_calibration,
)


DEFAULT_MAX_AGE_DAYS = 30.0
SHA256_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")


class CalibrationPublishError(RuntimeError):
    """Raised when a calibration cannot be published safely."""


def _sha256(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        raise CalibrationPublishError("cannot read calibration manifest") from exc


def _require_expected_sha256(actual: str, expected: str | None) -> None:
    if expected is None:
        return
    if not SHA256_PATTERN.fullmatch(expected):
        raise CalibrationPublishError("--expect-sha256 must be a SHA-256 hex digest")
    if actual != expected.lower():
        raise CalibrationPublishError(
            "calibration manifest SHA-256 does not match --expect-sha256"
        )


def _require_fresh_calibration(
    calibration: OrbitalCalibration, *, max_age_days: float, now: datetime | None = None
) -> None:
    if not math.isfinite(max_age_days) or max_age_days <= 0.0:
        raise CalibrationPublishError(
            "--max-age-days must be a finite value greater than zero"
        )
    reference = now or datetime.now(timezone.utc)
    age_seconds = (reference - calibration.calibrated_at).total_seconds()
    if age_seconds < 0.0:
        raise CalibrationPublishError("calibration timestamp is in the future")
    if age_seconds > max_age_days * 24.0 * 60.0 * 60.0:
        raise CalibrationPublishError(
            f"calibration is older than the allowed {max_age_days:g} days"
        )


def _transform_payload(
    calibration: OrbitalCalibration, manifest_sha256: str
) -> dict[str, object]:
    return {
        "calibrated_at": calibration.calibrated_at.isoformat(),
        "child_frame": calibration.camera_frame,
        "manifest_sha256": manifest_sha256,
        "parent_frame": calibration.map_frame,
        "rotation_xyzw": list(calibration.rotation_xyzw),
        "translation_m": list(calibration.translation_m),
    }


def _load_checked_calibration(
    args: argparse.Namespace,
) -> tuple[OrbitalCalibration, str]:
    manifest_path = Path(args.calibration).expanduser()
    manifest_sha256 = _sha256(manifest_path)
    _require_expected_sha256(manifest_sha256, args.expect_sha256)
    try:
        calibration = load_orbital_calibration(manifest_path)
    except OrbitalCalibrationError as exc:
        raise CalibrationPublishError(str(exc)) from exc
    _require_fresh_calibration(calibration, max_age_days=args.max_age_days)
    return calibration, manifest_sha256


def _publish_static_transform(calibration: OrbitalCalibration) -> None:
    try:
        import rclpy
        from geometry_msgs.msg import TransformStamped
        from rclpy.node import Node
        from tf2_ros import StaticTransformBroadcaster
    except ImportError as exc:
        raise CalibrationPublishError(
            "ROS TF support is unavailable (rclpy, tf2_ros, geometry_msgs required)"
        ) from exc

    rclpy.init(args=None)
    node: Node | None = None
    try:
        node = Node("orbital_calibration_tf_publisher")
        broadcaster = StaticTransformBroadcaster(node)
        transform = TransformStamped()
        transform.header.stamp = node.get_clock().now().to_msg()
        transform.header.frame_id = calibration.map_frame
        transform.child_frame_id = calibration.camera_frame
        transform.transform.translation.x = calibration.translation_m[0]
        transform.transform.translation.y = calibration.translation_m[1]
        transform.transform.translation.z = calibration.translation_m[2]
        transform.transform.rotation.x = calibration.rotation_xyzw[0]
        transform.transform.rotation.y = calibration.rotation_xyzw[1]
        transform.transform.rotation.z = calibration.rotation_xyzw[2]
        transform.transform.rotation.w = calibration.rotation_xyzw[3]
        broadcaster.sendTransform(transform)
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Publish only the static map-to-orbital-camera TF from an accepted manifest."
    )
    parser.add_argument(
        "--calibration", required=True, help="Accepted orbital calibration manifest"
    )
    parser.add_argument(
        "--expect-sha256",
        help="Optional SHA-256 pin for the exact calibration manifest file",
    )
    parser.add_argument(
        "--max-age-days",
        type=float,
        default=DEFAULT_MAX_AGE_DAYS,
        help=f"Maximum calibration age in days (default: {DEFAULT_MAX_AGE_DAYS:g})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and print the transform as JSON without importing or starting ROS",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        calibration, manifest_sha256 = _load_checked_calibration(args)
        payload = _transform_payload(calibration, manifest_sha256)
        if args.dry_run:
            print(json.dumps(payload, sort_keys=True))
            return 0
        print(json.dumps(payload, sort_keys=True), flush=True)
        _publish_static_transform(calibration)
        return 0
    except CalibrationPublishError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
